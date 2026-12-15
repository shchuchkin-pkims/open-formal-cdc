# SPDX-License-Identifier: Apache-2.0
"""P1.9b: data-holding controls and single-register mutations."""
import argparse
import hashlib
import json
import subprocess
import traceback
from pathlib import Path

SPECS = {
    "sync_data": ("hdl", "8af12044e2c385f57209fae243e5514804b29a5e",
                  ["library/util_cdc/sync_bits.v", "library/util_cdc/sync_data.v"],
                  {"NUM_OF_BITS": 4, "ASYNC_CLK": 1}, ("in_clk", "out_clk"),
                  ("in_data", ""), {"cdc_hold": ("in_clk", "in_data")}),
    "axil_cdc_rd": ("verilog-axi", "516bd5dadc3365b7f9e225d2af8fe0b8d804fe53",
                    ["rtl/axil_cdc_rd.v"], {"ADDR_WIDTH": 4, "DATA_WIDTH": 8},
                    ("s_clk", "m_clk"), ("s_axil_araddr s_axil_arprot s_axil_arvalid s_axil_rready",
                                         "m_axil_arready m_axil_rdata m_axil_rresp m_axil_rvalid"),
                    {"s_axil_araddr_reg": ("s_clk", "s_axil_araddr"),
                     "m_axil_rdata_reg": ("m_clk", "m_axil_rdata")})
}


def mutate(text, target, clock, data):
    statement = f"{target} <= {data};"
    header = f"always @(posedge {clock}) begin"
    if text.count(statement) != 1:
        raise ValueError(target)
    start = text.index(statement)
    pos = text.rindex(header, 0, start) + len(header)
    indent = text[text.rfind("\n", 0, pos) + 1:pos - len(header)] + "  "
    return text[:pos] + "\n" + indent + statement + text[pos:text.rindex("\n", pos, start)] + text[start + len(statement):]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    root = args.out.resolve()
    root.mkdir(parents=True)
    if not args.prepare_only:
        from open_formal_cdc.config import parse_config
        from open_formal_cdc.executor import make_executor
        from open_formal_cdc.flow import run
    failures = 0
    for top, (repo, rev, files, params, ports, inputs, targets) in SPECS.items():
        for target in ["control", *targets]:
            folder = root / top / target
            (folder / "input").mkdir(parents=True)
            paths = []
            for file in files:
                text = subprocess.check_output(["git", "-C", args.cache / repo, "show", rev + ":" + file]).decode()
                if target != "control" and Path(file).stem == top:
                    text = mutate(text, target, *targets[target])
                dest = folder / "input" / Path(file).name
                dest.write_text(text)
                paths.append(dest)
            hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
            (folder / "hashes.json").write_text(json.dumps(hashes, sort_keys=True, indent=2))
            raw = {"design": {"top": top, "files": list(map(str, paths)), "params": params},
                   "clocks": [{"name": d, "port": p} for d, p in zip("sm", ports)],
                   "resets": [] if top == "sync_data" else
                   [{"clock": d, "port": d + "_rst", "active": "high"} for d in "sm"],
                   "inputs": [{"port": p, "clock": d} for d, group in zip("sm", inputs) for p in group.split()],
                   "options": {"provenance": True, "time_models": ["ticks", "clk2ff"], "timeout": 120}}
            config = folder / "config.json"
            config.write_text(json.dumps(raw, indent=2))
            if not args.prepare_only:
                try:
                    result = run(parse_config(raw, config), folder / "run", make_executor("local"), parallel=4)
                    print(top, target, [(o.check, o.status) for o in result.outcomes], flush=True)
                except Exception:
                    failures += 1
                    (folder / "error.txt").write_text(traceback.format_exc())
                    print(top, target, "ERROR", flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
