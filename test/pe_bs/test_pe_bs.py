# Unit tests for aigaio_pe_bs: bit-serial signed INT8 multiply-accumulate
# One (a, w) pair is held for a "beat" of 8 clocks while bit_idx counts 0..7.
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
    dut.valid_in.value = 0
    dut.a_in.value = 0
    dut.w_in.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def beat(dut, a=0, w=0, valid=0, clear=0):
    """Hold one pair on the inputs for 8 clocks (bit_idx 0..7)."""
    dut.a_in.value = a & 0xFF
    dut.w_in.value = w & 0xFF
    dut.valid_in.value = valid
    dut.acc_clr.value = clear
    for i in range(8):
        dut.bit_idx.value = i
        await FallingEdge(dut.clk)
    dut.acc_clr.value = 0


async def run_dot(dut, a_list, w_list):
    await beat(dut, clear=1)                 # clear
    for a, w in zip(a_list, w_list):
        await beat(dut, a, w, valid=1)       # captured at the end of this beat
    await beat(dut)                          # last pair gets computed here
    await beat(dut)                          # drain
    return to_signed(int(dut.acc.value), 21)


@cocotb.test()
async def single_products(dut):
    """Every sign combination, including -128 and 127."""
    await setup(dut)
    vals = [0, 1, -1, 7, -8, 100, -100, 127, -128]
    for a in vals:
        for w in vals:
            got = await run_dot(dut, [a], [w])
            assert got == a * w, f"{a}*{w}: expected {a*w}, got {got}"


@cocotb.test()
async def worst_case_32(dut):
    """32 x (-128 * -128) = 524288."""
    await setup(dut)
    got = await run_dot(dut, [-128] * 32, [-128] * 32)
    assert got == 524288, f"expected 524288, got {got}"


@cocotb.test()
async def random_dots(dut):
    """30 random 32-long dot products checked against Python."""
    await setup(dut)
    rng = random.Random(2026)
    for _ in range(30):
        a = [rng.randint(-128, 127) for _ in range(32)]
        w = [rng.randint(-128, 127) for _ in range(32)]
        got = await run_dot(dut, a, w)
        exp = sum(x * y for x, y in zip(a, w))
        assert got == exp, f"expected {exp}, got {got}"
