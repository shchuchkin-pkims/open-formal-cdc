#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Reproduce or resume the P0 paper experiment stages without commercial runs."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STAGES = ("automation", "crt", "directed", "scaling", "handshake", "crux", "audit", "recompute", "report")


def _commands(run_dir: Path) -> dict[str, list[list[str]]]:
    py = ".venv/bin/python"
    paper = "benchmarks/paper"
    return {
        "automation": [[py, f"{paper}/automation.py", "--executor", "local", "--run-dir", str(run_dir / "automation")]],
        "crt": [[py, "tests/external/crt.py", "--executor", "local", "-j", "4",
                 "--export-dir", str(run_dir / "crt" / "S")],
                [py, "tests/external/crt.py", "--executor", "local", "--no-build", "--formal", "-j", "4",
                 "--export-dir", str(run_dir / "crt" / "F")],
                [py, f"{paper}/crt_pair.py", "--S", str(run_dir / "crt" / "S"),
                 "--F", str(run_dir / "crt" / "F"), "--out", str(run_dir / "crt" / "paired")]],
        "directed": [[py, f"{paper}/directed.py", "--run-dir", str(run_dir / "directed"), "--repeat", "3"]],
        "scaling": [[py, f"{paper}/scaling.py", "--run-dir", str(run_dir / "scaling_v2"),
                     "--repeat", "3", "--parallel", "4"]],
        "handshake": [[py, f"{paper}/handshake.py", "--config",
                       str(run_dir / "crt" / "F" / "fx_cdc012_good_handshake" / "config.json"),
                       "--run-dir", str(run_dir / "handshake"), "--executor", "local"]],
        "crux": [[py, "tests/external/crux.py", "--executor", "local", "--out", str(run_dir / "crux")]],
        "audit": [[py, f"{paper}/audit.py", "--runs", str(run_dir / "audit_runs.json"),
                   "--out", str(run_dir / "audit")]],
        "recompute": [[py, f"{paper}/recompute.py", "--run-dir", str(run_dir)]],
        "report": [[py, f"{paper}/report.py", "--run-dir", str(run_dir)]],
    }


def _audit_runs(run_dir: Path) -> None:
    runs = []
    automation = json.loads((run_dir / "automation" / "automation_records.json").read_text())
    for record in automation:
        if record["status"] == "completed":
            runs.append({"dataset": f"automation_{record['mode']}", "case": record["case"],
                         "dir": str((run_dir / "automation" / record["results"]).parent.resolve())})
    runs.extend(json.loads((run_dir / "directed" / "audit_runs.json").read_text()))
    merged = [json.loads(line) for line in (run_dir / "crt" / "paired" / "cases_merged.jsonl").read_text().splitlines()]
    for row in merged:
        if row["selected"]:
            runs.append({"dataset": "crt", "case": row["case_id"], "dir": row["F"]["formal"]["evidence_dir"]})
    runs.extend(json.loads((run_dir / "scaling_v2" / "audit_runs.json").read_text()))
    for case in ("small", "b1", "b3"):
        runs.append({"dataset": "crux", "case": case, "dir": str((run_dir / "crux" / case).resolve())})
    for mode in ("free", "hold", "hold_and_consume"):
        runs.append({"dataset": "handshake", "case": mode, "dir": str((run_dir / "handshake" / mode).resolve())})
    (run_dir / "audit_runs.json").write_text(json.dumps(runs, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--stage", action="append", choices=STAGES, help="repeat to select; default all")
    args = ap.parse_args()
    run_dir = args.run_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    selected = args.stage or list(STAGES)
    if selected != ["recompute"] and selected != ["report"]:
        missing = [tool for tool in ("yosys", "sby") if shutil.which(tool) is None]
        if missing:
            raise SystemExit("missing tools on PATH: " + ", ".join(missing))
    history = run_dir / "commands.jsonl"
    failed = 0
    for stage in selected:
        if stage == "audit":
            _audit_runs(run_dir)
        for command in _commands(run_dir)[stage]:
            start = time.monotonic()
            with (run_dir / f"{stage}.log").open("a", encoding="utf-8") as log:
                rc = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT).returncode
            record = {"stage": stage, "command": command, "returncode": rc,
                      "seconds": time.monotonic() - start}
            with history.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
            print(f"{stage}: rc={rc} ({record['seconds']:.2f} s)", flush=True)
            if rc:
                failed = 1
                break
        if failed:
            break
    if not failed and "report" in selected:
        with (run_dir / "report.log").open("a", encoding="utf-8") as log:
            subprocess.run(_commands(run_dir)["report"][0], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                           check=True)
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
