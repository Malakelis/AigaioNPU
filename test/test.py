# Top-level tests for AigaioNPU: everything goes through the real Tiny Tapeout pins,
# the same way the demo board will drive the chip.
# SPDX-License-Identifier: Apache-2.0
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

LOAD_A0, LOAD_A1, LOAD_W0, LOAD_W1, STEP, CLEAR, SELECT = range(7)
GO = 0x08  # uio_in[3]


def to_signed(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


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
    """Put data + command on the pins, press GO, release GO (like the demo board)."""
    dut.ui_in.value = data & 0xFF
    dut.uio_in.value = cmd
    await ClockCycles(dut.clk, 2)
    dut.uio_in.value = cmd | GO       # GO 0 -> 1: command runs once
    await ClockCycles(dut.clk, 4)
    dut.uio_in.value = cmd            # GO back to 0
    await ClockCycles(dut.clk, 4)


async def read_pe(dut, pe):
    """Read one PE's result as 4 bytes through uo_out (28-bit accumulator, sign-extended to 32)."""
    value = 0
    for byte in range(4):
        await command(dut, SELECT, (byte << 2) | pe)
        value |= int(dut.uo_out.value) << (8 * byte)
    return to_signed(value, 32)


async def matmul(dut, A, W):
    """C = A (2xK) x W (Kx2), entirely through the pins."""
    await command(dut, CLEAR)
    for k in range(len(A[0])):
        await command(dut, LOAD_A0, A[0][k])
        await command(dut, LOAD_A1, A[1][k])
        await command(dut, LOAD_W0, W[k][0])
        await command(dut, LOAD_W1, W[k][1])
        await command(dut, STEP)
    await ClockCycles(dut.clk, 40)   # let the last wave finish (bit-serial needs a few beats)
    return [[await read_pe(dut, 0), await read_pe(dut, 1)],
            [await read_pe(dut, 2), await read_pe(dut, 3)]]


def expected_result(A, W):
    K = len(A[0])
    return [[sum(A[i][k] * W[k][j] for k in range(K)) for j in range(2)] for i in range(2)]


@cocotb.test()
async def simple_2x2(dut):
    """[[1,2],[3,4]] x [[5,6],[7,8]] = [[19,22],[43,50]]"""
    await setup(dut)
    got = await matmul(dut, [[1, 2], [3, 4]], [[5, 6], [7, 8]])
    assert got == [[19, 22], [43, 50]], f"got {got}"


@cocotb.test()
async def negative_numbers(dut):
    """Results below zero must come back correctly through the 4 output bytes."""
    await setup(dut)
    A = [[-128, 127], [-1, 5]]
    W = [[127, -128], [-7, 3]]
    got = await matmul(dut, A, W)
    assert got == expected_result(A, W), f"expected {expected_result(A, W)}, got {got}"


@cocotb.test()
async def worst_case_block_of_32(dut):
    """All -128 for 32 steps: every PE = 524288."""
    await setup(dut)
    A = [[-128] * 32, [-128] * 32]
    W = [[-128, -128] for _ in range(32)]
    got = await matmul(dut, A, W)
    assert got == [[524288] * 2] * 2, f"got {got}"


@cocotb.test()
async def random_matmuls(dut):
    """Random 2x8 by 8x2 multiplies through the pins."""
    await setup(dut)
    rng = random.Random(7)
    for _ in range(10):
        A = [[rng.randint(-128, 127) for _ in range(8)] for _ in range(2)]
        W = [[rng.randint(-128, 127) for _ in range(2)] for _ in range(8)]
        got = await matmul(dut, A, W)
        assert got == expected_result(A, W), f"expected {expected_result(A, W)}, got {got}"


@cocotb.test()
async def clear_between_jobs(dut):
    """Second multiply must not contain leftovers from the first."""
    await setup(dut)
    await matmul(dut, [[9, 9], [9, 9]], [[9, 9], [9, 9]])
    got = await matmul(dut, [[1, 2], [3, 4]], [[5, 6], [7, 8]])
    assert got == [[19, 22], [43, 50]], f"got {got}"


@cocotb.test()
async def go_held_runs_once(dut):
    """Holding GO high for a long time must run STEP only once."""
    await setup(dut)
    await command(dut, CLEAR)
    for cmd, val in ((LOAD_A0, 3), (LOAD_A1, 0), (LOAD_W0, 5), (LOAD_W1, 0)):
        await command(dut, cmd, val)
    dut.uio_in.value = STEP | GO
    await ClockCycles(dut.clk, 200)          # hold GO for 200 clocks
    dut.uio_in.value = STEP
    await ClockCycles(dut.clk, 4)
    assert await read_pe(dut, 0) == 15, "STEP ran more than once"
