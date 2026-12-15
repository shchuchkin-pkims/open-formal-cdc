# SPDX-License-Identifier: Apache-2.0
"""Recompute paired transfer outcomes and raw evidence on P1.9 snapshots."""
import argparse
import json
from pathlib import Path

from audit import _raw_model_status
from common import write_csv, write_json
from handshake import vcd_excerpt
from strict_audit import audit_run

MODELS = ("ticks", "clk2ff")
TARGETS = {
    "first": {
        "async_fifo": {"w": "wptr_full.wptr", "r": "rptr_empty.rptr"},
        "verilog-axis": {"w": "wr_ptr_gray_reg", "r": "rd_ptr_gray_reg"},
        "hdl": {d: f"g_async_clock.i_{d}addr_sync_gray.genblk1.cdc_sync_stage0" for d in "wr"}},
    "hold": {"sync_data": {"cdc_hold": "genblk1.cdc_hold"},
             "axil_cdc_rd": {k: k for k in ("s_axil_araddr_reg", "m_axil_rdata_reg")}},
    "guard": {"axil_cdc_rd": {"s_axil_araddr_reg": "address", "m_axil_rdata_reg": "response"}}}


def detected(control, mutant):
    return all(control.get(m) == "proven" and mutant.get(m) == "cex" for m in MODELS)


def load_result(folder, batch, targets):
    if (folder / "error.txt").exists():
        return {}, []
    root = folder / "run"
    report = json.loads((root / "results.json").read_text())
    config = json.loads((folder / "config.json").read_text())
    if config.get("assumptions") or (batch != "guard" and (config.get("checks") or config.get("crossings"))):
        raise ValueError(folder)
    selected = {"checks": []} if batch == "guard" else json.loads((root / "provenance.json").read_text())["variants"]["base"]["selected"]
    rows = audit_run(root)
    if any(not r["audit_ok"] for r in rows):
        raise ValueError(f"Evidence audit failed: {folder}")
    results = {}
    for key, target in targets.items():
        template, param = ("gray", "signal") if batch == "first" else ("en_stable", "data")
        names = [r["name"] for r in selected["checks"] if r["template"] == template
                 and r["origin"].startswith("automatic") and r["params"][param] == target]
        if batch == "guard":
            names = [target]
        if len(names) != 1:
            continue
        name, = names
        record, = [r for r in report["results"] if r["check"] == name and r["template"] == template]
        status = {}
        for model in record["models"]:
            m = model["model"]
            raw, complete = _raw_model_status(root, "base", name, m)
            if not complete or raw != model["status"] or m in status:
                raise ValueError((folder, name, m))
            if raw == "cex":
                job = root / "base/jobs" / name / f"job_{m}_prove"
                if not list(job.glob("engine_*/trace.vcd")):
                    raise ValueError(f"No counterexample trace in {job}")
            status[m] = raw
        links = [r for r in rows if name in r["checks"].split(";")]
        if batch != "guard" and not links:
            raise ValueError(f"Missing path binding: {name}")
        results[key] = (name, status, [m.get("step") for m in record["models"]])
    return results, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    pairs, records, traces = [], [], {}
    summary = {}
    for batch, projects in TARGETS.items():
        summary[batch] = dict(rows=0, pairs=0, detected=0)
        for project, targets in projects.items():
            root = args.root / batch
            if batch != "guard":
                root /= project
            results = {}
            for variant in ["control", *targets]:
                result, rows = load_result(root / variant, batch, targets)
                results[variant] = result
                summary[batch]["rows"] += len(rows)
                for key in targets:
                    name, status, steps = result.get(key, ("", {}, []))
                    records.append(dict(batch=batch, project=project, variant=variant, target=key, check=name,
                                        steps=steps, **{m: status.get(m, "missing") for m in MODELS}))
                    if batch == "hold" and project == "axil_cdc_rd" and variant == "control" and status.get("ticks") == "cex":
                        path = root / variant / "run/base/jobs" / name / "job_ticks_prove/engine_0/trace.vcd"
                        signals = "data d_last en valid act s_state_reg m_state_reg s_flag_sync_reg_2 m_flag_sync_reg_2"
                        traces[name] = next(v for v in vcd_excerpt(path, signals.split(), 1000)
                                            if v["valid"] == v["act"] == v["en"] == "1" and v["data"] != v["d_last"])
            for key in targets:
                def states(variant):
                    return results[variant].get(key, ("", {}, []))[1]
                ok = detected(states("control"), states(key))
                summary[batch]["pairs"] += 1
                summary[batch]["detected"] += int(ok)
                pairs.append(dict(batch=batch, project=project, target=key, detected=ok))
    args.out.mkdir(parents=True, exist_ok=True)
    for name, entries in (("pairs", pairs), ("checks", records)):
        write_csv(args.out / (name + ".csv"), list(entries[0]), entries)
    write_json(args.out / "traces.json", traces)
    write_json(args.out / "summary.json", summary)
    print(summary)


if __name__ == "__main__":
    main()
