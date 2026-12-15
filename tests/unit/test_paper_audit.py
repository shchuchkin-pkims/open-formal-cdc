# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Fixture tests for the independent positive-verdict auditor."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "benchmarks" / "paper"))

from audit import audit_run  # noqa: E402


def make_run(tmp_path, *, checks, crossing, assumptions=(), verdict="safe", relies_on=(), models=("ticks",),
             structural_error=None, reported=None):
    out = tmp_path
    out.mkdir(parents=True, exist_ok=True)
    outcomes = []
    for spec in checks:
        status = spec.get("status", "proven")
        outcomes.append({"variant": "base", "check": spec["name"], "kind": spec.get("kind", "check"),
                         "template": spec.get("template", "gray"), "status": status,
                         "assumes": spec.get("assumes", []),
                         "models": [{"model": m, "status": spec.get("model_status", {}).get(m, status),
                                     "step": None, "trace": None, "detail": "", "seconds": 0}
                                    for m in models]})
        for model in models:
            raw = spec.get("model_status", {}).get(model, status)
            for task in ("prove", "cover"):
                directory = out / "base" / "jobs" / spec["name"] / f"job_{model}_{task}"
                directory.mkdir(parents=True)
                if task == "prove" and raw == "cex":
                    (directory / "status").write_text("FAIL\n")
                    (directory / "logfile.txt").write_text("failed assertion p at step 1\n")
                else:
                    (directory / "status").write_text("PASS\n" if raw == "proven" else "UNKNOWN\n")
                    (directory / "logfile.txt").write_text("")
    model_crossing = {"name": "x", "from": {}, "to": {}, "scheme": "ndff_bus",
                      "checks": crossing.get("checks", []), "assumptions": crossing.get("assumptions", []),
                      "structure": None, "verdict": verdict, "reasons": [], "relies_on": list(relies_on)}
    model_assumptions = [{"name": a["name"], "kind": a.get("kind", "static"), "params": {},
                          "state": a.get("state", "proven")} for a in assumptions]
    results = {"time_models": list(models), "results": outcomes,
               "crossings": [{"variant": "base", "crossing": "x", "scheme": "ndff_bus",
                              "verdict": reported or verdict, "reasons": [], "relies_on": list(relies_on)}]}
    cdc_model = {"variants": {"base": {"assumptions": model_assumptions, "crossings": [model_crossing],
                                      "checks": outcomes}}}
    provenance = {"variants": {"base": {"selected": {
        "crossings": [{"crossing": {**model_crossing, "structural_error": structural_error,
                                    "structural_warning": None, "structural_note": None}}],
        "checks": [{"name": spec["name"], "params": {"role": spec.get("role")}} for spec in checks]}}}}
    for name, data in (("results.json", results), ("cdc_model.json", cdc_model), ("provenance.json", provenance)):
        (out / name).write_text(json.dumps(data))
    return out


def test_transitive_environment_is_valid_only_with_raw_proof_and_cover(tmp_path):
    out = make_run(tmp_path,
                   checks=[{"name": "c"}, {"name": "a", "kind": "assumption", "assumes": ["env"]}],
                   crossing={"checks": ["c"], "assumptions": ["a"]},
                   assumptions=[{"name": "a"}, {"name": "env", "state": "environment"}],
                   verdict="safe_assuming", relies_on=["a", "env"])
    (row,) = audit_run(out)
    assert row["audit_ok"] and row["dependencies"] == "a;env"
    assert row["environment"] == "env"


def test_advisory_cex_and_structural_priority(tmp_path):
    advisory = make_run(tmp_path / "advisory", checks=[{"name": "c", "status": "cex", "role": "convergence"}],
                        crossing={"checks": ["c"]}, verdict="unresolved")
    (row,) = audit_run(advisory)
    assert row["expected_verdict"] == "unresolved" and row["audit_ok"]
    structural = make_run(tmp_path / "structural", checks=[{"name": "c", "status": "cex"}],
                          crossing={"checks": ["c"]}, verdict="unsafe", structural_error="bad reset")
    (row,) = audit_run(structural)
    assert row["expected_verdict"] == "unsafe" and row["audit_ok"]


def test_model_mismatch_empty_checks_and_cycle(tmp_path):
    mismatch = make_run(tmp_path / "mismatch",
                        checks=[{"name": "c", "status": "model_mismatch",
                                 "model_status": {"ticks": "cex", "clk2ff": "proven"}}],
                        crossing={"checks": ["c"]}, verdict="unresolved", models=("ticks", "clk2ff"))
    (row,) = audit_run(mismatch)
    assert row["expected_verdict"] == "unresolved" and row["audit_ok"]

    empty = make_run(tmp_path / "empty", checks=[], crossing={"assumptions": ["env"]},
                     assumptions=[{"name": "env", "state": "environment"}],
                     verdict="safe_assuming", relies_on=["env"])
    (row,) = audit_run(empty)
    assert row["expected_verdict"] == "unresolved" and not row["positive_valid"]
    assert "empty_checks" in row["issues"]

    cycle = make_run(tmp_path / "cycle",
                     checks=[{"name": "c"}, {"name": "a", "kind": "assumption", "assumes": ["b"]},
                             {"name": "b", "kind": "assumption", "assumes": ["a"]}],
                     crossing={"checks": ["c"], "assumptions": ["a"]},
                     assumptions=[{"name": "a"}, {"name": "b"}], verdict="safe", relies_on=["a", "b"])
    (row,) = audit_run(cycle)
    assert not row["dependency_complete"] and row["cycles"] and not row["audit_ok"]


def test_static_twin_requires_matching_source_and_raw_results(tmp_path):
    out = make_run(tmp_path, checks=[{"name": "s", "kind": "assumption", "template": "env_static"}],
                   crossing={"assumptions": ["s"]}, assumptions=[{"name": "s"}],
                   relies_on=["s"], models=("ticks", "clk2ff"))
    model = json.loads((out / "cdc_model.json").read_text())
    variant = model["variants"]["base"]
    variant["crossings"][0].update({"from": {"signal": "src"}, "scheme": "static", "static_twins": ["s"]})
    results = json.loads((out / "results.json").read_text())
    results["crossings"][0].update(scheme="static", static_twins=["s"])
    (out / "results.json").write_text(json.dumps(results))
    for signal in ("other", "src"):
        variant["assumptions"][0]["params"]["signal"] = signal
        (out / "cdc_model.json").write_text(json.dumps(model))
        assert audit_run(out)[0]["audit_ok"] == (signal == "src")
    path = out / "base/jobs/s/job_clk2ff_cover/status"
    path.write_text("UNKNOWN")
    assert not audit_run(out)[0]["positive_valid"]
    path.unlink()
    assert not audit_run(out)[0]["raw_proof_cover_complete"]


def test_strict_audit_detects_inconsistent_exports(tmp_path):
    import strict_audit
    from evidence_trials import experiment

    out = make_run(tmp_path, checks=[{"name": "one"}, {"name": "two"}],
                   crossing={"checks": ["one", "two"]}, models=("ticks", "clk2ff"))
    prov = out / "provenance.json"
    doc = json.loads(prov.read_text())
    doc["time_models"] = ["ticks", "clk2ff"]
    origin = doc["variants"]["base"]["selected"]["crossings"][0]["crossing"]
    origin.update(src=origin["from"], dst=origin["to"])
    prov.write_text(json.dumps(doc))
    rows = list(experiment(out, strict_audit.audit_run))
    assert len(rows) == 13
    assert rows[0]["outcome"] == "control" and not rows[0]["collateral"]
    assert all(r["outcome"] == "detected" for r in rows[1:])
    assert strict_audit.audit_run(out)[0]["audit_ok"]


def test_strict_audit_reports_missing_provenance(tmp_path):
    import strict_audit

    out = make_run(tmp_path, checks=[{"name": "gray"}], crossing={"checks": ["gray"]})
    (out / "provenance.json").unlink()
    row, = strict_audit.audit_run(out)
    assert row["audit_ok"] and not row["provenance_available"]
    results = out / "results.json"
    doc = json.loads(results.read_text())
    doc["results"].append(doc["results"][0])
    results.write_text(json.dumps(doc))
    row, = strict_audit.audit_run(out)
    assert not row["audit_ok"] and "missing_or_duplicate_result" in row["issues"]
