# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""Number formats of AigaioNPU 8x8: what the bits of an element are worth."""

import numpy as np

INT8, UINT8, RAW, INT4, UINT4, FP4 = 0, 1, 2, 4, 5, 6   # RAW is for outputs only
NAMES = {INT8: "INT8", UINT8: "UINT8", RAW: "RAW", INT4: "INT4", UINT4: "UINT4", FP4: "FP4"}

ACC_BITS = 28      # width of a running total in the array
BLOCK = 32         # elements that share one scale (OCP MX v1.0)
SCALE_BIAS = 127   # a scale byte e means 2**(e - 127) (E8M0)

# FP4 (E2M1) magnitudes, by code
FP4_VALUES = np.array([0, 0.5, 1, 1.5, 2, 3, 4, 6])


def is4(t):
    return bool(t & 4)


def unit(t):
    """The hardware computes with integers: element = integer * unit."""
    return 0.5 if t == FP4 else 1.0


def decode(codes, t):
    """Element codes (0..255 or 0..15) -> the integers the hardware computes with."""
    v = np.asarray(codes).astype(np.int64)
    if t == INT8:
        return np.where(v >= 128, v - 256, v)
    if t == INT4:
        return np.where(v >= 8, v - 16, v)
    if t in (UINT8, UINT4):
        return v
    if t == FP4:
        magnitude = (2 * FP4_VALUES).astype(np.int64)[v & 7]
        return np.where(v & 8, -magnitude, magnitude)
    raise ValueError(t)


def encode(values, t):
    """Real numbers, in units of 1 -> the nearest element codes. Out of range saturates."""
    x = np.asarray(values, dtype=np.float64)
    if t == FP4:
        code = np.abs(np.abs(x)[..., None] - FP4_VALUES).argmin(-1)
        return np.where((x < 0) & (code > 0), code | 8, code).astype(np.uint8)
    low, high = {INT8: (-127, 127), UINT8: (0, 255), INT4: (-7, 7), UINT4: (0, 15)}[t]
    q = np.clip(np.floor(x + 0.5), low, high).astype(np.int64)
    return (q & (15 if is4(t) else 255)).astype(np.uint8)
