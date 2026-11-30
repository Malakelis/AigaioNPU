# Tests for aigaio_array_mx: 2x2 systolic array, bit-serial MXINT8 PEs.
# Same flow as test/array_bs, plus a 2-bit block-exponent offset per operand.
# SPDX-License-Identifier: Apache-2.0
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

ACC_W = 28


def to_signed(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst_n.value = 0
    dut.acc_clr.value = 0
    dut.bit_idx.value = 0
    dut.last_bit.value = 0
    for sig in (dut.a0_in, dut.a1_in, dut.w0_in, dut.w1_in, dut.a0_valid, dut.a1_valid,
                dut.a0_sh, dut.a1_sh, dut.w0_sh, dut.w1_sh):
        sig.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def beat(dut, nbits=8):
    for i in range(nbits):
        dut.bit_idx.value = i
        dut.last_bit.value = int(i == nbits - 1)   # sign bit: 7 in INT8, 3 in INT4
        await FallingEdge(dut.clk)


async def matmul(dut, A, W, SA=None, SW=None, nbits=8):
    """A: 2xK ints, W: Kx2 ints, SA: 2xK offsets for A, SW: Kx2 offsets for W."""
    K = len(A[0])
    SA = SA or [[0] * K, [0] * K]
    SW = SW or [[0, 0] for _ in range(K)]
    dut.a0_valid.value = 0
    dut.a1_valid.value = 0
    dut.acc_clr.value = 1
    await beat(dut, nbits)
    dut.acc_clr.value = 0

    for t in range(K + 1):
        on0 = t < K
        dut.a0_in.value = (A[0][t] if on0 else 0) & 0xFF
        dut.a0_sh.value = SA[0][t] if on0 else 0
        dut.a0_valid.value = 1 if on0 else 0
        dut.w0_in.value = (W[t][0] if on0 else 0) & 0xFF
        dut.w0_sh.value = SW[t][0] if on0 else 0
        on1 = 1 <= t <= K
        dut.a1_in.value = (A[1][t - 1] if on1 else 0) & 0xFF
        dut.a1_sh.value = SA[1][t - 1] if on1 else 0
        dut.a1_valid.value = 1 if on1 else 0
        dut.w1_in.value = (W[t - 1][1] if on1 else 0) & 0xFF
        dut.w1_sh.value = SW[t - 1][1] if on1 else 0
        await beat(dut, nbits)

    dut.a0_valid.value = 0
    dut.a1_valid.value = 0
    for _ in range(3):
        await beat(dut, nbits)

    return [
        [to_signed(int(dut.acc00.value), ACC_W), to_signed(int(dut.acc01.value), ACC_W)],
        [to_signed(int(dut.acc10.value), ACC_W), to_signed(int(dut.acc11.value), ACC_W)],
    ]


def expected(A, W, SA, SW):
    K = len(A[0])
    return [[sum((A[i][k] * W[k][j]) << (SA[i][k] + SW[k][j]) for k in range(K))
             for j in range(2)] for i in range(2)]


@cocotb.test()
async def int8_mode_unchanged(dut):
    """All offsets 0 -> same answers as the INT8 array."""
    await setup(dut)
    got = await matmul(dut, [[1, 2], [3, 4]], [[5, 6], [7, 8]])
    assert got == [[19, 22], [43, 50]], f"got {got}"


@cocotb.test()
async def offsets_reach_the_right_pe(dut):
    """Different offset per row/column: each PE must use a_sh(row) + w_sh(col)."""
    await setup(dut)
    A = [[1], [1]]
    W = [[1, 1]]
    SA = [[1], [3]]          # row 0: x2, row 1: x8
    SW = [[0, 2]]            # col 0: x1, col 1: x4
    got = await matmul(dut, A, W, SA, SW)
    assert got == [[2, 8], [8, 32]], f"got {got}"


@cocotb.test()
async def worst_case_magnitude(dut):
    """-128 * -128, max offsets (3+3), 32 steps: 32 * 2^14 * 2^6 = 2^25."""
    await setup(dut)
    K = 32
    A = [[-128] * K, [-128] * K]
    W = [[-128, -128] for _ in range(K)]
    SA = [[3] * K, [3] * K]
    SW = [[3, 3] for _ in range(K)]
    got = await matmul(dut, A, W, SA, SW)
    assert got == [[1 << 25] * 2] * 2, f"got {got}"


@cocotb.test()
async def random_mx_blocks(dut):
    """Two 32-element MX blocks with random offsets per block."""
    await setup(dut)
    rng = random.Random(2026)
    for _ in range(10):
        K = 64
        A = [[rng.randint(-127, 127) for _ in range(K)] for _ in range(2)]
        W = [[rng.randint(-127, 127) for _ in range(2)] for _ in range(K)]
        sa = [[rng.randint(0, 3) for _ in range(2)] for _ in range(2)]   # [row][block]
        sw = [[rng.randint(0, 3) for _ in range(2)] for _ in range(2)]   # [col][block]
        SA = [[sa[i][k // 32] for k in range(K)] for i in range(2)]
        SW = [[sw[j][k // 32] for j in range(2)] for k in range(K)]
        got = await matmul(dut, A, W, SA, SW)
        exp = expected(A, W, SA, SW)
        assert got == exp, f"expected {exp}, got {got}"


@cocotb.test()
async def int4_random_blocks(dut):
    """INT4 activations (4-clock beats) with random MX offsets through the whole array."""
    rng = random.Random(11)
    await setup(dut)
    for _ in range(3):
        K = 32
        A = [[rng.randint(-8, 7) for _ in range(K)] for _ in range(2)]
        W = [[rng.randint(-128, 127) for _ in range(2)] for _ in range(K)]
        SA = [[rng.randint(0, 3) for _ in range(K)] for _ in range(2)]
        SW = [[rng.randint(0, 3) for _ in range(2)] for _ in range(K)]
        got = await matmul(dut, A, W, SA, SW, nbits=4)
        exp = expected(A, W, SA, SW)
        assert got == exp, f"expected {exp}, got {got}"
