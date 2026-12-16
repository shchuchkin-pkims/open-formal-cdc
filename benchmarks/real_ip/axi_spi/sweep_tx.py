#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare external SPI data against the AXI responder across delay boundaries."""
import argparse
import csv
from pathlib import Path
import re
import subprocess

TB = Path(__file__).with_name("tb_tx.sv").resolve()


def build(run, out, tb=TB):
    out.mkdir(parents=True, exist_ok=True)
    rtl = run / "base/rtl"
    files = sorted(rtl.glob("*.sv")) + sorted(rtl.glob("*.v"))
    net = out / "net.v"

    def compile_model(name, cmd):
        log = out / f"{name}.log"
        with log.open("w") as stream:
            subprocess.run(cmd, cwd=rtl, stdout=stream, stderr=subprocess.STDOUT, check=True, timeout=180)

    compile_model("yosys", ["yosys", "-q", "-m", "slang", "-p",
                  "read_slang *.sv *.v --top axi_spi_slave; hierarchy -top axi_spi_slave; "
                  "proc; flatten; opt_clean; techmap t:$bwmux; opt_clean; "
                  f'write_verilog -noattr "{net}"'])
    models = {}
    for name, sources in (("rtl", files), ("net", [net])):
        flags = ["-DOFCDC_FLATTENED"] if name == "net" else []
        binary = out / f"{name}.vvp"
        compile_model("iverilog_" + name, ["iverilog", "-g2012", "-gsupported-assertions",
                      "-s", tb.stem, "-o", binary, *flags, *sources, tb])
        models["iverilog_" + name] = ["vvp", binary]
        obj = out / ("obj_" + name)
        extra = ["--public-flat-rw"] if name == "rtl" else []
        compile_model("verilator_" + name, ["verilator", "-j", "2", "--binary", "--timing",
                      "--top-module", tb.stem, "-Wno-fatal", "-Wno-PINMISSING",
                      "--Mdir", obj, *extra, *flags, *sources, tb])
        models["verilator_" + name] = [obj / ("V" + tb.stem)]
    return models


def observe(cmd, word, delay, log, half, length):
    result = subprocess.run([*cmd, f"+word={word}", f"+delay={delay}", f"+half={half}", f"+words={length}"], timeout=10,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log.write_text(result.stdout)
    result.check_returncode()
    rows = re.findall(r"transfer=(\d+) expected=(\w+) observed=([0-9a-fA-F]{8})", result.stdout)
    flags = re.findall(r"launch=(\d+) available=([01])", result.stdout)
    if any([int(row[0]) for row in data] != list(range(length)) for data in (rows, flags)):
        raise ValueError(f"incomplete or unknown observations in {log}")
    response, = re.findall(r"response_ns=(\d+)", result.stdout)
    sent = [int(x, 16) for _, x, _ in rows]
    actual = [int(x, 16) for _, _, x in rows]
    expected = [0x8190a5f0 ^ (0x01010101 * i) for i in range(length)]
    if sent != expected:
        raise ValueError(f"bad stimulus in {log}")
    errors = [i for i in range(length) if actual[i] != expected[i]]
    empty = [int(i) for i, flag in flags if flag == "0"]
    return dict(spi_ns=2 * half, length=length, word=word, delay=delay, response_ns=int(response),
                unavailable=" ".join(map(str, empty)), mismatches=len(errors),
                first_error=errors[0] if errors else "", data=" ".join(f"{x:08x}" for x in actual))


def predict(half, word, length, response):
    """Fixed-phase model for a single delayed response among the first eight."""
    period = half * 2
    start = (60 // period + 3) * period
    launch = start + (73 + 32 * word) * period
    write = response + 10
    missed = write >= launch - 3 * half
    stale = write >= launch - half
    data = [0x8190a5f0 ^ (0x01010101 * i) for i in range(length)]
    if missed:
        data.insert(word, 0 if stale else data[word])
    return (str(word) if missed else "", " ".join(f"{x:08x}" for x in data[:length]))


def sweep(run, out, mutant=False):
    models = build(run, out)
    rows = {}

    def sample(word, delay, half=8, length=8):
        key = (half, length, word, delay)
        if key not in rows:
            suffix = "_".join(map(str, key))
            observations = [observe(cmd, word, delay, out / f"{name}_{suffix}.txt", half, length)
                            for name, cmd in models.items()]
            if any(r != observations[0] for r in observations):
                raise ValueError(f"simulators disagree at {key}: {observations}")
            row = rows[key] = observations[0]
            if not mutant:
                response = sample(word, 0, half, length)["response_ns"] + 10 * delay
                expected = predict(half, word, length, response)
                if response != row["response_ns"] or expected != (row["unavailable"], row["data"]):
                    raise ValueError(f"timing prediction failed: {key} {expected} {row}")
        return rows[key]

    if mutant:
        if not sample(0, 0)["mismatches"]:
            raise ValueError("idle-clear mutation escaped the pin scoreboard")
    else:
        for delay in range(65):
            sample(0, delay)
        for half, length in [(8, 8), (8, 9), (12, 9), (14, 9)]:
            period = 2 * half
            for word in range(8):
                baseline = sample(word, 0, half, length)
                launch = (60 // period + 3 + 73 + 32 * word) * period
                last = (launch - 3 * half - 10 - 1 - baseline["response_ns"]) // 10
                for delay in range(last - 2, last + 6):
                    sample(word, delay, half, length)
                after = sample(word, last + 1, half, length)
                print(f"period {period} length {length} word {word}: last available {last}, "
                      f"first empty {last + 1}, mismatches {after['mismatches']}")
    with (out / "sweep.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[8, 8, 0, 0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows[key] for key in sorted(rows))
    print(f"{len(rows)} cases agreed across {len(models)} simulation configurations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--mutant", type=Path)
    args = parser.parse_args()
    root = args.run.resolve()
    sweep(root, root / "tx_sim")
    if args.mutant:
        sweep(args.mutant.resolve(), root / "tx_loss", mutant=True)
