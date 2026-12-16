# SPDX-License-Identifier: Apache-2.0
"""Local checks for direct and indexed register data paths in Yosys JSON."""
import re


class Unsupported(Exception):
    """No conclusion for this cone."""


class _NeedBit(Exception):
    pass


def _bits(nets, name):
    if name in nets:
        return nets[name]["bits"]
    match = re.fullmatch(r"(.+)\[(\d+)(?::(\d+))?\]", name)
    if not match:
        raise Unsupported(name)
    bits = nets[match[1]]["bits"]
    hi, lo = int(match[2]), int(match[3] or match[2])
    if not 0 <= lo <= hi < len(bits):
        raise Unsupported(name)
    return bits[lo:hi + 1]


def _verify_indexed(nets, path, params, drivers, regs, literals, budget, masks, leaves):
    """Compare symbolic D-pin origins for every enable and address combination.

    Treat control nets as independent at the mux inputs. This checks routing
    even for unreachable selections, without assuming a particular decoder.
    """
    src = _bits(nets, params["data"])
    dst = _bits(nets, path["to"]["signal"])
    address = _bits(nets, params["word_select"])
    index = params["word_index"]
    branch = path.get("scheme") == "mux_select"
    if (not address or not literals or (not branch and len(literals) != 1)
            or params.get("enable_table")):
        raise Unsupported("indexed controls")
    en, active = literals[0]
    if not src or len(src) != len(dst) or type(index) is not int or not 0 <= index < 1 << len(address):
        raise Unsupported("indexed dimensions")
    controls = [en, *address, *(bit for bit, _ in literals[1:])]
    if (len(set(controls)) != len(controls) or not all(isinstance(b, int) for b in controls)
            or set(controls).intersection(src + dst) or len(set(src + dst)) != 2 * len(src)
            or not all(b in regs for b in src + dst)):
        raise Unsupported("aliased controls or non-register word")
    if (len(src) << (1 + len(address))) > budget:
        raise Unsupported("branch budget")

    if branch:
        # Check the inactive levels of asynchronous overrides separately.
        # An unrelated local arm need not recirculate Q. Reject any source
        # influence through that arm or through the control logic.
        pending = list(controls)
        for i, q in enumerate(dst):
            if masks[q] != literals[1:]:
                return dict(dst_index=i, inactive=masks[q], terms=literals[1:])
            op, pins, pos = drivers[regs[q]]
            if op != "$mux" or pins["S"] != [en]:
                return dict(dst_index=i, expected_select=en)
            alternate = pins["A" if active else "B"][pos]
            if alternate in dst:
                return dict(dst_index=i, unexpected_feedback=alternate)
            pending.append(alternate)
        seen = set()
        while pending:
            bit = pending.pop()
            if bit in src:
                return dict(unexpected_source=bit)
            if bit in leaves or bit in seen or not isinstance(bit, int):
                continue
            if bit not in drivers or len(seen) >= budget:
                raise Unsupported("unresolved selector or local arm")
            seen.add(bit)
            _, pins, _ = drivers[bit]
            pending.extend(b for pin, bits in pins.items() if pin != "Y" for b in bits)

    def origin(bit, values):
        seen = set()
        while bit not in regs and bit not in ("0", "1"):
            if bit in seen or bit not in drivers:
                raise Unsupported(bit)
            seen.add(bit)
            op, pins, i = drivers[bit]
            if op not in ("$mux", "$bmux") or any(s not in values for s in pins["S"]):
                raise Unsupported(f"unexpected indexed data path at {bit}")
            if op == "$mux":
                bit = pins["B" if values[pins["S"][0]] else "A"][i]
            else:
                word = sum(values[s] << j for j, s in enumerate(pins["S"]))
                bit = pins["A"][word * len(pins["Y"]) + i]
        return bit

    pairs = sorted(map(tuple, path["structure"]["bits"]))
    if pairs != [(i, i) for i in range(len(src))]:
        return dict(bit_mapping=pairs)
    for word in range(1 << len(address)):
        for level in (0, 1):
            if branch and level != active:
                continue
            values = {b: (word >> j) & 1 for j, b in enumerate(address)}
            values[en] = level
            for i, q in enumerate(dst):
                actual = origin(regs[q], values)
                # Another slot may supply any word except this source.
                if level == active and word != index:
                    if actual not in src:
                        continue
                    expected = "other word"
                else:
                    expected = src[i] if level == active else q
                if actual != expected:
                    return dict(dst_index=i, address=word, enable=level,
                                actual_net=actual, expected_net=expected)
    return None


def verify_capture(module, resets, path, params, budget=4096):
    """Return a local counterexample or None. Raise Unsupported if incomplete."""
    nets = module["netnames"]
    drivers = {}
    regs = {}
    masks = {}
    selected = (set(_bits(nets, path["to"]["signal"]))
                if path.get("scheme") == "mux_select" else set())
    leaves = {b for port in module["ports"].values() if port["direction"] == "input"
              for b in port["bits"]}
    for cell in module["cells"].values():
        pins = cell["connections"]
        for i, bit in enumerate(pins.get("Q", [])):
            leaves.add(bit)
            if cell["type"] in ("$dff", "$adff", "$aldff"):
                regs[bit] = pins["D"][i]
                if bit in selected:
                    masks[bit] = []
                    for pin in ("ALOAD", "ARST"):
                        if pin in pins:
                            high = int(str(cell.get("parameters", {}).get(f"{pin}_POLARITY", "1")), 2)
                            masks[bit].append((pins[pin][0], 1 - high))
                            if pin == "ALOAD" and pins["AD"][i] not in ("0", "1"):
                                raise Unsupported("nonconstant asynchronous data")
        for i, bit in enumerate(pins.get("Y", [])):
            drivers[bit] = cell["type"], pins, i

    def scalar(name):
        bits = _bits(nets, name)
        if len(bits) != 1:
            raise Unsupported(name)
        return bits[0]

    fixed = {scalar(r["port"]): int(r["active_low"]) for r in resets}
    table = params.get("enable_table")
    controls = [scalar(n) for n in table["controls"]] if table else []
    terms = [] if table else [dict(signal=params["enable"], active=params.get("enable_active", "high"))]
    terms.extend(params.get("enable_terms", []))
    literals = [(scalar(t["signal"]), {"high": 1, "low": 0}[t["active"]]) for t in terms]
    if "word_select" in params or "word_index" in params:
        return _verify_indexed(nets, path, params, drivers, regs, literals, budget, masks, leaves)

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
        if op in ("$logic_and", "$logic_or") and len(pins["Y"]) == 1:
            # Verilog reduces each operand to a truth value, even for buses.
            left = any(map(read, pins["A"]))
            right = any(map(read, pins["B"]))
            return int((left and right) if op == "$logic_and" else (left or right))
        if op in ("$not", "$buf") and len(pins["A"]) == len(pins["Y"]):
            return read(pins["A"][i]) ^ int(op == "$not")
        if op in ("$and", "$or", "$xor", "$xnor") and len(pins["A"]) == len(pins["B"]) == len(pins["Y"]):
            a, b = read(pins["A"][i]), read(pins["B"][i])
            return {"$and": a & b, "$or": a | b, "$xor": a ^ b, "$xnor": a ^ b ^ 1}[op]
        if op in ("$eq", "$ne") and len(pins["A"]) == len(pins["B"]):
            same = all(read(a) == read(b) for a, b in zip(pins["A"], pins["B"]))
            return int(same == (op == "$eq"))
        raise Unsupported(op)

    pairs = path["structure"]["bits"]
    if not pairs:
        raise Unsupported("empty binding")
    sources = _bits(nets, params["data"])
    outputs = _bits(nets, path["to"]["signal"])
    for src_index, dst_index in pairs:
        src = sources[src_index]
        q = outputs[dst_index]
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
                if table:
                    row = sum(evaluate(bit, values) << i for i, bit in enumerate(controls))
                    load = (table["value"] >> row) & 1
                expected = evaluate(src if load else q, values)
            except _NeedBit as need:
                pending.extend({**values, need.args[0]: v} for v in (0, 1))
                continue
            if actual != expected:
                return dict(dst_index=dst_index, inputs=values, actual=actual, expected=expected)
    return None
