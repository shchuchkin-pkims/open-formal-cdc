// SPDX-License-Identifier: Apache-2.0
// Fixed-length SPI memory read. The scoreboard sees only the external pins.
module tb_tx;
  timeunit 1ns;
  timeprecision 1ps;

  bit axi, spi, rst_n, sdi, r_valid;
  bit cs = 1;
  wire sdo, ar_valid, r_ready;
  wire [31:0] ar_addr;
  bit [63:0] r_data;
  int unsigned delay_cycles, countdown, requests, responses, errors;
  int unsigned delay_word, length, spi_half;
  int unsigned launches, empty_launches;
  bit pending;
  logic [31:0] observed;

  always #5 axi = !axi;
  initial begin
    if (!$value$plusargs("half=%d", spi_half)) spi_half = 8;
    if (spi_half == 0) $fatal(1, "invalid clock period");
    forever #(spi_half) spi = !spi;
  end

  axi_spi_slave dut (
    .axi_aclk(axi), .axi_aresetn(rst_n), .test_mode(1'b0),
    .spi_sclk(spi), .spi_cs(cs), .spi_sdi0(sdi), .spi_sdo0(sdo),
    .spi_sdi1(1'b0), .spi_sdi2(1'b0), .spi_sdi3(1'b0),
    .axi_master_aw_ready(1'b1), .axi_master_ar_ready(1'b1),
    .axi_master_ar_valid(ar_valid), .axi_master_ar_addr(ar_addr),
    .axi_master_w_ready(1'b1), .axi_master_b_valid(1'b0),
    .axi_master_r_valid(r_valid), .axi_master_r_data(r_data), .axi_master_r_resp('0),
    .axi_master_r_last(r_valid), .axi_master_r_ready(r_ready),
    .axi_master_r_id('0), .axi_master_r_user('0),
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
    if (rst_n && ar_valid) begin
      if (pending || r_valid || ar_addr !== requests * 4)
        $fatal(1, "bad address or outstanding read %h request %0d", ar_addr, requests);
      pending <= 1;
      countdown <= requests == delay_word ? delay_cycles : 0;
      r_data <= {payload((requests | 1)), payload((requests & ~1))};
      requests <= requests + 1;
    end
    if (pending) begin
      if (countdown == 0) begin
        pending <= 0;
        r_valid <= 1;
      end else countdown <= countdown - 1;
    end
    if (r_ready && r_valid) begin
      if (responses == delay_word) $display("response_ns=%0d", $time);
      r_valid <= 0;
      responses <= responses + 1;
    end
  end

  // The serializer has just loaded the registered word. The FIFO advances
  // on the next rising edge, subject to valid. Keep this out of the oracle.
  always @(negedge spi) begin
    #1;
    if (rst_n && !cs && dut.tx_data_valid && dut.ctrl_data_tx_ready) begin
      $display("launch=%0d available=%b", launches, dut.ctrl_data_tx_valid);
      launches++;
      if (!dut.ctrl_data_tx_valid) empty_launches++;
    end
  end

  initial begin
    if (!$value$plusargs("delay=%d", delay_cycles)) delay_cycles = 0;
    if (!$value$plusargs("word=%d", delay_word)) delay_word = 0;
    if (!$value$plusargs("words=%d", length)) length = 8;
    if (delay_word >= length) $fatal(1, "invalid target");
    repeat (6) @(negedge axi);
    rst_n = 1;
    repeat (3) @(negedge spi);
    cs = 0;
    send(32'h0b, 8);
    send(0, 32);
    // The default dummy counter counts inclusively from 0 to 32.
    send(0, 33);
    for (int i = 0; i < length; i++) begin
      observed = '0;
      repeat (32) begin
        @(posedge spi);
        observed = {observed[30:0], sdo};
      end
      $display("transfer=%0d expected=%h observed=%h", i, payload(i), observed);
      if (observed !== payload(i)) errors++;
    end
    @(negedge spi);
    cs = 1;
    repeat (12) @(negedge axi);
    if (launches != length || responses < length)
      $fatal(1, "incomplete run launches=%0d responses=%0d", launches, responses);
    $display("word=%0d delay=%0d requests=%0d responses=%0d mismatches=%0d empty=%0d",
             delay_word, delay_cycles, requests, responses, errors, empty_launches);
    $finish;
  end
endmodule
