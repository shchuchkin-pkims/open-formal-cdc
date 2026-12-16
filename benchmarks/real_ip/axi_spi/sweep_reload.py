#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Isolate the effect of a cleared SPI address with a constant wrap length."""
import argparse
from collections import Counter
import csv
import io
from pathlib import Path
import re

from sweep_address import decode, first_axi, observe
from sweep_tx import build
from verify import check_inputs, require


def cases():
    for half in (8, 12, 14):
        period = 2 * half
        for gap in (4, 8, 16):
            # One 16-bit register command, then command, address and two words.
            start = (60 // period + 3 + 16 + gap) * period
            first = first_axi(start + 71 * period + half) + 30
            release = start + 104 * period
            # First W is sampled one AXI cycle after the accepted first AW.
            boundary = (release - first) // 10
            for delay in [0, *range(boundary - 2, boundary + 3)]:
                for length in (0, 1):
                    yield half, gap, delay, length, first, release


def read_case(log, half, gap, delay, length, first, release):
    text = log.read_text()
    row, changes = decode(text, log, half, gap, delay, wrap=1)
    require(not changes and row["first_ns"] == first + 10 * delay, log)
    require(re.findall(r"^release_ns=(\d+)$", text, re.M) == [str(release)], log)
    edges = re.findall(r"^edge=(\d+) cs=([01]) base=([\da-f]{8}) len=([\da-f]{4}) "
                       r"load=([01]) inc=([01]) n=([\da-f]{4})$", text, re.M)
    require(len(edges) == 4, log)
    for i, (time, cs, base, limit, load, advance, count) in enumerate(edges):
        t = row["first_ns" if i < 2 else "second_ns"] + 10 * (i % 2)
        require(t != release and int(time) == t and int(cs) == int(t > release), log)
        require(int(base, 16) == (0 if int(cs) else 0x1000), log)
        require(int(limit, 16) == length and load == "0" and int(advance) == i % 2, log)
        require(int(count, 16) == (i // 2 if not length else 0), log)
    # Compare the two samples relevant to the first update producing the
    # second address. The second update is outside this observation window.
    aw, w = edges[:2]
    reload_enabled = int(w[5]) and not int(w[4]) and int(w[6], 16) == ((int(w[3], 16) - 1) & 0xffffffff)
    changed = reload_enabled and aw[2] != w[2]
    expected = ("00001000", "0f") if length else ("00001004", "f0")
    actual = (row["second_addr"], row["second_strb"])
    cleared = bool(length and row["first_ns"] + 10 > release)
    require(row["first_addr"] == "00001000" and row["first_strb"] == "0f", log)
    require(actual == (("00000000", "0f") if cleared else expected), log)
    require(changed == bool(cleared and row["first_ns"] < release), log)
    row.update(length=length, release_ns=release, base_at_aw=aw[2], base_at_w=w[2],
               reload_enabled=int(reload_enabled), changed=int(changed), mismatches=int(actual != expected))
    return row


def sweep(run, replay=False):
    check_inputs(run)
    out = run / "reload_sim"
    names = {f"{tool}_{model}" for tool in ("iverilog", "verilator") for model in ("rtl", "net")}
    models = {} if replay else build(run, out, Path(__file__).with_name("address_tb.sv").resolve())
    rows = []
    for case in cases():
        half, gap, delay, length = case[:4]
        samples = []
        for name in sorted(names):
            log = out / f"{name}_{half}_{gap}_{delay}_{length}.txt"
            if not replay:
                observe(models[name], log, half, gap, delay, wrap=1, change=bool(length))
            samples.append(read_case(log, *case))
        require(all(r == samples[0] for r in samples), case)
        rows.append(samples[0])
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    csv_path = out / "reload.csv"
    if replay:
        require(csv_path.read_text() == stream.getvalue(), csv_path)
    else:
        csv_path.write_text(stream.getvalue())
    return Counter(f"length={r['length']} wrong={r['mismatches']} changed={r['changed']}" for r in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    print(sweep(args.run.resolve(), args.replay))
