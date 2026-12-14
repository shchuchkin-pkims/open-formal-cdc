// SPDX-License-Identifier: Apache-2.0
// Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
// req stays high for exactly two active edges, then remains low.
module trace_block (
  input  logic clk,
  input  logic rst_n,
  output logic req
);
  logic [1:0] count;
  assign req = (count < 2);
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) count <= 0;
    else if (count < 3) count <= count + 1'b1;
endmodule
