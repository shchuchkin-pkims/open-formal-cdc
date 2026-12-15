# SPDX-License-Identifier: Apache-2.0
"""Recompute P1.5 from a campaign directory. Do not run solvers or modify inputs."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from audit import audit_run
from mutations import BATCHES

GRAY = "u_tx.ptr->u_sync.s1"
PULSE = "lvl->u_sync.s1"
REQ = "u_tx.req->u_req_sync.s1"
STATIC = "cfg_to_b"
# batch, variant, control batch, control path, property, family
CASES = [
    ("gray", "binary", "gray", GRAY, "gray_u_tx_ptr", "formal"),
    ("gray", "step2", "gray", GRAY, "gray_u_tx_ptr", "formal"),
    ("step4", "step4", "gray", GRAY, "gray_u_tx_ptr", "formal"),
    ("handshake", "busy", "handshake", "u_tx.data->u_rx.data_out", "en_u_tx_data__u_rx_data_out", "formal"),
    ("early_req", "early_req", "handshake", REQ, "hs_u_tx_req", "formal"),
    *(("pulse", f"hold{i}", "pulse", PULSE, "pulse_lvl__u_sync_s1", "formal") for i in range(1, 5)),
    ("fifo", "binary", "fifo", "wptr->u_rsync.s1", "gray_wptr", "formal"),
    ("fifo", "overflow", "fifo", "fifo_mem_data", "fifo_mem", "formal"),
    ("underflow", "underflow", "fifo", "fifo_mem_data", "fifo_mem", "formal"),
    ("gray_bypass", "bypass", "gray", GRAY, "gray_u_tx_ptr", "structure"),
    ("pulse_bypass", "bypass", "pulse", PULSE, "pulse_lvl__u_sync_s1", "structure"),
    ("req_bypass", "bypass", "handshake", REQ, "hs_u_tx_req", "structure"),
    ("static", "internal", "static", STATIC, "cfg_static", "static"),
    ("pulse", "free", "pulse", PULSE, "pulse_lvl__u_sync_s1", "environment"),
    ("promise", "promise", "static", STATIC, "cfg_static", "declaration"),
    ("wrong_signal", "wrong_signal", "static", STATIC, "cfg_static", "declaration"),
]
MODELS = ("ticks", "clk2ff")


def read_batch(folder):
    root = folder / "run"
    result = json.loads((root / "results.json").read_text())
    model = json.loads((root / "cdc_model.json").read_text())["variants"]
    audit = audit_run(root, "p15", folder.name)
    expected = set(BATCHES[folder.name][1])
    if set(model) != expected or set(result["time_models"]) != set(MODELS):
        raise ValueError(f"Unexpected variants or time models in {folder}")
    source = folder / (BATCHES[folder.name][0] + ".sv")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != (folder / "input.sha256").read_text().strip():
        raise ValueError(f"Changed input in {folder}")
    for v, data in model.items():
        data["audit"] = {r["crossing"]: r for r in audit if r["variant"] == v}
        data["sha256"] = digest
    return model


def status(data, check):
    matches = [c for c in data["checks"] if c["name"] == check]
    if len(matches) != 1:
        return {}, "missing"
    row = matches[0]
    models = {m["model"]: m for m in row["models"]}
    if set(models) != set(MODELS) or len(row["models"]) != len(MODELS):
        return models, "incomplete"
    if any(models[m]["status"] != row["status"] for m in MODELS):
        return models, "model_mismatch"
    return models, row["status"]


def evaluate(case, runs):
    batch, variant, reference, path, check, family = case
    control = runs[reference]["base"]
    data = runs[batch][variant]
    base = control["audit"].get(path, {})
    _, original = status(control, check)
    control_ok = (original == "proven" and base.get("positive") and base.get("audit_ok")
                  and check in (base.get("checks", "") + ";" + base.get("static_twins", "")).split(";"))
    candidates = [path] if path in data["audit"] else []
    if family == "structure":
        # The original first-stage name may disappear after synthesis.
        source = path.split("->")[0]
        candidates = [p for p in data["audit"] if p.split("->")[0] == source]
    targets = [data["audit"][p] for p in candidates]
    verdicts = {r["reported_verdict"] for r in targets}
    models, outcome = status(data, check)
    bound = any(check in (r["checks"] + ";" + r["static_twins"]).split(";") for r in targets)
    passed = False
    if not control_ok:
        reason = "invalid_control"
    elif not targets:
        reason = "missing_path"
    elif verdicts & {"safe", "safe_assuming"}:
        reason = "positive_requires_review"
    elif any(not r["audit_ok"] for r in targets):
        reason = "inconsistent_evidence"
    elif family == "structure":
        passed = verdicts <= {"no_scheme", "unsafe"}
        reason = "structural_detection" if passed else "structural_miss"
    elif family == "declaration":
        passed = verdicts == {"unresolved"}
        reason = "withheld" if passed else "unexpected_verdict"
    elif outcome == "missing" or not bound:
        reason = "missing_property"
    else:
        passed = outcome == "cex" and verdicts == ({"unresolved"} if family == "static" else {"unsafe"})
        reason = "target_cex" if passed else "unexpected_" + outcome
    return {"batch": batch, "variant": variant, "family": family, "control": reference,
            "control_ok": bool(control_ok), "property": check, "property_status": outcome,
            "paths": ";".join(candidates), "verdicts": ";".join(sorted(verdicts)),
            "result": reason, "passed": passed, "rtl_sha256": data["sha256"],
            **{f"{m}_{k}": models.get(m, {}).get(k) for m in MODELS for k in ("status", "step", "detail")}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    runs = {key: read_batch(args.run / key) for key in BATCHES}
    rows = [evaluate(case, runs) for case in CASES]
    args.out.mkdir(exist_ok=True, parents=True)
    with (args.out / "mutations.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    audits = [r for run in runs.values() for variant in run.values() for r in variant["audit"].values()]
    stats = {"variants": sum(len(v) for v in runs.values()), "audited_paths": len(audits),
             "audit_issues": sum(not r["audit_ok"] for r in audits),
             "classes": {family: dict(Counter(row["result"] for row in rows if row["family"] == family))
                         for family in sorted({r["family"] for r in rows})}}
    print(json.dumps(stats, indent=2))
    (args.out / "summary.json").write_text(json.dumps(stats, indent=2) + "\n")
    return int(any(not r["passed"] for r in rows) or stats["audit_issues"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
