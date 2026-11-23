# Tests for aigaio_array: 2x2 output-stationary systolic array
# SPDX-License-Identifier: Apache-2.0
#
# Computes C = A x W where A is 2xK (activations) and W is Kx2 (weights).
#   row i of A  enters on the left  (a0_in, a1_in)
#   col j of W  enters on the top   (w0_in, w1_in)
#   PE(i,j) ends up holding C[i][j]
#
# SKEW (the "wave"): row 1 and column 1 start ONE clock later than row 0 / column 0,
# because their data reaches PE10/PE01/PE11 through a neighbor one clock late.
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
    for sig in (dut.a0_in, dut.a1_in, dut.w0_in, dut.w1_in, dut.a0_valid, dut.a1_valid):
        sig.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def matmul(dut, A, W):
    """Feed A (2xK) and W (Kx2) with skewed timing, return the 2x2 result."""
    K = len(A[0])

    # clear all accumulators for one clock
    dut.acc_clr.value = 1
    dut.a0_valid.value = 0
    dut.a1_valid.value = 0
    await FallingEdge(dut.clk)
    dut.acc_clr.value = 0

    for t in range(K + 1):
        # row 0 / column 0: start at t = 0
        on0 = t < K
        dut.a0_in.value = (A[0][t] if on0 else 0) & 0xFF
        dut.a0_valid.value = 1 if on0 else 0
        dut.w0_in.value = (W[t][0] if on0 else 0) & 0xFF

        # row 1 / column 1: same data, but ONE clock later (the skew)
        on1 = 1 <= t <= K
        dut.a1_in.value = (A[1][t - 1] if on1 else 0) & 0xFF
        dut.a1_valid.value = 1 if on1 else 0
        dut.w1_in.value = (W[t - 1][1] if on1 else 0) & 0xFF

        await FallingEdge(dut.clk)

    # stop feeding, let the last wave reach PE11
    dut.a0_valid.value = 0
    dut.a1_valid.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)

    return [
        [to_signed(int(dut.acc00.value), 21), to_signed(int(dut.acc01.value), 21)],
        [to_signed(int(dut.acc10.value), 21), to_signed(int(dut.acc11.value), 21)],
    ]


def expected_result(A, W):
    """Plain Python matrix multiply: the answer key."""
    K = len(A[0])
    return [[sum(A[i][k] * W[k][j] for k in range(K)) for j in range(2)] for i in range(2)]


@cocotb.test()
async def simple_2x2(dut):
    """Tiny example you can check by hand."""
    await setup(dut)
    A = [[1, 2],
         [3, 4]]
    W = [[5, 6],
         [7, 8]]
    got = await matmul(dut, A, W)
    # by hand: [[1*5+2*7, 1*6+2*8], [3*5+4*7, 3*6+4*8]] = [[19, 22], [43, 50]]
    assert got == [[19, 22], [43, 50]], f"got {got}"


@cocotb.test()
async def each_pe_is_different(dut):
    """Catches wiring mistakes: every PE must get its OWN row/column."""
    await setup(dut)
    A = [[1, 0],
         [0, 10]]
    W = [[100, -100],
         [-1, -7]]
    got = await matmul(dut, A, W)
    assert got == expected_result(A, W), f"expected {expected_result(A, W)}, got {got}"


@cocotb.test()
async def worst_case_block_of_32(dut):
    """All -128: every PE must reach 524288 without overflow."""
    await setup(dut)
    A = [[-128] * 32, [-128] * 32]
    W = [[-128, -128] for _ in range(32)]
    got = await matmul(dut, A, W)
    assert got == [[524288] * 2] * 2, f"got {got}"


@cocotb.test()
async def random_matmuls(dut):
    """30 random 2x32 by 32x2 multiplies vs. Python."""
    await setup(dut)
    rng = random.Random(2026)
    for _ in range(30):
        A = [[rng.randint(-128, 127) for _ in range(32)] for _ in range(2)]
        W = [[rng.randint(-128, 127) for _ in range(2)] for _ in range(32)]
        got = await matmul(dut, A, W)
        assert got == expected_result(A, W), f"expected {expected_result(A, W)}, got {got}"


@cocotb.test()
async def back_to_back_clears(dut):
    """Second multiply must not include leftovers from the first (acc_clr works)."""
    await setup(dut)
    await matmul(dut, [[9, 9], [9, 9]], [[9, 9], [9, 9]])
    A = [[1, 2], [3, 4]]
    W = [[5, 6], [7, 8]]
    got = await matmul(dut, A, W)
    assert got == [[19, 22], [43, 50]], f"leftover sums? got {got}"
