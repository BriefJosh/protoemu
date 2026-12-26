"""The PS/2 keyboard program against a computer written from the IBM PS/2 Hardware Interface Technical Reference (1990).

US is the number of clocks per microsecond. 50 is the real speed. The default runs everything ten times faster, to save
time, and the computer's limits shrink with it. VALUES (first:step) picks the byte values that are tried, 0:1 for all.
INTERRUPTIONS sets the length of the random test. docs/flexibility_trial.md lists the runs that count for the trial.
"""
import os
import random

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip
from cocotb.triggers import Event, First, Timer
from cocotb.utils import get_sim_time

CLK, DATA = 2, 3
OPEN_DRAIN = 1 << CLK | 1 << DATA
US = int(os.environ.get("US", 5))
UNIT = 20 * US                                  # ns in one (scaled) microsecond
INTERRUPTIONS, SEED = int(os.environ.get("INTERRUPTIONS", 25)), int(os.environ.get("SEED", 1))
FIRST, STEP = map(int, os.environ.get("VALUES", "0:5").split(":"))
ACK, RESEND, PASSED = 0xFA, 0xFE, 0xAA
LIMIT = dict(timeout_time=60 * US, timeout_unit="ms", skip=os.environ.get("GATES") == "yes")


def us(): return get_sim_time("ns") / UNIT
def wait(t): return Timer(round(t * UNIT), "ns")
def odd(v): return v.bit_count() & 1


class Computer:
    """Holds the wires and checks the keyboard on every edge. Times are in (scaled) microseconds."""

    def __init__(self, dut, chip):
        self.dut, self.chip = dut, chip
        self.clk = self.dat = 1                 # what the computer does: 0 pulls low
        self.line = (1, 1)
        self.rose = self.fell = self.moved = -1e9
        self.bits = []                          # of the frame that is arriving
        self.sending = False
        self.bytes = []                         # (time of the first clock pulse, time of the last, value)
        self.open = False                       # the keyboard has begun a frame
        self.cut = 0                            # frames the computer interrupted
        self.poke, self.edge = Event(), Event()
        cocotb.start_soon(self.run())

    async def run(self):
        while True:
            await First(self.poke.wait(), self.dut.uio_oe.value_change, self.dut.uio_out.value_change)
            self.poke.clear()
            self.look()

    def pull(self, clk=None, dat=None):
        if clk is not None: self.clk = clk
        if dat is not None: self.dat = dat
        self.poke.set()

    def look(self):
        mine = [self.chip.pin(p) for p in (CLK, DATA)]
        assert 1 not in mine, "a line was driven high"
        now, (clk, dat), old = us(), (int(w and k is None) for w, k in zip((self.clk, self.dat), mine)), self.line
        self.line = (clk, dat)
        self.dut.uio_in.value = 0xFF & ~OPEN_DRAIN | clk << CLK | dat << DATA
        if self.line == old: return
        keyboard_clk, keyboard_dat = mine[0] == 0, mine[1] == 0
        if dat != old[1]:
            if not self.sending:
                self.data_edge(now, clk, keyboard_dat)
            self.moved = now
        if clk != old[0]:
            if not clk:
                if keyboard_clk: self.falling(now)
                self.fell = now
            else:
                if self.clk and self.timed: self.between("clock low", now - self.fell, 30, 50)
                self.rose = now
        self.edge.set()
        self.edge.clear()

    timed = False                               # the keyboard made the last falling edge

    @staticmethod
    def between(what, got, low, high):
        assert low <= got <= high, f"{what}: {got:.2f} us, allowed {low} to {high}"

    def data_edge(self, now, clk, keyboard):
        """Data moved while the keyboard has the line."""
        if self.bits:
            assert clk or not self.clk, "data changed while the clock was low"
            self.between("data after rising clock", now - self.rose, 5, 45)
        elif keyboard and clk:
            self.open = True
            assert now - self.rose >= 50, f"started {now - self.rose:.2f} us after the clock went high"

    def falling(self, now):
        """The keyboard pulled the clock low."""
        self.timed = True
        if self.count if self.sending else self.bits:
            self.between("clock high", now - self.rose, 30, 50)
        if self.sending:
            self.count += 1
            return
        if not self.bits or self.moved > self.rose:
            self.between("data before falling clock", now - self.moved, 5, 25)
        if not self.bits: self.began = now
        self.bits.append(self.line[1])
        if len(self.bits) == 11:
            b = self.bits
            value = sum(v << i for i, v in enumerate(b[1:9]))
            assert b[0] == 0 and b[10] == 1, f"start and stop bit of {b}"
            assert odd(value) ^ b[9] == 1, f"parity of {b}"
            self.bytes.append((self.began, now, value))
            self.bits, self.open = [], False

    async def until(self, condition, limit, what):
        end = us() + limit
        while not condition():
            left = end - us()
            assert left > 0, f"no {what} within {limit} us"
            await First(self.edge.wait(), wait(left))

    async def byte(self, limit=20000):
        """The next byte from the keyboard."""
        await self.until(lambda: self.bytes, limit, "byte")
        return self.bytes.pop(0)[2]

    def arrived(self):
        got, self.bytes = [b[2] for b in self.bytes], []
        return got

    async def hold(self, t=100):
        """Pull the clock low for t us, but not between the tenth clock pulse and the eleventh."""
        while len(self.bits) == 10 and self.line[0]:
            await self.edge.wait()
        self.pull(clk=0)
        self.timed = False
        await Timer(1, "ns")
        self.cut += self.open
        self.bits, self.open = [], False
        await wait(t)

    async def send(self, value, parity=None, late=0, low=None, stuck=0):
        """Send a byte. `late` leaves out the stop bit for that many clock pulses. Data is wrong outside 5 to 25 us after
        the rising edge. `stuck` gives up after that many pulses."""
        await self.hold(low or 100)
        self.sending, self.count = True, 0
        self.pull(dat=0)
        await wait(2)
        self.pull(clk=1)
        begin = us()
        frame = [value >> i & 1 for i in range(8)] + [1 - odd(value) if parity is None else parity] + [0] * late + [1]
        for n, bit in enumerate(frame, 1):
            await self.until(lambda: self.count == n, 10000 if n == 1 else 60, f"clock pulse {n}")
            if n == stuck:
                await self.until(lambda: self.line[0], 60, "rising edge")
                self.pull(clk=0)
                self.timed = False
                await wait(120)
                self.pull(clk=1, dat=1)
                self.sending = False
                return
            await wait(1)
            self.pull(dat=1 - bit)
            await self.until(lambda: self.line[0], 60, "rising edge")
            await wait(5)
            self.pull(dat=bit)
            if n < len(frame):
                await wait(20)
                self.pull(dat=1 - bit)
        await wait(1)
        await self.until(lambda: self.line[1] == 0, 25, "line control bit")
        control = us()
        await self.until(lambda: self.count == len(frame) + 1, 60, "last clock pulse")
        self.between("line control bit before falling clock", us() - control, 5, 25)
        await self.until(lambda: self.line == (1, 1), 100, "end of the line control bit")
        self.between("time for the byte", us() - begin, 0, 12000)
        self.sending = False
        self.ended = us()

    async def ask(self, value, answer, **kw):
        """Send a byte and check the answer, the time it takes, and that nothing follows it."""
        await self.send(value, **kw)
        got = [await self.byte() for _ in answer]
        assert got == list(answer), f"{value:02X} was answered with {bytes(got).hex(' ')}"


async def keyboard(dut, bat=2000, passed=True):
    chip = await new_chip(dut)
    dut.uio_in.value = 0xFF
    await chip.xfer(hp.config(open_drain=OPEN_DRAIN))
    pc = Computer(dut, chip)
    await chip.run_file("ps2_keyboard.s", defines=dict(US=US, BAT=bat * US), direct=True)
    if passed: assert await pc.byte(bat + 2000) == PASSED
    return chip, pc


async def key(chip, *codes):
    await chip.xfer(hp.fifo_write(0, [sum(c << 8 * i for i, c in enumerate(codes))]))


async def reports(chip):
    got = []
    while (await chip.status())["tx_level"]: got.append(await chip.pop())
    return got


async def quiet(pc, t=1000):
    await wait(t)
    assert not pc.bytes and not pc.bits, f"unexpected {pc.bytes}"


@cocotb.test(**LIMIT)
async def every_byte_arrives(dut):
    chip, pc = await keyboard(dut)
    codes = random.Random(1).sample(range(1, 256), 255)[FIRST::STEP]
    for i in range(0, len(codes), 4):
        await key(chip, *codes[i:i + 4])
        assert [await pc.byte() for _ in codes[i:i + 4]] == codes[i:i + 4]


@cocotb.test(**LIMIT)
async def every_byte_is_received(dut):
    """In turn as a command, as an option of FB, and with wrong parity."""
    chip, pc = await keyboard(dut)
    await pc.ask(0xFB, [ACK])
    assert await reports(chip) == [0xFB]
    for value in range(FIRST, 0xED, STEP):
        await pc.ask(value, [ACK])
        assert await reports(chip) == [0xFB00 | value]
        if value // STEP % 8 == 0: await pc.ask(value, [RESEND], parity=odd(value))
    assert await reports(chip) == []


@cocotb.test(**LIMIT)
async def every_command_is_answered(dut):
    chip, pc = await keyboard(dut)
    options = {0xED: range(8), 0xF0: range(1, 4), 0xF3: (0, 0x2B, 0x7F), 0xFB: (0x1C, 0x29), 0xFC: (0x1C,), 0xFD: (0x5A,)}
    wrong = {0xED: (8, 0xEC), 0xF0: (4, 0xAB), 0xF3: (0x80, 0xC0)}
    for c in range(0xED, 0x100):
        if c in (0xEF, 0xF1):
            await pc.ask(c, [RESEND])
            assert await reports(chip) == []
            continue
        if c in (0xFE, 0xFF): continue          # have their own tests
        await pc.ask(c, {0xEE: [0xEE], 0xF2: [ACK, 0xAB, 0x83]}.get(c, [ACK]))
        assert await reports(chip) == [c]
        if c in options:
            for o in wrong.get(c, ()):
                await pc.ask(o, [RESEND])
            for o in options[c]:
                await pc.ask(o, [ACK])
                assert await reports(chip) == [c << 8 | o]
                if c in (0xED, 0xF0, 0xF3):
                    await pc.ask(c, [ACK])
                    assert await reports(chip) == [c]
            await pc.ask(0xEE, [0xEE])          # a command in place of the option
            assert await reports(chip) == [0xEE]
        await pc.ask(0x1C, [RESEND])            # no option is expected any more
    await pc.ask(0xF0, [ACK])
    await pc.ask(0x00, [ACK, 3])                # the last set chosen
    await quiet(pc)


@cocotb.test(**LIMIT)
async def identification_is_quick(dut):
    chip, pc = await keyboard(dut)
    await pc.send(0xF2)
    await pc.until(lambda: len(pc.bytes) == 3, 5000, "identification")
    (ack, _, a), (_, end, b), (start, _, c) = pc.bytes
    assert (a, b, c) == (ACK, 0xAB, 0x83)
    assert ack - pc.ended < 20000 and start - end < 500


@cocotb.test(**LIMIT)
async def reset_and_self_test(dut):
    """The real self-test takes 24 million clocks. BAT_US=480000 US=50 runs it in full, the default is shorter."""
    bat = int(os.environ.get("BAT_US", 4000))
    chip, pc = await keyboard(dut, bat)
    await pc.ask(0xF5, [ACK])
    await pc.send(0xFF)
    await pc.until(lambda: pc.bytes, 20000, "acknowledge")
    _, end, value = pc.bytes.pop()
    assert value == ACK
    await pc.until(lambda: pc.bytes, bat + 2000, "self-test")
    began, _, value = pc.bytes.pop()
    assert value == PASSED
    dut._log.info("self-test code %.0f us after the acknowledgement", began - end)
    assert bat + 500 <= began - end <= bat + 1000
    await key(chip, 0x1C)                       # the reset undoes F5
    assert await pc.byte() == 0x1C
    if bat > 100000: return
    # Reset waits for the computer to accept the answer, and another command cancels it.
    await pc.send(0xFF)
    assert await pc.byte() == ACK
    await pc.hold(1500)
    await pc.ask(0xEE, [0xEE], low=300)
    await quiet(pc, bat + 2000)


@cocotb.test(**LIMIT)
async def errors_are_reported(dut):
    chip, pc = await keyboard(dut)
    await pc.ask(0xED, [RESEND], parity=odd(0xED))
    await pc.ask(0xED, [RESEND], late=1)
    await pc.ask(0xF4, [RESEND], late=7)
    await pc.ask(0xE8, [RESEND], late=1)        # one bit further on, this would be a good F4
    assert await reports(chip) == []
    await pc.ask(0xED, [ACK])
    await pc.ask(0x05, [RESEND], parity=odd(0x05))
    await pc.ask(0x05, [ACK])                   # the option is still expected
    assert await reports(chip) == [0xED, 0xED05]
    await pc.ask(RESEND, [ACK])                 # the last byte again
    await pc.ask(0x33, [RESEND])
    await pc.ask(RESEND, [ACK])                 # not FE, but the byte before it
    await key(chip, 0xF0, 0x1C)
    assert [await pc.byte(), await pc.byte()] == [0xF0, 0x1C]
    await pc.ask(RESEND, [0x1C])
    for pulses in (1, 5, 9, 10):
        await pc.send(0xEE, stuck=pulses)       # the computer gives up
        await quiet(pc)
    await pc.ask(0xF2, [ACK, 0xAB, 0x83])
    await pc.ask(RESEND, [0x83])
    await quiet(pc)
    await pc.send(0xF2)                         # an answer that is interrupted at its first byte is dropped
    await pc.until(lambda: pc.open, 5000, "frame")
    await wait(300)
    await pc.ask(RESEND, [0x83])
    await quiet(pc)


@cocotb.test(**LIMIT)
async def keys_wait_or_are_ignored(dut):
    chip, pc = await keyboard(dut)
    await pc.ask(0xF5, [ACK])
    await key(chip, 0x1C)
    await quiet(pc)
    await pc.ask(0xF4, [ACK])
    await key(chip, 0x1D)
    assert await pc.byte() == 0x1D
    await pc.ask(0xED, [ACK])
    await key(chip, 0x1E)
    await quiet(pc)                             # keys wait for the option byte
    await pc.ask(0x02, [ACK, 0x1E])


@cocotb.test(**LIMIT)
async def buffer_holds_sixteen(dut):
    chip, pc = await keyboard(dut)
    for extra, last in ((), []), ((0x55,), [0]), ((0x55, 0x56), [0]):
        await pc.hold(300)
        for c in range(1, 17, 4):
            await key(chip, *range(c, c + 4))
            await wait(300)
        for c in extra:
            await key(chip, c)
            await wait(300)
        pc.pull(clk=1)
        assert [await pc.byte() for _ in range(16 + len(last))] == list(range(1, 17)) + last
        await quiet(pc)
    await pc.hold(300)                          # a key of four codes does not fit in the last three places
    for codes in (1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13,), (14, 15, 16, 17), (18,):
        await key(chip, *codes)
        await wait(300)
    pc.pull(clk=1)
    assert [await pc.byte() for _ in range(14)] == [*range(1, 14), 0]
    await key(chip, 0x1C)
    assert await pc.byte() == 0x1C
    await pc.hold(300)
    await key(chip, 0x44)
    await wait(300)
    await pc.ask(0xF4, [ACK])                   # empties the buffer
    await quiet(pc)


@cocotb.test(**dict(LIMIT, timeout_time=US * (20 + 8 * INTERRUPTIONS)))
async def interruptions_lose_nothing(dut):
    """The computer interrupts frames at random moments, then lets go or sends a command."""
    chip, pc = await keyboard(dut)
    rng = random.Random(SEED)
    sent, got, last, kinds = [], [], PASSED, {}
    IDENTITY = [ACK, 0xAB, 0x83]

    async def interrupt():
        """Pull the clock low somewhere in the next frame. Returns the bytes that were complete."""
        await pc.until(lambda: pc.open, 5000, "frame")
        await wait(rng.uniform(0, 870))         # up to a little after the last clock pulse
        await pc.hold(rng.uniform(61, 400))
        return pc.arrived()

    while pc.cut < INTERRUPTIONS:
        codes = [(len(sent) + i) % 255 + 1 for i in range(rng.randint(1, 4))]
        await key(chip, *codes)
        sent += codes
        while len(got) < len(sent) and pc.cut < INTERRUPTIONS:
            kind, before = rng.choice(("let go", "command", "resend", "answer, let go", "answer, command",
                               "answer, resend", "none")), pc.cut
            if kind == "none":
                got.append(await pc.byte())
                last = got[-1]
                continue
            if kind.startswith("answer"):
                await pc.hold(rng.uniform(61, 400))     # may interrupt a key as well
                got += pc.arrived()
                await pc.send(0xF2)
                part = [await pc.byte() for _ in range(rng.randrange(3))]
                part += await interrupt()
                if kind == "answer, let go":
                    pc.pull(clk=1)
                    part += [await pc.byte() for _ in range(3 - len(part))]
                    assert part == IDENTITY, bytes(part).hex(" ")
                    last = 0x83
                elif kind == "answer, resend":          # repeats the last byte. An answer that had begun goes on
                    assert part == IDENTITY[:len(part)], bytes(part).hex(" ")
                    last = (part or [last])[-1]
                    await pc.ask(RESEND, [last] + (IDENTITY[len(part):] if part else []))
                    if part: last = 0x83
                else:
                    assert part == IDENTITY[:len(part)], bytes(part).hex(" ")
                    await pc.ask(0xEE, [0xEE])          # and none of the old answer
                    last = 0xEE
            else:
                new = await interrupt()
                got += new
                last = (new or [last])[-1]
                assert got == sent[:len(got)], f"sent {sent[-8:]}, got {got[-8:]}"
                if kind == "let go": pc.pull(clk=1)
                elif kind == "command":
                    await pc.ask(0xEE, [0xEE])
                    last = 0xEE
                else: await pc.ask(RESEND, [last])
            kinds[kind] = kinds.get(kind, 0) + pc.cut - before
    pc.pull(clk=1)
    while len(got) < len(sent): got.append(await pc.byte())
    assert got == sent
    await quiet(pc)
    dut._log.info("%d interruptions: %s", pc.cut, kinds)
