#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Independent consistency and positive-verdict audit from primary run artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import write_csv, write_json

STRUCTURAL_SCHEMES = {"ndff", "reset_sync", "user_cell", "async_fifo"}
POSITIVE = {"safe", "safe_assuming"}


def _load(out: Path, name: str, required=True):
    path = out / name
    if not path.is_file():
        if required:
            raise FileNotFoundError(path)
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _task_status(job: Path, model: str, task: str) -> tuple[str | None, bool]:
    directory = job / f"job_{model}_{task}"
    status_path = directory / "status"
    if not status_path.is_file():
        return None, False
    status = status_path.read_text().split()[0]
    if task == "prove" and status == "FAIL":
        log = (directory / "logfile.txt").read_text(errors="replace") if (directory / "logfile.txt").is_file() else ""
        return ("cex", True) if "failed assertion" in log else ("error", True)
    if status == "PASS":
        return "proven", True
    if status in ("ERROR", "MISSING"):
        return "error", True
    return "unknown", True


def _raw_model_status(out: Path, variant: str, check: str, model: str) -> tuple[str | None, bool]:
    job = out / variant / "jobs" / check
    prove, p_ok = _task_status(job, model, "prove")
    cover, c_ok = _task_status(job, model, "cover")
    if not p_ok or not c_ok:
        return None, False
    if prove == "cex" or prove == "error":
        return prove, True
    if prove == "proven" and cover == "proven":
        return "proven", True
    if prove == "error" or cover == "error":
        return "error", True
    return "unknown", True


def audit_run(out: Path, dataset="unknown", case="unknown") -> list[dict]:
    out = out.resolve()
    results = _load(out, "results.json")
    model = _load(out, "cdc_model.json")
    provenance = _load(out, "provenance.json", required=False)
    requested_models = results.get("time_models", [])
    result_checks = {(o["variant"], o["check"]): o for o in results["results"]}
    reported = {(v["variant"], v["crossing"]): v for v in results["crossings"]}
    rows = []
    for variant, data in model["variants"].items():
        assumptions = {a["name"]: a for a in data["assumptions"]}
        outcomes = {(o.get("check") or o["name"]): o for o in data["checks"]}
        prov_variant = (provenance or {}).get("variants", {}).get(variant, {})
        prov_checks = {c["name"]: c for c in prov_variant.get("selected", {}).get("checks", [])}
        prov_crossings = {x["crossing"]["name"]: x["crossing"]
                          for x in prov_variant.get("selected", {}).get("crossings", [])}
        twin_assumes = {name: o.get("assumes", []) for name, o in outcomes.items() if o.get("kind") == "assumption"}
        computed_states = {}
        for name, assumption in assumptions.items():
            declared = assumption.get("state")
            if declared == "environment":
                computed_states[name] = "environment"
                continue
            twin = outcomes.get(name)
            status = twin.get("status") if twin and twin.get("kind") == "assumption" else None
            computed_states[name] = {"proven": "proven", "cex": "refuted"}.get(status, "unverified")
        for crossing in data["crossings"]:
            name = crossing["name"]
            key = (variant, name)
            verdict = reported.get(key, {})
            reported_verdict = verdict.get("verdict", "missing")
            issues = []
            cycles = []
            unknown = []
            deps = []

            def add_assumption(name_, stack=()):
                if name_ in stack:
                    cycles.append("->".join(stack + (name_,)))
                    return
                if name_ not in assumptions:
                    unknown.append(name_)
                    return
                if name_ in deps:
                    return
                deps.append(name_)
                for dependency in twin_assumes.get(name_, []):
                    add_assumption(dependency, stack + (name_,))

            for assumption in crossing.get("assumptions", []):
                add_assumption(assumption)
            for check in crossing.get("checks", []):
                if check not in outcomes:
                    unknown.append(check)
                    continue
                for assumption in outcomes[check].get("assumes", []):
                    add_assumption(assumption)
            dependency_complete = not cycles and not unknown
            if set(deps) != set(verdict.get("relies_on", [])):
                issues.append("dependency_list_mismatch")

            structural = prov_crossings.get(name, {})
            if structural.get("structural_error"):
                expected = "unsafe"
            elif structural.get("structural_warning"):
                expected = "warning"
            elif structural.get("structural_note"):
                expected = "note"
            elif crossing["scheme"] == "none":
                expected = "no_scheme"
            else:
                expected = None

            # A static source assertion can discharge the path without a separate monitor.
            # Validate the link independently, including raw SBY artifacts for each model.
            links = crossing.get("static_twins", [])
            linked = False
            source = crossing.get("from", {}).get("signal")
            if links != verdict.get("static_twins", []):
                issues.append("static_link_mismatch")
            for a in links:
                decl = assumptions.get(a, {})
                params = decl.get("params", {})
                target = params.get("signals") or [params.get("signal")]
                proof = outcomes.get(a, {})
                if (crossing["scheme"] != "static" or crossing.get("checks") or not source
                        or a not in crossing.get("assumptions", []) or decl.get("kind") != "static"
                        or target != [source] or params.get("signals_match")
                        or proof.get("kind") != "assumption" or proof.get("template") != "env_static"
                        or computed_states.get(a) == "environment"):
                    issues.append(f"invalid_static_twin:{a}")
                elif computed_states.get(a) == "proven":
                    linked = True
            check_records = []
            raw_complete = bool(requested_models)
            for check in dict.fromkeys(crossing.get("checks", []) + links):
                outcome = outcomes.get(check)
                if outcome is None:
                    raw_complete = False
                    continue
                if check in links:
                    record = result_checks.get((variant, check), {})
                    if any(record.get(k) != outcome.get(k) for k in
                           ("kind", "template", "status", "assumes", "models")):
                        issues.append(f"static_result_mismatch:{check}")
                models = []
                for model_name in requested_models:
                    combined = next((m for m in outcome.get("models", []) if m["model"] == model_name), None)
                    raw, complete = _raw_model_status(out, variant, check, model_name)
                    raw_complete &= complete
                    if combined is None:
                        issues.append(f"missing_model:{check}:{model_name}")
                    elif raw is not None and combined["status"] != raw:
                        issues.append(f"model_status_mismatch:{check}:{model_name}:{combined['status']}!={raw}")
                    models.append({"model": model_name, "combined": combined and combined["status"], "raw": raw})
                if check in links:
                    if reported_verdict in POSITIVE and any(
                            m["raw"] != "proven" or m["combined"] != "proven" for m in models):
                        issues.append(f"static_proof_incomplete:{check}")
                    continue
                role = (prov_checks.get(check, {}).get("params") or {}).get("role")
                check_records.append({"name": check, "outcome": outcome, "models": models,
                                      "advisory": role == "convergence"})
            if not raw_complete:
                issues.append("missing_raw_proof_cover")

            if expected is None:
                main_cex = [c["name"] for c in check_records
                            if c["outcome"].get("status") == "cex" and not c["advisory"]]
                if main_cex:
                    expected = "unsafe"
                else:
                    unresolved = [c["name"] for c in check_records if c["outcome"].get("status") != "proven"]
                    states = {}
                    for assumption in deps:
                        state = computed_states[assumption]
                        states[assumption] = state
                        if state != assumptions[assumption].get("state"):
                            issues.append(f"assumption_state_mismatch:{assumption}")
                        if state not in ("proven", "environment"):
                            unresolved.append(f"{assumption}:{state}")
                    environment = [a for a in deps if states.get(a) == "environment"]
                    if unresolved or not dependency_complete:
                        expected = "unresolved"
                    elif not crossing.get("checks") and not crossing.get("assumptions"):
                        expected = "structural" if crossing["scheme"] in STRUCTURAL_SCHEMES else "unresolved"
                    elif not crossing.get("checks") and not linked:
                        expected = "unresolved"
                    elif environment:
                        expected = "safe_assuming"
                    else:
                        expected = "safe"
            environment = [a for a in deps if computed_states[a] == "environment"]
            positive_valid = True
            if reported_verdict in POSITIVE:
                if not crossing.get("checks") and not linked:
                    positive_valid = False
                    issues.append("empty_checks")
                if not dependency_complete:
                    positive_valid = False
                if not raw_complete:
                    positive_valid = False
                if any(c["outcome"].get("status") != "proven" for c in check_records):
                    positive_valid = False
                if reported_verdict == "safe" and environment:
                    positive_valid = False
                    issues.append("safe_with_environment")
                if reported_verdict == "safe_assuming" and not environment:
                    positive_valid = False
                    issues.append("safe_assuming_without_environment")
                if issues:
                    positive_valid = False
            consistent = reported_verdict == expected
            if not consistent:
                issues.append(f"verdict_mismatch:expected_{expected}")
            rows.append({"dataset": dataset, "case": case, "variant": variant, "crossing": name,
                         "reported_verdict": reported_verdict, "expected_verdict": expected,
                         "consistent": consistent, "positive": reported_verdict in POSITIVE,
                         "positive_valid": positive_valid,
                         "audit_ok": consistent and positive_valid and not issues,
                         "static_twins": ";".join(links),
                         "checks_nonempty": bool(crossing.get("checks")),
                         "checks": ";".join(crossing.get("checks", [])),
                         "dependencies": ";".join(deps), "dependency_complete": dependency_complete,
                         "cycles": ";".join(cycles), "unknown_names": ";".join(unknown),
                         "raw_proof_cover_complete": raw_complete,
                         "environment": ";".join(environment), "issues": ";".join(issues),
                         "evidence": str(out), "reported_reasons": ";".join(verdict.get("reasons", []))})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", type=Path, required=True, help="JSON list of {dataset,case,dir}")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    runs = json.loads(args.runs.read_text(encoding="utf-8"))
    rows = []
    for run in runs:
        rows.extend(audit_run(Path(run["dir"]), run.get("dataset", "unknown"), run.get("case", "unknown")))
    fields = ["dataset", "case", "variant", "crossing", "reported_verdict", "expected_verdict",
              "consistent", "positive", "positive_valid", "audit_ok", "static_twins", "checks_nonempty", "checks",
              "dependencies", "dependency_complete", "cycles", "unknown_names", "raw_proof_cover_complete",
              "environment", "issues", "reported_reasons", "evidence"]
    write_csv(args.out / "audit.csv", fields, rows)
    summary = {"rows": len(rows), "positive": sum(r["positive"] for r in rows),
               "unjustified_positive": sum(r["positive"] and not r["positive_valid"] for r in rows),
               "verdict_mismatches": sum(not r["consistent"] for r in rows),
               "missing_raw_evidence": sum(not r["raw_proof_cover_complete"] for r in rows),
               "cycles": sum(bool(r["cycles"]) for r in rows),
               "unknown_names": sum(bool(r["unknown_names"]) for r in rows),
               "audit_failures": sum(not r["audit_ok"] for r in rows)}
    write_json(args.out / "audit_summary.json", summary)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
