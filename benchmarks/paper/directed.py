#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Run fresh directed repetitions and compare time models on common checks."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from open_formal_cdc.compare import score_fault  # noqa: E402
from common import file_manifest, write_csv, write_json  # noqa: E402


def _runner():
    spec = importlib.util.spec_from_file_location("paper_directed_runner", ROOT / "benchmarks" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _score(case: dict, suite: dict, result: dict, baseline: dict | None) -> list[dict]:
    records = []
    for fault_id in case["faults"]:
        fault = dict(suite["faults"][fault_id])
        fault["id"] = fault_id
        scored = score_fault(case, fault, "ofcdc", result)
        run_scores = [score_fault(case, fault, "ofcdc", {"runs": [run]}) for run in result["runs"]]
        scored["run_detections"] = [r["detected"] for r in run_scores]
        if len(set(scored["run_detections"])) > 1:
            scored["detected"] = False
            scored["reason"] = "unstable verdict across repeated runs"
        if baseline is not None and case["variant"] != "base":
            control = score_fault(case, fault, "ofcdc", baseline)
            scored["baseline_evidence"] = control["evidence"]
            if scored["detected"] and control["detected"]:
                scored["detected"] = False
                scored["reason"] = "signature also fires on the known-good control"
        scored["id"] = fault_id
        scored["claim"] = fault.get("claim", "sufficient_condition"
                                      if fault["class"] in ("glitch", "reconvergence") else "property")
        records.append(scored)
    return records


def _time_model_rows(case: dict, result: dict) -> list[dict]:
    rows = []
    for run in result["runs"]:
        for outcome in run["raw"]["results"]:
            models = {m["model"]: m for m in outcome["models"]}
            common = all(name in models for name in ("ticks", "clk2ff"))
            rows.append({"case": case["id"], "run": run["run"], "variant": outcome["variant"],
                         "check": outcome["check"], "template": outcome["template"], "kind": outcome["kind"],
                         "overall": outcome["status"], "ticks": models.get("ticks", {}).get("status", "not_run"),
                         "clk2ff": models.get("clk2ff", {}).get("status", "not_run"),
                         "common_models": common,
                         "agree": models["ticks"]["status"] == models["clk2ff"]["status"] if common else None,
                         "ticks_step": models.get("ticks", {}).get("step"),
                         "clk2ff_step": models.get("clk2ff", {}).get("step"),
                         "ticks_seconds": models.get("ticks", {}).get("seconds"),
                         "clk2ff_seconds": models.get("clk2ff", {}).get("seconds"),
                         "evidence": json.dumps({name: models[name].get("trace") for name in models})})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--case", action="append")
    args = ap.parse_args()
    if args.repeat < 1:
        ap.error("--repeat must be positive")
    run_dir = args.run_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    runner = _runner()
    runner.BUILD = run_dir / "build"
    runner.RESULTS = run_dir / "normalized"
    os.environ["OFCDC_PROVENANCE"] = "1"
    suite = runner.load_suite()
    cases = [case for case in suite["cases"] if not args.case or case["id"] in args.case]
    results = {}
    for case in cases:
        result = runner.execute(case, "ofcdc", args.repeat, args.timeout)
        results[case["id"]] = result
        write_json(run_dir / "records" / f"{case['id'].replace('/', '__')}.json", result)

    case_rows = []
    fault_rows = []
    time_rows = []
    for case in cases:
        result = results[case["id"]]
        baseline = results.get(f"{case['example']}__base")
        faults = _score(case, suite, result, baseline)
        detected = sum(f["detected"] is True for f in faults)
        case_rows.append({"case": case["id"], "status": result["status"],
                          "seconds_runs": ";".join(f"{r['seconds']:.6f}" for r in result["runs"]),
                          "seconds_median": result["seconds"], "faults_known": len(faults),
                          "faults_found": detected,
                          "expected_failures": sum(o["ok"] is False for run in result["runs"]
                                                   for o in run["raw"]["results"]),
                          "source_sha256": result["source_sha256"],
                          "normalized": f"normalized/{case['id'].replace('/', '__')}/ofcdc.json"})
        for fault in faults:
            fault_rows.append({"case": case["id"], "fault": fault["id"], "claim": fault["claim"],
                               "detected": fault["detected"], "evidence": ";".join(fault["evidence"]),
                               "reason": fault["reason"],
                               "run_detections": ";".join(str(x) for x in fault["run_detections"]),
                               "baseline_evidence": ";".join(fault.get("baseline_evidence", []))})
        time_rows.extend(_time_model_rows(case, result))
    write_csv(run_dir / "directed.csv",
              ["case", "status", "seconds_runs", "seconds_median", "faults_known", "faults_found",
               "expected_failures", "source_sha256", "normalized"], case_rows)
    write_csv(run_dir / "directed_faults.csv",
              ["case", "fault", "claim", "detected", "evidence", "reason", "run_detections",
               "baseline_evidence"], fault_rows)
    write_csv(run_dir / "time_models.csv",
              ["case", "run", "variant", "check", "template", "kind", "overall", "ticks", "clk2ff",
               "common_models", "agree", "ticks_step", "clk2ff_step", "ticks_seconds", "clk2ff_seconds",
               "evidence"], time_rows)
    common = [r for r in time_rows if r["common_models"]]
    summary = {"cases": len(case_rows), "repeat": args.repeat,
               "faults_detected": sum(r["faults_found"] for r in case_rows),
               "faults_known": sum(r["faults_known"] for r in case_rows),
               "total_median_seconds": sum(r["seconds_median"] or 0 for r in case_rows),
               "common_checks": len(common), "agree": sum(r["agree"] for r in common),
               "disagree": sum(not r["agree"] for r in common),
               "non_common_checks_excluded": len(time_rows) - len(common),
               "agreement_is_not_equivalence": True}
    write_json(run_dir / "directed_summary.json", summary)
    audit_runs = []
    for case in cases:
        for index in range(args.repeat):
            work = run_dir / "build" / case["id"].replace("/", "__") / f"run_{index + 1}" / "ofcdc"
            audit_runs.append({"dataset": "directed", "case": f"{case['id']}/run_{index + 1}", "dir": str(work)})
    write_json(run_dir / "audit_runs.json", audit_runs)
    normalized_files = list((run_dir / "normalized").glob("*/ofcdc.json"))
    write_json(run_dir / "directed_manifest.json", {
        "repeat": args.repeat, "fresh_results": True, "commercial_results_included": False,
        "normalized_files": file_manifest(run_dir / "normalized", normalized_files),
        "files": file_manifest(run_dir, [run_dir / "directed.csv", run_dir / "directed_faults.csv",
                                        run_dir / "time_models.csv", run_dir / "directed_summary.json",
                                        run_dir / "audit_runs.json"])})
    print(json.dumps(summary, indent=2))
    return int(any(r["status"] != "completed" for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
