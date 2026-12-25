`default_nettype none
// Four-entry, 32-bit queue. Pushes when full and pops when empty are ignored.
module fifo (
    input  wire        clk,
    input  wire        rst,       // asynchronous
    input  wire        flush,     // empties the queue
    input  wire        push,
    input  wire [31:0] din,
    input  wire        pop,
    output wire [31:0] dout,
    output reg  [2:0]  level,
    output wire        empty,
    output wire        full
);
  reg [31:0] mem [0:3];
  reg [1:0] rp, wp;
  assign empty = (level == 3'd0);
  assign full  = level[2];
  assign dout  = mem[rp];
  wire do_push = push && !full;
  wire do_pop  = pop && !empty;
  always @(posedge clk) if (do_push) mem[wp] <= din;
  always @(posedge clk or posedge rst) begin
    if (rst) begin
      rp <= 0; wp <= 0; level <= 0;
    end else if (flush) begin
      rp <= 0; wp <= 0; level <= 0;
    end else begin
      if (do_push) wp <= wp + 2'd1;
      if (do_pop)  rp <= rp + 2'd1;
      level <= level + {2'b0, do_push} - {2'b0, do_pop};
    end
  end
`ifdef FORMAL
`include "fifo_props.vh"
`endif
endmodule
