// SPDX-License-Identifier: Apache-2.0
// Compare consecutive accepted transfers inside a repeat interval.
module ofcdc_rv_repeat #(
  parameter WIDTH = 1
) (
  input             clk_i,      // Sampling clock
  input             rst_i,      // Cancel the comparison
  input             start_i,    // New command, ignore this edge
  input             repeat_i,   // Sample only in the requested mode
  input             valid_i,    // Offer present
  input             ready_i,    // Offer accepted
  input [WIDTH-1:0] data_i      // Field expected to repeat
);
  reg             seen;
  reg             pair;
  reg             mismatch;
  reg [WIDTH-1:0] previous;

  always @( posedge clk_i or posedge rst_i ) begin : sample_reg
    if( rst_i ) begin
      seen     <= 1'b0;
      pair     <= 1'b0;
      mismatch <= 1'b0;
      previous <= {WIDTH{1'b0}};
    end else begin
      pair     <= 1'b0;
      mismatch <= 1'b0;
      if( start_i || ( !repeat_i ) ) begin
        seen <= 1'b0;
      end else if( valid_i && ready_i ) begin
        seen     <= 1'b1;
        previous <= data_i;
        pair     <= seen;
        mismatch <= seen && ( previous != data_i );
      end
    end
  end

  always @(*) begin : check_sample
    if( !rst_i ) begin
      p_repeat: assert ( !mismatch );
      c_accept: cover ( seen );
      c_pair:   cover ( pair );
    end
  end
endmodule : ofcdc_rv_repeat
