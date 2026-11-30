# Unit tests for aigaio_pe: simple signed INT8 multiply-accumulate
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
    dut.valid_in.value = 0
    dut.a_in.value = 0
    dut.w_in.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def run_dot(dut, a_list, w_list):
    """Clear, feed one (a, w) pair per clock, return the total."""
    dut.acc_clr.value = 1
    dut.valid_in.value = 0
    await FallingEdge(dut.clk)
    dut.acc_clr.value = 0
    for a, w in zip(a_list, w_list):
        dut.a_in.value = a & 0xFF
        dut.w_in.value = w & 0xFF
        dut.valid_in.value = 1
        await FallingEdge(dut.clk)
    dut.valid_in.value = 0
    await FallingEdge(dut.clk)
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
    """32 x (-128 * -128) = 524288: the biggest possible sum."""
    await setup(dut)
    got = await run_dot(dut, [-128] * 32, [-128] * 32)
    assert got == 524288, f"expected 524288, got {got}"


@cocotb.test()
async def random_dots(dut):
    """50 random 32-long dot products checked against Python."""
    await setup(dut)
    rng = random.Random(2026)
    for _ in range(50):
        a = [rng.randint(-128, 127) for _ in range(32)]
        w = [rng.randint(-128, 127) for _ in range(32)]
        got = await run_dot(dut, a, w)
        exp = sum(x * y for x, y in zip(a, w))
        assert got == exp, f"expected {exp}, got {got}"


@cocotb.test()
async def passes_to_neighbors(dut):
    """One clock later, a_out/w_out show what came in."""
    await setup(dut)
    dut.a_in.value = 0x5A
    dut.w_in.value = 0xC3
    dut.valid_in.value = 1
    await FallingEdge(dut.clk)
    assert int(dut.a_out.value) == 0x5A
    assert int(dut.w_out.value) == 0xC3
    assert int(dut.valid_out.value) == 1
