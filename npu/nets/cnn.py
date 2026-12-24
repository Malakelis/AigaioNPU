# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""A small convolutional network: training in plain NumPy, then the same network on the NPU.

    32x32x1  -> 3x3 conv, stride 2 -> 16x16x16
             -> 3x3 conv, stride 2 ->  8x8x32
             -> 3x3 conv           ->  8x8x32
             -> 10 scores per pixel, added up over the image

Activations are UINT8 (the rounding is also the ReLU). Weights can have any of the NPU's formats.
All scales are powers of two, in training as well, so the network that is trained is the one
that runs.
"""

import pathlib
import sys
from dataclasses import dataclass

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "model"))
import formats as F                                               # noqa: E402
import golden                                                     # noqa: E402
from compiler import Program, Tensor, quantize_weights            # noqa: E402

SHAPES = [(16, 3, 1, 2), (32, 3, 16, 2), (32, 3, 32, 1), (10, 1, 32, 1)]   # out, kernel, in, stride
FORMATS = {                                                        # name: (type, MX block scales)
    "INT8": (F.INT8, False), "MXINT8": (F.INT8, True),
    "INT4": (F.INT4, False), "MXINT4": (F.INT4, True),
    "FP4": (F.FP4, False), "MXFP4": (F.FP4, True),
}
FIRST = "INT8"     # the first layer has one input channel, so block scales would double its size


# ---- Training ----

def patches(x, k, stride):
    """[n, h, w, c] -> [n, h', w', k, k, c], zero padding k // 2"""
    p = k // 2
    x = np.pad(x, ((0, 0), (p, p), (p, p), (0, 0)))
    v = np.lib.stride_tricks.sliding_window_view(x, (k, k), axis=(1, 2))[:, ::stride, ::stride]
    return v.transpose(0, 1, 2, 4, 5, 3)


def fold(g, k, stride, shape):
    """Transpose of patches(): add the patches' gradients up"""
    p = k // 2
    n, h, w, c = shape
    out = np.zeros((n, h + 2 * p, w + 2 * p, c), g.dtype)
    for ky in range(k):
        for kx in range(k):
            part = g[:, :, :, ky, kx]
            out[:, ky:ky + stride * g.shape[1]:stride, kx:kx + stride * g.shape[2]:stride] += part
    return out[:, p:p + h, p:p + w]


@dataclass
class Net:
    w: list                    # real weights [out, k, k, in]
    b: list
    fmt: str = None            # None: floating point
    act_exp: list = None       # exponent of each layer's UINT8 outputs

    def weights(self):
        if self.fmt is None:
            return self.w
        kinds = [FORMATS[FIRST]] + [FORMATS[self.fmt]] * (len(self.w) - 1)
        return [quantize_weights(w, *kind).real().astype(np.float32) for w, kind in zip(self.w, kinds)]

    def forward(self, x, keep=False):
        """x [n, 32, 32, 1] in 0..1 -> scores [n, 10]"""
        tape, ws = [], self.weights()
        for i, (w, b, (oc, k, ic, stride)) in enumerate(zip(ws, self.b, SHAPES)):
            v = patches(x, k, stride)
            flat = v.reshape(-1, k * k * ic)
            z = (flat @ w.reshape(oc, -1).T + b).reshape(*v.shape[:3], oc)
            if i == len(ws) - 1:
                y = z.sum((1, 2)) / 64
            elif self.act_exp:
                s = 2.0 ** self.act_exp[i]
                y = (np.clip(np.floor(z / s + 0.5), 0, 255) * s).astype(np.float32)
            else:
                y = np.maximum(z, 0)
            tape.append((x.shape, flat, z, w) if keep else None)
            x = y
        return x, tape

    def backward(self, tape, g):
        """g: gradient of the scores -> gradients of w and b"""
        gw, gb = [], []
        for i in reversed(range(len(self.w))):
            shape, flat, z, w = tape[i]
            oc, k, ic, stride = SHAPES[i]
            if i == len(self.w) - 1:
                g = np.broadcast_to(g[:, None, None, :] / 64, z.shape)
            else:
                top = 255 * 2.0 ** self.act_exp[i] if self.act_exp else np.inf
                g = g * ((z > 0) & (z < top))
            g = g.reshape(-1, oc)
            gw.append((g.T @ flat).reshape(oc, k, k, ic))
            gb.append(g.sum(0))
            if i:
                back = (g @ w.reshape(oc, -1)).reshape(shape[0], z.shape[1], z.shape[2], k, k, ic)
                g = fold(back, k, stride, shape)
        return gw[::-1], gb[::-1]


def new_net(seed):
    rng = np.random.default_rng(seed)
    w = [(rng.normal(size=(oc, k, k, ic)) * np.sqrt(2 / (k * k * ic))).astype(np.float32) for oc, k, ic, _ in SHAPES]
    return Net(w, [np.zeros(s[0], np.float32) for s in SHAPES])


def train(net, x, y, epochs, rate, seed, batch=100, log=print):
    """Adam with a cosine schedule. With net.fmt set, the forward pass uses the quantized
    weights and activations and the gradients go to the real ones (straight-through)."""
    rng = np.random.default_rng(seed)
    params = net.w + net.b
    m, v = [np.zeros_like(p) for p in params], [np.zeros_like(p) for p in params]
    steps, t = epochs * (len(x) // batch), 0
    for epoch in range(epochs):
        order, right = rng.permutation(len(x)), 0
        for i in range(len(x) // batch):
            pick = order[batch * i:batch * i + batch]
            dy, dx = rng.integers(-2, 3, 2)                       # move the images a little
            xb = np.roll(x[pick], (dy, dx), (1, 2)).astype(np.float32) / 256
            score, tape = net.forward(xb, keep=True)
            p = np.exp(score - score.max(1, keepdims=True))
            p /= p.sum(1, keepdims=True)
            right += int((p.argmax(1) == y[pick]).sum())
            p[np.arange(batch), y[pick]] -= 1
            gw, gb = net.backward(tape, (p / batch).astype(np.float32))
            t += 1
            lr = rate * (0.5 + 0.5 * np.cos(np.pi * t / steps))
            for j, g in enumerate(gw + gb):
                m[j] += 0.1 * (g - m[j])
                v[j] += 0.001 * (g * g - v[j])
                params[j] -= (lr * (m[j] / (1 - 0.9**t)) / (np.sqrt(v[j] / (1 - 0.999**t)) + 1e-8)).astype(np.float32)
        log(f"  epoch {epoch + 1}: {100 * right / (batch * (len(x) // batch)):.2f} % right while training")
    return net


def calibrate(net, x):
    """Choose each layer's output exponent: the smallest that clips at most 0.02 % of values"""
    exps, a = [], x.astype(np.float32) / 256
    for w, b, (oc, k, ic, stride) in list(zip(net.w, net.b, SHAPES))[:-1]:
        a = np.maximum(patches(a, k, stride).reshape(-1, k * k * ic) @ w.reshape(oc, -1).T + b, 0).reshape(
            len(a), a.shape[1] // stride, a.shape[2] // stride, oc)
        exps.append(int(np.ceil(np.log2(np.quantile(a, 0.9998) / 255))))
    return exps


# ---- On the NPU ----

@dataclass
class OnChip:
    program: Program
    x: Tensor                  # where the image goes
    scores: Tensor             # where the scores come out (lane 0)

    def load(self, image):
        """Memory with this image [32, 32, 1] of 0..255"""
        mem = self.program.mem.copy()
        mem[self.x.addr:self.x.addr + self.x.words] = self.x.pack(image)
        return mem

    def read(self, mem):
        return F.decode(self.program.load(self.scores, mem)[0, 0, :10], F.INT8)

    def classify(self, image):
        mem = self.load(image)
        result = golden.run(mem, self.program.entry)
        return self.read(mem).argmax(), result


def compile_net(net, fmt=None, x_cal=None):
    """All four layers, all weights and the program fit in the 32 KB on the chip.

    Bank 0 and 1 take turns with activations, 2 and 3 hold weights and the program. The last
    layer first scores each lane's own strip. Then a sum over the lanes gives the result."""
    fmt = fmt or net.fmt
    first, rest = FORMATS[FIRST], FORMATS[fmt]
    p = Program()
    x = Tensor(0, 32, 32, 1, F.UINT8, -8)
    a, w_addr = x, 2048
    for i, (oc, k, ic, stride) in enumerate(SHAPES[:-1]):
        w = quantize_weights(net.w[i], *(rest if i else first))
        a, w_addr = p.conv(a, w, net.b[i], o_addr=1024 * (1 - i % 2), o_type=F.UINT8, o_exp=net.act_exp[i],
                           w_addr=w_addr, stride=stride, pad=k // 2)
    w = quantize_weights(net.w[-1], *rest)
    part_exp = strip_score_exponent(net, w.real(), x_cal)
    part, w_addr = p.conv(a, w, net.b[-1] * 8, o_addr=0, o_type=F.INT8, o_exp=part_exp, w_addr=w_addr,
                          w_keep=(8, 1), out_hw=(1, 8))
    add = quantize_weights(np.eye(16).reshape(16, 1, 1, 16), F.INT8)
    scores, w_addr = p.conv(part, add, np.zeros(16), o_addr=1024, o_type=F.INT8, o_exp=part_exp + 1, w_addr=w_addr,
                            w_keep=(1, 8), out_hw=(1, 8))
    entry = 4096 - 4 * len(p.layers)
    assert w_addr <= entry, f"{w_addr - entry} words too many"
    p.finish(entry)
    p.used = w_addr - 2048 + 4 * len(p.layers)
    return OnChip(p, x, scores)


def strip_score_exponent(net, w, x_cal):
    """Scale for the scores of one strip, from sample images"""
    a = x_cal.astype(np.float32) / 256
    ws = net.weights()
    for i, (oc, k, ic, stride) in enumerate(SHAPES[:-1]):
        z = patches(a, k, stride).reshape(-1, k * k * ic) @ ws[i].reshape(oc, -1).T + net.b[i]
        s = 2.0 ** net.act_exp[i]
        a = (np.clip(np.floor(z / s + 0.5), 0, 255) * s).reshape(len(a), a.shape[1] // stride, -1, oc).astype(np.float32)
    strips = (a @ w[:, 0, 0].T + net.b[-1]).sum(1)                       # [image, strip, class]
    return int(np.ceil(np.log2(np.quantile(np.abs(strips), 0.9995) / 127)))
