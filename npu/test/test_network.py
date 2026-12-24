# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""The convolutional network of nets/ on the Verilog, compared with the golden model.

    make NET=weights.npz        without NET the weights are random
"""

import os

import cocotb
import numpy as np

import cnn
import data
import golden
from test_npu import Host, compare, done, dump, load, reset

IMAGES = int(os.environ.get("IMAGES", "1"))


@cocotb.test()
@cocotb.parametrize(fmt=["INT8", "MXINT8", "INT4", "MXFP4"])
async def network(dut, fmt):
    net = cnn.new_net(0)
    images, labels = data.drawn_digits(100, 3)
    images = data.pad32(images)
    if os.environ.get("NET"):
        with np.load(os.environ["NET"]) as f:
            values = [f[name] for name in f.files]
        net.w, net.b = values[:4], values[4:8]
    net.fmt, net.act_exp = fmt, cnn.calibrate(net, images)
    chip = cnn.compile_net(net, fmt, images)

    await reset(dut)
    host = Host(dut)
    for i in range(IMAGES):
        mem = chip.load(images[i])
        load(dut, mem)
        want = golden.run(mem, chip.program.entry)
        await host.run(chip.program.entry)
        await done(dut)
        got = dump(dut)
        compare(got, mem, f"{fmt} image {i}")
        status = await host.status()
        assert status == {"busy": 0, "clash": 0, "too_big": 0, "cycles": want.cycles}
        dut._log.info(f"{fmt}: a {labels[i]} read as {chip.read(got).argmax()} in {want.cycles} clocks, "
                      f"{want.macs / want.cycles:.1f} multiplications per clock")
