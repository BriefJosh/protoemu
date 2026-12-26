# Tests

cocotb and Icarus Verilog drive the whole chip through its pins (`tb.v`), as a host and a device under test would.

    pip install -r requirements.txt
    make GROUP=test_uart        # one group
    make -j6 parallel           # all groups at once
    make                        # all groups, one after the other
    make GATES=yes              # on the finished netlist, see below

| Group | Checks |
|---|---|
| `test_host` | Host port: memory, queues, status, frames cut short |
| `test_core` | Instructions, traps, pin ownership, the timing contract |
| `test_lockstep` | Random programs on both cores against the Python model (`tools/iss.py`), every register and pin on every clock |
| `test_uart`, `test_spi`, `test_i2c` | Each protocol in both roles against an independent Python model |
| `test_ecg`, `test_ppg` | The sensor programs against monitors written from the datasheets |
| `test_ps2` | The PS/2 keyboard against a computer written from IBM's manual ([flexibility trial](../docs/flexibility_trial.md)) |
| `test_scenario` | A fault, a monitor that notices it, and the stopwatch |
| `test_campaign` | A few random faults at random moments. `tools/campaign.py` runs 1,400 |
| `test_demo_board` | The unchanged demo-board script, from power-up to a measured time |
| `test_sigrok` | sigrok's decoders read the pins. Skipped without `sigrok-cli` |

`test_asm.py` tests the assembler with pytest and needs no simulator.

`make` returns success even if a test fails. `python -m cocotb_tools.check_results results.xml` does not. With `-j`, each
group writes its own `results_<group>.xml`.

**Netlist runs** need the PDK (`PDK_ROOT`) and the netlist from a layout, copied to `gate_level_netlist.v`. GitHub does
this in the `gl_test` job. The slow tests are skipped there.
