`default_nettype none
// Shares eight protocol pins between two cores and synchronises every input.
module pins (
    input  wire        clk,
    input  wire        rst,
    input  wire [23:0] cfg,       // {loopback, open_drain, owner}, one bit per pin in each byte
    input  wire [15:0] core_out,  // {core1, core0}
    input  wire [15:0] core_oe,
    input  wire [7:0]  pad_in,
    output wire [7:0]  pad_out,
    output wire [7:0]  pad_oe,
    input  wire [4:0]  extra_in,
    output wire [12:0] sampled    // {extra_in, protocol pins}
);
  wire [7:0] owner = cfg[7:0];
  wire [7:0] od    = cfg[15:8];
  wire [7:0] loopb = cfg[23:16];
  wire [7:0] pull  = (core_oe[7:0] & ~core_out[7:0]) | (core_oe[15:8] & ~core_out[15:8]);
  wire [7:0] pp_out = (owner & core_out[15:8]) | (~owner & core_out[7:0]);
  wire [7:0] pp_oe  = (owner & core_oe[15:8])  | (~owner & core_oe[7:0]);
  assign pad_oe  = (od & pull) | (~od & pp_oe);
  assign pad_out = ~od & pp_out;  // an open-drain pin only ever outputs low
  wire [7:0] resolved = pad_out | ~pad_oe;  // an undriven pin reads high
  reg [12:0] s1, s2;
  always @(posedge clk or posedge rst) begin
    if (rst) begin
      s1 <= 13'h1FFF; s2 <= 13'h1FFF;
    end else begin
      s1 <= {extra_in, (loopb & resolved) | (~loopb & pad_in)};
      s2 <= s1;
    end
  end
  assign sampled = s2;
`ifdef FORMAL
`include "pins_props.vh"
`endif
endmodule
