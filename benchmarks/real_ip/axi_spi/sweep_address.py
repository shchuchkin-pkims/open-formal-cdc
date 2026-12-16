#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check addresses, data and byte lanes for two SPI writes under AXI backpressure."""
import argparse
import csv
from pathlib import Path
import re
import subprocess

from sweep_tx import build


def first_axi(time_ns):
    """Next rising edge, for the sampled phases with no simultaneous edges."""
    if time_ns % 10 == 5:
        raise ValueError("coincident sampling edges")
    return (time_ns + 5) // 10 * 10 + 5


def boundary(half, gap):
    period = 2 * half
    start = (60 // period + 3) * period
    # Last bit of the first data word and last bit of the second address.
    first = first_axi(start + 71 * period + half) + 30
    changed = first_axi(start + (72 + gap + 39) * period + half) + 30
    return first, (changed - first) // 10


def observe(cmd, log, half, gap, delay, wrap=0, change=False):
    args = [*cmd, f"+half={half}", f"+gap={gap}", f"+delay={delay}", f"+wrap={wrap}"]
    if change:
        args.append("+change")
    result = subprocess.run(args,
                            capture_output=True, text=True, timeout=10)
    log.write_text(result.stdout + result.stderr)
    result.check_returncode()
    return decode(result.stdout, log, half, gap, delay, wrap)


def decode(text, log, half, gap, delay, wrap=0):
    aw = re.findall(r"^aw=(\d+) addr=([\da-f]{8}) ns=(\d+)$", text, re.M)
    w = re.findall(r"^w=(\d+) data=([\da-f]{16}) strb=([\da-f]{2})$", text, re.M)
    summary, = re.findall(r"^waits=(\d+) violations=(\d+)$", text, re.M)
    changed = re.findall(r"^changed_ns=(\d+) old=([\da-f]{8}) new=([\da-f]{8})$", text, re.M)
    if (any([x[0] for x in channel] != ["0", "1"] for channel in (aw, w))
            or int(summary[0]) != delay or int(summary[1]) != len(changed)):
        raise ValueError(f"incomplete observations in {log}")
    if [x[1] for x in w] != ["13579bdf" * 2, "2468ace0" * 2]:
        raise ValueError(f"wrong payload in {log}")
    addresses = [int(x[1], 16) for x in aw]
    strobes = [int(x[2], 16) for x in w]
    baseline = [(0x1000, 15), (0x1004, 240) if wrap else (0x2000, 15)]
    mismatches = sum(pair != ref for pair, ref in zip(zip(addresses, strobes), baseline))
    return dict(spi_ns=2*half, gap=gap, delay=delay, first_ns=int(aw[0][2]), second_ns=int(aw[1][2]),
                first_addr=aw[0][1], second_addr=aw[1][1], first_strb=w[0][2], second_strb=w[1][2],
                violations=len(changed), mismatches=mismatches), changed


def sweep(run):
    out = run / "address_sim"
    models = build(run, out, Path(__file__).with_name("address_tb.sv").resolve())
    rows = []
    for half in (8, 12, 14):
        for gap in (4, 8, 16):
            first, limit = boundary(half, gap)
            for delay in [0, *range(limit - 5, limit + 6)]:
                samples = [observe(cmd, out / f"{name}_{half}_{gap}_{delay}.txt", half, gap, delay)
                           for name, cmd in models.items()]
                if any(sample != samples[0] for sample in samples):
                    raise ValueError(f"disagreement at {half}, {gap}, {delay}: {samples}")
                row, changes = samples[0]
                # At limit - 1 AW still carries the original address. The first
                # W then increments the newly loaded address for the next AW.
                expected = (["00001000", "00002000", "0f", "0f"] if delay < limit - 1 else
                            ["00001000", "00002004", "0f", "f0"] if delay == limit - 1 else
                            ["00002000", "00002004", "0f", "f0"])
                actual = [row[key] for key in ("first_addr", "second_addr", "first_strb", "second_strb")]
                held = [(str(first + 10*limit), "00001000", "00002000")] if delay >= limit else []
                if row["first_ns"] != first + 10*delay or changes != held or actual != expected:
                    raise ValueError(f"timing mismatch at {row}, {changes}, expected {first}, {limit}")
                rows.append(row)
            print(f"SPI {2*half} ns gap {gap}: first wrong address {limit-1}, first hold failure {limit}")
    with (out / "sweep.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} cases agreed across {len(models)} simulation configurations")
    sweep_wrap(models, out)


def sweep_wrap(models, out):
    rows = []
    gap = 8
    for half in (8, 12, 14):
        period = 2 * half
        for reg in (2, 3):
            setup = 0 if reg == 2 else 2 * (16 + gap)
            start = (60 // period + 3 + setup) * period
            first = first_axi(start + 71 * period + half) + 30
            configured = first_axi(start + (104 + gap + 15) * period + half)
            limit = (configured - first - 10) // 10
            for delay in [0, *range(limit - 3, limit + 4)]:
                for change in (False, True):
                    key = f"{half}_{reg}_{delay}_{int(change)}"
                    samples = [observe(cmd, out / f"{name}_wrap_{key}.txt", half, gap,
                                       delay, reg, change) for name, cmd in models.items()]
                    if any(sample != samples[0] for sample in samples):
                        raise ValueError(f"wrap disagreement at {key}: {samples}")
                    row, changes = samples[0]
                    wrapped = change and delay >= limit
                    expected = ("00000000", "0f") if wrapped else ("00001004", "f0")
                    if (changes or row["first_ns"] != first + 10 * delay or row["first_addr"] != "00001000"
                            or row["first_strb"] != "0f" or (row["second_addr"], row["second_strb"]) != expected):
                        raise ValueError(f"wrap mismatch {row}, {key}, expected {first}, {limit}")
                    rows.append(dict(register=reg, change=int(change), **row))
            print(f"SPI {period} ns reg{reg}: first effect at delay {limit}")
    with (out / "wrap.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} register cases agreed across {len(models)} simulation configurations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    sweep(parser.parse_args().run.resolve())
