# SPDX-License-Identifier: Apache-2.0
"""A single source, only its included parameter changes between two runs."""
import os
from pathlib import Path

import pytest

from open_formal_cdc.config import load_config, parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import FlowError, run


EXAMPLE = Path(__file__).resolve().parents[2] / "examples/one_slot"


@pytest.mark.skipif(not os.environ.get("OFCDC_EXECUTOR"), reason="OFCDC_EXECUTOR not set")
def test_rebuild_when_only_header_changes(tmp_path):
    cfg = load_config(EXAMPLE / "ofcdc.yaml")
    cfg.variants = cfg.variants[:1]
    cfg.variants[0].expect.clear()
    rtl = (EXAMPLE / "one_slot.sv").read_text()
    top = tmp_path / "one_slot.sv"
    top.write_text('`include "capture.svh"\n' + rtl.replace("SKIP = 1'b0", "SKIP = `SKIP_VALUE"))
    inc = tmp_path / "inc"
    inc.mkdir()
    header = inc / "capture.svh"
    header.write_text("`define SKIP_VALUE 1'b0\n")
    cfg.design.files = [top]
    cfg.design.slang_args = ["-I" + str(inc)]
    executor = make_executor(os.environ["OFCDC_EXECUTOR"])
    control = run(cfg, tmp_path / "first", executor, only=["transfer"])
    assert control.outcomes[0].status == "proven"
    reused = run(cfg, tmp_path / "reuse", executor, only=["en_payload__word_o"],
                 reuse_from=tmp_path / "first")
    assert reused.outcomes[0].status == "proven"
    path, = (x for x in reused.verdicts if x.crossing == "payload->word_o")
    assert path.verdict == "unresolved"
    header.write_text("`define SKIP_VALUE 1'b1\n")
    with pytest.raises(FlowError, match="changed RTL"):
        run(cfg, tmp_path / "second", executor, only=["transfer"], reuse_from=tmp_path / "first")
    changed = run(cfg, tmp_path / "second", executor, only=["transfer"])
    assert changed.outcomes[0].status == "cex"
    assert all("p_data" in m.detail for m in changed.outcomes[0].models)
    assert next(v.verdict for v in changed.verdicts if v.crossing == "payload->word_o") == "warning"


@pytest.mark.skipif(not os.environ.get("OFCDC_EXECUTOR"), reason="OFCDC_EXECUTOR not set")
def test_slot_replacement_and_flags(tmp_path):
    """Use one clock to exercise coincident read and write edges in both models."""
    (tmp_path / "slot.sv").write_text("""
module slot #(
  parameter int MODE = 0
) (
  input  logic clk_i,     // Common clock
  input  logic rst_i,     // Reset occupancy
  input  logic send_i,    // Producer valid
  input  logic take_i,    // Consumer ready
  input  logic data_i,    // Offered bit
  output logic ready_o,   // Space for a new bit
  output logic valid_o,   // Stored bit available
  output logic data_o     // Bit being consumed
);
  logic full;
  logic stored;

  assign ready_o = ( !full ) || take_i || ( MODE == 1 );
  assign valid_o = full || ( MODE == 2 );
  assign data_o  = ( ( MODE == 3 ) && send_i && take_i ) ?
                   ( data_i ) : ( stored );

  always_ff @( posedge clk_i or posedge rst_i ) begin : queue
    if( rst_i ) begin
      full   <= 1'b0;
      stored <= 1'b0;
    end else if( send_i && ready_o ) begin
      full   <= 1'b1;
      stored <= data_i;
    end else if( take_i ) begin
      full <= 1'b0;
    end
  end
endmodule : slot
""")
    cfg = parse_config({
        "design": {"top": "slot", "files": ["slot.sv"]},
        "clocks": [{"name": "d", "port": "clk_i"}],
        "resets": [{"port": "rst_i", "clock": "d", "active": "high"}],
        "inputs": [{"port": p, "clock": "d"} for p in ("send_i", "take_i", "data_i")],
        "options": {"structural": False, "time_models": ["ticks", "clk2ff"],
                    "timeout": 20, "cover_depth": 18},
        "checks": [{"name": "word", "template": "fifo", "depth": 1, "single_slot": True,
                    "wr_clock": "d", "wr_en": "send_i", "wr_ready": "ready_o", "wr_data": "data_i",
                    "rd_clock": "d", "rd_en": "take_i", "rd_valid": "valid_o", "rd_data": "data_o"}],
        "variants": {k: {"params": {"MODE": i}} for i, k in enumerate(("overflow", "underflow", "bypass"), 1)},
    }, tmp_path / "slot.yaml")
    result = run(cfg, tmp_path / "out", make_executor(os.environ["OFCDC_EXECUTOR"]), 2)
    expected = {"overflow": "p_no_overflow", "underflow": "p_no_underflow", "bypass": "p_data"}
    assert {o.variant: o.status for o in result.outcomes} == {"base": "proven", **dict.fromkeys(expected, "cex")}
    for o in result.outcomes:
        if o.variant in expected:
            assert all(expected[o.variant] in m.detail for m in o.models)
