// Properties of a core for any program, any memory contents, any pins and any host commands.
reg f_past = 1'b0;
always @(posedge clk) f_past <= 1'b1;
initial assume (rst);
always @(posedge clk) if (f_past) assume (now == $past(now) + 32'd1);      // the shared counter

always @(posedge clk) if (!rst) begin
  // Halt, trap and reset release the pins.
  if (!running) stopped_core_is_silent: assert (pin_oe == 8'd0 && !flag && !marker);
  if (f_past && !$past(rst)) begin
    if ($past(go && is_stop && !ctl_wr)) stops_at_once: assert (!running);
    if ($past(go && op == 5'h1F)) illegal_word_traps: assert (trap);
    if (trap) only_illegal_words_trap: assert ($past(go && op == 5'h1F));

    // A WAITT that had to wait ends in the clock where the counter equals the deadline, never later or earlier.
    if (go && op == WAITT && !first) waitt_is_exact: assert (now == deadline);
    if (exec && op == WAITT && now == deadline) waitt_ends: assert (go);
    // The instruction after it runs in the very next clock.
    if ($past(go && op == WAITT && !stop && !ctl_wr)) next_follows_at_once: assert (exec && !cflag == $past(now == deadline));
  end
  // Queues are never pushed when full or popped when empty.
  queue_rules: assert (!(tx_push && tx_full) && !(rx_pop && rx_empty));
  // Needed by the induction: a WAITT that is still waiting had not reached its deadline in the clock before.
  if (exec && !first && op == WAITT) h_early: assert (now - 32'd1 - deadline >= 32'h80000000);
end
always @(posedge clk) if (!rst && f_past) begin
  c_waited: cover (go && op == WAITT && $past(stall, 3));
  c_drives: cover (running && pin_oe == 8'h03);
  c_trap:   cover (trap);
end
