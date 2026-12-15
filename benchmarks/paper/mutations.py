# SPDX-License-Identifier: Apache-2.0
"""Paired P1.5 campaign. The oracle is used only after the formal runs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from open_formal_cdc.config import parse_config
from open_formal_cdc.flow import run
from open_formal_cdc.executor import make_executor
from audit import audit_run

# Each batch has a shared source and one or more elaborations.
BATCHES = {
    "gray": ("gray_sync", {"base": {}, "binary": {"MODE": 1}, "step2": {"MODE": 2}}, None),
    "step4": ("gray_sync", {"step4": {"MODE": 2}}, ("? W'(2)", "? W'(4)")),
    "handshake": ("handshake_mux", {"base": {}, "busy": {"BAD": 1}}, None),
    "early_req": ("handshake_mux", {"early_req": {}},
                  ("if (!busy && go) begin", "if (go) begin")),
    "pulse": ("pulse_sync", {"base": {}, **{f"hold{i}": {"HOLD": i} for i in range(1, 5)}, "free": {}}, None),
    "fifo": ("async_fifo", {"base": {}, "binary": {"BUG": 1}, "overflow": {"BUG": 2}}, None),
    "underflow": ("async_fifo", {"underflow": {}}, ("rinc && !rempty", "rinc")),
    "gray_bypass": ("gray_sync", {"bypass": {}}, ("q  <= s1;", "q  <= d;")),
    "pulse_bypass": ("pulse_sync", {"bypass": {}}, ("q <= s1;", "q <= d;")),
    "req_bypass": ("handshake_mux", {"bypass": {}}, (".req_s(req_s)", ".req_s(req)")),
    "static": ("static_cfg", {"base": {}, "internal": {"BAD": 1}}, None),
    "promise": ("static_cfg", {"promise": {}}, None),
    "wrong_signal": ("static_cfg", {"wrong_signal": {}}, None),
}


# Exploratory control, deliberately excluded from the registered campaign.
FOLLOWUPS = {
    "partial": ("handshake_mux", {"partial": {}},
                ("if (!busy && go) begin", "if ((!busy || din[0]) && go) begin")),
    "wrong_proven": ("static_cfg", {"wrong_proven": {}}, ("q_b <= '0;", "q_b <= 4'h5;")),
}


def prepare(batch, folder):
    example, variants, patch = FOLLOWUPS[batch] if batch in FOLLOWUPS else BATCHES[batch]
    src = ROOT / "examples" / example
    raw = yaml.safe_load((src / "ofcdc.yaml").read_text())
    text = (src / (example + ".sv")).read_text()
    if patch:
        old, new = patch
        if text.count(old) != 1:
            raise ValueError(f"{batch}: expected one mutation site")
        text = text.replace(old, new)
    folder.mkdir(parents=True, exist_ok=True)
    rtl = folder / (example + ".sv")
    rtl.write_text(text)
    raw["design"]["files"] = [rtl.name]
    raw["options"].update(provenance=True, timeout=120)
    raw.pop("checks", None)
    if example != "static_cfg":
        raw.pop("crossings", None)
    else:
        for a in raw["assumptions"] + raw["crossings"]:
            a.pop("expect", None)
        if batch == "promise":
            raw["assumptions"][1]["verify"] = False
        elif batch in ("wrong_signal", "wrong_proven"):
            raw["assumptions"][1]["signal"] = "q_b"
    raw["variants"] = {name: {"params": params} for name, params in variants.items()}
    if "free" in variants:
        raw["variants"]["free"]["options"] = {"clock_ratio": "free"}
    path = folder / "config.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))
    cfg = parse_config(raw, path)
    cfg.variants = [v for v in cfg.variants if v.name in variants]
    return cfg, hashlib.sha256(rtl.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--executor", default=os.getenv("OFCDC_EXECUTOR", "local"))
    ap.add_argument("--batch", choices=[*BATCHES, *FOLLOWUPS], action="append")
    args = ap.parse_args()
    executor = make_executor(args.executor)
    for batch in args.batch or BATCHES:
        folder = args.out.resolve() / batch
        if folder.exists():
            raise FileExistsError(folder)
        cfg, digest = prepare(batch, folder)
        (folder / "input.sha256").write_text(digest + "\n")
        print(batch, flush=True)
        run(cfg, folder / "run", executor, parallel=4, log=lambda _: None)
        rows = audit_run(folder / "run", "p15", batch)
        (folder / "audit.json").write_text(json.dumps(rows, indent=2) + "\n")
        print(batch, len(rows), "paths", sum(not r["audit_ok"] for r in rows), "audit issues", flush=True)


if __name__ == "__main__":
    main()
