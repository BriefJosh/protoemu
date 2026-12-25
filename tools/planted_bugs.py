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

# (file, original text, buggy text). The original must appear exactly once.
BUGS = [
    ("core.v", ": npc - 9'd1;", ": npc;"),
    ("core.v", "pin_oe <= 8'd0; pin_out <= 8'd0; flag <= 1'b0;", "flag <= 1'b0;"),
    ("core.v", "ld_wb <= (op==LD)", "ld_wb <= 1'b1"),
    ("core.v", "stall = !mode[0] && tx_full", "stall = 1'b0"),
    ("core.v", "cflag <= tx_full", "cflag <= 1'b0"),
    ("core.v", "WAITT: cflag <= (tdiff != 0);", "WAITT: cflag <= 1'b0;"),
    ("core.v", "npc <= target + 9'd1", "npc <= target"),
    ("host.v", "ev[2] <= (txl == 0)", "ev[2] <= 1'b0"),
    ("host.v", "if (cnt == 5'd31)", "if (cnt == 5'd30)"),
    ("fifo.v", "full  = level[2]", "full  = 1'b0"),
    ("pins.v", "(od & pull) | (~od & pp_oe)", "pp_oe"),
    ("pins.v", "pad_out | ~pad_oe", "pad_out"),
]


def check(bug):
    name, old, new = bug
    with tempfile.TemporaryDirectory() as tmp:
        for d in ("src", "test", "tools", "firmware"):
            shutil.copytree(ROOT / d, Path(tmp) / d, ignore=shutil.ignore_patterns("sim_build", "results*", "__pycache__"))
        path = Path(tmp) / "src" / name
        text = path.read_text()
        if text.count(old) != 1:
            return bug, "BAD PATTERN"
        path.write_text(text.replace(old, new))
        cwd = Path(tmp) / "test"
        env = {**os.environ, "PWD": str(cwd)}     # the Makefile uses $(PWD)
        try:
            out = subprocess.run(["make"], cwd=cwd, env=env, capture_output=True, text=True, timeout=300).stdout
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
        for (name, old, new), verdict in pool.map(check, BUGS):
            print(f"{verdict:24} {name}: {old}  ->  {new}")
            bad += not verdict.startswith("caught")
    print(f"{len(BUGS) - bad} of {len(BUGS)} planted bugs caught")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
