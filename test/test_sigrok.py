"""A second opinion: sigrok's decoders read the pins. They know nothing about this project.

Skipped when sigrok-cli is not installed.
"""
import os
import re
import shutil
import subprocess
import tempfile

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip
from cocotb.triggers import First, Timer
from cocotb.utils import get_sim_time
from test_ecg import RREG, SDATAC, START, Monitor
from test_i2c import FAST, READ, STOP, Bus, NACK, command
from test_i2c import START as I2C_START
from test_ppg import FIFO_CONFIG, MODE, OPEN_DRAIN, PART, WR_PTR
from test_ppg import Monitor as PulseMonitor
from test_ps2 import key, keyboard
from test_spi import LAST, Driver

SIGROK = os.environ.get("SIGROK_CLI") or shutil.which("sigrok-cli")
STEP = 40                                       # ns per sample, 25 MHz
OPTIONS = dict(skip=not SIGROK or os.environ.get("GATES") == "yes", timeout_time=20, timeout_unit="ms")


class Tap:
    """Records the levels on the eight protocol wires, like a logic analyser."""

    def __init__(self, dut):
        self.dut, self.trace = dut, []
        cocotb.start_soon(self.run())

    async def run(self):
        d = self.dut
        while True:
            oe, out, other = (int(x.value) for x in (d.uio_oe, d.uio_out, d.uio_in))
            self.trace.append((get_sim_time("ns"), oe & out | ~oe & other & 255))
            await First(d.uio_oe.value_change, d.uio_out.value_change, d.uio_in.value_change)
            await Timer(1, "ns")

    def decode(self, decoder, rows):
        """Lines printed by sigrok, without the decoder's name."""
        data, (t, level) = bytearray(), self.trace[0]
        for t2, level2 in self.trace[1:] + [(get_sim_time("ns"), 0)]:
            data += bytes([level]) * (int(t2 // STEP) - int(t // STEP))
            t, level = t2, level2
        with tempfile.NamedTemporaryFile(suffix=".bin") as f:
            f.write(data)
            f.flush()
            out = subprocess.run([SIGROK, "-I", f"binary:numchannels=8:samplerate={10 ** 9 // STEP}", "-i", f.name,
                                  "-P", decoder, "-A", f"{decoder.split(':')[0]}={rows}"],
                                 capture_output=True, text=True, check=True).stdout
        return [line.split(": ", 1)[1] for line in out.splitlines()]


@cocotb.test(**OPTIONS)
async def uart(dut):
    chip = await new_chip(dut)
    await chip.run_file("uart_tx.s")
    tap = Tap(dut)
    text = b"ECG!"
    await chip.xfer(hp.fifo_write(0, list(text)))
    await Timer(400, "us")
    assert tap.decode("uart:rx=0:format=hex", "rx-data") == [f"{c:02X}" for c in text]
    assert tap.decode("uart:rx=0", "rx-warnings") == []


@cocotb.test(**OPTIONS)
async def spi_in_every_mode(dut):
    chip = await new_chip(dut)
    for mode in range(4):
        cpol, cpha = mode >> 1, mode & 1
        await chip.run_file("spi_ctrl.s", defines=dict(CPOL=cpol, CPHA=cpha))
        await Timer(2, "us")
        tap = Tap(dut)
        await chip.xfer(hp.fifo_write(0, [0x3A, 0xC5, LAST | 0x81]))
        await Timer(40, "us")
        seen = tap.decode(f"spi:cs=0:mosi=1:miso=2:clk=3:cpol={cpol}:cpha={cpha}", "mosi-data")
        assert seen == ["3A", "C5", "81"], f"mode {mode}"
    await chip.run_file("spi_target.s", defines=dict(CPHA=0))
    await chip.xfer(hp.fifo_write(0, [0x5E, 0x17]))
    drv = Driver(dut, 0, 250)
    await Timer(2, "us")
    tap = Tap(dut)
    await drv.frame([0x00, 0xFF])
    assert tap.decode("spi:cs=0:mosi=1:miso=2:clk=3", "miso-data") == ["5E", "17"]


@cocotb.test(**OPTIONS)
async def i2c(dut):
    """Both roles at once, on wires inside the chip."""
    chip = await new_chip(dut)
    dut.uio_in.value = 0xFF
    await chip.xfer(hp.config(open_drain=0b1100, loopback=0xFF))
    await chip.run_file("i2c_target.s", core=1)
    await chip.run_file("i2c_ctrl.s", core=0)
    tap = Tap(dut)
    await command(chip, [I2C_START | 0x84, 3, STOP | 0x77, I2C_START | 0x84, 3, I2C_START | 0x85, READ | NACK | STOP])
    await Timer(5, "us")
    assert tap.decode("i2c:scl=2:sda=3", "addr-data") == [
        "Start", "Write", "Address write: 42", "ACK", "Data write: 03", "ACK", "Data write: 77", "ACK", "Stop",
        "Start", "Write", "Address write: 42", "ACK", "Data write: 03", "ACK",
        "Start repeat", "Read", "Address read: 42", "ACK", "Data read: 77", "NACK", "Stop"]


@cocotb.test(**OPTIONS)
async def ecg_sensor(dut):
    chip = await new_chip(dut)
    m = Monitor(dut)
    await chip.run_file("ecg_ads1292r.s", defines=dict(PERIOD=20000), direct=True)
    await Timer(20, "us")
    tap = Tap(dut)
    await m.command(SDATAC)
    await m.command(RREG, 0, 0)
    await m.command(0x10)
    await m.command(START)
    await m.ready()
    status, ch1, ch2 = await m.sample()
    frame = b"".join((v & 0xFFFFFF).to_bytes(3, "big") for v in (status, ch1, ch2))
    seen = tap.decode("spi:cs=0:mosi=1:miso=2:clk=3:cpha=1", "miso-data")
    assert seen[3] == "73", "the ID register"
    assert seen[-9:] == [f"{b:02X}" for b in frame] and seen[-9] == "C0"


@cocotb.test(**OPTIONS)
async def ppg_sensor(dut):
    chip = await new_chip(dut)
    await chip.xfer(hp.config(open_drain=OPEN_DRAIN))
    m = PulseMonitor(Bus(dut, chip, FAST, lazy=True))
    await chip.run_file("ppg_max30102.s", defines=dict(PERIOD=25000), direct=True)
    await Timer(5, "us")
    tap = Tap(dut)
    await m.read(PART)
    await m.write(FIFO_CONFIG, 0, 3)
    red, infrared = (await m.new_samples(1))[0]
    seen = tap.decode("i2c:scl=2:sda=3", "addr-data")
    assert seen[:12] == ["Start", "Write", "Address write: 57", "ACK", "Data write: FF", "ACK",
                         "Start repeat", "Read", "Address read: 57", "ACK", "Data read: 15", "NACK"]
    data = "".join(re.findall(r"Data read: (\w\w)", " ".join(seen)))
    assert f"{red:06X}{infrared:06X}" in data
    assert tap.decode("i2c:scl=2:sda=3", "warnings") == []


@cocotb.test(**OPTIONS)
async def ps2_keyboard(dut):
    """The decoder ends a byte at the next falling clock edge. Computers make one by holding the clock after each byte."""
    chip, pc = await keyboard(dut)
    tap = Tap(dut)
    codes = [0x1C, 0xF0, 0x1C, 0xE0, 0x75, 0xFF, 0x01]
    for i in range(0, len(codes), 4): await key(chip, *codes[i:i + 4])
    for c in codes:
        assert await pc.byte() == c
        await pc.until(lambda: pc.line[0], 60, "end of the last clock pulse")
        await Timer(1, "us")
        await pc.hold()
        pc.pull(clk=1)
    await Timer(20, "us")
    assert tap.decode("ps2:clk=2:data=3", "word") == [f"Data: {c:02x}" for c in codes]
    assert tap.decode("ps2:clk=2:data=3", "parity-ok:parity-err") == ["Parity OK"] * len(codes)
