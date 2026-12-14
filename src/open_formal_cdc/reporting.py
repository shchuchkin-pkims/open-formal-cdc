# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Standalone HTML and SARIF reports from an existing results.json."""

from __future__ import annotations

import html
import json
import os
from collections import Counter
from pathlib import Path


def _load(results: Path) -> tuple[dict, dict]:
    data = json.loads(results.read_text(encoding="utf-8"))
    model_path = results.parent / "cdc_model.json"
    model = json.loads(model_path.read_text(encoding="utf-8")) if model_path.is_file() else {}
    return data, model


def _trace_uri(trace: str, parent: Path) -> str:
    return Path(os.path.relpath(trace, parent)).as_posix()


def _link(trace: str | None, parent: Path) -> str:
    if not trace:
        return ""
    uri = html.escape(_trace_uri(trace, parent), quote=True)
    return f'<a href="{uri}">VCD</a>'


def _cell(value, parent: Path | None = None) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    return html.escape(str(value))


def _rows(data: dict, parent: Path) -> str:
    rows = []
    for outcome in data.get("results", []):
        models = outcome.get("models") or [None]
        for model in models:
            model = model or {}
            status = model.get("status", outcome.get("status", "not_run"))
            detail = model.get("detail", "")
            values = [outcome.get("variant"), outcome.get("check"), outcome.get("kind"),
                      outcome.get("template"), model.get("model", "-"), status, model.get("step"),
                      outcome.get("expect"), outcome.get("ok"), detail]
            rows.append("    <tr data-status=\"" + html.escape(str(status), quote=True) + "\">"
                        + "".join(f"<td>{_cell(value)}</td>" for value in values)
                        + f"<td>{_link(model.get('trace'), parent)}</td></tr>")
    return "\n".join(rows)


def _crossing_rows(data: dict) -> str:
    rows = []
    for verdict in data.get("crossings", []):
        values = [verdict.get("variant"), verdict.get("crossing"), verdict.get("scheme"),
                  verdict.get("verdict"), verdict.get("expect"), verdict.get("ok"),
                  "; ".join(verdict.get("reasons") or []), ", ".join(verdict.get("relies_on") or [])]
        status = str(verdict.get("verdict", "unknown"))
        rows.append("    <tr data-status=\"" + html.escape(status, quote=True) + "\">"
                    + "".join(f"<td>{_cell(value)}</td>" for value in values) + "</tr>")
    return "\n".join(rows)


def _assumption_rows(model: dict) -> str:
    rows = []
    for variant, content in model.get("variants", {}).items():
        for assumption in content.get("assumptions", []):
            values = [variant, assumption.get("name"), assumption.get("kind"), assumption.get("state"),
                      assumption.get("params")]
            rows.append("    <tr data-status=\"" + html.escape(str(assumption.get("state")), quote=True)
                        + "\">" + "".join(f"<td>{_cell(value)}</td>" for value in values) + "</tr>")
    return "\n".join(rows)


def _cell_rows(data: dict, parent: Path) -> str:
    rows = []
    for cell, content in data.get("cells", {}).items():
        for outcome in content.get("results", []):
            for model in outcome.get("models") or []:
                values = [cell, outcome.get("variant"), outcome.get("check"), outcome.get("template"),
                          model.get("model"), model.get("status", outcome.get("status")), model.get("detail")]
                rows.append("    <tr data-status=\"" + html.escape(str(model.get("status")), quote=True)
                            + "\">" + "".join(f"<td>{_cell(value)}</td>" for value in values)
                            + f"<td>{_link(model.get('trace'), parent)}</td></tr>")
    return "\n".join(rows)


def _html(data: dict, model: dict, parent: Path) -> str:
    statuses = Counter(o.get("status") for o in data.get("results", []))
    verdicts = Counter(v.get("verdict") for v in data.get("crossings", []))
    summary = ", ".join(f"{key}={value}" for key, value in sorted(statuses.items())) or "no checks"
    crossing_summary = ", ".join(f"{key}={value}" for key, value in sorted(verdicts.items())) or "no crossings"
    css = """body{font-family:system-ui,sans-serif;margin:1.5rem;color:#17202a}table{border-collapse:collapse;width:100%;margin:.7rem 0 1.5rem}th,td{border:1px solid #ccd;padding:.35rem .5rem;text-align:left;vertical-align:top}th{background:#eef2f7;position:sticky;top:0}td:nth-child(6){font-weight:600}input,select{margin:.4rem;padding:.35rem}.ok{color:#176b35}.bad{color:#a22}code{word-break:break-all}"""
    script = """const filter=document.querySelector('#filter');const status=document.querySelector('#status');function apply(){const text=filter.value.toLowerCase();const wanted=status.value;document.querySelectorAll('tbody tr').forEach(row=>{row.style.display=((!wanted||row.dataset.status===wanted)&&row.textContent.toLowerCase().includes(text))?'':'none';});}filter.addEventListener('input',apply);status.addEventListener('change',apply);"""
    assumptions = _assumption_rows(model)
    cells = _cell_rows(data, parent)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Open Formal CDC report</title><style>{css}</style></head><body>
<h1>Open Formal CDC report</h1>
<p><b>Version:</b> {_cell(data.get('version'))}<br><b>Configuration:</b> <code>{_cell(data.get('config'))}</code><br>
<b>Time models:</b> {_cell(data.get('time_models'))}<br><b>Checks:</b> {_cell(summary)}<br><b>Crossings:</b> {_cell(crossing_summary)}</p>
<p><label>Filter <input id="filter" type="search" placeholder="signal, check, status"></label>
<label>Status <select id="status"><option value="">all</option><option>cex</option><option>error</option><option>unknown</option><option>unsafe</option><option>unresolved</option><option>proven</option><option>safe</option><option>safe_assuming</option><option>structural</option><option>warning</option><option>note</option></select></label></p>
<h2>Checks</h2><table><thead><tr><th>Variant</th><th>Check</th><th>Kind</th><th>Template</th><th>Model</th><th>Status</th><th>Step</th><th>Expected</th><th>OK</th><th>Detail</th><th>Trace</th></tr></thead>
<tbody>{_rows(data, parent)}</tbody></table>
<h2>Crossings</h2><table><thead><tr><th>Variant</th><th>Crossing</th><th>Scheme</th><th>Verdict</th><th>Expected</th><th>OK</th><th>Reasons</th><th>Depends on</th></tr></thead>
<tbody>{_crossing_rows(data)}</tbody></table>
{('<h2>Assumptions</h2><table><thead><tr><th>Variant</th><th>Name</th><th>Kind</th><th>State</th><th>Parameters</th></tr></thead><tbody>' + assumptions + '</tbody></table>') if assumptions else ''}
{('<h2>Synchronizer cells</h2><table><thead><tr><th>Cell</th><th>Variant</th><th>Check</th><th>Template</th><th>Model</th><th>Status</th><th>Detail</th><th>Trace</th></tr></thead><tbody>' + cells + '</tbody></table>') if cells else ''}
<script>{script}</script></body></html>
"""


def _sarif(data: dict, parent: Path) -> dict:
    templates = sorted({o.get("template") for o in data.get("results", []) if o.get("template")})
    schemes = sorted({v.get("scheme") for v in data.get("crossings", []) if v.get("scheme")})
    rules = ([{"id": f"check/{name}", "name": name, "shortDescription": {"text": f"CDC check {name}"}}
              for name in templates]
             + [{"id": f"cdc/{name}", "name": name, "shortDescription": {"text": f"CDC scheme {name}"}}
                for name in schemes])
    artifacts = []
    results = []

    def artifact(trace):
        index = len(artifacts)
        artifacts.append({"location": {"uri": _trace_uri(trace, parent)},
                          "description": {"text": "VCD counterexample trace"}})
        return index

    def add(rule, level, text, trace=None):
        item = {"ruleId": rule, "level": level, "message": {"text": text}}
        if trace:
            item["artifacts"] = [artifact(trace)]
        results.append(item)

    for outcome in data.get("results", []):
        for model in outcome.get("models") or [{}]:
            status = model.get("status", outcome.get("status", "unknown"))
            if status == "proven" and outcome.get("ok") is not False:
                continue
            level = "error" if status in ("cex", "error", "model_mismatch") else "warning"
            text = (f"{outcome.get('variant')}/{outcome.get('check')} [{model.get('model', '-')}] "
                    f"{status}: {model.get('detail', '')}")
            if outcome.get("ok") is False:
                text += f" (expected {outcome.get('expect')})"
            add(f"check/{outcome.get('template')}", level, text, model.get("trace"))
    levels = {"unsafe": "error", "no_scheme": "error", "structural": "error", "unresolved": "warning",
              "warning": "warning", "note": "note", "safe_assuming": "note"}
    for verdict in data.get("crossings", []):
        status = verdict.get("verdict")
        if status not in levels:
            continue
        text = f"{verdict.get('variant')}/{verdict.get('crossing')}: {status}; " + "; ".join(verdict.get("reasons") or [])
        if verdict.get("ok") is False:
            text += f" (expected {verdict.get('expect')})"
        add(f"cdc/{verdict.get('scheme')}", levels[status], text)
    return {"$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": "Open Formal CDC", "version": data.get("version", "unknown"),
                                           "informationUri": "https://github.com/shchuchkin-pkims/open-formal-cdc",
                                           "rules": rules}},
                      "artifacts": artifacts, "results": results,
                      "columnKind": "utf16CodeUnits"}]}


def write_reports(results: str | Path, html_path: str | Path | None = None,
                  sarif_path: str | Path | None = None, external: str | None = None,
                  accellera_path: str | Path | None = None, accellera_variant: str | None = None) -> list[Path]:
    results = Path(results).resolve()
    if external is not None and accellera_path is not None:
        raise ValueError("Accellera export is available only for Open Formal CDC results")
    if external is not None:
        from .adapters import import_external
        data, model = import_external(results, external), {}
    else:
        data, model = _load(results)
    written = []
    if html_path is not None:
        html_path = Path(html_path).resolve()
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(_html(data, model, html_path.parent), encoding="utf-8")
        written.append(html_path)
    if sarif_path is not None:
        sarif_path = Path(sarif_path).resolve()
        sarif_path.parent.mkdir(parents=True, exist_ok=True)
        sarif_path.write_text(json.dumps(_sarif(data, sarif_path.parent), ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
        written.append(sarif_path)
    if accellera_path is not None:
        from .accellera import write_accellera
        written.append(write_accellera(results, accellera_path, accellera_variant))
    return written
