# Trial layouts

Tiny Tapeout `ttihp27a` action, LibreLane 3.1.0, IHP SG13CMOS5L, 8x4 tiles. Nothing here has been measured on silicon.
All runs are marked as failed because their `viewer` job needs GitHub Pages, which is off for this repository.

## The frozen hardware

[Build of the commit tagged `rtl-freeze`](https://github.com/BriefJosh/protoemu/actions/runs/51901095380),
26 December 2026. `src/` and the layout settings are the same as in the build below, and so are the timing, area, power
and error numbers. Precheck: 10 of 10. Gate-level tests: 39 of 39, and 35 more only run on the source code.

## Two cores, with sensor programs and repaired pins

[Build of 26 December 2026](https://github.com/BriefJosh/protoemu/actions/runs/51868573680), commit `10b6873`. The hardware is the same as in the build below.
The layout settings are new: more hold margin, and earlier repair of overloaded and slow pins.

| Item | Result | Build before |
|---|---|---|
| Clock | 50 MHz | 50 MHz |
| Setup slack, worst corner (slow, 1.08 V, 125 C) | +3.08 ns | +4.59 ns |
| Hold slack, worst corner (fast, 1.32 V, -40 C) | +0.21 ns | +0.09 ns |
| Core area used | 36.2 % including two SRAM macros | 34.5 % |
| Standard cell area | 0.278 mm2 | 0.258 mm2 |
| Routing DRC, antenna, LVS errors | 0, 0, 0 | 0, 0, 0 |
| Supplies | All VPWR and VGND shapes connected, worst IR drop 0.13 mV (typical corner) | The same |
| SRAM pins over a library limit | 1 | 9 |
| Precheck | 10 of 10 checks pass | 10 of 10 |
| Gate-level tests on the finished netlist | 39 of 39 pass, 33 only run on the source code | 34 of 34 |
| Estimated power, typical corner | 6.4 mW | 6.4 mW |
| Time on GitHub | Layout 35 min, precheck 8 min, gate-level tests 12 min | 47, 7, 5 min |

The gate-level tests include five with the sensor programs: reading the registers of both sensors, playing the ECG recording, the PPG sensor's heart-rate
mode, and a monitor that notices a detached electrode while the stopwatch times it. The random-fault campaign and the slow sensor tests only run on the
source code, because they take too long on the netlist.

`error.log` contains `PSM-0069` for both supplies. It comes from step 21, before step 22 (`Project.ExtendPowerStripes`) connects the SRAMs. The final check in
step 58 finds everything connected. The build before has the same message.

Magic reports 88 illegal overlaps, with the same cause as before.

### Open before the final layout

These exceed library limits but do not cause a timing violation.

- One SRAM input is slower than its slope limit: `u_mem0` `A_WEN`, 0.74 ns against 0.60 ns in the slow corner and 0.482 ns against 0.476 ns in the typical one.
- Fourteen cells exceed the fanout guideline of 8, the worst with 17 loads (33 before).

## Two cores, first layout

[Build of 25 December 2026](https://github.com/BriefJosh/protoemu/actions/runs/51742842459), commit `b213827`.

| Item | Result |
|---|---|
| Clock | 50 MHz |
| Setup slack, worst corner (slow, 1.08 V, 125 C) | +4.59 ns |
| Hold slack, worst corner (fast, 1.32 V, -40 C) | +0.09 ns |
| Core area used | 34.5 % including two SRAM macros |
| Standard cell area | 0.258 mm2 |
| Routing DRC, antenna, LVS errors | 0, 0, 0 |
| Supplies | All VPWR and VGND shapes connected, worst IR drop 0.13 mV (typical corner) |
| Precheck | 10 of 10 checks pass |
| Gate-level tests on the finished netlist | 34 of 34 pass; the 7 lockstep tests only run on the source code |
| Estimated power, typical corner | 6.4 mW |
| Time on GitHub | Layout 47 min, precheck 7 min, gate-level tests 5 min |

Magic reports 90 illegal overlaps (48 with one core). All of them are supply metal over the Metal4 obstruction in the
SRAM's LEF, the same cause as problem 1 below.

### Open before the final layout

These exceed library limits but do not cause a timing violation.

- Six SRAM outputs drive more than their 0.064 pF limit in at least one corner, the worst 0.085 pF (`u_mem0`, `A_DOUT[2]`).
- Three SRAM inputs are slower than the 0.60 ns slope limit in the slow corner: `u_mem1` `A_DIN[4]` (0.79 ns) and
  `A_DIN[2]` (0.69 ns), `u_mem0` `A_WEN` (0.68 ns).
- Sixteen cells exceed the fanout guideline of 8, the worst with 33 loads.

## One core

[Build of 25 December 2026](https://github.com/BriefJosh/protoemu/actions/runs/51733363699), commit `e2efff5`.

| Item | Result |
|---|---|
| Clock | 50 MHz |
| Setup slack, worst corner (slow, 1.08 V, 125 C) | +4.63 ns |
| Hold slack, worst corner (fast, 1.32 V, -40 C) | +0.10 ns |
| Core area used | 18.4 % including one SRAM macro |
| Standard cell area | 0.143 mm2 |
| Routing DRC, antenna, LVS errors | 0, 0, 0 |
| Supplies | All VPWR and VGND shapes connected, worst IR drop 0.14 mV (typical corner) |
| Precheck | 10 of 10 checks pass |
| Gate-level tests on the finished netlist | 18 of 18 pass |
| Estimated power, typical corner | 3.7 mW |
| Time on GitHub | Layout 22 min, precheck 7 min, gate-level tests 2 min |

### Problems found on the way

1. **False shorts over the SRAM.** The power check of LibreLane 3.1.0 treats an obstruction in the SRAM's LEF as metal.
   The GDS has none there. `librelane_plugin_sram_power_check.py` runs the check against the real metal. It still
   reports a removed supply and a real short, both tested on this design's first layout.
2. **Unknown values after reset at gate level.** The synchronous reset of one register bit depended on the bit's old
   value in simulation. Both possible old values reset correctly, so hardware was not affected. The flip-flops' own
   reset pins are used now, and only the queue data is left without a reset.

### Left open in this build

- Two SRAM outputs drive slightly more than their 0.064 pF limit (0.077 and 0.075 pF, slow corner).
- The SRAM input `A_REN` has a slope of 0.75 ns against a limit of 0.60 ns. It is tied high since the two-core build.
- Six buffers exceed the fanout guideline of 8.
