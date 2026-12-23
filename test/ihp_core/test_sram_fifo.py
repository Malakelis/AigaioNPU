# Tests for aigaio_sram_fifo. Run with:
#   make COCOTB_TOPLEVEL=aigaio_sram_fifo COCOTB_TEST_MODULES=test_sram_fifo
# SPDX-License-Identifier: Apache-2.0
import random
from collections import deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.rst_n.value = 0
    for sig in (dut.flush, dut.wr_valid, dut.wr_data, dut.rd_ready):
        sig.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def cycle(dut, model, wr=None, rd=False):
    """One clock. Drives inputs, checks the output word against the model. Returns (pushed, popped)."""
    dut.wr_valid.value = int(wr is not None)
    dut.wr_data.value = wr or 0
    dut.rd_ready.value = int(rd)
    await ReadOnly()
    pushed = wr is not None and bool(dut.wr_ready.value)
    popped = rd and bool(dut.rd_valid.value)
    if popped:
        assert model, "FIFO gave a word while the model is empty"
        assert int(dut.rd_data.value) == model.popleft()
    if pushed:
        model.append(wr)
    await FallingEdge(dut.clk)
    return pushed, popped


@cocotb.test()
async def fill_then_drain(dut):
    await setup(dut)
    model = deque()
    accepted = 0
    for i in range(80):
        accepted += (await cycle(dut, model, wr=0xA5000000 + i))[0]
    assert accepted == 66, accepted          # 64 in the SRAM + 2 in the buffer
    assert not dut.wr_ready.value
    for _ in range(80):
        await cycle(dut, model, rd=True)
    assert not model and not dut.rd_valid.value


@cocotb.test()
async def full_throughput(dut):
    await setup(dut)
    model = deque()
    pops = 0
    for i in range(500):
        pushed, popped = await cycle(dut, model, wr=random.getrandbits(32), rd=True)
        assert pushed
        pops += popped
    assert pops >= 497, pops                 # one word per clock after the first few


@cocotb.test()
async def random_traffic(dut):
    await setup(dut)
    random.seed(2027)
    model = deque()
    for p_wr, p_rd in ((0.9, 0.2), (0.2, 0.9), (0.5, 0.5), (1.0, 0.95)):
        for _ in range(5000):
            wr = random.getrandbits(32) if random.random() < p_wr else None
            await cycle(dut, model, wr=wr, rd=random.random() < p_rd)
            assert len(model) <= 66
    for _ in range(80):
        await cycle(dut, model, rd=True)
    assert not model


@cocotb.test()
async def flush_empties(dut):
    await setup(dut)
    model = deque()
    for n in (1, 2, 3, 40):
        for i in range(n):
            await cycle(dut, model, wr=i)
        dut.flush.value = 1
        await cycle(dut, deque())
        dut.flush.value = 0
        model.clear()
        for _ in range(4):
            await cycle(dut, model)
            assert not dut.rd_valid.value
        await cycle(dut, model, wr=0xC0FFEE)
        for _ in range(4):
            await cycle(dut, model, rd=True)
        assert not model
