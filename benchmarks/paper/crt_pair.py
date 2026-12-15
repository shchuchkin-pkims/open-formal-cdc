#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Independently recompute paired structural/formal CRT metrics from JSONL."""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

from common import file_manifest, write_csv, write_json, write_jsonl

RULES = ("CDC-001", "CDC-003", "CDC-004", "CDC-005", "CDC-006", "CDC-012", "CDC-017", "CDC-024")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def counters(record: dict) -> tuple[collections.Counter, collections.Counter]:
    expected = collections.Counter(e["rule"] for e in record["expected_supported"])
    observed = collections.Counter(e["rule"] for e in record["observed"])
    expected_lines = collections.Counter((e["rule"], e.get("line")) for e in record["expected_supported"])
    observed_lines = collections.Counter((e["rule"], e.get("line")) for e in record["observed"])
    return expected, observed, expected_lines, observed_lines


def exact(record: dict) -> tuple[bool, bool]:
    if not record["build"]["netlist_exists"]:
        return False, False
    expected, observed, expected_lines, observed_lines = counters(record)
    return expected == observed, expected_lines == observed_lines


def rule_metrics(records: list[dict], mode: str) -> list[dict]:
    rows = []
    for rule in RULES:
        tp = fp = fn = 0
        for record in records:
            expected = collections.Counter(e["rule"] for e in record["expected_supported"] if e["rule"] == rule)
            observed = collections.Counter(e["rule"] for e in record["observed"] if e["rule"] == rule)
            matched = sum((expected & observed).values())
            tp += matched
            fp += sum(observed.values()) - matched
            fn += sum(expected.values()) - matched
        rows.append({"mode": mode, "rule": rule, "tp": tp, "fp": fp, "fn": fn,
                     "precision": tp / (tp + fp) if tp + fp else "NA",
                     "recall": tp / (tp + fn) if tp + fn else "NA"})
    return rows


def paired_counts(rows: list[dict]) -> dict:
    counts = {key: sum(row["transition"] == key for row in rows) for key in "abcd"}
    total = sum(counts.values())
    s = counts["a"] + counts["c"]
    f = counts["a"] + counts["b"]
    return {**counts, "N": total, "S_exact": s, "F_exact": f,
            "delta_pp": 100 * (counts["b"] - counts["c"]) / total if total else "NA"}


def _change_reason(record: dict, change: dict) -> str:
    name = change["name"]
    formal = record["F"].get("formal") or {}
    verdict = (formal.get("verdicts") or {}).get(name)
    structure = next((x for x in record["F"]["structure_crossings"] if x["name"] == name), {})
    scheme = structure.get("scheme")
    if scheme == "ndff_bus":
        if verdict == "safe":
            return "ndff_bus: safe removes CDC-004"
        if verdict == "safe_assuming":
            return "ndff_bus: safe_assuming retains CDC-004"
        if verdict is None:
            return "ndff_bus: missing verdict retains CDC-004"
        return f"ndff_bus: verdict {verdict} retains CDC-004"
    if scheme == "gray_bus":
        return f"gray_bus: verdict {verdict}; CDC-004 is present only for unsafe"
    if scheme == "mux_enable":
        return f"mux_enable: verdict {verdict}; CDC-012 is present only for unsafe"
    return f"structural branch {scheme or 'unknown'}; formal verdict {verdict or 'not run'}"


def merge_records(s_records: list[dict], f_records: list[dict]) -> list[dict]:
    s_by_id = {r["case_id"]: r for r in s_records}
    f_by_id = {r["case_id"]: r for r in f_records}
    if set(s_by_id) != set(f_by_id):
        raise ValueError("S/F case IDs differ")
    merged = []
    for case_id in sorted(s_by_id):
        s, f = s_by_id[case_id], f_by_id[case_id]
        for field in ("rtl_sha256", "sdc_sha256", "copied_rtl_sha256", "netlist_sha256"):
            if s[field] != f[field]:
                raise ValueError(f"{case_id}: S/F input mismatch in {field}")
        if s["expected_all"] != f["expected_all"] or s["expected_supported"] != f["expected_supported"]:
            raise ValueError(f"{case_id}: S/F oracle mismatch")
        s_exact, s_lines = exact(s)
        f_exact, f_lines = exact(f)
        transition = "a" if s_exact and f_exact else "b" if f_exact else "c" if s_exact else "d"
        formal = f.get("formal") or {}
        merged.append({"case_id": case_id, "top": f["top"], "S": s, "F": f,
                       "S_exact": s_exact, "F_exact": f_exact,
                       "S_exact_lines": s_lines, "F_exact_lines": f_lines,
                       "transition": transition, "selected": bool(formal.get("selected")),
                       "nonempty_oracle": bool(f["expected_supported"]),
                       "eligible": bool(f["build"]["netlist_exists"]),
                       "semantic_netlist_match": formal.get("netlists_semantically_match"),
                       "crossing_names_match": formal.get("crossing_names_match"),
                       "frontend_repeated": formal.get("frontend_repeated", False)})
    return merged


def change_records(merged: list[dict]) -> list[dict]:
    changes = []
    for row in merged:
        _, _, _, s_lines = counters(row["S"])
        _, _, _, f_lines = counters(row["F"])
        s_rules = collections.Counter(e["rule"] for e in row["S"]["observed"])
        f_rules = collections.Counter(e["rule"] for e in row["F"]["observed"])
        if s_rules == f_rules and s_lines == f_lines:
            continue
        names = {(e["rule"], e["name"]) for e in row["S"]["observed"] + row["F"]["observed"]}
        details = []
        for rule, name in sorted(names):
            s_entries = [e for e in row["S"]["observed"] if e["rule"] == rule and e["name"] == name]
            f_entries = [e for e in row["F"]["observed"] if e["rule"] == rule and e["name"] == name]
            s_count, f_count = len(s_entries), len(f_entries)
            s_name_lines = collections.Counter(e.get("line") for e in s_entries)
            f_name_lines = collections.Counter(e.get("line") for e in f_entries)
            if s_count == f_count and s_name_lines == f_name_lines:
                continue
            change = {"rule": rule, "name": name, "S_count": s_count, "F_count": f_count,
                      "S_lines": dict(s_name_lines), "F_lines": dict(f_name_lines)}
            change["explanation"] = _change_reason(row, change)
            details.append(change)
        changes.append({"case_id": row["case_id"], "S_exact": row["S_exact"], "F_exact": row["F_exact"],
                        "transition": row["transition"], "selected": row["selected"], "changes": details})
    return changes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--S", dest="s_dir", type=Path, required=True)
    ap.add_argument("--F", dest="f_dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    merged = merge_records(read_jsonl(args.s_dir / "cases.jsonl"), read_jsonl(args.f_dir / "cases.jsonl"))
    args.out.mkdir(parents=True, exist_ok=True)
    write_jsonl(args.out / "cases_merged.jsonl", merged)
    paired_rows = [{"case_id": r["case_id"], "top": r["top"], "S_exact": r["S_exact"],
                    "F_exact": r["F_exact"], "S_exact_lines": r["S_exact_lines"],
                    "F_exact_lines": r["F_exact_lines"], "transition": r["transition"],
                    "selected": r["selected"], "eligible": r["eligible"],
                    "nonempty_oracle": r["nonempty_oracle"],
                    "semantic_netlist_match": r["semantic_netlist_match"],
                    "crossing_names_match": r["crossing_names_match"],
                    "frontend_repeated": r["frontend_repeated"]} for r in merged]
    fields = ["case_id", "top", "S_exact", "F_exact", "S_exact_lines", "F_exact_lines", "transition",
              "selected", "eligible", "nonempty_oracle", "semantic_netlist_match", "crossing_names_match",
              "frontend_repeated"]
    write_csv(args.out / "paired.csv", fields, paired_rows)
    per_rule = rule_metrics([r["S"] for r in merged], "S") + rule_metrics([r["F"] for r in merged], "F")
    write_csv(args.out / "per_rule.csv", ["mode", "rule", "tp", "fp", "fn", "precision", "recall"], per_rule)
    changes = change_records(merged)
    change_rows = []
    for change in changes:
        for detail in change["changes"]:
            change_rows.append({"case_id": change["case_id"], "S_exact": change["S_exact"],
                                "F_exact": change["F_exact"], "transition": change["transition"],
                                "selected": change["selected"], **detail})
    write_csv(args.out / "changed_cases.csv",
              ["case_id", "S_exact", "F_exact", "transition", "selected", "rule", "name",
               "S_count", "F_count", "S_lines", "F_lines", "explanation"], change_rows)
    subgroups = {"all": merged,
                 "selected": [r for r in merged if r["selected"]],
                 "nonempty_oracle": [r for r in merged if r["nonempty_oracle"]],
                 "eligible": [r for r in merged if r["eligible"]]}
    summary = {name: paired_counts(rows) for name, rows in subgroups.items()}
    summary["empty_oracle"] = {"cases": sum(not r["nonempty_oracle"] for r in merged),
                               "S_exact": sum(not r["nonempty_oracle"] and r["S_exact"] for r in merged),
                               "F_exact": sum(not r["nonempty_oracle"] and r["F_exact"] for r in merged)}
    summary["exact_lines"] = {"S": sum(r["S_exact_lines"] for r in merged),
                              "F": sum(r["F_exact_lines"] for r in merged)}
    summary["input_issues"] = [{"case_id": r["case_id"], "semantic_netlist_match": r["semantic_netlist_match"],
                                "crossing_names_match": r["crossing_names_match"]}
                               for r in merged if r["selected"] and
                               (r["semantic_netlist_match"] is False or r["crossing_names_match"] is False)]
    write_json(args.out / "paired_summary.json", summary)
    write_json(args.out / "pair_manifest.json", {
        "cases": len(merged), "changed_finding_cases": len(changes),
        "files": file_manifest(args.out, [args.out / "paired.csv", args.out / "per_rule.csv",
                                         args.out / "changed_cases.csv", args.out / "paired_summary.json",
                                         args.out / "cases_merged.jsonl"])})
    print(json.dumps(summary["all"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
