// SPDX-License-Identifier: Apache-2.0
// One outstanding word, toggle request and synchronized acknowledgement.
// STYLE: 0 mux, 1 sum of products, 2 XOR feedback, 3 De Morgan.
// FAULT: 1 corrupt MSB while pending, 2 relaunch early, 3 split enable,
//        4 permute source bits, 5 bypass request synchronizer.
module channel #(parameter int STYLE = 0, parameter int FAULT = 0) (
    input logic send_clk, recv_clk, send_rst_n, recv_rst_n,
    input logic push, input logic [7:0] payload,
    output logic [7:0] received
);
    logic [7:0] word;
    logic phase, meta, sync, seen, response, back_meta, back;
    wire capture = (FAULT == 5 ? phase : sync) != seen;
    wire [7:0] mask = {8{capture}} ^ (FAULT == 3 ? 8'h80 : 8'h00);
    wire [7:0] bus = FAULT == 4 ? {word[0], word[6:1], word[7]} : word;

    always_ff @(posedge send_clk or negedge send_rst_n)
        if (!send_rst_n) begin
            phase <= 0;
            word <= 0;
            back_meta <= 0;
            back <= 0;
        end else begin
            back_meta <= response;
            back <= back_meta;
            if (push && (FAULT == 2 || phase == back)) begin
                phase <= ~phase;
                word <= payload;
            end else if (FAULT == 1 && push) begin
                word <= word ^ 8'h80;
            end
        end

    always_ff @(posedge recv_clk or negedge recv_rst_n)
        if (!recv_rst_n) begin
            meta <= 0;
            sync <= 0;
            seen <= 0;
            response <= 0;
            received <= 0;
        end else begin
            meta <= phase;
            sync <= meta;
            seen <= FAULT == 5 ? phase : sync;
            if (capture) response <= sync;
            if (STYLE == 1)
                received <= (mask & bus) | (~mask & received);
            else if (STYLE == 2)
                received <= received ^ (mask & (bus ^ received));
            else if (STYLE == 3)
                received <= ~(~(mask & bus) & ~(~mask & received));
            else if (capture)
                received <= bus;
        end
endmodule
