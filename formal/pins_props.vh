// Properties of the pin block, for any behaviour of the cores, the host and the outside world.
reg f_past = 1'b0;
always @(posedge clk) f_past <= 1'b1;
initial assume (rst);
genvar f;
generate for (f = 0; f < 8; f = f + 1) begin : f_pin
  wire f_owner_oe  = owner[f] ? core_oe[8+f]  : core_oe[f];
  wire f_owner_out = owner[f] ? core_out[8+f] : core_out[f];
  wire f_low = (core_oe[f] && !core_out[f]) || (core_oe[8+f] && !core_out[8+f]);
  always @(*) begin
    if (od[f]) begin
      od_never_high: assert (!(pad_oe[f] && pad_out[f]));
      od_either_core: assert (pad_oe[f] == f_low);
    end else begin
      only_the_owner_drives: assert (pad_oe[f] == f_owner_oe);
      owner_sets_the_level: assert (!pad_oe[f] || pad_out[f] == f_owner_out);
    end
  end
  // Programs see a pin two clocks later: the pad, or the chip's own level in loopback.
  reg f1, f2;
  always @(posedge clk) begin
    f1 <= loopb[f] ? (pad_oe[f] ? pad_out[f] : 1'b1) : pad_in[f];
    f2 <= f1;
    if (f_past && !rst && !$past(rst) && !$past(rst, 2)) two_clocks_late: assert (sampled[f] == f2);
  end
end endgenerate
always @(posedge clk) if (!rst) begin
  c_shared_low: cover (od[0] && core_oe[0] && core_oe[8] && !pad_out[0] && pad_oe[0]);
  c_loop: cover (loopb[3] && !sampled[3] && pad_in[3]);
end
