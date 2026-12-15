# SPDX-License-Identifier: Apache-2.0
"""Compare archived evidence under one auditor and perturb static links on copies."""
import argparse
import csv
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from audit import audit_run


def perturb(original, change):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "out"
        shutil.copytree(original, root)
        model = json.loads((root / "cdc_model.json").read_text())
        results = json.loads((root / "results.json").read_text())
        data = model["variants"]["base"]
        crossing, = [x for x in data["crossings"] if x["name"] == "cfg_to_b"]
        verdict, = [x for x in results["crossings"] if x["crossing"] == "cfg_to_b"]
        assumption, = [x for x in data["assumptions"] if x["name"] == "cfg_static"]
        twin, = [x for x in data["checks"] if x["name"] == "cfg_static"]
        if twin["status"] != "proven" or assumption["params"]["signal"] != "cfg":
            raise ValueError("Unexpected static source or proof")
        if change in ("restore_link", "remove_link"):
            for entry in (crossing, verdict):
                entry["static_twins"] = ["cfg_static"] if change == "restore_link" else []
        elif change == "wrong_signal":
            assumption["params"]["signal"] = "wr"
        elif change == "lost_dependency":
            verdict["relies_on"].remove("no_write")
        elif change == "cycle":
            twin["assumes"].append("cfg_static")
            proof, = [x for x in results["results"] if x["check"] == "cfg_static"]
            proof["assumes"].append("cfg_static")
        elif change in ("prove", "cover"):
            status = root / f"base/jobs/cfg_static/job_ticks_{change}/status"
            status.rename(status.with_name("hidden_status"))
        else:
            raise ValueError(change)
        for name, doc in (("cdc_model", model), ("results", results)):
            (root / f"{name}.json").write_text(json.dumps(doc))
        result, = [r for r in audit_run(root) if r["crossing"] == "cfg_to_b"]
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    summary = {"auditor_sha256": hashlib.sha256(Path(__file__).with_name("audit.py").read_bytes()).hexdigest()}
    controls = []
    for root in (args.before, args.after):
        with (root / "audit/audit.csv").open(encoding="utf-8") as stream:
            index = list(csv.DictReader(stream))
        groups = {(r["dataset"], r["case"], r["evidence"]) for r in index}
        records = []
        for dataset, case, old in sorted(groups):
            parts = Path(old).parts
            relative = Path(*parts[parts.index(root.name) + 1:])
            if ".." in relative.parts:
                raise ValueError(relative)
            path = root / relative
            rows = audit_run(path, dataset, case)
            records.extend(rows)
            if case.startswith("static_cfg/base") and dataset in {"automation_H", "directed"}:
                original, = [r for r in rows if r["crossing"] == "cfg_to_b"]
                trials = [("original", original)]
                changes = (["restore_link"] if root == args.before else
                           ["remove_link", "wrong_signal", "lost_dependency", "cycle", "prove", "cover"])
                trials.extend((change, perturb(path, change)) for change in changes)
                for change, row in trials:
                    controls.append(dict(series=root.name, dataset=dataset, case=case, change=change,
                                         accepted=row["audit_ok"], issues=row["issues"], cycles=row["cycles"]))
        def ids(items):
            return sorted((r["dataset"], r["case"], r["variant"], r["crossing"]) for r in items)
        if ids(index) != ids(records):
            raise ValueError("Record set changed")
        summary[root.name] = dict(rows=len(records), positive=sum(r["positive"] for r in records),
                                  rejected=sum(not r["audit_ok"] for r in records),
                                  mismatches=sum(not r["consistent"] for r in records))
    args.output.mkdir(exist_ok=True, parents=True)
    with (args.output / "static.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(controls[0]))
        writer.writeheader()
        writer.writerows(controls)
    (args.output / "reaudit.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(summary)


if __name__ == "__main__":
    main()
