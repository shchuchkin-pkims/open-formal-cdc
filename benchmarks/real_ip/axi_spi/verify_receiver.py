#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit the sampled pointer, FIFO controls, and SPI-to-AXI address witnesses."""
import argparse
from collections import Counter, deque
from dataclasses import replace
import csv
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from open_formal_cdc.config import load_config
from open_formal_cdc.frontend import source_names
from open_formal_cdc.jobs import build_job
from open_formal_cdc.netlist import Netlist
from open_formal_cdc.results import parse_task
from open_formal_cdc.vcdtab import read_vcd
from verify import check_inputs, read, require

IP = Path(__file__).resolve().parent


def replay(run, spec, mutant=False):
    """Match recorded jobs to the current sources, including the ablation."""
    check_inputs(run)
    cfg = load_config(IP / spec)
    base = run / "base"
    files = source_names(cfg.design)
    for path, staged in zip(cfg.design.files, files, strict=True):
        data = path.read_bytes()
        if mutant and path.name == "dc_data_buffer.sv":
            target = b"data[write_pointer_bin] <= write_data;"
            require(data.count(target) == 1, path)
            data = data.replace(target, target + b"\n            else data <= '0;")
        require(data == (base / "rtl" / staged).read_bytes(), path)
    netlist = Netlist.load(base / "frontend/netlist.json", cfg.design.top)
    results = {r["check"]: r for r in read(run / "results.json")["results"]}
    with TemporaryDirectory() as directory:
        for check in cfg.checks:
            if mutant and check.name != "queue":
                continue
            checks = [check]
            if cfg.options.msi_ablate and check.params.get("msi"):
                checks.append(replace(check, name=check.name + "_noms", params={**check.params, "msi": []}))
            for c in checks:
                job = build_job(cfg, cfg.design, netlist, c, files, Path(directory) / c.name, "../../rtl")
                root = base / "jobs" / c.name
                for generated in job.dir.iterdir():
                    require(generated.read_bytes() == (root / generated.name).read_bytes(), generated)
                model, = job.time_models
                cover = parse_task(root / f"job_{model}_cover")
                reached = {name.removeprefix("ofcdc_top.") for name, _ in cover.reached}
                require(cover.status == "PASS" and reached == set(job.instance.covers), root)
                prove = parse_task(root / f"job_{model}_prove")
                if c.name == "aw_hold":
                    require(prove.status in ("FAIL", "TIMEOUT"), root)
                    prove = parse_task(root / f"job_{model}_witness")
                fails = mutant or spec == "address.yaml" or c.name == "sampled_token"
                require(prove.status == ("FAIL" if fails else "PASS"), root)
                require(results[c.name]["status"] == ("cex" if fails else "proven"), c.name)
                if fails:
                    require(len(prove.failed) == len(prove.traces) == 1, c.name)
                    require(prove.failed[0][1] == results[c.name]["models"][0]["step"], c.name)
    return files


def trace(task, label, keys):
    proof = parse_task(task)
    (failure, step), = proof.failed
    require(failure == "ofcdc_top." + label, task)
    _, transitions = read_vcd(proof.traces[0], ["smt_step", *keys])
    table = {}
    for _, row in transitions:
        i = int(row["smt_step"], 0)
        if 4 <= i <= step and i not in table:
            table[i] = {k: int(row[k], 0) for k in keys}
    require(set(table) == set(range(4, step + 1)), task)
    return step, table


def pointer(run):
    root = run / "base/jobs/sampled_token/job_ticks_prove"
    middle = "u_dut.u_dout.empty_synch.d_middle"
    end, t = trace(root, "chk_sampled_token.p_nonew",
                   ["ofcdc_s0", "ofcdc_s1", "ofcdc_mi0", "tick_r", middle])
    value = t[end]["ofcdc_s1"]
    require(value not in {r["ofcdc_s0"] for r in t.values()}, root)
    # In ticks, the values before a receiver event are in the event's row.
    capture, forward = [i for i in range(4, end) if t[i]["tick_r"]][-2:]
    old, new = t[capture - 1]["ofcdc_s0"], t[capture]["ofcdc_s0"]
    require(value == t[capture]["ofcdc_mi0"] == t[forward][middle], root)
    require(new == (((old << 1) & 255) | (old >> 7)), root)
    require(((value ^ old) & (value ^ new)) == 0 and value.bit_count() in (1, 3), root)
    return dict(old=hex(old), new=hex(new), mixed=hex(value), capture=capture, observed=end)


def lost_word(run, check):
    root = run / "base/jobs" / check / "job_ticks_prove"
    keys = ["tick_w", "tick_r", "ofcdc_in_valid_a", "ofcdc_out_ready_a", "ofcdc_in_data_a",
            "ofcdc_out_valid_b", "ofcdc_in_ready_b", "ofcdc_out_data_b"]
    end, t = trace(root, f"chk_{check}.p_data", keys)
    queue = deque()
    for i, row in t.items():
        if row["tick_r"] and row["ofcdc_out_valid_b"] and row["ofcdc_in_ready_b"]:
            require(queue, root)
            expected = queue.popleft()
            actual = row["ofcdc_out_data_b"]
            if expected != actual:
                require(i == end, root)
                return dict(step=i, expected=hex(expected), actual=hex(actual))
        if row["tick_w"] and row["ofcdc_in_valid_a"] and row["ofcdc_out_ready_a"]:
            queue.append(row["ofcdc_in_data_a"])
    raise ValueError(f"no observable loss in {root}")


def addresses(run):
    root = run / "base/jobs/aw_hold/job_clk2ff_witness"
    addr, valid, ready = "ofcdc_out_axi_master_aw_addr", "ofcdc_out_axi_master_aw_valid", "ofcdc_in_axi_master_aw_ready"
    cs, sdi = "ofcdc_in_spi_cs", "ofcdc_in_spi_sdi0"
    end, t = trace(root, "chk_aw_hold.p_hold", ["clk_spi", "clk_axi", cs, sdi, addr, valid, ready])
    # clk2fflogic samples the values from the step before each rising edge.
    def edges(clk):
        return [i-1 for i in range(5, end+1) if t[i][clk] and not t[i-1][clk]]

    frames = []
    selected = False
    for i in edges("clk_spi"):
        if not t[i][cs]:
            if not selected:
                frames.append("")
            frames[-1] += str(t[i][sdi])
        selected = not t[i][cs]
    require(len(frames) == 2 and len(frames[0]) == 72, frames)
    decoded = [int(bits[8:40], 2) for bits in frames]
    require(decoded == [0x1000, 0x2000] and all(bits[:8] == "00000010" for bits in frames), frames)
    axi = edges("clk_axi")
    changes = [(i, j) for i, j in zip(axi, axi[1:]) if t[i][valid] and not t[i][ready]
               and t[j][valid] and t[i][addr] != t[j][addr]]
    (a, b), = changes
    require(b + 1 == end and [t[a][addr], t[b][addr]] == decoded, root)
    require(not any(t[i][ready] for i in axi), root)
    report = dict(step=end, spi_addresses=list(map(hex, decoded)), axi_samples=[a, b])
    for name in ("addr_init", "wrap_read", "wrap_write"):
        prefix = f"chk_{name}."
        job = run / "base/jobs" / name / "job_clk2ff_prove"
        step, data = trace(job, prefix + "p_stable", [prefix + k for k in ("act", "valid", "en", "data", "d_last")])
        row = data[step]
        require(all(row[prefix + k] for k in ("act", "valid", "en")), job)
        before, after = row[prefix + "d_last"], row[prefix + "data"]
        require(before != after, job)
        report[name] = dict(step=step, old=hex(before), new=hex(after))
    return report

def simulations(run, sim):
    rtl = sim / "base/rtl"
    for source in (run / "base/rtl").iterdir():
        require(source.read_bytes() == (rtl / source.name).read_bytes(), source)
    folder = sim / "address_sim"
    counts = Counter()
    for name, size in (("sweep", 108), ("wrap", 96)):
        rows = list(csv.DictReader((folder / f"{name}.csv").read_text().splitlines()))
        seen = set()
        for r in rows:
            half = int(r["spi_ns"]) // 2
            suffix = (f"{half}_{r['gap']}_{r['delay']}" if name == "sweep" else
                      f"wrap_{half}_{r['register']}_{r['delay']}_{r['change']}")
            require(suffix not in seen, suffix)
            seen.add(suffix)
            for model in ("iverilog_rtl", "iverilog_net", "verilator_rtl", "verilator_net"):
                log = folder / f"{model}_{suffix}.txt"
                text = log.read_text()
                aw = re.findall(r"^aw=(\d+) addr=(\w+) ns=(\d+)$", text, re.M)
                w = re.findall(r"^w=(\d+) data=(\w+) strb=(\w+)$", text, re.M)
                require(aw == [(str(i), r[k+"_addr"], r[k+"_ns"])
                               for i, k in enumerate(("first", "second"))], log)
                require(w == [("0", "13579bdf"*2, r["first_strb"]), ("1", "2468ace0"*2, r["second_strb"])], log)
                require(f"waits={r['delay']} violations={r['violations']}" in text, log)
                require(text.count("changed_ns=") == int(r["violations"]), log)
            expected = [(0x1000, 15), (0x2000, 15) if name == "sweep" else (0x1004, 240)]
            observed = [(int(r[k+"_addr"], 16), int(r[k+"_strb"], 16)) for k in ("first", "second")]
            mismatch = sum(x != y for x, y in zip(expected, observed))
            require(mismatch == int(r["mismatches"]), r)
            counts[f"{name}_mismatches_{mismatch}_hold_{r['violations']}"] += 1
        require(len(seen) == size, name)
    return counts


def main(args):
    files = replay(args.address, "address.yaml")
    fifo = replay(args.fifo, "fifo.yaml")
    replay(args.loss / "run", "fifo.yaml", mutant=True)
    for name in fifo:
        data = (args.fifo / "base/rtl" / name).read_bytes()
        require(data == (args.address / "base/rtl" / name).read_bytes(), name)
    report = dict(pointer=pointer(args.fifo), address=addresses(args.address),
                  mutation={n: lost_word(args.loss / "run", n) for n in ("queue", "queue_noms")},
                  simulations=simulations(args.address, args.sim or args.address))
    if args.jasper:
        record = read(args.jasper)
        require(record["case"] == "axi_spi/base" and record["status"] == "completed"
                and record["tool"] == "jasper", args.jasper)
        sources = [Path(s).name for s in record["runs"][-1]["sources"]]
        require(sources == files, sources)
        digest = hashlib.sha256()
        for name in sources:
            digest.update((args.address / "base/rtl" / name).read_bytes())
        require(digest.hexdigest() == record["source_sha256"], args.jasper)
        report["jasper_rtl_sha256"] = digest.hexdigest()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for directory in ("address", "fifo", "loss"):
        parser.add_argument(directory, type=Path)
    parser.add_argument("--sim", type=Path)
    parser.add_argument("--jasper", type=Path)
    main(parser.parse_args())
