# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""One word of the language model of nets/stories.py on the Verilog, for 8 stories.

    make COCOTB_TEST_MODULES=test_stories MODEL=/full/path/stories260K.bin

Without MODEL the weights are random. WORD=n picks the n-th word, so that attention has
something to look at. Every program the model needs for that word must leave the same memory
and take the same time as in the golden model.
"""

import os

import cocotb
import numpy as np

import golden
import stories
from test_npu import Host, compare, done, dump, load, reset

WORD = int(os.environ.get("WORD", "3"))


@cocotb.test()
@cocotb.parametrize(fmt=["MXINT8", "MXFP4"])
async def one_word(dut, fmt):
    model, programs = stories.Model(os.environ.get("MODEL")), []

    def record(mem, entry):
        before = mem.copy()
        result = golden.run(mem, entry)
        programs.append((before, mem.copy(), result))
        return result

    npu = stories.OnNPU(model, fmt, record)
    writer, words = stories.Writer(model, npu), np.ones(stories.LANES, int)
    rng = np.random.default_rng(5)
    for _ in range(WORD):
        programs.clear()
        scores = writer.step(words)
        words = np.array([rng.choice(model.vocab, p=stories._softmax(s)) for s in scores])

    await reset(dut)
    host, clocks = Host(dut), 0
    for i, (before, after, want) in enumerate(programs):
        load(dut, before)
        await host.run(stories.PROGRAM)
        await done(dut)
        compare(dump(dut), after, f"{fmt} program {i}")
        status = await host.status()
        assert status == {"busy": 0, "clash": 0, "too_big": 0, "cycles": want.cycles}
        clocks += want.cycles
    dut._log.info(f"{fmt}: {len(programs)} programs, {clocks} clocks for one word of 8 stories, all bits match")
