// SPDX-License-Identifier: Apache-2.0
// Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
// A structural loop that disappears after folding the constant feature input.
module loop_equiv(
    input  logic clk, rst_n, feature_en, gain, en, done,
    output logic q
);
    logic prediction, prediction_ff;
    logic next_tx, tx_ren, rx_ren, ren;
    always_comb begin
        prediction = prediction_ff;
        if (!feature_en)
            prediction = 1;
        else if (!ren)
            prediction = prediction_ff;
        else if (gain)
            prediction = 1;
        else
            prediction = 0;
    end
    assign next_tx = !prediction;
    always_comb begin
        if (!en || !done) tx_ren = 0;
        else if (next_tx) tx_ren = 1;
        else tx_ren = 0;
    end
    always_comb begin
        if (!en) rx_ren = 0;
        else if (!next_tx) rx_ren = 1;
        else rx_ren = 0;
    end
    assign ren = tx_ren || rx_ren;
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            prediction_ff <= 0;
            q <= 0;
        end else begin
            prediction_ff <= prediction;
            q <= prediction_ff;
        end
endmodule

module top(
    input  logic clk, rst_n, gain, en, done,
    output logic q
);
    loop_equiv u(
        .clk(clk), .rst_n(rst_n), .feature_en(0), .gain(gain),
        .en(en), .done(done), .q(q)
    );
endmodule
