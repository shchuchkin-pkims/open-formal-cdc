# SPDX-License-Identifier: Apache-2.0
"""Synthetic mux tree, independent of the SPI names and the RTL frontend."""
from copy import deepcopy

import pytest

from open_formal_cdc.binding_guard import binding_errors
from open_formal_cdc.config import Clock, Input
from open_formal_cdc.model import crossing_verdict
from open_formal_cdc.reload_audit import verify_reload
from open_formal_cdc.structural import Graph, analyze, to_config


def circuit():
    module = {"ports": {}, "netnames": {}, "cells": {}}
    wire_id = 2

    def wire(name, width=1, port=False):
        nonlocal wire_id
        word = list(range(wire_id, wire_id + width))
        wire_id += width
        if port:
            module["ports"][name] = dict(bits=word, direction="input")
        module["netnames"][name] = dict(bits=word, hide_name=0)
        return word

    def cell(name, op, out, **pins):
        key = "Q" if op == "dff" else "Y"
        pins[key] = out
        module["cells"][name] = dict(type="$" + op, connections=pins,
            parameters=dict(A_SIGNED=0, B_SIGNED=0, CLK_POLARITY=1),
            port_directions={p: "output" if p == key else "input" for p in pins})
        return out

    a, b, start, left, right = [wire(n, port=True) for n in ("ca", "cb", "begin_i", "x", "y")]
    lo, hi, seed, pos, q = wire("lo", 2), wire("hi", 2), wire("seed", 8), wire("pos", 4), wire("out", 8)
    for name, bits in (("a0", lo), ("a1", hi), ("a2", seed), ("b0", pos)):
        cell(name, "dff", bits, CLK=a if name.startswith("a") else b, D=["0"] * len(bits))
    module["netnames"]["bound"] = dict(bits=lo + hi, hide_name=0)
    move = cell("any", "or", wire("move"), A=left, B=right)
    diff = cell("subtract", "sub", wire("diff", 5), A=lo + hi + ["0"], B=list("10000"))
    eq = cell("compare", "eq", wire("equal"), A=pos + ["0"], B=diff)
    step = cell("step", "add", wire("next", 8), A=q, B=list("00100000"))
    choice = cell("inner", "mux", wire("choice", 8), S=eq, A=step, B=seed)
    hold = cell("middle", "mux", wire("m", 8), S=move, A=q, B=choice)
    rest = cell("dead", "mux", wire("rest", 8), S=start, A=hold, B=["x"] * 8)
    d = cell("outer", "mux", wire("d", 8), S=start, A=rest, B=seed)
    cell("b1", "dff", q, CLK=b, D=d)
    return module


def decode(module, *, on=True, domain="b"):
    g = Graph.from_json({"modules": {"top": module}}, "top")
    inputs = [Input("begin_i", domain), Input("x", "b"), Input("y", "b")]
    return analyze(g, [Clock("a", "ca"), Clock("b", "cb")], inputs, set(), reload_checks=on)


def test_conditional_reload_contract():
    module = circuit()
    assert all(x.scheme != "mux_reload" for x in decode(module, on=False).crossings)
    structure = decode(module)
    paths = {x.src: x for x in structure.crossings if x.scheme == "mux_reload"}
    assert set(paths) == {"seed", "lo", "hi"}
    compare = dict(counter="pos", limit="bound", width=5, offset=1)
    assert paths["seed"].reload == dict(role="data", data="seed", load="begin_i",
                                        advances=["x", "y"], increment=4, compare=compare)
    crossings, checks, _ = to_config(structure, {"a", "b"})
    assert len(checks) == 5
    by = {c.name: c.params for c in checks}
    assert by["en_out__load"] == dict(clock="b", enable="begin_i", data="seed")
    for name in ["x", "y"]:
        enable = dict(clock="b", enable=name, enable_terms=[dict(signal="begin_i", active="low")])
        assert by["en_out__reload_" + name] == dict(data="seed", enable_compare=compare, **enable)
        assert by["en_out__limit_" + name] == dict(data="bound", **enable)
    for x in crossings:
        assert len(x.checks) == (3 if x.src.signal == "seed" else 2)
        statuses = dict.fromkeys(x.checks, "proven")
        assert crossing_verdict(x, statuses, {}, {}, {})[0] == "unresolved"
        statuses[x.checks[0]] = "cex"
        assert crossing_verdict(x, statuses, {}, {}, {}, stability=set(by))[0] == "warning"
        assert crossing_verdict(x, statuses, {}, {}, {}, stability=set())[0] == "unsafe"


@pytest.mark.parametrize("fault", ["sign", "edge", "active_x", "lane", "limit", "clock", "foreign",
                                   "zero_step", "padding", "hold", "counter"])
def test_decline_near_matches(fault):
    m = circuit()
    cells = m["cells"]
    pins = {name: c["connections"] for name, c in cells.items()}
    if fault == "sign":
        cells["subtract"]["parameters"]["A_SIGNED"] = 1
    elif fault == "edge":
        cells["b1"]["parameters"]["CLK_POLARITY"] = 0
    elif fault == "active_x":
        pins["dead"]["A"] = ["x"] * 8
    elif fault == "lane":
        pins["inner"]["B"] = pins["inner"]["B"][::-1]
    elif fault == "limit":
        pins["subtract"]["A"][:2] = pins["subtract"]["A"][1::-1]
    elif fault == "clock":
        pins["a1"]["CLK"] = pins["b1"]["CLK"]
    elif fault == "zero_step":
        pins["step"]["B"] = ["0"] * 8
    elif fault == "padding":
        pins["compare"]["A"][-1] = "1"
    elif fault == "hold":
        pins["middle"]["A"] = pins["step"]["Y"]
    elif fault == "counter":
        pins["b0"]["CLK"] = pins["a2"]["CLK"]
    st = decode(m, domain="a" if fault == "foreign" else "b")
    assert not any(x.scheme == "mux_reload" for x in st.crossings)


def test_independent_reload_audit():
    module = circuit()
    record = dict(clocks=[dict(name="a", port="ca"), dict(name="b", port="cb")], resets=[])
    st = decode(module)
    _, checks, _ = to_config(st, {"a", "b"})
    for x in st.crossings:
        path = {"scheme": x.scheme, "name": x.name, "structure": {"reload": x.reload},
                "from": dict(signal=x.src, clock="a"), "to": dict(signal=x.dst, clock="b")}
        assert verify_reload(module, record, path) is None
        for key in ("offset", "width"):
            wrong = deepcopy(path)
            wrong["structure"]["reload"]["compare"][key] += 1
            assert verify_reload(module, record, wrong)
        broken = deepcopy(module)
        broken["cells"]["inner"]["connections"]["B"] = ["x"] * 8
        assert "dst_index" in verify_reload(broken, record, path)
        broken = deepcopy(module)
        broken["cells"]["any"]["connections"]["B"] = module["ports"]["begin_i"]["bits"]
        assert "unexpected_select" in verify_reload(broken, record, path)
        if x.src == "seed":
            check = next(c for c in checks if c.name == "en_out__reload_x")
            row = dict(template="en_stable", params=deepcopy(check.params), crossings=[x.name])
            assert not binding_errors(path, row)
            row["params"]["enable_terms"][0]["active"] = "high"
            assert "reload_condition" in binding_errors(path, row)
