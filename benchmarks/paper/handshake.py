#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Separate CRT handshake environment experiment with preserved free-run evidence."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from open_formal_cdc.config import parse_config  # noqa: E402
from open_formal_cdc.executor import make_executor  # noqa: E402
from open_formal_cdc.flow import run  # noqa: E402
from common import file_manifest, write_csv, write_json  # noqa: E402


def protocol(name, antecedent, positive):
    return {"name": name, "kind": "protocol", "protocol": "and_next", "clock": "src_clk",
            "antecedent": antecedent, "consequent": {"signal": "src_req", "positive": positive},
            "verify": False}


HIGH = protocol("hold_high_pending",
                [{"signal": "ack_sync", "positive": False}, {"signal": "src_req", "positive": True}], True)
LOW = protocol("hold_low_pending",
               [{"signal": "ack_sync", "positive": True}, {"signal": "src_req", "positive": False}], False)
CONSUME = protocol("consume_after_ack",
                   [{"signal": "ack_sync", "positive": True}, {"signal": "src_req", "positive": True}], False)
PREDICATES = {
    "free": [],
    "hold": [HIGH, LOW],
    "hold_and_consume": [HIGH, LOW, CONSUME],
}


def vcd_excerpt(path: Path, signals: list[str], limit=16) -> list[dict]:
    identifiers = {}
    values = {}
    times = {0}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("$var"):
            fields = line.split()
            identifiers[fields[3]] = fields[4]
        elif line.startswith("#"):
            times.add(int(line[1:]))
        elif line and not line.startswith("$"):
            fields = line.split()
            if len(fields) == 2 and fields[0].startswith("b"):
                value, identifier = fields
                if identifier in identifiers:
                    values.setdefault(identifier, {})[max(times)] = value[1:]
            elif len(fields) == 1 and len(line) > 1 and line[0] in "01xzXZ":
                identifier = line[1:]
                if identifier in identifiers:
                    values.setdefault(identifier, {})[max(times)] = line[0]
    selected = {identifier: name for identifier, name in identifiers.items() if name in signals}
    excerpt = []
    for time in sorted(times)[-limit:]:
        row = {"time": time}
        for identifier, name in selected.items():
            history = values.get(identifier, {})
            previous = [t for t in history if t <= time]
            row[name] = history[max(previous)] if previous else None
        excerpt.append(row)
    return excerpt


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, required=True, help="config.json exported by CRT F")
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--executor", default="local")
    args = ap.parse_args()
    raw_original = json.loads(args.config.read_text(encoding="utf-8"))
    raw_original["options"]["provenance"] = True
    run_dir = args.run_dir.resolve()
    records = []
    for mode, assumptions in PREDICATES.items():
        raw = json.loads(json.dumps(raw_original))
        raw["assumptions"] = assumptions
        out = run_dir / mode
        out.mkdir(parents=True, exist_ok=True)
        (out / "config.json").write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
        cfg = parse_config(raw, out / "ofcdc.yaml")
        result = run(cfg, out, make_executor(args.executor), parallel=4, log=lambda _: None)
        results = json.loads((out / "results.json").read_text(encoding="utf-8"))
        records.append({"mode": mode, "assumptions": assumptions,
                        "outcomes": [{"check": o.check, "template": o.template, "status": o.status,
                                      "models": [{"model": m.model, "status": m.status, "step": m.step,
                                                  "trace": m.trace} for m in o.models]}
                                     for o in result.outcomes],
                        "verdicts": [{"crossing": v.crossing, "verdict": v.verdict, "reasons": v.reasons}
                                     for v in result.verdicts],
                        "results": str(out / "results.json")})
        print(mode, {o["check"]: o["status"] for o in records[-1]["outcomes"]}, flush=True)
    write_json(run_dir / "handshake_records.json", records)
    rows = []
    for record in records:
        for outcome in record["outcomes"]:
            rows.append({"mode": record["mode"], "check": outcome["check"], "template": outcome["template"],
                         "status": outcome["status"],
                         "models": ";".join(f"{m['model']}={m['status']}@{m['step']}" for m in outcome["models"]),
                         "results": record["results"]})
    write_csv(run_dir / "handshake.csv", ["mode", "check", "template", "status", "models", "results"], rows)
    excerpts = {}
    for record in records:
        if record["mode"] != "free":
            continue
        for outcome in record["outcomes"]:
            for model in outcome["models"]:
                if model["trace"] and outcome["check"] in ("hs_src_load_q", "en_src_payload__dst_data"):
                    signals = (["src_req", "req", "ack_s", "prev_req", "prev_ack", "tick_src_clk", "tick_dst_clk"]
                               if outcome["check"] == "hs_src_load_q" else
                               ["data", "en", "src_load_q", "ack_sync", "src_req", "tick_src_clk", "tick_dst_clk"])
                    excerpts[outcome["check"]] = vcd_excerpt(Path(model["trace"]), signals)
    write_json(run_dir / "trace_excerpts.json", excerpts)
    write_json(run_dir / "handshake_manifest.json", {
        "predicates": PREDICATES, "original_free_result_preserved": True,
        "files": file_manifest(run_dir, [run_dir / "handshake.csv", run_dir / "handshake_records.json",
                                        run_dir / "trace_excerpts.json"])})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
