"""Random programs on both cores: every register, flag and pin must match the Python model on every clock."""
import os
import random

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip
from cocotb.triggers import FallingEdge, RisingEdge
from iss import Chip as Model

CODE, DATA = 192, 384       # words of code; start of the data area
EXECUTED = [0] * 32
GATES = os.environ.get("GATES") == "yes"


def random_program(rng):
    """r7 always points at the data area and r6 only ever holds a return address, so code is never overwritten."""
    def w(op, d=0, a=0, b=0, mode=0, imm=0): return op << 27 | d << 24 | a << 21 | b << 18 | mode << 16 | imm & 0xFFFF
    words = [w(1, 7, imm=DATA)]
    while len(words) < CODE - 1:
        d, a, b, m, imm = rng.randrange(6), rng.randrange(8), rng.randrange(8), rng.randrange(4), rng.getrandbits(16)
        # Mostly short jumps forward, so that a run gets through the whole program instead of circling in one loop.
        here = len(words)
        to = min(here + rng.randrange(1, 9), CODE - 1) if rng.random() < .93 else rng.randrange(1, CODE - 1)
        near = rng.choice([0, 1, 5, 30, 90])
        op = rng.choice([1, 2, 3, 4, 5, 6, 7, 8, 9, 3, 4, 0xA, 0xA, 0xB, 0xB, 0xC, 0xD, 0xE, 0xF, 0xF, 0x10, 0x11,
                         0x12, 0x12, 0x13, 0x13, 0x14, 0x15, 0x15, 0x16, 0x16, 0x17, 0x18, 0x18, 0x19, 0x1A, 0x1B,
                         0x1C, 0x1C, 0x1D, 0x1E])
        if op in (0xA, 0xB): words.append(w(op, d, 7, imm=rng.randrange(64)))
        elif op in (0xC, 0x11, 0x10): words.append(w(op, d, mode=m, imm=to))
        elif op == 0xD: words.append(w(op, 6, imm=to))
        elif op == 0xE: words += [w(0xD, 6, imm=here + 2), w(0xC, imm=here + 4), w(3, d, a, b), w(op, a=6)]     # call and return
        elif op == 0xF: words.append(w(op, a=a, mode=m, imm=to))
        elif op == 0x12: words.append(w(op, mode=m, imm=rng.randrange(8)))
        elif op in (0x13, 0x14): words.append(w(op, d, imm=imm & 31))
        elif op == 0x15: words.append(w(op, mode=m, imm=imm & 15 | 32))
        elif op in (0x16, 0x17): words.append(w(op, mode=1, imm=near))
        elif op in (0x1A, 0x1B): words.append(w(op, d, mode=1 if rng.random() < .7 else 0))
        elif op == 0x1E: words.append(w(op, d, imm=imm & 0x3FFF | 0x4000))
        else: words.append(w(op, d, a, b, m, imm))
    words = words[:CODE - 1] + [w(0xC, imm=1)]
    words[60], words[120] = 0, 0xF8000000           # HALT and an illegal instruction; the host starts the core again
    return words + [rng.getrandbits(32) for _ in range(64)]


def state(core):
    c = core.u_core
    return ([int(c.r[i].value) for i in range(8)], int(c.cflag.value), int(c.deadline.value), int(c.pin_out.value),
            int(c.pin_oe.value), int(c.flag.value), int(c.marker.value), int(c.running.value),
            int(core.u_rx.level.value), int(core.u_tx.level.value))


def model_state(c):
    return (c.r, c.c, c.t, c.out, c.oe, c.flag, c.marker, c.running, len(c.rx), len(c.tx))


async def host_traffic(chip, rng):
    while True:
        core = rng.randrange(2)
        frame = rng.choice([hp.fifo_read(core), hp.fifo_write(core, [rng.getrandbits(32)]), hp.ctrl(core, 0),
                            hp.ctrl(core, hp.RUN), hp.ctrl(core, hp.RUN),
                            hp.config(rng.getrandbits(8), rng.getrandbits(8), rng.getrandbits(8))])
        await chip.xfer(frame)


async def lockstep(dut, seed, clocks):
    rng = random.Random(seed)
    chip = await new_chip(dut)
    top = dut.user_project
    cores = [top.gc[i].on for i in (0, 1)]
    model = Model(int(top.now.value))
    for i, mem in enumerate((top.u_mem0, top.two.u_mem1)):
        image = random_program(rng)
        array = mem.sram.i_SRAM_1P_behavioral_bm_bist.memory
        for k, word in enumerate(image):
            at = k if k < CODE else DATA + k - CODE
            array[at].value = word
            model.cores[i].mem[at] = word
    await FallingEdge(dut.clk)
    model.now = int(top.now.value)
    starts = cocotb.start_soon(chip.xfer(hp.ctrl(0, 3)))
    traffic = None
    names = "r C T out oe flag marker running rx tx".split()
    for n in range(clocks):
        if starts and starts.done():
            if traffic is None:
                traffic = cocotb.start_soon(chip.xfer(hp.ctrl(1, 3)))
                starts = traffic
            else:
                starts = None
                cocotb.start_soon(host_traffic(chip, random.Random(seed + 1000)))
        if rng.random() < .1:
            dut.uio_in.value = rng.getrandbits(8)
            chip.ui = chip.ui & 7 | rng.getrandbits(5) << 3
            dut.ui_in.value = chip.ui
        await RisingEdge(dut.clk)
        # Values from just before this edge: every register still shows its old value here.
        ctl, push, pop = int(top.ctl_wr.value), int(top.rx_push.value), int(top.tx_pop.value)
        how = (int(top.ctl_run.value), int(top.ctl_restart.value))
        word, before = int(top.h_rx.value), (int(dut.uio_in.value), int(dut.ui_in.value) >> 3)
        await FallingEdge(dut.clk)
        model.clock(*before, int(top.cfg.value), [how if ctl >> i & 1 else None for i in (0, 1)],
                    [word if push >> i & 1 else None for i in (0, 1)], [bool(pop >> i & 1) for i in (0, 1)])
        for i in (0, 1):
            got, want = state(cores[i]), model_state(model.cores[i])
            if got != want:
                diff = {k: (g, m) for k, g, m in zip(names, got, want) if g != m}
                raise AssertionError(f"seed {seed}, clock {n}, core {i}, next pc {model.cores[i].pc}: hardware, model = {diff}")
        assert (int(dut.uio_out.value) & int(dut.uio_oe.value), int(dut.uio_oe.value)) == \
            (model.pads()[0] & model.pads()[1], model.pads()[1]), f"pads differ, seed {seed}, clock {n}"
        assert int(top.now.value) == model.now
    for core in model.cores:
        for op, count in enumerate(core.executed):
            EXECUTED[op] += count


def make(seed):
    @cocotb.test(name=f"lockstep_{seed}", skip=GATES, timeout_time=5, timeout_unit="ms")
    async def one(dut):
        await lockstep(dut, seed, 6000)
    return one


for _s in range(1, 7):
    globals()[f"lockstep_{_s}"] = make(_s)


@cocotb.test(name="lockstep_covers_every_instruction", skip=GATES)
async def coverage(dut):
    dut._log.info(f"instructions executed in lockstep: {sum(EXECUTED)}, by opcode {EXECUTED}")
    assert min(EXECUTED) >= 3
