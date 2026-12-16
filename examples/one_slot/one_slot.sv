// SPDX-License-Identifier: Apache-2.0
// Two-phase channel with a selectable omission on alternate captures.
module one_slot #(
  parameter bit SKIP = 1'b0
) (
  input  logic       clk_wr_i,  // Input clock
  input  logic       clk_rd_i,  // Output clock
  input  logic       rst_wr_i,  // Input reset
  input  logic       rst_rd_i,  // Output reset
  input  logic       send_i,    // Offer a word
  input  logic [7:0] word_i,    // Offered word
  input  logic       take_i,    // Receiver is ready
  output logic       ready_o,   // Space available
  output logic       valid_o,   // Output word available
  output logic [7:0] word_o     // Delivered word
);
  logic [7:0] payload;
  logic       request;
  logic       req_meta;
  logic       req_sync;
  logic       presented;
  logic       ack;
  logic       ack_meta;
  logic       ack_sync;
  logic       capture;

  assign ready_o = request == ack_sync;
  assign valid_o = presented != ack;
  assign capture = ( req_sync != presented ) && ( ( !SKIP ) || ( !ack ) );

  always_ff @( posedge clk_wr_i or posedge rst_wr_i ) begin : send_reg
    if( rst_wr_i ) begin
      ack_meta <= 1'b0;
      ack_sync <= 1'b0;
      request  <= 1'b0;
      payload  <= '0;
    end else begin
      ack_meta <= ack;
      ack_sync <= ack_meta;
      if( send_i && ready_o ) begin
        request <= !request;
        payload <= word_i;
      end
    end
  end

  always_ff @( posedge clk_rd_i or posedge rst_rd_i ) begin : recv_reg
    if( rst_rd_i ) begin
      req_meta  <= 1'b0;
      req_sync  <= 1'b0;
      presented <= 1'b0;
      ack       <= 1'b0;
      word_o    <= '0;
    end else begin
      req_meta  <= request;
      req_sync  <= req_meta;
      presented <= req_sync;
      if( capture ) begin
        word_o <= payload;
      end
      if( valid_o && take_i ) begin
        ack <= presented;
      end
    end
  end
endmodule : one_slot
