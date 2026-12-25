// Properties of the queue: every word comes out once, in order and unchanged.
// One word is picked freely (the f_nth accepted push), so a proof for it covers all of them.
(* anyconst *) reg [7:0] f_nth;
reg [7:0]  f_in, f_out;       // accepted pushes and pops since the last reset or flush
reg        f_seen;            // the picked word has been pushed
reg [31:0] f_word;
initial assume (rst);
always @(posedge clk or posedge rst) begin
  if (rst) begin
    f_in <= 0; f_out <= 0; f_seen <= 0;
  end else if (flush) begin
    f_in <= 0; f_out <= 0; f_seen <= 0;
  end else begin
    if (push && !full) begin
      f_in <= f_in + 8'd1;
      if (f_in == f_nth && !f_seen) begin f_seen <= 1'b1; f_word <= din; end
    end
    if (pop && !empty) f_out <= f_out + 8'd1;
  end
end
always @(posedge clk) assume (f_in != 8'hFF);     // long enough to wrap the queue many times
wire [7:0] f_held = f_in - f_out;
always @(posedge clk) if (!rst) begin
  level_is_right: assert (level == f_held && f_held <= 8'd4);
  flags_are_right: assert (empty == (f_held == 0) && full == (f_held == 4));
  if (f_seen && f_out == f_nth) unchanged_and_in_order: assert (!empty && dout == f_word);
  // Needed by the induction: how the pointers and the stored word relate to the counts.
  h_pointers: assert (wp == f_in[1:0] && rp == f_out[1:0] && f_out <= f_in);
  h_seen: assert (f_seen == (f_in > f_nth));
  if (f_seen && f_out <= f_nth) h_stored: assert (mem[f_nth[1:0]] == f_word);
  c_wrap: cover (f_out == 8'd6 && full);
end
