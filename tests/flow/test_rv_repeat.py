# SPDX-License-Identifier: Apache-2.0
"""Repeat a field across accepted transfers, including gaps and restarts."""
import os

import pytest

from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run


@pytest.mark.skipif(not os.environ.get("OFCDC_EXECUTOR"), reason="OFCDC_EXECUTOR not set")
def test_repeated_field(tmp_path):
    (tmp_path / "stream.sv").write_text("""
module stream #(
  parameter bit CHANGE = 1'b0
) (
  input  logic       clk_i,    // Interface clock
  input  logic       rst_i,    // Clear the stream
  input  logic       start_i,  // New command
  input  logic       mode_i,   // Repeat mode
  input  logic       valid_i,  // Transfer offered
  input  logic       ready_i,  // Receiver ready
  input  logic [7:0] data_i,   // Next field
  output logic [7:0] field_o   // Field sampled at acceptance
);
  logic [7:0] field;

  always_ff @( posedge clk_i or posedge rst_i ) begin : field_reg
    if( rst_i ) begin
      field <= '0;
    end else if( start_i || ( !mode_i ) || CHANGE ) begin
      field <= data_i;
    end
  end

  assign field_o = ( valid_i && ready_i ) ? ( field ) : ( data_i );
endmodule : stream
""")
    cfg = parse_config({
        "design": {"top": "stream", "files": ["stream.sv"]},
        "clocks": [{"name": "d", "port": "clk_i"}],
        "resets": [{"port": "rst_i", "clock": "d", "active": "high"}],
        "inputs": [{"port": p, "clock": "d"} for p in ("valid_i", "ready_i", "mode_i", "start_i", "data_i")],
        "options": {"structural": False, "time_models": ["ticks", "clk2ff"],
                    "timeout": 20, "cover_depth": 18},
        "checks": [{"name": "field", "template": "rv_repeat", "clock": "d",
                    "valid": "valid_i", "ready": "ready_i", "data": "field_o", "start": "start_i",
                    "mode_signal": "mode_i", "mode_value": 1}],
        "variants": {"changing": {"params": {"CHANGE": 1}}},
    }, tmp_path / "stream.yaml")
    results = run(cfg, tmp_path / "out", make_executor(os.environ["OFCDC_EXECUTOR"]), 2)
    assert {o.variant: o.status for o in results.outcomes} == {"base": "proven", "changing": "cex"}
    bad = next(o for o in results.outcomes if o.variant == "changing")
    assert all("p_repeat" in m.detail for m in bad.models)
