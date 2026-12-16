#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Cross-check the eight RX checks, VCD events and the optional idle-clear mutant."""
import argparse
import hashlib
import json
from pathlib import Path

from open_formal_cdc.binding_guard import audit_bindings
from open_formal_cdc.results import parse_task
from open_formal_cdc.vcdtab import read_vcd


def require(condition, label):
    if not condition:
        raise ValueError(label)


def read(path):
    return json.loads(path.read_text())


def check_inputs(run):
    root = run / "base"
    hashes = read(root / "frontend/fingerprint.json")
    for filename, digest in hashes.items():
        require(hashlib.sha256((root / filename).read_bytes()).hexdigest() == digest, filename)
    return hashes


def event(path, name, index, step, kind):
    prefix = f"chk_{name}."
    wanted = ["smt_step", "ofcdc_s0", "ofcdc_s1", "ofcdc_s2"]
    wanted += [prefix + n for n in ("act", "valid", "data", "d_last", "en")]
    _, rows = read_vcd(path, wanted)
    row = next(r for _, r in rows if int(r["smt_step"], 0) == step)
    values = {key.removeprefix(prefix): int(row[key], 0) for key in wanted}
    enabled = values["ofcdc_s1"] and values["ofcdc_s2"] == index
    require(values["act"] == values["valid"] == 1 and values["en"] == enabled, path)
    require(values["data"] == (values["ofcdc_s0"] >> (32 * index)) & 0xffffffff, path)
    changed = values["data"] != values["d_last"]
    if kind == "p_stable":
        require(changed and enabled, path)
    else:
        require((changed if kind == "c_data_change" else enabled) and not (changed and enabled), path)
    return dict(step=step, selected=values["ofcdc_s2"], data=hex(values["data"]),
                previous=hex(values["d_last"]), enabled=bool(enabled))


def audit(run, phase):
    model = read(run / "cdc_model.json")
    provenance = read(run / "provenance.json")
    indexes = list(range(8)) if phase == "original" else [3]
    outcomes = read(run / "results.json")["results"]
    require(len(outcomes) == len(indexes), run)
    bindings = list(audit_bindings(model, provenance, run))
    summaries = []
    for index in indexes:
        hi, lo = index * 32 + 31, index * 32
        name = f"en_u_dcfifo_rx_u_din_buffer_data_{hi}_{lo}__u_axiplug_curr_data_rx"
        result, = (o for o in outcomes if o["check"] == name)
        binding, = (b for b in bindings if b["check"] == name)
        require(not binding["errors"] and binding["next_state"] == "match", binding)
        path, = (x for x in model["variants"]["base"]["crossings"] if x["name"] == binding["crossing"])
        require(path["structure"]["word_index"] == index and len(path["structure"]["bits"]) == 32, path)
        job = run / "base/jobs" / name
        proof, cover = job / "job_clk2ff_prove", job / "job_clk2ff_cover"
        ys = (proof / "model/design.ys").read_text()
        yc = (cover / "model/design.ys").read_text()
        cuts = [line for line in ys.splitlines() if line.startswith("cutpoint ")]
        expected = [] if phase == "concrete" else ["cutpoint w:ctrl_data_rx_valid w:ctrl_data_rx"]
        require(cuts == expected and "cutpoint" not in yc, job)
        require("wrapper_clk2ff_cover.v" in yc and "wrapper_clk2ff_cover.v" not in ys, job)
        require("ofcdc_step" not in (proof / "src/wrapper_clk2ff.v").read_text(), job)
        require("ofcdc_step" in (cover / "src/wrapper_clk2ff_cover.v").read_text(), job)
        p, c = parse_task(proof), parse_task(cover)
        record = dict(index=index, status=result["status"], proof=p.status, proof_seconds=p.seconds,
                      cover=c.status, d_pin_bits=len(path["structure"]["bits"]))
        if phase == "original":
            require(result["status"] == "proven" and p.status == c.status == "PASS", job)
            require(len(c.reached) == len(c.traces) == 2, job)
            for (label, step), trace in zip(c.reached, c.traces):
                kind = label.removeprefix(f"ofcdc_top.chk_{name}.")
                require(kind in ("c_capture", "c_data_change") and kind not in record, label)
                record[kind] = event(Path(trace), name, index, step, kind)
        else:
            require(result["status"] == ("cex" if phase == "concrete" else "unknown"), job)
            require(p.status == "FAIL" and len(p.failed) == 1 and p.traces, job)
            label, step = p.failed[0]
            require(label == f"ofcdc_top.chk_{name}.p_stable", label)
            record["failure"] = event(Path(p.traces[0]), name, index, step, "p_stable")
        summaries.append(record)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--mutant", type=Path)
    args = parser.parse_args()
    original = check_inputs(args.run)
    summary = dict(original=audit(args.run, "original"))
    if args.mutant:
        a, b = (check_inputs(args.mutant / phase) for phase in ("abstract", "concrete"))
        require(a == b, "mutant inputs changed between runs")
        changed = {f for f in original.keys() | a.keys()
                   if f.startswith("rtl/") and original.get(f) != a.get(f)}
        require(changed == {"rtl/dc_data_buffer.sv"}, changed)
        for phase in ("abstract", "concrete"):
            summary[phase] = audit(args.mutant / phase, phase)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
