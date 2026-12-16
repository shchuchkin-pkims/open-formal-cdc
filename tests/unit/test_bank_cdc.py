# SPDX-License-Identifier: Apache-2.0
"""Structural controls for separate synchronizers and indexed reads."""
from dataclasses import replace

import pytest

from open_formal_cdc.config import Clock, Input
from open_formal_cdc.next_state import verify_capture
from open_formal_cdc.structural import Graph, StructCrossing, analyze, to_config
from open_formal_cdc.structural.analysis import _scalar_bus_members
from open_formal_cdc.templates import TemplateError, en_stable


def test_only_complete_unambiguous_banks():
    paths = [StructCrossing(f"p{i}", "u", "a", f"d{i}", "b", "a", "b", bits=[(i, 0)],
                            src_width=3, scheme="user_cell", src_kind="ff", logic="direct",
                            stage_cell=f"ff{i}", second_stage_cell=f"ff{i}", d_width=1)
             for i in range(3)]
    assert _scalar_bus_members(paths) == {"p0", "p1", "p2"}
    assert not _scalar_bus_members(paths[:-1])
    for change in (dict(bits=[(1, 0)]), dict(dst_clock="z"), dict(dst_reset="other"),
                   dict(second_stage_cell=None), dict(logic="combo"),
                   dict(stage_cell="ff0", second_stage_cell="ff0")):
        assert not _scalar_bus_members(paths[:2] + [replace(paths[2], **change)])


def test_indexed_capture_requires_unique_complete_words_and_local_selector():
    cells = {}
    names = {}

    def cell(name, kind, output, **conns):
        cells[name] = {"type": kind, "connections": conns,
                       "port_directions": {k: "output" if k == output else "input" for k in conns}}
        names[name] = {"bits": conns[output]}

    cell("left", "$dff", "Q", CLK=[1], D=["0", "0"], Q=[4, 5])
    cell("right", "$dff", "Q", CLK=[1], D=["0", "0"], Q=[6, 7])
    cell("addr", "$dff", "Q", CLK=[2], D=["0"], Q=[8])
    cell("words", "$bmux", "Y", A=[4, 5, 6, 7], S=[8], Y=[9, 10])
    cell("capture", "$mux", "Y", A=[13, 14], B=[9, 10], S=[3], Y=[11, 12])
    cell("data", "$dff", "Q", CLK=[2], D=[11, 12], Q=[13, 14])
    ports = {n: {"direction": "input", "bits": [i]} for i, n in enumerate(["a", "b", "en"], 1)}

    def proposals(expected=None):
        g = Graph.from_json({"modules": {"m": {"cells": cells, "netnames": names, "ports": ports}}}, "m")
        st = analyze(g, [Clock("a", "a"), Clock("b", "b")], [Input("en", "b")], set())
        if expected is not None:
            assert {x.src: x.bits for x in st.crossings if x.dst == "data"} == expected
        return {c.params["data"]: c.params for c in to_config(st, {"a", "b"})[1] if c.template == "en_stable"}

    p = proposals({"left": [(0, 0), (1, 1)], "right": [(0, 0), (1, 1)]})
    assert p["left"]["word_select"] == "addr"
    assert (p["left"]["word_index"], p["right"]["word_index"]) == (0, 1)
    cells["words"]["connections"]["A"] = [4, 5, 7, 6]
    swapped = proposals({"left": [(0, 0), (1, 1)], "right": [(0, 1), (1, 0)]})
    assert "word_select" not in swapped["right"]
    cells["words"]["connections"]["A"] = [4, 5, 4, 5]
    assert "word_select" not in proposals()["left"]
    cells["words"]["connections"]["A"] = [4, 5, 6, 7]
    cells["addr"]["connections"]["CLK"] = [1]
    assert "word_select" not in proposals()["left"]


@pytest.mark.parametrize("index", [2, -1, 0.5, True])
def test_selector_bounds(index):
    class Ctx:
        def signal(self, name):
            return name, 1
    with pytest.raises(TemplateError, match="word_index"):
        en_stable.build("x", dict(data="s", enable="en", word_select="addr", word_index=index), Ctx())


@pytest.mark.parametrize("active", ["low", "high"])
def test_indexed_input_distinct_from_feedback(active):
    cells, nets, ports = {}, {}, {}
    for bit, name in enumerate(("a", "b", "sel", "clear", "local", "foreign"), start=2):
        ports[name] = dict(direction="input", bits=[bit])
        nets[name] = dict(bits=[bit])

    def add(name, kind, out, **pins):
        cells[name] = dict(type=kind, connections=pins,
                           port_directions={p: "output" if p == out else "input" for p in pins})
        nets[name] = dict(bits=pins[out])

    add("left", "$dff", "Q", CLK=[2], D=["0", "0"], Q=[10, 11])
    add("right", "$dff", "Q", CLK=[2], D=["0", "0"], Q=[12, 13])
    add("index", "$dff", "Q", CLK=[3], D=["0"], Q=[14])
    add("bank", "$bmux", "Y", A=[10, 11, 12, 13], S=[14], Y=[15, 16])
    arms = [[15, 16], [6, "0"]]
    if active == "high":
        arms.reverse()
    add("branch", "$mux", "Y", A=arms[0], B=arms[1], S=[4], Y=[17, 18])
    add("out", "$aldff", "Q", CLK=[3], ALOAD=[5], AD=["0", "0"], D=[17, 18], Q=[19, 20])
    mod = dict(cells=cells, netnames=nets, ports=ports)

    def analyze_bank(enabled=True):
        g = Graph.from_json({"modules": {"m": mod}}, "m")
        inputs = [Input(p, "b") for p in ("sel", "clear", "local")] + [Input("foreign", "a")]
        st = analyze(g, [Clock("a", "a"), Clock("b", "b")], inputs, set(), select_paths=enabled)
        return [c.params for c in to_config(st, {"a", "b"})[1] if "word_select" in c.params]

    assert not analyze_bank(False)
    left, right = analyze_bank()
    assert (left["word_index"], right["word_index"]) == (0, 1)
    assert left["enable_active"] == active and left["enable"] == "sel"
    assert left["enable_terms"] == [dict(signal="clear", active="low")]
    path = {"scheme": "mux_select", "to": {"signal": "out"}, "structure": {"bits": [[0, 0], [1, 1]]}}
    assert verify_capture(mod, [], path, left) is None
    assert verify_capture(mod, [], path, dict(left, enable_terms=[])) is not None
    assert verify_capture(mod, [], path, dict(left, word_index=1)) is not None
    alternate = arms[1 if active == "low" else 0]
    alternate[0] = 10
    assert verify_capture(mod, [], path, left)["unexpected_source"] == 10
    assert not analyze_bank()
    alternate[0] = 7
    assert not analyze_bank()
    alternate[0] = 6
    cells["branch"]["connections"]["S"] = [7]
    assert not analyze_bank()
    cells["branch"]["connections"]["S"] = [4]
    cells["out"]["connections"]["AD"] = [6, "0"]
    assert not analyze_bank()
