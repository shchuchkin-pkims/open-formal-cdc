#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Search for witnesses on timed-out full models. Never promote a bounded pass."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from open_formal_cdc.results import parse_task


def retry(task):
    job, model = task
    name = model + "_prove"
    original = (job / "job.sby").read_text()
    if original.count(f"{name}: mode prove") != 1:
        raise ValueError(f"unexpected SBY format in {job}")
    lines = []
    for line in original.splitlines():
        if line == f"{name}: mode prove":
            line = f"{name}: mode bmc\n{name}: depth 80"
        elif line == f"{name}: aiger rIC3":
            line = f"{name}: smtbmc boolector"
        lines.append(line)
    script = job / "bounded.sby"
    if script.exists():
        raise FileExistsError(script)
    script.write_text("\n".join(lines) + "\n")
    with (job / "bounded.log").open("w") as log:
        subprocess.run(["sby", script.name, name], cwd=job, stdout=log, stderr=subprocess.STDOUT,
                       timeout=240, check=False)
    result = parse_task(job / ("bounded_" + name))
    files = [Path(f) for f in result.traces if Path(f).is_file()]
    hit = result.status == "FAIL" and bool(result.failed) and bool(files)
    return dict(check=job.name, model=model, raw=result.status, assertion=result.failed,
                job_sha256=sha256(original.encode()).hexdigest(), status="cex" if hit else "unknown",
                traces=[sha256(f.read_bytes()).hexdigest() for f in files])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root.resolve()
    rows = json.loads((root / "results.json").read_text())["results"]
    tasks = [(root / r["variant"] / "jobs" / r["check"], m["model"]) for r in rows
             for m in r["models"] if m["status"] == "unknown" and m["detail"] == "prove: TIMEOUT"]
    if not tasks:
        raise ValueError("no timed-out proofs")
    with ThreadPoolExecutor(max_workers=4) as pool:
        out = list(pool.map(retry, tasks))
    (root / "bounded.json").write_text(json.dumps(out, indent=2) + "\n")
    print(f"Counterexamples with traces: {sum(r['status'] == 'cex' for r in out)}/{len(out)}")
    return int(any(r["raw"] in {"ERROR", "MISSING"} for r in out))


if __name__ == "__main__":
    raise SystemExit(main())
