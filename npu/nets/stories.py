# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""A small language model with its matrix products on the NPU.

    python stories.py <folder with stories260K.bin and tok512.bin>

The model is Andrej Karpathy's stories260K (260,032 weights, MIT licence). It writes 8 stories
at once, one per lane of the array. The work is split:

    NPU    every product with a weight matrix (Q, K, V, O, the three of the feed-forward part
           and the word scores)
    host   attention between the words, softmax, normalisation, SiLU, picking the next word

The weights do not fit on the chip (32 KB), so the host sends them again for every word. That,
not the arithmetic, sets the speed. Activations are INT8 with MX block scales, so every story
has its own scale. The NPU returns exact 28-bit totals.
"""

import json
import pathlib
import struct
import sys
from dataclasses import dataclass

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "model"))
import formats as F                                               # noqa: E402
import golden                                                     # noqa: E402
from compiler import MX_ELEMENT, raw_totals                       # noqa: E402
from layer import Layer                                           # noqa: E402

LANES = 8
FORMATS = {"MXINT8": F.INT8, "MXINT4": F.INT4, "MXFP4": F.FP4}     # of the weights


# ---- The model file ----

class Model:
    def __init__(self, path=None):
        """path: the model file, or None for random weights in the same shapes"""
        shape = (64, 172, 5, 8, 4, 512, 512)
        if path:
            raw = pathlib.Path(path).read_bytes()
            shape, flat = struct.unpack("7i", raw[:28]), np.frombuffer(raw, "<f4", offset=28)
        else:
            flat = np.random.default_rng(0).normal(0, 0.3, 264128).astype("<f4")
        self.dim, self.hidden, self.layers, self.heads, self.kv_heads, self.vocab, self.length = shape
        at = 0

        def take(*shape):
            nonlocal at
            n = int(np.prod(shape))
            at += n
            return flat[at - n:at].reshape(shape)

        d, h, n = self.dim, self.hidden, self.layers
        self.head = d // self.heads
        kv = self.kv_heads * self.head
        self.embed = take(self.vocab, d)
        self.norm_att = take(n, d)
        self.wq, self.wk, self.wv, self.wo = take(n, d, d), take(n, kv, d), take(n, kv, d), take(n, d, d)
        self.norm_ffn = take(n, d)
        self.w1, self.w2, self.w3 = take(n, h, d), take(n, d, h), take(n, h, d)
        self.norm_out = take(d)
        assert len(flat) - at == self.length * self.head           # position tables, computed here instead

    def matrices(self):
        """Every weight matrix [outputs, inputs], by name"""
        out = {"words": self.embed}
        for i in range(self.layers):
            for name in ("wq", "wk", "wv", "wo", "w1", "w2", "w3"):
                out[f"{name}{i}"] = getattr(self, name)[i]
        return out


class Words:
    """Pieces of text <-> numbers. 1 starts a story."""
    def __init__(self, path, vocab):
        raw = pathlib.Path(path).read_bytes()
        self.pieces, at = [], 4
        for _ in range(vocab):
            _, n = struct.unpack_from("<fi", raw, at)
            self.pieces.append(raw[at + 8:at + 8 + n])
            at += 8 + n

    def text(self, tokens):
        out = b""
        for before, t in zip([0, *tokens], tokens):
            piece = self.pieces[t]
            if before == 1 and piece.startswith(b" "):
                piece = piece[1:]
            if piece.startswith(b"<0x"):
                piece = bytes([int(piece[3:5], 16)])
            out += b"" if t in (1, 2) else piece
        return out.decode("utf-8", "replace")


# ---- One word further, for 8 stories. `product(name, x)` does the matrix products. ----

def _norm(x, scale):
    return x / np.sqrt((x * x).mean(-1, keepdims=True) + 1e-5) * scale


def _softmax(x):
    e = np.exp(x - x.max(-1, keepdims=True))
    return e / e.sum(-1, keepdims=True)


class Writer:
    def __init__(self, model, product):
        self.m, self.product, self.pos = model, product, 0
        self.keys = [[] for _ in range(model.layers)]
        self.values = [[] for _ in range(model.layers)]

    def _turn(self, x):
        """Rotary position code, x [story, head, element]"""
        speed = 1 / 10000 ** (np.arange(0, self.m.head, 2) / self.m.head)
        c, s = np.cos(self.pos * speed), np.sin(self.pos * speed)
        out = np.empty_like(x)
        out[..., 0::2] = x[..., 0::2] * c - x[..., 1::2] * s
        out[..., 1::2] = x[..., 0::2] * s + x[..., 1::2] * c
        return out

    def step(self, tokens):
        """The last word of each story -> scores of the next one [story, word]"""
        m, n = self.m, len(tokens)
        x = m.embed[tokens].astype(np.float64)
        for i in range(m.layers):
            h = _norm(x, m.norm_att[i])
            q = self._turn(self.product(f"wq{i}", h).reshape(n, m.heads, m.head))
            k = self._turn(self.product(f"wk{i}", h).reshape(n, m.kv_heads, m.head))
            v = self.product(f"wv{i}", h).reshape(n, m.kv_heads, m.head)
            share = m.heads // m.kv_heads
            self.keys[i].append(np.repeat(k, share, 1))
            self.values[i].append(np.repeat(v, share, 1))
            keys, values = np.stack(self.keys[i], 2), np.stack(self.values[i], 2)       # [story, head, position, element]
            look = _softmax((keys @ q[..., None])[..., 0] / np.sqrt(m.head))
            x = x + self.product(f"wo{i}", (look[:, :, None] @ values)[:, :, 0].reshape(n, m.dim))
            h = _norm(x, m.norm_ffn[i])
            a = self.product(f"w1{i}", h)
            x = x + self.product(f"w2{i}", a / (1 + np.exp(-a)) * self.product(f"w3{i}", h))
        self.pos += 1
        return self.product("words", _norm(x, m.norm_out))


def in_float(model):
    matrices = {k: v.astype(np.float64) for k, v in model.matrices().items()}
    return lambda name, x: x @ matrices[name].T


# ---- The same products on the NPU ----

def block_scales(x, dtype, room):
    """MX blocks along the last axis of x.

    -> codes, exponents [.., block], reference exponent. No exponent is more than `room` steps
    above the reference, and none is below: smaller blocks use the reference scale."""
    n = x.shape[-1]
    blocks = -(-n // F.BLOCK)
    top = {F.INT8: 127, F.INT4: 7, F.FP4: 6}[dtype]
    peak = np.stack([np.abs(x[..., F.BLOCK * b:F.BLOCK * (b + 1)]).max(-1) for b in range(blocks)], -1)
    e = np.ceil(np.log2(np.maximum(peak, 1e-30) / top)).astype(int)
    ref = int(e.max()) - room
    e = np.maximum(e, ref)
    if dtype != F.INT8:                                            # few levels: clipping the peak may pay off
        best = np.full(e.shape, np.inf)
        e0 = e
        for d in range(3):
            t = np.maximum(e0 - d, ref)
            q = F.decode(F.encode(x / _spread(t, n), dtype), dtype) * F.unit(dtype) * _spread(t, n)
            err = np.stack([((q - x)[..., F.BLOCK * b:F.BLOCK * (b + 1)] ** 2).sum(-1) for b in range(blocks)], -1)
            e, best = np.where(err < best, t, e), np.minimum(err, best)
    return F.encode(x / _spread(e, n), dtype), e, ref


def _spread(e, n):
    """Block exponents -> one factor per element"""
    return np.repeat(2.0 ** e, F.BLOCK, -1)[..., :n]


def _pack(rows):
    """[word, 8 bytes] -> 64-bit words"""
    return np.ascontiguousarray(np.asarray(rows, dtype=np.uint8)).view("<u8").ravel()


def _with_scales(codes, scales, two_per_byte):
    """codes [8, elements], scale bytes [8, block] -> words: scales, elements, scales, ..."""
    out = []
    for b in range(scales.shape[1]):
        part = codes[:, F.BLOCK * b:F.BLOCK * (b + 1)]
        if two_per_byte:
            part = np.pad(part, ((0, 0), (0, part.shape[1] % 2)))
            part = part[:, 0::2] | part[:, 1::2] << 4
        out += [scales[:, b], *part.T]
    return out


@dataclass
class Part:
    """Some output channels of a matrix, as one program"""
    words: np.ndarray                  # goes to bank 2 and 3
    outputs: int
    exp: int                           # scale of the weights in the totals
    layer: Layer


X_AT, Y_AT, W_AT, PROGRAM = 0, 1024, 2048, 4092


class OnNPU:
    """Matrix products on the golden model (or whatever `run` is), and what they cost"""
    X_ROOM = 3                         # stories may differ by 2**3 in scale before they lose bits

    def __init__(self, model, fmt, run=golden.run):
        self.dtype, self.run = FORMATS[fmt], run
        self.clocks = self.bytes_in = self.bytes_out = self.products = 0
        self.parts = {name: self._compile(w.astype(np.float64)) for name, w in model.matrices().items()}
        self.weight_bytes = sum(8 * len(p.words) for ps in self.parts.values() for p in ps)

    def _compile(self, w):
        inputs = w.shape[1]
        w = np.pad(w, ((0, -len(w) % LANES), (0, 0)))
        for room in range(7, -1, -1):                              # as much range as the totals can hold
            codes, e, ref = block_scales(w, self.dtype, room)
            size = np.abs(F.decode(codes, self.dtype)) * _spread(e - ref, inputs)
            if size.sum(1).max() * 128 * 2**self.X_ROOM < 2 ** (F.ACC_BITS - 1):
                break
        else:
            raise ValueError("totals could overflow")
        scales = e + MX_ELEMENT[self.dtype] + F.SCALE_BIAS
        groups = []
        for g in range(0, len(w), LANES):
            rows = _with_scales(codes[g:g + 8], scales[g:g + 8], F.is4(self.dtype))
            params = [np.frombuffer((8 * plane << 32).to_bytes(8, "little"), np.uint8) for plane in range(4) for _ in range(8)]
            groups.append(_pack(rows + params))
        fit = min((PROGRAM - W_AT) // len(groups[0]), 1024 // 32)
        blocks = e.shape[1]
        return [Part(np.concatenate(groups[i:i + fit]), LANES * len(groups[i:i + fit]), ref, Layer(
                    a_type=F.INT8, w_type=self.dtype, o_type=F.RAW, a_mx=1, w_mx=1, last=1, drains=4,
                    w_ref=ref + MX_ELEMENT[self.dtype] + F.SCALE_BIAS, a_base=X_AT, w_base=W_AT, o_base=Y_AT,
                    a_pix=inputs + blocks, a_row=inputs + blocks, a_rows=inputs + blocks,
                    n_c=inputs, n_grp=len(groups[i:i + fit])))
                for i in range(0, len(groups), fit)]

    def image(self, part, x):
        """Memory for one part, x [story, inputs] -> memory, scale of the totals"""
        codes, e, ref = block_scales(x, F.INT8, self.X_ROOM)
        rows = _pack(_with_scales(codes, e + MX_ELEMENT[F.INT8] + F.SCALE_BIAS, False))
        part.layer.a_ref = ref + MX_ELEMENT[F.INT8] + F.SCALE_BIAS
        mem = np.zeros(4096, np.uint64)
        mem[X_AT:X_AT + len(rows)] = rows
        mem[W_AT:W_AT + len(part.words)] = part.words
        mem[PROGRAM:] = np.array(part.layer.pack(), np.uint64)
        return mem, len(rows), F.unit(self.dtype) * 2.0 ** (ref + part.exp)

    def __call__(self, name, x):
        out = []
        for i, part in enumerate(self.parts[name]):
            mem, x_words, scale = self.image(part, x)
            res = self.run(mem, PROGRAM)
            assert not (res.overflow or res.too_big)
            n = part.outputs
            totals = mem[Y_AT:Y_AT + 4 * n].view(np.uint8).reshape(4 * n, 8).T       # [story, word]
            out.append(raw_totals(totals) * scale)
            self.clocks += res.cycles
            self.products += LANES * n * x.shape[1]
            self.bytes_in += 8 * (len(part.words) + 4 + (x_words if i == 0 else 0)) + 13
            self.bytes_out += 8 * 4 * n
        outputs = {"words": 512}.get(name)
        return np.concatenate(out, 1)[:, :outputs]


# ---- Try it ----

def write(model, product, steps, pick):
    """8 stories. pick(step, scores) chooses the words. -> tokens [story, step], scores"""
    writer, now = Writer(model, product), np.ones(LANES, int)
    tokens, scores = [], []
    for t in range(steps):
        s = writer.step(now)
        now = pick(t, s)
        tokens.append(now)
        scores.append(s)
    return np.stack(tokens, 1), np.stack(scores, 1)


def main():
    folder = pathlib.Path(sys.argv[1])
    steps = int(sys.argv[2]) if len(sys.argv) > 2 else 256
    model = Model(folder / "stories260K.bin")
    words = Words(folder / "tok512.bin", model.vocab)

    greedy, _ = write(model, in_float(model), steps, lambda t, s: s.argmax(1))
    print("Floating point, most likely word each time:\n ", words.text(greedy[0].tolist()), "\n")

    # 8 stories drawn from the model itself. How surprised is each version by them?
    rng = np.random.default_rng(1)
    drawn, reference = write(model, in_float(model), steps,
                             lambda t, s: np.array([rng.choice(model.vocab, p=_softmax(row)) for row in s]))
    p = _softmax(reference)

    def loss(scores):
        q = np.log(_softmax(scores))
        return float(-np.take_along_axis(q, drawn[..., None], 2).mean()), float((p * (np.log(p) - q)).sum(-1).mean())

    results = {"float": {"loss": loss(reference)[0]}}
    print("float", results["float"])
    for fmt in FORMATS:
        npu = OnNPU(model, fmt)
        _, scores = write(model, npu, steps, lambda t, s: drawn[:, t])
        nats, extra = loss(scores)
        results[fmt] = {
            "loss": nats, "kl_from_float": extra,
            "same_first_choice": 100 * float((scores.argmax(-1) == reference.argmax(-1)).mean()),
            "weight_bytes": npu.weight_bytes, "clocks_per_step": npu.clocks // steps,
            "products_per_step": npu.products // steps,
            "bytes_in_per_step": npu.bytes_in // steps, "bytes_out_per_step": npu.bytes_out // steps,
        }
        print(fmt, results[fmt], flush=True)
        story, _ = write(model, OnNPU(model, fmt), min(steps, 100), lambda t, s: s.argmax(1))
        print("  ", words.text(story[0].tolist()), "\n", flush=True)
    (folder / "results.json").write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main()
