# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""Compiled layers on the golden model against ordinary floating-point convolution.

Every scale is a power of two, so 64-bit floats hold all values exactly and the outputs must
be equal, not just close. Run with: pytest test_compiler.py
"""

import numpy as np
import pytest

import formats as F
import golden
from compiler import Program, Tensor, quantize_weights, raw_totals


def conv_float(x, w, stride, pad, out_w):
    """x [h, w, c], w [oc, ky, kx, ic], zero padding -> [h', w', oc]"""
    oc, ky, kx, ic = w.shape
    h, width, _ = x.shape
    big = np.zeros((h + 2 * pad + ky, width + 2 * pad + kx + stride * 8, ic))
    big[pad:pad + h, pad:pad + width] = x
    out_h = (h + 2 * pad - ky) // stride + 1
    out = np.zeros((out_h, out_w, oc))
    for y in range(out_h):
        for col in range(out_w):
            patch = big[y * stride:y * stride + ky, col * stride:col * stride + kx]
            out[y, col] = np.tensordot(w, patch, ([1, 2, 3], [0, 1, 2]))
    return out


def round_to(x, t):
    """Real numbers in units of the output -> the value the hardware should store"""
    if t == F.FP4:
        grid = np.concatenate([F.FP4_VALUES[::-1], -F.FP4_VALUES[1:]])
        return grid[np.abs(x[..., None] - grid).argmin(-1)]
    low, high = {F.INT8: (-128, 127), F.UINT8: (0, 255), F.INT4: (-8, 7), F.UINT4: (0, 15)}[t]
    return np.clip(np.floor(x + 0.5), low, high)


CASES = [(a, w, mx) for a in (F.UINT8, F.INT8) for w in (F.INT8, F.INT4, F.FP4) for mx in (False, True)]
CASES += [(a, w, mx) for a in (F.UINT4, F.FP4, F.INT4) for w in (F.INT4, F.FP4) for mx in (False, True)]


@pytest.mark.parametrize("a_type,w_type,mx", CASES, ids=lambda v: F.NAMES.get(v, v) if v is not True and v is not False else f"mx{int(v)}")
@pytest.mark.parametrize("seed", range(6))
def test_conv(a_type, w_type, mx, seed):
    rng = np.random.default_rng(1000 * a_type + 100 * w_type + 10 * mx + seed)
    k, stride, pad = [(1, 1, 0), (3, 1, 1), (3, 2, 1), (5, 1, 2), (2, 2, 0), (3, 1, 1)][seed]
    strip = int(rng.integers(1, 4)) * stride
    ic, oc = int(rng.choice([1, 3, 8, 20, 33, 40])), int(rng.choice([4, 8, 13, 16]))
    h = int(rng.integers(k, 7))
    while h * strip * ic > 1024 or (h + 2 * pad) * strip * oc > 1024 or k * k * ic * oc / 8 > 900:
        ic, oc = max(1, ic // 2), max(4, oc // 2)
    o_type = int(rng.choice([F.UINT8, F.INT8, F.UINT4, F.FP4, F.INT4]))

    x = Tensor(0, h, 8 * strip, ic, a_type, int(rng.integers(-6, 3)))
    codes = rng.integers(0, 16 if F.is4(a_type) else 256, (h, 8 * strip, ic))
    x_real = F.decode(codes, a_type) * F.unit(a_type) * 2.0**x.exp
    size = 2.0 ** rng.integers(-4, 3, (oc, k, k, ic))                    # blocks of different size
    w = quantize_weights(rng.normal(size=(oc, k, k, ic)) * np.sort(size, -1), w_type, mx)

    total = conv_float(x_real, w.real(), stride, pad, 8 * strip // stride)
    bias = rng.normal(size=oc) * total.std()
    peak = {F.UINT8: 255, F.INT8: 127, F.UINT4: 15, F.INT4: 7, F.FP4: 6}[o_type]
    o_exp = int(np.ceil(np.log2(3 * total.std() / peak + 1e-9)))

    p = Program()
    out, _ = p.conv(x, w, bias, o_addr=1024, o_type=o_type, o_exp=o_exp, w_addr=2048, stride=stride, pad=pad)
    p.finish(4000)
    p.store(x, codes)
    res = golden.run(p.mem, p.entry)
    assert not res.too_big and not res.overflow

    # The hardware sees the bias rounded to its accumulator's steps, and it drops MX blocks
    # that are more than 2**7 smaller than the largest one
    L = p.layers[0]
    got = F.decode(p.load(out)[..., :oc], o_type) * F.unit(o_type)
    w_real, b_real = hardware_weights(w, L, x, bias, oc)
    want = round_to((conv_float(x_real, w_real, stride, pad, 8 * strip // stride) + b_real) / 2.0**o_exp, o_type)
    assert (got == want).all()
    assert len(np.unique(got)) > 2


def hardware_weights(w, L, x, bias, oc):
    gain = 16 if F.is4(x.dtype) else 1
    step = 2.0**x.exp * F.unit(x.dtype) * F.unit(w.dtype) / gain
    if not w.mx:
        acc = step * 2.0 ** w.exps
        return w.real(), np.floor(bias / acc + 0.5) * acc
    ocp = 6 if w.dtype == F.INT8 else 0
    keep = np.repeat(w.exps + ocp + 127 >= L.w_ref, 32, -1)[..., : w.codes.shape[-1]]
    acc = step * 2.0 ** (L.w_ref - 127 - ocp)
    return w.real() * keep, np.floor(bias / acc + 0.5) * acc


def test_depthwise():
    """Grouped convolution with diagonal weights is a depthwise convolution."""
    rng = np.random.default_rng(1)
    x = Tensor(0, 5, 16, 24, F.UINT8, -4)
    codes = rng.integers(0, 256, (5, 16, 24))
    dw = rng.normal(size=(24, 3, 3))
    full = np.zeros((24, 3, 3, 8))
    full[np.arange(24), :, :, np.arange(24) % 8] = dw
    w = quantize_weights(full, F.INT8)
    p = Program()
    out, _ = p.conv(x, w, np.zeros(24), 1024, F.INT8, 1, 2048, pad=1, groups=True)
    p.finish(4000)
    p.store(x, codes)
    golden.run(p.mem, p.entry)
    real = w.real()[np.arange(24), :, :, np.arange(24) % 8]
    want = np.stack([conv_float(codes[..., c:c + 1] / 16, real[c][None, :, :, None], 1, 1, 16)[..., 0] for c in range(24)], -1)
    assert (F.decode(p.load(out), F.INT8) == round_to(want / 2, F.INT8)).all()


def test_global_pool_and_classify():
    """One kernel over the whole image with the same weights at every pixel: lane 0 ends up
    with the class scores as raw totals."""
    rng = np.random.default_rng(2)
    x = Tensor(0, 8, 8, 64, F.UINT8, -5)
    codes = rng.integers(0, 256, (8, 8, 64))
    w = quantize_weights(rng.normal(size=(10, 1, 1, 64)), F.FP4, mx=True)
    p = Program()
    out, _ = p.conv(x, w, np.zeros(10), 1024, None, None, 2048, w_keep=(8, 8), out_hw=(1, 8))
    p.finish(4000)
    p.store(x, codes)
    golden.run(p.mem, p.entry)
    scores = raw_totals(p.load(out))[0, 0, :10] * 2.0**out.exp
    want = np.einsum("hwc,oc->o", codes / 32, w.real()[:, 0, 0])
    assert np.allclose(scores, want, rtol=0, atol=1e-9)


def test_matrix_product():
    """Rows of a matrix are pixels of a one-pixel-wide strip."""
    rng = np.random.default_rng(3)
    a = rng.integers(-127, 128, (40, 96))
    x = Tensor(0, 5, 8, 96, F.INT8, -7)
    w = quantize_weights(rng.normal(size=(32, 1, 1, 96)) / 8, F.INT8, mx=True)
    p = Program()
    out, _ = p.conv(x, w, np.zeros(32), 1024, F.INT8, -5, 2048)
    p.finish(4000)
    p.store(x, a.reshape(5, 8, 96) & 255)
    golden.run(p.mem, p.entry)
    want = round_to(a / 128 @ w.real()[:, 0, 0].T * 32, F.INT8)
    assert (F.decode(p.load(out), F.INT8).reshape(40, 32) == want).all()
