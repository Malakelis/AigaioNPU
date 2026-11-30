# Unit tests for aigaio_pe_mx: bit-serial MXINT8 multiply-accumulate
# Same beat structure as test/pe_bs, plus the two 2-bit block-exponent offsets.
# Each product is shifted left by (a_sh + w_sh) before it is accumulated.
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
    dut.valid_in.value = 0
    dut.a_in.value = 0
    dut.w_in.value = 0
    dut.a_sh_in.value = 0
    dut.w_sh_in.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def beat(dut, a=0, w=0, a_sh=0, w_sh=0, valid=0, clear=0, nbits=8):
    """Hold one pair (and its offsets) on the inputs for one beat (8 clocks, or 4 in INT4)."""
    dut.a_in.value = a & 0xFF
    dut.w_in.value = w & 0xFF
    dut.a_sh_in.value = a_sh
    dut.w_sh_in.value = w_sh
    dut.valid_in.value = valid
    dut.acc_clr.value = clear
    for i in range(nbits):
        dut.bit_idx.value = i
        dut.last_bit.value = int(i == nbits - 1)   # sign bit: 7 in INT8, 3 in INT4
        await FallingEdge(dut.clk)
    dut.acc_clr.value = 0


async def run_dot(dut, a_list, w_list, a_sh=None, w_sh=None, nbits=8):
    n = len(a_list)
    a_sh = a_sh or [0] * n
    w_sh = w_sh or [0] * n
    await beat(dut, clear=1, nbits=nbits)
    for a, w, sa, sw in zip(a_list, w_list, a_sh, w_sh):
        await beat(dut, a, w, sa, sw, valid=1, nbits=nbits)
    await beat(dut, nbits=nbits)
    await beat(dut, nbits=nbits)
    return to_signed(int(dut.acc.value), ACC_W)


def expected(a_list, w_list, a_sh, w_sh):
    return sum((a * w) << (sa + sw) for a, w, sa, sw in zip(a_list, w_list, a_sh, w_sh))


@cocotb.test()
async def int8_mode_matches_bs(dut):
    """Offsets 0: every sign combination gives the plain INT8 product."""
    await setup(dut)
    vals = [0, 1, -1, 7, -8, 100, -100, 127, -128]
    for a in vals:
        for w in vals:
            got = await run_dot(dut, [a], [w])
            assert got == a * w, f"{a}*{w}: expected {a*w}, got {got}"


@cocotb.test()
async def every_offset_pair(dut):
    """All 16 (a_sh, w_sh) combinations with sign extremes."""
    await setup(dut)
    for a, w in [(1, 1), (-128, 127), (127, -128), (-128, -128), (-1, 3)]:
        for sa in range(4):
            for sw in range(4):
                got = await run_dot(dut, [a], [w], [sa], [sw])
                exp = (a * w) << (sa + sw)
                assert got == exp, f"{a}*{w} sh=({sa},{sw}): expected {exp}, got {got}"


@cocotb.test()
async def offsets_change_per_step(dut):
    """Offsets may differ every step (block boundaries); each product uses its own."""
    await setup(dut)
    a = [3, -5, 7, -2]
    w = [4, 6, -1, -9]
    sa = [0, 1, 2, 3]
    sw = [3, 0, 1, 2]
    got = await run_dot(dut, a, w, sa, sw)
    assert got == expected(a, w, sa, sw), f"expected {expected(a, w, sa, sw)}, got {got}"


@cocotb.test()
async def worst_case_max_offsets(dut):
    """32 x (-128 * -128) << 6 = 2^25, fits the 28-bit accumulator."""
    await setup(dut)
    got = await run_dot(dut, [-128] * 32, [-128] * 32, [3] * 32, [3] * 32)
    assert got == 1 << 25, f"expected {1 << 25}, got {got}"


@cocotb.test()
async def random_mx_dots(dut):
    """Two 32-element MX blocks, random values and per-block offsets."""
    await setup(dut)
    rng = random.Random(2027)
    for _ in range(20):
        a = [rng.randint(-127, 127) for _ in range(64)]
        w = [rng.randint(-127, 127) for _ in range(64)]
        blk_a = [rng.randint(0, 3), rng.randint(0, 3)]
        blk_w = [rng.randint(0, 3), rng.randint(0, 3)]
        sa = [blk_a[k // 32] for k in range(64)]
        sw = [blk_w[k // 32] for k in range(64)]
        got = await run_dot(dut, a, w, sa, sw)
        exp = expected(a, w, sa, sw)
        assert got == exp, f"expected {exp}, got {got}"


# ---------------------------------------------------------------- INT4 activations
# In INT4 mode a beat is 4 clocks and bit 3 of a is the sign bit. Only the low 4 bits of a are used.

def int4(a):
    return to_signed(a & 0xF, 4)


@cocotb.test()
async def int4_every_activation(dut):
    """INT4: every activation -8..7 against weight extremes and a few random weights."""
    await setup(dut)
    rng = random.Random(2026)
    for w in [-128, -1, 0, 1, 127] + [rng.randint(-128, 127) for _ in range(5)]:
        for a in range(-8, 8):
            got = await run_dot(dut, [a], [w], nbits=4)
            assert got == a * w, f"INT4 {a}*{w}: expected {a * w}, got {got}"


@cocotb.test()
async def int4_ignores_upper_bits(dut):
    """INT4: only a[3:0] counts (0xA7 -> 7, 0x5C -> -4), whatever sits in a[7:4]."""
    await setup(dut)
    for raw in [0xA7, 0x5C, 0xF8, 0x08, 0x7F, 0x80]:
        got = await run_dot(dut, [raw], [3], nbits=4)
        assert got == int4(raw) * 3, f"a=0x{raw:02X}: expected {int4(raw) * 3}, got {got}"


@cocotb.test()
async def int4_with_mx_offsets(dut):
    """INT4 activations still use the MX offsets: shift = bit + a_sh + w_sh."""
    await setup(dut)
    rng = random.Random(7)
    for _ in range(4):
        n = 32
        a = [rng.randint(-8, 7) for _ in range(n)]
        w = [rng.randint(-128, 127) for _ in range(n)]
        sa = [rng.randint(0, 3) for _ in range(n)]
        sw = [rng.randint(0, 3) for _ in range(n)]
        got = await run_dot(dut, a, w, sa, sw, nbits=4)
        exp = expected(a, w, sa, sw)
        assert got == exp, f"expected {exp}, got {got}"
