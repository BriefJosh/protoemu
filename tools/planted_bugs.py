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


def check(bug):
    group, name, old, new = bug
    with tempfile.TemporaryDirectory() as tmp:
        for d in ("src", "test", "tools", "firmware", "formal"):
            shutil.copytree(ROOT / d, Path(tmp) / d, ignore=shutil.ignore_patterns("sim_build", "results*", "__pycache__", "*_prove", "*_cover"))
        path = Path(tmp) / "src" / name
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
            print(f"{group:14} {verdict:34} {name}: {old}  ->  {new}")
            bad += not verdict.startswith("caught")
    print(f"{len(BUGS) - bad} of {len(BUGS)} planted bugs caught")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
