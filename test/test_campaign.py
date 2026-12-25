"""Random faults at random moments, while a monitor reads the sensor at random moments too.

RUNS faults per test, chosen by SEED. With CAMPAIGN_OUT set, one JSON line per fault is added to that file.
tools/campaign.py runs many of these at once and writes the summary. Times are in clocks of 20 ns.
"""
import json
import math
import os
from random import Random

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip
from cocotb.triggers import Event, Timer
from cocotb.utils import get_sim_time
from test_ecg import DRDY, RDATAC, SDATAC, START, WREG, Monitor, fault, waveform
from test_i2c import FAST, SCL, Bus
from test_ppg import DATA, FIFO_CONFIG, OPEN_DRAIN, WR_PTR
from test_ppg import Monitor as PulseMonitor
from test_ppg import waveform as pulse_waveform

DETACHED, DROPPED, FROZEN, STUCK = 1, 2, 3, 4
NO_ALARM, ALREADY_ON = 0xFFFFFFFF, 0xFFFFFFFE
ALARM_PIN = 3                                   # ui[3]
MARKER = 2                                      # uo[2] follows the start and the end of a fault by two clocks
RUNS, SEED = int(os.environ.get("RUNS", 5)), int(os.environ.get("SEED", 1))
LIMIT = dict(skip=os.environ.get("GATES") == "yes", timeout_time=10 + 5 * RUNS, timeout_unit="ms")


def clocks(): return get_sim_time("ns") / 20


class Campaign:
    """Starts faults, plays the alarm, reads the stopwatch and keeps the books. The monitor runs beside it."""

    def __init__(self, dut, chip, rng, period, active):
        self.dut, self.chip, self.rng, self.period, self.active = dut, chip, rng, period, active
        self.rows, self.wrong = [], []
        self.holds = []                             # (start, end) of transfers that hold up a sample
        self.marks, self.marked = [], Event()       # (time, level) of the fault itself
        cocotb.start_soon(self.watch())

    async def watch(self):
        level = 0
        while True:
            await self.dut.uo_out.value_change
            if int(self.dut.uo_out.value) >> MARKER & 1 != level:
                level ^= 1
                self.marks.append((clocks() - 2, level))
                self.marked.set()

    async def mark(self, level, longest):
        """Time of the next start (1) or end (0) of a fault."""
        end = clocks() + longest
        while not self.marks:
            left = end - clocks()
            assert left > 0, f"no marker after {longest} clocks"
            self.marked.clear()
            await cocotb.triggers.First(self.marked.wait(), Timer(max(1, round(left * 20)), "ns"))
        t, got = self.marks.pop(0)
        assert got == level, "the marker moved the wrong way"
        return t

    def alarm(self, on): self.chip.set_ui(ALARM_PIN, self.active if on else 1 - self.active)

    async def one(self, limit):
        rng, period = self.rng, self.period
        kind, length, delay = rng.randint(1, 4), rng.randint(1, 3), rng.randint(0, 3)
        outcome = rng.choices(["alarm", "none", "early"], [18, 1, 1])[0]
        wait = math.exp(rng.uniform(math.log(12), math.log(0.95 * limit)))
        await Timer(rng.randint(1, 20 * period), "ns")
        self.alarm(outcome == "early")
        sent = clocks()
        await self.chip.xfer(hp.fifo_write(0, [fault(kind, length, delay)]))
        taken = clocks()
        onset = await self.mark(1, (delay + 4) * period)
        if outcome == "alarm":
            await Timer(max(1, round((onset + wait - clocks()) * 20)), "ns")
            self.alarm(True)
            wait = clocks() - onset
        while not (await self.chip.status(1))["tx_level"]:
            assert clocks() < onset + 2 * limit, f"no result from the stopwatch for the fault at {onset:.0f}"
            await Timer(5, "us")
        measured = await self.chip.pop(1)
        self.alarm(False)
        end = await self.mark(0, (length + 2) * period)
        self.rows.append(dict(kind=kind, length=length, delay=delay, outcome=outcome, sent=sent, taken=taken, onset=onset,
                              end=end, wait=wait, measured=measured))

    def judge(self, due, readings, seen):
        """Compare with the ideal schedule: sample n is due at due + n * period. Fills in the derived columns."""
        number = lambda t: round((t - due) / self.period)
        for k, r in enumerate(self.rows):
            n = r["n"] = number(r["onset"])
            r["late"] = r["onset"] - due - n * self.period
            r["end_late"] = r["end"] - due - number(r["end"]) * self.period
            first = self.ready(due, r["sent"]) + 1 + r["delay"]
            last = self.ready(due, r["taken"]) + 2 + r["delay"]
            r["shift"] = n - (last - 1)
            if not first <= n <= last: self.wrong.append(f"fault {k} {r}: started at sample {n}, not {first} to {last}")
            if number(r["end"]) - n != r["length"]:
                self.wrong.append(f"fault {k} {r}: lasted {number(r['end']) - n} samples")
            if r["outcome"] == "alarm":
                r["error"] = r["measured"] - r["wait"]
                if abs(r["error"]) > 3: self.wrong.append(f"fault {k} {r}: stopwatch wrong by {r['error']} clocks")
            elif r["measured"] != (NO_ALARM if r["outcome"] == "none" else ALREADY_ON):
                self.wrong.append(f"fault {k} {r}: wrong stopwatch code")
            r["visible"] = seen.get(n)
            if r["visible"] is not None: r["visible"] -= r["onset"]
        self.dut._log.info("%d faults, %d readings checked, %d problems", len(self.rows), readings, len(self.wrong))
        out = os.environ.get("CAMPAIGN_OUT")
        if out:
            with open(out, "a") as f:
                for r in self.rows: f.write(json.dumps(dict(r, sensor=self.name, seed=SEED, period=self.period)) + "\n")
                f.write(json.dumps(dict(sensor=self.name, seed=SEED, readings=readings, wrong=self.wrong)) + "\n")
        assert not self.wrong, "\n".join(self.wrong[:20])

    def ready(self, due, t):
        """Number of the newest sample the sensor has made ready at time t. A transfer can hold it up (PPG only)."""
        n = math.floor((t - due) / self.period)
        return n - any(start < due + n * self.period < end and t < end for start, end in self.holds)

    def kind_of(self, n):
        """(fault type, first faulty sample) at sample n."""
        for r in self.rows:
            if r["n"] <= n < r["n"] + r["length"]: return r["kind"], r["n"]
        return 0, None


async def bench(dut, name, period, limit):
    rng = Random(f"{name} {SEED}")
    chip = await new_chip(dut)
    active = rng.randint(0, 1)
    chip.set_ui(ALARM_PIN, 1 - active)
    await chip.run_file("stopwatch.s", core=1, defines=dict(ACTIVE=active), direct=True)
    await chip.xfer(hp.fifo_write(1, [limit]))
    c = Campaign(dut, chip, rng, period, active)
    c.name = name
    return chip, rng, c


@cocotb.test(**LIMIT)
async def ecg(dut):
    period = 8000                                   # one frame takes 4,000 to 4,800 clocks
    chip, rng, c = await bench(dut, "ecg", period, 3 * period)
    m = Monitor(dut)
    await chip.run_file("ecg_ads1292r.s", defines=dict(PERIOD=period), direct=True)
    await Timer(20, "us")
    await m.command(SDATAC)
    await m.command(WREG | 1, 1, 0x01, 0xE0)
    await m.command(RDATAC)
    await m.command(START)
    edges, frames = [], []

    async def drdy():
        old = 1
        while True:
            await dut.uio_out.value_change
            new = int(dut.uio_out.value) >> DRDY & 1
            if old and not new: edges.append(clocks())
            old = new

    async def device():
        """Half of the reads follow DRDY, the others start at any moment."""
        while True:
            if rng.random() < 0.5:
                await m.ready()
                await Timer(rng.randint(1000, 20000), "ns")
            else:
                await Timer(rng.randint(1, 20 * period), "ns")
            m.half = rng.randint(500, 600)
            t = clocks()
            await m.select()
            got = m.frame(await m.send(*[0] * 9))
            frames.append((t, clocks(), got))
            await m.release()
    cocotb.start_soon(drdy())
    await m.ready()
    edges.append(clocks())
    reader = cocotb.start_soon(device())
    for _ in range(RUNS):
        await c.one(3 * period)
    await Timer(period * 40, "ns")
    reader.cancel()

    base = edges[0]
    due = base + min(t - base - round((t - base) / period) * period for t in edges)
    for r in c.rows: r["n"] = round((r["onset"] - due) / period)
    wave, seen = waveform("ecg_ads1292r.s"), {}

    def expected(n):
        kind, first = c.kind_of(n)
        value = wave[(n + 1) % len(wave)]           # the first sample after START is number 1 of the recording
        if kind == DETACHED: return 0xC20000, 0, 0x7FFFFF
        if kind == STUCK: return 0, 0, 0
        return 0xC00000, 0, wave[first % len(wave)] if kind == FROZEN else value
    for start, end, got in frames:
        n = math.floor((start - due) / period)
        early = start > due + (n + 1) * period - 260     # the frame changes 4 us before DRDY falls
        if got == expected(n): pass
        elif early and got == expected(n + 1): n += 1
        else: c.wrong.append(f"reading at {start:.0f}, sample {n} + {start - due - n * period:.0f} clocks: "
                             f"{got[0]:06X} {got[2]}, expected {expected(n)[0]:06X} {expected(n)[2]}")
        kind, first = c.kind_of(n)
        if kind in (DETACHED, FROZEN, STUCK): seen.setdefault(first, end)
    c.judge(due, len(frames), seen)


class Wires(Bus):
    def fail(self, name, got):
        if self.chip.pin(SCL) != 0: super().fail(name, got)      # a stuck bus does not respect the timing rules


class Poller(PulseMonitor):
    """Waits for a held clock, as I2C controllers must, and starts again when nobody answers."""
    retries = 0

    async def line(self):
        while not self.bus.line[0]: await Timer(1, "us")

    async def start(self):
        self.bus.sda = 1; await Timer(1400, "ns")
        self.bus.scl = 1; await Timer(100, "ns")
        await self.line()
        await Timer(1400, "ns")
        self.bus.sda = 0; await Timer(700, "ns")
        self.bus.scl = 0

    async def bit(self, v):
        await Timer(100, "ns")
        self.bus.sda = v; await Timer(1240, "ns")
        self.bus.scl = 1; await Timer(100, "ns")
        await self.line()
        await Timer(640, "ns")
        got = self.bus.line[1]
        self.bus.scl = 0
        return got

    async def fetch(self, reg, count):
        """Read registers, or None when the sensor did not answer."""
        began = clocks()
        try:
            return await self.transfer(reg, count)
        finally:
            self.holds.append((began, clocks()))

    async def transfer(self, reg, count):
        for address in (0xAE, reg), (0xAF,):
            await self.start()
            for v in address:
                if (await self.byte(v))[1]:
                    self.retries += 1
                    await self.stop()
                    return None
        got = []
        for k in range(count):
            got.append((await self.byte(0xFF, int(k == count - 1)))[0])
            self.done.append(clocks())
        await self.stop()
        return got


@cocotb.test(**LIMIT)
async def ppg(dut):
    period = 25000                                  # asking for the pointers and one sample takes 17,000 clocks
    chip, rng, c = await bench(dut, "ppg", period, 3 * period)
    await chip.xfer(hp.config(open_drain=OPEN_DRAIN))
    m = Poller(Wires(dut, chip, FAST, lazy=True))
    m.done, m.holds = [], c.holds
    await chip.run_file("ppg_max30102.s", defines=dict(PERIOD=period), direct=True)
    began = clocks()
    await m.write(FIFO_CONFIG, 0x00, 3, 0x27)
    cleared = clocks()
    await m.write(WR_PTR, 0, 0, 0)                  # empties the queue
    c.holds.append((cleared, clocks()))
    readings, held = [], []                         # (time it was complete, red, infrared); times SCL was held

    async def device():
        while True:
            await Timer(rng.randint(1, 10 * period), "ns")
            p = await m.fetch(WR_PTR, 3)
            if p is None: continue
            if p[1]: c.wrong.append(f"{p[1]} samples lost at {clocks():.0f}")
            for _ in range((p[0] - p[2]) % 32):
                m.done.clear()
                d = await m.fetch(DATA, 6)
                if d is None: break
                readings.append((m.done[-1], *(int.from_bytes(bytes(d[i:i + 3]), "big") for i in (0, 3))))

    async def wire():
        while True:
            await dut.uio_oe.value_change
            if chip.pin(SCL) == 0: held.append(clocks())
    cocotb.start_soon(wire())
    reader = cocotb.start_soon(device())
    for _ in range(RUNS):
        await c.one(3 * period)
    await Timer(period * 60, "ns")
    reader.cancel()

    # The program adds sample 0 at PERIOD/16 + 500 clocks. The markers give the exact moment.
    guess = began + period / 16 + 500
    marks = [t for r in c.rows for t in (r["onset"], r["end"])]
    due = guess + min(t - guess - round((t - guess) / period) * period for t in marks)
    for r in c.rows: r["n"] = round((r["onset"] - due) / period)
    wave, seen = pulse_waveform(), {}

    def expected(n):
        kind, first = c.kind_of(n)
        if kind == DETACHED: return 200, 240
        return wave[(first - 1 if kind == FROZEN else n) % len(wave)]
    stuck = [r for r in c.rows if r["kind"] == STUCK]
    if m.retries > 2 * len(stuck): c.wrong.append(f"no answer {m.retries} times")
    if len(held) != len(stuck): c.wrong.append(f"SCL was held low {len(held)} times for {len(stuck)} faults")

    def queued(n):
        """The first sample from n on that reaches the queue."""
        while c.kind_of(n)[0] in (DROPPED, STUCK): n += 1
        return n
    n = c.ready(due, c.holds[0][1] - 1) + 1         # the first sample after the queue was emptied
    for end, *got in readings:
        n = queued(n)
        if tuple(got) != expected(n):
            c.wrong.append(f"reading at {end:.0f}, sample {n}: {got}, expected {expected(n)}")
        if end < due + n * period: c.wrong.append(f"sample {n} was read before it was due")
        kind, first = c.kind_of(n)
        if kind: seen.setdefault(first, end)
        n += 1
    last = math.floor((readings[-1][0] - due) / period)
    if last - n > 3: c.wrong.append(f"{last - n} samples missing at the end")
    c.judge(due, len(readings), seen)
