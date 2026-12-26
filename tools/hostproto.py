"""Byte frames for the chip's host port. Used by the tests and the demo-board script, so it must also run in MicroPython."""

RUN, RESTART, CLEAR = 1, 2, 4


def _words(ws):
    return b"".join((w & 0xFFFFFFFF).to_bytes(4, "big") for w in ws)


def _cmd(op, core):
    return bytes([op << 5 | core << 4])


def write_mem(core, addr, words): return _cmd(1, core) + addr.to_bytes(2, "big") + _words(words)
def read_mem(core, addr, count): return _cmd(2, core) + addr.to_bytes(2, "big") + bytes(1 + 4 * count)
def ctrl(core, bits): return _cmd(3, core) + bytes([bits])
def fifo_write(core, words): return _cmd(4, core) + _words(words)
def fifo_read(core): return _cmd(5, core) + bytes(5)
def config(owner=0, open_drain=0, loopback=0): return _cmd(6, 0) + bytes([0, loopback, open_drain, owner])
def status(): return _cmd(7, 0) + bytes(5)


def reply_words(reply, skip):
    """Words in a reply after `skip` command, address and dummy bytes."""
    d = reply[skip:]
    return [int.from_bytes(d[i:i + 4], "big") for i in range(0, len(d), 4)]


def parse_status(reply):
    w = reply_words(reply, 2)[0]
    def one(h):
        return dict(running=h & 1, trap=h >> 1 & 1, mem_busy=h >> 2 & 1, overflow=h >> 3 & 1,
                    underflow=h >> 4 & 1, rx_level=h >> 5 & 7, tx_level=h >> 8 & 7)
    return one(w & 0xFFFF), one(w >> 16)
