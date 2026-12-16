#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check both channels with the original and an alternate-capture receiver."""
import argparse
from pathlib import Path

from open_formal_cdc.config import load_config
from open_formal_cdc.executor import LocalExecutor
from open_formal_cdc.flow import run

IP = Path(__file__).resolve().parent
CELL = "cdc_2phase_clearable.sv"
CAPTURE = "if (req_synced != req_synced_q1 && !valid_o) begin"
SKIP = "if (req_synced != req_synced_q1 && !valid_o && !ack_dst_q) begin"


def prepare(out, changed):
    cfg = load_config(IP / "bridge.yaml")
    if changed:
        # Only the receiver's data register misses alternate enables.
        # The request and acknowledgement still complete.
        i, = [k for k, src in enumerate(cfg.design.files) if src.name == CELL]
        text = cfg.design.files[i].read_text()
        if text.count(CAPTURE) != 1:
            raise ValueError("unexpected receiver RTL")
        dest = out / "mutation" / CELL
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_text(text.replace(CAPTURE, SKIP))
        cfg.design.files[i] = dest
    return cfg


def lockstep(cfg):
    """Constrain only existential tasks. Source and sink values remain free."""
    cfg.options.time_models = ["clk2ff"]
    cfg.options.prove_engine = "aiger rIC3 -e ic3"
    cfg.options.timeout = 100
    cfg.options.indexed_capture = dict(witness_bmc=True,
                                       cover_inputs={"clk_i": "toggle", "tck_i": "toggle"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--mutant", action="store_true")
    parser.add_argument("--check", action="append", help="repeat one selected property")
    parser.add_argument("--lockstep", action="store_true",
                        help="repeat both word checks with clock guidance for BMC and cover")
    args = parser.parse_args()
    out = args.directory.resolve()
    cfg = prepare(out, args.mutant)
    if args.lockstep:
        if args.check:
            parser.error("--lockstep selects the two transfer checks")
        lockstep(cfg)
    only = ["req_data", "resp_data"] if args.lockstep else args.check
    result = run(cfg, out, LocalExecutor(), 2, only=only)
    for o in result.outcomes:
        print(o.check, o.status, [(m.model, m.status, m.step) for m in o.models], flush=True)


if __name__ == "__main__":
    main()
