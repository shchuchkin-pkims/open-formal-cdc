# SPDX-License-Identifier: Apache-2.0
"""Independent D-pin audit for the exported conditional-reload contract."""
from itertools import product

from .next_state import Unsupported, _bits


def verify_reload(module, record, path, budget=4096):
    """Check the arithmetic primitives and enumerate selector combinations.

    Control nets are independent here. This method does not use the decoder's
    mux traversal, assumption that X arms are dead, or signal-name choices.
    """
    contract = path["structure"]["reload"]
    compare = contract["compare"]
    nets = module["netnames"]
    clocks = {c["name"]: module["ports"][c["port"]]["bits"] for c in record["clocks"]}
    src_clk, dst_clk = clocks[path["from"]["clock"]], clocks[path["to"]["clock"]]
    dst = _bits(nets, path["to"]["signal"])
    src = _bits(nets, path["from"]["signal"])
    data = _bits(nets, contract["data"])
    length = _bits(nets, compare["limit"])
    count = _bits(nets, compare["counter"])
    width = compare["width"]
    if (type(width) is not int or not max(len(count), len(length)) <= width <= budget
            or len(dst) < 2 or len(dst) != len(data) or not count or not length
            or not 1 <= len(contract["advances"]) <= 2):
        raise Unsupported("reload dimensions")
    controls = []
    for name in [contract["load"], *contract["advances"]]:
        bits = _bits(nets, name)
        if len(bits) != 1:
            raise Unsupported("non-scalar load or advance")
        controls.extend(bits)
    all_bits = dst + data + length + count + controls
    if len(set(all_bits)) != len(all_bits) or not all(type(b) is int for b in all_bits):
        raise Unsupported("aliased reload operands")
    if len(dst) << (len(controls) + 1) > budget:
        raise Unsupported("reload branch budget")

    drivers, flops = {}, {}
    for cell in module["cells"].values():
        pins = cell["connections"]
        for i, bit in enumerate(pins.get("Y", [])):
            drivers[bit] = (cell, i)
        if cell["type"] in ("$dff", "$adff", "$aldff"):
            for b in pins["Q"]:
                flops[b] = cell

    for word, clk in ((dst, dst_clk), (count, dst_clk), (data, src_clk), (length, src_clk)):
        for i, bit in enumerate(word):
            ff = flops.get(bit)
            if not ff or ff["connections"]["CLK"] != clk or int(str(ff["parameters"]["CLK_POLARITY"]), 2) != 1:
                return dict(wrong_register=bit)
            q = ff["connections"]["Q"]
            if word != length and word != q:
                return dict(wrong_order=bit)
            if word == length:
                start = i - q.index(bit)
                if start < 0 or length[start:start+len(q)] != q:
                    return dict(wrong_slice=bit)
    if contract["role"] == "data":
        valid = src == data
    else:
        valid = (contract["role"] == "limit" and src and src == flops[src[0]]["connections"]["Q"]
                 and all(b in length for b in src))
    if not valid:
        return dict(wrong_source=src)

    target = flops[dst[0]]
    pins = target["connections"]
    if len(pins["D"]) != len(dst):
        return dict(wrong_width=len(pins["D"]))
    for pin in ("ALOAD", "ARST"):
        if pin not in pins:
            continue
        active = int(str(target["parameters"][pin + "_POLARITY"]), 2)
        if not any(module["ports"][r["port"]]["bits"] == pins[pin] and active != r["active_low"]
                   for r in record["resets"]):
            return dict(unknown_reset=pins[pin])
        if pin == "ALOAD" and set(pins["AD"]) - {"0", "1"}:
            raise Unsupported("asynchronous data")

    def constant(value, size):
        if type(value) is not int or not 0 < value < 1 << size:
            raise Unsupported("invalid unsigned constant")
        return list(f"{value:0{size}b}"[::-1])

    def arithmetic(op, left, right):
        matches = []
        for cell in module["cells"].values():
            ports = cell["connections"]
            if (cell["type"] == op and ports["A"] == left and ports["B"] == right
                    and all(int(str(cell["parameters"][k]), 2) == 0 for k in ("A_SIGNED", "B_SIGNED"))):
                matches.append(ports["Y"])
        return matches

    sums = arithmetic("$add", dst, constant(contract["increment"], len(dst)))
    subs = arithmetic("$sub", length + ["0"] * (width-len(length)), constant(compare["offset"], width))
    equal = {y[0] for diff in subs if len(diff) == width
             for y in arithmetic("$eq", count + ["0"] * (width-len(count)), diff) if len(y) == 1}
    if not equal or not sums:
        return dict(arithmetic="missing unsigned sum or limit comparison")

    # Treat each matching arithmetic output as a named symbolic value. Only
    # the matching adder lane, held Q lane or source lane may reach D.
    for values in product((0, 1), repeat=len(controls) + 1):
        flags = dict(zip(controls, values))
        flags.update(dict.fromkeys(equal, values[-1]))
        moving = any(values[1:-1])
        load = values[0] or (moving and values[-1])
        for i, bit in enumerate(pins["D"]):
            origins = {data[i]} if load else ({y[i] for y in sums if len(y) == len(dst)} if moving else {dst[i]})
            seen = set()
            while bit in drivers and bit not in seen:
                seen.add(bit)
                cell, lane = drivers[bit]
                if cell["type"] != "$mux":
                    break
                mux = cell["connections"]
                selector = mux["S"][0]
                if selector in flags:
                    high = flags[selector]
                else:
                    gate, _ = drivers[selector]
                    p = gate["connections"]
                    if (gate["type"] not in ("$or", "$logic_or") or len(p["Y"]) != 1
                            or sorted(p["A"] + p["B"]) != sorted(controls[1:])):
                        return dict(unexpected_select=selector)
                    high = moving
                bit = mux["B" if high else "A"][lane]
            if bit not in origins:
                return dict(dst_index=i, controls=values, expected=sorted(origins), actual=bit)
    return None
