`default_nettype none
// One protocol core. See docs/isa.md for the instruction set and the timing contract.
module core (
    input  wire        clk,
    input  wire        rst,
    input  wire        ctl_wr,       // one-clock pulse: ctl_run and ctl_restart are valid
    input  wire        ctl_run,
    input  wire        ctl_restart,
    output reg         running,
    output reg         trap,         // one-clock pulse on an illegal instruction
    output reg         mem_en,
    output reg         mem_we,
    output reg  [8:0]  mem_addr,
    output wire [31:0] mem_wdata,
    input  wire [31:0] mem_rdata,
    input  wire [31:0] now,
    input  wire [13:0] pin_in,       // {other core's flag, five extra inputs, eight protocol pins}
    output reg  [7:0]  pin_out,
    output reg  [7:0]  pin_oe,
    output reg         flag,
    output reg         marker,
    input  wire [31:0] rx_data,      // host-to-core queue
    input  wire        rx_empty,
    output wire        rx_pop,
    output wire [31:0] tx_data,      // core-to-host queue
    input  wire        tx_full,
    output wire        tx_push
);
  localparam HALT=5'h00, LDI=5'h01, LUI=5'h02, ADD=5'h03, SUB=5'h04, AND=5'h05, OR=5'h06, XOR=5'h07,
             SHL=5'h08, SHR=5'h09, LD=5'h0A, ST=5'h0B, JMP=5'h0C, JAL=5'h0D, JR=5'h0E, BR=5'h0F,
             DJNZ=5'h10, BC=5'h11, PIN=5'h12, OUT=5'h13, IN=5'h14, WAIT=5'h15, TSET=5'h16, TADD=5'h17,
             WAITT=5'h18, NOW=5'h19, PUSH=5'h1A, PULL=5'h1B, FLAG=5'h1C, PINS=5'h1D, WCHG=5'h1E;

  reg [31:0] ir;
  reg        ir_v;      // ir holds an instruction to execute
  reg        mem_ph;    // second clock of LD/ST, also used to refetch when starting
  reg        ld_wb;     // that second clock writes a loaded word
  reg [2:0]  ld_rd;
  reg [8:0]  npc;       // next address to fetch
  reg        fresh;     // start at word 0 on the next run
  reg        stop;      // host asked the core to halt
  reg        first;     // first clock of the current instruction
  reg        cflag;
  reg [31:0] deadline;
  reg [13:0] prev_in;
  reg [31:0] r [0:7];

  wire [4:0]  op   = ir[31:27];
  wire [2:0]  rd   = ir[26:24];
  wire [1:0]  mode = ir[17:16];
  wire [15:0] imm  = ir[15:0];
  wire uses_rd = (op==LUI) || (op==DJNZ) || (op==OUT) || (op==IN) || (op==PUSH) || (op==WCHG);
  wire [31:0] a = r[uses_rd ? rd : ir[23:21]];
  wire [31:0] b = r[(op==ST) ? rd : ir[20:18]];
  wire [31:0] simm = {{16{imm[15]}}, imm};
  wire [31:0] src2 = mode[0] ? simm : b;
  wire [31:0] ea   = a + simm;
  wire [31:0] dec  = a - 32'd1;

  wire exec = running && ir_v && !mem_ph;

  // Waiting
  wire [31:0] tdiff = now - deadline;
  wire reached  = !tdiff[31];
  wire [15:0] in16 = {2'b11, pin_in};
  wire [15:0] pv16 = {2'b11, prev_in};
  wire pv = in16[imm[3:0]];
  wire pp = pv16[imm[3:0]];
  reg  wait_met;
  always @(*) case (mode)
    2'd0: wait_met = !pv;
    2'd1: wait_met = pv;
    2'd2: wait_met = !first && pv && !pp;
    default: wait_met = !first && !pv && pp;
  endcase
  wire chg_met = |((pin_in ^ a[13:0]) & imm[13:0]);
  reg stall;
  always @(*) case (op)
    WAIT:  stall = !(wait_met || (imm[5] && reached));
    WCHG:  stall = !(chg_met || (imm[14] && reached));
    WAITT: stall = !reached;
    PUSH:  stall = !mode[0] && tx_full;
    PULL:  stall = !mode[0] && rx_empty;
    default: stall = 1'b0;
  endcase
  wire go = exec && !stall;
  assign tx_push = go && (op==PUSH) && !tx_full;
  assign rx_pop  = go && (op==PULL) && !rx_empty;
  assign tx_data = a;

  // Branching
  reg taken;
  always @(*) case (op)
    JMP, JAL, JR: taken = 1'b1;
    BR: case (mode)
      2'd0: taken = (a == 0);
      2'd1: taken = (a != 0);
      2'd2: taken = a[31];
      default: taken = !a[31];
    endcase
    DJNZ: taken = (dec != 0);
    BC:   taken = (cflag == mode[0]);
    default: taken = 1'b0;
  endcase
  wire [8:0] target = (op==JR) ? a[8:0] : imm[8:0];
  wire is_mem  = (op==LD) || (op==ST);
  wire is_stop = (op==HALT) || (op==5'h1F);

  // Memory port
  assign mem_wdata = b;
  always @(*) begin
    mem_en = 1'b0; mem_we = 1'b0; mem_addr = npc;
    if (running) begin
      if (mem_ph || !ir_v) mem_en = 1'b1;
      else if (go) begin
        mem_en = 1'b1;
        if (is_mem) begin mem_addr = ea[8:0]; mem_we = (op==ST); end
        else if (taken) mem_addr = target;
      end
    end
  end

  // Register write-back
  reg        wen;
  reg [2:0]  waddr;
  reg [31:0] wval;
  always @(*) begin
    wen = go; waddr = rd; wval = 32'd0;
    case (op)
      LDI:  wval = {16'd0, imm};
      LUI:  wval = {imm, a[15:0]};
      ADD:  wval = a + src2;
      SUB:  wval = a - src2;
      AND:  wval = a & src2;
      OR:   wval = a | src2;
      XOR:  wval = a ^ src2;
      SHL:  wval = a << src2[4:0];
      SHR:  wval = a >> src2[4:0];
      JAL:  wval = {23'd0, npc - 9'd1};
      DJNZ: wval = dec;
      OUT:  wval = imm[4] ? {a[30:0], 1'b0} : {1'b0, a[31:1]};
      IN:   wval = imm[4] ? {a[30:0], pv} : {pv, a[31:1]};
      NOW:  wval = now;
      PULL: begin wval = rx_data; wen = go && !rx_empty; end
      PINS, WCHG: wval = {18'd0, pin_in};
      default: wen = 1'b0;
    endcase
    if (running && mem_ph) begin
      wen = ld_wb; waddr = ld_rd; wval = mem_rdata;
    end
  end

  integer i;
  always @(posedge clk or posedge rst) begin
    if (rst) begin
      prev_in <= 14'd0; trap <= 1'b0;
      running <= 0; ir <= 0; ir_v <= 0; mem_ph <= 0; ld_wb <= 0; ld_rd <= 0; npc <= 0; fresh <= 1;
      stop <= 0; first <= 1; cflag <= 0; deadline <= 0; pin_out <= 0; pin_oe <= 0; flag <= 0; marker <= 0;
      for (i = 0; i < 8; i = i + 1) r[i] <= 32'd0;
    end else begin
      prev_in <= pin_in;
      trap <= 1'b0;
      if (wen) r[waddr] <= wval;
      if (running) begin
        first <= 1'b1;
        if (mem_ph) begin
          mem_ph <= 1'b0; ld_wb <= 1'b0; npc <= npc + 9'd1;
        end else if (!ir_v) begin
          ir <= mem_rdata; ir_v <= 1'b1; npc <= npc + 9'd1;
        end else if (stall) begin
          first <= 1'b0;
        end else begin
          ir <= mem_rdata;
          if (is_mem) begin mem_ph <= 1'b1; ld_wb <= (op==LD); ld_rd <= rd; end
          else if (taken) begin ir_v <= 1'b0; npc <= target + 9'd1; end
          else npc <= npc + 9'd1;
          case (op)
            PIN: if (!imm[3]) begin
              pin_oe[imm[2:0]]  <= (mode != 2'd2);
              pin_out[imm[2:0]] <= (mode == 2'd1) || ((mode == 2'd3) && !pin_out[imm[2:0]]);
            end
            OUT: if (!imm[3]) begin
              pin_oe[imm[2:0]]  <= 1'b1;
              pin_out[imm[2:0]] <= imm[4] ? a[31] : a[0];
            end
            WAIT:  if (imm[5])  cflag <= !wait_met;
            WCHG:  if (imm[14]) cflag <= !chg_met;
            WAITT: cflag <= (tdiff != 0);
            PUSH:  if (mode[0]) cflag <= tx_full;
            PULL:  if (mode[0]) cflag <= rx_empty;
            TSET:  deadline <= now + src2;
            TADD:  deadline <= deadline + src2;
            FLAG:  if (mode[1]) marker <= mode[0]; else flag <= mode[0];
            default: ;
          endcase
          if (op == 5'h1F) trap <= 1'b1;
        end
        // Stop between instructions. An LD or ST always completes first.
        if ((go && is_stop) || (stop && !(go && is_mem))) begin
          running <= 1'b0; stop <= 1'b0; pin_oe <= 8'd0; pin_out <= 8'd0; flag <= 1'b0; marker <= 1'b0;
        end
      end
      if (ctl_wr) begin
        if (!ctl_run) stop <= running;
        if (ctl_restart) begin ir_v <= 1'b0; ld_wb <= 1'b0; fresh <= 1'b1; end
        if (ctl_run && (!running || ctl_restart)) begin
          running <= 1'b1; stop <= 1'b0; first <= 1'b1; fresh <= 1'b0; mem_ph <= 1'b1;
          // The word that was in flight when the core stopped has to be fetched again.
          npc <= (fresh || ctl_restart) ? 9'd0 : npc - 9'd1;
        end
      end
    end
  end
`ifdef FORMAL
`include "core_props.vh"
`endif
endmodule
