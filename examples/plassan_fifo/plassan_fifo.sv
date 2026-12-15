// SPDX-License-Identifier: Apache-2.0
// Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
// Parameterized asynchronous FIFO inspired by Plassan's depth/width experiment.
// A read request holds its address until it is withdrawn; writes are blocked during it.
module afifo_sync #(parameter int W = 1) (
  input  logic         clk, rst_n,
  input  logic [W-1:0] d,
  output logic [W-1:0] q
);
  logic [W-1:0] s1;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin s1 <= '0; q <= '0; end
    else begin s1 <= d; q <= s1; end
endmodule

module plassan_fifo #(parameter int DW = 8, parameter int DEPTH = 3, parameter int AW = 2) (
  input  logic          wclk, wrst_n, wcg, winc,
  output logic          wfull,
  input  logic          rclk, rrst_n, rcg, rinc,
  output logic [DW-1:0] rdata,
  output logic          rempty
);
  localparam int W = (DEPTH < 2) ? 2 : DEPTH;
  localparam int PW = (AW > 1 ? AW : 2);
  logic [DW-1:0] mem [W];
  logic [PW:0] wbin, rbin, wptr, rptr, wq2_rptr, rq2_wptr;
  logic [127:0] counter;
  logic wcg_en, rcg_en, r_active;
  wire wclk_g = wclk & wcg_en;
  wire rclk_g = rclk & rcg_en;

  function automatic logic [PW:0] b2g(input logic [PW:0] b);
    return (b >> 1) ^ b;
  endfunction
  function automatic logic [PW:0] g2b(input logic [PW:0] g);
    logic [PW:0] b;
    b[PW] = g[PW];
    for (int i = PW - 1; i >= 0; i--) b[i] = b[i+1] ^ g[i];
    return b;
  endfunction

  always_ff @(posedge wclk or negedge wrst_n)
    if (!wrst_n) wcg_en <= 1'b0;
    else wcg_en <= wcg;
  always_ff @(posedge rclk or negedge rrst_n)
    if (!rrst_n) rcg_en <= 1'b0;
    else rcg_en <= rcg;

  wire request = rinc && !rempty;
  wire do_write = winc && !wfull && !r_active && !request;
  wire [PW:0] wbin_nx = wbin + (do_write ? 1'b1 : 1'b0);
  always_ff @(posedge wclk_g or negedge wrst_n)
    if (!wrst_n) begin
      wbin <= '0;
      wptr <= '0;
      counter <= '0;
    end else begin
      wbin <= wbin_nx;
      wptr <= b2g(wbin_nx);
      counter <= counter + 1'b1;
    end
  always_ff @(posedge wclk_g)
    if (do_write) mem[wbin[AW-1:0]] <= counter;
  afifo_sync #(.W(PW+1)) u_wsync (.clk(wclk_g), .rst_n(wrst_n), .d(rptr), .q(wq2_rptr));
  wire [PW:0] wrbin = g2b(wq2_rptr);
  assign wfull = (wbin[PW] != wrbin[PW]) && (wbin[PW-1:0] == wrbin[PW-1:0]);

  always_ff @(posedge rclk_g or negedge rrst_n)
    if (!rrst_n) begin
      rbin <= '0;
      rptr <= '0;
      r_active <= 1'b0;
    end else begin
      rbin <= rbin + ((!rinc && r_active) ? 1'b1 : 1'b0);
      rptr <= b2g(rbin + ((!rinc && r_active) ? 1'b1 : 1'b0));
      if (request) r_active <= 1'b1;
      else if (!rinc) r_active <= 1'b0;
    end
  afifo_sync #(.W(PW+1)) u_rsync (.clk(rclk_g), .rst_n(rrst_n), .d(wptr), .q(rq2_wptr));
  assign rempty = (rbin == g2b(rq2_wptr));
  assign rdata = mem[rbin[AW-1:0]];
endmodule
