# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Import external CDC reports into the common results.json representation."""

from __future__ import annotations

import json
from pathlib import Path

TOOLS = ("auto", "rtl-buddy", "icarium", "clockguard", "opencdc")


def _severity(value: str | None, waived=False) -> str:
    if waived:
        return "note"
    value = (value or "warning").lower()
    if value in ("error", "err", "fatal"):
        return "cex"
    if value in ("note", "info", "information"):
        return "note"
    return "unknown"


def _item(tool: str, index: int, rule: str, severity: str | None, message: str,
          raw: dict, waived=False) -> dict:
    status = _severity(severity, waived)
    detail = message or str(raw.get("reason") or raw.get("title") or "external finding")
    if waived:
        detail += " (waived)"
    return {"variant": tool, "check": f"external_{index:04d}", "kind": "external", "template": rule,
            "status": status, "expect": None, "ok": None, "assumes": [], "baseline_of": None,
            "origin": {"tool": tool, "raw": raw},
            "models": [{"model": "external", "status": status, "step": None, "trace": None,
                        "detail": detail, "seconds": 0}]}


def _driver_version(data: dict, tool: str) -> str:
    generator = data.get("generator") or {}
    return str(generator.get("version") or data.get("version") or "unknown")


def _import_rtl_buddy(data: dict) -> tuple[str, str, list[dict]]:
    out = []
    for index, raw in enumerate(data.get("violations") or []):
        rule = str(raw.get("rule_id") or raw.get("rule") or "unknown")
        message = str(raw.get("message") or "")
        out.append(_item("rtl-buddy", index, rule, raw.get("severity"), message, raw,
                         bool(raw.get("waived"))))
    return "rtl-buddy", _driver_version(data, "rtl-buddy"), out


def _import_clockguard(data: dict) -> tuple[str, str, list[dict]]:
    out = []
    for index, raw in enumerate(data.get("violations") or []):
        rule = str(raw.get("rule") or raw.get("rule_id") or "unknown")
        where = " -> ".join(str(raw.get(key)) for key in ("from", "to") if raw.get(key))
        message = str(raw.get("message") or where)
        out.append(_item("clockguard", index, rule, raw.get("severity"), message, raw,
                         bool(raw.get("waived"))))
    return "clockguard", _driver_version(data, "clockguard"), out


def _import_opencdc(data: dict) -> tuple[str, str, list[dict]]:
    out = []
    for index, raw in enumerate(data.get("findings") or []):
        rule = str(raw.get("rule_id") or raw.get("rule") or "unknown")
        message = str(raw.get("reason") or raw.get("message") or raw.get("safety_status") or "")
        out.append(_item("opencdc", index, rule, raw.get("severity"), message, raw,
                         bool(raw.get("waived"))))
    return "opencdc", _driver_version(data, "opencdc"), out


def _import_icarium(data: dict) -> tuple[str, str, list[dict]]:
    out = []
    index = 0
    for group in data.get("groups") or []:
        for raw in group.get("items") or []:
            rule = str(group.get("rule") or "unknown")
            message = str(raw.get("message") or group.get("title") or "")
            waiver = raw.get("waiver")
            out.append(_item("icarium", index, rule, raw.get("severity") or group.get("severity"),
                             message, raw, waiver is not None))
            index += 1
    return "icarium", _driver_version(data, "icarium"), out


def _import_sarif(data: dict, base: Path) -> tuple[str, str, list[dict]]:
    runs = data.get("runs") or []
    driver = ((runs[0].get("tool") or {}).get("driver") or {}) if runs else {}
    tool = str(driver.get("name") or "external-sarif")
    out = []
    for run in runs:
        for raw in run.get("results") or []:
            message = (raw.get("message") or {}).get("text", "")
            item = _item(tool, len(out), str(raw.get("ruleId") or "unknown"),
                         raw.get("level"), message, raw, bool(raw.get("waived")))
            for index in raw.get("artifacts") or []:
                artifact = (run.get("artifacts") or [])[index]
                uri = (artifact.get("location") or {}).get("uri")
                if uri:
                    item["models"][0]["trace"] = str((base / uri).resolve())
                    break
            out.append(item)
    return tool, str(driver.get("version") or "unknown"), out


def _detect(data: dict) -> str:
    if data.get("runs"):
        return "sarif"
    if data.get("groups"):
        return "icarium"
    if data.get("findings"):
        return "opencdc"
    if (data.get("generator") or {}).get("name") == "rtl-buddy-cdc":
        return "rtl-buddy"
    if data.get("top") and data.get("violations") is not None:
        return "clockguard"
    if data.get("violations") is not None:
        return "rtl-buddy"
    raise ValueError("unrecognized external CDC report format")


def import_external(path: str | Path, tool: str = "auto") -> dict:
    path = Path(path).resolve()
    if tool not in TOOLS:
        raise ValueError(f"unknown external tool '{tool}', expected one of {TOOLS}")
    data = json.loads(path.read_text(encoding="utf-8"))
    kind = _detect(data) if tool == "auto" else tool
    importers = {"rtl-buddy": _import_rtl_buddy, "clockguard": _import_clockguard,
                 "opencdc": _import_opencdc, "icarium": _import_icarium, "sarif": _import_sarif}
    if kind == "sarif" and tool != "auto":
        raise ValueError("SARIF input is detected automatically; omit --from or use --from auto")
    name, version, outcomes = (importers[kind](data) if kind != "sarif" else _import_sarif(data, path.parent))
    return {"tool": name, "version": version, "config": str(path), "time_models": [],
            "results": outcomes, "crossings": [], "cells": {}}
