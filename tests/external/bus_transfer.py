# SPDX-License-Identifier: Apache-2.0
"""P1.14. Public data_bus_synchro and a source holding register."""
import hashlib
import json
from pathlib import Path
import sys

from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run

REV = "4f5d1c4f86e6e6f9cd7912e502d07de0c2a817c6"
WRAPPER = """module bus_top(input wire aclk_i, arstn_i, aclk_o, arstn_o, valid,
    input wire [7:0] payload, output wire ready, event_out, output wire [7:0] result);
    wire launch = valid && ready;
    SOURCE
    data_bus_synchro dut(aclk_i, arstn_i, aclk_o, arstn_o, launch, ready, held, event_out, result);
endmodule
"""
HOLD = """reg [7:0] held;
    always @(posedge aclk_i or negedge arstn_i)
        if (!arstn_i) held <= 0;
        else begin
            if (launch) held <= payload;
            MUTATION
        end"""


def experiment(cache, out):
    for case in ("free", "control", "msb"):
        dest = out / case
        dest.mkdir(parents=True)
        files = []
        for name in ("ffd_synchro.v", "hsk_pulse_synchro.v", "data_bus_synchro.v"):
            path = dest / name
            path.write_bytes((cache / name).read_bytes())
            files.append(path)
        source = "wire [7:0] held = payload;" if case == "free" else HOLD.replace(
            "MUTATION", "held[7] <= payload[7];" if case == "msb" else "")
        wrapper = dest / "bus_top.v"
        wrapper.write_text(WRAPPER.replace("SOURCE", source))
        files.append(wrapper)
        raw = {"design": {"top": "bus_top", "files": [str(p) for p in files]},
               "clocks": [{"name": d, "port": "aclk_" + d} for d in "io"],
               "resets": [{"port": "arstn_" + d, "active": "low", "clock": d} for d in "io"],
               "inputs": [{"port": n, "clock": "i"} for n in ("valid", "payload")],
               "options": {"provenance": True, "time_models": ["ticks", "clk2ff"], "timeout": 120}}
        cfg = dest / "config.json"
        cfg.write_text(json.dumps(raw, indent=2))
        (dest / "hashes.json").write_text(json.dumps({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                                       for p in files}, indent=2))
        result = run(parse_config(raw, cfg), dest / "run", make_executor("local"), parallel=4)
        print(case, [(o.check, o.status) for o in result.outcomes], flush=True)


if __name__ == "__main__":
    experiment(Path(sys.argv[1]), Path(sys.argv[2]).resolve())
