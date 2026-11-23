# Tests for aigaio_array_bs: 2x2 systolic array with bit-serial PEs.
# Same idea as test/array, but every step is a "beat" of 8 clocks,
# and the skew (the wave) is one BEAT instead of one clock.
# SPDX-License-Identifier: Apache-2.0
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge


def to_signed(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst_n.value = 0
    dut.acc_clr.value = 0
    dut.bit_idx.value = 0
    for sig in (dut.a0_in, dut.a1_in, dut.w0_in, dut.w1_in, dut.a0_valid, dut.a1_valid):
        sig.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def beat(dut):
    """Run one 8-clock beat with whatever is on the inputs."""
    for i in range(8):
        dut.bit_idx.value = i
        await FallingEdge(dut.clk)


async def matmul(dut, A, W):
    K = len(A[0])
    # clear
    dut.a0_valid.value = 0
    dut.a1_valid.value = 0
    dut.acc_clr.value = 1
    await beat(dut)
    dut.acc_clr.value = 0

    for t in range(K + 1):
        on0 = t < K                       # row 0 / column 0 start at beat 0
        dut.a0_in.value = (A[0][t] if on0 else 0) & 0xFF
        dut.a0_valid.value = 1 if on0 else 0
        dut.w0_in.value = (W[t][0] if on0 else 0) & 0xFF
        on1 = 1 <= t <= K                 # row 1 / column 1: one BEAT later
        dut.a1_in.value = (A[1][t - 1] if on1 else 0) & 0xFF
        dut.a1_valid.value = 1 if on1 else 0
        dut.w1_in.value = (W[t - 1][1] if on1 else 0) & 0xFF
        await beat(dut)

    dut.a0_valid.value = 0
    dut.a1_valid.value = 0
    for _ in range(3):                    # let the last wave reach PE11
        await beat(dut)

    return [
        [to_signed(int(dut.acc00.value), 21), to_signed(int(dut.acc01.value), 21)],
        [to_signed(int(dut.acc10.value), 21), to_signed(int(dut.acc11.value), 21)],
    ]


def expected_result(A, W):
    K = len(A[0])
    return [[sum(A[i][k] * W[k][j] for k in range(K)) for j in range(2)] for i in range(2)]


@cocotb.test()
async def simple_2x2(dut):
    await setup(dut)
    got = await matmul(dut, [[1, 2], [3, 4]], [[5, 6], [7, 8]])
    assert got == [[19, 22], [43, 50]], f"got {got}"


@cocotb.test()
async def each_pe_is_different(dut):
    await setup(dut)
    A = [[1, 0], [0, 10]]
    W = [[100, -100], [-1, -7]]
    got = await matmul(dut, A, W)
    assert got == expected_result(A, W), f"expected {expected_result(A, W)}, got {got}"


@cocotb.test()
async def worst_case_block_of_32(dut):
    await setup(dut)
    A = [[-128] * 32, [-128] * 32]
    W = [[-128, -128] for _ in range(32)]
    got = await matmul(dut, A, W)
    assert got == [[524288] * 2] * 2, f"got {got}"


@cocotb.test()
async def random_matmuls(dut):
    await setup(dut)
    rng = random.Random(2026)
    for _ in range(15):
        A = [[rng.randint(-128, 127) for _ in range(32)] for _ in range(2)]
        W = [[rng.randint(-128, 127) for _ in range(2)] for _ in range(32)]
        got = await matmul(dut, A, W)
        assert got == expected_result(A, W), f"expected {expected_result(A, W)}, got {got}"


@cocotb.test()
async def back_to_back_clears(dut):
    await setup(dut)
    await matmul(dut, [[9, 9], [9, 9]], [[9, 9], [9, 9]])
    got = await matmul(dut, [[1, 2], [3, 4]], [[5, 6], [7, 8]])
    assert got == [[19, 22], [43, 50]], f"leftover sums? got {got}"
