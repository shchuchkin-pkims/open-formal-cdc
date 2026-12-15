#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Recompute all compact paper summaries from primary JSON without solvers."""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
from pathlib import Path

from common import write_json, write_jsonl
from crt_pair import paired_counts
from report import automation_totals
from scaling import _median


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def audit_totals(rows: list[dict]) -> dict:
    truth = lambda value: value is True or value == "True"
    return {"rows": len(rows), "positive": sum(truth(r["positive"]) for r in rows),
            "unjustified_positive": sum(truth(r["positive"]) and not truth(r["positive_valid"]) for r in rows),
            "verdict_mismatches": sum(not truth(r["consistent"]) for r in rows),
            "missing_raw_evidence": sum(not truth(r["raw_proof_cover_complete"]) for r in rows),
            "cycles": sum(bool(r["cycles"]) for r in rows),
            "unknown_names": sum(bool(r["unknown_names"]) for r in rows),
            "audit_failures": sum(not truth(r["audit_ok"]) for r in rows)}


def _close(actual, expected, tolerance=1e-6):
    if isinstance(expected, float) or isinstance(actual, float):
        return math.isclose(float(actual), float(expected), rel_tol=tolerance, abs_tol=tolerance)
    return actual == expected


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", type=Path, required=True)
    args = ap.parse_args()
    run_dir = args.run_dir.resolve()
    checks = []

    merged = read_jsonl(run_dir / "crt" / "paired" / "cases_merged.jsonl")
    expected_paired = paired_counts(merged)
    actual_paired = json.loads((run_dir / "crt" / "paired" / "paired_summary.json").read_text())["all"]
    for key, value in expected_paired.items():
        checks.append({"check": f"paired.{key}", "expected": value, "actual": actual_paired[key],
                       "ok": _close(actual_paired[key], value)})

    automation_records = json.loads((run_dir / "automation" / "automation_records.json").read_text())
    totals = automation_totals(automation_records)["all"]
    automation_rows = list(csv.DictReader((run_dir / "automation" / "automation.csv").open(encoding="utf-8")))
    for mode in ("A", "H"):
        expected = sum(sum(f["detected"] is True for f in r["faults"]) for r in automation_records if r["mode"] == mode)
        actual = sum(int(r["faults_found"]) for r in automation_rows if r["mode"] == mode)
        checks.append({"check": f"automation.found_{mode}", "expected": expected, "actual": actual,
                       "ok": expected == actual})
    for key in ("structural_crossings", "crossings_with_auto", "auto_checks", "explicit_checks"):
        expected = totals[key]
        mode = "A" if key in ("structural_crossings", "crossings_with_auto") else "H"
        actual = sum(int(r[key]) for r in automation_rows if r["mode"] == mode)
        checks.append({"check": f"automation.{key}", "expected": expected, "actual": actual,
                       "ok": expected == actual})

    directed_summary = json.loads((run_dir / "directed" / "directed_summary.json").read_text())
    fault_rows = list(csv.DictReader((run_dir / "directed" / "directed_faults.csv").open(encoding="utf-8")))
    detected = sum(r["detected"] == "True" for r in fault_rows)
    checks.append({"check": "directed.detected", "expected": detected,
                   "actual": directed_summary["faults_detected"], "ok": detected == directed_summary["faults_detected"]})
    time_rows = list(csv.DictReader((run_dir / "directed" / "time_models.csv").open(encoding="utf-8")))
    common = [r for r in time_rows if r["common_models"] == "True"]
    agree = sum(r["agree"] == "True" for r in common)
    checks.append({"check": "time_models.agree", "expected": agree,
                   "actual": directed_summary["agree"], "ok": agree == directed_summary["agree"]})
    checks.append({"check": "time_models.common", "expected": len(common),
                   "actual": directed_summary["common_checks"], "ok": len(common) == directed_summary["common_checks"]})

    scaling_records = json.loads((run_dir / "scaling_v2" / "scaling_records.json").read_text())
    median_rows = list(csv.DictReader((run_dir / "scaling_v2" / "scaling_medians.csv").open(encoding="utf-8")))
    for row in median_rows:
        selected = [r for r in scaling_records if r["case"] == row["case"] and r["status"] == "completed"]
        for key in ("seconds_frontend", "seconds_structural", "seconds_formal_and_report", "seconds_total",
                    "process_peak_rss_kib"):
            expected = _median(selected, key)
            actual = float(row[key])
            checks.append({"check": f"scaling.{row['case']}.{key}", "expected": expected, "actual": actual,
                           "ok": _close(actual, expected)})

    audit_rows = list(csv.DictReader((run_dir / "audit" / "audit.csv").open(encoding="utf-8")))
    expected_audit = audit_totals(audit_rows)
    actual_audit = json.loads((run_dir / "audit" / "audit_summary.json").read_text())
    for key, value in expected_audit.items():
        checks.append({"check": f"audit.{key}", "expected": value, "actual": actual_audit[key],
                       "ok": value == actual_audit[key]})

    case_records = []
    for record in automation_records:
        case_records.append({"dataset": "automation", "case": record["case"], "mode": record["mode"],
                             "status": record["status"], "results": record.get("results"),
                             "provenance": record.get("provenance")})
    for row in merged:
        case_records.append({"dataset": "crt", "case": row["case_id"], "mode": "S/F",
                             "status": "completed" if row["eligible"] else "missing_netlist",
                             "transition": row["transition"], "results": row["F"].get("formal", {}).get("evidence_dir")})
    for row in csv.DictReader((run_dir / "directed" / "directed.csv").open(encoding="utf-8")):
        case_records.append({"dataset": "directed", "case": row["case"], "status": row["status"],
                             "seconds_median": row["seconds_median"], "results": row["normalized"]})
    for record in scaling_records:
        case_records.append({"dataset": "scaling", "case": record["case"], "run": record["run"],
                             "status": record["status"], "results": record.get("results"),
                             "peak_rss_kib": record.get("process_peak_rss_kib")})
    crux = json.loads((run_dir / "crux" / "results.json").read_text())
    for record in crux["cases"]:
        case_records.append({"dataset": "crux", "case": record["case"], "status": record["ok"],
                             "expected": record["expected"], "additional": record["additional"]})
    for record in json.loads((run_dir / "handshake" / "handshake_records.json").read_text()):
        case_records.append({"dataset": "handshake", "case": record["mode"], "results": record["results"]})
    write_jsonl(run_dir / "cases.jsonl", case_records)
    crossing_records = [{"dataset": row["dataset"], "case": row["case"], "variant": row["variant"],
                         "crossing": row["crossing"], "reported_verdict": row["reported_verdict"],
                         "expected_verdict": row["expected_verdict"], "audit_ok": row["audit_ok"],
                         "checks": row["checks"], "dependencies": row["dependencies"],
                         "issues": row["issues"], "evidence": row["evidence"]} for row in audit_rows]
    write_jsonl(run_dir / "crossings.jsonl", crossing_records)
    identifiers = [(r["dataset"], r["case"], r.get("mode"), r.get("run")) for r in case_records]
    checks.append({"check": "cases.unique_ids", "expected": len(identifiers), "actual": len(set(identifiers)),
                   "ok": len(identifiers) == len(set(identifiers))})
    crossing_ids = [(r["dataset"], r["case"], r["variant"], r["crossing"]) for r in crossing_records]
    checks.append({"check": "crossings.unique_ids", "expected": len(crossing_ids), "actual": len(set(crossing_ids)),
                   "ok": len(crossing_ids) == len(set(crossing_ids))})

    copies = {"automation/automation.csv": "automation.csv", "crt/paired/paired.csv": "paired.csv",
              "crt/paired/per_rule.csv": "per_rule.csv", "crt/paired/changed_cases.csv": "changed_cases.csv",
              "directed/directed.csv": "directed.csv", "directed/time_models.csv": "time_models.csv",
              "scaling_v2/scaling.csv": "scaling.csv", "audit/audit.csv": "audit.csv"}
    for source, target in copies.items():
        shutil.copy2(run_dir / source, run_dir / target)
    ok = all(check["ok"] for check in checks)
    write_json(run_dir / "recompute.json", {"ok": ok, "checks": checks,
                                            "cases": len(case_records), "crossings": len(crossing_records)})
    print(json.dumps({"ok": ok, "checks": len(checks), "failed": [c for c in checks if not c["ok"]]}, indent=2))
    return int(not ok)


if __name__ == "__main__":
    raise SystemExit(main())
