# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""Images of digits: drawn ones that need no download, and MNIST from its four files."""

import gzip
import pathlib

import numpy as np

# Strokes of each digit in a unit square, x to the right, y down
_ARC = np.linspace(0, 2 * np.pi, 13)


def _ring(cx, cy, rx, ry, a=0.0, b=1.0):
    t = _ARC[0] + (a + (b - a) * np.linspace(0, 1, 13)) * 2 * np.pi
    return np.stack([cx + rx * np.sin(t), cy - ry * np.cos(t)], 1)


STROKES = {
    0: [_ring(.5, .5, .28, .42)],
    1: [np.array([[.35, .25], [.55, .08], [.55, .92]])],
    2: [_ring(.5, .3, .26, .22, -.25, .33), np.array([[.7, .42], [.25, .9], [.78, .9]])],
    3: [_ring(.47, .28, .25, .2, -.2, .5), _ring(.47, .7, .28, .22, 0, .72)],
    4: [np.array([[.62, .92], [.62, .08], [.2, .65], [.82, .65]])],
    5: [np.array([[.75, .1], [.32, .1], [.28, .48]]), _ring(.48, .66, .27, .25, -.1, .7)],
    6: [np.array([[.65, .08], [.35, .4], [.25, .65]]), _ring(.5, .68, .25, .23)],
    7: [np.array([[.2, .1], [.8, .1], [.42, .92]])],
    8: [_ring(.5, .29, .22, .2), _ring(.5, .7, .27, .22)],
    9: [_ring(.5, .32, .25, .23), np.array([[.75, .35], [.68, .65], [.45, .93]])],
}


def drawn_digits(n, seed, size=28):
    """n drawn digits with random slant, size, position, thickness and noise. -> images, labels"""
    rng = np.random.default_rng(seed)
    labels = rng.integers(0, 10, n)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    out = np.zeros((n, size, size), np.uint8)
    for i, digit in enumerate(labels):
        turn, slant = rng.normal(0, .15), rng.normal(0, .2)
        scale = rng.uniform(15, 22, 2)
        m = np.array([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]]) @ np.array([[1, slant], [0, 1]]) * scale
        shift = size / 2 + rng.uniform(-3, 3, 2)
        width = rng.uniform(.8, 1.8)
        near = np.full((size, size), 1e9, np.float32)
        for stroke in STROKES[int(digit)]:
            p = (stroke - .5 + rng.normal(0, .025, stroke.shape)) @ m.T + shift
            for a, b in zip(p[:-1], p[1:]):                      # distance to each line piece
                d = b - a
                t = np.clip(((xx - a[0]) * d[0] + (yy - a[1]) * d[1]) / (d @ d + 1e-6), 0, 1)
                near = np.minimum(near, np.hypot(xx - a[0] - t * d[0], yy - a[1] - t * d[1]))
        ink = np.clip(1.5 + width - near, 0, 1) * rng.uniform(150, 255) + rng.normal(0, 12, near.shape)
        out[i] = np.clip(ink, 0, 255)
    return out, labels


def mnist(folder):
    """-> (training images, labels), (test images, labels) from the original .gz files"""
    def read(name):
        with gzip.open(pathlib.Path(folder) / f"{name}-ubyte.gz") as f:
            raw = f.read()
        dims = raw[3]
        shape = [int.from_bytes(raw[4 + 4 * i:8 + 4 * i], "big") for i in range(dims)]
        return np.frombuffer(raw, np.uint8, offset=4 + 4 * dims).reshape(shape)
    return ((read("train-images-idx3"), read("train-labels-idx1")),
            (read("t10k-images-idx3"), read("t10k-labels-idx1")))


def pad32(images):
    """28x28 images -> 32x32x1, so that the width is a multiple of 8 at every layer"""
    return np.pad(images, ((0, 0), (2, 2), (2, 2)))[..., None]
