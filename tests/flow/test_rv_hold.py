# SPDX-License-Identifier: Apache-2.0
"""Check the accepting edge, withdrawn offers and back-to-back transfers."""
import os

import pytest

from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run


@pytest.mark.skipif(not os.environ.get("OFCDC_EXECUTOR"), reason="OFCDC_EXECUTOR not set")
def test_stalled_offer(tmp_path):
    (tmp_path / "offer.sv").write_text("""
module offer #(
  parameter BUG = 0
) (
  input  logic       clk_i,    // Stream clock
  input  logic       rst_i,    // Asynchronous reset
  input  logic       ready_i,  // Receiver is ready
  input  logic       send_i,   // Next offer
  input  logic [7:0] data_i,   // Next payload
  output logic       valid_o,  // Offer present
  output logic [7:0] data_o    // Offered payload
);
  logic [7:0] data;
  logic       valid;

  always_ff @( posedge clk_i or posedge rst_i ) begin : offer_reg
    if( rst_i ) begin
      valid <= 1'b0;
      data  <= '0;
    end else if( ( !valid ) || ready_i ) begin
      valid <= send_i;
      data  <= data_i;
    end else if( BUG == 1 ) begin
      valid <= 1'b0;
    end
  end

  assign valid_o = valid;
  assign data_o  = ( ( BUG == 2 ) && ready_i ) ? ( ~data ) : ( data );
endmodule : offer
""")
    cfg = parse_config({
        "design": {"top": "offer", "files": ["offer.sv"]},
        "clocks": [{"name": "d", "port": "clk_i"}],
        "resets": [{"port": "rst_i", "clock": "d", "active": "high"}],
        "inputs": [{"port": p, "clock": "d"} for p in ("send_i", "ready_i", "data_i")],
        "options": {"structural": False, "time_models": ["ticks", "clk2ff"],
                    "timeout": 20, "cover_depth": 14},
        "checks": [{"name": "offer", "template": "rv_hold", "clock": "d",
                    "valid": "valid_o", "ready": "ready_i", "data": "data_o"}],
        "variants": {"dropped": {"params": {"BUG": 1}}, "accepted": {"params": {"BUG": 2}}},
    }, tmp_path / "offer.yaml")
    results = run(cfg, tmp_path / "out", make_executor(os.environ["OFCDC_EXECUTOR"]), 2)
    expected = {"base": "proven", "dropped": "cex", "accepted": "cex"}
    assert {o.variant: o.status for o in results.outcomes} == expected
    for o in results.outcomes:
        assert all(m.status == expected[o.variant] for m in o.models)
        if o.variant != "base":
            failure = "p_valid" if o.variant == "dropped" else "p_hold"
            assert all(failure in m.detail for m in o.models)
