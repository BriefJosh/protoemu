# Trial layout: one core

[Build of 25 December 2026](https://github.com/BriefJosh/protoemu/actions/runs/51733363699), commit `e2efff5`, Tiny
Tapeout `ttihp27a` action, LibreLane 3.1.0, IHP SG13CMOS5L, 8x4 tiles. Nothing here has been measured on silicon.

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

The run is marked as failed because its `viewer` job needs GitHub Pages, which is off for this repository.

## Problems found on the way

1. **False shorts over the SRAM.** The power check of LibreLane 3.1.0 treats an obstruction in the SRAM's LEF as metal.
   The GDS has none there. `librelane_plugin_sram_power_check.py` runs the check against the real metal. It still
   reports a removed supply and a real short, both tested on this design's first layout.
2. **Unknown values after reset at gate level.** The synchronous reset of one register bit depended on the bit's old
   value in simulation. Both possible old values reset correctly, so hardware was not affected. The flip-flops' own
   reset pins are used now, and only the queue data is left without a reset.

## Open before the final layout

- Two SRAM outputs drive slightly more than their 0.064 pF limit (0.077 and 0.075 pF, slow corner).
- The SRAM input `A_REN` has a slope of 0.75 ns against a limit of 0.60 ns.
- Six buffers exceed the fanout guideline of 8.
