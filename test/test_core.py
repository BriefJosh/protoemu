import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip
from cocotb.triggers import ClockCycles, FallingEdge


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def arithmetic(dut):
    chip = await new_chip(dut)
    got = await chip.results("""
        LI   r1, 0x12345678
        LDI  r2, 0xFFFF
        AND  r3, r1, r2
        PUSH r3
        SUB  r3, r2, r1
        PUSH r3
        SHL  r3, r1, 8
        PUSH r3
        ADD  r3, r1, -1
        PUSH r3
        HALT""", 4)
    assert got == [0x5678, (0xFFFF - 0x12345678) & 0xFFFFFFFF, 0x34567800, 0x12345677]


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def memory_and_calls(dut):
    chip = await new_chip(dut)
    got = await chip.results("""
        LDI  r1, data
        LD   r2, [r1+1]
        ADD  r2, r2, 1        ; uses the loaded value at once
        ST   r2, [r1]
        LD   r3, [r1]
        PUSH r3
        JAL  r7, double
        PUSH r3
        LDI  r4, 3
        LDI  r5, 0
loop:   ADD  r5, r5, 10
        DJNZ r4, loop
        PUSH r5
        HALT
double: ADD  r3, r3, r3
        JR   r7
data:   .word 0, 41""", 3)
    assert got == [42, 84, 30]


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def instruction_costs(dut):
    """The timing contract: clocks from one NOW to the next, minus the first NOW's own clock."""
    chip = await new_chip(dut)
    cases = {
        "ADD r3, r3, 1": 1, "PIN 0, high": 1, "OUT r3, 0, lsb": 1, "LD r3, [r6]": 2, "ST r3, [r6+100]": 2,
        "JMP n": 2, "JAL r3, n": 2, "BR r6, z, n": 2, "BR r6, nz, n": 1, "BC 0, n": 2, "BC 1, n": 1,
        "WAITT": 1, "PULL r3, nb": 1,
    }
    for text, cost in cases.items():
        got = await chip.results(f"LDI r6, 0\nNOW r1\n{text}\nn: NOW r2\nSUB r2, r2, r1\nPUSH r2\nHALT", 1)
        assert got[0] - 1 == cost, f"{text}: {got[0] - 1} clocks, expected {cost}"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def deadlines(dut):
    chip = await new_chip(dut)
    got = await chip.results("""
        NOW   r1
        TSET  100             ; T = r1 + 1 + 100
        WAITT                 ; leaves at T
        NOW   r2              ; T + 1
        SUB   r2, r2, r1
        PUSH  r2
        LDI   r3, 0
        BC    0, ok1
        LDI   r3, 1
ok1:    PUSH  r3              ; 0: on time
        TADD  1
        WAITT                 ; already late
        LDI   r3, 0
        BC    0, ok2
        LDI   r3, 1
ok2:    PUSH  r3
        HALT""", 3)
    assert got == [102, 0, 1]


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def full_queue_blocks_or_reports(dut):
    chip = await new_chip(dut)
    await chip.run("LDI r1, 0\nl: ADD r1, r1, 1\nPUSH r1\nSUB r2, r1, 7\nBR r2, nz, l\nHALT")
    assert (await chip.status())["tx_level"] == 4
    assert [await chip.pop() for _ in range(7)] == [1, 2, 3, 4, 5, 6, 7]
    await chip.run("""
        LDI  r1, 9
        LDI  r2, 5
l:      PUSH r1, nb
        DJNZ r2, l
        LDI  r3, 200
        BC   1, full          ; the fifth push did not fit
        HALT
full:   ST   r1, [r3]
        HALT""")
    assert [await chip.pop() for _ in range(5)] == [9, 9, 9, 9, 0]
    assert hp.reply_words(await chip.xfer(hp.read_mem(0, 200, 1)), 4) == [9]


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def wait_with_timeout(dut):
    chip = await new_chip(dut)
    src = """
        TSET 5000
        WAIT 3, low, to
        LDI  r1, 0
        BC   0, done
        LDI  r1, 1
done:   PUSH r1
        HALT"""
    dut.uio_in.value = 0xFF
    await chip.run(src)
    await ClockCycles(dut.clk, 5100)
    assert await chip.pop() == 1
    await chip.run(src)
    dut.uio_in.value = 0xF7
    await ClockCycles(dut.clk, 20)
    assert await chip.pop() == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def halt_and_resume_lose_nothing(dut):
    chip = await new_chip(dut)
    await chip.run("LDI r1, 0\nLDI r6, 200\nl: ADD r1, r1, 1\nST r1, [r6]\nLD r2, [r6]\nSUB r3, r2, r1\n"
                   "BR r3, z, l\nPUSH r3\nHALT")
    last = 0
    for _ in range(12):
        await chip.xfer(hp.ctrl(0, 0))
        assert (await chip.status())["running"] == 0
        now = hp.reply_words(await chip.xfer(hp.read_mem(0, 200, 1)), 4)[0]
        assert now > last
        last = now
        await chip.xfer(hp.ctrl(0, hp.RUN))
        s = await chip.status()
        assert (s["running"], s["tx_level"]) == (1, 0)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def illegal_instruction_traps_and_releases_pins(dut):
    chip = await new_chip(dut)
    await chip.run("PIN 2, low\nTSET 2000\nWAITT\n.word 0xF8000000")
    assert chip.pin(2) == 0
    await ClockCycles(dut.clk, 2100)
    s = await chip.status()
    assert (s["running"], s["trap"]) == (0, 1)
    assert int(dut.uio_oe.value) == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def pin_modes(dut):
    chip = await new_chip(dut)
    src = "PIN 0, low\nPIN 1, high\nw: JMP w"
    await chip.run(src)
    assert (chip.pin(0), chip.pin(1)) == (0, 1)
    await chip.xfer(hp.config(open_drain=0b11))
    assert (chip.pin(0), chip.pin(1)) == (0, None)
    await chip.xfer(hp.config(owner=0b11))
    assert (chip.pin(0), chip.pin(1)) == (None, None)
    await chip.xfer(hp.config(loopback=0xFF))
    dut.uio_in.value = 0
    got = await chip.results("PIN 0, low\nPIN 1, high\nTSET 10\nWAITT\nPINS r1\nPUSH r1\nHALT", 1)
    assert got[0] & 0xFF == 0xFE


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def wait_only_sees_edges_that_come_later(dut):
    """The core's own pin rises, reaches the program three clocks later, and WAIT starts a little later each time."""
    chip = await new_chip(dut)
    await chip.xfer(hp.config(loopback=0xFF))
    seen = []
    for delay in range(5):
        got = await chip.results("PIN 0, low\nTSET 20\nWAITT\nTSET 40\nPIN 0, high\n" + "ADD r0, r0, 0\n" * delay +
                                 "WAIT 0, rise, to\nLDI r1, 1\nBC 0, ok\nLDI r1, 0\nok: PUSH r1\nHALT", 1)
        seen += got
    assert seen == [1, 1, 0, 0, 0]


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def reaction_time(dut):
    """Outside edge to pin change. The number goes in the documentation."""
    chip = await new_chip(dut)
    await chip.run("PIN 0, high\nl: WAIT 1, low\nPIN 0, low\nWAIT 1, high\nPIN 0, high\nJMP l")
    worst = 0
    for i in range(8):
        level = i & 1
        await FallingEdge(dut.clk)
        dut.uio_in.value = 0xFD | level << 1
        n = 0
        while chip.pin(0) != level:
            await FallingEdge(dut.clk)
            n += 1
            assert n < 20
        worst = max(worst, n)
        await ClockCycles(dut.clk, 10)
    dut._log.info(f"reaction: {worst} clocks after an edge half a clock before sampling")
    assert worst <= 5
