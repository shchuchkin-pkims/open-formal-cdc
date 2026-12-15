# SPDX-License-Identifier: Apache-2.0
"""Compare conservative mux warnings with formal decisions on the same paths."""
import argparse
from collections import Counter
from pathlib import Path

from common import write_csv, write_json
from crt_pair import merge_records, read_jsonl
from strict_audit import audit_run

RULE = "CDC-012"


def mux_candidates(case):
    paths = [x for x in case["structure_crossings"]
             if x["scheme"] == "mux_enable" and x["logic"] != "latch"]
    if len({x["name"] for x in paths}) != len(paths) or any(x["src_line"] is None for x in paths):
        raise ValueError("Missing source line or duplicate path")
    return paths


def score(expected, observed):
    return dict(tp=sum((expected & observed).values()), fp=sum((observed - expected).values()),
                fn=sum((expected - observed).values()))


def analyze(root):
    s, f = [read_jsonl(root / mode / "cases.jsonl") for mode in "SF"]
    pairs = merge_records(s, f)
    if not pairs or len(pairs) != len(s) or len(pairs) != len(f):
        raise ValueError("Empty or duplicate inputs")
    cases, paths = [], []
    totals = {key: Counter() for key in ("S", "S_plus", "F_012", "F")}
    for row in pairs:
        a, b, name = row["S"], row["F"], row["case_id"]
        if not row["eligible"] or not a["build"]["netlist_exists"] or mux_candidates(a) != mux_candidates(b):
            raise ValueError(name)
        if row["selected"]:
            if not row["semantic_netlist_match"] or not row["crossing_names_match"]:
                raise ValueError(name)
            audits = audit_run(root / "F" / name)
            if not audits or any(not x["audit_ok"] for x in audits):
                raise ValueError(f"Inconsistent evidence: {name}")
        truth = Counter((x["rule"], x.get("line")) for x in a["expected_supported"])
        base, full = [Counter((x["rule"], x.get("line")) for x in r["observed"]) for r in (a, b)]
        if any(k[0] == RULE for k in base):
            raise ValueError("Structural baseline already emits CDC-012")
        conservative, formal = base.copy(), base.copy()
        candidates = mux_candidates(a)
        for x in candidates:
            key = RULE, x["src_line"]
            verdict = b["formal"]["verdicts"][x["name"]]
            if verdict not in {"safe", "unsafe"} or not row["selected"]:
                raise ValueError(f"Undecided path in {name}")
            match, = [v for v in audits if v["crossing"] == x["name"]]
            if match["reported_verdict"] != verdict:
                raise ValueError(f"Export mismatch in {name}")
            conservative[key] += 1
            if verdict == "unsafe":
                formal[key] += 1
            paths.append(dict(case=name, path=x["name"], line=key[1], expected_at_line=truth[key],
                              verdict=verdict, checks=match["checks"]))
        def mux(counter):
            return Counter({k: n for k, n in counter.items() if k[0] == RULE})
        if mux(formal) != mux(full):
            raise ValueError(f"Rule mismatch in {name}")
        record = dict(case=name, candidates=len(candidates))
        for mode, values in zip(totals, (base, conservative, formal, full)):
            totals[mode].update(score(mux(truth), mux(values)))
            totals[mode]["exact"] += int(values == truth)
            totals[mode]["exact_candidates"] += int(bool(candidates) and values == truth)
            record[mode] = values == truth
        cases.append(record)
    return cases, paths, totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    cases, paths, totals = analyze(args.root)
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output / "cases.csv", list(cases[0]), cases)
    write_csv(args.output / "paths.csv", ["case", "path", "line", "expected_at_line", "verdict", "checks"], paths)
    write_json(args.output / "summary.json", dict(cases=len(cases), paths=len(paths), scores=totals))
