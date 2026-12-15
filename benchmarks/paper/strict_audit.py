# SPDX-License-Identifier: Apache-2.0
"""Cross-check positive records against independent exports in a run directory."""
import argparse
import json
from collections import Counter
from pathlib import Path

import audit


def single(items, **criteria):
    matches = [r for r in items if all(r.get(k) == v for k, v in criteria.items())]
    return matches[0] if len(matches) == 1 else None


def differences(row, model, results, provenance):
    variant, name = row["variant"], row["crossing"]
    data = model["variants"][variant]
    path = single(data["crossings"], name=name)
    report = single(results["crossings"], variant=variant, crossing=name)
    if not path or not report:
        yield "missing_or_duplicate_crossing"
        return
    if any(path.get(k) != report.get(k) for k in ("scheme", "verdict", "relies_on")):
        yield "crossing_result_mismatch"
    requested = Counter(results["time_models"])
    if not requested or any(n != 1 for n in requested.values()):
        yield "invalid_model_set"
    if provenance is not None:
        if Counter(provenance.get("time_models", [])) != requested:
            yield "provenance_model_mismatch"
        selected = provenance.get("variants", {}).get(variant, {}).get("selected", {})
        origin = single([r["crossing"] for r in selected.get("crossings", [])], name=name)
        if not origin:
            yield "missing_or_duplicate_origin"
        else:
            for key, other in (("from", "src"), ("to", "dst"), ("scheme", "scheme"),
                               ("assumptions", "assumptions"), ("checks", "checks")):
                if path.get(key) != origin.get(other):
                    yield "origin_mismatch:" + key
    for check in path["checks"] + path.get("static_twins", []):
        outcome = single([r for r in data["checks"] if (r.get("check") or r.get("name")) == check])
        actual = single(results["results"], variant=variant, check=check)
        if not outcome or not actual:
            yield "missing_or_duplicate_result:" + check
            continue
        if any(outcome.get(k) != actual.get(k) for k in ("kind", "template", "status", "assumes", "models")):
            yield "check_result_mismatch:" + check
        if Counter(m["model"] for m in outcome["models"]) != requested:
            yield "time_model_set_mismatch:" + check


def audit_run(root):
    rows = audit.audit_run(root)
    model = audit._load(root, "cdc_model.json")
    results = audit._load(root, "results.json")
    provenance = audit._load(root, "provenance.json", required=False)
    for row in rows:
        row["provenance_available"] = provenance is not None
        if not row["positive"]:
            continue
        issues = list(differences(row, model, results, provenance))
        if issues:
            row["audit_ok"] = row["positive_valid"] = False
            row["issues"] = ";".join(filter(None, [row["issues"], *issues]))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    rows = audit_run(parser.parse_args().run)
    print(json.dumps(rows, indent=2))
    raise SystemExit(int(any(not r["audit_ok"] for r in rows)))
