# SPDX-License-Identifier: Apache-2.0
"""Replay P1.12 from archived formal jobs, including copied SBY sources."""
import argparse
import json
import re
from pathlib import Path

from common import write_csv, write_json
from score_nested import WRITE, signature
from score_transfer import TARGETS, MODELS, load_result, detected


def inspect(folder, top, signal, label, rows, allow_alias=False):
    root = folder / "run"
    nets = json.loads((root / "base/frontend/netlist.json").read_text())["modules"][top]["netnames"]
    selected = json.loads((root / "provenance.json").read_text())["variants"]["base"]["selected"]["checks"]
    base, suffix = re.fullmatch(r"([^\[]+)(\[7\])?", signal).groups()
    width = 1 if suffix else len(nets[base]["bits"])
    if allow_alias:
        base, = [c["params"]["data"] for c in selected if c["template"] == "en_stable"
                 and nets[c["params"]["data"]]["bits"] == nets[base]["bits"]]
        signal = base
    result, audit = load_result(folder, "hold", {"target": signal})
    if not audit:
        raise ValueError(folder)
    name, status, _ = result["target"]
    job = root / "base/jobs" / name
    script = (job / "job.sby").read_text()
    pin, = re.findall(r"^rename -output " + re.escape(base) + r" (\w+)$", script, re.M)
    params, = [c["params"] for c in selected if c["name"] == name]
    for model in MODELS:
        for task in ("prove", "cover"):
            run = job / f"job_{model}_{task}"
            wrapper = f"wrapper_{model}.v"
            if not re.search(f"^{model}_{task}: read_verilog .* {wrapper}$", script, re.M):
                raise ValueError(run)
            text = (run / "src" / wrapper).read_text()
            line, = [s for s in text.splitlines() if f" chk_{name} " in s]
            actual = int(re.search(r"ofcdc_en_stable #\(\.W\((\d+)\)\)", line)[1])
            wire = re.search(r"wire (?:\[(\d+):0\] )?" + pin + ";", text)
            if (int(wire[1] or 0) + 1 != len(nets[base]["bits"]) or
                    f".{pin}({pin})" not in text or f".data({pin}{suffix or ''})" not in line or
                    f".clk(ofcdc_clk_{params['clock']})" not in line):
                raise ValueError(run)
            warning = f"Resizing cell port ofcdc_top.chk_{name}.data " in (run / "model/design.log").read_text()
            if warning != (width != actual):
                raise ValueError(run)
            rows.append(dict(series=label, top=top, data=signal, model=model, task=task,
                             width=width, monitor=actual, resized=warning, outcome=status[model]))
    return status


def score(root, out):
    rows, pairs, summary = [], [], {}
    for subdir, projects in (("hold", TARGETS["hold"]), ("repeat", WRITE)):
        for top, targets in projects.items():
            for variant, signal in targets.items():
                for case in ("control", variant):
                    folder = root / subdir / top / case
                    if signature(folder) != signature(root / "before" / subdir / top / case):
                        raise ValueError(folder)
                inspect(root / "before" / subdir / top / "control", top, signal, "before", rows)
                ok = inspect(root / subdir / top / "control", top, signal, "fixed", rows)
                bad = inspect(root / subdir / top / variant, top, signal, "mutant", rows)
                pairs.append(dict(top=top, data=signal, detected=detected(ok, bad)))
    signatures = []
    for arm in ("old", "fixed", "opt"):
        folder = root / "msb" / arm
        signatures.append(signature(folder))
        signal = "s_axil_wdata_reg" + ("[7]" if arm == "opt" else "")
        summary["msb_" + arm] = inspect(folder, "axil_cdc_wr", signal, "msb_" + arm, rows)
    if not all(s == signatures[0] for s in signatures):
        raise ValueError("MSB input mismatch")
    for case in ("control", "mutant"):
        if signature(root / "four/fixed" / case) != signature(root / "four/opt" / case):
            raise ValueError(case)
        for arm in ("fixed", "opt"):
            key = "four_" + arm + "_" + case
            summary[key] = inspect(root / "four" / arm / case, "cdc_4phase", "i_src.data_src_q",
                                   key, rows, allow_alias=True)
    summary["pairs"] = pairs
    summary["resized"] = {k: sum(r["resized"] for r in rows if r["series"] == k)
                          for k in ("before", "fixed", "mutant")}
    out.mkdir(exist_ok=True, parents=True)
    write_csv(out / "ports.csv", list(rows[0]), rows)
    write_json(out / "summary.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    score(args.root, args.out)
