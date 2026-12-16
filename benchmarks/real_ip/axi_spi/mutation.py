#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Lose the stored word on idle. Confirm the candidate on the uncut RTL."""
import argparse
from copy import deepcopy
from pathlib import Path

from open_formal_cdc.config import load_config
from open_formal_cdc.executor import LocalExecutor
from open_formal_cdc.flow import run


def clear_on_idle(cfg, out):
    """Point this run at a modified copy of the buffer, leaving the IP intact."""
    source, = [f for f in cfg.design.files if f.name == "dc_data_buffer.sv"]
    needle = "data[write_pointer_bin] <= write_data;"
    text = source.read_text()
    if text.count(needle) != 1:
        raise ValueError("unexpected buffer implementation")
    out.mkdir(parents=True, exist_ok=False)
    mutant = out / source.name
    mutant.write_text(text.replace(needle, needle + "\n            else data <= '0;"))
    cfg.design.files[cfg.design.files.index(source)] = mutant.resolve()


def main(out):
    cfg = load_config(Path(__file__).with_name("indexed.yaml"))
    clear_on_idle(cfg, out)
    name = "en_u_dcfifo_rx_u_din_buffer_data_127_96__u_axiplug_curr_data_rx"
    # The directed covers may see no change at the capture edge. The safety
    # task must retain free clocks and free external inputs in both runs.
    cfg.options.timeout = 100
    cfg.options.cover_depth = 170
    for phase, expected in (("abstract", "unknown"), ("concrete", "cex")):
        case = deepcopy(cfg)
        if phase == "concrete":
            case.options.indexed_capture.pop("proof_cutpoints")
        result = run(case, out / phase, LocalExecutor(), 1, [name])
        outcome, = result.outcomes
        model, = outcome.models
        print(phase, outcome.status, model.detail)
        if (outcome.status != expected or not model.trace or not Path(model.trace).is_file()
                or ".p_stable" not in model.detail
                or (phase == "abstract" and "requires concrete replay" not in model.detail)):
            raise RuntimeError(f"unexpected {phase} result: {outcome}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    main(parser.parse_args().out.resolve())
