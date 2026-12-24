# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""Turns convolutions and matrix products into programs for AigaioNPU 8x8.

Every scale is a power of two, so a quantized tensor is (element codes, exponent) and

    real value = decode(code) * unit * 2**exponent

Images are cut into 8 vertical strips, one per lane: lane i holds the pixel columns
strip * i ... strip * i + strip - 1. One 64-bit word is one channel of 8 pixels.
"""

import math
from dataclasses import dataclass, field

import numpy as np

import formats as F
from layer import Layer

BANK = 1024


# ---- Weights ----

@dataclass
class Weights:
    """codes [output channel, ky, kx, input channel], plus exponents per block or per channel."""
    codes: np.ndarray
    dtype: int
    mx: bool
    exps: np.ndarray      # mx: [oc, ky, kx, block], otherwise [oc]

    def ints(self):
        return F.decode(self.codes, self.dtype)

    def real(self):
        """The values the hardware multiplies with."""
        e = self.exps if self.mx else self.exps[:, None, None, None]
        if self.mx:
            e = np.repeat(e, F.BLOCK, axis=-1)[..., : self.codes.shape[-1]]
        return self.ints() * F.unit(self.dtype) * 2.0 ** e


def _best_exponent(x, dtype, search):
    """Per row of x: the power of two that gives the smallest squared error."""
    top = {F.INT8: 127, F.INT4: 7, F.FP4: 6}[dtype]
    peak = np.abs(x).max(-1)
    e = np.ceil(np.log2(np.maximum(peak, 2.0**-100) / top)).astype(int)
    best, best_err = e, np.full(peak.shape, np.inf)
    for d in range(search):                       # a smaller scale clips the peak but is finer
        s = 2.0 ** (e - d)[..., None]
        q = F.decode(F.encode(x / s, dtype), dtype) * F.unit(dtype) * s
        err = ((q - x) ** 2).sum(-1)
        best = np.where(err < best_err, e - d, best)
        best_err = np.minimum(err, best_err)
    return best


def quantize_weights(w, dtype, mx=False):
    """w: real weights [output channel, ky, kx, input channel]"""
    w = np.asarray(w, dtype=np.float64)
    oc, ky, kx, ic = w.shape
    search = 1 if dtype == F.INT8 else 3
    if mx:
        blocks = -(-ic // F.BLOCK)
        padded = np.zeros((oc, ky, kx, blocks * F.BLOCK))
        padded[..., :ic] = w
        exps = _best_exponent(padded.reshape(oc, ky, kx, blocks, F.BLOCK), dtype, search)
        scale = 2.0 ** np.repeat(exps, F.BLOCK, -1)[..., :ic]
    else:
        exps = _best_exponent(w.reshape(oc, -1), dtype, search)
        scale = 2.0 ** exps[:, None, None, None]
    return Weights(F.encode(w / scale, dtype), dtype, mx, exps)


# An MX scale byte refers to the OCP element values. INT8 elements are 1/64 steps there.
MX_ELEMENT = {F.INT8: 6, F.INT4: 0, F.FP4: 0}


# ---- Layers ----

@dataclass
class Tensor:
    """Activations in memory: H rows, W columns (a multiple of 8), C channels."""
    addr: int
    h: int
    w: int
    c: int
    dtype: int
    exp: int

    @property
    def pix(self):                                # words per pixel
        return -(-self.c // 2) if F.is4(self.dtype) else self.c

    @property
    def words(self):
        return self.h * (self.w // 8) * self.pix

    def pack(self, codes):
        """codes [h, w, c] -> memory words"""
        x = np.asarray(codes, dtype=np.uint8).reshape(self.h, 8, self.w // 8, self.c)
        if F.is4(self.dtype):
            x = np.concatenate([x, np.zeros((*x.shape[:3], self.c % 2), np.uint8)], -1)
            x = x[..., 0::2] | x[..., 1::2] << 4
        lanes = x.transpose(0, 2, 3, 1).reshape(-1, 8).astype(np.uint8)      # row, column, channel, lane
        return np.ascontiguousarray(lanes).view("<u8").ravel()

    def unpack(self, words):
        lanes = np.asarray(words, dtype="<u8").view(np.uint8).reshape(self.h, self.w // 8, self.pix, 8)
        if F.is4(self.dtype):
            lanes = np.stack([lanes & 15, lanes >> 4], 3).reshape(self.h, self.w // 8, 2 * self.pix, 8)
        return lanes.transpose(0, 3, 1, 2)[..., : self.c].reshape(self.h, self.w, self.c)


@dataclass
class Program:
    """A program under construction: memory image, layers, where things are."""
    mem: np.ndarray = field(default_factory=lambda: np.zeros(4096, dtype=np.uint64))
    layers: list = field(default_factory=list)
    entry: int = 0

    def finish(self, entry):
        """Write the layer descriptions at entry."""
        self.entry = entry
        for i, layer in enumerate(self.layers):
            layer.last = int(i == len(self.layers) - 1)
            self.mem[entry + 4 * i:entry + 4 * i + 4] = np.array(layer.pack(), dtype=np.uint64)
        return self

    def store(self, tensor, codes):
        self.mem[tensor.addr:tensor.addr + tensor.words] = tensor.pack(codes)

    def load(self, tensor, mem=None):
        mem = self.mem if mem is None else mem
        return tensor.unpack(mem[tensor.addr:tensor.addr + tensor.words])

    def conv(self, x, w, bias, o_addr, o_type, o_exp, w_addr, stride=1, pad=0, w_keep=False,
             groups=False, out_hw=None):
        """Add a convolution. Returns (output tensor, first free word after the weights).

        x        input Tensor
        w        Weights [oc, ky, kx, ic]
        bias     real numbers [oc]
        o_exp    exponent of the outputs, or None for the raw totals
        groups   every group of 8 output channels has its own ic input channels
        w_keep   one kernel position of weights, used for all of them (global pooling)
        """
        oc, ky, kx, ic = w.codes.shape
        if w_keep:
            assert (ky, kx) == (1, 1)
            ky, kx = w_keep
        strip = x.w // 8
        n_grp = -(-oc // 8)
        mode4 = F.is4(x.dtype)
        wide = F.is4(w.dtype) and not mode4
        assert not mode4 or F.is4(w.dtype), "4-bit activations need 4-bit weights"
        assert ic * (n_grp if groups else 1) == x.c, (ic, n_grp, x.c)
        assert not (mode4 and ic % 2 and groups)
        h, width = out_hw or ((x.h + 2 * pad - ky) // stride + 1, x.w // stride)

        # ---- Weight words: [group][kernel position][header, 32 elements, ...], then 8 parameters
        codes = np.zeros((n_grp * 8, *w.codes.shape[1:]), np.uint8)
        codes[:oc] = w.codes
        ints = F.decode(codes, w.dtype)
        if w.mx:
            head = w.exps + MX_ELEMENT[w.dtype] + F.SCALE_BIAS
            head = np.concatenate([head, np.zeros((n_grp * 8 - oc, *head.shape[1:]), int)])
            assert head.min() >= 0 and head.max() < 255
            used = np.abs(ints).reshape(*ints.shape[:3], ic)
            live = np.stack([used[..., b * 32:b * 32 + 32].any(-1) for b in range(head.shape[-1])], -1)
            top = int(head[live].max()) if live.any() else 127
            low = int(head[live].min()) if live.any() else 127
            head = np.where(live, head, 0)
            w_ref = max(low, top - 7)
        else:
            head, w_ref = None, 0

        # ---- What one step of the accumulator is worth, per output channel
        gain = 16 if mode4 else 1
        step = x.exp + math.log2(F.unit(x.dtype) * F.unit(w.dtype) / gain)
        a_top = {F.INT8: 128, F.UINT8: 255, F.INT4: 8, F.UINT4: 15, F.FP4: 12}[x.dtype]
        copies = ky * kx if w_keep else 1
        while True:
            if w.mx:
                acc_exp = np.full(oc, step + w_ref - F.SCALE_BIAS - MX_ELEMENT[w.dtype])
                ofs = np.repeat(head[:oc] - w_ref, F.BLOCK, -1)[..., :ic]
                size = np.where(ofs >= 0, 2.0 ** np.clip(ofs, 0, 7), 0) * np.abs(ints[:oc])
            else:
                acc_exp = step + w.exps.astype(float)
                size = np.abs(ints[:oc])
            b = np.floor(np.asarray(bias, float) / 2.0**acc_exp + 0.5)
            worst = size.reshape(oc, -1).sum(1) * gain * a_top * copies + np.abs(b)
            if (worst < 0.99 * 2 ** (F.ACC_BITS - 1)).all():
                break
            assert w.mx, "accumulator overflow"
            w_ref += 1                            # drop the smallest blocks rather than overflow

        # ---- Column parameters
        drains = 1
        if o_exp is None:                         # raw totals, byte by byte
            o_type, drains = F.RAW, 4
            assert np.ptp(acc_exp) == 0, "raw totals need one scale for all channels"
            o_exp = float(acc_exp[0])
            shifts, consts = [np.full(oc, 8 * i) for i in range(4)], [b] * 4
        else:
            shift = o_exp - acc_exp - (2 if o_type == F.FP4 else 0)
            assert (shift == np.floor(shift)).all()
            assert (shift >= 0).all() and (shift <= 31).all(), f"shift out of range: {shift}"
            half = np.where((shift > 0) & (o_type != F.FP4), 2.0 ** (shift - 1), 0)
            shifts, consts = [shift], [b + half]
            assert (worst + half < 2 ** (F.ACC_BITS - 1)).all()

        words = []
        for g in range(n_grp):
            sel = slice(8 * g, 8 * g + 8)
            for py in range(w.codes.shape[1]):
                for px in range(w.codes.shape[2]):
                    e = codes[sel, py, px]                                     # [column, channel]
                    for b0 in range(0, ic, F.BLOCK):
                        part = e[:, b0:b0 + F.BLOCK]
                        if w.mx:
                            words.append(head[sel, py, px, b0 // F.BLOCK].astype(np.uint8))
                        if F.is4(w.dtype):
                            part = np.concatenate([part, np.zeros((8, part.shape[1] % 2), np.uint8)], 1)
                            part = part[:, 0::2] | part[:, 1::2] << 4
                        words += list(part.T.astype(np.uint8))
            for s, k in zip(shifts, consts):
                for ch in range(8 * g, 8 * g + 8):
                    word = (int(s[ch]) << 32 | int(k[ch]) % (1 << F.ACC_BITS)) if ch < oc else 0
                    words.append(np.frombuffer(word.to_bytes(8, "little"), np.uint8))
        words = np.ascontiguousarray(np.stack(words)).view("<u8").ravel()
        assert w_addr + len(words) <= 4096, "weights do not fit"
        self.mem[w_addr:w_addr + len(words)] = words

        # ---- Layer description
        out = Tensor(o_addr, h, width, n_grp * 8 * drains, o_type, o_exp)
        self.layers.append(Layer(
            a_type=x.dtype, w_type=w.dtype, o_type=o_type, w_mx=int(w.mx), w_ref=w_ref,
            a_base=x.addr - pad * strip * x.pix, w_base=w_addr, o_base=o_addr,
            a_pix=x.pix, a_row=strip * x.pix, a_rows=stride * strip * x.pix,
            a_grp=(-(-ic // 2) if mode4 else ic) if groups else 0,
            n_y=h, n_x=width // 8 if width >= 8 else 1, n_grp=n_grp, n_ky=ky, n_kx=kx,
            n_c=-(-ic // 2) if mode4 else ic, drains=drains,
            strip=strip, height=x.h, sx=stride, sy=stride, y_first=-pad,
            x_col=-pad % strip, x_lane=-pad // strip, x_off=-pad % strip * x.pix, w_keep=int(bool(w_keep))))
        check_banks(self.layers[-1], x, out, len(words))
        return out, w_addr + len(words)


def check_banks(layer, x, out, w_words):
    """The three streams of a layer must be in different banks."""
    def banks(addr, words):
        return set(range(addr // BANK, (addr + words - 1) // BANK + 1))
    a, w, o = banks(x.addr, x.words), banks(layer.w_base, w_words), banks(out.addr, out.words)
    assert not (a & w or a & o or w & o), f"bank clash: a {a}, w {w}, o {o}"


def raw_totals(codes):
    """Codes of a raw output [.., 8 columns x 4 byte planes per group] -> the totals"""
    x = codes.reshape(*codes.shape[:-1], -1, 4, 8).astype(np.int64)
    v = (x << (8 * np.arange(4))[:, None]).sum(-2)
    return (v - ((v >> 31) << 32)).reshape(*codes.shape[:-1], -1)
