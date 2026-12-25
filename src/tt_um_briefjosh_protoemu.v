/*
 * Copyright (c) 2026 Benedictus Josh Christian
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
// Tiny Tapeout top level: wiring only. NCORES is 1 for the trial layout and 2 for the final chip.
module tt_um_briefjosh_protoemu #(parameter NCORES = 1) (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
  reg [1:0] rst_s;
  // Reset starts at once and ends on a clock edge. It drives the flip-flops' own reset pins.
  always @(posedge clk or negedge rst_n) if (!rst_n) rst_s <= 2'b11; else rst_s <= {rst_s[0], 1'b0};
  wire rst = rst_s[1];

  reg [31:0] now;
  always @(posedge clk or posedge rst) if (rst) now <= 0; else now <= now + 32'd1;

  wire [23:0] cfg;
  wire [1:0]  ctl_wr, running, trap, flag, marker, err;
  wire        ctl_run, ctl_restart;
  wire [1:0]  h_en;
  wire        h_we;
  wire [8:0]  h_addr;
  wire [31:0] h_wdata, h_rx;
  wire [63:0] m_rdata, tx_data;
  wire [1:0]  rx_push, tx_pop;
  wire [5:0]  rx_level, tx_level;
  wire [15:0] c_out, c_oe;
  wire [1:0]  m_en, m_we;
  wire [17:0] m_addr;
  wire [63:0] m_wdata;
  wire [12:0] sampled;

  host u_host (
      .clk(clk), .rst(rst), .sck_i(ui_in[0]), .mosi_i(ui_in[1]), .cs_n_i(ui_in[2]), .miso(uo_out[0]),
      .cfg(cfg), .ctl_wr(ctl_wr), .ctl_run(ctl_run), .ctl_restart(ctl_restart), .running(running), .trap(trap),
      .mem_en(h_en), .mem_we(h_we), .mem_addr(h_addr), .mem_wdata(h_wdata), .mem_rdata(m_rdata),
      .rx_push(rx_push), .rx_data(h_rx), .rx_level(rx_level),
      .tx_pop(tx_pop), .tx_data(tx_data), .tx_level(tx_level), .err(err));

  pins u_pins (
      .clk(clk), .rst(rst), .cfg(cfg), .core_out(c_out), .core_oe(c_oe),
      .pad_in(uio_in), .pad_out(uio_out), .pad_oe(uio_oe), .extra_in(ui_in[7:3]), .sampled(sampled));

  // The memories sit outside the loop so that src/config.json can name them without brackets.
  imem u_mem0 (.clk(clk), .en(m_en[0]), .we(m_we[0]), .addr(m_addr[8:0]), .wdata(m_wdata[31:0]), .rdata(m_rdata[31:0]));
  generate
    if (NCORES > 1) begin : two
      imem u_mem1 (.clk(clk), .en(m_en[1]), .we(m_we[1]), .addr(m_addr[17:9]), .wdata(m_wdata[63:32]), .rdata(m_rdata[63:32]));
    end else begin : one
      assign m_rdata[63:32] = 32'd0;
      wire _unused_mem = &{m_en[1], m_we[1], m_addr[17:9], m_wdata[63:32], 1'b0};
    end
  endgenerate

  genvar g;
  generate
    for (g = 0; g < 2; g = g + 1) begin : gc
      if (g < NCORES) begin : on
        wire        en, we, rx_empty, tx_full, rx_pop, tx_push;
        wire [8:0]  ad;
        wire [31:0] wd, rxq, txq;
        wire        flush = ctl_wr[g] && ctl_restart;
        core u_core (
            .clk(clk), .rst(rst), .ctl_wr(ctl_wr[g]), .ctl_run(ctl_run), .ctl_restart(ctl_restart),
            .running(running[g]), .trap(trap[g]),
            .mem_en(en), .mem_we(we), .mem_addr(ad), .mem_wdata(wd), .mem_rdata(m_rdata[32*g +: 32]),
            .now(now), .pin_in({flag[1-g], sampled}), .pin_out(c_out[8*g +: 8]), .pin_oe(c_oe[8*g +: 8]),
            .flag(flag[g]), .marker(marker[g]),
            .rx_data(rxq), .rx_empty(rx_empty), .rx_pop(rx_pop), .tx_data(txq), .tx_full(tx_full), .tx_push(tx_push));
        assign m_en[g] = running[g] ? en : h_en[g];
        assign m_we[g] = running[g] ? we : h_we;
        assign m_addr[9*g +: 9] = running[g] ? ad : h_addr;
        assign m_wdata[32*g +: 32] = running[g] ? wd : h_wdata;
        /* verilator lint_off PINCONNECTEMPTY */
        fifo u_rx (
            .clk(clk), .rst(rst), .flush(flush), .push(rx_push[g]), .din(h_rx), .pop(rx_pop), .dout(rxq),
            .level(rx_level[3*g +: 3]), .empty(rx_empty), .full());
        fifo u_tx (
            .clk(clk), .rst(rst), .flush(flush), .push(tx_push), .din(txq), .pop(tx_pop[g]), .dout(tx_data[32*g +: 32]),
            .level(tx_level[3*g +: 3]), .empty(), .full(tx_full));
        /* verilator lint_on PINCONNECTEMPTY */
      end else begin : off
        assign running[g] = 1'b0;
        assign trap[g] = 1'b0;
        assign flag[g] = 1'b0;
        assign marker[g] = 1'b0;
        assign c_out[8*g +: 8] = 8'd0;
        assign c_oe[8*g +: 8] = 8'd0;
        assign m_en[g] = 1'b0;
        assign m_we[g] = 1'b0;
        assign m_addr[9*g +: 9] = 9'd0;
        assign m_wdata[32*g +: 32] = 32'd0;
        assign tx_data[32*g +: 32] = 32'd0;
        assign rx_level[3*g +: 3] = 3'd0;
        assign tx_level[3*g +: 3] = 3'd0;
      end
    end
  endgenerate

  assign uo_out[1]   = (|tx_level) || (|err);
  assign uo_out[3:2] = marker;
  assign uo_out[5:4] = running;
  assign uo_out[7:6] = err;
  wire _unused = &{ena, 1'b0};
endmodule
