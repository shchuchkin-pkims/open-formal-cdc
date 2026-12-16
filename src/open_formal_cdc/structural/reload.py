# SPDX-License-Identifier: Apache-2.0
"""Recognize word-wide initial load, conditional reload, increment and hold.

The load/advance controls must be local. A remote limit affects the mux
decision, so its stability is checked independently of the selected arm.
"""
from __future__ import annotations


class _NoMatch(Exception):
    pass


def _require(test):
    if not test:
        raise _NoMatch


def _constant(bits):
    _require(bits and all(b in ("0", "1") for b in bits))
    return int("".join(reversed(bits)), 2)


def _unpadded(bits):
    count = len(bits)
    while count and bits[count - 1] == "0":
        count -= 1
    word = bits[:count]
    _require(word and all(isinstance(b, int) for b in word) and len(set(word)) == count)
    return word


def recognize_reload(analyzer, x, source, destination):
    """Return a complete contract for this source, or leave it unclassified."""
    try:
        return _match(analyzer, x, source, destination)
    except _NoMatch:
        return None


def _match(a, x, source, destination):
    g = a.g

    def name(bits):
        names = [n for n, _ in g.bit_names.get(bits[0], [])
                 if g.netnames[n] == (bits, False) and not n.startswith("$")]
        _require(names)
        return min(names, key=lambda n: (n.count("."), len(n), n))

    def reg(bits, clock):
        _require(bits and all(type(b) is int for b in bits) and len(set(bits)) == len(bits))
        ff = g.drv_cell(bits[0])
        _require(ff and ff.type in ("$dff", "$adff", "$aldff") and ff.conns["Q"] == bits)
        _require(len(ff.conns.get("CLK", [])) == 1)
        _require(int(str(ff.params.get("CLK_POLARITY", 0)), 2) == 1)
        pin = g.driver.get(ff.conns["CLK"][0])
        _require(pin and pin.kind == "port" and a.clock_of_port.get(pin.name) == clock)
        return ff

    def gate(bits, kind):
        _require(bits)
        cell = g.drv_cell(bits[0])
        _require(cell and cell.type == kind and cell.conns["Y"] == bits)
        if kind in ("$eq", "$sub", "$add"):
            _require(all(int(str(cell.params.get(k, 1)), 2) == 0 for k in ("A_SIGNED", "B_SIGNED")))
        pins = cell.conns
        _require(len(pins["A"]) == len(pins["B"]))
        if kind != "$eq":
            _require(len(pins["A"]) == len(bits))
        return pins

    def mux(bits, fixed):
        # slang can leave repeated tests with X on the unreachable arm.
        # Follow such a test only when its actual select bit is already fixed.
        visited = set()
        while True:
            _require(bits and bits[0] not in visited)
            visited.add(bits[0])
            pins = gate(bits, "$mux")
            _require(len(pins["S"]) == 1 and isinstance(pins["S"][0], int))
            select = pins["S"][0]
            if select not in fixed:
                return select, pins["A"], pins["B"]
            bits = pins["B" if fixed[select] else "A"]

    _require(x.dst_clock and x.src_clock and x.src_domain != x.dst_domain)
    q = destination.conns["Q"]
    _require(len(q) >= 2 and reg(q, x.dst_clock) is destination)
    for pin in ("ALOAD", "ARST"):
        if pin in destination.conns:
            control = g.driver.get(destination.conns[pin][0])
            _require(control and control.kind == "port" and control.name in a.reset_ports)
            if pin == "ALOAD":
                _constant(destination.conns["AD"])

    load, rest, initial = mux(destination.conns["D"], {})
    data = reg(initial, x.src_clock)
    advance, hold, update = mux(rest, {load: 0})
    _require(load != advance and hold == q and a._local_branch([load, advance], x.dst_domain))
    select, stepped, reloaded = mux(update, {load: 0, advance: 1})
    _require(reloaded == initial)
    add = gate(stepped, "$add")
    _require(add["A"] == q)
    increment = _constant(add["B"])
    _require(increment > 0)

    enables = [[advance]]
    driver = g.drv_cell(advance)
    if driver and driver.type in ("$or", "$logic_or"):
        pins = gate([advance], driver.type)
        enables = [pins["A"], pins["B"]]
    _require(len({load, select, *[e[0] for e in enables]}) == 2 + len(enables))
    _require(all(isinstance(e[0], int) for e in enables))

    eq = gate([select], "$eq")
    count = _unpadded(eq["A"])
    reg(count, x.dst_clock)
    sub = gate(eq["B"], "$sub")
    limit = _unpadded(sub["A"])
    offset = _constant(sub["B"])
    operands = q + initial + count + limit + [load, select, *(e[0] for e in enables)]
    _require(offset > 0 and len(operands) == len(set(operands)))
    # Only accept concatenations of complete, ordered register words.
    chunks = []
    index = 0
    while index < len(limit):
        ff = g.drv_cell(limit[index])
        _require(ff and ff.is_ff and ff.conns.get("Q"))
        end = index + len(ff.conns["Q"])
        chunks.append(reg(limit[index:end], x.src_clock))
        index = end
    _require(source is data or any(source is ff for ff in chunks))
    role = "data" if source is data else "limit"
    width = len(source.conns["Q"])
    expected = ([(i, i) for i in range(width)] if role == "data" else
                [(i, j) for i in range(width) for j in range(len(q))])
    _require(x.bits == expected)
    return dict(role=role, data=g.ff_signal(data), load=name([load]),
                advances=[name(e) for e in enables], increment=increment,
                compare=dict(counter=name(count), limit=name(limit),
                             width=len(eq["A"]), offset=offset))


def obligations(contract, clock):
    """Yield suffix and en_stable parameters, sharing the limit checks."""
    load = contract["load"]
    compare = contract["compare"]
    base = contract["role"] == "data"
    if base:
        yield "load", dict(clock=clock, data=contract["data"], enable=load)
    for advance in contract["advances"]:
        params = dict(clock=clock, data=contract["data"] if base else compare["limit"],
                      enable=advance, enable_terms=[dict(signal=load, active="low")])
        if base:
            params["enable_compare"] = dict(compare)
        yield ("reload_" if base else "limit_") + advance, params
