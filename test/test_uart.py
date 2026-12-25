import random

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip
from cocotb.triggers import FallingEdge, Timer
from cocotb.utils import get_sim_time

BIT_NS = 1e9 / 115200


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def transmit(dut):
    chip = await new_chip(dut)
    data = [0x00, 0xFF, 0x55, 0xA3]
    await chip.run_file("uart_tx.s")
    assert chip.pin(0) == 1
    cocotb.start_soon(chip.xfer(hp.fifo_write(0, data)))
    for want in data:
        while chip.pin(0) != 0:
            await FallingEdge(dut.clk)
        await Timer(round(BIT_NS * 1.5), "ns")
        got = 0
        for i in range(8):
            got |= chip.pin(0) << i
            await Timer(round(BIT_NS), "ns")
        assert (chip.pin(0), got) == (1, want)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def transmit_bit_times_are_exact(dut):
    chip = await new_chip(dut)
    await chip.run_file("uart_tx.s")
    cocotb.start_soon(chip.xfer(hp.fifo_write(0, [0x55])))
    edges, level = [], 1
    while len(edges) < 10:
        await FallingEdge(dut.clk)
        if chip.pin(0) != level:
            level = chip.pin(0)
            edges.append(get_sim_time("ns"))
    gaps = {round((b - a) / 20) for a, b in zip(edges, edges[1:])}
    assert gaps == {434}


async def send(dut, byte, bit_ns, stop=1):
    for b in [0] + [byte >> i & 1 for i in range(8)] + [stop]:
        dut.uio_in.value = 0xFD | b << 1
        await Timer(round(bit_ns), "ns")
    dut.uio_in.value = 0xFF


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def receive_with_clock_error(dut):
    chip = await new_chip(dut)
    await chip.run_file("uart_rx.s")
    rng = random.Random(2)
    for error in (0.97, 1.0, 1.03):
        data = [rng.randrange(256) for _ in range(3)]
        for byte in data:
            await send(dut, byte, BIT_NS * error)
        await Timer(20000, "ns")
        assert [await chip.pop() for _ in data] == data


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def receive_reports_framing_error(dut):
    chip = await new_chip(dut)
    await chip.run_file("uart_rx.s")
    await send(dut, 0x42, BIT_NS, stop=0)
    await Timer(20000, "ns")
    assert await chip.pop() == 0x142
