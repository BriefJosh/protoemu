import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip
from cocotb.triggers import ClockCycles, Event, FallingEdge, First, Timer
from cocotb.utils import get_sim_time

SCL, SDA = 2, 3
START, STOP, READ, NACK = 0x100, 0x200, 0x400, 0x800
OPEN_DRAIN = 0b1100
LIMIT = dict(timeout_time=20, timeout_unit="ms")
FAST = dict(low=1300, high=600, setup=100, start=600, stop=600, free=1300)
STANDARD = dict(low=4700, high=4000, setup=250, start=4700, stop=4000, free=4700)


class Bus:
    """Two wires with pull-ups. Checks every transfer against the I2C timing table.

    `lazy` looks at the wires only after something moved. It cannot be used with Memory, which counts clocks.
    """

    def __init__(self, dut, chip, rules, lazy=False):
        self.dut, self.chip, self.rules, self.lazy = dut, chip, rules, lazy
        self.moved = Event()
        self.scl = self.sda = 1             # what the test side does: 0 pulls low
        self.line = (1, 1)
        self.events, self.watchers = [], []
        cocotb.start_soon(self.run())

    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        if name in ("scl", "sda"):
            self.moved.set()

    async def run(self):
        rise = fall = change = stop = start = -10**9
        while True:
            if self.lazy:
                if not self.moved.is_set():
                    await First(self.moved.wait(), self.dut.uio_oe.value_change)
                self.moved.clear()
            await FallingEdge(self.dut.clk)
            t = get_sim_time("ns")
            for p in (SCL, SDA):
                assert self.chip.pin(p) != 1, "an open-drain pin was driven high"
            scl = int(self.scl and self.chip.pin(SCL) is None)
            sda = int(self.sda and self.chip.pin(SDA) is None)
            old_scl, old_sda = self.line
            self.line = (scl, sda)
            self.dut.uio_in.value = 0xF3 | scl << SCL | sda << SDA
            need = lambda name, since: None if t - since >= self.rules[name] else self.fail(name, t - since)
            if scl > old_scl:
                need("low", fall); need("setup", change); rise = t
            if scl < old_scl:
                need("high", rise); need("start", start); fall = t
            if sda != old_sda:
                change = t
                if scl and old_scl:
                    if sda: need("stop", rise); stop = t; self.events.append("P")
                    else: need("start", rise); need("free", stop); start = t; self.events.append("S")
            for w in self.watchers:
                w(old_scl, old_sda, scl, sda)

    def fail(self, name, got):
        raise AssertionError(f"I2C timing: {name} was {got} ns, the minimum is {self.rules[name]} ns")


class Memory:
    """A test-side I2C target with 256 registers. Can stretch the clock after each byte."""

    def __init__(self, bus, address, stretch=0):
        self.bus, self.address, self.stretch, self.reg = bus, address, stretch, {}
        self.n, self.byte, self.state, self.ptr, self.hold = 0, 0, "idle", 0, 0
        bus.watchers.append(self.step)

    def step(self, old_scl, old_sda, scl, sda):
        bus = self.bus
        if self.hold:
            self.hold -= 1
            if not self.hold: bus.scl = 1
        if scl and old_scl and sda != old_sda:
            self.state, self.n, self.byte = ("idle" if sda else "address"), 0, 0
            bus.sda = 1
        elif scl > old_scl and self.state != "idle":
            if self.n < 8: self.byte = self.byte << 1 | sda
            elif self.state == "read" and sda: self.state = "idle"
            self.n += 1
        elif scl < old_scl and self.state != "idle":
            if self.n == 9:
                self.n, self.byte = 0, 0
                bus.sda = 1
                self.state = {"address": self.next, "pointer": "write"}.get(self.state, self.state)
            if self.state == "read":
                if self.n == 0: self.out = self.reg.get(self.ptr, 0xFF); self.ptr += 1
                bus.sda = self.out >> (7 - self.n) & 1 if self.n < 8 else 1
            elif self.n == 8:
                if self.state == "address":
                    if self.byte >> 1 != self.address: self.state = "idle"; return
                    self.next = "read" if self.byte & 1 else "pointer"
                elif self.state == "pointer": self.ptr = self.byte
                else: self.reg[self.ptr] = self.byte; self.ptr += 1
                bus.sda = 0
                if self.stretch: bus.scl, self.hold = 0, self.stretch


async def command(chip, words):
    """Send words to the controller firmware and return (byte, acknowledge) for each."""
    out = []
    for w in words:
        await chip.xfer(hp.fifo_write(0, [w]))
        while not (await chip.status())["tx_level"]:
            pass
        v = await chip.pop()
        out.append((v >> 1 & 0xFF, v & 1))
    return out


async def controller(dut, rules, stretch=0, **defines):
    chip = await new_chip(dut)
    await chip.xfer(hp.config(open_drain=OPEN_DRAIN))
    bus = Bus(dut, chip, rules)
    memory = Memory(bus, 0x50, stretch)
    await chip.run_file("i2c_ctrl.s", defines=defines)
    got = await command(chip, [START | 0xA0, 0x07, 0x12, STOP | 0x34])
    assert got == [(0xA0, 0), (0x07, 0), (0x12, 0), (0x34, 0)]
    assert memory.reg == {7: 0x12, 8: 0x34}
    got = await command(chip, [START | 0xA0, 0x07, START | 0xA1, READ, READ | NACK | STOP])
    assert got[3:] == [(0x12, 0), (0x34, 1)]
    got = await command(chip, [START | STOP | 0x66])
    assert got == [(0x66, 1)], "nobody answers address 0x33"
    await Timer(10, "us")
    assert "".join(bus.events) == "SPSSPSP"


@cocotb.test(**LIMIT)
async def controller_400k(dut):
    await controller(dut, FAST)


@cocotb.test(**LIMIT)
async def controller_100k(dut):
    await controller(dut, STANDARD, LOW=260, HIGH=240)


@cocotb.test(**LIMIT)
async def controller_accepts_clock_stretching(dut):
    await controller(dut, FAST, stretch=600)


class Driver:
    """A test-side I2C controller at the fastest timing the standard allows for 400 kHz."""

    def __init__(self, bus):
        self.bus = bus

    async def start(self):
        self.bus.sda = 1; await Timer(1400, "ns")
        self.bus.scl = 1; await Timer(700, "ns")
        self.bus.sda = 0; await Timer(700, "ns")
        self.bus.scl = 0

    async def stop(self):
        self.bus.sda = 0; await Timer(1400, "ns")
        self.bus.scl = 1; await Timer(700, "ns")
        self.bus.sda = 1; await Timer(1500, "ns")

    async def bit(self, v):
        await Timer(100, "ns")
        self.bus.sda = v; await Timer(1240, "ns")
        self.bus.scl = 1; await Timer(640, "ns")
        got = self.bus.line[1]
        self.bus.scl = 0
        return got

    async def byte(self, v, ack=1):
        got = 0
        for i in range(8):
            got = got << 1 | await self.bit(v >> (7 - i) & 1)
        return got, await self.bit(ack)


@cocotb.test(**LIMIT)
async def target_400k(dut):
    chip = await new_chip(dut)
    await chip.xfer(hp.config(open_drain=OPEN_DRAIN))
    bus = Bus(dut, chip, FAST)
    await chip.run_file("i2c_target.s")
    d = Driver(bus)
    for _ in range(2):                                      # the second round checks that it recovers
        await d.start()
        assert [(await d.byte(v))[1] for v in (0x84, 14, 0xAB, 0xCD, 0xEF)] == [0] * 5
        await d.stop()
        await d.start()
        assert (await d.byte(0x24 << 1))[1] == 1, "must ignore other addresses"
        await d.stop()
        await d.start()
        await d.byte(0x84); await d.byte(14)
        await d.start()                                     # repeated START
        assert (await d.byte(0x85))[1] == 0
        got = [(await d.byte(0xFF, ack))[0] for ack in (0, 0, 1)]
        await d.stop()
        assert got == [0xAB, 0xCD, 0xEF], "registers 14, 15 and 0"


@cocotb.test(**LIMIT)
async def two_cores_talk_to_each_other(dut):
    """Core 0 is the controller and core 1 the target, on open-drain wires inside the chip."""
    chip = await new_chip(dut)
    dut.uio_in.value = 0
    await chip.xfer(hp.config(open_drain=OPEN_DRAIN, loopback=0xFF))
    await chip.run_file("i2c_target.s", core=1)
    await chip.run_file("i2c_ctrl.s", core=0)
    got = await command(chip, [START | 0x84, 3, STOP | 0x77, START | 0x84, 3, START | 0x85, READ | NACK | STOP])
    assert [a for _, a in got] == [0, 0, 0, 0, 0, 0, 1]
    assert got[-1][0] == 0x77
