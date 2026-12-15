# SPDX-License-Identifier: Apache-2.0
"""Post-hoc rule substitution on paired CRT observations, without solver runs."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path


def counts(items):
    return Counter(item["rule"] for item in items)


def evaluate(row):
    s, f = row["S"], row["F"]
    expected = counts(s["expected_supported"])
    if not row["eligible"] or s["expected_supported"] != f["expected_supported"]:
        raise ValueError(row["case_id"])
    a, b = counts(s["observed"]), counts(f["observed"])
    if (a == expected, b == expected) != (row["S_exact"], row["F_exact"]):
        raise ValueError("Inconsistent scores for " + row["case_id"])
    changed = {k for k in a.keys() | b.keys() if a[k] != b[k]}
    if changed - {"CDC-004", "CDC-012"}:
        raise ValueError("Unexpected changed rules " + str(changed))
    def replace(rule):
        hybrid = a.copy()
        hybrid[rule] = b[rule]
        return hybrid == expected
    return dict(case=row["case_id"], selected=row["selected"],
                full_oracle=bool(s["expected_all"]), supported_oracle=bool(expected),
                S=a == expected, only004=replace("CDC-004"),
                only012=replace("CDC-012"), F=b == expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    data = args.source.read_bytes()
    rows = [evaluate(json.loads(line)) for line in data.splitlines()]
    if not rows or len({r["case"] for r in rows}) != len(rows):
        raise ValueError("Empty series or duplicate ID")
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "pairs.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    result = {"input_sha256": hashlib.sha256(data).hexdigest()}
    for key in ("all", "selected", "supported_oracle", "full_oracle", "filtered_out"):
        group = [r for r in rows if key == "all" or r.get(key) or
                 (key == "filtered_out" and r["full_oracle"] and not r["supported_oracle"])]
        result[key] = {"N": len(group), **{mode: sum(r[mode] for r in group)
                                          for mode in ("S", "only004", "only012", "F")}}
    (args.out / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()
