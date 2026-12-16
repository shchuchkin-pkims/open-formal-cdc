// SPDX-License-Identifier: Apache-2.0
// Source invariant only. A two-bit transition does not guarantee coherent sampling.
module ofcdc_ring_step #(parameter W = 4) (
  input clk,
  input act,
  input advance,
  input [W-1:0] state
);
  wire [W-1:0] rotated = {state[W-2:0], state[W-1]};
  wire [W-1:0] first = state & ~rotated;
  wire [W-1:0] pair = first | {first[W-2:0], first[W-1]};
  reg valid = 0;
  reg moved;
  reg [W-1:0] expected;
  always @(posedge clk or negedge act) begin
    if (!act) valid <= 0;
    else valid <= 1;
  end
  always @(posedge clk) begin
    moved <= advance;
    expected <= advance ? rotated : state;
  end
  always @(*) begin
    if (act) p_code: assert (first != 0 && (first & (first - 1'b1)) == 0 && pair == state);
    if (act && valid) begin
      p_step: assert (state == expected);
      c_hold: cover (!moved && state == expected);
      c_move: cover (moved && state == expected);
    end
  end
endmodule
