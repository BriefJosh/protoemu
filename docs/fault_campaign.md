# Fault campaign

1,400 random faults on a busy bus, in simulation of the source code (26 December 2026). Repeat it with
`python tools/campaign.py`. It takes about 17 minutes on 9 threads. The same seeds give the same faults.

**Random in every run:** the moment the host sends the fault, which is not aligned to the chip's clock, the fault type,
its length (1 to 3 samples) and delay (0 to 3 samples), the time until the alarm, and when the simulated monitor reads.
About 1 fault in 10 has no alarm, or an alarm that is on before the fault. The samples come faster than in the real
parts, so that transfers meet sample deadlines more often: every 8,000 clocks for the ECG and 25,000 for the PPG.

## Must hold for every fault
These limits were set before the first run.

| Check | ECG, 1,000 faults | PPG, 400 faults |
|---|---|---|
| The fault starts with the chosen sample or the next one | All | All |
| It lasts exactly the chosen number of samples | All | All |
| The stopwatch is within 3 clocks, or returns the right code | All | All |
| Every reading is the right sample, whole | All 4,627 | All 1,593 |

With no failure in 1,000 runs, the failure rate under these conditions is below 0.3 % with 95 % confidence. For 400
runs it is below 0.75 %.

## Measured
In clocks of 20 ns.

| ECG | Least | Median | 95 % below | Most |
|---|---|---|---|---|
| Stopwatch minus true time (888 alarms, 12 to 22,774 clocks) | 0.00 | 0.50 | 0.90 | 0.95 |
| Start of the fault, after the sample was due | 0 | 0 | 2 | 32 |
| First faulty reading complete: detached | 3,783 | 4,915 | 12,481 | 14,210 |
| First faulty reading complete: frozen | 3,770 | 4,856 | 12,824 | 16,048 |
| First faulty reading complete: bus stuck | 3,700 | 5,050 | 12,766 | 14,480 |

| PPG | Least | Median | 95 % below | Most |
|---|---|---|---|---|
| Stopwatch minus true time (357 alarms, 12 to 70,350 clocks) | 0.00 | 0.45 | 0.90 | 0.95 |
| Start of the fault, after the sample was due | 0 | 33 | 5,531 | 8,099 |
| First faulty reading complete: detached | 15,030 | 19,575 | 26,546 | 27,208 |
| First faulty reading complete: frozen | 15,050 | 20,391 | 25,960 | 26,871 |

- **The stopwatch error is rounding.** The alarm comes at any moment between two clock edges, and the result is rounded up.
- **A PPG fault can start up to 162 us late,** because the sensor adds a sample after a transfer, not during it. The
  stopwatch starts at the real start of the fault, so its result is not affected.
- **Time from the fault is not time from visibility.** The last rows show how long it took until the simulated monitor
  held the first faulty reading. A device cannot react to the data sooner. These times depend on the bus speed and on how
  often the monitor reads, so subtract them only for the monitor they were measured with.

## What the campaign found
The first runs failed. When a read overlapped a new sample, the ECG program could garble the reading, repeat an old
sample, or end the fault flag early, which left the stopwatch without a result. The earlier tests only read shortly
after DRDY and had missed it. The program now prepares samples in short steps and changes the frame only when the bus is
quiet. `reads_at_any_moment` and `commands_at_any_moment` in `test/test_ecg.py` keep watch over this.

One later run reported 34 wrong PPG readings. The sensor was right: the check had guessed the first sample from its
value, and a frozen sample made two answers fit. The check now uses the clock, and all 400 PPG faults were run again.

The campaign did not notice that the ECG program lost its first command if CS was already low when the program started,
because the simulated monitor always starts with CS high. The [board demo](demo_board.md) showed it. After the fix the
1,000 ECG faults were run again, with the same results.
