#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Cross-check DMI handshakes during warm resets on RTL and flattened logic."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import shutil
import subprocess

from open_formal_cdc.frontend import copy_sources, read_commands, stage_includes
from run_bridge import IP, prepare


KINDS = ["control", "clear", "jtag_reset", "core_reset"]
WORDS = {"req": [0x101AABBCCDD, 0x00233445566, 0x1FC01234567],
         "rsp": [0x211223344, 0x1778899AA, 0x3FEDCBA98]}
CLOCKS = [(6, 10), (10, 6), (6, 6)]


def require(ok, label):
    if not ok:
        raise ValueError(label)


def run(root, name, *cmd):
    log = root / (name + ".log")
    with log.open("w") as stream:
        result = subprocess.run(cmd, cwd=root, stdout=stream, stderr=subprocess.STDOUT, timeout=150)
    require(result.returncode == 0, f"{cmd[0]} failed, see {log}")
    return log


def build(root, mutant):
    cfg = prepare(root, mutant)
    design = stage_includes(cfg.design, reuse=True)
    files = copy_sources(design, root)
    shutil.copyfile(IP / "recovery_tb.sv", root / "recovery_tb.sv")
    hashes = {f: sha256((root / f).read_bytes()).hexdigest()
              for f in [*files, *design.headers, "recovery_tb.sv"]}
    commands = read_commands(design, files)
    commands += ["techmap t:$bwmux", "opt_clean", "write_verilog -noattr net.v"]
    (root / "flatten.ys").write_text("\n".join(commands) + "\n")
    run(root, "yosys", "yosys", "-q", "-m", "slang", "flatten.ys")
    run(root, "net", "iverilog", "-g2012", "-s", "recovery_tb", "-o", "net.vvp",
        "net.v", "recovery_tb.sv")
    run(root, "rtl", "verilator", "--binary", "-j", "2", "--timing", "--top-module",
        "recovery_tb", "-Wno-fatal", "-Wno-TIMESCALEMOD", "--Mdir", "obj",
        *[a for a in design.slang_args if a != "-DVERILATOR"], *files, "recovery_tb.sv")
    return hashes


def events(log):
    rows = []
    for line in log.read_text().splitlines():
        if line.startswith("E "):
            _, time, signal, value = line.split()
            rows.append((int(time), signal, value.lower()))
    require(rows and rows[-1][1:] == ("done", "00"), log)
    return rows


def check(rows, kind, stalled, mutant, label, ha, hb, phase):
    (start, _, before), = (e for e in rows if e[1] == "before")
    (resume, _, after), = (e for e in rows if e[1] == "resume")
    require(before == ("11" if stalled else "00"), (label, before))
    require(after == ("11" if kind == "control" else "00"), (label, after))
    # Check the actual sampled pulse length, not just the requested case.
    half = hb if kind == "core_reset" else ha
    count = {"control": 0, "clear": 1, "jtag_reset": 4, "core_reset": 4}[kind]
    pulses = [e for e in rows if e[1] in KINDS]
    require(pulses == [(start + (2*i+1)*half, kind, "1") for i in range(count)], (label, pulses))
    for t, signal, _ in rows:
        if signal in ("req_in", "rsp_out", "clear", "jtag_reset"):
            require(t % (2 * ha) == ha, (label, t, signal))
        elif signal in ("rsp_in", "req_out", "core_reset"):
            require((t-phase) % (2 * hb) == hb, (label, t, signal))
        else:
            require(signal in ("before", "resume", "done"), signal)
    errors = []
    for side, offered in WORDS.items():
        writes = [(t, int(v, 16)) for t, s, v in rows if s == side + "_in"]
        reads = [(t, int(v, 16)) for t, s, v in rows if s == side + "_out"]
        require([v for _, v in writes] == offered, (label, writes))
        require(writes[0][0] < start < resume < writes[1][0], (label, writes))
        expected = writes if kind == "control" else writes[1:]
        require(len(expected) == len(reads), (label, reads))
        for i, ((sent, word), (received, value)) in enumerate(zip(expected, reads, strict=True)):
            require(received > max(sent, resume), (label, sent, received))
            if mutant and i == 1:
                require(value == expected[0][1] != word, (label, word, value))
                errors.append(side)
            else:
                require(value == word, (label, word, value))
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    results = []
    sources = {}
    for mutant, name in enumerate(("original", "mutant")):
        root = out / name
        root.mkdir()
        sources[name] = build(root, mutant)
        for (ha, hb), phase, stalled, kind in product(CLOCKS, (1, 3, 5), (0, 1), KINDS):
            label = f"{ha}_{hb}_{phase}_{stalled}_{kind}"
            options = [f"+HA={ha}", f"+HB={hb}", f"+PHASE={phase}",
                       f"+STALLED={stalled}", f"+KIND={KINDS.index(kind)}"]
            rtl = events(run(root, "rtl_" + label, "obj/Vrecovery_tb", *options))
            net = events(run(root, "net_" + label, "vvp", "net.vvp", *options))
            require(rtl == net, (name, label, rtl, net))
            errors = check(rtl, kind, stalled, mutant, label, ha, hb, phase)
            results.append(dict(design=name, case=label, repeated=errors, events=rtl))
    require([f for f, v in sources["original"].items() if sources["mutant"][f] != v]
            == ["cdc_2phase_clearable.sv"], sources)
    summary = dict(paired_runs=len(results), simulations=2*len(results), by_design={}, sources=sources)
    for name in sources:
        subset = [row for row in results if row["design"] == name]
        summary["by_design"][name] = dict(
            scenarios=len(subset),
            repeated_by_direction=dict(Counter(s for row in subset for s in row["repeated"])),
            samples=[r for r in subset if r["case"] == "6_10_1_1_clear"])
    (out / "events.json").write_text(json.dumps(results, indent=2) + "\n")
    summary["events_sha256"] = sha256((out / "events.json").read_bytes()).hexdigest()
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
