#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit the TX search, including the pre-edge sample of a committed use."""
import argparse
from pathlib import Path
import json
import shutil
from tempfile import TemporaryDirectory

from open_formal_cdc.binding_guard import audit_bindings
from open_formal_cdc.config import load_config
from open_formal_cdc.flow import structural
from open_formal_cdc.frontend import source_names
from open_formal_cdc.jobs import build_job
from open_formal_cdc.netlist import Netlist
from open_formal_cdc.results import parse_task
from open_formal_cdc.vcdtab import read_vcd
from verify import check_inputs, read, require


def regenerate(run, names, config="tx.yaml"):
    """Rebuild the monitors and SBY files from the stored elaboration."""
    cfg = load_config(Path(__file__).with_name(config))
    files = source_names(cfg.design)
    for original, target in zip(cfg.design.files, files, strict=True):
        require(original.read_bytes() == (run / "base/rtl" / target).read_bytes(), original)
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        path = root / "base/frontend/netlist.json"
        path.parent.mkdir(parents=True)
        shutil.copyfile(run / "base/frontend/netlist.json", path)
        nl = Netlist.load(path, cfg.design.top)
        _, _, checks, assumptions = structural(cfg, root, cfg.variants, names)
        require(not assumptions["base"] and {c.name for c in checks["base"]} == set(names), run)
        for check in checks["base"]:
            job = build_job(cfg, cfg.design, nl, check, files, root / check.name, "../../rtl")
            for generated in job.dir.iterdir():
                recorded = run / "base/jobs" / check.name / generated.name
                require(recorded.read_bytes() == generated.read_bytes(), recorded)


def samples(path, name):
    prefix = f"chk_{name}."
    wanted = ["smt_step", "clk_spi", "ofcdc_s0", "ofcdc_s1", "ofcdc_s2",
              "ofcdc_in_spi_cs", "ofcdc_in_spi_sdi0", "ofcdc_in_axi_master_r_valid"]
    pins = ["consume"] if name == "tx_pop" else ["data", "en", "d_last"]
    wanted += [prefix + pin for pin in [*pins, "act", "valid"]]
    _, rows = read_vcd(path, wanted)
    table = {}
    for _, row in rows:
        step = int(row["smt_step"], 0)
        if step >= 4 and step not in table:
            table[step] = {n.removeprefix(prefix): int(row[n], 0) for n in wanted}
    bits = [table[i]["ofcdc_in_spi_sdi0"] for i in range(6, 86, 2)]
    require(bits == [int(b) for b in f"{11:08b}" + "0" * 32], path)
    require(table[4]["ofcdc_in_spi_cs"] == 1, path)
    return table


def evidence(run, result, index):
    name = result["check"]
    root = run / "base/jobs" / name
    p, c, w = [parse_task(root / f"job_clk2ff_{task}") for task in ("prove", "cover", "witness")]
    require(result["status"] == "cex" and w.status == "FAIL" and p.status in ("TIMEOUT", "FAIL"), root)
    prefix = f"ofcdc_top.chk_{name}."
    expected = {"c_transfer"} if index is None else {"c_capture", "c_data_change"}
    require(c.status == "PASS" and {n.removeprefix(prefix) for n, _ in c.reached} == expected, root)
    for task in ("prove", "cover", "witness"):
        job = root / f"job_clk2ff_{task}"
        script = (job / "model/design.ys").read_text()
        suffix = "" if task == "prove" else "_cover"
        wrapper = f"wrapper_clk2ff{suffix}.v"
        require("cutpoint" not in script and "abstract -" not in script and wrapper in script, job)
        require(("ofcdc_step" in (job / "src" / wrapper).read_text()) == (task != "prove"), job)
    (label, step), = w.failed
    trace, = w.traces
    require(result["models"][0]["step"] == step, trace)
    table = samples(trace, name)
    info = dict(check=name, unrestricted=p.status, directed_step=step,
                coverage={n.removeprefix(prefix): s for n, s in c.reached})
    if index is None:
        before = table[step - 1]
        require(label == prefix + "p_available" and not before["clk_spi"] and table[step]["clk_spi"], trace)
        require(before["act"] and before["consume"] and not before["valid"], trace)
        require(before["ofcdc_s0"] and before["ofcdc_s2"] and not before["ofcdc_s1"]
                and not before["ofcdc_in_spi_cs"], trace)
        require(not any(table[i]["ofcdc_in_axi_master_r_valid"] for i in range(6, step)), trace)
        info.update(sample=step - 1, consume=True, available=False)
    else:
        at = table[step]
        require(label == prefix + "p_stable" and at["act"] and at["valid"] and at["en"], trace)
        require(at["ofcdc_s2"] == index and not at["ofcdc_s1"] and not at["ofcdc_in_spi_cs"], trace)
        require(at["data"] == (at["ofcdc_s0"] >> (index * 32)) & 0xffffffff, trace)
        require(at["data"] != at["d_last"], trace)
        info.update(index=index, previous=hex(at["d_last"]), current=hex(at["data"]))
    return info


def main(run, rings):
    hashes = check_inputs(run)
    model, provenance = read(run / "cdc_model.json"), read(run / "provenance.json")
    bindings = list(audit_bindings(model, provenance, run, selected_only=True))
    require(len(bindings) == 8 and all(not r["errors"] and r["next_state"] == "match" for r in bindings), run)
    results = read(run / "results.json")["results"]
    regenerate(run, [o["check"] for o in results])
    paths = [p for p in model["variants"]["base"]["crossings"] if p["scheme"] == "mux_select"]
    require(len(paths) == 8 and len(results) == 9, run)
    summary = []
    for index in range(8):
        name = f"en_u_dcfifo_tx_u_din_buffer_data_{32*index+31}_{32*index}__u_slave_sm_tx_data"
        path, = (p for p in paths if name in p["checks"])
        require(path["structure"]["word_index"] == index and path["verdict"] == "warning", path)
        result, = (o for o in results if o["check"] == name)
        summary.append(evidence(run, result, index))
    pop, = (o for o in results if o["check"] == "tx_pop")
    report = dict(indexed=summary, consumption=evidence(run, pop, None))
    if rings:
        require(hashes == check_inputs(rings), "different elaborations")
        records = read(rings / "results.json")
        regenerate(rings, [o["check"] for o in records["results"]])
        report["rings"] = {}
        for side in ("rx", "tx"):
            name = f"ring_u_dcfifo_{side}_u_din_write_tr_state"
            record, = (o for o in records["results"] if o["check"] == name)
            job = rings / "base/jobs" / name
            p, c = [parse_task(job / f"job_clk2ff_{task}") for task in ("prove", "cover")]
            require(record["status"] == "proven" and p.status == c.status == "PASS", job)
            covers = {n.removeprefix(f"ofcdc_top.chk_{name}."): s for n, s in c.reached}
            require(set(covers) == {"c_hold", "c_move"}, job)
            report["rings"][side] = covers
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--rings", type=Path)
    args = parser.parse_args()
    main(args.run, args.rings)
