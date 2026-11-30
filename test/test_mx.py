# Top-level MXINT8 tests for AigaioNPU, through the real Tiny Tapeout pins.
# SPDX-License-Identifier: Apache-2.0
import math
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

from mxint8 import (BLOCK, acc_to_float, chip_expected_acc, decode_vector, prepare_matmul,
                    sh_byte, to_mx_vector)

LOAD_A0, LOAD_A1, LOAD_W0, LOAD_W1, STEP, CLEAR, SELECT, LOAD_SH = range(8)
GO = 0x08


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


async def mx_matmul(dut, rows, cols):
    """rows/cols from mxint8.prepare_matmul. Sends LOAD_SH only when an offset changes."""
    K = len(rows[0][1])
    await command(dut, CLEAR)
    last_sh = None
    for k in range(K):
        sh = sh_byte(rows[0][2][k], rows[1][2][k], cols[0][2][k], cols[1][2][k])
        if sh != last_sh:
            await command(dut, LOAD_SH, sh)
            last_sh = sh
        await command(dut, LOAD_A0, rows[0][1][k])
        await command(dut, LOAD_A1, rows[1][1][k])
        await command(dut, LOAD_W0, cols[0][1][k])
        await command(dut, LOAD_W1, cols[1][1][k])
        await command(dut, STEP)
    await ClockCycles(dut.clk, 40)
    return [[await read_pe32(dut, 0), await read_pe32(dut, 1)],
            [await read_pe32(dut, 2), await read_pe32(dut, 3)]]


@cocotb.test()
async def mx_bit_exact_random(dut):
    """Random float matrices -> MXINT8 -> chip. Chip must match the integer model exactly."""
    await setup(dut)
    rng = random.Random(2026)
    for _ in range(3):
        K = 2 * BLOCK
        scale = [rng.choice([0.05, 0.5, 1.0, 4.0]) for _ in range(4)]
        A = [[rng.gauss(0, 1) * scale[k // BLOCK] for k in range(K)] for _ in range(2)]
        W = [[rng.gauss(0, 0.3) * scale[2 + k // BLOCK] for _ in range(2)] for k in range(K)]
        rows, cols = prepare_matmul(A, W)
        got = await mx_matmul(dut, rows, cols)
        exp = chip_expected_acc(rows, cols)
        assert got == exp, f"expected {exp}, got {got}"

        # Check the recovered MXINT8 result against floating-point matmul.
        # The 1% error bound is normalized by the input vector norms.
        for i in range(2):
            for j in range(2):
                ref = sum(A[i][k] * W[k][j] for k in range(K))
                val = acc_to_float(got[i][j], rows[i][0], cols[j][0])
                norm = math.sqrt(sum(A[i][k] ** 2 for k in range(K)) *
                                 sum(W[k][j] ** 2 for k in range(K)))
                dut._log.info(f"C[{i}][{j}] float={ref:+.5f} mxint8={val:+.5f}")
                assert abs(val - ref) <= 0.01 * norm, \
                    f"C[{i}][{j}] recovered {val} too far from float {ref}"


@cocotb.test()
async def load_sh_is_staged_with_step(dut):
    """Changing LOAD_SH between STEPs must only affect the NEXT step."""
    await setup(dut)
    await command(dut, CLEAR)
    for cmd, v in ((LOAD_A0, 1), (LOAD_A1, 1), (LOAD_W0, 1), (LOAD_W1, 1)):
        await command(dut, cmd, v)
    await command(dut, LOAD_SH, sh_byte(0, 0, 0, 0))
    await command(dut, STEP)                       # +1 everywhere
    await ClockCycles(dut.clk, 20)                 # keep >= 16 clocks between STEPs
    await command(dut, LOAD_SH, sh_byte(1, 2, 0, 1))
    await command(dut, STEP)                       # PE(i,j) += 1 << (a_i + w_j)
    await ClockCycles(dut.clk, 40)
    got = [[await read_pe32(dut, 0), await read_pe32(dut, 1)],
           [await read_pe32(dut, 2), await read_pe32(dut, 3)]]
    assert got == [[1 + 2, 1 + 4], [1 + 4, 1 + 8]], f"got {got}"


@cocotb.test()
async def negative_32bit_readout(dut):
    """A 64-step sum below -2^23, so the 4th result byte (SELECT byte 3) really matters."""
    await setup(dut)
    await command(dut, CLEAR)
    await command(dut, LOAD_SH, sh_byte(3, 0, 3, 0))      # PE00 gets shift 6
    for _ in range(64):
        await command(dut, LOAD_A0, 127)
        await command(dut, LOAD_A1, 0)
        await command(dut, LOAD_W0, -128)
        await command(dut, LOAD_W1, 0)
        await command(dut, STEP)
    await ClockCycles(dut.clk, 40)
    got = await read_pe32(dut, 0)
    exp = 64 * ((127 * -128) << 6)                          # -66,584,576, below -2^23
    assert got == exp, f"expected {exp}, got {got}"


@cocotb.test()
async def reset_mid_job(dut):
    """Reset in the middle of a job: everything back to 0, offsets back to INT8 mode."""
    await setup(dut)
    await command(dut, CLEAR)
    await command(dut, LOAD_SH, sh_byte(3, 3, 3, 3))
    for cmd, v in ((LOAD_A0, 50), (LOAD_A1, -50), (LOAD_W0, 9), (LOAD_W1, -9)):
        await command(dut, cmd, v)
    await command(dut, STEP)
    await ClockCycles(dut.clk, 3)                           # wave still in flight
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)
    for pe in range(4):
        assert await read_pe32(dut, pe) == 0, f"PE{pe} not cleared by reset"
    # offsets must be 0 again: a plain INT8 job must be exact
    await command(dut, CLEAR)
    for cmd, v in ((LOAD_A0, 3), (LOAD_A1, 4), (LOAD_W0, 5), (LOAD_W1, 6)):
        await command(dut, cmd, v)
    await command(dut, STEP)
    await ClockCycles(dut.clk, 40)
    got = [[await read_pe32(dut, 0), await read_pe32(dut, 1)],
           [await read_pe32(dut, 2), await read_pe32(dut, 3)]]
    assert got == [[15, 18], [20, 24]], f"got {got}"


@cocotb.test()
async def block_by_block_matches_hardware_scaling(dut):
    """Demo: the same MXINT8 matmul two ways.
    (1) Hardware scaling: stream both 32-element blocks with LOAD_SH, read one accumulator.
    (2) Per-block (scale each block's integer psum): run each block alone with offsets 0, read its
        integer psum, scale it in Python by its own block exponents 2^(EA_b + EW_b - 12), sum.
    Both must give exactly the same real number."""
    await setup(dut)
    rng = random.Random(1234)
    K = 2 * BLOCK
    # block 0 small, block 1 large, so the two blocks really have different exponents
    A = [[rng.gauss(0, 1) * (0.25 if k < BLOCK else 2.0) for k in range(K)] for _ in range(2)]
    W = [[rng.gauss(0, 0.5) * (2.0 if k < BLOCK else 0.5) for _ in range(2)] for k in range(K)]
    rows, cols = prepare_matmul(A, W)

    # (1) hardware applies the block scales
    hw = await mx_matmul(dut, rows, cols)

    # (2) one block at a time, plain INT8 on the chip, scales applied in Python
    per_block = [[0.0, 0.0], [0.0, 0.0]]
    for b in range(K // BLOCK):
        lo, hi = b * BLOCK, (b + 1) * BLOCK
        await command(dut, CLEAR)
        await command(dut, LOAD_SH, 0)
        for k in range(lo, hi):
            await command(dut, LOAD_A0, rows[0][1][k])
            await command(dut, LOAD_A1, rows[1][1][k])
            await command(dut, LOAD_W0, cols[0][1][k])
            await command(dut, LOAD_W1, cols[1][1][k])
            await command(dut, STEP)
        await ClockCycles(dut.clk, 40)
        for i in range(2):
            for j in range(2):
                psum_int = await read_pe32(dut, 2 * i + j)
                ea = rows[i][0] + rows[i][2][lo]          # this block's exponent for row i
                ew = cols[j][0] + cols[j][2][lo]          # this block's exponent for column j
                part = psum_int * 2.0 ** (ea + ew - 12)
                per_block[i][j] += part
                dut._log.info(f"block {b} C[{i}][{j}]: psum_int={psum_int} "
                              f"scale=2^{ea + ew - 12} -> {part:+.5f}")

    for i in range(2):
        for j in range(2):
            hw_val = acc_to_float(hw[i][j], rows[i][0], cols[j][0])
            ref = sum(A[i][k] * W[k][j] for k in range(K))
            dut._log.info(f"C[{i}][{j}]: hardware={hw_val:+.5f} per-block={per_block[i][j]:+.5f} "
                          f"float={ref:+.5f}")
            assert hw_val == per_block[i][j], \
                f"C[{i}][{j}]: hardware {hw_val} != per-block {per_block[i][j]}"


@cocotb.test()
async def zero_block_does_not_erase_neighbor(dut):
    """Regression: an all-zero block next to a tiny block must not wipe the tiny block out.
    The decoded inputs are checked against the original floats (chip vs golden model alone
    can't catch this, because both would see the same erased mantissas), then the chip result
    is checked exactly: 32 * 2^-20 = 2^-15."""
    await setup(dut)
    row = [0.0] * BLOCK + [2.0 ** -20] * BLOCK
    ref, ints, offs = to_mx_vector(row)
    assert decode_vector(ref, ints, offs) == row, "quantizer erased the tiny block"

    A = [row, [0.0] * (2 * BLOCK)]
    W = [[1.0, 0.0] for _ in range(2 * BLOCK)]
    rows, cols = prepare_matmul(A, W)
    got = await mx_matmul(dut, rows, cols)
    assert got == chip_expected_acc(rows, cols), f"chip {got} != model"
    val = acc_to_float(got[0][0], rows[0][0], cols[0][0])
    assert val == 32 * 2.0 ** -20, f"expected 2^-15, got {val}"
