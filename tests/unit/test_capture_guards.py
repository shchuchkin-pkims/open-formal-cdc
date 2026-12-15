# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Capture guards for nested recirculating multiplexers."""

from open_formal_cdc.config import Clock
from open_formal_cdc.structural import Graph, analyze, to_config

CLOCKS = [Clock("a", "clk_a"), Clock("b", "clk_b")]


def _dff(clock, data, q):
    return {"type": "$dff", "parameters": {},
            "connections": {"CLK": [clock], "D": data, "Q": q},
            "port_directions": {"CLK": "input", "D": "input", "Q": "output"}}


def _mux(a, b, select, y):
    return {"type": "$mux", "parameters": {},
            "connections": {"A": a, "B": b, "S": select, "Y": y},
            "port_directions": {"A": "input", "B": "input", "S": "input", "Y": "output"}}


def _eq(a, b, y):
    return {"type": "$eq", "parameters": {},
            "connections": {"A": a, "B": b, "Y": [y]},
            "port_directions": {"A": "input", "B": "input", "Y": "output"}}


def _logic_not(a, y):
    return {"type": "$logic_not", "parameters": {},
            "connections": {"A": [a], "Y": [y]},
            "port_directions": {"A": "input", "Y": "output"}}


def _capture_graph(inner="inner", inner_active="high"):
    per_bit = isinstance(inner, list)
    width = len(inner) if per_bit else 1
    src = list(range(10, 10 + width))
    dst = list(range(40, 40 + width))
    inner_y = list(range(50, 50 + width))
    outer_y = list(range(60, 60 + width))
    inner_names = inner if per_bit else ([inner] if inner is not None else [])
    inner_bits = {name: 30 + i for i, name in enumerate(inner_names)}
    controls = {"outer": 20, **inner_bits}

    netnames = {"src_q": {"bits": src}, "dst_q": {"bits": dst},
                "capture_d": {"bits": outer_y}}
    netnames.update({name: {"bits": [bit]} for name, bit in controls.items()})
    cells = {
        "$driver$src_q": _dff(1, src, src),
        "$driver$dst_q": _dff(2, outer_y, dst),
        **{f"$driver${name}": _dff(2, [bit], [bit]) for name, bit in controls.items()},
    }

    data = src
    if inner is not None:
        for i, name in enumerate(inner_names):
            a, b = (dst[i], src[i]) if inner_active == "high" else (src[i], dst[i])
            cells[f"inner_mux_{i}"] = _mux([a], [b], [inner_bits[name]], [inner_y[i]])
        data = inner_y
    cells["outer_mux"] = _mux(dst, data, [20], outer_y)

    return {"modules": {"top": {
        "ports": {"clk_a": {"direction": "input", "bits": [1]},
                  "clk_b": {"direction": "input", "bits": [2]}},
        "netnames": netnames, "cells": cells}}}


def _analyze(**kwargs):
    graph = Graph.from_json(_capture_graph(**kwargs), "top")
    structure = analyze(graph, CLOCKS, [], set())
    (crossing,) = structure.crossings
    return structure, crossing


def _en_stable(structure):
    _, checks, _ = to_config(structure, {"a", "b"})
    (check,) = [check for check in checks if check.template == "en_stable"]
    return check


def test_nested_capture_guard_is_exported():
    structure, crossing = _analyze()
    assert crossing.scheme == "mux_enable"
    assert crossing.enable == "outer" and crossing.enable_active == "high"
    assert crossing.enable_terms == [{"signal": "inner", "active": "high"}]
    assert _en_stable(structure).params == {
        "data": "src_q", "enable": "outer", "clock": "b", "enable_active": "high",
        "enable_terms": [{"signal": "inner", "active": "high"}],
    }


def test_nested_capture_guard_active_low():
    structure, crossing = _analyze(inner_active="low")
    assert crossing.enable == "outer" and crossing.enable_active == "high"
    assert crossing.enable_terms == [{"signal": "inner", "active": "low"}]
    assert _en_stable(structure).params["enable_terms"] == [
        {"signal": "inner", "active": "low"}
    ]


def test_single_mux_has_no_enable_terms():
    structure, crossing = _analyze(inner=None)
    assert crossing.scheme == "mux_enable"
    assert crossing.enable == "outer" and crossing.enable_active == "high"
    assert "enable_terms" not in _en_stable(structure).params


def test_different_nested_guards_on_bus_bits_do_not_make_bus_check():
    structure, crossing = _analyze(inner=["inner0", "inner1"])
    assert crossing.bits == [(0, 0), (1, 1)]
    # Structural candidate retained for reporting, but no positive verdict is allowed.
    assert crossing.enable is None
    paths, checks, _ = to_config(structure, {"a", "b"})
    assert paths[0].structural_warning
    assert all(check.template != "en_stable" for check in checks)


def _graph_with_repeated_eq(constant):
    graph = _capture_graph()
    top = graph["modules"]["top"]
    top["netnames"]["outer_eq"] = {"bits": [70]}
    top["cells"]["outer_eq"] = _eq([20], [constant], 70)
    top["cells"]["repeated_eq"] = _eq([20], [constant], 71)
    top["cells"]["repeated_mux"] = _mux(["x"], [50], [71], [51])
    top["cells"]["outer_mux"]["connections"]["S"] = [70]
    top["cells"]["outer_mux"]["connections"]["B"] = [51]
    return graph


def test_repeated_eq_skips_x_on_unreachable_arm_and_keeps_inner_guard():
    graph = _graph_with_repeated_eq("1")
    structure = analyze(Graph.from_json(graph, "top"), CLOCKS, [], set())
    (crossing,) = structure.crossings

    assert crossing.enable == "outer_eq" and crossing.enable_active == "high"
    assert crossing.enable_terms == [{"signal": "inner", "active": "high"}]
    assert _en_stable(structure).params == {
        "data": "src_q", "enable": "outer_eq", "clock": "b", "enable_active": "high",
        "enable_terms": [{"signal": "inner", "active": "high"}],
    }


def test_different_eq_does_not_skip_x_or_make_en_stable():
    graph = _graph_with_repeated_eq("1")
    graph["modules"]["top"]["cells"]["repeated_eq"]["connections"]["B"] = ["0"]
    structure = analyze(Graph.from_json(graph, "top"), CLOCKS, [], set())
    (crossing,) = structure.crossings
    _, checks, _ = to_config(structure, {"a", "b"})

    assert crossing.enable_terms == []
    assert all(check.template != "en_stable" for check in checks)


def test_nested_capture_guard_with_inverted_outer_enable():
    graph = _capture_graph()
    top = graph["modules"]["top"]
    top["netnames"]["outer_n"] = {"bits": [70]}
    top["cells"]["outer_not"] = _logic_not(20, 70)
    top["cells"]["outer_mux"] = _mux([50], [40], [70], [60])
    structure = analyze(Graph.from_json(graph, "top"), CLOCKS, [], set())
    (crossing,) = structure.crossings

    assert crossing.enable == "outer_n" and crossing.enable_active == "low"
    assert crossing.enable_terms == [{"signal": "inner", "active": "high"}]
    assert _en_stable(structure).params == {
        "data": "src_q", "enable": "outer_n", "clock": "b", "enable_active": "low",
        "enable_terms": [{"signal": "inner", "active": "high"}],
    }


def test_inner_mux_with_two_sources_and_no_feedback_has_no_en_stable():
    graph = _capture_graph()
    top = graph["modules"]["top"]
    top["netnames"]["src2_q"] = {"bits": [11]}
    top["cells"]["$driver$src2_q"] = _dff(1, [11], [11])
    top["cells"]["inner_mux_0"] = _mux([10], [11], [30], [50])
    structure = analyze(Graph.from_json(graph, "top"), CLOCKS, [], set())
    _, checks, _ = to_config(structure, {"a", "b"})

    assert {crossing.src for crossing in structure.crossings} == {"src_q", "src2_q"}
    assert all(crossing.enable is None for crossing in structure.crossings)
    assert all(check.template != "en_stable" for check in checks)


def test_third_nested_capture_guard_is_exported():
    graph = _capture_graph()
    top = graph["modules"]["top"]
    top["netnames"]["third"] = {"bits": [31]}
    top["cells"]["$driver$third"] = _dff(2, [31], [31])
    top["cells"]["third_mux"] = _mux([40], [10], [31], [51])
    top["cells"]["inner_mux_0"]["connections"]["B"] = [51]
    structure = analyze(Graph.from_json(graph, "top"), CLOCKS, [], set())
    (crossing,) = structure.crossings

    expected_terms = [
        {"signal": "inner", "active": "high"},
        {"signal": "third", "active": "high"},
    ]
    assert crossing.enable == "outer" and crossing.enable_active == "high"
    assert crossing.enable_terms == expected_terms
    assert _en_stable(structure).params["enable_terms"] == expected_terms


def test_exhaustive_load_or_hold_chains():
    """Check the extracted guard against mux truth tables, not just signal names."""
    from itertools import product

    comparisons = 0
    for depth in range(1, 7):
        vectors = list(product((0, 1), repeat=depth))
        for polarities in vectors:
            design = _capture_graph(inner=None)
            top = design["modules"]["top"]
            cells = top["cells"]
            del cells["outer_mux"]
            data = 10
            for i, high in enumerate(polarities):
                signal = f"sel_{i}"
                select = 100 + i
                cells[signal] = _dff(2, [select], [select])
                top["netnames"][signal] = {"bits": [select]}
                output = 60 if i == depth - 1 else 200 + i
                a, b = (40, data) if high else (data, 40)
                cells[f"mux_{i}"] = _mux([a], [b], [select], [output])
                data = output
            design_graph = Graph.from_json(design, "top")
            params = _en_stable(analyze(design_graph, CLOCKS, [], set())).params
            terms = [(params["enable"], params["enable_active"])]
            terms.extend((t["signal"], t["active"]) for t in params.get("enable_terms", []))
            assert len(terms) == depth
            for controls in vectors:
                signals = {f"sel_{i}": value for i, value in enumerate(controls)}
                load = all(signals[name] == (active == "high") for name, active in terms)
                for src, q in product((0, 1), repeat=2):
                    values = {10: src, 40: q}
                    for i, v in enumerate(controls):
                        ports = cells[f"mux_{i}"]["connections"]
                        values[ports["Y"][0]] = values[ports["B" if v else "A"][0]]
                    assert values[60] == (src if load else q)
                    comparisons += 1
    assert comparisons == 21840


def test_synchronous_reset_before_hold_gate():
    for low in (False, True):
        design = _capture_graph(inner=None)
        top = design["modules"]["top"]
        top["ports"]["rst"] = {"direction": "input", "bits": [77]}
        top["netnames"]["rst"] = {"bits": [77]}
        top["cells"]["outer_mux"]["connections"]["Y"] = [61]
        arms = (["0"], [61]) if low else ([61], ["1"])
        top["cells"]["reset_mux"] = _mux(*arms, [77], [60])
        structure = analyze(Graph.from_json(design, "top"), CLOCKS, [], {"rst"})
        params = _en_stable(structure).params
        assert params["enable"] == "outer"
        assert params["enable_terms"] == [{"signal": "rst", "active": "high" if low else "low"}]


def test_en_stable_emits_both_polarities_and_rejects_vector_conditions():
    from open_formal_cdc.templates import TemplateError
    from open_formal_cdc.templates.en_stable import build
    import pytest

    class Context:
        def signal(self, name):
            return name, 4 if name in ("data", "vector") else 1

        def clock(self, name):
            return name

        def act(self, name):
            return "active"

    params = dict(data="data", clock="clk", enable="outer_n", enable_active="low",
                  enable_terms=[dict(signal="middle", active="high"), dict(signal="inner_n", active="low")])
    instance = build("probe", params, Context())
    assert "#(.W(4))" in instance.verilog
    assert ".en(((~outer_n && middle) && ~inner_n))" in instance.verilog
    for term in [dict(signal="vector", active="high"), dict(signal="inner", active="invalid")]:
        with pytest.raises(TemplateError):
            build("probe", dict(params, enable_terms=[term]), Context())
