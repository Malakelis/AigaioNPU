# Tests for aigaio_core_ihp: matrix multiplies streamed through IHP's SRAM.
# SPDX-License-Identifier: Apache-2.0
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.rst_n.value = 0
    for sig in (dut.in_valid, dut.in_data, dut.start, dut.len, dut.int4, dut.sh):
        sig.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await FallingEdge(dut.clk)


def rand_job(K, int4=False):
    lo, hi = (-8, 7) if int4 else (-128, 127)
    A = [[random.randint(lo, hi) for _ in range(K)] for _ in range(2)]
    W = [[random.randint(-128, 127) for _ in range(2)] for _ in range(K)]
    return A, W


def expected(A, W, sh=0):
    sa = [sh & 3, (sh >> 2) & 3]
    sw = [(sh >> 4) & 3, (sh >> 6) & 3]
    return [sum(a * w[c] for a, w in zip(A[r], W)) << (sa[r] + sw[c])
            for r in range(2) for c in range(2)]


async def load(dut, A, W, gap=0.0):
    for k in range(len(W)):
        while random.random() < gap:
            await FallingEdge(dut.clk)
        word = b"".join((v & 0xFF).to_bytes(1, "little") for v in (A[0][k], A[1][k], W[k][0], W[k][1]))
        dut.in_data.value = int.from_bytes(word, "little")
        dut.in_valid.value = 1
        await ReadOnly()
        while not dut.in_ready.value:
            await FallingEdge(dut.clk)
            await ReadOnly()
        await FallingEdge(dut.clk)
        dut.in_valid.value = 0


async def run(dut, K, int4=False, sh=0):
    """Pulse start and wait for done. Returns ([acc00, acc01, acc10, acc11], clocks)."""
    dut.len.value = K
    dut.int4.value = int(int4)
    dut.sh.value = sh
    dut.start.value = 1
    await FallingEdge(dut.clk)
    dut.start.value = 0
    clocks = 1
    while not dut.done.value:
        await FallingEdge(dut.clk)
        clocks += 1
        assert clocks < 50000, "no done"
    return [s.value.to_signed() for s in (dut.acc00, dut.acc01, dut.acc10, dut.acc11)], clocks


@cocotb.test()
async def readme_example(dut):
    await setup(dut)
    A, W = [[1, 2], [3, 4]], [[5, 6], [7, 8]]
    await load(dut, A, W)
    got, _ = await run(dut, 2)
    assert got == [19, 22, 43, 50], got


@cocotb.test()
async def preloaded_jobs_and_cycle_count(dut):
    await setup(dut)
    random.seed(1)
    for int4 in (False, True):
        for K in (1, 2, 7, 32, 64):
            A, W = rand_job(K, int4)
            await load(dut, A, W)
            for _ in range(4):
                await FallingEdge(dut.clk)
            got, clocks = await run(dut, K, int4)
            assert got == expected(A, W), (int4, K, got)
            beat = 4 if int4 else 8
            assert clocks == (K + 4) * beat + 1, (int4, K, clocks)   # one step per beat
            dut._log.info(f"{'INT4' if int4 else 'INT8'} K={K}: {clocks} clocks")


@cocotb.test()
async def extremes(dut):
    await setup(dut)
    for a, w in ((-128, -128), (-128, 127), (127, -128), (127, 127)):
        A, W = [[a] * 64, [a] * 64], [[w, w]] * 64
        await load(dut, A, W)
        got, _ = await run(dut, 64)
        assert got == expected(A, W), (a, w, got)


@cocotb.test()
async def slow_loader_makes_bubbles(dut):
    await setup(dut)
    random.seed(3)
    for int4 in (False, True):
        for _ in range(20):
            K = random.randint(1, 100)       # longer than the FIFO: it must stream
            A, W = rand_job(K, int4)
            task = cocotb.start_soon(load(dut, A, W, gap=0.93))
            got, _ = await run(dut, K, int4)
            await task
            assert got == expected(A, W), (int4, K, got)


@cocotb.test()
async def mx_offsets_random(dut):
    await setup(dut)
    random.seed(4)
    for _ in range(60):
        K = random.randint(1, 32)
        sh = random.getrandbits(8)
        int4 = random.random() < 0.5
        A, W = rand_job(K, int4)
        await load(dut, A, W)
        got, _ = await run(dut, K, int4, sh)
        assert got == expected(A, W, sh), (K, sh, int4, got)


@cocotb.test()
async def queued_back_to_back_jobs(dut):
    await setup(dut)
    random.seed(5)
    jobs = [rand_job(16) for _ in range(4)]
    for A, W in jobs:
        await load(dut, A, W)
    for A, W in jobs:
        got, _ = await run(dut, 16)
        assert got == expected(A, W)
