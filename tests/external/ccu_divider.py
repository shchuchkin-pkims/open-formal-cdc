#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Enumerate all OpenSPARC ccu_divider clock configuration modes."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from open_formal_cdc.config import load_config  # noqa: E402
from open_formal_cdc.executor import make_executor  # noqa: E402
from open_formal_cdc.flow import frontend, structural  # noqa: E402

COMMIT = "e41d2c5a8138bd0e981e0ccbaca91eeeea7cd1ca"
CACHE = ROOT / "tests" / "external" / "cache" / "open_sparc"
BASE = "https://raw.githubusercontent.com/mballance/sveditor-ref-designs"


def fetch() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    for name in ("ccu_divider.v", "ccu_aux.v"):
        path = CACHE / name
        if not path.is_file():
            url = f"{BASE}/{COMMIT}/OpenSPARCT2.1.3/design/sys/iop/ccu/rtl/{name}"
            with urllib.request.urlopen(url, timeout=30) as response:
                path.write_bytes(response.read())
    return CACHE


def run_mode(div: int, executor_spec: str, out_root: Path) -> dict:
    fetch()
    cfg = load_config(ROOT / "examples" / "ccu_divider" / "ofcdc.yaml")
    cfg.design.params["DIV"] = div
    out = out_root / f"div_{div}"
    start = time.monotonic()
    frontend(cfg, out, make_executor(executor_spec), log=lambda _: None)
    structures, _, _, _ = structural(cfg, out, cfg.variants)
    st = structures["base"]
    domains = sorted(set(st.domains.values()))
    generated = sorted(st.generated)
    ok = not st.warnings and not st.crossings and domains == ["a"] and bool(generated)
    return {"div": div, "ok": ok, "seconds": time.monotonic() - start,
            "counts": st.counts, "domains": domains, "generated": generated,
            "warnings": st.warnings}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--executor", default=os.environ.get("OFCDC_EXECUTOR", "local"))
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "ccu_divider_suite")
    args = ap.parse_args()
    records = [run_mode(div, args.executor, args.out) for div in range(32)]
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    lines = ["# OpenSPARC ccu_divider modes", "",
             "| div | Result | Generated clock cells | Domains | Warnings | Seconds |",
             "|---:|---|---:|---|---|---:|"]
    for r in records:
        lines.append(f"| {r['div']} | {'ok' if r['ok'] else 'FAIL'} | {len(r['generated'])} | "
                     f"{', '.join(r['domains'])} | {len(r['warnings'])} | {r['seconds']:.2f} |")
    passed = sum(r["ok"] for r in records)
    lines += ["", f"Recognized: {passed}/{len(records)} modes without domain warnings."]
    (args.out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Recognized: {passed}/{len(records)}; summary: {args.out / 'summary.md'}")
    return int(passed != len(records))


if __name__ == "__main__":
    raise SystemExit(main())
