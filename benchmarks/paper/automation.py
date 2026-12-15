#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Measure automatic (A) and full (H) property assignment on directed examples."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from open_formal_cdc.compare import score_fault  # noqa: E402
from open_formal_cdc.config import load_config, parse_config  # noqa: E402
from open_formal_cdc.executor import make_executor  # noqa: E402
from open_formal_cdc.flow import run  # noqa: E402
from common import file_manifest, normalized_executor, write_csv, write_json  # noqa: E402

DATA_SCHEMES = {"none", "ndff", "ndff_bus", "gray_bus", "mux_enable", "handshake", "pulse_toggle",
                "async_fifo", "static", "user_cell", "external_sync"}


def _strip_expect(value):
    if isinstance(value, dict):
        return {key: _strip_expect(item) for key, item in value.items() if key != "expect"}
    if isinstance(value, list):
        return [_strip_expect(item) for item in value]
    return value


def _absolute_design(raw: dict, base: Path) -> None:
    design = raw["design"]
    for key in ("filelist", "sdc"):
        if design.get(key):
            design[key] = str((base / design[key]).resolve())
    if design.get("files"):
        design["files"] = [str((base / name).resolve()) for name in design["files"]]


def prepare_case(case: dict, run_dir: Path, mode: str):
    source = ROOT / "examples" / case["example"] / "ofcdc.yaml"
    original_cfg = load_config(source)
    original = yaml.safe_load(source.read_text(encoding="utf-8"))
    raw = _strip_expect(copy.deepcopy(original))
    _absolute_design(raw, source.parent)
    raw.setdefault("options", {})["provenance"] = True
    if mode == "A":
        raw.pop("checks", None)
        raw.pop("crossings", None)
    path = run_dir / "configs" / case["id"].replace("/", "__") / f"{mode}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
    cfg = parse_config(raw, path)
    variant = next(v for v in cfg.variants if v.name == case["variant"])
    cfg.variants = [variant]
    removed = {c.get("name") for c in original.get("checks") or []}
    references = sorted({a.get("name", "") for a in original.get("assumptions") or []
                         for name in a.get("applies_to") or [] if name in removed}) if mode == "A" else []
    oracle = {"original_config": str(source.relative_to(ROOT)),
              "variant_expect": {v.name: v.expect for v in original_cfg.variants},
              "faults": case["faults"]}
    return cfg, {"manual_references": references, "comparable": not references,
                 "structural_enabled": cfg.options.structural, "oracle": oracle}


def _score(case: dict, suite: dict, raw: dict, baseline: dict | None) -> list[dict]:
    result = {"runs": [{"raw": raw}]}
    records = []
    for fault_id in case["faults"]:
        fault = dict(suite["faults"][fault_id])
        fault["id"] = fault_id
        scored = score_fault(case, fault, "ofcdc", result)
        if baseline is not None:
            control = score_fault(case, fault, "ofcdc", {"runs": [{"raw": baseline}]})
            scored["baseline_evidence"] = control["evidence"]
            if scored["detected"] and control["detected"]:
                scored["detected"] = False
                scored["reason"] = "signature also fires on the known-good control"
        scored["id"] = fault_id
        records.append(scored)
    return records


def _jasper_score(case: dict, suite: dict) -> list[dict]:
    path = ROOT / "benchmarks" / "results" / case["id"].replace("/", "__") / "jasper.json"
    if not path.is_file():
        return [{"id": fault_id, "detected": None, "evidence": [], "reason": "archive unavailable"}
                for fault_id in case["faults"]]
    archived = json.loads(path.read_text(encoding="utf-8"))
    baseline_path = ROOT / "benchmarks" / "results" / f"{case['example']}__base" / "jasper.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.is_file() else None
    records = []
    for fault_id in case["faults"]:
        fault = dict(suite["faults"][fault_id])
        fault["id"] = fault_id
        scored = score_fault(case, fault, "jasper", archived)
        if baseline is not None:
            control = score_fault(case, fault, "jasper", baseline)
            scored["baseline_evidence"] = control["evidence"]
            if scored["detected"] and control["detected"]:
                scored["detected"] = False
                scored["reason"] = "signature also fires on the known-good control"
        scored.update({"id": fault_id, "archived": True,
                       "archive_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        records.append(scored)
    return records


def _check_map(provenance: dict, variant: str) -> dict[str, dict]:
    if not provenance:
        return {}
    return {c["name"]: c for c in provenance["variants"][variant]["selected"]["checks"]}


def _automation_counts(provenance: dict, variant: str) -> dict:
    data = provenance["variants"][variant]
    checks = _check_map(provenance, variant)
    crossings = [x for x in data["selected"]["crossings"] if x["crossing"]["scheme"] in DATA_SCHEMES]
    assigned = []
    for x in crossings:
        names = x["crossing"]["checks"]
        if any(name in checks and checks[name]["origin"].startswith("automatic") for name in names):
            assigned.append(x["crossing"]["name"])
    main = [c for c in checks.values() if c["kind"] == "check"]
    auto = [c for c in main if c["origin"].startswith("automatic")]
    explicit = [c for c in main if c["origin"] == "explicit_yaml"]
    return {"structural_crossings": len(crossings), "crossings_with_auto": len(assigned),
            "assigned_crossing_names": assigned,
            "auto_checks": len(auto), "explicit_checks": len(explicit),
            "auto_executed": sum(c["executed"] for c in auto),
            "explicit_executed": sum(c["executed"] for c in explicit),
            "standalone_auto": sum(c["origin"].startswith("automatic") and not c["crossings"] for c in main),
            "standalone_explicit": sum(c["origin"] == "explicit_yaml" and not c["crossings"] for c in main)}


def run_mode(case: dict, suite: dict, mode: str, executor: str, run_dir: Path) -> dict:
    cfg, metadata = prepare_case(case, run_dir, mode)
    out = run_dir / "runs" / case["id"].replace("/", "__") / mode
    record = {"case": case["id"], "example": case["example"], "variant": case["variant"], "mode": mode,
              **metadata}
    try:
        start = time.monotonic()
        result = run(cfg, out, make_executor(executor), parallel=4, log=lambda _: None)
        elapsed = time.monotonic() - start
        raw = json.loads((out / "results.json").read_text(encoding="utf-8"))
        provenance = json.loads((out / "provenance.json").read_text(encoding="utf-8"))
        baseline_raw = None
        if case["variant"] != "base":
            baseline_path = run_dir / "runs" / f"{case['example']}__base" / mode / "results.json"
            if baseline_path.is_file():
                baseline_raw = json.loads(baseline_path.read_text(encoding="utf-8"))
        record.update({"status": "completed", "seconds": elapsed,
                       "counts": _automation_counts(provenance, case["variant"]),
                       "faults": _score(case, suite, raw, baseline_raw),
                       "results": str((out / "results.json").relative_to(run_dir)),
                       "provenance": str((out / "provenance.json").relative_to(run_dir)),
                       "mismatches": result.mismatches})
    except Exception as exc:
        record.update({"status": "error", "error": str(exc), "traceback": traceback.format_exc()})
    return record


def _illustrations(run_dir: Path) -> str:
    lines = ["# Примеры прослеживаемости", ""]
    requests = [("gray_sync__base", "base", "u_tx.ptr->u_sync.s1"),
                ("handshake_mux__data_changes", "data_changes", "u_tx.data->u_rx.data_out"),
                ("async_fifo__overflow", "overflow", None)]
    for case_id, variant, crossing_name in requests:
        prov_path = run_dir / "runs" / case_id / "H" / "provenance.json"
        if not prov_path.is_file():
            continue
        data = json.loads(prov_path.read_text(encoding="utf-8"))["variants"][variant]
        lines.append(f"## {case_id.replace('__', '/')}")
        if crossing_name:
            crossing = next(x for x in data["selected"]["crossings"] if x["crossing"]["name"] == crossing_name)
            xc = crossing["crossing"]
            lines.append(f"Путь: `{xc['src']['signal']} → {xc['dst']['signal']}`, схема `{xc['scheme']}`.")
            names = xc["checks"]
        else:
            lines.append("Граница FIFO; ручной интерфейсный монитор отделён от автоматических проверок указателей.")
            names = ["fifo"]
        for name in names:
            check = next(c for c in data["selected"]["checks"] if c["name"] == name)
            models = [f"{m['model']}={m['status']}" for e in check["executions"] for m in e["models"]]
            lines.append(f"- `{name}` ({check['origin']}), `{check['template']}`, параметры "
                         f"`{json.dumps(check['params'], ensure_ascii=False, sort_keys=True)}`; "
                         f"исполнения: {', '.join(models) or check['executions'] and 'есть' or 'не запускался'}; "
                         f"статус: {', '.join(e['status'] for e in check['executions']) or 'нет'}.")
        verdicts = [f"{v['crossing']}={v['verdict']}" for v in data["verdicts"]]
        lines.append("Вердикты: " + ", ".join(verdicts) + ".")
        if case_id == "async_fifo__overflow":
            auto_path = run_dir / "runs" / case_id / "A" / "provenance.json"
            if auto_path.is_file():
                auto = json.loads(auto_path.read_text(encoding="utf-8"))["variants"][variant]
                fifo = [f"{c['name']}={e['status']}" for c in auto["selected"]["checks"]
                        if c["template"] == "fifo" for e in c["executions"]]
                lines.append("Интерфейсная проверка FIFO в режиме A: " + (", ".join(fifo) or "нет") + ".")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--executor", default=os.environ.get("OFCDC_EXECUTOR", "local"))
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--case", action="append")
    args = ap.parse_args()
    run_dir = args.run_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    suite = json.loads((ROOT / "benchmarks" / "suite.json").read_text(encoding="utf-8"))
    cases = [c for c in suite["cases"] if not args.case or c["id"] in args.case]
    records = []
    for case in cases:
        for mode in ("A", "H"):
            record = run_mode(case, suite, mode, args.executor, run_dir)
            records.append(record)
            print(f"{case['id']} {mode}: {record['status']}", flush=True)
    write_json(run_dir / "automation_records.json", records)
    rows = []
    for r in records:
        counts = r.get("counts", {})
        found = sum(f["detected"] is True for f in r.get("faults", []))
        rows.append({"example": r["example"], "variant": r["variant"], "mode": r["mode"],
                     "status": r["status"], "comparable": r["comparable"],
                     **{key: counts.get(key, "") for key in
                        ("structural_crossings", "crossings_with_auto", "auto_checks", "explicit_checks",
                         "auto_executed", "explicit_executed", "standalone_auto", "standalone_explicit")},
                     "faults_known": len(r.get("faults", [])), "faults_found": found,
                     "manual_references": ";".join(r["manual_references"]),
                     "results": r.get("results", ""), "provenance": r.get("provenance", "")})
    fields = ["example", "variant", "mode", "status", "comparable", "structural_crossings",
              "crossings_with_auto", "auto_checks", "explicit_checks", "auto_executed", "explicit_executed",
              "standalone_auto", "standalone_explicit", "faults_known", "faults_found", "manual_references",
              "results", "provenance"]
    write_csv(run_dir / "automation.csv", fields, rows)

    jasper_rows = []
    for case in cases:
        by_mode = {r["mode"]: r for r in records if r["case"] == case["id"]}
        archived = _jasper_score(case, suite)
        for fault in archived:
            row = {"case": case["id"], "fault": fault["id"], "jasper_detected": fault["detected"],
                   "jasper_evidence": ";".join(fault["evidence"]), "archive_sha256": fault.get("archive_sha256", "")}
            for mode in ("A", "H"):
                current = next((f for f in by_mode[mode].get("faults", []) if f["id"] == fault["id"]), None)
                row[f"{mode}_detected"] = current["detected"] if current else None
                row[f"{mode}_evidence"] = ";".join(current["evidence"]) if current else "no corresponding check"
            h_checks = by_mode["H"].get("counts", {})
            row["manual_monitor_in_H"] = bool(h_checks.get("standalone_explicit"))
            row["comparability"] = ("archived automatic commercial result; property class and environment must be reviewed"
                                    if row["manual_monitor_in_H"] else
                                    "automatic property-name mapping; archived result, no new commercial run")
            jasper_rows.append(row)
    write_csv(run_dir / "jasper.csv", list(jasper_rows[0].keys()) if jasper_rows else
              ["case", "fault", "A_detected", "H_detected", "jasper_detected"], jasper_rows)
    (run_dir / "illustrations.md").write_text(_illustrations(run_dir), encoding="utf-8")
    write_json(run_dir / "automation_manifest.json", {
        "executor": normalized_executor(args.executor), "parallel_cases": 1, "parallel_jobs": 4,
        "cases": len(cases), "errors": [r["case"] + "/" + r["mode"] for r in records if r["status"] != "completed"],
        "files": file_manifest(run_dir, [run_dir / "automation.csv", run_dir / "automation_records.json",
                                        run_dir / "jasper.csv", run_dir / "illustrations.md"])})
    return int(any(r["status"] != "completed" for r in records))


if __name__ == "__main__":
    raise SystemExit(main())
