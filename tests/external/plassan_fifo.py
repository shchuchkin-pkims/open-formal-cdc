#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Run the Plassan depth/width FIFO scaling experiment."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from open_formal_cdc.cegar import cegar  # noqa: E402
from open_formal_cdc.config import load_config  # noqa: E402
from open_formal_cdc.executor import make_executor  # noqa: E402

EXAMPLE = ROOT / "examples" / "plassan_fifo"


def run_case(depth: int, width: int, executor_spec: str, out_root: Path,
             rounds: int = 6, parallel: int = 4) -> dict:
    cfg = load_config(EXAMPLE / "ofcdc.yaml")
    cfg.design.params.update({"DEPTH": depth, "DW": width})
    out = out_root / f"depth_{depth}_width_{width}"
    start = time.monotonic()
    reports = cegar(cfg, out, make_executor(executor_spec), parallel=parallel,
                    only=["data_stable"], max_rounds=rounds, log=lambda _: None)
    seconds = time.monotonic() - start
    variants = []
    for report in reports:
        focus = out / report.variant / "focus.json"
        configured = next(c for c in cfg.checks if c.name == "data_stable")
        cuts = configured.params.get("cut") or (json.loads(focus.read_text())["cuts"] if focus.is_file() else [])
        variants.append({"variant": report.variant, "status": report.status,
                         "abstract_cex": report.abstract_cex, "full_status": report.full_status,
                         "cuts": cuts, "rounds": len(report.rounds)})
    ok = all(v["status"] == "proven" and v["abstract_cex"] == "none" and v["full_status"] == "proven"
             and v["cuts"] == ["counter"] for v in variants)
    return {"depth": depth, "width": width, "ok": ok, "seconds": seconds, "variants": variants}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--executor", default=os.environ.get("OFCDC_EXECUTOR", "local"))
    ap.add_argument("--depths", default="3,4,5,6,7,8,9")
    ap.add_argument("--widths", default="8,16,32,64,128")
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "plassan_fifo_suite")
    args = ap.parse_args()
    depths = [int(x) for x in args.depths.split(",")]
    widths = [int(x) for x in args.widths.split(",")]
    records = []
    for depth in depths:
        for width in widths:
            record = run_case(depth, width, args.executor, args.out, args.rounds, args.jobs)
            records.append(record)
            print(f"depth={depth} width={width}: {'ok' if record['ok'] else 'FAIL'} "
                  f"({record['seconds']:.2f} s)", flush=True)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    lines = ["# Plassan FIFO scaling", "",
             "| Depth | Width | Result | Seconds | Abstracted data source |",
             "|---|---:|---|---:|---|"]
    for record in records:
        lines.append(f"| {record['depth']} | {record['width']} | "
                     f"{'proven' if record['ok'] else 'FAIL'} | {record['seconds']:.2f} | counter |")
    passed = sum(record["ok"] for record in records)
    lines += ["", f"Total: {passed}/{len(records)} configurations proven with the explicit state cut."]
    (args.out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Total: {passed}/{len(records)}; summary: {args.out / 'summary.md'}")
    return int(passed != len(records))


if __name__ == "__main__":
    raise SystemExit(main())
