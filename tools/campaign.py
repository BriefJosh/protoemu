#!/usr/bin/env python3
"""Run many random faults on both sensors and print the summary of docs/fault_campaign.md.

Usage: campaign.py [--ecg FAULTS] [--ppg FAULTS] [-j JOBS] [--seed FIRST] [--rows FILE]. Exit status 1 if any check fails.
The same numbers and first seed give the same faults again.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TEST = Path(__file__).resolve().parent.parent / "test"
SHARD = dict(ecg=25, ppg=10)                    # faults in one simulation
KINDS = {1: "detached", 2: "dropped", 3: "frozen", 4: "bus stuck"}


def run(job):
    sensor, seed, runs, tmp = job
    here = Path(tmp) / f"{sensor}_{seed}"
    here.mkdir()
    env = {**os.environ, "PWD": str(TEST), "COCOTB_TEST_FILTER": sensor + "$", "RUNS": str(runs), "SEED": str(seed),
           "CAMPAIGN_OUT": str(here / "rows")}
    make = ["make", "GROUP=test_campaign", f"SIM_BUILD={here}/sim", f"COCOTB_RESULTS_FILE={here}/results.xml", "sim"]
    log = subprocess.run(make, cwd=TEST, env=env, capture_output=True, text=True).stdout
    rows = [json.loads(line) for line in open(here / "rows")] if (here / "rows").exists() else []
    if not re.search(r"TESTS=1 PASS=1", log) and not any(r.get("wrong") for r in rows):
        rows.append(dict(sensor=sensor, seed=seed, readings=0, wrong=[f"{sensor} seed {seed} did not finish: {log[-600:]}"]))
    return rows


def spread(values, digits=0):
    v = sorted(values)
    if not v: return "- | - | - | -"
    return " | ".join(f"{v[min(len(v) - 1, int(q * len(v)))]:,.{digits}f}" for q in (0, 0.5, 0.95, 1))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ecg", type=int, default=1000)
    ap.add_argument("--ppg", type=int, default=400)
    ap.add_argument("-j", "--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 3))
    ap.add_argument("--seed", type=int, default=1000)
    ap.add_argument("--rows", help="also write one JSON line per fault to this file")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        jobs = [(s, args.seed + k, SHARD[s], tmp) for s in ("ppg", "ecg") for k in range(-(-getattr(args, s) // SHARD[s]))]
        with ThreadPoolExecutor(args.jobs) as pool:
            rows = [r for part in pool.map(run, jobs) for r in part]
    if args.rows:
        Path(args.rows).write_text("".join(json.dumps(r) + "\n" for r in rows))
    wrong = [w for r in rows for w in r.get("wrong", [])]
    for s in ("ecg", "ppg"):
        f = [r for r in rows if r["sensor"] == s and "kind" in r]
        if not f: continue
        readings = sum(r.get("readings", 0) for r in rows if r["sensor"] == s)
        print(f"\n{s.upper()}: {len(f)} faults ("
              + ", ".join(f"{sum(r['kind'] == k for r in f)} {name}" for k, name in KINDS.items())
              + f"), {readings} readings checked\n")
        print("| Clocks of 20 ns | Least | Median | 95 % below | Most |\n|---|---|---|---|---|")
        print(f"| Stopwatch minus true time | {spread([r['error'] for r in f if 'error' in r], 2)} |")
        print(f"| Start of the fault, after the sample was due | {spread([r['late'] for r in f])} |")
        print(f"| End of the fault, after the sample was due | {spread([r['end_late'] for r in f])} |")
        for k in (1, 3, 4):
            v = [r["visible"] for r in f if r["kind"] == k and r["visible"] is not None]
            if v: print(f"| First faulty reading complete, {KINDS[k]} | {spread(v)} |")
        codes = [r for r in f if r["outcome"] != "alarm"]
        print(f"\nNo alarm or already on: {len(codes)} faults.")
    print(f"\n{len(wrong)} problems")
    for w in wrong[:20]: print(w)
    sys.exit(bool(wrong))


if __name__ == "__main__":
    main()
