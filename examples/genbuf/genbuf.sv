// SPDX-License-Identifier: Apache-2.0
// Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
// Control-only 2x2 GenBuf model reconstructed from Plassan, figure 5.5.
module genbuf (
  input  logic       clk,
  input  logic       rst_n,
  input  logic [1:0] src_req,
  input  logic       src_data0,
  input  logic       src_data1,
  output logic [1:0] src_ack,
  input  logic [1:0] dst_ack,
  output logic [1:0] dst_req,
  output logic       dst_data,
  output logic       fifo_full,
  output logic       fifo_empty
);
  logic full, data, src_turn, dst_turn;
  assign src_ack[0] = src_req[0] && !full && (src_turn == 1'b0);
  assign src_ack[1] = src_req[1] && !full && (src_turn == 1'b1);
  assign dst_data = data;
  assign fifo_full = full;
  assign fifo_empty = !full;

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      full <= 1'b0;
      data <= 1'b0;
      src_turn <= 1'b0;
      dst_turn <= 1'b0;
      dst_req <= 2'b00;
    end else begin
      if (!full) begin
        if (src_ack[0]) begin
          full <= 1'b1;
          data <= src_data0;
          src_turn <= 1'b1;
        end else if (src_ack[1]) begin
          full <= 1'b1;
          data <= src_data1;
          src_turn <= 1'b0;
        end
      end else if (|(dst_req & dst_ack)) begin
        full <= 1'b0;
        dst_turn <= ~dst_turn;
      end
      if (|(dst_req & dst_ack))
        dst_req <= 2'b00;
      else if (full && !(|dst_req))
        dst_req[dst_turn] <= 1'b1;
    end
endmodule
