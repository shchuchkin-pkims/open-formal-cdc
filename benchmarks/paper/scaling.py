#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Measure cdc_array runtime and process-group memory over fresh repetitions."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))

from common import file_manifest, run_with_memory, write_csv, write_json  # noqa: E402

CASES = ("cdc_array/small", "cdc_array/base", "cdc_array/large")


def _median(records: list[dict], key: str):
    values = [r[key] for r in records if r.get(key) is not None]
    return statistics.median(values) if values else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--case", action="append", choices=CASES)
    args = ap.parse_args()
    if args.repeat < 1:
        ap.error("--repeat must be positive")
    run_dir = args.run_dir.resolve()
    records = []
    for case in args.case or CASES:
        for index in range(args.repeat):
            work = run_dir / "work" / case.replace("/", "__") / f"run_{index + 1}"
            log = run_dir / "logs" / case.replace("/", "__") / f"run_{index + 1}.log"
            command = [sys.executable, str(ROOT / "benchmarks" / "paper" / "scaling_worker.py"),
                       "--case", case, "--work", str(work), "--parallel", str(args.parallel)]
            measured = run_with_memory(command, ROOT, log, args.timeout)
            path = work / "measurement.json"
            worker = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            record = {"case": case, "run": index + 1, "parallel": args.parallel,
                      **worker, **{f"process_{k}": v for k, v in measured.items() if k != "command"},
                      "memory_samples": measured["memory_samples"], "memory_method": measured["memory_method"],
                      "log": str(log)}
            records.append(record)
            print(f"{case} run {index + 1}: {record.get('status')}, "
                  f"{measured['seconds']:.2f} s, {measured['peak_rss_kib']} KiB", flush=True)
    write_json(run_dir / "scaling_records.json", records)
    fields = ["case", "run", "parallel", "status", "crossings", "structural_crossings", "unique_checks",
              "unique_checks_including_service", "unresolved", "unresolved_denominator",
              "seconds_frontend", "seconds_structural", "seconds_formal_and_report", "seconds_total",
              "process_seconds", "process_peak_rss_kib", "memory_samples", "memory_method",
              "prove_engine", "cover_engine", "timeout", "log"]
    rows = [{key: record.get(key, "") for key in fields} for record in records]
    write_csv(run_dir / "scaling.csv", fields, rows)
    medians = []
    for case in args.case or CASES:
        selected = [r for r in records if r["case"] == case and r["status"] == "completed"]
        row = {"case": case, "completed_runs": len(selected), "planned_runs": args.repeat,
               "parallel": args.parallel}
        for key in ("crossings", "structural_crossings", "unique_checks", "unique_checks_including_service",
                    "unresolved", "unresolved_denominator", "seconds_frontend", "seconds_structural",
                    "seconds_formal_and_report", "seconds_total", "process_peak_rss_kib"):
            row[key] = _median(selected, key)
        row["peak_rss_max_kib"] = max((r["process_peak_rss_kib"] for r in selected), default=None)
        row["seconds_runs"] = ";".join(f"{r['seconds_total']:.6f}" for r in selected)
        row["memory_runs_kib"] = ";".join(str(r["process_peak_rss_kib"]) for r in selected)
        medians.append(row)
    write_csv(run_dir / "scaling_medians.csv",
              ["case", "completed_runs", "planned_runs", "parallel", "crossings", "structural_crossings",
               "unique_checks", "unique_checks_including_service", "unresolved", "unresolved_denominator",
               "seconds_frontend", "seconds_structural", "seconds_formal_and_report", "seconds_total",
               "seconds_runs", "process_peak_rss_kib", "peak_rss_max_kib", "memory_runs_kib"], medians)
    audit_runs = [{"dataset": "scaling", "case": f"{r['case']}/run_{r['run']}",
                   "dir": str(run_dir / "work" / r["case"].replace("/", "__") / f"run_{r['run']}" / "ofcdc")}
                  for r in records if r["status"] == "completed"]
    write_json(run_dir / "audit_runs.json", audit_runs)
    write_json(run_dir / "scaling_manifest.json", {
        "repeat": args.repeat, "parallel": args.parallel,
        "memory_method": "maximum sampled sum of instantaneous VmRSS over the process group; not a sum of maxima",
        "errors": [{"case": r["case"], "run": r["run"], "error": r.get("error", "missing measurement")}
                   for r in records if r["status"] != "completed"],
        "files": file_manifest(run_dir, [run_dir / "scaling.csv", run_dir / "scaling_medians.csv",
                                        run_dir / "scaling_records.json", run_dir / "audit_runs.json"])})
    return int(any(r["status"] != "completed" for r in records))


if __name__ == "__main__":
    raise SystemExit(main())
