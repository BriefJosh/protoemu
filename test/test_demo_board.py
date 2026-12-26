"""The demo-board script, unchanged, against the chip. Only the board library underneath it is replaced."""
import os
import random
import sys
import types

import cocotb
import hostproto_path  # noqa: F401
import demo_board
from asm import assemble
from chip import FIRMWARE
from cocotb.clock import Clock
from cocotb.task import bridge, resume
from cocotb.triggers import ClockCycles, Timer
from cocotb.utils import get_sim_time

GATES = os.environ.get("GATES") == "yes"
OP_NS = int(os.environ.get("OP_NS", 1000))      # time the board takes to read or write a port once
PERIOD = int(os.environ.get("PERIOD", 10000))   # clocks per ECG sample, 20 times faster than the real part
RUNS = int(os.environ.get("RUNS", 2))
LIMIT = dict(timeout_time=400, timeout_unit="ms", skip=GATES)


class Drivers:
    """The port that turns the board's own uio drivers on."""

    def __init__(self, board): self.board, self.on = board, 0

    @property
    def value(self): return self.on

    @value.setter
    @resume
    async def value(self, v):
        self.on = v
        self.board.pads()


class Board:
    """The parts of the ttboard library that the script uses, wired to the simulated chip."""

    def __init__(self, dut, op=OP_NS):
        self.dut, self.op = dut, op
        self.uio, self.mode, self.enabled = 0, 0, None
        self.shuttle = self
        self.faults, self.alarms = [], []       # clock counts of each marker and alarm edge
        self.trace = []
        self.uio_oe_pico = Drivers(self)
        dut.ena.value = 0
        dut.rst_n.value = 1
        dut.ui_in.value = 0
        dut.uio_in.value = 0

    # ttboard.util.platform
    @resume
    async def write_ui_in_byte(self, v):
        self.trace.append(("ui", v))
        if v & demo_board.ALARM and not int(self.dut.ui_in.value) & demo_board.ALARM:
            self.alarms.append(get_sim_time("ns") / 20)
        self.dut.ui_in.value = v
        await Timer(self.op, "ns")

    @resume
    async def write_uio_byte(self, v):
        self.trace.append(("uio", v))
        self.uio = v
        self.pads()
        await Timer(self.op, "ns")

    @resume
    async def read_uo_out_byte(self):
        await Timer(self.op, "ns")
        v = int(self.dut.uo_out.value)
        self.trace.append(("uo?", v))
        return v

    @resume
    async def read_uio_byte(self):
        await Timer(self.op, "ns")
        v = self.pads()
        self.trace.append(("uio?", v))
        return v

    def pads(self):
        """Pin levels: the board's or the chip's, or low through the board's pull-downs."""
        mine, chip = self.uio_oe_pico.value, self.dut.uio_oe.value
        chip = int(chip) if chip.is_resolvable else 0xFF        # before the reset the chip may drive any pin
        assert not mine & chip, f"board and chip both drive uio {mine & chip:08b}"
        self.dut.uio_in.value = self.uio & mine
        out = self.dut.uio_out.value
        return self.uio & mine | (int(out) & chip if out.is_resolvable else 0)

    # DemoBoard
    def get(self, name):
        self.enabled = name
        return self

    def enable(self): self.dut.ena.value = 1

    def clock_project_PWM(self, hz):
        assert hz == 50000000
        cocotb.start_soon(Clock(self.dut.clk, 20, unit="ns").start())

    @resume
    async def reset_project(self, on):
        self.dut.rst_n.value = 0 if on else 1
        await ClockCycles(self.dut.clk, 10)

    async def watch_marker(self):
        """Core 0's marker rises two clocks after the start of a fault."""
        was = "1"
        while True:
            await self.dut.uo_out.value_change
            now = str(self.dut.uo_out.value[2])         # the other pins may be unknown, for example MISO
            if now == "1" and was == "0":
                self.faults.append(get_sim_time("ns") / 20 - 2)
            was = now


def program(name, **defines):
    with open(os.path.join(FIRMWARE, name)) as f:
        return assemble(f.read(), defines)[0]


def install(board, monkey):
    """Make `import ttboard...` find the stand-in."""
    names = ("ttboard", "ttboard.util", "ttboard.util.platform", "ttboard.demoboard", "ttboard.mode")
    mods = {n: types.ModuleType(n) for n in names}
    for f in ("write_ui_in_byte", "write_uio_byte", "read_uo_out_byte", "read_uio_byte"):
        setattr(mods["ttboard.util.platform"], f, getattr(board, f))
    mods["ttboard"].util = mods["ttboard.util"]
    mods["ttboard.util"].platform = mods["ttboard.util.platform"]
    mods["ttboard.demoboard"].DemoBoard = types.SimpleNamespace(get=lambda: board)
    mods["ttboard.mode"].RPMode = types.SimpleNamespace(ASIC_RP_CONTROL=1)
    sys.modules.update(mods)
    monkey["read_hex"], demo_board.read_hex = demo_board.read_hex, dict(
        [("ecg.hex", program("ecg_ads1292r.s", PERIOD=PERIOD)), ("stopwatch.hex", program("stopwatch.s"))]).get


@cocotb.test(**LIMIT)
async def script_measures_its_own_reaction_time(dut):
    """main() from power-up: load both programs, play the monitor, and time it."""
    board, saved, seen = Board(dut, op=100), {}, []
    install(board, saved)
    begin, react = demo_board.Demo.begin, demo_board.Demo.react

    def slower(self):
        board.op = OP_NS                        # until here everything is quick, to keep the test short
        begin(self)

    def noted(self, delay):
        seen.append(react(self, delay))
        return seen[-1]
    demo_board.Demo.begin, demo_board.Demo.react = slower, noted
    watcher = cocotb.start_soon(board.watch_marker())
    try:
        await bridge(demo_board.main)(RUNS)
    finally:
        watcher.cancel()
        demo_board.Demo.begin, demo_board.Demo.react = begin, react
        demo_board.read_hex = saved["read_hex"]
    assert board.enabled == demo_board.PROJECT and board.mode == 1
    true = [a - f for f, a in zip(board.faults, board.alarms, strict=True)]
    dut._log.info("measured %s clocks, errors %s", seen, [m - t for m, t in zip(seen, true, strict=True)])
    assert len(seen) == RUNS
    assert all(abs(m - t) <= 3 for m, t in zip(seen, true))
    assert all(2 * PERIOD < m < 3 * PERIOD for m in seen), "the monitor missed a sample"
    if "TRACE" in os.environ:
        with open(os.environ["TRACE"], "w") as f:
            f.writelines(f"{k} {v}\n" for k, v in board.trace)
