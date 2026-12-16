#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Recheck target traces, report origins, and controls on the compute host."""
from collections import Counter
import json
from pathlib import Path
import argparse

from bits import witness
from families import digest
from open_formal_cdc.results import parse_task
from summarize import require, read, outcome


def check_model(folder, row, variant):
    if outcome(row) in ("absent", "error", "unverified", "unresolved"):
        return []
    base = folder / "base"
    name, = [k for k in row["checks"] if k.startswith("en_")]
    job = base / "jobs" / name
    result = []
    for model, report in row["checks"][name].items():
        tasks = [job / f"job_{model}_{t}" for t in ("prove", "cover")]
        for task in tasks:
            require(digest(task / "src/dut.sv") == variant["sha256"], task)
            wrapper = f"wrapper_{model}.v"
            require(digest(task / "src" / wrapper) == digest(job / wrapper), task)
        proof, cover = map(parse_task, tasks)
        require((proof.status, cover.status) == (report["prove"], report["cover"]), job)
        if report["status"] == "cex":
            (label, step), = proof.failed
            trace, = proof.traces
            require(label == f"ofcdc_top.chk_{name}.p_stable" and step == report["step"]
                    and digest(Path(trace)) == report["trace"], job)
            result.append(witness(trace, name, step))
        else:
            require(cover.traces and all(Path(t).exists() for t in cover.traces), job)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    args = ap.parse_args()
    root = args.root.resolve()
    out = []
    updates = read(root / "trial23/recheck.json")
    for stage, folder in (("initial", "families23"), ("supplement", "extra23")):
        manifest = read(root / folder / "results.json")
        for entry in manifest:
            key = entry["family"]
            group = Path(key) / ("mutation" if entry["mutation"] else "control")
            sub = group / entry["style"]
            work = root / folder / sub
            require(digest(work / "dut.sv") == entry["sha256"], sub)
            if entry.get("equiv"):
                log = (work.parent / "check.log").read_text()
                require("Equivalence successfully proven!" in log, sub)
            if entry["jasper"]["complete"]:
                tcl = (work / "jasper/run.tcl").read_text()
                require(f"analyze -sv12 {work}/dut.sv" in tcl and (work / "jasper/summary.rpt").is_file(), sub)
            delta = {}
            for mode in ("standard", "extended"):
                delta[mode] = check_model(work / mode, entry[mode], entry)
            trial, = [r for r in updates if r["sha256"] == entry["sha256"] and r["stage"] == stage]
            delta["trial"] = check_model(root / "trial23" / stage / sub, trial["trial"], entry)
            out.append(dict(stage=stage, path=str(sub), delta=delta))
    for case in read(root / "common23/matched.json"):
        work = root / "common23" / case["case"]
        require(case["model"] == digest(work / "matched.sv"), work)
        require(case["source"] == digest(root / "paired23" / case["case"] / "channel.sv"), work)
        for t in ("prove", "cover"):
            require(case["model"] == digest(work / f"job_{t}/src/matched.sv"), work)
    for name in ["ofcdc", "jasper"]:
        docs = [read(p) for p in (root / "benchmarks/results").glob("*/" + name + ".json")]
        require(len(docs) == 19 and all(len(d["runs"]) == 2 and
                all(r["raw"]["returncode"] == 0 for r in d["runs"]) for d in docs), name)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
