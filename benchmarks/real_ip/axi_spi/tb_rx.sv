// SPDX-License-Identifier: Apache-2.0
// End-to-end check independent of the generated OFCDC wrappers.
module tb_rx;
  timeunit 1ns;
  timeprecision 1ps;

  bit axi, spi, rst_n, sdi, b_valid;
  bit cs = 1;
  wire w_valid, b_ready;
  wire [63:0] w_data;
  int unsigned count, mismatches;
  bit expect_loss;

  always #5 axi = !axi;
  always #8 spi = !spi;

  axi_spi_slave dut (
    .axi_aclk(axi), .axi_aresetn(rst_n), .test_mode(1'b0),
    .spi_sclk(spi), .spi_cs(cs), .spi_sdi0(sdi),
    .spi_sdi1(1'b0), .spi_sdi2(1'b0), .spi_sdi3(1'b0),
    .axi_master_aw_ready(1'b1), .axi_master_ar_ready(1'b1),
    .axi_master_w_valid(w_valid), .axi_master_w_data(w_data),
    .axi_master_w_ready(1'b1), .axi_master_b_valid(b_valid), .axi_master_b_ready(b_ready),
    .axi_master_r_valid(1'b0), .axi_master_r_data('0), .axi_master_r_resp('0),
    .axi_master_r_last(1'b0), .axi_master_r_id('0), .axi_master_r_user('0),
    .axi_master_b_id('0), .axi_master_b_resp('0), .axi_master_b_user('0)
  );

  function automatic logic [31:0] payload(input int unsigned index);
    return 32'h8190_a5f0 ^ (32'h0101_0101 * index);
  endfunction

  task automatic send(input logic [31:0] value, input integer bits);
    for (int i = bits - 1; i >= 0; i--) begin
      sdi = value[i];
      @(negedge spi);
    end
  endtask

  always @(posedge axi) begin
    if (b_valid && b_ready) b_valid <= 0;
    if (rst_n && w_valid) begin
      b_valid <= 1;
      $display("transfer=%0d expected=%h observed=%h", count, payload(count), w_data);
      if (w_data !== {2{payload(count)}}) mismatches++;
      count++;
    end
  end

  initial begin
    expect_loss = $test$plusargs("expect_loss");
    repeat (6) @(negedge axi);
    rst_n = 1;
    repeat (3) @(negedge spi);
    cs = 0;
    send(32'h02, 8);
    send(0, 32);
    for (int i = 0; i < 8; i++) send(payload(i), 32);
    cs = 1;
    repeat (40) @(negedge axi);
    if (count != 8 || ((mismatches > 0) != expect_loss))
      $fatal(1, "unexpected result count=%0d mismatches=%0d", count, mismatches);
    $display("PASS transfers=%0d mismatches=%0d expected_loss=%0d", count, mismatches, expect_loss);
    $finish;
  end
endmodule
