# SPDX-License-Identifier: Apache-2.0
"""Check the correspondence between interface words and registered CDC fields."""
import pytest

from open_formal_cdc.channel import bind_channels
from open_formal_cdc.config import Check, Crossing, Endpoint
from open_formal_cdc.model import crossing_verdict


def sample():
    ports = {"in": dict(bits=[4, 5], direction="input"), "out": dict(bits=[6, 7], direction="output"),
             "clk_a": dict(bits=[2]), "clk_b": dict(bits=[3])}
    nets = {**ports, "payload": dict(bits=[8, 9]), "alias": dict(bits=[6, 7])}
    cells = {}
    for name, clock, data, q, d in (("src", 2, [4, 5], [8, 9], [10, 11]),
                                     ("dst", 3, [8, 9], [6, 7], [12, 13])):
        cells[name] = dict(type="$dff", parameters=dict(CLK_POLARITY=1),
                           connections=dict(CLK=[clock], D=d, Q=q))
        cells[name + "_mux"] = dict(type="$mux", connections=dict(A=q, B=data, Y=d, S=[clock+15]))
    paths = [Crossing(str(i), Endpoint(f"payload[{i}]", "a"), Endpoint(f"alias[{i}]", "b"),
                      "mux_enable", [f"stable{i}"], []) for i in range(2)]
    queue = Check("word", "fifo", dict(wr_clock="a", rd_clock="b", depth=1, bind_paths=True,
                  wr_data="in", rd_data="out", wr_ready="space", rd_en="ready", rd_valid="valid"))
    hold = Check("stall", "rv_hold", dict(clock="b", ready="ready", valid="valid", data="out"))
    return dict(ports=ports, netnames=nets, cells=cells), dict(a="clk_a", b="clk_b"), paths, [queue, hold]


def test_bind_fields_and_preserve_local_findings():
    args = sample()
    bound = bind_channels(*args)
    assert args[2][0].checks == ["stable0"]
    for i, x in enumerate(bound):
        local = f"stable{i}"
        assert x.checks == [local, "word", "stall"] and x.channel_checks == ["word", "stall"]
        states = dict.fromkeys(x.checks, "proven")
        assert crossing_verdict(x, states, {}, {}, {})[0] == "safe"
        assert crossing_verdict(x, {local: "proven"}, {}, {}, {})[0] == "unresolved"
        states["word"] = "cex"
        assert crossing_verdict(x, states, {}, {}, {})[0] == "warning"
        states[local] = "cex"
        assert crossing_verdict(x, states, {}, {}, {})[0] == "unsafe"
    args[3][-1].params["valid"] = "different"
    assert bind_channels(*args)[0].channel_checks == ["word"]


@pytest.mark.parametrize("change", ["order", "source", "clock", "edge", "omitted", "duplicate",
                                    "alias", "depth", "constant", "cycle", "boolean"])
def test_no_partial_channel_binding(change):
    module, clocks, paths, checks = sample()
    cells = module["cells"]
    if change == "order":
        cells["dst_mux"]["connections"]["B"] = [9, 8]
    elif change == "source":
        cells["src_mux"]["connections"]["B"] = [5, 4]
    elif change == "clock":
        cells["src"]["connections"]["CLK"] = [3]
    elif change == "edge":
        cells["dst"]["parameters"]["CLK_POLARITY"] = 0
    elif change == "omitted":
        paths.pop()
    elif change == "duplicate":
        paths.append(paths[0])
    elif change == "alias":
        module["netnames"]["alias"]["bits"] = [7, 6]
    elif change == "depth":
        checks[0].params["depth"] = 2
    elif change == "constant":
        cells["src_mux"]["connections"]["S"] = ["1"]
    elif change == "cycle":
        cells["dst_mux"]["connections"]["B"] = [12, 13]
    elif change == "boolean":
        checks[0].params["bind_paths"] = "yes"
    with pytest.raises(ValueError):
        bind_channels(module, clocks, paths, checks)
