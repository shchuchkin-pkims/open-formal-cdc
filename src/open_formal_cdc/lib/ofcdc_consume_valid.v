// SPDX-License-Identifier: Apache-2.0
// 'consume' is a committed use, not a ready signal that can wait for valid.
module ofcdc_consume_valid (
  input clk,
  input act,
  input consume,
  input valid
);
  always @(posedge clk) begin
    if (act && consume) begin
      p_available: assert (valid);
      c_transfer: cover (valid);
    end
  end
endmodule
