# SPDX-License-Identifier: Apache-2.0
"""P1.11. Evaluate exported capture guards on manual RTL truth tables."""
import argparse
import json
from copy import deepcopy
from itertools import product
from pathlib import Path

from common import write_csv, write_json
from open_formal_cdc.binding_guard import binding_errors
from score_nested import GROUPS
from strict_audit import differences


def vectors(top, data):
    if top in ("sync_data", "cdc_handshake"):
        for a, b in product(range(2), repeat=2):
            if top == "sync_data":
                yield {"genblk1.out_toggle": a, "genblk1.out_toggle_d1": b}, a != b
            else:
                yield {"req_sync": a, "req_sync_prev": b, "i_dst_rst_n": 1}, a != b
    else:
        response = data in ("m_axil_rdata_reg", "m_axil_bresp_reg")
        state, flag = (("s_state_reg", "m_flag_sync_reg_2") if response else
                       ("m_state_reg", "s_flag_sync_reg_2"))
        for s, f in product(range(4), range(2)):
            yield {state: s, flag: f}, s == int(response) and f == 1


def capture(module, params, inputs):
    # Independent of the structural classifier. Support only the frozen cones.
    nets = module["netnames"]
    values = {}
    for name, number in inputs.items():
        for i, bit in enumerate(nets[name]["bits"]):
            values[bit] = (number >> i) & 1
    drivers = {c["connections"]["Y"][0]: c for c in module["cells"].values()
               if len(c["connections"].get("Y", [])) == 1}

    def bit_value(bit):
        if bit in ("0", "1"):
            return int(bit)
        if bit in values:
            return values[bit]
        cell = drivers[bit]
        op = cell["type"]
        pins = cell["connections"]
        a = [bit_value(x) for x in pins["A"]]
        if op == "$logic_not":
            return not any(a)
        if op == "$reduce_and":
            return all(a)
        b = [bit_value(x) for x in pins["B"]]
        if len(a) != len(b) or op not in ("$eq", "$ne", "$xor") or (op == "$xor" and len(a) != 1):
            raise ValueError((op, a, b))
        return (a == b) if op == "$eq" else (a != b)

    terms = [dict(signal=params["enable"], active=params["enable_active"])]
    terms.extend(params.get("enable_terms", []))
    result = True
    for term in terms:
        bit, = nets[term["signal"]]["bits"]
        result &= bit_value(bit) == {"high": 1, "low": 0}[term["active"]]
    return result


def trials(root, transition=None):
    for series, subdir, projects in GROUPS:
        if series == "first" or subdir == "v2/first":
            continue
        for top, targets in projects.items():
            folder = root / subdir / top / "control/run"
            module = json.loads((folder / "base/frontend/netlist.json").read_text())["modules"][top]
            model, prov, results = (json.loads((folder / f"{key}.json").read_text())
                                    for key in ("cdc_model", "provenance", "results"))
            for target, data in targets.items():
                changes = ["control"]
                if series == "corrected":
                    changes += ["data", "clock", "invert", "joint"]
                    if top != "sync_data":
                        changes.append("omit")
                for change in changes:
                    m, p = deepcopy(model), deepcopy(prov)
                    check, = [c for c in p["variants"]["base"]["selected"]["checks"]
                              if c["template"] == "en_stable" and c["params"]["data"] == data]
                    path, = [x for x in m["variants"]["base"]["crossings"] if check["name"] in x["checks"]]
                    params = check["params"]
                    if change == "data":
                        params["data"] = path["to"]["signal"]
                    if change == "clock":
                        params["clock"] = path["from"]["clock"]
                    if change in ("invert", "joint"):
                        params["enable_active"] = {"low": "high", "high": "low"}[params["enable_active"]]
                        if change == "joint":
                            path["structure"]["enable_active"] = params["enable_active"]
                    if change == "omit":
                        params["enable_terms"].pop()
                    if transition:
                        if series != "opt_dff":
                            result = transition(module, m["variants"]["base"], path, params)
                            yield dict(series=series, top=top, target=target, change=change, **result)
                        continue
                    row = dict(variant="base", crossing=path["name"])
                    legacy = list(differences(row, m, results, p))
                    errors = binding_errors(path, check)
                    table = list(vectors(top, data))
                    wrong = [v for v, expected in table if capture(module, params, v) != expected]
                    yield dict(series=series, top=top, target=target, change=change,
                               legacy=",".join(legacy), binding=",".join(errors),
                               vectors=len(table), wrong=len(wrong),
                               witness=json.dumps(wrong[0], sort_keys=True) if wrong else "")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    rows = list(trials(args.root))
    stats = {}
    for row in rows:
        key = row["series"] + "/" + row["change"]
        counts = stats.setdefault(key, dict(n=0, legacy=0, binding=0, guard=0, combined=0, vectors=0, wrong=0))
        counts["n"] += 1
        for field in ("legacy", "binding"):
            counts[field] += bool(row[field])
        counts["guard"] += bool(row["wrong"])
        counts["combined"] += bool(row["binding"] or row["wrong"])
        for field in ("vectors", "wrong"):
            counts[field] += row[field]
    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out / "trials.csv", list(rows[0]), rows)
    write_json(args.out / "summary.json", stats)
