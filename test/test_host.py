import random

import cocotb
import hostproto_path  # noqa: F401
import hostproto as hp
from chip import new_chip


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def memory_round_trip(dut):
    chip = await new_chip(dut)
    rng = random.Random(1)
    data = [rng.getrandbits(32) for _ in range(20)]
    for addr in (0, 100, 492):
        await chip.xfer(hp.write_mem(0, addr, data))
        got = hp.reply_words(await chip.xfer(hp.read_mem(0, addr, len(data))), 4)
        assert got == data


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def cut_short_frame_writes_nothing(dut):
    chip = await new_chip(dut)
    await chip.xfer(hp.write_mem(0, 5, [0x11111111, 0x22222222]))
    frame = hp.write_mem(0, 5, [0xAAAAAAAA, 0xBBBBBBBB])
    await chip.bits(frame, 8 * len(frame) - 1)
    got = hp.reply_words(await chip.xfer(hp.read_mem(0, 5, 2)), 4)
    assert got == [0xAAAAAAAA, 0x22222222]


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def errors_are_sticky_until_cleared(dut):
    chip = await new_chip(dut)
    assert await chip.pop() == 0
    assert (await chip.status())["underflow"] == 1
    await chip.xfer(hp.fifo_write(0, [1, 2, 3, 4]))
    s = await chip.status()
    assert (s["rx_level"], s["overflow"]) == (4, 0)
    await chip.xfer(hp.fifo_write(0, [5]))
    s = await chip.status()
    assert (s["rx_level"], s["overflow"], s["underflow"]) == (4, 1, 1)
    assert int(dut.uo_out.value[6]) == 1
    await chip.xfer(hp.ctrl(0, hp.CLEAR))
    s = await chip.status()
    assert (s["overflow"], s["underflow"]) == (0, 0)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def running_core_protects_its_memory(dut):
    chip = await new_chip(dut)
    await chip.run("here: JMP here")
    await chip.xfer(hp.write_mem(0, 0, [0]))
    s = await chip.status()
    assert (s["running"], s["mem_busy"]) == (1, 1)
    await chip.xfer(hp.ctrl(0, 0))
    s = await chip.status()
    assert s["running"] == 0
    assert hp.reply_words(await chip.xfer(hp.read_mem(0, 0, 1)), 4)[0] != 0
