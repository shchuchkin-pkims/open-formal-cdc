# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Shared I/O and process measurement helpers for the paper experiments."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_jsonl(path: Path, records) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def file_manifest(root: Path, files: list[Path]) -> dict:
    result = {}
    for path in sorted(set(files)):
        try:
            name = str(path.resolve().relative_to(root.resolve()))
        except ValueError:
            name = path.name
        result[name] = {"sha256": sha256(path), "bytes": path.stat().st_size}
    return result


def _group_rss(pgid: int) -> int:
    total = 0
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
            if int(stat.rsplit(") ", 1)[1].split()[2]) != pgid:
                continue
            status = (entry / "status").read_text()
            rss = next(int(line.split()[1]) for line in status.splitlines() if line.startswith("VmRSS:"))
            total += rss
        except (OSError, StopIteration, ValueError, IndexError):
            continue
    return total


def run_with_memory(command: list[str], cwd: Path, log_path: Path, timeout: int,
                    sample_period: float = 0.05) -> dict:
    """Run a process group and sample instantaneous summed RSS of all its members."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    peak = 0
    samples = 0
    with log_path.open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)
        while proc.poll() is None:
            peak = max(peak, _group_rss(proc.pid))
            samples += 1
            if time.monotonic() - start > timeout:
                os.killpg(proc.pid, 15)
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, 9)
                    proc.wait()
                break
            time.sleep(sample_period)
        peak = max(peak, _group_rss(proc.pid))
        rc = proc.wait()
    return {"returncode": rc, "timed_out": time.monotonic() - start > timeout,
            "seconds": time.monotonic() - start, "peak_rss_kib": peak,
            "memory_method": "maximum sampled sum of instantaneous VmRSS over the process group",
            "memory_samples": samples, "command": command}


def normalized_executor(spec: str) -> str:
    return "local" if spec == "local" else "ssh"
