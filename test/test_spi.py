import random

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip
from cocotb.triggers import ClockCycles, FallingEdge, Timer

CS, MOSI, MISO, SCK = 0, 1, 2, 3
LAST = 0x100
LIMIT = dict(timeout_time=10, timeout_unit="ms")


class Peer:
    """An SPI target that follows the mode definitions edge by edge. Records any clock that is too fast."""

    def __init__(self, dut, chip, mode, replies):
        self.dut, self.chip, self.replies = dut, chip, list(replies)
        self.cpol, self.cpha = mode >> 1, mode & 1
        self.got, self.gaps = [], []

    def put(self, bit):
        self.dut.uio_in.value = 0xFF & ~(1 << MISO) | bit << MISO

    def reply(self):
        return self.replies[len(self.got)] if len(self.got) < len(self.replies) else 0

    async def run(self):
        pin, bits, n, out, edge, t = self.chip.pin, 0, 0, 0, None, 0
        cs, sck = 1, self.cpol
        while True:
            await FallingEdge(self.dut.clk)
            t += 1
            now_cs, now_sck = pin(CS), pin(SCK)
            if None in (now_cs, now_sck):
                continue
            if now_cs < cs:
                assert now_sck == self.cpol, "clock is not idle when CS falls"
                n, edge, out = 0, None, self.reply()
                if not self.cpha:
                    self.put(out >> 7)
            if not now_cs and now_sck != sck:
                if edge is not None:
                    self.gaps.append(t - edge)
                edge = t
                leading = now_sck != self.cpol
                if leading != bool(self.cpha):          # sampling edge
                    bits, n = bits << 1 & 0xFF | pin(MOSI), n + 1
                    if n % 8 == 0:
                        self.got.append(bits)
                        if not self.cpha:
                            out = self.reply()
                elif self.cpha:
                    if n and n % 8 == 0:
                        out = self.reply()
                    self.put(out >> (7 - n % 8) & 1)
                else:
                    self.put(out >> (7 - n % 8) & 1)
            cs, sck = now_cs, now_sck


async def controller_mode(dut, mode):
    chip = await new_chip(dut)
    rng = random.Random(mode)
    send, reply = ([rng.randrange(256) for _ in range(5)] for _ in range(2))
    peer = Peer(dut, chip, mode, reply)
    await chip.run_file("spi_ctrl.s", defines=dict(CPOL=mode >> 1, CPHA=mode & 1))
    cocotb.start_soon(peer.run())
    got = []
    for i, byte in enumerate(send):
        await chip.xfer(hp.fifo_write(0, [byte | (LAST if i in (2, 4) else 0)]))
        await ClockCycles(dut.clk, 500)
        got.append(await chip.pop() & 0xFF)
    assert peer.got == send
    assert got == reply
    assert min(peer.gaps) == 25, "1 MHz clock"


class Driver:
    """An SPI controller with a given half period."""

    def __init__(self, dut, mode, half):
        self.dut, self.half, self.cpol, self.cpha = dut, half, mode >> 1, mode & 1
        self.level = {CS: 1, MOSI: 0, SCK: self.cpol}
        self.set()

    def set(self, **kw):
        self.level.update({dict(cs=CS, mosi=MOSI, sck=SCK)[k]: v for k, v in kw.items()})
        self.dut.uio_in.value = 0xF4 | sum(v << p for p, v in self.level.items())

    def miso(self):
        assert int(self.dut.uio_oe.value) >> MISO & 1, "MISO is not driven"
        return int(self.dut.uio_out.value) >> MISO & 1

    async def frame(self, data, nbits=None):
        self.set(cs=0)
        await Timer(500 + self.half, "ns")
        got = []
        for k in range(8 * len(data) if nbits is None else nbits):
            bit = data[k // 8] >> (7 - k % 8) & 1
            if k % 8 == 0:
                got.append(0)
            if self.cpha:
                self.set(sck=1 - self.cpol, mosi=bit)
                await Timer(self.half, "ns")
                got[-1] = got[-1] << 1 | self.miso()
                self.set(sck=self.cpol)
                await Timer(self.half, "ns")
            else:
                self.set(mosi=bit)
                await Timer(self.half, "ns")
                got[-1] = got[-1] << 1 | self.miso()
                self.set(sck=1 - self.cpol)
                await Timer(self.half, "ns")
                self.set(sck=self.cpol)
        await Timer(self.half, "ns")
        self.set(cs=1)
        await Timer(1000, "ns")
        return got


async def target_mode(dut, mode, half=250):
    chip = await new_chip(dut)
    drv = Driver(dut, mode, half)
    await chip.run_file("spi_target.s", defines=dict(CPHA=mode & 1))
    rng = random.Random(10 + mode)
    reply = [rng.randrange(1, 256) for _ in range(4)]
    await chip.xfer(hp.fifo_write(0, reply))
    await Timer(1, "us")
    for part in (reply[:3], reply[3:]):            # the byte fetched early must survive the end of the first frame
        data = [rng.randrange(256) for _ in part]
        assert await drv.frame(data) == part
        assert [await chip.pop() for _ in data] == data
        assert int(dut.uio_oe.value) >> MISO & 1 == 0, "MISO must be released between frames"
    return chip, drv


def modes(fn, name):
    for mode in range(4):
        def one(mode=mode):
            @cocotb.test(name=f"{name}_mode_{mode}", **LIMIT)
            async def t(dut):
                await fn(dut, mode)
            return t
        globals()[f"{name}_{mode}"] = one()


modes(controller_mode, "controller")
modes(target_mode, "target_2MHz")


@cocotb.test(**LIMIT)
async def target_recovers_from_a_short_frame(dut):
    chip, drv = await target_mode(dut, 0)
    await drv.frame([0xFF], nbits=5)
    await chip.xfer(hp.fifo_write(0, [0x5A]))
    await Timer(1, "us")
    assert await drv.frame([0xC3]) == [0x5A]
    assert await chip.pop() == 0xC3


@cocotb.test(**LIMIT)
async def two_cores_talk_to_each_other(dut):
    """Core 0 is the controller and core 1 the target, joined inside the chip."""
    chip = await new_chip(dut)
    dut.uio_in.value = 0
    await chip.xfer(hp.config(owner=1 << MISO, loopback=0xFF))
    await chip.run_file("spi_target.s", core=1)
    await chip.xfer(hp.fifo_write(1, [0x9C, 0x3E]))
    await chip.run_file("spi_ctrl.s", core=0)
    await chip.xfer(hp.fifo_write(0, [0x47, 0xB1 | LAST]))
    await ClockCycles(dut.clk, 1500)
    assert [await chip.pop(1) for _ in range(2)] == [0x47, 0xB1]
    assert [await chip.pop(0) & 0xFF for _ in range(2)] == [0x9C, 0x3E]
