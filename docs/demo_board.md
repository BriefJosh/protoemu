# Demo on the Tiny Tapeout board

`tools/demo_board.py` measures a reaction time with nothing but the demo board. Core 0 plays the ECG sensor and core 1
is the stopwatch. The board's own RP2350 loads both programs and is also the device under test: a small patient monitor
that reads the sensor over SPI and raises its alarm after three readings in a row with a detached electrode.

**It has only run against a simulation of the chip,** which has not been fabricated.

## Run it
Needs version 3 of the board's MicroPython software, the
[ttboard SDK](https://github.com/TinyTapeout/tt-micropython-firmware). The script was written for release 3.1.3.
Switch all `ui_in` DIP switches off and leave the `uio` pins unconnected.

    pip install mpremote
    python tools/asm.py firmware/ecg_ads1292r.s -o ecg.hex
    python tools/asm.py firmware/stopwatch.s -o stopwatch.hex
    mpremote cp tools/hostproto.py tools/demo_board.py ecg.hex stopwatch.hex :
    mpremote exec "import demo_board; demo_board.main()"

| Pin | Direction | Use |
|---|---|---|
| `ui[0]` to `ui[2]`, `uo[0]` | board to chip, chip to board | Host port: SCK, MOSI, CS_n, MISO |
| `ui[3]` | board to chip | Alarm of the monitor |
| `uio[0]`, `uio[1]`, `uio[3]` | board to chip | Sensor CS, DIN, SCLK |
| `uio[2]`, `uio[4]` | chip to board | Sensor DOUT, DRDY |

## What to expect
The third faulty reading becomes ready 8 ms after the fault. Reading it and raising the alarm takes 75 pin accesses, so
the result depends on the speed of the board. In simulation at the real 250 samples per second, one run each:

| Time per pin access | Reaction time | Samples missed |
|---|---|---|
| 10 us | 8.74910 ms | None |
| 30 us | 10.24910 ms | None |
| 50 us | 11.74910 ms | None |
| 60 us | 24.45910 ms | Four |

A reading must finish before the next sample, so the limit is about 53 us per access (4 ms / 75). A result above 12 ms
means that the monitor missed a sample.

## What has been checked
- `test/test_demo_board.py` runs the unchanged script against the Verilog, from power-up to the result. Only the board
  library is replaced. The stopwatch agrees with the true time to the clock, because the simulated alarm changes on a
  clock edge.
- `test/micropython_replay.mjs` runs the script in MicroPython 1.29 and compares its 90,011 pin accesses with that
  test. All are the same.
- Not checked: the speed of the real board, its electrical behaviour, and the SDK itself.
