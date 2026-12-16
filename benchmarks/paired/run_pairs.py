#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the same elaborated RTL through selected tools. Preserve native evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run as directed
from open_formal_cdc.binding_guard import audit_bindings
from open_formal_cdc.config import load_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run
from open_formal_cdc.results import parse_task


def write(path, obj):
    path.write_text(json.dumps(obj, sort_keys=True, indent=2) + "\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def native_opencdc(exe, rtl, top, root):
    target = root / "opencdc.json"
    command = [exe, "check", str(rtl), "--top", top, "--format", "json",
               "--jobs", "2", "--out", str(target)]
    p = subprocess.run(command, timeout=60, capture_output=True, text=True)
    if p.returncode not in (0, 1) or not target.exists():
        raise RuntimeError(f"OpenCDC exit {p.returncode}: {p.stderr[-300:]}")
    doc = json.loads(target.read_text())
    if (doc["analysis_status"] != "complete" or len(doc["findings"]) != doc["finding_count"]
            or (p.returncode == 1 and doc["signoff"]["status"] != "FAIL")):
        raise RuntimeError(doc["analysis_status"])
    return {"findings": doc["findings"], "count": doc["finding_count"], "returncode": p.returncode}


def collect(cfg, folder, functional):
    cfg.options.functional_capture = functional
    cfg.options.toggle_checks = functional
    result = run(cfg, folder, make_executor("local"), parallel=4, log=lambda msg: None)
    model, prov = [json.loads((folder / f).read_text()) for f in ("cdc_model.json", "provenance.json")]
    audit = list(audit_bindings(model, prov, root=folder))
    checks = {}
    for o in result.outcomes:
        evidence = {}
        for m in o.models:
            task = folder / o.variant / "jobs" / o.check / ("job_" + m.model)
            def status(mode):
                path = Path(str(task) + "_" + mode) / "status"
                return path.read_text().split()[0] if path.exists() else "MISSING"
            record = dict(status=m.status, prove=status("prove"), cover=status("cover"))
            cover = parse_task(Path(str(task) + "_cover"))
            record["reached"] = sorted({name.split(".")[-1] for name, _ in cover.reached})
            if m.status == "cex" and m.trace and Path(m.trace).is_file():
                record.update(trace=digest(Path(m.trace)), step=m.step)
            evidence[m.model] = record
        checks[o.check] = evidence
    return {"checks": checks, "audit": audit,
            "paths": {v.crossing: v.verdict for v in result.verdicts}}


def verdict(row):
    """The oracle is scoped to this fixture and both time models."""
    name = row["case"]
    full = row["extended"]
    path = full["paths"].get("word->received")
    if not path or any(r["errors"] or r.get("next_state") != "match" for r in full["audit"]):
        return False
    for check, models in full["checks"].items():
        if set(models) != {"ticks", "clk2ff"} or len({r["status"] for r in models.values()}) != 1:
            return False
        for r in models.values():
            goals = ["c_capture", "c_data_change"] if check == "en_word__received" else ["c_req"]
            if r.get("reached") != goals:
                return False
            if r["status"] == "proven" and (r["cover"], r["prove"]) == ("PASS", "PASS"):
                continue
            if r["status"] == "cex" and r["prove"] == "FAIL" and r.get("trace"):
                continue
            return False
    if name in {"split", "swap", "bypass"}:
        return path == "no_scheme" and "en_word__received" not in full["checks"]
    if not any(r["crossing"] == "word->received" for r in full["audit"]):
        return False
    expected = "cex" if name == "early" or name.endswith("_msb") else "proven"
    targets = {"en_word__received": expected}
    if name in ("base", "early", "mux_msb"):
        targets["consumed_phase"] = "cex" if name == "early" else "proven"
    if name != "early":
        targets["hs_phase"] = "proven"
    return (path == ("unsafe" if expected == "cex" else "safe") and
            all(full["checks"].get(k, {}).get("ticks", {}).get("status") == v for k, v in targets.items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--jasper", action="store_true")
    parser.add_argument("--opencdc", metavar="BINARY")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    original = HERE / "channel.yaml"
    for v in load_config(original).variants:
        folder = out / v.name
        folder.mkdir()
        rtl = folder / "channel.sv"
        text = (HERE / "channel.sv").read_text()
        for key, value in v.params.items():
            field = f"parameter int {key} = 0"
            if text.count(field) != 1:
                raise ValueError(key)
            text = text.replace(field, f"parameter int {key} = {value}")
        rtl.write_text(text)
        cfg = load_config(original)
        cfg.design.files = [rtl]
        cfg.variants = cfg.variants[:1]
        row = dict(case=v.name, rtl=digest(rtl), params=v.params, config=digest(original))
        for mode in ("standard", "extended"):
            row[mode] = collect(cfg, folder / mode, mode == "extended")
        row["pass"] = verdict(row)
        if args.opencdc:
            row["opencdc"] = native_opencdc(args.opencdc, rtl, "channel", folder)
        if args.jasper:
            raw = directed.run_jasper({"id": v.name}, cfg, folder, rtl, 180)["raw"]
            if raw["returncode"] or not all((folder / "jasper" / f).is_file()
                                           for f in ("summary.rpt", "violations.csv")):
                raise RuntimeError(f"Jasper did not complete {v.name}")
            row["jasper"] = {k: raw[k] for k in ("properties", "violations")}
        if digest(rtl) != row["rtl"]:
            raise RuntimeError("input changed")
        rows.append(row)
        write(out / "pairs.json", rows)
        print(v.name, row["pass"], flush=True)
    return int(not all(r["pass"] for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
