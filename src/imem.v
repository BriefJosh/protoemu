`default_nettype none
// 512 x 32 program and data memory. Read data appears one clock after the address and holds until the next access.
// A_REN is always high, so a write also puts the written word on the output. This keeps a slow net off the macro.
module imem (
    input  wire        clk,
    input  wire        en,
    input  wire        we,
    input  wire [8:0]  addr,
    input  wire [31:0] wdata,
    output wire [31:0] rdata
);
  RM_IHPSG13_1P_512x32_c2_bm_bist sram (
      .A_CLK(clk), .A_MEN(en), .A_WEN(we), .A_REN(1'b1),
      .A_ADDR(addr), .A_DIN(wdata), .A_DLY(1'b1), .A_DOUT(rdata), .A_BM(32'hFFFFFFFF),
      .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR(9'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0)
  );
endmodule
