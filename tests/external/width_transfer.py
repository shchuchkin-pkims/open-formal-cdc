# SPDX-License-Identifier: Apache-2.0
"""P1.12. Break holding only for bit 7 of the 8-bit AXI-Lite write payload."""
import argparse
import hashlib
import json
from pathlib import Path

from nested_transfer import prepare
from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    dest = args.dest.resolve()
    raw = prepare(args.cache, dest / "input", "axil_cdc_wr", "control")
    rtl = dest / "input/axil_cdc_wr.v"
    text = rtl.read_text()
    stmt = "s_axil_wdata_reg <= s_axil_wdata;"
    if text.count(stmt) != 1:
        raise ValueError(stmt)
    header = "always @(posedge s_clk) begin"
    pos = text.rindex(header, 0, text.index(stmt)) + len(header)
    rtl.write_text(text[:pos] + "\n    s_axil_wdata_reg[7] <= s_axil_wdata[7];" + text[pos:])
    config = dest / "config.json"
    config.write_text(json.dumps(raw, indent=2))
    (dest / "hashes.json").write_text(json.dumps({rtl.name: hashlib.sha256(rtl.read_bytes()).hexdigest()}))
    result = run(parse_config(raw, config), dest / "run", make_executor("local"), parallel=4)
    print([(o.check, o.status) for o in result.outcomes])


if __name__ == "__main__":
    main()
