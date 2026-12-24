# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""The whole chip through its pads: the host's clock and the core clock are unrelated.

Uses nothing but the pads, so it also runs on the netlist that comes out of the layout.
"""

import os
import random

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

import golden
from random_program import random_program
from test_npu import Host, compare

PROGRAMS = int(os.environ.get("PROGRAMS", "2"))
CORE_NS = float(os.environ.get("CORE_NS", "10"))


@cocotb.test()
@cocotb.parametrize(io_ns=[7.3, 10.0, 26.1])
async def programs_through_the_pads(dut, io_ns):
    rng = random.Random(io_ns)
    dut.rst_n_PAD.value = 0
    dut.in_valid_PAD.value = 0
    dut.in_data_PAD.value = 0
    dut.out_ready_PAD.value = 0
    core = cocotb.start_soon(Clock(dut.clk_PAD, round(CORE_NS * 1000), unit="ps").start())
    await Timer(rng.randint(1, 5000), "ps")
    io = cocotb.start_soon(Clock(dut.io_clk_PAD, round(io_ns * 1000 / 2) * 2, unit="ps").start())
    await Timer(rng.randint(100000, 105000), "ps")
    dut.rst_n_PAD.value = 1
    for _ in range(5):
        await FallingEdge(dut.io_clk_PAD)

    host = Host(dut, stall=0.1, seed=1, clk="io_clk", pads="_PAD")
    for seed in range(7000, 7000 + PROGRAMS):
        mem, addr, layers = random_program(seed)
        await host.write(0, mem)
        await host.run(addr)
        status = await host.status()
        got = await host.read(0, 4096)
        want = golden.run(mem, addr)
        compare(got, mem, f"seed {seed} {layers}")
        assert status == {"busy": 0, "clash": 0, "too_big": int(want.too_big), "cycles": want.cycles}
    core.cancel()
    io.cancel()
