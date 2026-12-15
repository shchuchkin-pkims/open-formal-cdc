# SPDX-License-Identifier: Apache-2.0
"""Check exported direct en_stable bindings against a structural CDC path."""
import argparse
import json
from pathlib import Path


def binding_errors(path, check):
    """Compare direct automatic checks. This does not establish RTL equivalence."""
    structure = path["structure"]
    params = check["params"]
    errors = []
    if check["template"] != "en_stable" or path["name"] not in check["crossings"]:
        errors.append("identity")
    for key, expected in (("data", path["from"]["signal"]), ("clock", path["to"]["clock"]),
                          ("enable", structure.get("enable")),
                          ("enable_active", structure.get("enable_active", "high"))):
        if not expected or params.get(key, "high" if key == "enable_active" else None) != expected:
            errors.append(key)
    if params.get("enable_terms", []) != structure.get("enable_terms", []):
        errors.append("enable_terms")
    return errors


def audit_bindings(model, provenance, root=None):
    from .next_state import Unsupported, verify_capture

    for variant, record in model["variants"].items():
        if root is not None:
            netlist = root / variant / "frontend/netlist.json"
            module = json.loads(netlist.read_text())["modules"][record["design"]["top"]]
        selected = provenance["variants"][variant]["selected"]["checks"]
        for path in record["crossings"]:
            if path["scheme"] != "mux_enable":
                continue
            for name in path["checks"]:
                checks = [c for c in selected if c["name"] == name]
                if len(checks) != 1:
                    errors = ["missing_or_duplicate_check"]
                else:
                    check = checks[0]
                    if check["origin"] != "automatic" or check["template"] != "en_stable":
                        continue
                    if "word_select" in check["params"]:
                        continue
                    errors = binding_errors(path, check)
                row = dict(variant=variant, crossing=path["name"], check=name, errors=errors)
                if root is not None and not errors:
                    try:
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
    args = parser.parse_args()
    root = args.run
    rows = list(audit_bindings(*(json.loads((root / f).read_text())
                                 for f in ("cdc_model.json", "provenance.json")),
                               root=root if args.transition else None))
    print(json.dumps(rows, indent=2))
    if any(row["errors"] for row in rows):
        raise SystemExit(1)
    if not rows or any("unsupported" in row for row in rows):
        raise SystemExit(2)
