# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""Tests of the whole NPU against the golden model.

    make                     run everything
    make SEEDS=2000          more random programs
    make FIRST_SEED=1234 SEEDS=1    one particular program
"""

import os
import random

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, with_timeout

import golden
from layer import Layer
from random_program import random_program

SEEDS = int(os.environ.get("SEEDS", "200"))
FIRST_SEED = int(os.environ.get("FIRST_SEED", "0"))
PATIENCE = 20000         # clocks without progress that count as a hang


class Host:
    """Talks to the byte port, like a microcontroller would. stall: how often it pauses."""

    def __init__(self, dut, stall=0.0, seed=0, clk="clk", pads=""):
        self.stall, self.rng = stall, random.Random(seed)
        self.clk = getattr(dut, clk + pads)
        for name in ("in_data", "in_valid", "in_ready", "out_data", "out_valid", "out_ready"):
            setattr(self, name, getattr(dut, name + pads))

    async def send(self, data):
        for b in data:
            while self.rng.random() < self.stall:
                self.in_valid.value = 0
                await FallingEdge(self.clk)
            self.in_valid.value = 1
            self.in_data.value = b
            for _ in range(PATIENCE):
                await ReadOnly()
                ready = int(self.in_ready.value)
                await FallingEdge(self.clk)
                if ready:
                    break
            else:
                raise TimeoutError("the chip does not take a byte")
        self.in_valid.value = 0

    async def receive(self, n):
        out, waited = bytearray(), 0
        while len(out) < n:
            waited += 1
            if waited > PATIENCE + 100 * n:
                raise TimeoutError(f"{len(out)} of {n} bytes came")
            ready = self.rng.random() >= self.stall
            self.out_ready.value = int(ready)
            await ReadOnly()
            if ready and int(self.out_valid.value):
                out.append(int(self.out_data.value))
            await FallingEdge(self.clk)
        self.out_ready.value = 0
        return bytes(out)

    async def write(self, addr, words):
        await self.send(b"\x01" + addr.to_bytes(2, "little") + len(words).to_bytes(2, "little")
                        + np.asarray(words, dtype="<u8").tobytes())

    async def read(self, addr, n):
        await self.send(b"\x02" + addr.to_bytes(2, "little") + n.to_bytes(2, "little"))
        return np.frombuffer(await self.receive(8 * n), dtype="<u8")

    async def run(self, addr):
        await self.send(b"\x03" + addr.to_bytes(2, "little"))

    async def status(self, wait=True):
        await self.send(b"\x04" if wait else b"\x05")
        s = await self.receive(8)
        assert s[1] == 0x88 and s[2] == s[3] == 0
        return {"busy": s[0] & 1, "clash": s[0] >> 1 & 1, "too_big": s[0] >> 2 & 1,
                "cycles": int.from_bytes(s[4:], "little")}


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst_n.value = 0
    dut.in_valid.value = 0
    dut.out_ready.value = 0
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await FallingEdge(dut.clk)


async def done(dut):
    """Wait for the end of the program that is about to start."""
    await with_timeout(RisingEdge(dut.busy), 100, "us")
    await with_timeout(FallingEdge(dut.busy), 1, "ms")
    await FallingEdge(dut.clk)


def load(dut, mem):
    for b in range(4):
        bank = getattr(dut.u_memory, f"u_bank{b}").mem
        for i, w in enumerate(mem[1024 * b:1024 * (b + 1)].tolist()):
            bank[i].value = w


def dump(dut):
    out = []
    for b in range(4):
        bank = getattr(dut.u_memory, f"u_bank{b}").mem
        out += [int(bank[i].value) for i in range(1024)]
    return np.array(out, dtype=np.uint64)


def compare(got, want, what):
    bad = np.flatnonzero(got != want)
    assert len(bad) == 0, (f"{what}: {len(bad)} words differ, first at {bad[0]}: "
                           f"got {int(got[bad[0]]):016x}, want {int(want[bad[0]]):016x}")


@cocotb.test()
async def random_programs(dut):
    """Every byte of memory, the run time and the flags must match the golden model."""
    await reset(dut)
    host, clocks, macs = Host(dut), 0, 0
    for seed in range(FIRST_SEED, FIRST_SEED + SEEDS):
        mem, addr, layers = random_program(seed)
        load(dut, mem)
        await host.run(addr)
        await done(dut)
        want = golden.run(mem, addr)
        compare(dump(dut), mem, f"seed {seed} {layers}")
        got = await host.status()
        assert got == {"busy": 0, "clash": 0, "too_big": int(want.too_big), "cycles": want.cycles}, f"seed {seed}: {got} {want}"
        clocks, macs = clocks + want.cycles, macs + want.macs
    dut._log.info(f"{SEEDS} random programs match: {clocks} clocks, {macs} multiplications")


@cocotb.test()
async def host_port(dut):
    """Load, run and read back through the byte port alone, with pauses on both sides, and
    keep writing and reading other banks' words while the program runs."""
    await reset(dut)
    for seed in range(5000, 5003):
        host = Host(dut, stall=0.3 * (seed % 3), seed=seed)
        rng = random.Random(seed)
        mem, addr, layers = random_program(seed)
        for part in range(0, 4096, 512):
            await host.write(part, mem[part:part + 512])
        await host.send(bytes([0x00, 0xFF, 0x06]))              # not commands
        want = mem.copy()
        result = golden.run(want, addr)

        # Words that the program never touches: found by changing them
        free = [a for a in rng.sample(range(4096), 40) if untouched(mem, addr, a, want)][:12]
        await host.run(addr)
        for a in free:
            value = rng.getrandbits(64)
            await host.write(a, [value])
            want[a] = value
            assert (await host.read(a, 1))[0] == value
        status = await host.status()
        assert (status["busy"], status["cycles"], status["clash"]) == (0, result.cycles, 0)
        got = np.concatenate([await host.read(part, 1024) for part in range(0, 4096, 1024)])
        compare(got, want, f"seed {seed}")


def untouched(mem, addr, a, after):
    other = mem.copy()
    other[a] ^= np.uint64(0xFFFFFFFFFFFFFFFF)
    golden.run(other, addr)
    other[a] = after[a]
    return after[a] == mem[a] and bool((other == after).all())


@cocotb.test()
async def queue_and_flags(dut):
    """A second RUN waits for the first program. Each start clears the flags."""
    await reset(dut)
    host = Host(dut)
    mem = np.zeros(4096, dtype=np.uint64)
    good = Layer(n_c=64, w_base=1024, o_base=2048, last=1)
    clash = Layer(n_c=64, w_base=100, o_base=2048, last=1)              # a and w in one bank
    too_big = Layer(n_c=64, w_mx=1, w_ref=50, w_base=1024, o_base=2048, last=1)
    mem[1024] = 60                                                      # 10 steps above 50
    for i, layer in enumerate((good, clash, too_big)):
        mem[3072 + 4 * i:3076 + 4 * i] = np.array(layer.pack(), dtype=np.uint64)
    load(dut, mem)

    assert not (await host.status(wait=False))["busy"]
    await host.run(3072)
    assert (await host.status(wait=False))["busy"]
    for addr, flags in ((3076, (1, 0)), (3080, (0, 1)), (3072, (0, 0))):
        await host.run(addr)
        s = await host.status()
        assert (s["clash"], s["too_big"], s["busy"]) == (*flags, 0), (addr, s)
    assert s["cycles"] == 64 + 8 + 15


@cocotb.test()
async def host_against_outputs(dut):
    """The host reads and writes at full speed, mostly in the bank that the outputs go to,
    while the array writes outputs in 8 of every 9 clocks."""
    await reset(dut)
    host, rng = Host(dut), random.Random(9)
    mem = np.random.default_rng(9).integers(0, 2**64, 4096, dtype=np.uint64)
    for i in range(6):                                                  # 100 passes each, 800 outputs
        layer = Layer(o_type=2, n_c=1, n_y=25, n_x=4, strip=4, height=25, a_pix=1, a_row=4, a_rows=4,
                      a_base=0, w_base=1024, o_base=2048 + 32 * i, last=int(i == 5))
        mem[3072 + 4 * i:3076 + 4 * i] = np.array(layer.pack(), dtype=np.uint64)
    load(dut, mem)
    want = mem.copy()
    result = golden.run(want, 3072)
    free = [*range(3008, 3072), *range(100, 116), *range(3200, 3216)]   # output, activation, spare bank
    busy_bank = [1100, 1101]                                            # weights: only free between layers

    await host.run(3072)
    checks = 0
    while int(dut.busy.value) or checks == 0:
        a = rng.choice(free if rng.random() < 0.98 else busy_bank)
        if rng.random() < 0.6:
            n = 2 if a + 1 in free + busy_bank else 1
            words = [rng.getrandbits(64) for _ in range(n)]
            await host.write(a, words)
            want[a:a + n] = np.array(words, dtype=np.uint64)
        else:
            assert (await host.read(a, 1))[0] == want[a], f"word {a}"
        checks += 1
    assert checks > 60
    assert await host.status() == {"busy": 0, "clash": 0, "too_big": 0, "cycles": result.cycles}
    compare(dump(dut), want, "after the run")


@cocotb.test()
async def tall_image(dut):
    """1024 rows, the most the row counter can hold, with padding above and below."""
    await reset(dut)
    host = Host(dut)
    mem = np.random.default_rng(10).integers(0, 2**64, 4096, dtype=np.uint64)
    top = Layer(o_type=2, n_c=1, n_ky=5, n_y=4, height=1024, a_pix=1, a_row=1, a_rows=1,
                y_first=-3, a_base=-3, w_base=1024, o_base=2048)
    bottom = Layer(o_type=2, n_c=1, n_ky=5, n_y=4, height=1024, a_pix=1, a_row=1, a_rows=1,
                   y_first=1018, a_base=1018, w_base=1024, o_base=2100, last=1)
    mem[3072:3080] = np.array(top.pack() + bottom.pack(), dtype=np.uint64)
    load(dut, mem)
    result = golden.run(mem, 3072)
    await host.run(3072)
    assert (await host.status())["cycles"] == result.cycles
    compare(dump(dut), mem, "tall image")
