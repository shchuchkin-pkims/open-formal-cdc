# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
from open_formal_cdc.focus import data_source_cuts, en_stable_cuts, gray_cuts, propose_cuts
from open_formal_cdc.structural import Graph


def graph():
    cells = {
        "$driver$data_q": {
            "type": "$dff", "parameters": {},
            "connections": {"CLK": [2], "D": [4], "Q": [6]},
            "port_directions": {"CLK": "input", "D": "input", "Q": "output"},
        },
        "$driver$dst_data_q": {
            "type": "$dff", "parameters": {},
            "connections": {"CLK": [3], "D": [6], "Q": [7]},
            "port_directions": {"CLK": "input", "D": "input", "Q": "output"},
        },
        "$and$cap": {
            "type": "$and", "parameters": {},
            "connections": {"A": [6], "B": [7], "Y": [8]},
            "port_directions": {"A": "input", "B": "input", "Y": "output"},
        },
    }
    data = {"modules": {"top": {
        "ports": {"clk_a": {"direction": "input", "bits": [2]},
                  "clk_b": {"direction": "input", "bits": [3]},
                  "data_in": {"direction": "input", "bits": [4]}},
        "cells": cells,
        "netnames": {"data_q": {"bits": [6]}, "dst_data_q": {"bits": [7]}, "cap": {"bits": [8]}},
    }}}
    return Graph.from_json(data, "top")


def test_enable_boundary_is_proposed():
    assert en_stable_cuts(graph(), {"data": "data_q", "enable": "cap"}) == ["dst_data_q"]


def test_direct_enable_has_no_boundary():
    assert en_stable_cuts(graph(), {"data": "data_q", "enable": "dst_data_q"}) == []


def test_gray_next_state_boundary():
    params = {"signal": "dst_data_q"}
    assert gray_cuts(graph(), params) == ["data_q"]
    assert propose_cuts(graph(), "gray", params) == ["data_q"]


def test_data_source_focus_cuts_auxiliary_counter():
    g = graph()
    g.cells["$driver$counter"] = type(g.cells["$driver$data_q"])(
        "$driver$counter", "$dff", {}, {"CLK": [2], "D": [9], "Q": [9]},
        {"CLK": "input", "D": "input", "Q": "output"})
    g.cells["$add"] = type(g.cells["$and$cap"])(
        "$add", "$add", {}, {"A": [4], "B": [9], "Y": [10]},
        {"A": "input", "B": "input", "Y": "output"})
    g.cells["$driver$data_q"].conns["D"] = [10]
    g.driver[9] = type(g.driver[4])("cell", "$driver$counter", "Q", 0)
    g.driver[10] = type(g.driver[4])("cell", "$add", "Y", 0)
    g.bit_names[9] = [("counter", 0)]
    g.netnames["counter"] = ([9], False)
    params = {"data": "data_q", "enable": "cap", "focus": "data_source"}
    assert data_source_cuts(g, params) == ["counter", "dst_data_q"]
    assert propose_cuts(g, "en_stable", params) == ["counter", "dst_data_q"]
    assert en_stable_cuts(g, params) == ["dst_data_q"]
