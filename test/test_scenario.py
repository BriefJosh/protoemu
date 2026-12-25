"""Both cores at work: one plays a sensor with a fault, the other times the alarm of a simulated device."""
import os

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip
from cocotb.triggers import ClockCycles, FallingEdge, Timer
from cocotb.utils import get_sim_time
from test_ecg import DRDY, RDATAC, RREG, SDATAC, START, WREG, Monitor, fault
from test_i2c import FAST, Bus
from test_ppg import FIFO_CONFIG, OPEN_DRAIN, WR_PTR
from test_ppg import Monitor as PulseMonitor

DETACHED, DROPPED, FROZEN, STUCK = 1, 2, 3, 4
NO_ALARM, ALREADY_ON = 0xFFFFFFFF, 0xFFFFFFFE
ALARM_PIN = 3                                   # ui[3]
GATES = os.environ.get("GATES") == "yes"
LIMIT = dict(timeout_time=80, timeout_unit="ms")
LONG = dict(LIMIT, skip=GATES)                  # left out of the slow gate-level run


def clocks(): return get_sim_time("ns") / 20


async def bench(dut, period=20000, limit=100000, **defines):
    """Core 0 is the ECG sensor, core 1 the stopwatch."""
    chip = await new_chip(dut)
    chip.set_ui(ALARM_PIN, 1 - defines.get("ACTIVE", 1))
    m = Monitor(dut)
    await chip.run_file("stopwatch.s", core=1, defines=defines, direct=True)
    await chip.xfer(hp.fifo_write(1, [limit]))
    await chip.run_file("ecg_ads1292r.s", defines=dict(PERIOD=period), direct=True)
    await Timer(20, "us")
    await m.command(START)
    await m.ready()
    return chip, m


async def marker(dut):
    """Wait for core 0's marker to rise. It follows the start of a fault by two clocks."""
    while int(dut.uo_out.value) >> 2 & 1:
        await dut.uo_out.value_change
    while not int(dut.uo_out.value) >> 2 & 1:
        await dut.uo_out.value_change


async def result(chip):
    """The stopwatch's next word."""
    while not (await chip.status(1))["tx_level"]:
        await Timer(5, "us")
    return await chip.pop(1)


async def known_delay(dut, delays, kind=DETACHED, active=1):
    chip, m = await bench(dut, ACTIVE=active)
    errors = []
    for delay in delays:
        await chip.xfer(hp.fifo_write(0, [fault(kind, length=1, delay=2)]))
        await marker(dut)
        await FallingEdge(dut.clk)
        await ClockCycles(dut.clk, delay - 2, rising=False)
        chip.set_ui(ALARM_PIN, active)
        errors.append(await result(chip) - delay)
        chip.set_ui(ALARM_PIN, 1 - active)
    dut._log.info("stopwatch error in clocks: %s", errors)
    assert max(map(abs, errors)) <= 3
    assert max(errors) == min(errors), "the error does not depend on the delay"


@cocotb.test(**LONG)
async def measures_a_known_delay(dut):
    await known_delay(dut, [12, 13, 100, 1001, 30000])


@cocotb.test(**LONG)
async def measures_when_samples_are_dropped_and_the_alarm_is_active_low(dut):
    await known_delay(dut, [20, 777], kind=DROPPED, active=0)


@cocotb.test(**LONG)
async def reports_a_missing_or_early_alarm(dut):
    chip, m = await bench(dut, limit=30000)
    await chip.xfer(hp.fifo_write(0, [fault(FROZEN, length=1)]))
    assert await result(chip) == NO_ALARM
    chip.set_ui(ALARM_PIN, 1)
    await chip.xfer(hp.fifo_write(0, [fault(FROZEN, length=1)]))
    assert await result(chip) == ALREADY_ON


@cocotb.test(**LIMIT)
async def monitor_notices_a_detached_electrode(dut):
    """The device reads every ECG frame over SPI and alarms after three readings with the lead-off bit."""
    chip, m = await bench(dut)
    await m.command(SDATAC)
    await m.command(WREG | 1, 1, 0x01, 0xE0)
    await m.command(RDATAC)
    await chip.xfer(hp.fifo_write(0, [fault(DETACHED, delay=2)]))
    first, bad = None, 0
    while bad < 3:
        t = await m.ready()
        status, _, _ = await m.sample()
        if status >> 17 & 1:
            first, bad = first or t, bad + 1
    await Timer(123, "us")
    chip.set_ui(ALARM_PIN, 1)
    true = clocks() - first
    measured = await result(chip)
    dut._log.info("stopwatch: true %d, measured %d clocks", true, measured)
    assert abs(measured - true) <= 3
    assert 2 * 20000 < measured < 3 * 20000


@cocotb.test(**LONG)
async def monitor_notices_a_removed_finger(dut):
    """The device polls the PPG sensor over I2C and alarms after three readings near zero."""
    chip = await new_chip(dut)
    await chip.xfer(hp.config(open_drain=OPEN_DRAIN))
    m = PulseMonitor(Bus(dut, chip, FAST, lazy=True))
    await chip.run_file("stopwatch.s", core=1, direct=True)
    await chip.xfer(hp.fifo_write(1, [10000000]))
    await chip.run_file("ppg_max30102.s", defines=dict(PERIOD=25000), direct=True)
    await m.write(FIFO_CONFIG, 0x00, 3, 0x27)
    await m.write(WR_PTR, 0, 0, 0)
    seen = []

    async def onset():
        await marker(dut)
        seen.append(clocks())
    cocotb.start_soon(onset())
    await chip.xfer(hp.fifo_write(0, [fault(DETACHED, delay=1)]))
    bad = 0
    while bad < 3:
        for red, _ in await m.new_samples(1):
            bad = bad + 1 if red < 1000 else 0
    chip.set_ui(ALARM_PIN, 1)
    true = clocks() - seen[0] + 2                    # the marker follows the fault by two clocks
    measured = await result(chip)
    dut._log.info("stopwatch: true %d, measured %d clocks", true, measured)
    assert abs(measured - true) <= 3
