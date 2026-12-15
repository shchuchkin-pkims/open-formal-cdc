// SPDX-License-Identifier: Apache-2.0
// Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
// Clock-consumer wrapper: the unmodified divider drives one observable flip-flop.
module ccu_divider_probe #(parameter int DIV = 0) (
  input  logic clkin,
  input  logic rst_n,
  output logic clkout_seen
);
  localparam logic [4:0] DIV_VALUE = DIV;
  logic clkout;

  ccu_divider dut (
    .rst_n(rst_n),
    .div(DIV_VALUE),
    .clkin(clkin),
    .clkout(clkout),
    .phase_180()
  );

  always_ff @(posedge clkout or negedge rst_n)
    if (!rst_n) clkout_seen <= 1'b0;
    else clkout_seen <= 1'b1;
endmodule
