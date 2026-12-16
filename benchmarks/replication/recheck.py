#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run an exploratory decoder against both frozen input lists."""
import argparse
import json
from pathlib import Path

from families import HERE, config, digest, collect


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("first", type=Path)
    ap.add_argument("second", type=Path)
    ap.add_argument("out", type=Path)
    args = ap.parse_args()
    args.out.mkdir(parents=True)
    rows = []
    for stage, source, file in (("initial", args.first, "families.json"),
                                ("supplement", args.second, "supplement.json")):
        cases = json.loads((HERE / file).read_text())
        for row in json.loads((source / "frozen.json").read_text()):
            key = row["family"]
            sub = Path(key) / ("mutation" if row["mutation"] else "control") / row["style"]
            rtl = (source / sub / "dut.sv").resolve()
            if digest(rtl) != row["sha256"]:
                raise ValueError(sub)
            item = dict(row, stage=stage)
            target = args.out / stage / sub
            try:
                item["trial"] = collect(config(cases[key], rtl), target, True)
            except (ValueError, RuntimeError, OSError, KeyError) as error:
                item["trial"] = dict(error=type(error).__name__)
                target.mkdir(exist_ok=True, parents=True)
                (target / "diagnostic.txt").write_text(str(error))
            print(stage, sub, item["trial"].get("paths", "error"), flush=True)
            rows.append(item)
            (args.out / "recheck.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
