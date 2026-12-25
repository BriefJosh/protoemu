# Programmable protocol emulator

A small processor for Tiny Tapeout (IHP SG13CMOS5L, 8x4 tiles) that runs hardware protocols as firmware. An entry for
the [Jane Street protocol emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/).

**Status: work in progress.** Two cores run UART, SPI and I2C in simulation. The chip has not been fabricated.

- [Instruction set and timing contract](docs/isa.md)
- [Datasheet page](docs/info.md)
- [Trial layout results](docs/trial_layout.md)

## Run the tests

Needs Python 3 and Icarus Verilog.

    python3 -m venv .venv && . .venv/bin/activate
    pip install -r test/requirements.txt
    python -m pytest test/test_asm.py     # assembler
    cd test && make                       # chip, all groups
    make -j6 parallel                     # chip, groups in parallel
    python ../tools/planted_bugs.py       # check that the tests catch deliberate bugs

## Credits

The SRAM power step (`librelane_plugin_sram_pdn.py`, `odb_stripes.py`, `src/pdn_cfg.tcl`) comes from Tiny Tapeout's
[CMOS5L SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example), adapted from Ken Pettit's PRISM. The
SRAM simulation model in `test/sram_model` is from the IHP Open PDK. All are Apache-2.0.

`librelane_plugin_sram_power_check.py` works around a false alarm in the power check of LibreLane 3.1.0 (see the comment
in that file). Its idea of a check-only view comes from
[a report by red-coffee-spirit](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/issues/3).
