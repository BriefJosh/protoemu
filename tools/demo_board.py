"""Reaction-time demo for the Tiny Tapeout demo board (MicroPython, ttboard SDK 3). Needs no other hardware.

Core 0 plays the ECG sensor and core 1 is the stopwatch. The board's RP2350 loads both programs and is also the patient
monitor under test: it reads the sensor over SPI on uio[0] to uio[4], and raises its alarm on ui[3] after three readings
in a row with the lead-off bit. Switch all ui_in DIP switches off. On a computer:

    python tools/asm.py firmware/ecg_ads1292r.s -o ecg.hex
    python tools/asm.py firmware/stopwatch.s -o stopwatch.hex
    mpremote cp tools/hostproto.py tools/demo_board.py ecg.hex stopwatch.hex :
    mpremote exec "import demo_board; demo_board.main()"
"""
import gc
import time

import hostproto as hp

PROJECT = "tt_um_briefjosh_protoemu"
CLOCK = 50000000
SCK, MOSI, HOST_CS, ALARM = 1, 2, 4, 8          # ui_in
MISO = 1                                        # uo_out
CS, DIN, SCLK, DRDY = 1, 2, 8, 16               # uio, and DOUT below
DOUT_PIN = 2
START, RDATAC, SDATAC, RREG, WREG = 0x08, 0x10, 0x11, 0x20, 0x40
ECG_ID = 0x73
DETACHED = 1
FAULTY = 8                                      # samples a fault lasts
READINGS = 3                                    # faulty readings before the alarm
NO_ALARM, ALREADY_ON = 0xFFFFFFFF, 0xFFFFFFFE
TRIES = 200000                                  # looks at the chip before giving up


class Demo:
    """`io` holds the board library's functions that read and write a whole port at once."""

    def __init__(self, io):
        self.io = io
        self.ui = HOST_CS
        io.write_ui_in_byte(self.ui)
        io.write_uio_byte(CS)

    # --- host port ---
    def xfer(self, data, reply=True):
        write, read = self.io.write_ui_in_byte, self.io.read_uo_out_byte
        low = self.ui & ~HOST_CS
        got = bytearray(len(data))
        write(low)
        for i, byte in enumerate(data):
            v = 0
            for bit in range(7, -1, -1):
                out = low | (MOSI if byte >> bit & 1 else 0)
                write(out)
                if reply:
                    v = v << 1 | read() & MISO
                write(out | SCK)
            got[i] = v
        write(low)
        write(self.ui)
        return bytes(got)

    def load(self, core, words):
        self.xfer(hp.ctrl(core, 0), False)
        self.xfer(hp.write_mem(core, 0, words), False)
        if hp.reply_words(self.xfer(hp.read_mem(core, 0, len(words))), 4) != list(words):
            raise RuntimeError("core %d: the program did not read back. Is the clock running?" % core)

    def start(self, core):
        self.xfer(hp.ctrl(core, hp.RUN | hp.RESTART), False)

    def result(self):
        for _ in range(TRIES):
            if hp.parse_status(self.xfer(hp.status()))[1]["tx_level"]:
                return hp.reply_words(self.xfer(hp.fifo_read(1)), 2)[0]
        raise RuntimeError("no word from the stopwatch")

    # --- the patient monitor under test ---
    def clock_bits(self, value, bits):
        """SPI mode 1: both sides change their data on the rising edge and read on the falling edge."""
        write, read = self.io.write_uio_byte, self.io.read_uio_byte
        got = 0
        for bit in range(bits - 1, -1, -1):
            out = DIN if value >> bit & 1 else 0
            write(out | SCLK)
            got = got << 1 | read() >> DOUT_PIN & 1
            write(out)
        return got

    def command(self, *data):
        self.io.write_uio_byte(0)
        got = [self.clock_bits(byte, 8) for byte in data]
        self.io.write_uio_byte(CS)
        return got

    def lead_off(self):
        """Wait for a sample and read its status word. True if the electrode is off."""
        for _ in range(TRIES):
            if not self.io.read_uio_byte() & DRDY:
                break
        else:
            raise RuntimeError("the sensor has no new sample")
        self.io.write_uio_byte(0)
        status = self.clock_bits(0, 24)
        self.io.write_uio_byte(CS)
        if status >> 20 != 0b1100:
            raise RuntimeError("bad status word %06x" % status)
        return bool(status >> 17 & 1)

    def alarm(self, on):
        self.ui = HOST_CS | (ALARM if on else 0)
        self.io.write_ui_in_byte(self.ui)

    # --- the measurement ---
    def begin(self, limit=CLOCK):
        """Start both cores. The stopwatch waits at most `limit` clocks."""
        self.xfer(hp.config(owner=0), False)
        self.start(1)
        self.xfer(hp.fifo_write(1, [limit]), False)
        self.start(0)
        self.command(SDATAC)
        found = self.command(RREG, 0, 0)[2]
        if found != ECG_ID:
            raise RuntimeError("sensor ID is %02x, not %02x" % (found, ECG_ID))
        self.command(WREG | 1, 1, 0x01, 0xE0)   # 250 samples per second, lead-off comparators on
        self.command(RDATAC)
        self.command(START)

    def react(self, delay):
        """Detach the electrode after `delay` samples. Returns the clocks until the alarm."""
        self.xfer(hp.fifo_write(0, [DETACHED << 28 | FAULTY << 16 | delay]), False)
        bad = 0
        for _ in range(delay + 2 * FAULTY):
            bad = bad + 1 if self.lead_off() else 0
            if bad == READINGS:
                self.alarm(True)
                break
        clocks = self.result()
        self.alarm(False)
        while self.lead_off():
            pass
        return clocks


def read_hex(name):
    with open(name) as f:
        return [int(line, 16) for line in f]


def report(clocks):
    if clocks == NO_ALARM:
        return "no alarm"
    if clocks == ALREADY_ON:
        return "the alarm was already on"
    ms = CLOCK // 1000                          # whole numbers: floats on the board have about 7 digits
    return "%d.%05d ms" % (clocks // ms, clocks % ms * 100000 // ms)


def main(runs=10):
    import ttboard.util.platform as platform
    from ttboard.demoboard import DemoBoard
    from ttboard.mode import RPMode

    tt = DemoBoard.get()
    if tt.mode != RPMode.ASIC_RP_CONTROL:
        tt.mode = RPMode.ASIC_RP_CONTROL
    tt.shuttle.get(PROJECT).enable()
    demo = Demo(platform)
    tt.clock_project_PWM(CLOCK)
    tt.reset_project(True)
    time.sleep(0.001)
    tt.reset_project(False)
    time.sleep(0.001)
    tt.uio_oe_pico.value = CS | DIN | SCLK      # not before the reset: the chip might be driving these pins
    demo.load(0, read_hex("ecg.hex"))
    demo.load(1, read_hex("stopwatch.hex"))
    demo.begin()
    good = []
    for i in range(runs):
        gc.collect()                            # not while the monitor is being timed
        clocks = demo.react(5 + i % 7)
        print("run %d: %s" % (i + 1, report(clocks)))
        if clocks < ALREADY_ON:
            good.append(clocks)
    if good:
        print("shortest %s, longest %s" % (report(min(good)), report(max(good))))
