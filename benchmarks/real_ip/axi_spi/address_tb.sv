// SPDX-License-Identifier: Apache-2.0
// Paired SPI commands with backpressure on the first AXI address.
module address_tb;
  timeunit 1ns;
  timeprecision 1ps;

  localparam [31:0] FIRST  = 32'h0000_1000;
  localparam [31:0] SECOND = 32'h0000_2000;

  bit          clk_axi;
  bit          clk_spi;
  bit          rst_n;
  bit          cs = 1'b1;
  bit          sdi;
  bit          b_valid;
  bit          pending;
  bit          stalled;
  logic [31:0] held;
  wire         aw_valid;
  wire         aw_ready;
  wire  [31:0] aw_addr;
  wire         w_valid;
  wire  [63:0] w_data;
  wire  [7:0]  w_strb;
  wire         b_ready;

  int unsigned half_period;
  int unsigned gap;
  int unsigned delay_cycles;
  int unsigned wrap_case;
  bit          change_byte;
  int unsigned waits;
  int unsigned addresses;
  int unsigned words;
  int unsigned responses;
  int unsigned violations;

  always #5 clk_axi = !clk_axi;

  initial begin : spi_clock
    if( !$value$plusargs( "half=%d", half_period ) ) begin
      half_period = 8;
    end
    if( half_period == 0 ) begin
      $fatal( 1, "zero SPI half period" );
    end
    forever begin
      repeat( half_period ) begin
        #1;
      end
      clk_spi = !clk_spi;
    end
  end

  assign aw_ready = waits >= delay_cycles;

  axi_spi_slave dut (
    .axi_aclk            ( clk_axi   ),
    .axi_aresetn         ( rst_n     ),
    .spi_sclk            ( clk_spi   ),
    .spi_cs              ( cs        ),
    .spi_sdi0            ( sdi       ),
    .spi_sdi1            ( 1'b0      ),
    .spi_sdi2            ( 1'b0      ),
    .spi_sdi3            ( 1'b0      ),
    .test_mode           ( 1'b0      ),
    .axi_master_aw_valid ( aw_valid  ),
    .axi_master_aw_ready ( aw_ready  ),
    .axi_master_aw_addr  ( aw_addr   ),
    .axi_master_w_valid  ( w_valid   ),
    .axi_master_w_ready  ( 1'b1      ),
    .axi_master_w_data   ( w_data    ),
    .axi_master_w_strb   ( w_strb    ),
    .axi_master_b_valid  ( b_valid   ),
    .axi_master_b_ready  ( b_ready   ),
    .axi_master_b_id     ( '0        ),
    .axi_master_b_resp   ( '0        ),
    .axi_master_b_user   ( '0        ),
    .axi_master_ar_ready ( 1'b1      ),
    .axi_master_r_valid  ( 1'b0      ),
    .axi_master_r_data   ( '0        ),
    .axi_master_r_last   ( 1'b0      ),
    .axi_master_r_resp   ( '0        ),
    .axi_master_r_id     ( '0        ),
    .axi_master_r_user   ( '0        )
  );

  task automatic send( input logic [31:0] value, input int bits );
    for( int i = bits - 1; i >= 0; i-- ) begin
      sdi = value[i];
      @( negedge clk_spi );
    end
  endtask : send

  task automatic write_word( input logic [31:0] addr,
                             input logic [31:0] data );
    cs = 1'b0;
    send( 32'h02, 8 );
    send( addr, 32 );
    send( data, 32 );
    cs = 1'b1;
  endtask : write_word

  task automatic write_reg( input logic [7:0] cmd,
                            input logic [7:0] value );
    cs = 1'b0;
    send( {24'b0, cmd}, 8 );
    send( {24'b0, value}, 8 );
    cs = 1'b1;
    repeat( gap ) @( negedge clk_spi );
  endtask : write_reg

  // Sample the conditional reload inputs immediately before the AXI edge.
`ifdef OFCDC_FLATTENED
  wire        advance = dut.\u_axiplug.incr_addr_w ;
  wire [15:0] count   = dut.\u_axiplug.tx_counter ;
`else
  wire        advance = dut.u_axiplug.incr_addr_w;
  wire [15:0] count   = dut.u_axiplug.tx_counter;
`endif

  always @( posedge clk_axi ) begin : sample_inputs
    if( rst_n && ( wrap_case == 1 ) && ( ( aw_valid && aw_ready ) ||
        w_valid ) ) begin
      $display( "edge=%0d cs=%b base=%h len=%h load=%b inc=%b n=%h",
                $time, cs, dut.ctrl_addr, dut.wrap_length,
                dut.addr_valid_sync, advance, count );
    end
  end

  always @( posedge clk_axi ) begin : monitor
    if( rst_n ) begin
      if( stalled && ( ( aw_valid !== 1'b1 ) || ( aw_addr !== held ) ) ) begin
        $display( "changed_ns=%0d old=%h new=%h", $time, held, aw_addr );
        violations <= violations + 1;
      end
      stalled <= aw_valid && ( !aw_ready );
      held    <= aw_addr;
      if( aw_valid && ( !aw_ready ) ) begin
        waits <= waits + 1;
      end
      if( aw_valid && aw_ready ) begin
        if( pending || b_valid ) begin
          $fatal( 1, "unexpected outstanding address" );
        end
        $display( "aw=%0d addr=%h ns=%0d", addresses, aw_addr, $time );
        addresses <= addresses + 1;
        pending   <= 1'b1;
      end
      if( w_valid ) begin
        if( !pending ) begin
          $fatal( 1, "no accepted write address" );
        end
        $display( "w=%0d data=%h strb=%h", words, w_data, w_strb );
        words   <= words + 1;
        pending <= 1'b0;
        b_valid <= 1'b1;
      end else if( b_valid && b_ready ) begin
        responses <= responses + 1;
        b_valid   <= 1'b0;
      end
    end
  end

  initial begin : stimulus
    if( !$value$plusargs( "delay=%d", delay_cycles ) ) begin
      delay_cycles = 0;
    end
    if( !$value$plusargs( "gap=%d", gap ) ) begin
      gap = 8;
    end
    if( !$value$plusargs( "wrap=%d", wrap_case ) ) begin
      wrap_case = 0;
    end
    change_byte = $test$plusargs( "change" );
    repeat( 6 ) @( negedge clk_axi );
    rst_n = 1'b1;
    repeat( 3 ) @( negedge clk_spi );
    if( wrap_case == 0 ) begin
      write_word( FIRST, 32'h1357_9bdf );
      repeat( gap ) @( negedge clk_spi );
      write_word( SECOND, 32'h2468_ace0 );
    end else begin
      if( wrap_case == 1 ) begin
        // Keep this length unchanged for the whole two-word transfer.
        write_reg( 8'h20, {7'b0, change_byte} );
      end else if( wrap_case == 3 ) begin
        write_reg( 8'h20, 8'h01 );
        write_reg( 8'h30, 8'h01 );
      end
      cs = 1'b0;
      send( 32'h02, 8 );
      send( FIRST, 32 );
      send( 32'h1357_9bdf, 32 );
      send( 32'h2468_ace0, 32 );
      cs = 1'b1;
      if( wrap_case == 1 ) begin
        $display( "release_ns=%0d", $time );
      end
      repeat( gap ) @( negedge clk_spi );
      if( wrap_case == 2 ) begin
        write_reg( 8'h20, {7'b0, change_byte} );
      end else if( wrap_case == 3 ) begin
        write_reg( 8'h30, {7'b0, !change_byte} );
      end
    end
    repeat( delay_cycles + 40 ) @( negedge clk_axi );
    if( ( addresses != 2 ) || ( words != 2 ) || ( responses != 2 ) ) begin
      $fatal( 1, "missing or extra transfer" );
    end
    $display( "waits=%0d violations=%0d", waits, violations );
    $finish;
  end
endmodule : address_tb
