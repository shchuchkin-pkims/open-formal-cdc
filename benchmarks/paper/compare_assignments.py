# SPDX-License-Identifier: Apache-2.0
"""Pair automatic assignments by directed case and selected crossing name."""

import argparse
import csv
import json
from pathlib import Path

from automation import DATA_SCHEMES


def assignments(run):
    root = run / "automation"
    pairs = {}
    cases = set()
    for row in json.loads((root / "automation_records.json").read_text()):
        if row["mode"] != "A":
            continue
        case = row["case"]
        if row["status"] != "completed" or case in cases:
            raise ValueError(f"Incomplete or duplicate case: {case}")
        cases.add(case)
        selected = json.loads((root / row["provenance"]).read_text())["variants"][row["variant"]]["selected"]
        auto = {c["name"] for c in selected["checks"] if c["origin"].startswith("automatic")}
        flags = {}
        for item in selected["crossings"]:
            crossing = item["crossing"]
            if crossing["scheme"] not in DATA_SCHEMES:
                continue
            name = crossing["name"]
            if name in flags:
                raise ValueError(f"Duplicate crossing: {case}, {name}")
            flags[name] = bool(auto.intersection(crossing["checks"]))
        counts = row["counts"]
        if (len(flags), sum(flags.values())) != (counts["structural_crossings"], counts["crossings_with_auto"]):
            raise ValueError(f"Assignment count mismatch: {case}")
        pairs.update({(case, name): flag for name, flag in flags.items()})
    return cases, pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    cases, old = assignments(args.before)
    other, new = assignments(args.after)
    if not cases or cases != other:
        raise ValueError("Directed case sets must be identical and nonempty")
    common = old.keys() & new.keys()
    print("common, assigned before, assigned after, changed, added, removed:",
          len(common), sum(old[k] for k in common), sum(new[k] for k in common),
          sum(old[k] != new[k] for k in common), len(new.keys() - common), len(old.keys() - common))
    with (args.after / "assignment_pairs.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["case", "crossing", args.before.name, args.after.name])
        for key in sorted(old.keys() | new.keys()):
            writer.writerow([*key, old.get(key, "absent"), new.get(key, "absent")])


if __name__ == "__main__":
    main()
