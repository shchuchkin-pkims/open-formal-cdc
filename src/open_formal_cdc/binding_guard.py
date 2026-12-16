# SPDX-License-Identifier: Apache-2.0
"""Check exported direct and indexed en_stable bindings against a structural CDC path."""
import argparse
import json
from pathlib import Path


def binding_errors(path, check):
    """Compare automatic checks. This does not establish RTL equivalence."""
    structure = path["structure"]
    params = check["params"]
    errors = []
    if check["template"] != "en_stable" or path["name"] not in check["crossings"]:
        errors.append("identity")
    if path.get("scheme") == "mux_reload":
        contract = structure.get("reload")
        if not contract or contract.get("role") not in ("data", "limit"):
            return [*errors, "reload"]
        base = contract["role"] == "data"
        signal = contract["data"] if base else contract["compare"]["limit"]
        if base and signal != path["from"]["signal"]:
            errors.append("identity")
        enable = params.get("enable")
        expected = dict(data=signal, clock=path["to"]["clock"], enable=enable)
        if enable in contract["advances"]:
            expected["enable_terms"] = [dict(signal=contract["load"], active="low")]
            if base:
                expected["enable_compare"] = contract["compare"]
        elif not base or enable != contract["load"]:
            errors.append("enable")
        if params != expected:
            errors.append("reload_condition")
        return errors
    if "enable_compare" in params:
        errors.append("unexpected_comparison")
    if structure.get("enable_table") or params.get("enable_table"):
        if params.get("data") != path["from"]["signal"] or params.get("clock") != path["to"]["clock"]:
            errors.append("identity")
        if (params.get("enable_table") != structure.get("enable_table")
                or params.keys() - {"data", "clock", "enable_table"}):
            errors.append("enable_table")
        return errors
    for key, expected in (("data", path["from"]["signal"]), ("clock", path["to"]["clock"]),
                          ("enable", structure.get("enable")),
                          ("enable_active", structure.get("enable_active", "high"))):
        if not expected or params.get(key, "high" if key == "enable_active" else None) != expected:
            errors.append(key)
    if params.get("enable_terms", []) != structure.get("enable_terms", []):
        errors.append("enable_terms")
    for key in ("word_select", "word_index"):
        if (params.get(key) != structure.get(key)
                or (key == "word_index" and key in params and type(params[key]) is not int)):
            errors.append(key)
    if structure.get("word_select") is not None or structure.get("word_index") is not None:
        if not structure.get("word_select") or type(structure.get("word_index")) is not int:
            errors.append("incomplete_selector")
    return errors


def audit_bindings(model, provenance, root=None, *, selected_only=False):
    from .next_state import Unsupported, verify_capture
    from .reload_audit import verify_reload

    for variant, record in model["variants"].items():
        if root is not None:
            netlist = root / variant / "frontend/netlist.json"
            module = json.loads(netlist.read_text())["modules"][record["design"]["top"]]
        selected = provenance["variants"][variant]["selected"]["checks"]
        for path in record["crossings"]:
            if path["scheme"] not in ("mux_enable", "mux_select", "mux_reload"):
                continue
            for name in path["checks"]:
                checks = [c for c in selected if c["name"] == name]
                if selected_only and not checks:
                    continue
                if len(checks) != 1:
                    errors = ["missing_or_duplicate_check"]
                else:
                    check = checks[0]
                    if check["origin"] not in ("automatic", "automatic_option") or check["template"] != "en_stable":
                        continue
                    errors = binding_errors(path, check)
                row = dict(variant=variant, crossing=path["name"], check=name, errors=errors)
                if root is not None and not errors:
                    try:
                        if path["scheme"] == "mux_reload":
                            witness = verify_reload(module, record, path)
                        else:
                            witness = verify_capture(module, record["resets"], path, check["params"])
                    except (Unsupported, KeyError, IndexError) as exc:
                        row["unsupported"] = str(exc)
                    else:
                        if witness:
                            errors.append("next_state")
                            row["witness"] = witness
                        else:
                            row["next_state"] = "match"
                yield row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--transition", action="store_true", help="also check direct DFF transitions")
    parser.add_argument("--selected-only", action="store_true", help="limit a filtered run to selected checks")
    args = parser.parse_args()
    root = args.run
    rows = list(audit_bindings(*(json.loads((root / f).read_text())
                                 for f in ("cdc_model.json", "provenance.json")),
                               root=root if args.transition else None, selected_only=args.selected_only))
    print(json.dumps(rows, indent=2))
    if any(row["errors"] for row in rows):
        raise SystemExit(1)
    if not rows or any("unsupported" in row for row in rows):
        raise SystemExit(2)
