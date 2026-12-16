# SPDX-License-Identifier: Apache-2.0
"""Exact common load guard for small, bitwise register cones."""
from functools import lru_cache, reduce
from operator import or_


class Unsupported(ValueError):
    """Insufficient information to decide a local two-state identity."""


class Refuted(ValueError):
    """The load/hold identity is false on the independent inputs."""


def common_guard(analyzer, src, dst, limit=8):
    """Return the enable truth table in little-endian control order.

    Each bit cone may use only its own S and Q and destination controls.
    Consequently four cofactors per bit suffice even for wide data.
    """
    graph = analyzer.g
    s, q = src.conns["Q"], dst.conns["Q"]
    if (dst.type not in ("$dff", "$aldff", "$adff") or len(s) != len(q)
            or not s or len(set(s + q)) != 2 * len(s)):
        raise Unsupported("not a one-to-one register word")
    domain = analyzer.domain(dst)
    controls = set()
    data = set(s + q)
    seen = set()

    nodes = []

    @lru_cache(None)
    def expr(bit, index):
        # Index nodes so reconvergent DAGs never require hashing expanded trees.
        node = decode(bit, index)
        nodes.append(node)
        return len(nodes) - 1

    def decode(bit, index):
        if bit in ("0", "1"):
            return ("const", int(bit))
        if bit == s[index]:
            return ("s",)
        if bit == q[index]:
            return ("q",)
        if bit in data:
            raise Unsupported("cross-bit dependency")
        if not isinstance(bit, int) or bit not in graph.driver or bit in seen or len(seen) >= 48:
            raise Unsupported("unknown, undriven or cyclic logic")
        cell = graph.drv_cell(bit)
        if cell is None or cell.is_ff:
            if cell is None:
                port = graph.driver[bit].name
                if port in analyzer.reset_ports:
                    # Do not guess polarity or assume a free reset is inactive.
                    reset = analyzer.initial_resets.get(port)
                    if reset and reset[0] == analyzer.ff_clock.get(dst.name):
                        return ("const", reset[1])
                    raise Unsupported("unconstrained reset in data cone")
                local = analyzer.input_domain.get(port) == domain
            else:
                local = analyzer.domain(cell) == domain
            if not local or graph.bit_name(bit).startswith("<bit "):
                raise Unsupported("control outside destination domain")
            controls.add(bit)
            if len(controls) > limit:
                raise Unsupported("control budget")
            return ("input", bit)
        op, pins = cell.type, cell.conns
        i = graph.driver[bit].index
        if op in ("$eq", "$ne", "$logic_not", "$logic_and", "$logic_or"):
            left, right = pins["A"], pins.get("B", [])
            if (len(pins["Y"]) != 1 or not left or (op != "$logic_not" and not right)
                    or (op in ("$eq", "$ne") and len(left) != len(right))):
                raise Unsupported("unsupported Boolean operand widths")
            seen.add(bit)
            children = tuple(expr(b, index) for b in left + right)
            seen.remove(bit)
            return (op, len(left), *children)
        if op not in ("$and", "$or", "$xor", "$xnor", "$not", "$buf", "$mux"):
            raise Unsupported(op)
        ports = ("A",) if op in ("$buf", "$not") else ("A", "B")
        if any(len(pins[p]) != len(pins["Y"]) for p in ports):
            raise Unsupported("implicit width conversion")
        args = [pins[p][i] for p in ports]
        if op == "$mux":
            args.append(pins["S"][0])
        seen.add(bit)
        tree = (op, *(expr(b, index) for b in args))
        seen.remove(bit)
        return tree

    cones = [expr(d, i) for i, d in enumerate(dst.conns["D"])]
    bits = sorted(controls)
    rows = 1 << len(bits)
    mask = (1 << rows) - 1
    columns = {bit: sum(1 << j for j in range(rows) if (j >> i) & 1)
               for i, bit in enumerate(bits)}

    @lru_cache(None)
    def evaluate(tree, source, state):
        op, *args = nodes[tree]
        if op == "s":
            return source
        if op == "q":
            return state
        if op == "input":
            return columns[args[0]]
        if op == "const":
            return mask * args[0]
        if op in ("$eq", "$ne", "$logic_not", "$logic_and", "$logic_or"):
            width = args[0]
            values = [evaluate(child, source, state) for child in args[1:]]
            left, right = values[:width], values[width:]
            if op in ("$eq", "$ne"):
                different = reduce(or_, (x ^ y for x, y in zip(left, right, strict=True)))
                return different if op == "$ne" else mask ^ different
            # OR-reduce each vector separately for every truth-table row.
            a = reduce(or_, left)
            if op == "$logic_not":
                return mask ^ a
            b = reduce(or_, right)
            return a & b if op == "$logic_and" else a | b
        a, *rest = [evaluate(arg, source, state) for arg in args]
        if op == "$buf":
            return a
        if op == "$not":
            return mask ^ a
        b = rest[0]
        if op == "$mux":
            return (rest[1] & b) | (~rest[1] & a)
        if op == "$and":
            return a & b
        if op == "$or":
            return a | b
        return a ^ b ^ (mask if op == "$xnor" else 0)

    candidate = evaluate(cones[0], mask, 0)
    for i, tree in enumerate(cones):
        for source, state in ((0, 0), (mask, 0), (0, mask), (mask, mask)):
            expected = (source & candidate) | (state & ~candidate)
            diff = expected ^ evaluate(tree, source, state)
            if diff:
                row = (diff & -diff).bit_length() - 1
                raise Refuted(f"bit {i}, S={int(bool(source))}, Q={int(bool(state))}, row={row}")
    if candidate in (0, mask):
        raise Unsupported("constant predicate")
    # Erase irrelevant controls before exporting the dependency set.
    for i in reversed(range(len(bits))):
        step = 1 << i
        if all(((candidate >> row) & 1) == ((candidate >> (row | step)) & 1)
               for row in range(rows) if not row & step):
            bits.pop(i)
            candidate = sum(((candidate >> row) & 1) << j for j, row in
                            enumerate(r for r in range(rows) if not r & step))
            rows //= 2
    names = [graph.bit_name(b) for b in bits]
    if len(set(names)) != len(names):
        raise Unsupported("aliased control names")
    return {"controls": names, "value": candidate}
