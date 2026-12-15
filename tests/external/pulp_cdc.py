# SPDX-License-Identifier: Apache-2.0
"""P1.4: two external RTL controls and their paired mutations, without author checks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run

URL = "https://github.com/pulp-platform/common_cells.git"
REV = "c27bce39ebb2e6bae52f60960814a2afca7bd4cb"
CACHE = ROOT / "tests/external/cache/common_cells"
DEPS = ["sync", "binary_to_gray", "gray_to_binary", "spill_register", "spill_register_flushable"]
# Scoring only. The detector and job generator never receive these reference names.
TARGETS = {"cdc_2phase": ("en_stable", "en_i_src_data_src_q__i_dst_data_dst_q"),
           "cdc_fifo_gray": ("gray", "gray_i_src_wptr_q")}


def fetch():
    if not CACHE.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--depth=1", "--branch", "v1.37.0", URL, CACHE], check=True)
    if subprocess.run(["git", "-C", CACHE, "cat-file", "-e", REV], stderr=subprocess.DEVNULL).returncode:
        subprocess.run(["git", "-C", CACHE, "fetch", "--depth=1", URL, REV], check=True)


def source(path):
    return subprocess.check_output(["git", "-C", CACHE, "show", REV + ":" + path], text=True)


def mutate(top, text):
    if top == "cdc_2phase":
        old = "      data_src_q <= data_i;"
        new = old + "\n    end else if (valid_i && !ready_o) begin\n" + old
    else:
        old = "FFLARN(wptr_q, wptr_d,"
        new = "FFLARN(wptr_q, wptr_next,"
    if text.count(old) != 1:
        raise ValueError(f"ambiguous mutation site for {top}")
    return text.replace(old, new)


def prepare(top, mutant, dest):
    dest.mkdir(parents=True, exist_ok=True)
    fifo = top == "cdc_fifo_gray"
    files = []
    for name in (DEPS if fifo else []) + [top]:
        text = source("src/" + name + ".sv")
        if name == top and mutant:
            text = mutate(top, text)
        header = '`include "common_cells/registers.svh"'
        if header in text:
            text = text.replace(header, source("include/common_cells/registers.svh"))
        path = dest / (name + ".sv")
        path.write_text(text)
        files.append(str(path.resolve()))
    raw = {"design": {"top": top, "files": files, "params": {"WIDTH": 2, "LOG_DEPTH": 2} if fifo else {},
                      "slang_args": ["-DCOMMON_CELLS_ASSERTS_OFF"]},
           "clocks": [{"name": d, "port": d + "_clk_i"} for d in ("src", "dst")],
           "resets": [{"port": d + "_rst_ni", "active": "low", "clock": d} for d in ("src", "dst")],
           "inputs": [{"port": n, "clock": n[:3]} for n in ("src_data_i", "src_valid_i", "dst_ready_i")],
           "options": {"provenance": True, "time_models": ["ticks", "clk2ff"], "timeout": 120}}
    return raw


def score(rows):
    """Require the same targeted property on both variants and both time models."""
    index = {row["case"]: row for row in rows}
    scores = {}
    for top, (template, name) in TARGETS.items():
        outcomes = {}
        for suffix in ("control", "mutant"):
            row = index[top + "_" + suffix]
            matches = [c for c in row["checks"] if c["name"] == name and c["template"] == template]
            outcomes[suffix] = matches[0]["models"] if len(matches) == 1 else {}
        detected = (outcomes["control"] == {"ticks": "proven", "clk2ff": "proven"}
                    and outcomes["mutant"] == {"ticks": "cex", "clk2ff": "cex"})
        scores[top] = {"property": name, **outcomes, "detected": detected}
    return scores


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--executor", default=os.getenv("OFCDC_EXECUTOR", "local"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if (args.out / "summary.json").exists():
        parser.error("Choose a new --out directory to preserve prior measurements")
    fetch()
    rows = []
    for top in TARGETS:
        for mutant in (False, True):
            case = top + ("_mutant" if mutant else "_control")
            folder = args.out.resolve() / case
            raw = prepare(top, mutant, folder / "input")
            path = folder / "config.json"
            path.write_text(json.dumps(raw, indent=2))
            result = run(parse_config(raw, path), folder / "run", make_executor(args.executor), parallel=4)
            row = {"case": case, "rev": REV, "sha256": {Path(f).name: hashlib.sha256(Path(f).read_bytes()).hexdigest()
                    for f in raw["design"]["files"]}, "checks": [
                        {"name": c.check, "template": c.template, "status": c.status,
                         "models": {m.model: m.status for m in c.models}} for c in result.outcomes],
                   "paths": {x.crossing: x.verdict for x in result.verdicts}}
            rows.append(row)
            print(case, [(c["template"], c["status"]) for c in row["checks"]], flush=True)
            (args.out / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")

    scores = score(rows)
    (args.out / "score.json").write_text(json.dumps(scores, indent=2) + "\n")
    return int(not all(s["detected"] for s in scores.values()))


if __name__ == "__main__":
    raise SystemExit(main())
