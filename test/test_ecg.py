"""The ECG sensor program against a monitor written from the ADS1292R datasheet (TI SBAS502C)."""
import os

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from asm import assemble
from chip import FIRMWARE, new_chip
from cocotb.triggers import ClockCycles, FallingEdge, First, Timer
from cocotb.utils import get_sim_time

CS, DIN, DOUT, SCLK, DRDY = 0, 1, 2, 3, 4
START, STOP, RESET, RDATAC, SDATAC, RDATA, RREG, WREG = 0x08, 0x0A, 0x06, 0x10, 0x11, 0x12, 0x20, 0x40
DETACHED, DROPPED, FROZEN, STUCK = 1, 2, 3, 4
FAST = 20000                                    # clocks per sample in most tests, a tenth of the real time
FLIP = 200                                      # the sensor changes the frame 4 us before DRDY falls
GATES = os.environ.get("GATES") == "yes"
LIMIT = dict(timeout_time=60, timeout_unit="ms")
LONG = dict(LIMIT, skip=GATES)                  # left out of the slow gate-level run


def fault(kind, length=0, delay=0): return kind << 28 | length << 16 | delay


def waveform(name, first="wave"):
    """The samples stored in the program, as the 24-bit codes the monitor should read."""
    with open(os.path.join(FIRMWARE, name)) as f:
        text = f.read()
    n = int(text.split(".equ WAVELEN,")[1].split()[0])
    words = assemble(text)[0][-n:]
    return [(h << 8) - (h >> 15 << 24) for w in words for h in (w & 0xFFFF, w >> 16)]


class Monitor:
    """SPI mode 1 controller. `half` is half an SCLK period in ns."""

    def __init__(self, dut, half=500):
        self.dut, self.half = dut, half
        self.level = {CS: 1, DIN: 0, SCLK: 0}
        self.put()

    def put(self, **kw):
        self.level.update({dict(cs=CS, din=DIN, sclk=SCLK)[k]: v for k, v in kw.items()})
        self.dut.uio_in.value = 0xFF & ~0b1011 | sum(v << p for p, v in self.level.items())

    def pin(self, p):
        assert int(self.dut.uio_oe.value) >> p & 1, f"pin {p} is not driven"
        return int(self.dut.uio_out.value) >> p & 1

    async def select(self):
        self.put(cs=0)
        await Timer(500, "ns")

    async def release(self):
        await Timer(8, "us")                    # four tCLK before CS may rise
        self.put(cs=1)
        await Timer(4, "us")                    # two tCLK
        assert not int(self.dut.uio_oe.value) >> DOUT & 1, "DOUT must float while CS is high"

    async def send(self, *data):
        """Clock bytes in and return the bytes that came out."""
        got = []
        for byte in data:
            v = 0
            for i in range(8):
                self.put(sclk=1, din=byte >> (7 - i) & 1)
                await Timer(self.half, "ns")
                v = v << 1 | self.pin(DOUT)
                self.put(sclk=0)
                await Timer(self.half, "ns")
            got.append(v)
        return got

    async def command(self, *data):
        await self.select()
        got = []
        for byte in data:
            got += await self.send(byte)
            if self.half < 500 and data[0] not in (0, RDATA):
                await Timer(8, "us")            # four tCLK to decode each command byte. Only slower clocks may skip it.
        await self.release()
        return got

    async def ready(self):
        """Wait for DRDY to fall. Returns the time in clocks."""
        while self.pin(DRDY) == 0:
            await self.dut.uio_out.value_change
        while self.pin(DRDY) == 1:
            await self.dut.uio_out.value_change
        return get_sim_time("ns") / 20

    @staticmethod
    def frame(got):
        words = [int.from_bytes(bytes(got[i:i + 3]), "big") for i in (0, 3, 6)]
        return words[0], *(w - (w >> 23 << 24) for w in words[1:])

    async def sample(self):
        """Read one frame in continuous mode: (status, channel 1, channel 2)."""
        await Timer(2, "us")
        return self.frame(await self.command(*[0] * 9))


async def sensor(dut, half=500, period=FAST):
    chip = await new_chip(dut)
    m = Monitor(dut, half)
    await chip.run_file("ecg_ads1292r.s", defines=dict(PERIOD=period), direct=True)
    await Timer(20, "us")
    return chip, m


async def configure(m):
    """The order the datasheet gives: stop continuous mode, set registers, go back to it, start."""
    await m.command(SDATAC)
    assert (await m.command(RREG, 0, 0))[2] == 0x73, "ID of the ADS1292R"
    await m.command(WREG | 1, 1, 0x01, 0xE0)            # 250 samples/s, lead-off comparators and reference on
    assert (await m.command(RREG | 1, 1, 0, 0))[2:] == [0x01, 0xE0]
    await m.command(RDATAC)
    await m.command(START)


def follows(seen, wave):
    """True if the readings are consecutive samples of the loop."""
    n = len(wave)
    return any(all(s == wave[(i + k) % n] for k, s in enumerate(seen)) for i in range(n))


@cocotb.test(**LIMIT)
async def registers(dut):
    chip, m = await sensor(dut)
    await m.command(RREG, 0, 0)                         # ignored: the part wakes up in continuous mode
    await m.command(SDATAC)
    got = await m.command(RREG, 11, *[0] * 12)
    assert got[2:] == [0x73, 0x02, 0x80, 0x10, 0, 0, 0, 0, 0, 0, 0x02, 0x0C]
    await m.command(WREG, 2, 0xFF, 0x01, 0xA0)
    got = await m.command(RREG, 2, 0, 0, 0)
    assert got[2:] == [0x73, 0x01, 0xA0], "the ID cannot be written"
    await m.command(RESET)
    await m.command(SDATAC)
    assert (await m.command(RREG | 1, 1, 0, 0))[2:] == [0x02, 0x80]


@cocotb.test(**LIMIT)
async def plays_the_recording(dut):
    chip, m = await sensor(dut)
    await configure(m)
    seen = []
    for _ in range(12):
        await m.ready()
        status, ch1, ch2 = await m.sample()
        assert (status, ch1) == (0xC00000, 0)
        seen.append(ch2)
    assert follows(seen, waveform("ecg_ads1292r.s")), seen


@cocotb.test(**LONG)
async def cs_may_stay_low(dut):
    """One long CS-low period. Also reads a frame twice, and only the start of another."""
    chip, m = await sensor(dut)
    await configure(m)
    await m.ready()
    await m.select()
    seen = []
    for k in range(6):
        await m.ready()
        await Timer(1, "us")
        if k == 2:
            seen.append(m.frame(await m.send(*[0] * 5, 0, 0, 0, 0))[2])
        elif k == 3:
            a = await m.send(*[0] * 18)
            assert a[:9] == a[9:], "reading on repeats the frame"
            seen.append(m.frame(a[:9])[2])
        elif k == 4:
            await m.send(0, 0, 0, 0)
            seen.append(None)
        else:
            seen.append(m.frame(await m.send(*[0] * 9))[2])
    wave = waveform("ecg_ads1292r.s")
    n = len(wave)
    assert any(all(s is None or s == wave[(i + k) % n] for k, s in enumerate(seen)) for i in range(n)), seen


@cocotb.test(**LONG)
async def cs_may_be_low_from_the_start(dut):
    """The device under test holds CS low before the sensor program runs, and never lets go."""
    chip = await new_chip(dut)
    m = Monitor(dut)
    m.put(cs=0)
    await chip.run_file("ecg_ads1292r.s", defines=dict(PERIOD=FAST), direct=True)
    await Timer(20, "us")
    await m.send(SDATAC)
    assert (await m.send(RREG, 0, 0))[2] == 0x73, "the first command was lost"
    await m.send(RDATAC, START)
    for _ in range(2):
        await m.ready()
        await Timer(2, "us")
        assert (await m.send(*[0] * 9))[:3] == [0xC0, 0, 0]


@cocotb.test(**LONG)
async def reads_on_demand(dut):
    """RDATA, including a read that is still running when the next sample arrives."""
    chip, m = await sensor(dut)
    await configure(m)
    await m.command(SDATAC)
    await m.ready()
    a = m.frame((await m.command(RDATA, *[0] * 9))[1:])
    t = await m.ready()
    await Timer(FAST * 20 - 40000, "ns")                # start 40 us before the next sample
    b = m.frame((await m.command(RDATA, *[0] * 9))[1:])
    c = m.frame((await m.command(RDATA, *[0] * 9))[1:])
    assert follows([a[2], b[2], c[2]], waveform("ecg_ads1292r.s")), (a, b, c)
    assert (await m.command(RREG, 0, 0))[2] == 0x73
    await m.command(STOP)
    await Timer(3 * FAST * 20, "ns")
    assert m.pin(DRDY) == 1, "no new samples after STOP"


@cocotb.test(**LONG)
async def sample_clock_does_not_drift(dut):
    """Five samples at the real rate, 250 per second, while frames are being read."""
    chip, m = await sensor(dut, period=200000)
    await configure(m)
    times = []
    for k in range(5):
        times.append(await m.ready())
        await m.sample()
    late = [t - times[0] - 200000 * k for k, t in enumerate(times)]
    dut._log.info("DRDY error in clocks: %s", late)
    assert max(map(abs, late)) <= 2


async def sweep(dut, offsets, half, skip=2):
    """Start one read at each of these offsets, in clocks from the moment a sample is due. Return what went wrong."""
    period = 6000
    chip, m = await sensor(dut, half, period)
    await configure(m)
    wave = waveform("ecg_ads1292r.s")
    t0, n, wrong = await m.ready(), 0, []
    for offset in offsets:
        n += skip                                       # the samples in between are never read
        await Timer(round((t0 + n * period + offset) * 20 - get_sim_time("ns")), "ns")
        await m.select()
        got = m.frame(await m.send(*[0] * 9))
        await m.release()
        # Until the frame changes the read must give the older sample, then the newer one. Always a whole one.
        allowed = [k for k, right in ((n - 1, offset < -FLIP), (n, offset > -FLIP - 50)) if right]
        if got not in [(0xC00000, 0, wave[(k + 1) % len(wave)]) for k in allowed]:
            wrong.append((offset, "%06X %06X %d" % got, [wave[(k + 1) % len(wave)] for k in allowed]))
    return wrong


async def any_moment(dut, part, half=500):
    """Every phase between SCLK and the deadlines. The deadlines are in the 600 clocks before a sample is due."""
    early = [-4400 + 43 * k for k in range(105)]        # 43 and 50 clocks per bit have no common factor
    late = list(range(-620, 60, 7)) + list(range(990, 1230, 6))
    offsets = (early + late)[part::4]
    wrong = await sweep(dut, offsets, half)
    assert not wrong, f"{len(wrong)} of {len(offsets)} reads wrong: {wrong[:8]}"


@cocotb.test(**LONG)
async def reads_at_any_moment_1(dut):
    await any_moment(dut, 0)


@cocotb.test(**LONG)
async def reads_at_any_moment_2(dut):
    await any_moment(dut, 1)


@cocotb.test(**LONG)
async def reads_at_any_moment_3(dut):
    await any_moment(dut, 2)


@cocotb.test(**LONG)
async def reads_at_any_moment_4(dut):
    await any_moment(dut, 3)


@cocotb.test(**LONG)
async def commands_at_any_moment(dut):
    """Register reads and on-demand reads that overlap the deadlines, in turn."""
    period = 12000
    chip, m = await sensor(dut, period=period)
    await configure(m)
    await m.command(SDATAC)
    wave = waveform("ecg_ads1292r.s")
    t0, n, wrong = await m.ready(), 0, []
    for k in range(60):
        n += 1
        offset = -5600 + 93 * k
        await Timer(round((t0 + n * period + offset) * 20 - get_sim_time("ns")), "ns")
        if k % 2:
            got = (await m.command(RREG, 11, *[0] * 12))[2:]
            right = got == [0x73, 0x01, 0xE0, 0x10, 0, 0, 0, 0, 0, 0, 0x02, 0x0C]
        else:
            got = m.frame((await m.command(RDATA, *[0] * 9))[1:])
            right = got in [(0xC00000, 0, wave[(n + i) % len(wave)]) for i in (0, 1)]
        if not right:
            wrong.append((offset, got))
    assert not wrong, wrong[:5]


@cocotb.test(**LONG)
async def faults(dut):
    chip, m = await sensor(dut)
    await configure(m)
    wave = waveform("ecg_ads1292r.s")

    async def read(n):
        out = []
        for _ in range(n):
            t = await m.ready()
            out.append((*await m.sample(), t))
        return out

    before = await read(3)
    await chip.xfer(hp.fifo_write(0, [fault(DETACHED, length=2, delay=1)]))
    got = await read(6)
    bad = [k for k, g in enumerate(got) if g[0] == 0xC20000]
    assert len(bad) == 2 and bad[1] == bad[0] + 1 and bad[0] >= 1, "two samples with the lead-off bit"
    assert all(got[k][2] == 0x7FFFFF for k in bad)
    good = [g[2] if k not in bad else None for k, g in enumerate(before + got)][:3] + \
           [None if k in bad else g[2] for k, g in enumerate(got)]
    n = len(wave)
    assert any(all(s is None or s == wave[(i + k) % n] for k, s in enumerate(good)) for i in range(n)), good

    await chip.xfer(hp.fifo_write(0, [fault(FROZEN, length=3)]))
    got = [g[2] for g in await read(7)]
    assert max(sum(1 for x in got if x == v) for v in got) >= 4, "one good reading and three copies"

    await chip.xfer(hp.fifo_write(0, [fault(DROPPED, length=4)]))
    t = [g[3] for g in await read(4)]
    gaps = [round((b - a) / FAST) for a, b in zip(t, t[1:])]
    assert sorted(gaps) == [1, 1, 5], f"four DRDY pulses missing: {gaps}"

    await chip.xfer(hp.fifo_write(0, [fault(STUCK)]))
    await read(2)
    assert (await read(1))[0][:3] == (0, 0, 0)
    await m.command(SDATAC)
    assert (await m.command(RREG, 0, 0))[2] == 0, "registers read zero as well"
    await chip.xfer(hp.fifo_write(0, [0]))              # word 0 ends a fault that has no length
    await m.command(RDATAC)
    await read(2)
    assert (await read(1))[0][0] == 0xC00000
