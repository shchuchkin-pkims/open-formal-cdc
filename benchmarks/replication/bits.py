#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bit sensitivity of the generated monitor on the original receiver RTL."""
import argparse
import json
import re
from pathlib import Path

from families import HERE, config, digest, once
from open_formal_cdc.binding_guard import audit_bindings
from open_formal_cdc.executor import LocalExecutor
from open_formal_cdc.flow import run
from open_formal_cdc.results import parse_task
from open_formal_cdc.vcdtab import read_vcd


def witness(trace, check, step):
    prefix = f"chk_{check}."
    keys = [prefix + s for s in ("act", "valid", "en", "data", "d_last")]
    for _, row in read_vcd(trace, ["smt_step", *keys])[1]:
        if int(row["smt_step"], 0) == step and all(int(row[k], 0) for k in keys[:3]):
            delta = int(row[keys[3]], 0) ^ int(row[keys[4]], 0)
            if delta:
                return delta
    raise ValueError("counterexample missing at reported step")


def analyze(entry, rtl, folder, width):
    cfg = config(entry, rtl)
    cfg.options.functional_capture = True
    output = run(cfg, folder, LocalExecutor(), 2, log=lambda _: None)
    model, prov = [json.loads((folder / f).read_text()) for f in ("cdc_model.json", "provenance.json")]
    paths = model["variants"]["base"]["crossings"]
    matches = [x for x in paths if x["from"]["signal"].split(".")[-1] == entry["source"]
               and x["to"]["signal"].split(".")[-1] in (entry["dest"], "r_dst_data")]
    if len(matches) != 1:
        return dict(status="ambiguous")
    x = matches[0]
    proposed = [o for o in output.outcomes if o.check in x["checks"] and o.template == "en_stable"]
    if not proposed:
        return dict(status="absent")
    item, = proposed
    binding, = [b for b in audit_bindings(model, prov, folder, selected_only=True)
                if b["check"] == item.check]
    if binding["errors"] or binding.get("next_state") != "match":
        return dict(status="unverified", check=item.check)
    signals = x["structure"]["bits"]
    if signals != [[i, i] for i in range(width)]:
        return dict(status="width_mismatch")
    evidence = {}
    for m in item.models:
        job = folder / "base/jobs" / item.check
        proof, cover = [parse_task(job / f"job_{m.model}_{t}") for t in ("prove", "cover")]
        rec = dict(status=m.status, proof=proof.status, cover=cover.status)
        if m.status == "proven":
            if (proof.status != "PASS" or cover.status != "PASS"
                    or {n.split(".")[-1] for n, _ in cover.reached} != {"c_capture", "c_data_change"}):
                raise ValueError(job)
        if m.status == "cex":
            if len(proof.failed) != 1 or not proof.failed[0][0].endswith(".p_stable"):
                raise ValueError(job)
            trace, = proof.traces
            rec.update(delta=witness(trace, item.check, m.step), step=m.step, trace=digest(Path(trace)))
        evidence[m.model] = rec
    if set(evidence) != {"ticks", "clk2ff"}:
        raise ValueError(item.check)
    return dict(status=item.status, check=item.check, models=evidence)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("initial", type=Path)
    ap.add_argument("supplement", type=Path)
    ap.add_argument("out", type=Path)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    cases = {}
    for manifest, root in (("families.json", args.initial), ("supplement.json", args.supplement)):
        for k, spec in json.loads((HERE / manifest).read_text()).items():
            cases[k] = (spec, root / k / "control/original/dut.sv")
    records = []
    for k, (spec, source) in cases.items():
        for width in ([8, 4, 16, 32] if k in ("moaz", "four", "sai") else [8]):
            text = source.read_text()
            if width != 8:
                text, n = re.subn(r"(parameter\s+(?:int\s+)?(?:DATA_)?WIDTH\s*=\s*)8\b",
                                  lambda m: m[1] + str(width), text)
                if n != 1:
                    raise ValueError((k, width, n))
            for bit in [None, *(range(width) if width == 8 else (0, width-1))]:
                path = out / k / str(width) / str(bit if bit is not None else "control")
                path.mkdir(parents=True)
                rtl = path / "dut.sv"
                replacement = spec["after"] if bit is None else once(spec["after"], "8'h80", f"{width}'h{1<<bit:x}")
                rtl.write_text(text if bit is None else once(text, spec["before"], replacement))
                row = dict(family=k, width=width, bit=bit, sha256=digest(rtl))
                try:
                    row.update(analyze(spec, rtl, path / "run", width))
                except (ValueError, RuntimeError, OSError, KeyError) as exc:
                    row.update(status="error")
                    (path / "diagnostic.txt").write_text(str(exc))
                records.append(row)
                (out / "bits.json").write_text(json.dumps(records, indent=2) + "\n")
                print(k, width, bit, row["status"], flush=True)


if __name__ == "__main__":
    main()
