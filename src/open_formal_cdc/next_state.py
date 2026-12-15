# SPDX-License-Identifier: Apache-2.0
"""Bounded exhaustive local check for direct $dff data paths in Yosys JSON."""


class Unsupported(Exception):
    """No conclusion for this cone."""


class _NeedBit(Exception):
    pass


def verify_capture(module, resets, path, params, budget=4096):
    """Return a local counterexample or None. Raise Unsupported if incomplete."""
    nets = module["netnames"]
    drivers = {}
    regs = {}
    leaves = {b for port in module["ports"].values() if port["direction"] == "input"
              for b in port["bits"]}
    for cell in module["cells"].values():
        pins = cell["connections"]
        for i, bit in enumerate(pins.get("Q", [])):
            leaves.add(bit)
            if cell["type"] == "$dff":
                regs[bit] = pins["D"][i]
        for i, bit in enumerate(pins.get("Y", [])):
            drivers[bit] = cell["type"], pins, i

    def scalar(name):
        bits = nets[name]["bits"]
        if len(bits) != 1:
            raise Unsupported(name)
        return bits[0]

    fixed = {scalar(r["port"]): int(r["active_low"]) for r in resets}
    terms = [dict(signal=params["enable"], active=params.get("enable_active", "high"))]
    terms.extend(params.get("enable_terms", []))
    literals = [(scalar(t["signal"]), {"high": 1, "low": 0}[t["active"]]) for t in terms]

    def evaluate(bit, values, stack=frozenset()):
        if bit in ("0", "1"):
            return int(bit)
        if bit in values:
            return values[bit]
        if bit in leaves:
            raise _NeedBit(bit)
        if bit in stack or bit not in drivers:
            raise Unsupported(bit)
        op, pins, i = drivers[bit]

        def read(b):
            return evaluate(b, values, stack | {bit})

        if op == "$mux":
            return read(pins["B" if read(pins["S"][0]) else "A"][i])
        if op == "$logic_not":
            return int(not any(map(read, pins["A"])))
        if op in ("$eq", "$ne", "$xor") and len(pins["A"]) == len(pins["B"]):
            if op == "$xor":
                return read(pins["A"][i]) ^ read(pins["B"][i])
            same = all(read(a) == read(b) for a, b in zip(pins["A"], pins["B"]))
            return int(same == (op == "$eq"))
        raise Unsupported(op)

    pairs = path["structure"]["bits"]
    if not pairs:
        raise Unsupported("empty binding")
    for src_index, dst_index in pairs:
        src = nets[params["data"]]["bits"][src_index]
        q = nets[path["to"]["signal"]]["bits"][dst_index]
        if q not in regs:
            raise Unsupported(q)
        pending = [fixed]
        while pending:
            if budget <= 0:
                raise Unsupported("branch budget")
            budget -= 1
            values = pending.pop()
            try:
                actual = evaluate(regs[q], values)
                load = all(evaluate(bit, values) == polarity for bit, polarity in literals)
                expected = evaluate(src if load else q, values)
            except _NeedBit as need:
                pending.extend({**values, need.args[0]: v} for v in (0, 1))
                continue
            if actual != expected:
                return dict(dst_index=dst_index, inputs=values, actual=actual, expected=expected)
    return None
