// SPDX-License-Identifier: Apache-2.0
// data_bus_synchro requires external storage for the source word.
module bus_adapter (
  input  logic       aclk_i,
  input  logic       arstn_i,
  input  logic       aclk_o,
  input  logic       arstn_o,
  input  logic       offer,
  input  logic [7:0] payload,
  output wire        ready,
  output wire        valid,
  output wire  [7:0] tdata_o
);
  logic [7:0] held;
  wire        accept;

  assign accept = offer && ready;
  always_ff @( posedge aclk_i or negedge arstn_i ) begin : hold_reg
    if( !arstn_i ) begin
      held <= 8'h00;
    end else if( accept ) begin
      held <= payload;
    end
  end

  data_bus_synchro u_bus (
    .aclk_i   ( aclk_i ),
    .arstn_i  ( arstn_i ),
    .aclk_o   ( aclk_o ),
    .arstn_o  ( arstn_o ),
    .tvalid_i ( accept ),
    .tready_i ( ready ),
    .tdata_i  ( held ),
    .tvalid_o ( valid ),
    .tdata_o  ( tdata_o )
  );
endmodule : bus_adapter
