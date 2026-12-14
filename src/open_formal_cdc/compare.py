# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Compare normalized Open Formal CDC and Jasper results by independent fault IDs."""

from __future__ import annotations

import fnmatch
import html
import json
from pathlib import Path

import yaml

TOOL_NAMES = {"ofcdc": "Open Formal CDC", "jasper": "Jasper CDC"}


def latest_raw(result: dict) -> dict:
    return result["runs"][-1]["raw"]


def ofcdc_evidence(spec: dict, raw: dict) -> list[str]:
    names = spec["name"] if isinstance(spec["name"], list) else [spec["name"]]
    return [f"{row['check']}:{row['status']}" for row in raw.get("results", [])
            if row.get("check") in names and row.get("status") == spec["status"]]


def jasper_evidence(rule: dict, raw: dict) -> list[str]:
    evidence = []
    for prop in raw.get("properties", []):
        if fnmatch.fnmatchcase(prop["name"], rule.get("property", "*")) and prop["status"] in rule.get("status", []):
            evidence.append(f"{prop['name']}:{prop['status']}")
    for violation in raw.get("violations", []):
        check = violation.get("Check", "")
        if fnmatch.fnmatchcase(check, rule.get("violation", "")) and check:
            evidence.append(f"violation:{check}")
    return evidence


def score_fault(case: dict, fault: dict, tool: str, result: dict) -> dict:
    raw = latest_raw(result)
    if tool == "ofcdc":
        evidence = ofcdc_evidence(fault["ofcdc"], raw)
    else:
        rule = fault.get(tool)
        if rule is None:
            return {"detected": None, "evidence": [], "reason": "not mapped"}
        evidence = jasper_evidence(rule, raw)
    return {"detected": bool(evidence), "evidence": evidence, "reason": ""}


def compare_suite(root: str | Path, suite_path: str | Path) -> dict:
    root = Path(root).resolve()
    suite = yaml.safe_load(Path(suite_path).read_text(encoding="utf-8"))
    results = root / "benchmarks" / "results"
    cases = []
    totals = {tool: {"detected": 0, "known": 0, "seconds": 0.0, "unscored": 0} for tool in TOOL_NAMES}
    for case in suite["cases"]:
        compared = {"case": case["id"], "tools": {}}
        for tool in TOOL_NAMES:
            path = results / case["id"].replace("/", "__") / f"{tool}.json"
            result = json.loads(path.read_text(encoding="utf-8"))
            faults = []
            for fault_id in case["faults"]:
                fault = dict(suite["faults"][fault_id])
                scored = score_fault(case, fault, tool, result)
                run_scores = [score_fault(case, fault, tool, {"runs": [run]}) for run in result["runs"]]
                scored["run_detections"] = [row["detected"] for row in run_scores]
                if len(set(scored["run_detections"])) > 1:
                    scored["detected"] = False
                    scored["reason"] = "unstable verdict across repeated runs"
                baseline_path = results / f"{case['example']}__base" / f"{tool}.json"
                if baseline_path.is_file() and case["variant"] != "base":
                    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
                    baseline_scored = score_fault(case, fault, tool, baseline)
                    scored["baseline_evidence"] = baseline_scored["evidence"]
                    if scored["detected"] and baseline_scored["detected"]:
                        scored["detected"] = False
                        scored["reason"] = "signature also fires on the known-good control"
                scored["id"] = fault_id
                scored["claim"] = fault.get("claim", "sufficient_condition"
                                              if fault["class"] in ("glitch", "reconvergence") else "property")
                faults.append(scored)
                if scored["detected"] is None:
                    totals[tool]["unscored"] += 1
                else:
                    totals[tool]["known"] += 1
                    if scored["detected"]:
                        totals[tool]["detected"] += 1
            totals[tool]["seconds"] += result.get("seconds") or 0.0
            compared["tools"][tool] = {"status": result["status"], "seconds": result.get("seconds"),
                                       "faults": faults}
        cases.append(compared)
    return {"schema": 1, "suite": suite["name"], "cases": cases, "totals": totals}


def comparison_html(summary: dict) -> str:
    css = """body{font-family:system-ui,sans-serif;margin:1.5rem}table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccd;padding:.4rem;text-align:left;vertical-align:top}th{background:#eef2f7}code{word-break:break-all}"""
    rows = []
    for case in summary["cases"]:
        for tool in TOOL_NAMES:
            for fault in case["tools"][tool]["faults"]:
                evidence = ", ".join(fault["evidence"]) or "not detected"
                rows.append("<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in
                            [case["case"], TOOL_NAMES[tool], fault["id"], fault["claim"],
                             fault["detected"], fault["reason"] or evidence]) + "</tr>")
    totals = "".join(f"<tr><td>{html.escape(TOOL_NAMES[tool])}</td><td>{values['detected']}/{values['known']}</td>"
                     f"<td>{values['unscored']}</td></tr>" for tool, values in summary["totals"].items())
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CDC comparison</title><style>{css}</style></head><body>
<h1>CDC comparison: {html.escape(summary['suite'])}</h1>
<table><thead><tr><th>Case</th><th>Tool</th><th>Fault</th><th>Claim</th><th>Detected</th><th>Evidence / reason</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<h2>Summary</h2><table><thead><tr><th>Tool</th><th>Detected / known</th><th>Unscored</th></tr></thead>
<tbody>{totals}</tbody></table></body></html>
"""


def write_comparison(root: str | Path, suite_path: str | Path, output: str | Path,
                     html_path: str | Path | None = None) -> tuple[dict, list[Path]]:
    summary = compare_suite(root, suite_path)
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    written = [output]
    if html_path is not None:
        html_path = Path(html_path).resolve()
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(comparison_html(summary), encoding="utf-8")
        written.append(html_path)
    return summary, written


__all__ = ["latest_raw", "ofcdc_evidence", "jasper_evidence", "score_fault", "compare_suite",
           "comparison_html", "write_comparison", "TOOL_NAMES"]
