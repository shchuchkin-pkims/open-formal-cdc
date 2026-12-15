# SPDX-License-Identifier: Apache-2.0
"""Post hoc local transition experiment, restricted to unoptimized DFFs."""
import argparse
import json
from collections import Counter

from pathlib import Path

from binding_trials import trials
from common import write_json
from open_formal_cdc.next_state import Unsupported, verify_capture


def compare(module, record, path, params):
    try:
        witness = verify_capture(module, record["resets"], path, params)
    except Unsupported as exc:
        return dict(status="unsupported", reason=str(exc))
    return dict(status="mismatch" if witness else "match", witness=witness)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    rows = list(trials(args.root, compare))
    write_json(args.out / "transitions.json", rows)
    print(Counter((r["series"], r["change"], r["status"]) for r in rows))
