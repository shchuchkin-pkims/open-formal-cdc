#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Confirm that the FIFO monitor catches data loss with and without injection."""
import argparse
from pathlib import Path

from open_formal_cdc.config import load_config
from open_formal_cdc.executor import LocalExecutor
from open_formal_cdc.flow import run
from mutation import clear_on_idle


def main(directory):
    cfg = load_config(Path(__file__).with_name("fifo.yaml"))
    clear_on_idle(cfg, directory)
    result = run(cfg, directory / "run", LocalExecutor(), 2, only=["queue"])
    if {o.check for o in result.outcomes} != {"queue", "queue_noms"}:
        raise ValueError("missing queue control")
    for outcome in result.outcomes:
        model, = outcome.models
        if (outcome.status != "cex" or ".p_data" not in model.detail
                or not model.trace or not Path(model.trace).is_file()):
            raise ValueError(outcome)
        print(outcome.check, model.detail, model.step)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    main(parser.parse_args().directory.resolve())
