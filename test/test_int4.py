# Pin-level tests for INT4 activation mode (CLEAR ui_in[0] = 1).
# In INT4 mode each beat is 4 clocks and bit 3 of an activation is its sign bit;
# only a[3:0] is used. Weights stay INT8, and the MX offsets work the same way.
# SPDX-License-Identifier: Apache-2.0
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

LOAD_A0, LOAD_A1, LOAD_W0, LOAD_W1, STEP, CLEAR, SELECT, LOAD_SH = range(8)
GO = 1 << 3
INT8, INT4 = 0, 1


def to_signed(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


def sh_byte(a0, a1, w0, w1):
    return a0 | (a1 << 2) | (w0 << 4) | (w1 << 6)


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())  # 50 MHz
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)


async def command(dut, cmd, data=0):
    dut.ui_in.value = data & 0xFF
    dut.uio_in.value = cmd
    await ClockCycles(dut.clk, 2)
    dut.uio_in.value = cmd | GO
    await ClockCycles(dut.clk, 4)
    dut.uio_in.value = cmd
    await ClockCycles(dut.clk, 4)


async def read_pe32(dut, pe):
    value = 0
    for byte in range(4):
        await command(dut, SELECT, (byte << 2) | pe)
        value |= int(dut.uo_out.value) << (8 * byte)
    return to_signed(value, 32)


async def read_all(dut):
    return [[await read_pe32(dut, 0), await read_pe32(dut, 1)],
            [await read_pe32(dut, 2), await read_pe32(dut, 3)]]


async def matmul(dut, A, W, mode, SA=None, SW=None):
    """A: 2xK, W: Kx2. SA: 2xK offsets for A's rows, SW: Kx2 offsets for W's columns."""
    K = len(A[0])
    await command(dut, CLEAR, mode)
    last_sh = None
    for k in range(K):
        if SA is not None:
            sh = sh_byte(SA[0][k], SA[1][k], SW[k][0], SW[k][1])
            if sh != last_sh:
                await command(dut, LOAD_SH, sh)
                last_sh = sh
        await command(dut, LOAD_A0, A[0][k])
        await command(dut, LOAD_A1, A[1][k])
        await command(dut, LOAD_W0, W[k][0])
        await command(dut, LOAD_W1, W[k][1])
        await command(dut, STEP)
    await ClockCycles(dut.clk, 40)
    return await read_all(dut)


def expected(A, W, SA=None, SW=None):
    K = len(A[0])
    SA = SA or [[0] * K, [0] * K]
    SW = SW or [[0, 0] for _ in range(K)]
    return [[sum((A[i][k] * W[k][j]) << (SA[i][k] + SW[k][j]) for k in range(K))
             for j in range(2)] for i in range(2)]


@cocotb.test()
async def int4_random_matmuls(dut):
    """INT4 activations x INT8 weights, random 2x8 by 8x2 multiplies through the pins."""
    await setup(dut)
    rng = random.Random(2026)
    for _ in range(8):
        A = [[rng.randint(-8, 7) for _ in range(8)] for _ in range(2)]
        W = [[rng.randint(-128, 127) for _ in range(2)] for _ in range(8)]
        got = await matmul(dut, A, W, INT4)
        assert got == expected(A, W), f"A={A} W={W}: expected {expected(A, W)}, got {got}"


@cocotb.test()
async def int4_extremes(dut):
    """INT4 corners: -8 (sign bit only) and 7 against -128 and 127."""
    await setup(dut)
    A = [[-8, 7, -8, 7], [7, -8, -1, 0]]
    W = [[-128, 127], [-128, 127], [127, -128], [-1, 1]]
    got = await matmul(dut, A, W, INT4)
    assert got == expected(A, W), f"expected {expected(A, W)}, got {got}"


@cocotb.test()
async def int4_with_mx_offsets(dut):
    """INT4 activations with MX block-exponent offsets that change per step."""
    await setup(dut)
    rng = random.Random(5)
    K = 32
    A = [[rng.randint(-8, 7) for _ in range(K)] for _ in range(2)]
    W = [[rng.randint(-128, 127) for _ in range(2)] for _ in range(K)]
    SA = [[rng.randint(0, 3) for _ in range(K)] for _ in range(2)]
    SW = [[rng.randint(0, 3) for _ in range(2)] for _ in range(K)]
    got = await matmul(dut, A, W, INT4, SA, SW)
    exp = expected(A, W, SA, SW)
    assert got == exp, f"expected {exp}, got {got}"


@cocotb.test()
async def precision_switches_per_job(dut):
    """INT8 -> INT4 -> INT8 jobs back to back. INT8 values outside 4-bit range prove all 8 bits are back."""
    await setup(dut)
    A8 = [[100, -128, 37], [-90, 127, 64]]
    W8 = [[-77, 120], [55, -128], [3, 99]]
    A4 = [[-8, 7, 3], [5, -1, -6]]
    for A, W, mode in ((A8, W8, INT8), (A4, W8, INT4), (A8, W8, INT8)):
        got = await matmul(dut, A, W, mode)
        assert got == expected(A, W), f"mode={mode}: expected {expected(A, W)}, got {got}"


@cocotb.test()
async def int4_uses_low_nibble_only(dut):
    """INT4: only a[3:0] counts, so 0xA7 acts as 7 and 0x5C as -4."""
    await setup(dut)
    raw = [[0xA7, 0x5C], [0xF8, 0x0F]]
    W = [[10, -3], [2, 9]]
    A = [[to_signed(v & 0xF, 4) for v in row] for row in raw]
    got = await matmul(dut, raw, W, INT4)
    assert got == expected(A, W), f"expected {expected(A, W)}, got {got}"


@cocotb.test()
async def int4_steps_every_8_clocks(dut):
    """INT4 needs only 8 clocks between STEPs (two 4-clock beats). Same operands, 6 fast STEPs."""
    await setup(dut)
    await command(dut, CLEAR, INT4)
    a0, a1, w0, w1 = 7, -8, -128, 127
    for cmd, v in ((LOAD_A0, a0), (LOAD_A1, a1), (LOAD_W0, w0), (LOAD_W1, w1)):
        await command(dut, cmd, v)
    dut.uio_in.value = STEP
    await ClockCycles(dut.clk, 2)
    for _ in range(6):                      # GO high 4 clocks, low 4 clocks -> one STEP per 8 clocks
        dut.uio_in.value = STEP | GO
        await ClockCycles(dut.clk, 4)
        dut.uio_in.value = STEP
        await ClockCycles(dut.clk, 4)
    await ClockCycles(dut.clk, 40)
    got = await read_all(dut)
    exp = [[6 * a0 * w0, 6 * a0 * w1], [6 * a1 * w0, 6 * a1 * w1]]
    assert got == exp, f"expected {exp}, got {got}"


@cocotb.test()
async def reset_returns_to_int8(dut):
    """INT4 set, then reset: with no CLEAR afterwards the chip must be plain INT8 again."""
    await setup(dut)
    await command(dut, CLEAR, INT4)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)
    for cmd, v in ((LOAD_A0, 100), (LOAD_A1, -90), (LOAD_W0, 3), (LOAD_W1, -2)):
        await command(dut, cmd, v)
    await command(dut, STEP)
    await ClockCycles(dut.clk, 40)
    got = await read_all(dut)
    assert got == [[300, -200], [-270, 180]], f"got {got}"
