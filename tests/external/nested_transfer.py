# SPDX-License-Identifier: Apache-2.0
"""P1.10 transfer to AXI-Lite write and a separate toggle handshake."""
import argparse
import hashlib
import json
import subprocess
import traceback
from pathlib import Path

from hold_transfer import mutate

AXI = "516bd5dadc3365b7f9e225d2af8fe0b8d804fe53"
CDC = "0b9571904f9a9628012720d0178c99af391e6b9a"
TARGETS = {"axil_cdc_wr": ("s_axil_awaddr_reg", "s_axil_wdata_reg", "m_axil_bresp_reg"),
           "cdc_handshake": ("data_hold",)}


def source(repo, rev, path):
    return subprocess.check_output(["git", "-C", repo, "show", rev + ":" + path]).decode()


def prepare(cache, dest, top, variant):
    dest.mkdir(parents=True)
    if top == "axil_cdc_wr":
        raw = source(cache / "verilog-axi", AXI, "rtl/axil_cdc_wr.v")
        if variant != "control":
            raw = mutate(raw, variant, variant[0] + "_clk", variant.removesuffix("_reg"))
        files = {"axil_cdc_wr.v": raw}
        params = {"DATA_WIDTH": 8, "ADDR_WIDTH": 4}
        groups = ("s_axil_awaddr s_axil_awprot s_axil_awvalid s_axil_wdata s_axil_wstrb s_axil_wvalid s_axil_bready",
                  "m_axil_awready m_axil_wready m_axil_bresp m_axil_bvalid")
        clocks, resets, active = ("s_clk", "m_clk"), ("s_rst", "m_rst"), "high"
    else:
        repo = cache / "cdc_lib"
        header = source(repo, CDC, "sources/include/cdc_config.svh")
        files = {n: source(repo, CDC, "sources/rtl/" + n).replace('`include "cdc_config.svh"', header)
                 for n in ("cdc_bit.sv", "cdc_handshake.sv")}
        if variant != "control":
            raw = files["cdc_handshake.sv"]
            assign = "data_hold  <= i_src_data;"
            gate = "if (i_src_valid && o_src_ready) begin"
            if raw.count(assign) != 1 or raw.count(gate) != 1:
                raise ValueError("Ambiguous assignment")
            files["cdc_handshake.sv"] = raw.replace("                " + assign + "\n", "").replace(
                gate, "data_hold <= i_src_data;\n            " + gate)
        params = {"WIDTH": 4}
        groups = ("i_src_data i_src_valid", "")
        clocks, resets, active = ("i_src_clk", "i_dst_clk"), ("i_src_rst_n", "i_dst_rst_n"), "low"
    for name, text in files.items():
        (dest / name).write_text(text)
    return {"design": {"top": top, "files": [str(dest / f) for f in files], "params": params},
            "clocks": [{"name": d, "port": p} for d, p in zip("sm", clocks)],
            "resets": [{"clock": d, "port": p, "active": active} for d, p in zip("sm", resets)],
            "inputs": [{"port": p, "clock": d} for d, group in zip("sm", groups) for p in group.split()],
            "options": {"provenance": True, "time_models": ["ticks", "clk2ff"], "timeout": 120}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    if not args.prepare_only:
        from open_formal_cdc.config import parse_config
        from open_formal_cdc.executor import make_executor
        from open_formal_cdc.flow import run
    failures = 0
    for top, targets in TARGETS.items():
        for variant in ["control", *targets]:
            dest = args.out / top / variant
            raw = prepare(args.cache, dest / "input", top, variant)
            config = dest / "config.json"
            config.write_text(json.dumps(raw, indent=2))
            hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (dest / "input").iterdir()}
            (dest / "hashes.json").write_text(json.dumps(hashes, sort_keys=True, indent=2))
            if not args.prepare_only:
                try:
                    result = run(parse_config(raw, config), dest / "run", make_executor("local"), parallel=4)
                    print(top, variant, [(o.check, o.status) for o in result.outcomes], flush=True)
                except Exception:
                    failures += 1
                    (dest / "error.txt").write_text(traceback.format_exc())
                    print(top, variant, "ERROR", flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
