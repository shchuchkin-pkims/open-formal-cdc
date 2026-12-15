# SPDX-License-Identifier: Apache-2.0
"""Recompute P1.10 from portable runs without running the solvers."""
import argparse
from collections import Counter
import json
from pathlib import Path

from common import write_csv, write_json
from score_transfer import TARGETS, MODELS, load_result, detected

WRITE = {"axil_cdc_wr": {n: n for n in ("s_axil_awaddr_reg", "s_axil_wdata_reg", "m_axil_bresp_reg")},
         "cdc_handshake": {"data_hold": "data_hold"}}
# Historical read controls and subsequent transfer runs have distinct roles.
GROUPS = [
    ("old", "reference", TARGETS["hold"]),
    ("old", "final/baseline", WRITE),
    ("opt_dff", "final/opt_read", TARGETS["hold"]),
    ("opt_dff", "final/opt_write", WRITE),
    ("first", "final/hold", TARGETS["hold"]),
    ("first", "final/current", WRITE),
    ("corrected", "v2/hold", TARGETS["hold"]),
    ("corrected", "v2/repeat", WRITE),
    ("corrected", "v2/first", TARGETS["first"]),
]


def signature(folder):
    cfg = json.loads((folder / "config.json").read_text())
    cfg["design"]["files"] = [Path(x).name for x in cfg["design"]["files"]]
    return cfg, json.loads((folder / "hashes.json").read_text())


def score(root):
    pairs, checks, signatures = [], [], {}
    totals = {}
    for series, subdir, projects in GROUPS:
        for top, targets in projects.items():
            results = {}
            counts = Counter()
            for variant in ["control", *targets]:
                folder = root / subdir / top / variant
                sig = signature(folder)
                if sig != signatures.setdefault((top, variant), sig):
                    raise ValueError(f"Input changed: {folder}")
                batch = "first" if subdir == "v2/first" else "hold"
                current, rows = load_result(folder, batch, targets)
                results[variant] = current
                counts["records"] += len(rows)
                if not rows:
                    raise ValueError(f"Empty audit: {folder}")
                prov = json.loads((folder / "run/provenance.json").read_text())
                model = json.loads((folder / "run/cdc_model.json").read_text())
                props = prov["variants"]["base"]["selected"]["checks"]
                paths = model["variants"]["base"]["crossings"]
                for key in targets:
                    name, status, steps = current.get(key, ("", {}, []))
                    params = next((p["params"] for p in props if p["name"] == name), {})
                    terms = params.get("enable_terms", [])
                    if batch == "hold" and name:
                        matches = [x for x in paths if name in x["checks"]]
                        if not matches or any((x["structure"].get("enable_terms", []) != terms or
                                               x["structure"]["enable"] != params["enable"] or
                                               x["structure"]["enable_active"] != params["enable_active"])
                                              for x in matches):
                            raise ValueError(f"Capture terms mismatch: {folder} {key}")
                    checks.append(dict(series=series, top=top, variant=variant, target=key, check=name,
                                       enable=params.get("enable", ""), active=params.get("enable_active", ""),
                                       terms=json.dumps(terms, sort_keys=True), steps=steps,
                                       **{m: status.get(m, "missing") for m in MODELS}))
            for key in targets:
                control = results["control"].get(key, ("", {}, []))[1]
                mutant = results[key].get(key, ("", {}, []))[1]
                ok = detected(control, mutant)
                counts["pairs"] += 1
                counts["detected"] += int(ok)
                pairs.append(dict(series=series, top=top, target=key, detected=ok,
                                  control="/".join(control.get(m, "missing") for m in MODELS),
                                  mutant="/".join(mutant.get(m, "missing") for m in MODELS)))
            totals.setdefault(series, {})[top] = dict(counts)
    return totals, pairs, checks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    totals, pairs, checks = score(args.root)
    for filename, data in (("pairs.csv", pairs), ("checks.csv", checks)):
        write_csv(args.out / filename, list(data[0]), data)
    write_json(args.out / "summary.json", totals)
