// SPDX-License-Identifier: Apache-2.0
// Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
// Behavioral model of the scan-cell interface used by OpenSPARC ccu_divider.
module cl_a1_msff_arst_4x (q, so, d, l1clk, si, siclk, soclk, reset);
  output reg q;
  output wire so;
  input d, l1clk, si, siclk, soclk, reset;
  always @(posedge l1clk or posedge reset)
    if (reset) q <= 1'b0;
    else q <= d;
  assign so = q;
endmodule
