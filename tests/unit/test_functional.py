# SPDX-License-Identifier: Apache-2.0
"""Exercise a non-symmetric enable to catch reversed LUT address order."""
import pytest

from open_formal_cdc.config import Clock, Input
from open_formal_cdc.next_state import verify_capture
from open_formal_cdc.structural import Graph, analyze, to_config
from open_formal_cdc.templates import TemplateError, get


def fixture():
    cells = {}

    def gate(kind, **pins):
        cells[str(len(cells))] = {
            "type": "$" + kind, "connections": pins,
            "port_directions": {k: "output" if k in ("Y", "Q") else "input" for k in pins}}

    gate("dff", CLK=[1], D=[10, 11], Q=[10, 11])
    gate("dff", CLK=[2], D=[50, 51], Q=[20, 21])
    gate("not", A=[4], Y=[5])
    gate("and", A=[3], B=[5], Y=[6])
    gate("not", A=[6], Y=[7])
    gate("and", A=[6, 6], B=[10, 11], Y=[30, 31])
    gate("and", A=[7, 7], B=[20, 21], Y=[40, 41])
    gate("or", A=[30, 31], B=[40, 41], Y=[50, 51])
    ports = {n: {"bits": [i], "direction": "input"} for i, n in enumerate(["a", "b", "u", "v"], 1)}
    return {"ports": ports, "cells": cells, "netnames": {
        **ports, "word": {"bits": [10, 11]}, "received": {"bits": [20, 21]}}}


def analyze_fixture(module, enabled=True):
    graph = Graph.from_json({"modules": {"top": module}}, "top")
    st = analyze(graph, [Clock("a", "a"), Clock("b", "b")],
                 [Input("u", "b"), Input("v", "b")], set(), functional_capture=enabled)
    return st.crossings[0], to_config(st, {"a", "b"})[1]


class Context:
    def signal(self, name):
        return name, 2 if name == "word" else 1

    def clock(self, name):
        return name

    def act(self, name):
        return "act"


def test_exact_extraction_and_independent_check():
    m = fixture()
    assert not analyze_fixture(m, False)[1]
    x, checks = analyze_fixture(m)
    assert x.enable_table == {"controls": ["u", "v"], "value": 2}
    params = checks[0].params
    path = {"structure": {"bits": x.bits}, "to": {"signal": x.dst}}
    assert verify_capture(m, [], path, params) is None
    code = get("en_stable")("x", params, Context()).verilog
    assert "4'h2 >> {v, u}" in code and ".W(2)" in code
    params["enable_table"]["value"] = 4
    assert verify_capture(m, [], path, params) is not None


@pytest.mark.parametrize("index,port,replacement", [
    ("5", "A", [6, 7]), ("5", "B", [11, 10]), ("6", "A", [7, "0"]),
    ("7", "B", [40, "x"]), ("6", "B", [20, 11]), ("2", "A", [4, 3])])
def test_no_word_claim_for_invalid_or_unsupported_cones(index, port, replacement):
    m = fixture()
    m["cells"][index]["connections"][port] = replacement
    assert not analyze_fixture(m)[1]


@pytest.mark.parametrize("table", [{"controls": ["u", "u"], "value": 2},
                                    {"controls": ["u"], "value": 3},
                                    {"controls": [], "value": 1}])
def test_bad_table_rejected(table):
    with pytest.raises(TemplateError):
        get("en_stable")("x", dict(data="word", enable_table=table), Context())


@pytest.mark.parametrize("op,left,right,truth", [
    ("$eq", [3, 4], ["1", "0"], 2),
    ("$ne", [3, 4], ["1", "0"], 13),
    ("$logic_or", [3, "0"], [4], 14),
    ("$logic_and", [3], [4, "0"], 8),
    ("$logic_not", [3, 4], [], 1),
])
def test_boolean_operands_match_independent_decoder(op, left, right, truth):
    module = fixture()
    gate = module["cells"]["3"]
    gate["type"] = op
    gate["connections"] = {"A": left, "Y": [6]}
    if right:
        gate["connections"]["B"] = right
    else:
        del gate["port_directions"]["B"]
    x, checks = analyze_fixture(module)
    assert x.enable_table == {"controls": ["u", "v"], "value": truth}
    path = {"structure": {"bits": x.bits}, "to": {"signal": x.dst}}
    assert verify_capture(module, [], path, checks[0].params) is None


def test_unequal_width_comparison_does_not_invent_extension():
    module = fixture()
    gate = module["cells"]["3"]
    gate["type"] = "$eq"
    gate["connections"].update(A=[3, 4], B=["1"])
    assert not analyze_fixture(module)[1]


@pytest.mark.parametrize("fixed,active_low,accepted", [
    ({}, True, False), ({"reset": ("a", 1)}, True, False),
    ({"reset": ("b", 1)}, True, True), ({"reset": ("b", 0)}, False, True),
    ({"reset": ("b", 0)}, True, False)])
def test_only_declared_initial_destination_reset_is_constant(fixed, active_low, accepted):
    m = fixture()
    m["ports"]["reset"] = m["netnames"]["reset"] = dict(bits=[81], direction="input")
    m["cells"]["1"]["connections"]["D"] = [82, 83]
    a, b = ["0", "0"], [50, 51]
    if not active_low:
        a, b = b, a
    m["cells"]["8"] = dict(type="$mux", connections=dict(A=a, B=b, S=[81], Y=[82, 83]),
                           port_directions=dict(A="input", B="input", S="input", Y="output"))
    graph = Graph.from_json({"modules": {"top": m}}, "top")
    st = analyze(graph, [Clock("a", "a"), Clock("b", "b")],
                 [Input("u", "b"), Input("v", "b")], {"reset"},
                 initial_resets=fixed, functional_capture=True)
    x, = st.crossings
    assert bool(x.enable_table) == accepted
    if accepted:
        _, checks, _ = to_config(st, {"a", "b"})
        path = {"structure": {"bits": x.bits}, "to": {"signal": x.dst}}
        resets = [dict(port="reset", active_low=active_low)]
        assert verify_capture(m, resets, path, checks[0].params) is None
