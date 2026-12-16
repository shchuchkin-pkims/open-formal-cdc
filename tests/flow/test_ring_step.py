# SPDX-License-Identifier: Apache-2.0
"""Control and negative cases for the two-hot source contract."""
import os

import pytest

from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run


@pytest.mark.skipif(not os.environ.get("OFCDC_EXECUTOR"), reason="OFCDC_EXECUTOR not set")
def test_two_hot_rotation(tmp_path):
    (tmp_path / "ring.sv").write_text("""
module ring #(parameter BAD=0) (input clk, rst_n, move, output reg [3:0] token);
  always @(posedge clk or negedge rst_n)
    if (!rst_n) token <= BAD == 1 ? 4'b0101 : 4'b1001;
    else if (move)
      token <= BAD == 2 ? {token[1:0], token[3:2]} : {token[2:0], token[3]};
endmodule
""")
    cfg = parse_config({
        "design": {"top": "ring", "files": ["ring.sv"]},
        "clocks": [{"name": "s", "port": "clk"}],
        "resets": [{"port": "rst_n", "clock": "s", "active": "low"}],
        "inputs": [{"port": "move", "clock": "s"}],
        "options": {"structural": False, "time_models": ["ticks", "clk2ff"],
                    "timeout": 30, "cover_depth": 10},
        "checks": [{"name": "step", "template": "ring_step", "signal": "token",
                    "clock": "s", "reset": "rst_n", "reset_active": "low", "advance": "move"}],
        "variants": {"separated": {"params": {"BAD": 1}}, "skip": {"params": {"BAD": 2}}},
    }, tmp_path / "ring.yaml")
    result = run(cfg, tmp_path / "out", make_executor(os.environ["OFCDC_EXECUTOR"]), 2)
    assert {o.variant: o.status for o in result.outcomes} == {
        "base": "proven", "separated": "cex", "skip": "cex"}
    for outcome in result.outcomes:
        if outcome.variant != "base":
            prop = "p_code" if outcome.variant == "separated" else "p_step"
            assert all(prop in m.detail for m in outcome.models)
