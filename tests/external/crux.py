#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Run public crux and OpenTitan-derived CDC cases at a pinned revision."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from open_formal_cdc.config import parse_config  # noqa: E402
from open_formal_cdc.executor import make_executor  # noqa: E402
from open_formal_cdc.flow import frontend, run, structural  # noqa: E402

REPO = "https://github.com/jyrj/crux"
COMMIT = "692460bd3c562415ca4e1a33fa85274d26880609"
CACHE = ROOT / "tests" / "external" / "cache" / "crux"
CASES = ("small", "b1", "b3")
HAZARD = {"small": "hazard_usb_mask_sync1", "b1": "hazard_ack_sync1",
          "b3": "hazard_err_sync1"}
GRAY = "gray_u_fifo_ptr_gray_q"


def fetch() -> Path:
    if not (CACHE / ".git").exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", REPO, str(CACHE)], check=True)
    subprocess.run(["git", "-C", str(CACHE), "checkout", "-q", COMMIT], check=True)
    return CACHE


def _sources(repo: Path, out_root: Path) -> dict[str, tuple[Path, Path | None]]:
    bench = repo / "eval" / "benchmarks"
    out = out_root / "sources"
    out.mkdir(parents=True, exist_ok=True)

    small = out / "crux_bench_small.v"
    text = (bench / "small" / "crux_bench_small.v").read_text()
    for declaration in ("    reg per_usb_flag;\n", "    reg aon_error_latch;\n"):
        if text.count(declaration) != 1:
            raise RuntimeError("crux small compatibility patch no longer matches")
        text = text.replace(declaration, "")
    small.write_text(text)

    b1_sdc = out / "design_b1.sdc"
    b1_sdc.write_text(
        "create_clock -name clk_lc -period 10 [get_ports clk_lc]\n"
        "create_clock -name clk_kmac -period 20 [get_ports clk_kmac]\n"
        "set_clock_groups -asynchronous -group {clk_lc} -group {clk_kmac}\n"
        "set_output_delay -clock clk_lc 0 [get_ports fsm_err_o]\n")
    return {"small": (small, None),
            "b1": (bench / "designs_b" / "design_b1.v", b1_sdc),
            "b3": (bench / "designs_b" / "design_b3.v", bench / "designs_b" / "design_b3.sdc")}


def _config(case: str, source: Path, sdc: Path | None, path: Path):
    if case == "small":
        clocks = [{"name": n, "port": n, "period": p}
                  for n, p in (("sys_clk", 10), ("per_clk", 40), ("aon_clk", 5000), ("usb_clk", 20.83))]
        inputs = [("uart_rx_data", "sys_clk"), ("uart_rx_valid", "sys_clk"),
                  ("gpio_in", "per_clk"), ("usb_rx_data", "usb_clk"),
                  ("usb_rx_valid", "usb_clk"), ("wdog_kick", None), ("wakeup_event", None)]
        design = {"top": "crux_bench_small", "files": [str(source)]}
        options = {"clock_ratio": "periods"}
    elif case == "b1":
        clocks = []
        inputs = [("kmac_done", "clk_kmac"), ("kmac_error", "clk_kmac"),
                  ("kmac_digest", "clk_kmac"), ("token_hash_req", "clk_lc")]
        design = {"top": "lc_ctrl_kmac_if", "files": [str(source)], "sdc": str(sdc)}
        options = {}
    elif case == "b3":
        clocks = []
        inputs = [("incr", "clk_a")]
        design = {"top": "count_cdc_wrapper", "files": [str(source)], "sdc": str(sdc)}
        options = {}
    else:
        raise ValueError(f"unknown crux case '{case}'")
    raw = {"design": design, "clocks": clocks,
           "resets": [{"port": "rst_n", "active": "low"}],
           "inputs": [{"port": p, "clock": c} for p, c in inputs],
           "options": {"time_models": ["ticks"], "timeout": 60,
                       "hazard_checks": True, "provenance": True, **options}}
    return parse_config(raw, path)


def _crossings(st) -> dict[str, dict]:
    return {x.name: {"src": x.src, "dst": x.dst, "src_domain": x.src_domain,
                     "dst_domain": x.dst_domain, "scheme": x.scheme, "logic": x.logic}
            for x in st.crossings}


def _expected(case: str, crossings: dict[str, dict], resets: list[dict]) -> tuple[dict, list[str]]:
    expected: dict[str, bool] = {}
    covered: set[str] = set()
    if case == "small":
        targets = {"B1": ["usb_valid_r->per_usb_flag"], "B2": ["cpu_status->gpio_out"],
                   "B3": ["usb_tx_data->usb_mask_sync1", "usb_valid_r->usb_mask_sync1"]}
        for bug, names in targets.items():
            if bug in ("B1", "B2"):
                expected[bug] = all(crossings.get(n, {}).get("scheme") == "none" for n in names)
            else:
                expected[bug] = all(crossings.get(n, {}).get("logic") == "combo" for n in names)
            covered.update(names)
        expected["B4"] = any(r["src"] == "per_rst_gen" and r["dst_clock"] == "aon_clk"
                             and not r["sync"] for r in resets)
    elif case == "b1":
        expected["hash_done"] = crossings.get("state_q->ack_sync1", {}).get("logic") == "combo"
        covered.add("state_q->ack_sync1")
    else:
        names = ["u_count.cnt_q->err_sync1", "u_count.cnt_sec_q->err_sync1"]
        expected["cnt_err"] = all(crossings.get(n, {}).get("logic") == "combo" for n in names)
        covered.update(names)
    additional = sorted(n for n, x in crossings.items()
                        if n not in covered and (x["scheme"] == "none" or x["logic"] == "combo"))
    return expected, additional


def _safe_paths(crossings: dict[str, dict]) -> tuple[list[str], list[str]]:
    paths = {
        "S1": ["u_uart_tx_pulse.src_level->u_uart_tx_pulse.u_sync.meta"],
        "S2": ["u_fifo_ptr.gray_q->u_fifo_ptr.sync1"],
        "S3": ["wakeup_event->u_wakeup_sync.meta"],
        "S4": ["cpu_tx_valid->u_ctrl_sync.meta"],
        "S5": ["gpio_flag_per->u_gpio_sync.meta"],
        "S6": ["dma_data->dma_data_out", "dma_req->req_usb_sync1", "dma_ack->dma_ack_sync1"],
        "S7": ["wdog_kick->u_wdog_sync.meta"],
        "S8": ["usb_valid_r->u_usb_valid_sync.meta"],
    }
    present = [sid for sid, names in paths.items() if all(n in crossings for n in names)]
    return present, [sid for sid in paths if sid not in present]


def run_case(case: str, executor_spec: str, out_root: Path,
             formal: bool = True, only: list[str] | None = None) -> dict:
    out_root = out_root.resolve()
    repo = fetch()
    sources = _sources(repo, out_root)
    source, sdc = sources[case]
    out = out_root / case
    cfg = _config(case, source, sdc, out / "ofcdc.yaml")
    start = time.monotonic()
    executor = make_executor(executor_spec)
    if formal:
        result = run(cfg, out, executor, only=only, log=lambda _: None)
        structures = result.structures
        outcome_list = result.outcomes
    else:
        frontend(cfg, out, executor, log=lambda _: None)
        structures, _, _, _ = structural(cfg, out, cfg.variants)
        outcome_list = []
    st = structures["base"]
    crossings = _crossings(st)
    resets = [{"src": r.src, "dst_clock": r.dst_clock, "sync": r.sync} for r in st.reset_signals]
    expected, additional = _expected(case, crossings, resets)
    outcomes = {o.check: {"template": o.template, "status": o.status} for o in outcome_list}
    m4 = {name: data["status"] for name, data in outcomes.items() if data["template"] == "nohazard"}
    ok = all(expected.values()) and not st.warnings
    if formal and (only is None or HAZARD[case] in only):
        ok = ok and outcomes.get(HAZARD[case], {}).get("status") == "cex"
    if case == "small" and formal and (only is None or GRAY in only):
        ok = ok and outcomes.get(GRAY, {}).get("status") == "proven"
    record = {"case": case, "ok": ok, "seconds": time.monotonic() - start,
              "counts": st.counts, "warnings": st.warnings, "crossings": crossings,
              "reset_signals": resets, "expected": expected, "additional": additional,
              "formal": outcomes, "m4": m4}
    if case == "small":
        record["safe_preserved"], record["safe_optimized_away"] = _safe_paths(crossings)
    return record


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--executor", default=os.environ.get("OFCDC_EXECUTOR", "local"))
    ap.add_argument("--case", action="append", choices=CASES)
    ap.add_argument("--no-formal", action="store_true")
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "crux_suite")
    args = ap.parse_args()
    records = [run_case(case, args.executor, args.out, not args.no_formal)
               for case in (args.case or CASES)]
    args.out.mkdir(parents=True, exist_ok=True)
    payload = {"source": {"repository": REPO, "commit": COMMIT}, "cases": records}
    (args.out / "results.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    lines = ["# Public crux/OpenTitan cases", "",
             "| Case | Labeled bugs found | M4 | Other formal outcomes | Additional structural paths | Seconds |",
             "|---|---|---|---|---|---:|"]
    for r in records:
        found = f"{sum(r['expected'].values())}/{len(r['expected'])}"
        m4 = ", ".join(f"{k}={v}" for k, v in r["m4"].items()) or "not run"
        other = ", ".join(f"{k}={v['status']}" for k, v in r["formal"].items()
                          if v["template"] != "nohazard") or "none"
        additional = ", ".join(r["additional"]) or "none"
        lines.append(f"| {r['case']} | {found} | {m4} | {other} | {additional} | {r['seconds']:.2f} |")
    lines += ["", f"Total sequential time: {sum(r['seconds'] for r in records):.2f} s.",
              f"Source: `{REPO}`, commit `{COMMIT}`.",
              "The small case has a two-line compatibility copy: redundant declarations of `per_usb_flag` and "
              "`aon_error_latch` are removed because they are already declared as output registers.",
              "Safe structural labels are not treated as formal proofs. Counterexamples under the stated input "
              "environment remain visible in the table; clock periods are constrained where recorded."]
    small = next((r for r in records if r["case"] == "small"), None)
    if small:
        lines += ["", "Small safe-path IDs preserved by elaboration: " + ", ".join(small["safe_preserved"]) + ".",
                  "Unused chains absent after elaboration: " + ", ".join(small["safe_optimized_away"]) +
                  "; these are not counted as passed formal checks.",
                  "The `hs_dma_req` and `en_dma_data__dma_data_out` counterexamples show that the safe handshake "
                  "label needs a protocol assumption; they are not counted as additional confirmed bugs."]
    (args.out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for r in records:
        print(f"{r['case']}: {'ok' if r['ok'] else 'FAIL'} ({r['seconds']:.2f} s)")
    print(f"Summary: {args.out / 'summary.md'}")
    return int(not all(r["ok"] for r in records))


if __name__ == "__main__":
    raise SystemExit(main())
