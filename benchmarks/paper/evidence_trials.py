# SPDX-License-Identifier: Apache-2.0
"""Paired evidence perturbations for positive CDC records, without solver calls."""
import argparse
import csv
import json
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

import audit
from common import sha256, write_json

FILES = ("cdc_model.json", "results.json", "provenance.json")
P16 = Path("build/paper/p1_6_20261215")


def sources():
    base = P16 / "automation/runs"
    for path in sorted(base.glob("*__base/A")):
        yield "local", path.parent.name, path
    yield "local", "static_H", base / "static_cfg__base/H"
    if (Path("build/paper/p17_crux/small") / "provenance.json").exists():
        yield "repeat", "small", Path("build/paper/p17_crux/small")
    for case in ("small", "b1", "b3"):
        yield "crux", case, P16 / "crux" / case
    for folder in sorted((P16 / "crt/F").glob("*/cdc_model.json")):
        yield "crt", folder.parent.name, folder.parent
    for case in ("cdc_2phase", "cdc_fifo_gray"):
        yield "pulp", case, Path("build/p14/second") / (case + "_control") / "run"


def snapshot(source, dest):
    for name in FILES:
        if name == "provenance.json" and not (source / name).exists():
            continue
        shutil.copyfile(source / name, dest / name)
    for status in source.glob("*/jobs/*/job_*/status"):
        for path in [status, status.with_name("logfile.txt")]:
            if path.exists() and (path == status or status.read_text().startswith("FAIL")):
                target = dest / path.relative_to(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)


def plan(root):
    model, results = [json.loads((root / f).read_text()) for f in FILES[:2]]
    monitors = defaultdict(set)
    paths = set()
    for variant, data in model["variants"].items():
        for crossing in data["crossings"]:
            if crossing["verdict"] not in audit.POSITIVE:
                continue
            key = variant, crossing["name"]
            if key in paths:
                raise ValueError(key)
            paths.add(key)
            checks = crossing["checks"] or crossing.get("static_twins")
            if not checks:
                raise ValueError(key)
            for check in checks:
                monitors[variant, check].add(key)
    yield "control", "", "", set()
    for (variant, check), targets in sorted(monitors.items()):
        for change in ("prove", "cover", "result_status", "model_status"):
            yield change, variant, check, targets
    for key in sorted(paths):
        for change in ("source", "link", "verdict"):
            yield change, *key, {key}
    if paths and len(results["time_models"]) > 1:
        yield "models", "", "", paths


def mutate(root, change, variant, name):
    if change == "control":
        return
    results = json.loads((root / FILES[1]).read_text())
    first = results["time_models"][0]
    if change in ("prove", "cover"):
        status = root / variant / "jobs" / name / f"job_{first}_{change}" / "status"
        status.rename(status.with_name("hidden"))
        return
    if change in ("models", "result_status"):
        if change == "models":
            results["time_models"].pop()
        else:
            item, = [r for r in results["results"] if (r["variant"], r["check"]) == (variant, name)]
            item["status"] = "unknown"
        (root / FILES[1]).write_text(json.dumps(results))
        return
    model = json.loads((root / FILES[0]).read_text())
    data = model["variants"][variant]
    if change == "model_status":
        item, = [r for r in data["checks"] if (r.get("check") or r.get("name")) == name]
        entry, = [m for m in item["models"] if m["model"] == first]
        entry["status"] = "unknown"
    else:
        item, = [r for r in data["crossings"] if r["name"] == name]
        if change == "source":
            item["from"]["signal"] = "wrong_source"
        elif change == "link":
            (item["checks"] or item["static_twins"]).pop()
        elif change == "verdict":
            item["verdict"] = "unresolved"
        else:
            raise ValueError(change)
    (root / FILES[0]).write_text(json.dumps(model))


def rejected(rows, keys):
    lookup = {(r["variant"], r["crossing"]): r for r in rows}
    return {k for k in keys if not lookup[k]["audit_ok"]}


def experiment(root, checker):
    original = audit.audit_run(root)
    positive = {(r["variant"], r["crossing"]) for r in original if r["positive"]}
    if any(not r["audit_ok"] for r in original):
        raise ValueError(f"Baseline failed: {root}")
    for change, variant, name, targets in plan(root):
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "trial"
            shutil.copytree(root, copy)
            mutate(copy, change, variant, name)
            rows = checker(copy)
            failures = rejected(rows, positive)
            yield dict(change=change, variant=variant, name=name, positive=len(positive),
                       targets=len(targets), rejected=len(failures & targets),
                       collateral=len(failures - targets),
                       outcome=("control" if not targets else "detected" if targets <= failures
                                else "partial" if targets & failures else "missed"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    checker = audit.audit_run
    if args.strict:
        from strict_audit import audit_run
        checker = audit_run
    dest = args.out
    dest.mkdir(exist_ok=True, parents=True)
    rows = []
    inputs = args.inputs or dest / "inputs"
    if not args.inputs:
        inputs.mkdir()
        for group, case, source in sources():
            folder = inputs / group / case
            folder.mkdir(parents=True)
            snapshot(source, folder)
    for folder in sorted(inputs.glob("*/*")):
        for row in experiment(folder, checker):
            rows.append(dict(group=folder.parent.name, case=folder.name, **row))
    if not rows:
        raise ValueError("No evidence inputs")
    target = dest / ("strict.csv" if args.strict else "baseline.csv")
    with target.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    files = {str(p.relative_to(inputs)): sha256(p) for p in sorted(inputs.rglob("*")) if p.is_file()}
    write_json(target.with_suffix(".json"), dict(inputs=files, audit=sha256(Path(audit.__file__)),
               checker=sha256(Path(__file__).with_name(checker.__module__ + ".py")), driver=sha256(Path(__file__))))


if __name__ == "__main__":
    main()
