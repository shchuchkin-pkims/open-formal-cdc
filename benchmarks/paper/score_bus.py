# SPDX-License-Identifier: Apache-2.0
"""Recheck public bus transfer and differential check inventories."""
import argparse
import json
import re
from pathlib import Path

from open_formal_cdc.obligations import compare
from score_nested import signature
from score_transfer import load_result, MODELS


def read(path):
    return json.loads(path.read_text())


def score(root):
    results = {}
    for stage in ("auto", "keep", "transfer"):
        records = [read(root / "previous" / stage / case / "run/provenance.json")
                   for case in ("control", "early_req")]
        results[stage] = compare(*records)
    for case in ("free", "control", "msb"):
        if signature(root / "frozen" / case) != signature(root / "opt_fixed" / case):
            raise ValueError(case)
        for arm in ("frozen", "opt_fixed"):
            folder = root / arm / case
            base = folder / "run/base"
            frontend = (base / "frontend/frontend.ys").read_text().splitlines()
            if ("opt_dff" in frontend) != (arm == "opt_fixed"):
                raise ValueError(frontend)
            nets = read(base / "frontend/netlist.json")["modules"]["bus_top"]["netnames"]
            props = read(folder / "run/provenance.json")["variants"]["base"]["selected"]["checks"]
            bus = nets["payload" if case == "free" else "held"]["bits"]
            if len(bus) != 8:
                raise ValueError(bus)
            covered, checks = [], []
            for prop in props:
                if prop["template"] != "en_stable":
                    continue
                signal = prop["params"]["data"]
                name, hi, lo = re.fullmatch(r"([^\[]+)(?:\[(\d+)(?::(\d+))?\])?", signal).groups()
                bits = nets[name]["bits"]
                if hi is not None:
                    bits = bits[int(lo or hi):int(hi)+1]
                indexes = [bus.index(bit) for bit in bits]
                covered.extend(indexes)
                outcomes, _ = load_result(folder, "hold", {"data": signal})
                check, status, steps = outcomes["data"]
                for model in MODELS:
                    for kind in ("prove", "cover"):
                        job = base / "jobs" / check / f"job_{model}_{kind}"
                        wrapper = (job / "src" / f"wrapper_{model}.v").read_text()
                        if f"ofcdc_en_stable #(.W({len(bits)})) chk_{check} " not in wrapper:
                            raise ValueError(job)
                        if f"Resizing cell port ofcdc_top.chk_{check}.data" in (job / "model/design.log").read_text():
                            raise ValueError(job)
                checks.append(dict(signal=signal, indexes=indexes, status=status, steps=steps))
            if sorted(covered) != list(range(8)):
                raise ValueError((folder, covered))
            results[arm + "/" + case] = checks
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    print(json.dumps(score(args.root), indent=2))
