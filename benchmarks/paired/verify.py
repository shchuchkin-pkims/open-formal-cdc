#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit saved SBY tasks, traces, SAT logs and native control/mutant signatures."""
import argparse
import csv
import json
from pathlib import Path

from run_pairs import HERE, digest, load_config, verdict
from open_formal_cdc.results import parse_task
from open_formal_cdc.vcdtab import read_vcd

PAIRS = [("base", "mux_msb"), ("sop", "sop_msb"), ("xor", "xor_msb"), ("demorgan", "demorgan_msb")]


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def check_witness(path, case, check):
    for _, values in read_vcd(path)[1]:
        prefix = f"chk_{check}."
        signals = {k[len(prefix):]: int(v, 0) for k, v in values.items()
                   if k.startswith(prefix) and v.startswith("0x")}
        if not signals.get("valid") or not signals.get("act"):
            continue
        if check == "en_word__received" and signals["en"]:
            delta = signals["data"] ^ signals["d_last"]
            if delta:
                require(not case.endswith("_msb") or delta == 0x80, (case, delta))
                return
        if check == "consumed_phase" and signals["req"] != signals["prev_req"]:
            if signals["prev_req"] != signals["prev_ack"]:
                return
    raise ValueError(f"missing violation in {path}")


def native(row):
    jasper = row.get("jasper", {})
    prop = [p["status"] for p in jasper.get("properties", []) if p["name"] == "CDC_received_datapath_stable"]
    alerts = sorted(v["Check"] for v in jasper.get("violations", []))
    oc = sorted((f["rule_id"], f["source"], f["dest"]) for f in row.get("opencdc", {}).get("findings", [])
                if f["severity"] == "error")
    return ",".join(prop) or "-", ",".join(alerts) or "-", oc


def verify(root, native_root):
    rows = json.loads((root / "pairs.json").read_text())
    sat = json.loads((root / "sat.json").read_text())
    data = json.loads((native_root / "pairs.json").read_text())
    variants = load_config(HERE / "channel.yaml").variants
    expected = [v.name for v in variants]
    for group in (rows, sat, data):
        require([r["case"] for r in group] == expected, "missing or duplicated case")
    output, signatures = [], {}
    for row, proof, external, variant in zip(rows, sat, data, variants):
        name = row["case"]
        folder = root / name
        require(row["params"] == variant.params and row["config"] == digest(HERE / "channel.yaml"), name)
        source = (HERE / "channel.sv").read_text()
        for k, value in variant.params.items():
            source = source.replace(f"parameter int {k} = 0", f"parameter int {k} = {value}")
        require(source == (folder / "channel.sv").read_text(), name)
        require(row["rtl"] == external["rtl"] == digest(folder / "channel.sv"), name)
        require(row["pass"] and verdict(row), name)
        sat_log = (folder / "identity.log").read_text()
        identity = name not in ("swap", "split", "bypass")
        message = "no model found: SUCCESS!" if identity else "model found: FAIL!"
        require(proof["identity"] == identity and "SAT proof finished - " + message in sat_log, name)
        opt = json.loads((folder / "opt.json").read_text())["modules"]["channel"]
        enabled = {b for cell in opt["cells"].values() if "EN" in cell["connections"]
                   for b in cell["connections"].get("Q", [])}
        require(len(enabled.intersection(opt["netnames"]["received"]["bits"])) == proof["opt_dff_en_bits"], name)
        for mode in ("standard", "extended"):
            run = folder / mode / "base"
            require(digest(run / "rtl/channel.sv") == row["rtl"], name)
            for check, models in row[mode]["checks"].items():
                for model, info in models.items():
                    job = run / "jobs" / check
                    prior = external[mode]["checks"][check][model]
                    require(all(info[k] == v for k, v in prior.items()), (name, "repeat", check, model))
                    prove = parse_task(job / f"job_{model}_prove")
                    cover = parse_task(job / f"job_{model}_cover")
                    require((prove.status, cover.status) == (info["prove"], info["cover"]), (name, check))
                    require(info["reached"] == sorted({n.split(".")[-1] for n, _ in cover.reached}), name)
                    if info["status"] == "cex":
                        traces = [f for f in (job / f"job_{model}_prove").glob("engine*/*.vcd")
                                  if digest(f) == info["trace"]]
                        require(prove.failed and traces, name)
                        check_witness(traces[0], name, check)
        prop, alerts, oc = native(external)
        signatures[name] = oc
        output.append([name, row["rtl"], int(identity), proof["opt_dff_en_bits"],
                       *(row[m]["paths"]["word->received"] for m in ("standard", "extended")),
                       prop, alerts, len(oc) if "opencdc" in external else "-"])
    for control, mutant in PAIRS:
        print(control, mutant, "same OpenCDC error signature:", signatures[control] == signatures[mutant]
              if "opencdc" in data[0] else "not run")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--native-root", type=Path, help="earlier run on the same sources")
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    rows = verify(args.root, args.native_root or args.root)
    if args.csv:
        with args.csv.open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(["case", "rtl_sha256", "load_identity", "opt_dff_en_bits", "standard",
                             "extended", "jasper_datapath_stable", "jasper_violations", "opencdc_errors"])
            writer.writerows(rows)
    print(len(rows), "cases checked")


if __name__ == "__main__":
    main()
