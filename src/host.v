`default_nettype none
// SPI mode 0 target used by the host to load, control and talk to the cores. SCK may run at up to clk/10.
module host (
    input  wire        clk,
    input  wire        rst,
    input  wire        sck_i,
    input  wire        mosi_i,
    input  wire        cs_n_i,
    output wire        miso,
    output reg  [23:0] cfg,
    output reg  [1:0]  ctl_wr,
    output reg         ctl_run,
    output reg         ctl_restart,
    input  wire [1:0]  running,
    input  wire [1:0]  trap,
    output reg  [1:0]  mem_en,
    output reg         mem_we,
    output reg  [8:0]  mem_addr,
    output reg  [31:0] mem_wdata,
    input  wire [63:0] mem_rdata,
    output reg  [1:0]  rx_push,      // host to core
    output wire [31:0] rx_data,
    input  wire [5:0]  rx_level,
    output reg  [1:0]  tx_pop,       // core to host
    input  wire [63:0] tx_data,
    input  wire [5:0]  tx_level,
    output wire [1:0]  err
);
  localparam WMEM=3'd1, RMEM=3'd2, CTRL=3'd3, FWR=3'd4, FRD=3'd5, CONF=3'd6, STAT=3'd7;
  localparam S_CMD=2'd0, S_ADDR=2'd1, S_DUMMY=2'd2, S_DATA=2'd3;

  reg [2:0] sck_s;
  reg [1:0] mosi_s, cs_s;
  always @(posedge clk or posedge rst) begin
    if (rst) begin sck_s <= 0; mosi_s <= 0; cs_s <= 2'b11; end
    else begin sck_s <= {sck_s[1:0], sck_i}; mosi_s <= {mosi_s[0], mosi_i}; cs_s <= {cs_s[0], cs_n_i}; end
  end
  wire sel  = !cs_s[1];
  wire rise = sel && sck_s[1] && !sck_s[2];

  reg [1:0]  state;
  reg [4:0]  cnt;
  reg [2:0]  cmd;
  reg        c;            // selected core
  reg [30:0] sh;
  reg [31:0] tx;
  reg [8:0]  addr;
  reg        frd_done;
  wire [31:0] word = {sh, mosi_s[1]};
  assign miso = tx[31];
  assign rx_data = mem_wdata;

  // Sticky errors for each core: {read empty, write full, memory busy, trap}
  reg [3:0] e0, e1;
  assign err = {|e1, |e0};
  wire [2:0] rxl = c ? rx_level[5:3] : rx_level[2:0];
  wire [2:0] txl = c ? tx_level[5:3] : tx_level[2:0];
  wire [15:0] st0 = {5'd0, tx_level[2:0], rx_level[2:0], e0, running[0]};
  wire [15:0] st1 = {5'd0, tx_level[5:3], rx_level[5:3], e1, running[1]};
  wire [1:0] onehot = c ? 2'b10 : 2'b01;
  wire busy = running[c];

  reg       ev_clr;
  reg [2:0] ev;            // {read empty, write full, memory busy}
  always @(posedge clk or posedge rst) begin
    if (rst) begin
      ctl_wr <= 0; mem_en <= 0; mem_we <= 0; rx_push <= 0; tx_pop <= 0; ev <= 0; ev_clr <= 0;
      state <= S_CMD; cnt <= 0; cmd <= 0; c <= 0; sh <= 0; tx <= 0; addr <= 0; frd_done <= 0; cfg <= 0;
      ctl_run <= 0; ctl_restart <= 0; mem_addr <= 0; mem_wdata <= 0;
    end else begin
      ctl_wr <= 0; mem_en <= 0; mem_we <= 0; rx_push <= 0; tx_pop <= 0; ev <= 0; ev_clr <= 0;
      if (!sel) begin
        state <= S_CMD; cnt <= 0; tx <= 0; frd_done <= 0;
      end else if (rise) begin
        sh <= word[30:0];
        cnt <= cnt + 5'd1;
        case (state)
          S_CMD: if (cnt == 5'd7) begin
            cnt <= 0; cmd <= word[7:5]; c <= word[4];
            case (word[7:5])
              WMEM, RMEM: state <= S_ADDR;
              FRD, STAT:  state <= S_DUMMY;
              default:    state <= S_DATA;
            endcase
          end
          S_ADDR: if (cnt == 5'd15) begin
            cnt <= 0; addr <= word[8:0];
            if (cmd == RMEM) begin
              state <= S_DUMMY; mem_en <= busy ? 2'b00 : onehot; mem_addr <= word[8:0]; ev[0] <= busy;
            end else state <= S_DATA;
          end
          S_DUMMY: if (cnt == 5'd7) begin
            cnt <= 0; state <= S_DATA;
            case (cmd)
              RMEM: begin
                tx <= busy ? 32'd0 : (c ? mem_rdata[63:32] : mem_rdata[31:0]);
                mem_en <= busy ? 2'b00 : onehot; mem_addr <= addr + 9'd1; addr <= addr + 9'd1;
              end
              FRD: begin
                tx <= (txl == 0) ? 32'd0 : (c ? tx_data[63:32] : tx_data[31:0]);
                tx_pop <= (txl == 0) ? 2'b00 : onehot; ev[2] <= (txl == 0);
              end
              default: tx <= {st1, st0};
            endcase
          end
          S_DATA: begin
            tx <= {tx[30:0], 1'b0};
            if (cmd == CTRL && cnt == 5'd7 && !frd_done) begin
              ctl_wr <= onehot; ctl_run <= word[0]; ctl_restart <= word[1]; ev_clr <= word[2]; frd_done <= 1'b1;
            end
            if (cnt == 5'd31) case (cmd)
              WMEM: begin
                mem_wdata <= word; mem_addr <= addr; addr <= addr + 9'd1;
                mem_en <= busy ? 2'b00 : onehot; mem_we <= !busy; ev[0] <= busy;
              end
              RMEM: begin
                tx <= busy ? 32'd0 : (c ? mem_rdata[63:32] : mem_rdata[31:0]);
                mem_en <= busy ? 2'b00 : onehot; mem_addr <= addr + 9'd1; addr <= addr + 9'd1; ev[0] <= busy;
              end
              FWR: begin
                mem_wdata <= word; rx_push <= (rxl == 3'd4) ? 2'b00 : onehot; ev[1] <= (rxl == 3'd4);
              end
              CONF: cfg <= word[23:0];
              default: ;
            endcase
          end
        endcase
      end
    end
  end

  always @(posedge clk or posedge rst) begin
    if (rst) begin e0 <= 0; e1 <= 0; end
    else begin
      e0 <= ((ev_clr && !c) ? 4'd0 : e0) | {c ? 3'd0 : ev, trap[0]};
      e1 <= ((ev_clr &&  c) ? 4'd0 : e1) | {c ? ev : 3'd0, trap[1]};
    end
  end
endmodule
