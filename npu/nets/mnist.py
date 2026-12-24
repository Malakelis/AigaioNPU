# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""MNIST on the NPU: train, quantize, and classify the whole test set with the golden model.

    python mnist.py <folder with the four .gz files> [output folder]

The golden model gives the same bits as the Verilog (test/), so its accuracy is the chip's.
Writes weights_<format>.npz for test/test_network.py and results.json.
"""

import json
import os
import pathlib
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy

import numpy as np

import cnn
import data

EPOCHS, RATE, FINE_TUNE = 40, 5e-3, 2     # chosen on held-out training images


def classify(job):
    """Golden model on some images -> their classes and the clocks per image"""
    net, x_cal, images = job
    chip = cnn.compile_net(net, net.fmt, x_cal)
    out = [chip.classify(image) for image in images]
    clocks = {r.cycles for _, r in out}
    assert len(clocks) == 1 and not any(r.overflow or r.too_big for _, r in out)
    return [int(c) for c, _ in out], clocks.pop(), out[0][1].macs


def main():
    folder = pathlib.Path(sys.argv[1])
    out = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else "mnist_out")
    out.mkdir(parents=True, exist_ok=True)
    (x, y), (xt, yt) = data.mnist(folder)
    x, xt = data.pad32(x), data.pad32(xt)

    def percent(classes):
        return 100 * float((np.asarray(classes) == yt[:len(classes)]).mean())

    start = time.time()
    net = cnn.new_net(0)
    cnn.train(net, x, y, EPOCHS, RATE, 0, batch=50)
    np.savez(out / "weights_float.npz", *net.w, *net.b)
    exps = cnn.calibrate(net, x[:1000])
    scores = np.concatenate([net.forward(xt[i:i + 500].astype(np.float32) / 256)[0] for i in range(0, len(xt), 500)])
    results = {"float": {"accuracy": percent(scores.argmax(1))}}
    print("float", results["float"], flush=True)

    workers = max(1, (os.cpu_count() or 2) // 2)
    with ProcessPoolExecutor(workers) as pool:
        for fmt in cnn.FORMATS:
            q = deepcopy(net)
            q.fmt, q.act_exp = fmt, exps
            cnn.train(q, x, y, FINE_TUNE, 5e-4, 1)
            np.savez(out / f"weights_{fmt}.npz", *q.w, *q.b)
            parts = list(pool.map(classify, [(q, x[:200], part) for part in np.array_split(xt, 4 * workers)]))
            classes = sum((p[0] for p in parts), [])
            assert len(classes) == len(xt)
            _, clocks, macs = parts[0]
            results[fmt] = {"accuracy": percent(classes), "clocks": clocks, "multiplications": macs}
            print(fmt, results[fmt], f"{time.time() - start:.0f} s", flush=True)
            (out / "results.json").write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main()
