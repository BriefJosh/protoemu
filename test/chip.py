"""Shared helpers: clock and reset, a host SPI driver, and pin access."""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import hostproto as hp  # noqa: E402
from asm import assemble  # noqa: E402

FIRMWARE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "firmware")


class Chip:
    def __init__(self, dut):
        self.dut = dut
        self.ui = 0b00000100          # host CS_n high

    def set_ui(self, bit, v):
        self.ui = (self.ui & ~(1 << bit)) | (v << bit)
        self.dut.ui_in.value = self.ui

    async def start(self):
        cocotb.start_soon(Clock(self.dut.clk, 20, unit="ns").start())
        self.dut.ena.value = 1
        self.dut.uio_in.value = 0xFF
        self.dut.ui_in.value = self.ui
        self.dut.rst_n.value = 0
        await ClockCycles(self.dut.clk, 10)
        self.dut.rst_n.value = 1
        await ClockCycles(self.dut.clk, 5)
        await FallingEdge(self.dut.clk)

    async def bits(self, data, nbits=None, half=100):
        """Send bits in one CS_n-low frame and return the bits read back."""
        nbits = 8 * len(data) if nbits is None else nbits
        got = 0
        self.set_ui(2, 0)
        await Timer(half, "ns")
        for i in range(nbits):
            self.set_ui(1, data[i // 8] >> (7 - i % 8) & 1)
            await Timer(half, "ns")
            got = got << 1 | int(self.dut.uo_out.value[0])
            self.set_ui(0, 1)
            await Timer(half, "ns")
            self.set_ui(0, 0)
        await Timer(half, "ns")
        self.set_ui(2, 1)
        await Timer(2 * half, "ns")
        return got

    async def xfer(self, data):
        return (await self.bits(data)).to_bytes(len(data), "big")

    async def load(self, source, core=0, defines=None, direct=False):
        """Load through the host port. `direct` writes the memory model instead, which saves 8 s for a long program."""
        words, _ = assemble(source, defines)
        await self.xfer(hp.ctrl(core, 0))        # memory can only be written while the core is halted
        if direct and os.environ.get("GATES") != "yes":
            top = self.dut.user_project
            sram = (top.two.u_mem1 if core else top.u_mem0).sram
            for i, w in enumerate(words):
                sram.i_SRAM_1P_behavioral_bm_bist.memory[i].value = w
            await ClockCycles(self.dut.clk, 2)
            await FallingEdge(self.dut.clk)
        else:
            await self.xfer(hp.write_mem(core, 0, words))

    async def run(self, source, core=0, defines=None, direct=False):
        await self.load(source, core, defines, direct)
        await self.xfer(hp.ctrl(core, hp.RUN | hp.RESTART))

    async def run_file(self, name, core=0, defines=None, direct=False):
        with open(os.path.join(FIRMWARE, name)) as f:
            await self.run(f.read(), core, defines, direct)

    async def pop(self, core=0):
        return hp.reply_words(await self.xfer(hp.fifo_read(core)), 2)[0]

    async def status(self, core=0):
        return hp.parse_status(await self.xfer(hp.status()))[core]

    async def results(self, source, count):
        """Run a program and return the first `count` words it pushes."""
        await self.run(source)
        return [await self.pop() for _ in range(count)]

    def pin(self, p):
        """Level of a protocol pin, or None when the chip is not driving it."""
        return int(self.dut.uio_out.value[p]) if int(self.dut.uio_oe.value[p]) else None


async def new_chip(dut):
    chip = Chip(dut)
    await chip.start()
    return chip
