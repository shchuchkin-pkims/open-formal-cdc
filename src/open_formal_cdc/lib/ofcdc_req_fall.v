// SPDX-License-Identifier: Apache-2.0
// Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
// GenBuf receiver handshake R0.4: an acknowledge clears the request on the next edge.
module ofcdc_req_fall (
  input clk,
  input act,
  input req,
  input ack_s
);
  reg prev_req, prev_ack;
  reg valid = 1'b0;
  always @(posedge clk) begin
    prev_req <= req;
    prev_ack <= ack_s;
    valid    <= act;
  end
  always @(*)
    if (valid && act) begin
      if (prev_ack) p_fall: assert (!req);
      c_ack: cover (prev_ack);
      c_req: cover (req != prev_req);
    end
endmodule
