"""The PPG sensor program against a monitor written from the MAX30102 datasheet (19-7740 rev 1)."""
import os
from itertools import groupby

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from asm import assemble
from chip import FIRMWARE, new_chip
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time
from test_i2c import FAST, SCL, Bus, Driver

INT = 4
OPEN_DRAIN = 0b11100
STATUS, ENABLE, WR_PTR, OVERFLOW, RD_PTR, DATA, FIFO_CONFIG, MODE, PART = 0, 2, 4, 5, 6, 7, 8, 9, 0xFF
DETACHED, DROPPED, FROZEN, STUCK = 1, 2, 3, 4
PERIOD = 25000                                  # clocks per sample in most tests, a twentieth of the real time
GATES = os.environ.get("GATES") == "yes"
LIMIT = dict(timeout_time=60, timeout_unit="ms")
LONG = dict(LIMIT, skip=GATES)                  # left out of the slow gate-level run


def fault(kind, length=0, delay=0): return kind << 28 | length << 16 | delay


def waveform():
    with open(os.path.join(FIRMWARE, "ppg_max30102.s")) as f:
        text = f.read()
    words = assemble(text)[0][-int(text.split(".equ WAVELEN,")[1].split()[0]):]
    return [((w >> 16) * 4, (w & 0xFFFF) * 4) for w in reversed(words)]


def follows(seen, wave):
    """True if the readings are consecutive samples of the loop. None stands for any sample."""
    n = len(wave)
    return any(all(s is None or s == wave[(i + k) % n] for k, s in enumerate(seen)) for i in range(n))


class Monitor(Driver):
    async def write(self, reg, *data):
        await self.start()
        acks = [(await self.byte(v))[1] for v in (0xAE, reg, *data)]
        await self.stop()
        assert not any(acks), "the sensor must acknowledge every byte"

    async def read(self, reg, count=1):
        await self.start()
        assert [(await self.byte(v))[1] for v in (0xAE, reg)] == [0, 0]
        await self.start()
        assert (await self.byte(0xAF))[1] == 0
        got = [(await self.byte(0xFF, int(k == count - 1)))[0] for k in range(count)]
        await self.stop()
        return got

    async def unread(self):
        w, _, r = await self.read(WR_PTR, 3)
        return (w - r) % 32

    async def samples(self, count, leds=2):
        d = await self.read(DATA, 3 * leds * count)
        v = [int.from_bytes(bytes(d[i:i + 3]), "big") for i in range(0, len(d), 3)]
        return list(zip(*[iter(v)] * leds))

    async def new_samples(self, count):
        """Poll the pointers, as drivers do, until at least this many samples have been read."""
        out = []
        while len(out) < count:
            n = await self.unread()
            if n:
                out += await self.samples(n)
            await Timer(100, "us")
        return out


async def sensor(dut, mode=3, period=PERIOD):
    chip = await new_chip(dut)
    await chip.xfer(hp.config(open_drain=OPEN_DRAIN))
    m = Monitor(Bus(dut, chip, FAST, lazy=True))
    await chip.run_file("ppg_max30102.s", defines=dict(PERIOD=period), direct=True)
    await Timer(5, "us")
    assert await m.read(PART) == [0x15]
    await m.write(MODE, 0x40)
    assert await m.read(MODE) == [0], "the reset bit clears itself"
    await m.write(FIFO_CONFIG, 0x00, mode, 0x27)
    await m.write(WR_PTR, 0, 0, 0)
    return chip, m


@cocotb.test(**LIMIT)
async def registers(dut):
    chip, m = await sensor(dut, mode=0)
    assert await m.read(FIFO_CONFIG, 3) == [0, 0, 0x27]
    assert await m.read(PART, 2) == [0x15, 0x15], "the address stops at 0xFF"
    await m.write(PART, 0x00)
    assert await m.read(PART) == [0x15]
    await Timer(3 * PERIOD * 20, "ns")
    assert await m.unread() == 0, "no samples before a mode is chosen"
    await m.write(MODE, 0x40)
    assert await m.read(FIFO_CONFIG, 3) == [0, 0, 0]


@cocotb.test(**LONG)
async def plays_the_recording(dut):
    chip, m = await sensor(dut)
    seen = await m.new_samples(12)
    assert follows(seen, waveform()), seen


@cocotb.test(**LIMIT)
async def heart_rate_mode_has_one_reading(dut):
    chip, m = await sensor(dut, mode=2)
    await Timer(5 * PERIOD * 20, "ns")
    n = await m.unread()
    assert n >= 4
    red = [s[0] for s in await m.samples(n, leds=1)]
    assert follows(red, [w[0] for w in waveform()]), red
    assert await m.unread() <= 1


@cocotb.test(**LONG)
async def fifo_overflows_and_recovers(dut):
    chip, m = await sensor(dut, period=5000)
    await Timer(36 * 5000 * 20, "ns")
    w, lost, r = await m.read(WR_PTR, 3)
    assert w == r and 3 <= lost <= 6, "full: the pointers meet and the lost samples are counted"
    seen = await m.samples(1)
    w2, lost2, r2 = await m.read(WR_PTR, 3)
    assert (lost2, r2) == (0, 1) and w2 in (0, 1)
    await m.write(MODE, 0x83)                       # shut down, so that the queue stays as it is
    n = await m.unread() or 32
    seen += await m.samples(31)
    assert follows(seen, waveform())
    assert await m.unread() == n - 31


@cocotb.test(**LONG)
async def interrupt_pin(dut):
    chip, m = await sensor(dut, period=100000)
    await m.write(ENABLE, 0x40)
    await m.read(STATUS)
    for clear in (lambda: m.read(STATUS), lambda: m.samples(1)):
        assert chip.pin(INT) is None
        while chip.pin(INT) is None:
            await dut.uio_oe.value_change
        await clear()


@cocotb.test(**LONG)
async def sample_clock_does_not_drift(dut):
    """Three samples at the real rate, 100 per second."""
    chip, m = await sensor(dut, period=500000)
    await m.write(ENABLE, 0x40)
    times = []
    for _ in range(3):
        await m.read(STATUS)
        while chip.pin(INT) is None:
            await dut.uio_oe.value_change
        times.append(get_sim_time("ns") / 20)
    late = [t - times[0] - 500000 * k for k, t in enumerate(times)]
    dut._log.info("error in clocks: %s", late)
    assert max(map(abs, late)) <= 2


@cocotb.test(**LONG)
async def faults(dut):
    chip, m = await sensor(dut)
    wave = waveform()
    await m.new_samples(2)
    await chip.xfer(hp.fifo_write(0, [fault(DETACHED, length=2, delay=2)]))
    got = await m.new_samples(7)
    bad = [k for k, s in enumerate(got) if s == (200, 240)]
    assert len(bad) == 2 and bad[1] == bad[0] + 1
    assert follows([None if k in bad else s for k, s in enumerate(got)], wave), got

    await chip.xfer(hp.fifo_write(0, [fault(FROZEN, length=3)]))
    got = got[-1:] + await m.new_samples(8)
    longest = max(len(list(same)) for _, same in groupby(got))
    assert longest == 4, "one good reading and three copies"

    await chip.xfer(hp.fifo_write(0, [fault(DROPPED)]))
    await Timer(2 * PERIOD * 20, "ns")
    await m.samples(await m.unread() or 1)
    await Timer(3 * PERIOD * 20, "ns")
    assert await m.unread() == 0, "the write pointer stands still"

    await chip.xfer(hp.fifo_write(0, [fault(STUCK, length=2)]))
    while chip.pin(SCL) is None:
        await dut.uio_oe.value_change
    t = get_sim_time("ns")
    while chip.pin(SCL) == 0:
        await dut.uio_oe.value_change
    assert abs((get_sim_time("ns") - t) / 20 - 2 * PERIOD) <= 2, "SCL is held low for two samples"
    await Timer(2, "us")
    assert follows(await m.new_samples(3), wave), "works again afterwards"


@cocotb.test(**LONG)
async def answers_at_any_moment(dut):
    """Address the sensor at every moment around its own deadlines, when it is busiest."""
    period = 4000
    chip, m = await sensor(dut, period=period)
    await chip.xfer(hp.fifo_write(0, [fault(FROZEN, length=4000)]))       # the longest path through the program
    await Timer(3 * period * 20, "ns")
    await m.write(ENABLE, 0x40)
    await m.read(STATUS)
    while chip.pin(INT) is None:
        await dut.uio_oe.value_change
    t0 = get_sim_time("ns")                             # one sample was just added
    n = 0
    for early in [500 + k for k in range(-90, 60, 6)] + list(range(-90, 60, 6)):
        n += 1
        await Timer(t0 + n * period * 20 - early * 20 - get_sim_time("ns"), "ns")
        m.bus.sda = 0                                   # SDA falls `early` clocks before the sample is added
        await Timer(600, "ns")
        m.bus.scl = 0
        assert (await m.byte(0xAE))[1] == 0, f"no answer {early} clocks before a deadline"
        await m.stop()
