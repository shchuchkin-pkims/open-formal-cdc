// SPDX-License-Identifier: Apache-2.0
// Two independent producers and stalled receivers. All stimuli change
// away from sampling edges. The two clocks never share an edge.
module recovery_tb;
  timeunit 1ns;
  timeprecision 1ps;

  bit         tck;
  bit         clk;
  bit         trst_n;
  bit         rst_n;
  bit         clear;
  bit         req_send;
  bit         rsp_send;
  bit         take;
  bit         started;
  bit [40:0]  req_i;
  bit [33:0]  rsp_i;
  wire [40:0] req_o;
  wire [33:0] rsp_o;
  wire        req_ready;
  wire        rsp_ready;
  wire        req_valid;
  wire        rsp_valid;
  wire        core_reset_n;
  integer     ha;
  integer     hb;
  integer     phase;
  integer     kind;
  integer     stalled;

  dmi_cdc dut (
    .tck_i                ( tck ),
    .trst_ni              ( trst_n ),
    .jtag_dmi_req_i       ( req_i ),
    .jtag_dmi_ready_o     ( req_ready ),
    .jtag_dmi_valid_i     ( req_send ),
    .jtag_dmi_cdc_clear_i ( clear ),
    .jtag_dmi_resp_o      ( rsp_o ),
    .jtag_dmi_valid_o     ( rsp_valid ),
    .jtag_dmi_ready_i     ( take ),
    .clk_i                ( clk ),
    .rst_ni               ( rst_n ),
    .core_dmi_rst_no      ( core_reset_n ),
    .core_dmi_req_o       ( req_o ),
    .core_dmi_valid_o     ( req_valid ),
    .core_dmi_ready_i     ( take ),
    .core_dmi_resp_i      ( rsp_i ),
    .core_dmi_ready_o     ( rsp_ready ),
    .core_dmi_valid_i     ( rsp_send )
  );

  initial begin : clocks
    if( !$value$plusargs( "HA=%d", ha ) ||
        !$value$plusargs( "HB=%d", hb ) ||
        !$value$plusargs( "PHASE=%d", phase ) ) begin
      $fatal( 1, "missing clocks" );
    end
    if( ha <= 0 || hb <= 0 || phase <= 0 ||
        ha % 2 != 0 || hb % 2 != 0 || phase % 2 != 1 ) begin
      $fatal( 1, "expected even half-periods and odd offset" );
    end
    fork
      forever #( ha ) tck = !tck;
      begin
        #( phase );
        forever #( hb ) clk = !clk;
      end
    join
  end

  always @( posedge tck ) begin : observe_a
    if( started && ( !trst_n ) ) begin
      $display( "E %0d jtag_reset 1", $time );
    end
    if( trst_n ) begin
      if( clear ) begin
        $display( "E %0d clear 1", $time );
      end
      if( clear && req_send ) begin
        $fatal( 1, "unexpected offer during clear" );
      end
      if( req_send && req_ready ) begin
        $display( "E %0d req_in %h", $time, req_i );
      end
      if( rsp_valid && take ) begin
        $display( "E %0d rsp_out %h", $time, rsp_o );
      end
    end
  end

  always @( posedge clk ) begin : observe_b
    if( started && ( !rst_n ) ) begin
      $display( "E %0d core_reset 1", $time );
    end
    if( rst_n ) begin
      if( rsp_send && rsp_ready ) begin
        $display( "E %0d rsp_in %h", $time, rsp_i );
      end
      if( req_valid && take ) begin
        $display( "E %0d req_out %h", $time, req_o );
      end
    end
  end

  task automatic offer(
    input logic [40:0] req_word,
    input logic [33:0] rsp_word
  );
    fork
      begin
        @( negedge tck );
        req_i    = req_word;
        req_send = 1'b1;
        do @( posedge tck ); while( req_ready !== 1'b1 );
        @( negedge tck );
        req_send = 1'b0;
      end
      begin
        @( negedge clk );
        rsp_i    = rsp_word;
        rsp_send = 1'b1;
        do @( posedge clk ); while( rsp_ready !== 1'b1 );
        @( negedge clk );
        rsp_send = 1'b0;
      end
    join
  endtask

  initial begin : stimulus
    if( !$value$plusargs( "KIND=%d", kind ) ||
        !$value$plusargs( "STALLED=%d", stalled ) ) begin
      $fatal( 1, "missing scenario" );
    end
    repeat( 5 ) @( negedge tck );
    trst_n = 1'b1;
    rst_n  = 1'b1;
    started = 1'b1;
    repeat( 200 ) @( negedge tck );
    offer( 41'h101_aabb_ccdd, 34'h2_1122_3344 );
    if( stalled != 0 ) begin
      wait( req_valid && rsp_valid );
      repeat( 3 ) @( negedge tck );
    end
    if( kind == 3 ) begin
      @( negedge clk );
    end else begin
      @( negedge tck );
    end
    $display( "E %0d before %b%b", $time, req_valid, rsp_valid );
    case( kind )
      0: @( negedge tck );
      1: begin
        clear = 1'b1;
        @( negedge tck );
        clear = 1'b0;
      end
      2: begin
        trst_n = 1'b0;
        repeat( 4 ) @( negedge tck );
        trst_n = 1'b1;
      end
      3: begin
        rst_n = 1'b0;
        repeat( 4 ) @( negedge clk );
        rst_n = 1'b1;
      end
      default: $fatal( 1, "unknown scenario" );
    endcase
    repeat( 200 ) @( negedge tck );
    $display( "E %0d resume %b%b", $time, req_valid, rsp_valid );
    take = 1'b1;
    repeat( 32 ) @( negedge tck );
    offer( 41'h002_3344_5566, 34'h1_7788_99aa );
    offer( 41'h1fc_0123_4567, 34'h3_fedc_ba98 );
    repeat( 48 ) @( negedge tck );
    $display( "E %0d done %b%b", $time, req_valid, rsp_valid );
    $finish;
  end

  initial begin : watchdog
    #30000;
    $fatal( 1, "simulation did not complete" );
  end
endmodule : recovery_tb
