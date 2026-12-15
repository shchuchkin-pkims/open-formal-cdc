#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Worker for one isolated scaling repetition (called by scaling.py)."""

from __future__ import annotations

import argparse
import collections
import importlib.util
import json
import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from common import write_json  # noqa: E402


def structure_variant(case: dict, verdicts: list[dict]) -> str:
    return verdicts[0]["variant"] if verdicts else case["variant"]


def _runner():
    spec = importlib.util.spec_from_file_location("paper_large_runner", ROOT / "benchmarks" / "large" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--parallel", type=int, default=4)
    args = ap.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    measurement = {"case": args.case, "parallel": args.parallel, "work": str(work), "status": "running"}
    try:
        runner = _runner()
        suite = json.loads((ROOT / "benchmarks" / "large" / "suite.json").read_text(encoding="utf-8"))
        case = next(c for c in suite["cases"] if c["id"] == args.case)
        files, filelist = runner.prepare_sources(case, work)
        os.environ["OFCDC_PROVENANCE"] = "1"
        from open_formal_cdc import flow

        times = {"frontend": 0.0, "structural": 0.0}
        original_frontend = flow.frontend
        original_structural = flow.structural

        def timed_frontend(*args, **kwargs):
            start = time.monotonic()
            result = original_frontend(*args, **kwargs)
            times["frontend"] += time.monotonic() - start
            return result

        def timed_structural(*args, **kwargs):
            start = time.monotonic()
            result = original_structural(*args, **kwargs)
            times["structural"] += time.monotonic() - start
            return result

        flow.frontend = timed_frontend
        flow.structural = timed_structural
        start = time.monotonic()
        result = runner.run_ofcdc(case, work, files, args.parallel)
        total = time.monotonic() - start
        flow.frontend = original_frontend
        flow.structural = original_structural
        raw = result["raw"]
        cfg, _, _ = runner.load_case(case)
        out = work / "ofcdc"
        main_outcomes = [o for o in raw["results"] if o["kind"] == "check"]
        verdicts = raw["crossings"]
        variant_name = structure_variant(case, verdicts)
        structure = json.loads((out / variant_name / "structure.json").read_text(encoding="utf-8"))
        measurement.update({
            "status": "completed", "seconds_runner": result["seconds"], "seconds_total": total,
            "seconds_frontend": times["frontend"], "seconds_structural": times["structural"],
            "seconds_formal_and_report": total - times["frontend"] - times["structural"],
            "crossings": len(verdicts), "structural_crossings": sum(structure["counts"].values()),
            "unique_checks": len({(o["variant"], o["check"]) for o in main_outcomes}),
            "unique_checks_including_service": len({(o["variant"], o["check"]) for o in raw["results"]}),
            "unresolved": sum(v["verdict"] == "unresolved" for v in verdicts),
            "unresolved_denominator": len(verdicts),
            "verdict_counts": dict(collections.Counter(v["verdict"] for v in verdicts)),
            "check_status_counts": dict(collections.Counter(o["status"] for o in main_outcomes)),
            "checks_by_template": dict(collections.Counter(o["template"] for o in main_outcomes)),
            "time_models": raw["time_models"], "prove_engine": cfg.options.prove_engine,
            "cover_engine": cfg.options.cover_engine, "timeout": cfg.options.timeout,
            "results": str(out / "results.json"), "provenance": str(out / "provenance.json"),
            "filelist": str(filelist), "mismatches": result["mismatches"]})
    except Exception as exc:
        measurement.update({"status": "error", "error": str(exc), "traceback": traceback.format_exc()})
        write_json(work / "measurement.json", measurement)
        raise
    write_json(work / "measurement.json", measurement)
    print(json.dumps({k: measurement[k] for k in ("case", "status", "seconds_total")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
