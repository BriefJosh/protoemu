`default_nettype none
`timescale 1ns / 1ps
// Testbench wrapper: instantiates the chip. Run with PLUSARGS=+waves to write tb.fst.
module tb ();
  initial if ($test$plusargs("waves")) begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
  end
  reg clk, rst_n, ena;
  reg [7:0] ui_in, uio_in;
  wire [7:0] uo_out, uio_out, uio_oe;
  tt_um_briefjosh_protoemu user_project (
      .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));
endmodule
