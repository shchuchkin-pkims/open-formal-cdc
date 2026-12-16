// SPDX-License-Identifier: Apache-2.0
// One outstanding word. A simultaneous pop and push consumes the old word.
module ofcdc_slot #(
  parameter DW    = 1,
  parameter TICKS = 1
) (
  input          act_w,     // Write domain enabled
  input          act_r,     // Read domain enabled
  input          edge_w,    // Write edge on this global step
  input          edge_r,    // Read edge on this global step
  input          wr_en,     // Source offers a word
  input          wr_full,   // Channel blocks writes
  input [DW-1:0] wr_data,   // Offered word
  input          rd_en,     // Consumer ready
  input          rd_empty,  // Channel has no word to offer
  input [DW-1:0] rd_data    // Word presented for consumption
);
  reg          accept_w;
  reg          accept_r;
  reg [DW-1:0] input_q;
  reg [DW-1:0] output_q;
  reg          occupied;
  reg [DW-1:0] stored;
  wire         push;
  wire         pop;
  wire [DW-1:0] consumed;

  // clk2fflogic uses the pre-edge sample. Ticks uses the current step.
  assign push = act_w && edge_w &&
                ( ( TICKS ) ? ( wr_en && ( !wr_full ) ) : ( accept_w ) );
  assign pop  = act_r && edge_r &&
                ( ( TICKS ) ? ( rd_en && ( !rd_empty ) ) : ( accept_r ) );
  assign consumed = ( TICKS ) ? ( rd_data ) : ( output_q );

  always @( $global_clock ) begin : history
    accept_w <= wr_en && ( !wr_full );
    accept_r <= rd_en && ( !rd_empty );
    input_q  <= wr_data;
    output_q <= rd_data;
  end

  always @( $global_clock ) begin : track
    if( ( !act_w ) && ( !act_r ) ) begin
      occupied <= 1'b0;
      stored   <= {DW{1'b0}};
    end else if( push ) begin
      occupied <= 1'b1;
      stored   <= ( TICKS ) ? ( wr_data ) : ( input_q );
    end else if( pop ) begin
      occupied <= 1'b0;
    end
  end

  always @(*) begin : check_transfer
    // Each transfer is already qualified by its own domain's reset.
    if( push ) begin
      p_no_overflow: assert ( ( !occupied ) || pop );
    end
    if( pop ) begin
      p_no_underflow: assert ( occupied );
      if( occupied ) begin
        p_data: assert ( consumed == stored );
      end
    end
    if( act_w && act_r ) begin
      c_full:    cover ( occupied );
      c_tracked: cover ( occupied && pop );
    end
  end
endmodule : ofcdc_slot
