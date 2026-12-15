# SPDX-License-Identifier: Apache-2.0
"""Structural controls for separate synchronizers and indexed reads."""
from dataclasses import replace

import pytest

from open_formal_cdc.config import Clock, Input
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

    def proposals():
        g = Graph.from_json({"modules": {"m": {"cells": cells, "netnames": names, "ports": ports}}}, "m")
        st = analyze(g, [Clock("a", "a"), Clock("b", "b")], [Input("en", "b")], set())
        return {c.params["data"]: c.params for c in to_config(st, {"a", "b"})[1] if c.template == "en_stable"}

    p = proposals()
    assert p["left"]["word_select"] == "addr"
    assert (p["left"]["word_index"], p["right"]["word_index"]) == (0, 1)
    cells["words"]["connections"]["A"] = [4, 5, 4, 5]
    assert "word_select" not in proposals()["left"]
    cells["words"]["connections"]["A"] = [4, 5, 6, 7]
    cells["addr"]["connections"]["CLK"] = [1]
    assert "word_select" not in proposals()["left"]


def test_selector_bounds():
    class Ctx:
        def signal(self, name):
            return name, 1
    with pytest.raises(TemplateError, match="word_index"):
        en_stable.build("x", dict(data="s", enable="en", word_select="addr", word_index=2), Ctx())
