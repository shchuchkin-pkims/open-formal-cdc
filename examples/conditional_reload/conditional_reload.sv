// SPDX-License-Identifier: Apache-2.0
// A one-shot descriptor is held until reset unless the fault is enabled.
module conditional_reload #(
  parameter bit CHANGE = 1'b0
) (
  input  logic       clk_src_i,  // Descriptor clock
  input  logic       clk_dst_i,  // Address clock
  input  logic       rst_src_i,  // Source reset
  input  logic       rst_dst_i,  // Receiver reset
  input  logic [7:0] base_i,     // Initial address
  input  logic [3:0] count_i,    // Number of words
  input  logic       next_i,     // Advance the address
  output logic [7:0] index_o     // Address offered by the receiver
);
  logic [7:0] origin;
  logic [1:0] lower;
  logic [1:0] upper;
  logic [3:0] length;
  logic [3:0] position;
  logic       sent;
  logic       meta;
  logic       available;
  logic       loaded;
  logic       start;
  logic       advance;
  logic       restart;

  always_ff @( posedge clk_src_i or posedge rst_src_i ) begin : source_reg
    if( rst_src_i ) begin
      origin <= '0;
      lower  <= '0;
      upper  <= '0;
      sent   <= 1'b0;
    end else begin
      sent <= 1'b1;
      if( ( !sent ) || CHANGE ) begin
        origin <= base_i;
        lower  <= count_i[1:0];
        upper  <= count_i[3:2];
      end
    end
  end

  always_ff @( posedge clk_dst_i or posedge rst_dst_i ) begin : sync_reg
    if( rst_dst_i ) begin
      meta      <= 1'b0;
      available <= 1'b0;
      loaded    <= 1'b0;
    end else begin
      meta      <= sent;
      available <= meta;
      loaded    <= available;
    end
  end

  assign length  = {upper, lower};
  assign start   = available && ( !loaded );
  assign advance = loaded && next_i;
  // Zero length must not wrap at position 15.
  assign restart = {1'b0, position} == ( {1'b0, length} - 5'd1 );

  always_ff @( posedge clk_dst_i or posedge rst_dst_i ) begin : index_reg
    if( rst_dst_i ) begin
      index_o  <= '0;
      position <= '0;
    end else if( start ) begin
      index_o  <= origin;
      position <= '0;
    end else if( advance ) begin
      index_o  <= ( restart ) ? ( origin ) : ( index_o + 8'd4 );
      position <= ( restart ) ? ( 4'd0 ) : ( position + 4'd1 );
    end
  end
endmodule : conditional_reload
