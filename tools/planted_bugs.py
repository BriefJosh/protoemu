#!/usr/bin/env python3
"""Plant one deliberate bug at a time in a copy of the design and check that the tests notice.

Usage: planted_bugs.py [-j JOBS]. Exit status 1 if any bug survives.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (test group or formal proof that must notice, file, original text, buggy text). The original must appear exactly once.
# "group/test" runs only that test. Files are in src unless they have a folder.
BUGS = [
    ("test_core", "core.v", ": npc - 9'd1;", ": npc;"),
    ("test_core", "core.v", "pin_oe <= 8'd0; pin_out <= 8'd0; flag <= 1'b0;", "flag <= 1'b0;"),
    ("test_core", "core.v", "ld_wb <= (op==LD)", "ld_wb <= 1'b0"),
    ("test_core", "core.v", "stall = !mode[0] && tx_full", "stall = 1'b0"),
    ("test_core", "core.v", "cflag <= tx_full", "cflag <= 1'b0"),
    ("test_core", "core.v", "WAITT: cflag <= (tdiff != 0);", "WAITT: cflag <= 1'b0;"),
    ("test_core", "core.v", "npc <= target + 9'd1", "npc <= target"),
    ("test_host", "host.v", "ev[2] <= (txl == 0)", "ev[2] <= 1'b0"),
    ("test_host", "host.v", "if (cnt == 5'd31)", "if (cnt == 5'd30)"),
    ("test_core", "fifo.v", "full  = level[2]", "full  = 1'b0"),
    ("test_core", "pins.v", "(od & pull) | (~od & pp_oe)", "pp_oe"),
    ("test_core", "pins.v", "pad_out | ~pad_oe", "pad_out"),
    ("test_lockstep", "pins.v", "~od & pp_out", "pp_out"),
    ("test_lockstep", "pins.v", "| (core_oe[15:8] & ~core_out[15:8])", ""),
    ("test_lockstep", "core.v", "mem_addr = ea[8:0]", "mem_addr = a[8:0]"),
    ("test_lockstep", "core.v", "2'd2: taken = a[31]", "2'd2: taken = 1'b0"),
    ("test_core", "core.v", "2'd2: wait_met = !first && pv && !pp", "2'd2: wait_met = pv && !pp"),
    ("test_lockstep", "tt_um_briefjosh_protoemu.v", ".pin_in({flag[1-g], sampled})", ".pin_in({flag[g], sampled})"),
    ("test_spi", "core.v", "imm[4] ? {a[30:0], pv}", "imm[3] ? {a[30:0], pv}"),
    ("test_i2c", "pins.v", "(od & pull)", "(od & core_oe[7:0])"),
    ("formal_pins", "pins.v", "~od & pp_out", "pp_out"),
    ("formal_pins", "pins.v", "(~owner & core_oe[7:0])", "core_oe[7:0]"),
    ("formal_fifo", "fifo.v", "if (do_pop)  rp", "if (pop)  rp"),
    ("formal_core", "core.v", "WAITT: stall = !reached;", "WAITT: stall = !reached || first;"),
    ("formal_core", "core.v", "pin_oe <= 8'd0; pin_out <= 8'd0; flag <= 1'b0;", "flag <= 1'b0;"),
    ("test_uart", "core.v", "TADD:  deadline <= deadline + src2", "TADD:  deadline <= now + src2"),
]

# In the PS/2 program, to check the tests of docs/flexibility_trial.md.
PS2 = "firmware/ps2_keyboard.s"
BUGS += [("test_ps2/" + test, PS2, old, new) for test, old, new in [
    ("every_byte_arrives", "XOR   r6, r6, 1\n        SHL   r6, r6, 9", "SHL   r6, r6, 9"),
    ("keys_wait", "BR    r6, z, quit\n        OUT   r0, DATA, lsb\n        TADD  20*US",
                  "BR    r6, z, quit\n        OUT   r0, DATA, lsb\n        TADD  27*US"),
    ("keys_wait", "idle:   TSET  52*US", "idle:   TSET  20*US"),
    ("every_byte_is_received", "TADD  15*US\n        WAITT\n        IN    r1", "TADD  2*US\n        WAITT\n        IN    r1"),
    ("every_byte_is_received", "TADD  15*US\n        WAITT\n        IN    r1, DATA, lsb\n        TADD  5*US",
                               "TADD  28*US\n        WAITT\n        IN    r1, DATA, lsb\n        TADD  1*US"),
    ("buffer_holds", "DJNZ  r2, next\n",
                     "PINS  r5\n        AND   r6, r5, CLKB\n        BR    r6, z, quit\n        DJNZ  r2, next\n"),
    ("buffer_holds", "SUB   r4, r4, 17", "SUB   r4, r4, 18"),
    ("buffer_holds", "noopt:  AND   r5, r4, CLEAR", "noopt:  AND   r5, r4, 512"),
    ("errors_are", "XOR   r6, r1, 0xFE      ;", "XOR   r6, r1, 0xFF      ;"),
    ("errors_are", "        BR    r4, nz, bad\n", ""),
    ("errors_are", "BR    r5, nz, idle\n        ST    r6, [r3+answer]", "JMP   idle\n        ST    r6, [r3+answer]"),
    ("reset_and", "BR    r6, nz, restart", "BR    r6, nz, start"),
    ("every_command", ".word CLEAR+ENABLE ", ".word CLEAR+ENABLE+INVALID "),
    ("keys_wait", "BR    r6, z, keys\n        LD    r6, [r3+over]", "LD    r6, [r3+over]"),
    ("identification", "0x183ABFA", "0x1AB83FA"),
]]


def check(bug):
    group, name, old, new = bug
    group, _, test = group.partition("/")
    with tempfile.TemporaryDirectory() as tmp:
        for d in ("src", "test", "tools", "firmware", "formal"):
            shutil.copytree(ROOT / d, Path(tmp) / d, ignore=shutil.ignore_patterns("sim_build", "results*", "__pycache__", "*_prove", "*_cover"))
        path = Path(tmp) / (name if "/" in name else "src/" + name)
        text = path.read_text()
        if text.count(old) != 1:
            return bug, "BAD PATTERN"
        path.write_text(text.replace(old, new))
        if group.startswith("formal_"):
            job = group.removeprefix("formal_") + "_prove"
            out = subprocess.run(["make", job], cwd=Path(tmp) / "formal", capture_output=True, text=True, timeout=300).stdout
            failed = re.search(r"failed assertion \S+\.(\w+)", out)
            verdict = f"caught: {failed[1]}" if failed else "SURVIVED" if "DONE (PASS" in out else "NO RESULT"
            return bug, verdict
        cwd = Path(tmp) / "test"
        env = {**os.environ, "PWD": str(cwd)}     # the Makefile uses $(PWD)
        if test: env["COCOTB_TEST_FILTER"] = test
        try:
            out = subprocess.run(["make", f"GROUP={group}", "sim"], cwd=cwd, env=env, capture_output=True, text=True, timeout=300).stdout
        except subprocess.TimeoutExpired:
            return bug, "NO RESULT (timed out)"
        m = re.search(r"TESTS=(\d+) PASS=(\d+) FAIL=(\d+)", out)
        if not m:
            return bug, "NO RESULT"
        return bug, f"caught by {m[3]} test(s)" if int(m[3]) else "SURVIVED"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-j", "--jobs", type=int, default=4)
    jobs = ap.parse_args().jobs
    bad = 0
    with ThreadPoolExecutor(jobs) as pool:
        for (group, name, old, new), verdict in pool.map(check, BUGS):
            old, new = (" / ".join(line.strip() for line in t.strip().split("\n")) for t in (old, new))
            print(f"{group:31} {verdict:34} {name}: {old}  ->  {new or '(nothing)'}")
            bad += not verdict.startswith("caught")
    print(f"{len(BUGS) - bad} of {len(BUGS)} planted bugs caught")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
