# SPDX-License-Identifier: Apache-2.0
from open_formal_cdc.config import Clock, Input
from open_formal_cdc.structural import Graph, analyze, to_config


def test_exact_two_hot_source_recognition():
    ports, nets, cells = {}, {}, {}
    for i, name in enumerate(("src_clk", "dst_clk", "rst", "go"), 2):
        ports[name] = dict(direction="input", bits=[i])
        nets[name] = dict(bits=[i])

    def add(name, op, out, **pins):
        cells[name] = dict(type=op, connections=pins,
                           port_directions={p: "output" if p == out else "input" for p in pins})
        nets[name] = dict(bits=pins[out])

    q = [6, 7, 8, 9]
    add("load", "$mux", "Y", A=q, B=[9, 6, 7, 8], S=[5], Y=[10, 11, 12, 13])
    add("ptr", "$aldff", "Q", D=[10, 11, 12, 13], Q=q, CLK=[2], ALOAD=[4], AD=list("1001"))
    add("stage1", "$dff", "Q", CLK=[3], D=q, Q=[14, 15, 16, 17])
    add("stage2", "$dff", "Q", CLK=[3], D=[14, 15, 16, 17], Q=[18, 19, 20, 21])

    def inferred(enabled=True):
        g = Graph.from_json({"modules": {"m": dict(ports=ports, cells=cells, netnames=nets)}}, "m")
        st = analyze(g, [Clock("a", "src_clk"), Clock("b", "dst_clk")], [Input("go", "a")],
                     {"rst"}, ring_checks=enabled)
        crossing, = st.crossings
        duplicated = dict(at="out", crossings=[crossing.name])
        st.convergence = [duplicated, duplicated]
        paths, checks, _ = to_config(st, {"a", "b"})
        assert len(paths[0].checks) == len(set(paths[0].checks))
        return checks[0]

    assert inferred(False).template == "gray"
    assert inferred().template == "ring_step"
    assert inferred().params["advance_active"] == "high"
    mux = cells["load"]["connections"]
    mux["A"], mux["B"] = mux["B"], mux["A"]
    assert inferred().params["advance_active"] == "low"
    cells["ptr"]["connections"]["AD"] = list("1010")
    assert inferred().template == "gray"
    cells["ptr"]["connections"]["AD"] = list("1100")
    mux["A"] = [8, 9, 6, 7]
    assert inferred().template == "gray"
    mux["A"] = [9, 6, 7, 8]
    cells["stage1"]["connections"]["D"] = [7, 6, 8, 9]
    assert inferred().template == "gray"
