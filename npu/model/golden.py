# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""Golden model: runs a program on a memory image, with plain integer arithmetic.

Written from the description in docs/program.md, not from the Verilog. Addresses come from
multiplications here and from running counters there, so the two can check each other.
"""

from dataclasses import dataclass

import numpy as np

import formats as F
from layer import Layer

WORDS = 4096
LANES = np.arange(8)


@dataclass
class Result:
    cycles: int = 0
    macs: int = 0           # element products, padding included
    too_big: bool = False   # a block scale was out of range
    overflow: bool = False  # a total did not fit in 28 bits (the software must prevent it)


def _wrap(v):
    """Keep what fits into a total, as the hardware does."""
    half = 1 << F.ACC_BITS - 1
    return (v + half) % (2 * half) - half


def _bytes(mem, addr):
    """Words -> the 8 bytes of each, lane 0 first."""
    w = mem[np.asarray(addr) % WORDS]
    return ((w[..., None] >> (8 * LANES).astype(np.uint64)) & np.uint64(255)).astype(np.int64)


def _scales(raw, ref, res):
    """Scale bytes -> multipliers: 0 below the reference, else 2**distance."""
    distance = raw - ref
    if (distance > 7).any():
        res.too_big = True
    return np.where(distance < 0, 0, 1 << (distance & 7))


def _finish(total, bias, shift, t):
    """total + bias, divided by 2**shift, rounded to an element code. All lanes of a column."""
    s = _wrap(total + bias)
    if t == F.FP4:                       # s / 2**shift is in quarters; nearest value, ties up
        x = s / 2.0**shift / 4
        grid = np.concatenate([F.FP4_VALUES[::-1], -F.FP4_VALUES[1:]])         # 6 ... 0 ... -6
        codes = np.concatenate([np.arange(8)[::-1], np.arange(1, 8) | 8])
        return codes[np.abs(x[:, None] - grid).argmin(1)]
    v = np.floor_divide(s, 2**shift)
    if t == F.RAW:
        return v & 255
    low, high = {F.INT8: (-128, 127), F.UINT8: (0, 255), F.INT4: (-8, 7), F.UINT4: (0, 15)}[t]
    return np.clip(v, low, high) & (15 if F.is4(t) else 255)


def run_layer(mem, L, res):
    block = 16 if L.mode4 else 32        # beats per MX block
    c = np.arange(L.n_c)
    ky, kx = [v.ravel() for v in np.meshgrid(np.arange(L.n_ky), np.arange(L.n_kx), indexing="ij")]
    n_pix = len(kx)

    # Word positions within one pixel's data
    a_data = c + (c // block + 1) * L.a_mx
    a_head = c // block * (block + 1)
    w_c = c // 2 if L.wide else c
    w_block = 16 if L.wide or L.mode4 else 32
    w_data = w_c + (w_c // w_block + 1) * L.w_mx
    w_head = w_c // w_block * (w_block + 1)
    w_pix = int(w_data[-1]) + 1          # weight words per pixel
    n_blocks = -(-L.n_c // block) if (L.a_mx or L.w_mx) else 0

    w_pass = w_pix * (1 if L.w_keep else n_pix) + 8 * L.drains
    out = []

    for y in range(L.n_y):
        for x in range(L.n_x):
            # Activations of all kernel pixels: which row, which column, whose lane
            row = L.y_first + y * L.sy + ky
            column = L.x_lane * L.strip + L.x_col + x * L.sx + kx
            source = LANES + (column // L.strip)[:, None]                      # [pixel, lane]
            real = ((row >= 0) & (row < L.height))[:, None] & (source >= 0) & (source < 8)
            source = np.where(real, source, 0)
            assert L.x_off % WORDS == L.x_col * L.a_pix % WORDS
            first_word = L.a_base + y * L.a_rows + ky * L.a_row + column % L.strip * L.a_pix

            for g in range(L.n_grp):
                pix_addr = (first_word + g * L.a_grp)[:, None]
                pick = np.broadcast_to(source[:, None, :], (n_pix, L.n_c, 8))
                keep = real[:, None, :]
                a_raw = np.take_along_axis(_bytes(mem, pix_addr + a_data), pick, 2)
                a_mul = keep.astype(np.int64)
                if L.a_mx:
                    raw = np.take_along_axis(_bytes(mem, pix_addr + a_head), pick, 2)
                    a_mul = a_mul * _scales(np.where(keep, raw, L.a_ref), L.a_ref, res)

                w_at = L.w_base + g * w_pass
                w_start = w_at + (0 if L.w_keep else 1) * np.arange(n_pix)[:, None] * w_pix
                w_raw = _bytes(mem, w_start + w_data)
                w_mul = _scales(_bytes(mem, w_start + w_head), L.w_ref, res) if L.w_mx else 1

                if L.mode4:
                    pairs = [(a_raw & 15, w_raw & 15), (a_raw >> 4, w_raw >> 4)]
                    gain = 16
                else:
                    if L.wide:
                        w_raw = np.where((c & 1)[None, :, None], w_raw >> 4, w_raw & 15)
                    pairs = [(a_raw, w_raw)]
                    gain = 1
                total = np.zeros((8, 8), np.int64)                             # [lane, column]
                for a_code, w_code in pairs:
                    a = (F.decode(a_code, L.a_type) * a_mul).reshape(-1, 8)
                    w = (F.decode(w_code, L.w_type) * w_mul).reshape(-1, 8)
                    total += gain * (a.T @ w)
                res.macs += 64 * len(pairs) * n_pix * L.n_c
                res.overflow |= bool((_wrap(total) != total).any())

                # Read the columns
                codes = []
                for p in range(8 * L.drains):
                    word = int(mem[(w_at + w_pass - 8 * L.drains + p) % WORDS])
                    codes.append(_finish(total[:, p % 8], _wrap(word), word >> 32 & 31, L.o_type))
                if F.is4(L.o_type):
                    codes = [lo | hi << 4 for lo, hi in zip(codes[0::2], codes[1::2])]
                out += codes
                res.cycles += n_pix * (L.n_c + n_blocks) + 8 * L.drains

    lanes = np.array(out).astype(np.uint64)                                    # [word, lane]
    words = (lanes << (8 * LANES).astype(np.uint64)).sum(1, dtype=np.uint64)
    mem[(L.o_base + np.arange(len(words))) % WORDS] = words


def run(mem, addr):
    """Run the program at addr. Changes mem (4096 words, uint64). Returns a Result."""
    res = Result()
    while True:
        L = Layer.unpack(mem[(addr + np.arange(4)) % WORDS])
        run_layer(mem, L, res)
        res.cycles += 15                  # fetch 6, set up 3, wait for the last output 6
        addr += 4
        if L.last:
            return res
