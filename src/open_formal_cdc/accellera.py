# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Export proof-backed port attributes in the Accellera CDC Tcl format."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .reporting import _load

SAFE = {"safe", "safe_assuming"}
SYNC_SCHEMES = {"ndff", "ndff_bus", "gray_bus", "mux_enable", "handshake", "pulse_toggle",
                "async_fifo", "reset_sync", "user_cell"}


def _base(name: str) -> str:
    return re.sub(r"\[\d+(?::\d+)?\]$", "", name)


def _variant(model: dict, requested: str | None) -> tuple[str, dict]:
    variants = model.get("variants") or {}
    if requested is not None:
        if requested not in variants:
            raise ValueError(f"variant '{requested}' not found (available: {', '.join(sorted(variants))})")
        return requested, variants[requested]
    if len(variants) != 1:
        raise ValueError("multiple variants in cdc_model.json; specify --variant")
    name = next(iter(variants))
    return name, variants[name]


def _netlist(results: Path, variant: str, top: str) -> dict:
    path = results.parent / variant / "frontend" / "netlist.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("modules", {}).get(top, {})


def _port_lines(content: dict, module: dict) -> list[str]:
    clocks = {c["port"]: c for c in content.get("clocks", [])}
    resets = {r["port"]: r for r in content.get("resets", [])}
    inputs = {i["port"]: i for i in content.get("inputs", [])}
    output_clocks = content.get("outputs") or {}
    lines = []
    for name, port in sorted((module.get("ports") or {}).items()):
        direction = port.get("direction", "input")
        if name in clocks:
            kind = "clock"
        elif name in resets:
            kind = "async_reset"
        else:
            kind = "data"
        attributes = [f"-name {name}", f"-direction {direction}", f"-type {kind}"]
        if name in clocks and clocks[name].get("period") is not None:
            attributes.append(f"-clock_period {clocks[name]['period']}")
        if name in resets:
            attributes.append(f"-polarity {'low' if resets[name].get('active_low') else 'high'}")
        if name in inputs and inputs[name].get("clock"):
            attributes.append(f"-associated_from_clocks {inputs[name]['clock']}")
        if name in output_clocks:
            attributes.append(f"-associated_to_clocks {output_clocks[name]}")
        lines.append("  accellera_cdc::set_port " + " ".join(attributes))
    return lines


def _evidence(crossing: dict) -> str:
    verdict = crossing.get("verdict")
    reasons = "; ".join(crossing.get("reasons") or [])
    depends = ", ".join(crossing.get("relies_on") or [])
    text = f"verdict={verdict}"
    if reasons:
        text += f"; {reasons}"
    if depends:
        text += f"; relies_on={depends}"
    return text


def _proof_attributes(content: dict, module: dict) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    checks = {c["name"]: c for c in content.get("checks", [])}

    def add(port: str, attribute: str, evidence: str):
        if port:
            out.setdefault(port, []).append((attribute, evidence))

    def output_for(crossing: dict) -> str:
        destination = _base((crossing.get("to") or {}).get("signal", ""))
        if destination in (module.get("ports") or {}):
            return destination
        structure = crossing.get("structure") or {}
        stages = structure.get("stages") or []
        if stages:
            bits = (module.get("netnames", {}).get(stages[-1]) or {}).get("bits")
            for name, port in (module.get("ports") or {}).items():
                if port.get("direction") == "output" and port.get("bits") == bits:
                    return name
        return ""

    for crossing in content.get("crossings", []):
        if crossing.get("verdict") not in SAFE:
            continue
        src = _base((crossing.get("from") or {}).get("signal", ""))
        dst = output_for(crossing)
        evidence = _evidence(crossing)
        scheme = crossing.get("scheme")
        if scheme in SYNC_SCHEMES:
            add(dst, "-logic internal_sync", evidence)
        if scheme == "static":
            clock = (crossing.get("from") or {}).get("clock")
            if clock:
                add(src, f"-cdc_static {clock}", evidence)
        if scheme == "mux_enable":
            enable = _base((crossing.get("structure") or {}).get("enable") or "")
            add(enable, "-type cdc_control", evidence)
        for name in crossing.get("checks", []):
            if checks.get(name, {}).get("template") == "gray":
                add(src, "-hamming1", evidence)
    return out


def _assumption_attributes(content: dict) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    for assumption in content.get("assumptions", []):
        if assumption.get("state") != "proven":
            continue
        params = assumption.get("params") or {}
        signal = _base(str(params.get("signal") or ""))
        if not signal:
            continue
        evidence = f"assumption {assumption['name']} proven by its twin"
        if assumption.get("kind") == "static":
            clock = next((i.get("clock") for i in content.get("inputs", []) if i["port"] == signal), None)
            if clock:
                out.setdefault(signal, []).append((f"-cdc_static {clock}", evidence))
        elif assumption.get("kind") == "constant":
            out.setdefault(signal, []).append(("-constant", evidence + f"; value={params.get('value')}"))
    return out


def write_accellera(results: str | Path, output: str | Path, variant: str | None = None) -> Path:
    results = Path(results).resolve()
    data, model = _load(results)
    if data.get("tool") != "open-formal-cdc":
        raise ValueError("Accellera export requires Open Formal CDC results, not an external report")
    variant, content = _variant(model, variant)
    top = (content.get("design") or {}).get("top", "module")
    module = _netlist(results, variant, top)
    if not module.get("ports"):
        raise ValueError(f"no netlist ports for Accellera export in {results.parent / variant / 'frontend'}")
    attributes = _proof_attributes(content, module)
    assumptions = _assumption_attributes(content)
    for port, items in assumptions.items():
        attributes.setdefault(port, []).extend(items)
    lines = [f"# Generated by Open Formal CDC {data.get('version', 'unknown')}",
             f"# Results: {results}", f"# Variant: {variant}",
             "# Attributes are emitted only from safe/safe_assuming results or proven twins.",
             f"accellera_cdc::set_module -name {top}"]
    domains = content.get("clock_domains") or {}
    if not domains:
        domains = {c["name"]: c["name"] for c in content.get("clocks", [])}
    ports = {c["name"]: c["port"] for c in content.get("clocks", [])}
    for domain in sorted(set(domains.values())):
        clocks = sorted(ports[name] for name, value in domains.items() if value == domain and name in ports)
        if clocks:
            lines.append(f"accellera_cdc::set_clock_group -name {domain} -clocks {{{' '.join(clocks)}}}")
    for line in _port_lines(content, module):
        name = line.split()[2]
        lines.append(line)
        port_index = len(lines) - 1
        for attribute, evidence in attributes.get(name, []):
            if attribute.startswith("-type ") and "-type data" in lines[port_index]:
                lines[port_index] = lines[port_index].replace("-type data", attribute)
            elif attribute not in lines[port_index]:
                lines[port_index] += f" {attribute}"
            lines.append(f"  # {evidence}")
    for assumption in content.get("assumptions", []):
        lines.append(f"# assumption {assumption['name']}: kind={assumption.get('kind')}, "
                     f"state={assumption.get('state')}, params={assumption.get('params')}")
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output
