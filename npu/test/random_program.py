# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""Random programs for the RTL-against-golden test. Shapes, strides, padding, types, block
scales, addresses and data are all random, within the rules of docs/program.md."""

import random

import numpy as np

import formats as F
from layer import Layer

MAX_CLOCKS = 1500


def _blocks(n, size):
    return -(-n // size)


def random_layer(rng, mem, banks, last):
    """One layer that uses the given banks: (first bank, number of banks) for a, w and o."""
    while True:
        a_type = rng.choice([F.INT8, F.INT8, F.UINT8, F.UINT8, F.INT4, F.UINT4, F.FP4, F.FP4])
        mode4 = F.is4(a_type)
        w_type = rng.choice([F.INT4, F.UINT4, F.FP4, F.FP4] if mode4 else [F.INT8, F.INT8, F.INT4, F.FP4])
        o_type = rng.choice([F.INT8, F.UINT8, F.RAW, F.INT4, F.UINT4, F.FP4])
        a_mx, w_mx = rng.choice([(0, 0), (0, 1), (1, 0), (1, 1)])
        wide = F.is4(w_type) and not mode4
        beats = 16 if mode4 else 32
        n_c = rng.choice([1, 2, 3, 8, 15, 16, 17, 31, 32, 33, 64, 65, rng.randint(1, 80)])
        n_kx, n_ky, n_x, n_y = (rng.randint(1, 3) for _ in range(4))
        n_grp, drains = rng.randint(1, 3), rng.choice([1, 1, 2, 4])
        clocks = n_y * n_x * n_grp * (n_kx * n_ky * (n_c + _blocks(n_c, beats)) + 8 * drains)
        if clocks <= MAX_CLOCKS:
            break

    strip, height = rng.randint(1, 4), rng.randint(1, 4)
    sx, sy = rng.randint(1, 3), rng.randint(1, 3)
    x_first = rng.randint(-8 * strip, 8 * strip - 1 - (n_x - 1) * sx - (n_kx - 1)) if rng.random() < 0.3 else -rng.randint(0, 2)
    if x_first + (n_x - 1) * sx + n_kx - 1 >= 8 * strip:
        x_first = 0
    y_first = -rng.randint(0, 3)

    # Activations
    words = n_c + a_mx * _blocks(n_c, beats)
    per_group = rng.random() < 0.3                      # each group has its own channels
    a_grp = words if per_group else 0
    a_pix = words * (n_grp if per_group else 1) + rng.choice([0, 0, 1])
    a_row = strip * a_pix + rng.choice([0, 0, 3])
    size, room = height * a_row, banks["a"][1] * 1024
    if size > room:
        return None
    a0 = banks["a"][0] * 1024 + rng.randint(0, room - size)

    # Weights
    n_pix = n_kx * n_ky
    w_keep = int(rng.random() < 0.2)
    w_words = _blocks(n_c, 2) if wide else n_c
    w_block = 16 if wide or mode4 else 32
    w_pix = w_words + w_mx * _blocks(w_words, w_block)
    w_group = w_pix * (1 if w_keep else n_pix) + 8 * drains
    size, room = n_grp * w_group, banks["w"][1] * 1024
    if size > room:
        return None
    w0 = banks["w"][0] * 1024 + rng.randint(0, room - size)

    # Outputs
    size, room = n_y * n_x * n_grp * 8 * drains // (2 if F.is4(o_type) else 1), banks["o"][1] * 1024
    if size > room:
        return None
    o0 = banks["o"][0] * 1024 + rng.randint(0, room - size)

    a_ref, w_ref = rng.randint(3, 247), rng.randint(3, 247)
    layer = Layer(
        a_type=a_type, w_type=w_type, o_type=o_type, a_mx=a_mx, w_mx=w_mx, a_ref=a_ref, w_ref=w_ref,
        a_base=a0 + y_first * a_row, w_base=w0, o_base=o0,
        a_pix=a_pix, a_row=a_row, a_rows=sy * a_row, a_grp=a_grp,
        n_y=n_y, n_x=n_x, n_grp=n_grp, n_ky=n_ky, n_kx=n_kx, n_c=n_c, drains=drains,
        strip=strip, height=height, sx=sx, sy=sy, y_first=y_first,
        x_col=x_first % strip, x_lane=x_first // strip, x_off=x_first % strip * a_pix,
        w_keep=w_keep, last=last)

    # Block scales near the reference: a few below it, none more than 7 above
    def scales(ref):
        return sum(rng.randint(ref - 2, ref + 7) << (8 * i) for i in range(8))

    if a_mx:
        for r in range(height):
            for col in range(strip):
                for g in range(n_grp if per_group else 1):
                    for b in range(_blocks(n_c, beats)):
                        mem[(a0 + r * a_row + col * a_pix + g * a_grp + b * (beats + 1)) % 4096] = scales(a_ref)
    if w_mx:
        for g in range(n_grp):
            for p in range(1 if w_keep else n_pix):
                for b in range(_blocks(w_words, w_block)):
                    mem[(w0 + g * w_group + p * w_pix + b * (w_block + 1)) % 4096] = scales(w_ref)

    # Parameters: shifts that leave most outputs inside the output range
    size = 14 + 0.5 * np.log2(n_c * n_pix) + 3 * (a_mx + w_mx) - (3 if mode4 or wide else 0)
    for g in range(n_grp):
        for p in range(8 * drains):
            shift = min(31, max(0, round(size - (3 if F.is4(o_type) else 7) + rng.uniform(-3, 2))))
            if rng.random() < 0.05:
                shift = rng.randint(0, 31)
            bias = rng.randint(-(1 << 27), (1 << 27) - 1) >> rng.randint(0, 27)
            junk = rng.getrandbits(27), rng.getrandbits(4)      # unused bits must not matter
            mem[(w0 + (g + 1) * w_group - 8 * drains + p) % 4096] = \
                junk[0] << 37 | shift << 32 | junk[1] << 28 | bias % (1 << 28)
    return layer, (o0, size)


def random_program(seed):
    """-> memory image, address of the program, its layers"""
    rng = random.Random(seed)
    mem = np.random.default_rng(seed).integers(0, 2**64, 4096, dtype=np.uint64)
    if rng.random() < 0.3:                              # many zero bytes, like after a ReLU
        keep = np.random.default_rng(seed + 1).integers(0, 2, (4096, 8), dtype=np.uint8) * 255
        mem &= keep.view(np.uint64).ravel()

    # Banks: three streams, one or two banks each. The program itself sits in a bank that is
    # never written.
    order = rng.sample(range(4), 4)
    double = rng.choice("awo-")
    if double != "-":                                   # this one also gets the bank after it
        first = order[0]
        others = [b for b in range(4) if b not in (first, (first + 1) % 4)]
        rng.shuffle(others)
        banks = {double: (first, 2)}
        banks.update({s: (b, 1) for s, b in zip([s for s in "awo" if s != double], others)})
    else:
        banks = {s: (b, 1) for s, b in zip("awo", order)}
    o_banks = {(banks["o"][0] + i) % 4 for i in range(banks["o"][1])}

    n = rng.randint(1, 3)
    layers = []
    while len(layers) < n:
        made = random_layer(rng, mem, banks, last=int(len(layers) == n - 1))
        if made:
            layers.append(made[0])
    bank = rng.choice([b for b in range(4) if b not in o_banks])
    addr = bank * 1024 + rng.randint(0, 1024 - 4 * n)
    mem[addr:addr + 4 * n] = np.array([w for layer in layers for w in layer.pack()], dtype=np.uint64)
    return mem, addr, layers
