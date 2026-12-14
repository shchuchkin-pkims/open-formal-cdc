# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
from types import SimpleNamespace

from open_formal_cdc.config import Check, Clock, Input
from open_formal_cdc.justify import Justifier, justify_check
from open_formal_cdc.structural import Graph


def make_cfg(inputs):
    return SimpleNamespace(clocks=[Clock("a", "clk")], resets=[], inputs=inputs,
                           clock_domains={}, outputs={})


def make_graph(ports, cells=None, nets=None):
    raw_cells = {}
    for name, (kind, conns) in (cells or {}).items():
        directions = {port: "output" if port in ("Y", "Q") else "input" for port in conns}
        raw_cells[name] = {"type": kind, "parameters": {}, "port_directions": directions,
                           "connections": conns}
    net_items = nets if nets is not None else {name: bits for name, (_, bits) in ports.items()}
    raw_nets = {name: {"bits": bits} for name, bits in net_items.items()}
    return Graph.from_json({"modules": {"top": {"ports": {
        name: {"direction": direction, "bits": bits} for name, (direction, bits) in ports.items()},
        "cells": raw_cells, "netnames": raw_nets}}}, "top")


def write_vcd(path, declarations, rows):
    lines = ["$scope module ofcdc_top $end"]
    lines += [f"$var wire {width} {code} {name} $end" for code, name, width in declarations]
    lines += ["$upscope $end", "$enddefinitions $end"]
    for time, changes in rows:
        lines.append(f"#{time}")
        lines += changes
    path.write_text("\n".join(lines) + "\n")


def test_controlling_and_input_and_selected_mux_branch(tmp_path):
    graph = make_graph(
        {"a": ("input", [2]), "b": ("input", [3]), "sel": ("input", [4]),
         "d": ("input", [5]), "e": ("input", [6]), "clk": ("input", [7]),
         "and": ("output", [8]), "mux": ("output", [9])},
        {"and": ("$and", {"A": [2], "B": [3], "Y": [8]}),
         "mux": ("$mux", {"A": [8], "B": [5], "S": [4], "Y": [9]})})
    trace = tmp_path / "trace.vcd"
    write_vcd(trace, [("a", "a", 1), ("b", "b", 1), ("s", "sel", 1), ("d", "d", 1),
                      ("e", "e", 1), ("n", "and", 1), ("m", "mux", 1)],
              [(0, ["0a", "1b", "0s", "1d", "1e", "0n", "0m"])])
    cfg = make_cfg([Input(name, "a") for name in ("a", "b", "sel", "d", "e")])
    justified = Justifier(graph, cfg, trace).justify([(9, 0)])
    assert justified == {("a", 0), ("sel", 0)}


def test_gray_uses_only_changed_bits_at_two_edges(tmp_path):
    graph = make_graph({"ptr": ("input", [2, 3]), "clk": ("input", [4])})
    trace = tmp_path / "trace.vcd"
    write_vcd(trace, [("p", "ptr", 2), ("e", "ofcdc_edge_a", 1)],
              [(0, ["b00 p", "1e"]), (1, ["b01 p", "1e"]),
               (2, ["b10 p", "1e"]), (3, ["1e"])])
    cfg = make_cfg([Input("ptr", "a")])
    result = justify_check(graph, cfg, Check("g", "gray", {"signal": "ptr", "clock": "a"}), trace)
    assert result.step == 2 and result.history_step == 1
    assert result.inputs == {("ptr[0]", 1), ("ptr[0]", 2), ("ptr[1]", 1), ("ptr[1]", 2)}


def test_disabled_flop_uses_enable_not_data(tmp_path):
    graph = make_graph(
        {"d": ("input", [2]), "en": ("input", [3]), "clk": ("input", [4]), "q": ("output", [5])},
        {"qff": ("$dffe", {"D": [2], "EN": [3], "CLK": [4], "Q": [5]})})
    graph.cells["qff"].params["EN_POLARITY"] = "1"
    trace = tmp_path / "trace.vcd"
    write_vcd(trace, [("d", "d", 1), ("e", "en", 1), ("q", "q", 1)],
              [(0, ["1d", "0e", "0q"]), (1, ["1d", "0e"])])
    cfg = make_cfg([Input("d", "a"), Input("en", "a")])
    assert Justifier(graph, cfg, trace).justify([(5, 1)]) == {("en", 0)}


def test_en_stable_seeds_data_change_and_enable(tmp_path):
    graph = make_graph({"data": ("input", [2]), "en": ("input", [3]), "clk": ("input", [4])})
    trace = tmp_path / "trace.vcd"
    write_vcd(trace, [("d", "data", 1), ("n", "en", 1), ("e", "ofcdc_edge_a", 1)],
              [(0, ["0d", "0n", "1e"]), (1, ["1d", "1n", "1e"])])
    cfg = make_cfg([Input("data", "a"), Input("en", "a")])
    check = Check("s", "en_stable", {"data": "data", "enable": "en", "clock": "a"})
    result = justify_check(graph, cfg, check, trace)
    assert result.inputs == {("data", 0), ("data", 1), ("en", 1)}


def test_handshake_keeps_relevant_output_for_mining(tmp_path):
    graph = make_graph(
        {"req": ("input", [2]), "ack": ("output", [3]), "clk": ("input", [4])},
        {"ack_buf": ("$buf", {"A": [2], "Y": [3]})})
    trace = tmp_path / "trace.vcd"
    write_vcd(trace, [("r", "req", 1), ("a", "ack", 1), ("e", "ofcdc_edge_a", 1)],
              [(0, ["1r", "0a", "1e"]), (1, ["0r", "1e"])])
    cfg = make_cfg([Input("req", "a")])
    cfg.outputs = {"ack": "a"}
    check = Check("h", "hs_req", {"req": "req", "ack": "ack", "clock": "a"})
    result = justify_check(graph, cfg, check, trace)
    assert result.inputs == {("req", 0), ("req", 1)}
    assert result.outputs == {("ack", 0)}
    assert result.signals == result.inputs | result.outputs


def test_gray_uses_checker_history_when_source_alias_is_missing(tmp_path):
    graph = make_graph({"ptr": ("input", [2, 3]), "clk": ("input", [4])})
    trace = tmp_path / "trace.vcd"
    write_vcd(trace, [("v", "chk_g.v", 2), ("p", "chk_g.prev", 2), ("e", "ofcdc_edge_a", 1)],
              [(0, ["b00 v", "b00 p", "1e"]), (1, ["b01 v", "b00 p", "1e"]),
               (2, ["b10 v", "b01 p", "1e"]), (3, ["1e"])])
    cfg = make_cfg([Input("ptr", "a")])
    result = justify_check(graph, cfg, Check("g", "gray", {"signal": "ptr", "clock": "a"}), trace)
    assert result.step == 2 and result.history_step == 1
    assert result.inputs == {("ptr[0]", 1), ("ptr[0]", 2), ("ptr[1]", 1), ("ptr[1]", 2)}


def test_req_fall_seeds_ack_history_and_request_values(tmp_path):
    graph = make_graph({"req": ("input", [2]), "ack": ("input", [3]), "clk": ("input", [4])})
    trace = tmp_path / "trace.vcd"
    write_vcd(trace, [("r", "req", 1), ("a", "ack", 1), ("e", "ofcdc_edge_a", 1),
                      ("p", "chk_f.prev_ack", 1), ("q", "chk_f.req", 1)],
              [(0, ["0r", "0a", "1e", "0p", "0q"]),
               (1, ["0r", "1a", "1e", "1p", "0q"]),
               (2, ["1r", "0a", "1e", "1p", "1q"])])
    cfg = make_cfg([Input("req", "a"), Input("ack", "a")])
    check = Check("f", "req_fall", {"req": "req", "ack": "ack", "clock": "a"})
    result = justify_check(graph, cfg, check, trace)
    assert result.step == 2 and result.history_step == 1
    assert result.inputs == {("req", 1), ("req", 2), ("ack", 1)}
