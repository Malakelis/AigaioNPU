# Host-side MXINT8 helpers for AigaioNPU.
# Turns float matrices into MXINT8 blocks (OCP MX v1.0: INT8 elements with an
# implicit 2^-6 scale, one shared E8M0 exponent per 32 elements) and into the
# byte stream + 2-bit exponent offsets the chip wants.
# SPDX-License-Identifier: Apache-2.0
import math

BLOCK = 32       # OCP MX block size
ELEM_FRAC = 6    # INT8 element = int / 2^6
MAX_SH = 3       # 2-bit offset on chip


def quantize_block(vals):
    """floats -> (shared_exp, [int8]); value ~= int * 2^(shared_exp - 6)."""
    amax = max(abs(v) for v in vals)
    if amax == 0:
        return 0, [0] * len(vals)
    e = math.floor(math.log2(amax))          # OCP: emax of the INT8 element is 0
    e = max(-127, min(127, e))               # E8M0 range (bias 127)
    scale = 2.0 ** (e - ELEM_FRAC)
    q = [max(-127, min(127, round(v / scale))) for v in vals]
    return e, q


def dequant_block(e, q):
    return [x * 2.0 ** (e - ELEM_FRAC) for x in q]


def _fit_window(exps, ints_per_block):
    """Pick a reference exponent per operand vector so offsets fit in 0..MAX_SH.
    All-zero blocks have no meaningful exponent (quantize_block gives them a placeholder 0),
    so they are ignored when choosing the window and simply get offset 0.
    Nonzero blocks more than MAX_SH below the largest are requantized down (ints shifted
    right with rounding) to fit the window.
    Returns (ref, offsets, ints_per_block)."""
    nonzero = [e for e, q in zip(exps, ints_per_block) if any(q)]
    if not nonzero:
        return 0, [0] * len(exps), list(ints_per_block)
    hi, lo = max(nonzero), min(nonzero)
    ref = lo if hi - lo <= MAX_SH else hi - MAX_SH
    offs, out = [], []
    for e, q in zip(exps, ints_per_block):
        if not any(q):
            offs.append(0)
            out.append(q)
        elif e >= ref:
            offs.append(e - ref)
            out.append(q)
        else:
            d = ref - e
            offs.append(0)
            out.append([int(math.floor(x / 2 ** d + 0.5)) for x in q])
    return ref, offs, out


def to_mx_vector(vec):
    """float vector (len K) -> (ref, per-element ints, per-element offsets)."""
    blocks = [vec[i:i + BLOCK] for i in range(0, len(vec), BLOCK)]
    qb = [quantize_block(b) for b in blocks]
    ref, offs, ints = _fit_window([e for e, _ in qb], [q for _, q in qb])
    flat_q, flat_s = [], []
    for o, q in zip(offs, ints):
        flat_q += q
        flat_s += [o] * len(q)
    return ref, flat_q, flat_s


def prepare_matmul(A, W):
    """A: 2xK floats (rows), W: Kx2 floats (columns). MX blocks run along K."""
    K = len(A[0])
    rows = [to_mx_vector(A[i]) for i in range(2)]
    cols = [to_mx_vector([W[k][j] for k in range(K)]) for j in range(2)]
    return rows, cols


def chip_expected_acc(rows, cols):
    """Bit-exact integer the chip should hold in each PE."""
    return [[sum((ra[1][k] * cw[1][k]) << (ra[2][k] + cw[2][k])
                 for k in range(len(ra[1])))
             for cw in cols] for ra in rows]


def decode_vector(ref, ints, offs):
    """Real values the chip is actually fed: int * 2^(ref + offset - 6)."""
    return [q * 2.0 ** (ref + o - ELEM_FRAC) for q, o in zip(ints, offs)]


def acc_to_float(acc, ref_a, ref_w):
    return acc * 2.0 ** (ref_a + ref_w - 2 * ELEM_FRAC)


def sh_byte(a0, a1, w0, w1):
    return (a0 & 3) | ((a1 & 3) << 2) | ((w0 & 3) << 4) | ((w1 & 3) << 6)
