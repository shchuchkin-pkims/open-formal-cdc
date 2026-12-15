# SPDX-License-Identifier: Apache-2.0
"""The automatic interface monitor can only sample rising-edge FIFO events."""

import json
from pathlib import Path

import pytest

from open_formal_cdc.config import load_config
from open_formal_cdc.structural import Graph, analyze


@pytest.mark.parametrize("cell_type", ["$memwr_v2", "$aldff"])
def test_do_not_infer_fifo_with_falling_edges(cell_type):
    fixture = Path(__file__).parent / "data" / "async_fifo.json"
    cfg = load_config(fixture.parents[3] / "examples/async_fifo/ofcdc.yaml")
    netlist = json.loads(fixture.read_text())

    def infer():
        graph = Graph.from_json(netlist, cfg.design.top)
        return analyze(graph, cfg.clocks, cfg.inputs, {r.port for r in cfg.resets}).fifos

    assert len(infer()) == 1
    cells = netlist["modules"][cfg.design.top]["cells"]
    targets = [cell for cell in cells.values() if cell["type"] == cell_type]
    assert targets
    for cell in targets:
        params = cell["parameters"]
        original = params["CLK_POLARITY"]
        params["CLK_POLARITY"] = "0"
        assert not infer()
        params["CLK_POLARITY"] = original
