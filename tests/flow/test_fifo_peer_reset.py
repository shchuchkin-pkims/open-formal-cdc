# SPDX-License-Identifier: Apache-2.0
"""Replay a finite interface schedule directly against both FIFO checkers."""
import os
from pathlib import Path

import pytest

from open_formal_cdc.executor import make_executor
from open_formal_cdc.results import parse_task
from open_formal_cdc.templates import lib_text


# The first transfer satisfies both covers. On step 8 only the active
# endpoint may transfer. The peer is in reset for steps 7 through 9.
DRIVER = """
module bench;
  reg [3:0] step = 4'd0;
  wire active;
  wire isolated;
  wire second;
  wire push;
  wire pop;

  always @( $global_clock ) begin : schedule
    if( step != 4'd12 ) begin
      step <= step + 4'd1;
    end
  end

  assign active   = step >= 4'd1;
  assign isolated = ( step >= 4'd7 ) && ( step <= 4'd9 );
  assign second   = step == 4'd6;
  assign push     = ( step == 4'd2 ) || ( second && HAS_WORD ) ||
                    ( ( step == 4'd8 ) && WRITE );
  assign pop      = ( step == 4'd4 ) ||
                    ( ( step == 4'd8 ) && ( !WRITE ) );

  MODULE #( .DW( 1 ), DEPTH .TICKS( MODEL ) ) dut (
    .act_w    ( active && ( WRITE || ( !isolated ) ) ),
    .act_r    ( active && ( ( !WRITE ) || ( !isolated ) ) ),
    .edge_w   ( push ),
    .edge_r   ( pop ),
    .wr_en    ( 1'b1 ),
    .wr_full  ( 1'b0 ),
    .wr_data  ( 1'b1 ),
    .rd_en    ( 1'b1 ),
    .rd_empty ( 1'b0 ),
    .rd_data  ( !( isolated && CORRUPT ) )
  );
endmodule : bench
"""


@pytest.mark.skipif(not os.environ.get("OFCDC_EXECUTOR"), reason="OFCDC_EXECUTOR not set")
@pytest.mark.parametrize("module", ["ofcdc_fifo", "ofcdc_slot"])
@pytest.mark.parametrize("model", ["ticks", "clk2ff"])
@pytest.mark.parametrize("write,occupied,corrupt,failure", [
    (0, 1, 0, None),
    (1, 0, 0, None),
    (0, 0, 0, "p_no_underflow"),
    (1, 1, 0, "p_no_overflow"),
    (0, 1, 1, "p_data"),
])
def test_active_endpoint(tmp_path, module, model, write, occupied, corrupt, failure):
    driver = DRIVER.replace("MODULE", module).replace("MODEL", str(int(model == "ticks")))
    driver = driver.replace("DEPTH ", ".DEPTH( 1 ), " if module == "ofcdc_fifo" else "")
    for name, value in (("HAS_WORD", occupied), ("WRITE", write), ("CORRUPT", corrupt)):
        driver = driver.replace(name, f"1'b{value}")
    (tmp_path / "bench.v").write_text(driver)
    (tmp_path / "monitor.v").write_text(lib_text(module + ".v"))
    (tmp_path / "job.sby").write_text("""
[tasks]
prove
cover
[options]
prove: mode prove
prove: depth 16
cover: mode cover
cover: depth 14
[engines]
prove: smtbmc boolector
cover: smtbmc boolector
[script]
read_verilog -formal monitor.v bench.v
prep -top bench
[files]
monitor.v
bench.v
""")
    executor = make_executor(os.environ["OFCDC_EXECUTOR"])
    executor.sync_up(tmp_path)
    result = executor.run("sby -f -j 2 job.sby", tmp_path, timeout=60)
    executor.sync_down(tmp_path)
    cover = parse_task(tmp_path / "job_cover")
    proof = parse_task(tmp_path / "job_prove")
    assert cover.status == "PASS", result.output[-800:]
    assert {n.rsplit(".", 1)[-1] for n, _ in cover.reached} == {"c_full", "c_tracked"}
    if failure:
        assert proof.status == "FAIL", proof
        assert [(n.rsplit(".", 1)[-1], s) for n, s in proof.failed] == [(failure, 8)]
        assert len(proof.traces) == 1 and Path(proof.traces[0]).is_file()
    else:
        assert proof.status == "PASS", proof
