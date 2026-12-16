#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reproduce the paper's aggregate tables using saved reports, without EDA tools."""
import csv
import hashlib
import json
from pathlib import Path
import argparse
from collections import Counter


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def read(p):
    return json.loads(p.read_text())


def outcome(item):
    if "error" in item:
        return "error"
    names = [name for name in item["checks"] if name.startswith("en_")]
    if not names:
        return "absent"
    name, = names
    audit, = [r for r in item["audit"] if r["check"] == name]
    if audit["errors"] or audit.get("next_state") != "match":
        return "unverified"
    models = item["checks"][name]
    require(set(models) == {"ticks", "clk2ff"}, name)
    if all(r["status"] == "proven" and r["prove"] == r["cover"] == "PASS" and
           r["reached"] == ["c_capture", "c_data_change"] for r in models.values()):
        return "proven"
    if all(r["status"] == "cex" and r["prove"] == "FAIL" and r.get("trace")
           and r.get("step") is not None for r in models.values()):
        return "cex"
    return "unresolved"


def native(item):
    if not item["complete"]:
        return "error"
    # Each fixture contains a single 8-bit data crossing.
    hits = [r for r in item["properties"] if r["name"].endswith("_datapath_stable")]
    if not hits:
        return "absent"
    hit, = hits
    return hit["status"]


def fold(rows):
    results = []
    for i in range(0, len(rows), 4):
        for j in (0, 1):
            a, b = rows[i+j], rows[i+j+2]
            require(a["family"] == b["family"] and a["style"] == b["style"]
                    and not a["mutation"] and b["mutation"] and a["sha256"] != b["sha256"], a["family"])
            eq = all(x.get("equiv") for x in (a, b)) if j else None
            result = dict(family=a["family"], style=a["style"], equivalent=eq)
            for mode in ("standard", "extended", "trial", "jasper"):
                fun = native if mode == "jasper" else outcome
                result[mode] = [fun(r[mode]) for r in (a, b)]
            results.append(result)
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    root = args.root
    directed = read(root / "benchmarks/results/summary.json")["rtl_pairs"]
    with (root / "auto23/automation.csv").open() as f:
        raw = list(csv.DictReader(f))
    require(len(raw) == 38 and all(r["status"] == "completed" for r in raw), "automation")
    counts = {mode: {key: sum(int(r[key]) for r in raw if r["mode"] == mode)
                     for key in ("structural_crossings", "crossings_with_auto", "auto_checks",
                                 "explicit_checks", "faults_found")} for mode in ("A", "H")}
    pairs = read(root / "paired23/pairs.json")
    require(len(pairs) == 12 and all(r["pass"] for r in pairs), "fixture")
    matched = read(root / "common23/matched.json")
    require(len(matched) == 8, "FPV")
    for report, fixture in zip(matched, pairs[:8], strict=True):
        require(report["source"] == fixture["rtl"] and report["validated"]
                and report["case"] == fixture["case"], report["case"])
    families = {}
    trial = read(root / "trial23/recheck.json")
    require(len(trial) == 40, "decoder")
    for stage, folder in (("initial", "families23"), ("supplement", "extra23")):
        rows = read(root / folder / "results.json")
        frozen = read(root / folder / "frozen.json")
        for row, original, update in zip(rows, frozen, [x for x in trial if x["stage"] == stage], strict=True):
            require(all(row[k] == v == update[k] for k, v in original.items()), "input changed")
            row["trial"] = update["trial"]
        families[stage] = fold(rows)
    # Keep the initial diagnostics in the report. Use the syntax-only copies
    # for the later position experiment.
    bits = read(root / "bits23/bits.json")
    require(len(bits) == 99, "bit sweep")
    bit_rows = []
    for name, width in sorted({(r["family"], r["width"]) for r in bits}):
        sample = [r for r in bits if (r["family"], r["width"]) == (name, width)]
        require([r["bit"] for r in sample] == [None, *(range(8) if width == 8 else (0, width-1))], name)
        good = sample[0]["status"]
        evidence = [r["bit"] for r in sample[1:] if r["status"] == "cex"
                    and set(r["models"]) == {"ticks", "clk2ff"}
                    and all(m["delta"] == 1 << r["bit"] and m["trace"] for m in r["models"].values())]
        bit_rows.append(dict(family=name, width=width, control=good, positions=evidence,
                             counts=dict(Counter(x["status"] for x in sample[1:])),
                             discriminated=len(evidence) if good == "proven" else 0))
    result = dict(version="e34857376160fd605a641af834f999cb79b84522",
                  directed=directed, automation=counts, paired=matched,
                  external=families, bits=bit_rows)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(hashlib.sha256(args.output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
