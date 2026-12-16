// SPDX-License-Identifier: Apache-2.0
// A stalled offer must persist through the accepting edge.
module ofcdc_rv_hold #(
  parameter WIDTH = 1
) (
  input             clk_i,    // Sampling clock
  input             rst_i,    // Cancel the outstanding obligation
  input             valid_i,  // Source offers a transfer
  input             ready_i,  // Receiver accepts the transfer
  input [WIDTH-1:0] data_i    // Payload or address
);
  reg             stalled;
  reg [WIDTH-1:0] held;
  reg             withdrawn;
  reg             changed;
  reg             resumed;

  // Use sampled flags so ticks and clk2ff check the same clocked events.
  always @( posedge clk_i or posedge rst_i ) begin : sample_reg
    if( rst_i ) begin
      stalled   <= 1'b0;
      held      <= {WIDTH{1'b0}};
      withdrawn <= 1'b0;
      changed   <= 1'b0;
      resumed   <= 1'b0;
    end else begin
      stalled   <= valid_i && ( !ready_i );
      held      <= data_i;
      withdrawn <= stalled && ( !valid_i );
      changed   <= stalled && valid_i && ( data_i != held );
      resumed   <= stalled && valid_i && ready_i && ( data_i == held );
    end
  end

  always @(*) begin : check_sample
    if( !rst_i ) begin
      p_valid:  assert ( !withdrawn );
      p_hold:   assert ( !changed );
      c_stall:  cover ( stalled );
      c_resume: cover ( resumed );
    end
  end
endmodule : ofcdc_rv_hold
