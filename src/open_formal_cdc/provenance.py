# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Optional provenance export for automatic and explicitly configured checks."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from .config import Config


def _signature(item) -> str:
    kind = getattr(item, "template", None) or item.kind
    return kind + json.dumps(item.params, sort_keys=True)


def _crossing_signature(item) -> tuple:
    return item.name, item.src.signal, item.dst.signal, item.scheme


def capture_structure(cfg: Config, variant: str, structure, auto_x, auto_c, auto_a,
                      base_x, base_c, base_a, events, selected_x, selected_c, selected_a,
                      rtl_attributes: dict, out: Path) -> None:
    """Save proposals and the result of their merge with the explicit configuration."""
    default_checks = {_signature(c) for c in base_c}
    default_assumptions = {_signature(a) for a in base_a}
    default_crossings = {_crossing_signature(x) for x in base_x}
    explicit_checks = {c.name for c in cfg.checks}
    explicit_crossings = {x.name: ((x.src.signal, x.dst.signal), x) for x in cfg.crossings}
    explicit_pairs = {pair for pair, _ in explicit_crossings.values()}
    explicit_assumptions = {a.name for a in cfg.assumptions}

    proposal_checks = []
    origins = {}
    for event in events:
        item = next(c for c in auto_c if c.name == event["name"])
        origin = "automatic" if _signature(item) in default_checks else "automatic_option"
        record = {**event, "origin": origin}
        if event["name"] in explicit_checks:
            record["suppressed"] = "explicit check with the same name"
        proposal_checks.append(record)
        origins.setdefault(event["name"], origin)

    proposal_crossings = []
    crossing_origins = {}
    for x in auto_x:
        origin = "automatic" if _crossing_signature(x) in default_crossings else "automatic_option"
        crossing_origins[x.name] = origin
        record = {"crossing": asdict(x), "origin": origin,
                  "rtl_attributes": rtl_attributes.get(x.name, {})}
        pair = (x.src.signal, x.dst.signal)
        if pair in explicit_pairs:
            manual = next(m for p, m in explicit_crossings.values() if p == pair)
            record["suppressed"] = f"explicit crossing '{manual.name}' with the same endpoints"
        proposal_crossings.append(record)

    proposal_assumptions = []
    assumption_origins = {}
    for a in auto_a:
        origin = "automatic" if _signature(a) in default_assumptions else "automatic_option"
        assumption_origins[a.name] = origin
        record = {"assumption": asdict(a), "origin": origin}
        if a.name in explicit_assumptions:
            record["suppressed"] = "explicit assumption with the same name"
        proposal_assumptions.append(record)

    checks = []
    for c in selected_c:
        origin = "explicit_yaml" if c.name in explicit_checks else origins.get(c.name, "unknown")
        checks.append({"name": c.name, "template": c.template, "params": c.params,
                       "origin": origin, "selected": True, "kind": "check",
                       "crossings": [x.name for x in selected_x if c.name in x.checks],
                       "executions": []})
    crossings = []
    for x in selected_x:
        origin = "explicit_yaml" if x.name in explicit_crossings else crossing_origins.get(x.name, "unknown")
        crossings.append({"crossing": asdict(x), "origin": origin,
                          "rtl_attributes": rtl_attributes.get(x.name, {})})
    assumptions = []
    for a in selected_a:
        origin = "explicit_yaml" if a.name in explicit_assumptions else assumption_origins.get(a.name, "unknown")
        assumptions.append({"assumption": asdict(a), "origin": origin})

    unknown_domains = {name: dom for name, dom in structure.domains.items() if dom.startswith("unknown")}
    ambiguities = [{"kind": "name_collision" if e["name_collision"] else "deduplicated",
                    "requested_name": e["requested_name"], "selected_name": e["name"]}
                   for e in events if e["name_collision"] or e["renamed"]]
    ambiguities += [{"kind": "unlinked_automatic_check", "check": c["name"]}
                    for c in checks if c["origin"].startswith("automatic") and not c["crossings"]]
    data = {"schema": 1, "variant": variant, "structural_enabled": True,
            "input_domains": [asdict(i) for i in cfg.inputs],
            "unknown_domains": unknown_domains, "warnings": structure.warnings,
            "proposals": {"crossings": proposal_crossings, "checks": proposal_checks,
                          "assumptions": proposal_assumptions},
            "selected": {"crossings": crossings, "checks": checks, "assumptions": assumptions},
            "ambiguities": ambiguities}
    target = out / "_provenance"
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{variant}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                                            encoding="utf-8")


def _model_record(model, out: Path) -> dict:
    record = asdict(model)
    if model.trace:
        try:
            record["trace"] = str(Path(model.trace).resolve().relative_to(out.resolve()))
        except ValueError:
            record["trace"] = model.trace
    return record


def write_run_provenance(cfg: Config, result, out: Path) -> None:
    """Add actual model executions and verdicts to the structural provenance."""
    variants = {}
    for variant in cfg.variants:
        source = out / "_provenance" / f"{variant.name}.json"
        if not source.is_file():
            continue
        data = json.loads(source.read_text(encoding="utf-8"))
        outcomes = [o for o in result.outcomes if o.variant == variant.name]
        by_name = {}
        for outcome in outcomes:
            by_name.setdefault(outcome.check, []).append(outcome)
        service = []
        for c in data["selected"]["checks"]:
            executions = by_name.get(c["name"], [])
            c["executions"] = [{"kind": o.kind, "status": o.status, "assumes": o.assumes,
                                "baseline_of": o.baseline_of,
                                "models": [_model_record(m, out) for m in o.models]}
                               for o in executions]
            c["executed"] = bool(executions)
            if executions:
                c["kind"] = executions[0].kind
            c["standalone_interface"] = not c["crossings"]
        selected_names = {c["name"] for c in data["selected"]["checks"]}
        for outcome in outcomes:
            record = {"name": outcome.check, "template": outcome.template,
                      "kind": outcome.kind, "status": outcome.status, "assumes": outcome.assumes,
                      "baseline_of": outcome.baseline_of,
                      "models": [_model_record(m, out) for m in outcome.models]}
            if outcome.kind != "check" or outcome.check not in selected_names:
                service.append(record)
        data["service_tasks"] = service
        data["verdicts"] = [asdict(v) for v in result.verdicts if v.variant == variant.name]
        data["assumption_states"] = result.states.get(variant.name, {})
        variants[variant.name] = data
    payload = {"schema": 1, "tool": "open-formal-cdc", "config": str(cfg.path),
               "time_models": cfg.options.time_models, "variants": variants}
    (out / "provenance.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                                         encoding="utf-8")
