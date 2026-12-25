"""Clock-accurate model of the chip's cores, queues and pins, written from docs/isa.md.

It has no pipeline: an instruction acts in one clock and then waits out its documented cost. The lockstep test compares
it with the hardware after every clock.
"""
M32 = 0xFFFFFFFF


def signed(v): return v - (1 << 32) if v >> 31 else v


class Core:
    def __init__(self):
        self.mem = [0] * 512
        self.r = [0] * 8
        self.c = self.t = self.pc = 0
        self.out = self.oe = self.flag = self.marker = 0
        self.running = self.trapped = 0
        self.rx, self.tx = [], []
        self.delay = 0            # clocks until the next instruction
        self.resume = 2           # the same, when the host starts the core again
        self.load = None          # (register, value) that arrives at the end of the delay
        self.stop = self.first = False
        self.prev = 0
        self.fresh = True
        self.executed = [0] * 32  # finished instructions, by opcode

    def quiet(self):
        self.running = self.out = self.oe = self.flag = self.marker = 0
        self.stop = False

    def clock(self, now, pins, ctl=None, push=None, pop=False):
        """One rising clock edge. ctl is (run, restart), push a host word, pop a host read."""
        rx_ready, tx_room = bool(self.rx), len(self.tx) < 4
        rx_room, tx_ready = len(self.rx) < 4, bool(self.tx)
        self.trapped = 0
        if self.running:
            stoppable, halted, self.resume = True, False, 1
            if self.delay:
                self.delay -= 1
                if self.load and not self.delay:
                    self.r[self.load[0]] = self.load[1]
                    self.load = None
                self.first = True
            else:
                done, cost, halted = self.execute(now, pins, rx_ready, tx_room)
                self.first = done
                if done:
                    self.delay = cost - 1
                    if self.jumped:
                        self.resume = 2
                    elif cost == 2:
                        stoppable = False
            if halted or (self.stop and stoppable):
                self.quiet()
                self.delay = 0
        if push is not None and rx_room:
            self.rx.append(push)
        if pop and tx_ready:
            self.tx.pop(0)
        if ctl:
            run, restart = ctl
            if not run:
                self.stop = bool(self.running)
            if restart:
                self.rx, self.tx, self.load, self.fresh = [], [], None, True
            if run and (restart or not self.running):
                if self.fresh:
                    self.pc, self.resume = 0, 2
                self.running, self.stop, self.first, self.fresh = 1, False, True, False
                self.delay = self.resume
        self.prev = pins

    def drive(self, p, v):
        if p < 8:
            self.oe |= 1 << p
            self.out = self.out & ~(1 << p) | v << p

    def execute(self, now, pins, rx_ready, tx_room):
        """Return (finished, clocks, stop the core)."""
        w = self.mem[self.pc]
        op, d, a, b, mode, imm = w >> 27, w >> 24 & 7, w >> 21 & 7, w >> 18 & 7, w >> 16 & 3, w & 0xFFFF
        r = self.r
        simm = (imm - 0x10000 if imm >> 15 else imm) & M32
        src2 = simm if mode & 1 else r[b]
        late = signed((now - self.t) & M32)          # negative before the deadline
        p, msb = imm & 15, imm >> 4 & 1
        level = lambda v: (v | 0xC000) >> p & 1
        self.jumped = False
        nxt, cost, halted = self.pc + 1, 1, False

        def jump(to):
            nonlocal nxt, cost
            nxt, cost, self.jumped = to, 2, True

        if op == 0x00: halted = True
        elif op == 0x01: r[d] = imm
        elif op == 0x02: r[d] = imm << 16 | r[d] & 0xFFFF
        elif op == 0x03: r[d] = (r[a] + src2) & M32
        elif op == 0x04: r[d] = (r[a] - src2) & M32
        elif op == 0x05: r[d] = r[a] & src2
        elif op == 0x06: r[d] = r[a] | src2
        elif op == 0x07: r[d] = r[a] ^ src2
        elif op == 0x08: r[d] = r[a] << (src2 & 31) & M32
        elif op == 0x09: r[d] = r[a] >> (src2 & 31)
        elif op == 0x0A: self.load, cost = (d, self.mem[(r[a] + simm) & 511]), 2
        elif op == 0x0B: self.mem[(r[a] + simm) & 511], cost = r[d], 2
        elif op == 0x0C: jump(imm)
        elif op == 0x0D: r[d] = nxt & 511; jump(imm)
        elif op == 0x0E: jump(r[a])
        elif op == 0x0F:
            if (r[a] == 0, r[a] != 0, signed(r[a]) < 0, signed(r[a]) >= 0)[mode]: jump(imm)
        elif op == 0x10:
            r[d] = (r[d] - 1) & M32
            if r[d]: jump(imm)
        elif op == 0x11:
            if self.c == mode & 1: jump(imm)
        elif op == 0x12:
            if p < 8:
                if mode == 2: self.oe &= ~(1 << p); self.out &= ~(1 << p)
                else: self.drive(p, (0, 1, 0, self.out >> p & 1 ^ 1)[mode])
        elif op == 0x13:
            self.drive(p, r[d] >> 31 if msb else r[d] & 1)
            r[d] = r[d] << 1 & M32 if msb else r[d] >> 1
        elif op == 0x14: r[d] = (r[d] << 1 & M32 | level(pins)) if msb else (r[d] >> 1 | level(pins) << 31)
        elif op == 0x15:
            v, old = level(pins), level(self.prev)
            met = (v == 0, v == 1, not self.first and v > old, not self.first and v < old)[mode]
            timed = imm >> 5 & 1
            if not met and not (timed and late >= 0): return False, 0, False
            if timed: self.c = int(not met)
        elif op == 0x16: self.t = (now + src2) & M32
        elif op == 0x17: self.t = (self.t + src2) & M32
        elif op == 0x18:
            if late < 0: return False, 0, False
            self.c = int(late > 0)
        elif op == 0x19: r[d] = now
        elif op == 0x1A:
            if not tx_room and not mode & 1: return False, 0, False
            if tx_room: self.tx.append(r[d])
            if mode & 1: self.c = int(not tx_room)
        elif op == 0x1B:
            if not rx_ready and not mode & 1: return False, 0, False
            if rx_ready: r[d] = self.rx.pop(0)
            if mode & 1: self.c = int(not rx_ready)
        elif op == 0x1C:
            if mode & 2: self.marker = mode & 1
            else: self.flag = mode & 1
        elif op == 0x1D: r[d] = pins
        elif op == 0x1E:
            met = (pins ^ r[d]) & imm & 0x3FFF
            timed = imm >> 14 & 1
            if not met and not (timed and late >= 0): return False, 0, False
            r[d] = pins
            if timed: self.c = int(not met)
        else: halted, self.trapped = True, 1
        self.executed[op] += 1
        self.pc = nxt & 511
        return True, cost, halted


class Chip:
    """Two cores and the pin block."""

    def __init__(self, now):
        self.cores, self.now, self.cfg = [Core(), Core()], now, 0
        self.s1 = self.s2 = 0x1FFF

    def pads(self):
        """(value, enable) of the eight protocol pins."""
        own, od = self.cfg & 255, self.cfg >> 8 & 255
        a, b = self.cores
        pull = a.oe & ~a.out | b.oe & ~b.out
        oe = od & pull | ~od & (own & b.oe | ~own & a.oe)
        return ~od & (own & b.out | ~own & a.out) & 255, oe & 255

    def clock(self, uio, extra, cfg, ctl=(None, None), push=(None, None), pop=(False, False)):
        out, oe = self.pads()
        loop = self.cfg >> 16 & 255
        seen = [self.cores[1 - i].flag << 13 | self.s2 for i in (0, 1)]
        for i, core in enumerate(self.cores):
            core.clock(self.now, seen[i], ctl[i], push[i], pop[i])
        self.s2, self.s1 = self.s1, extra << 8 | (loop & (out | ~oe) | ~loop & uio) & 255
        self.cfg = cfg
        self.now = (self.now + 1) & M32
