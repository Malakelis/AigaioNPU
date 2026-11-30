# MXINT8 in AigaioNPU

## The format (OCP Microscaling v1.0)
- A block is 32 numbers. Each number is an INT8 element with an implicit scale of 2^-6 (so −2.0 to +1.98).
- Each block shares an E8M0 exponent X that represents a power-of-two scale.
- So value = X · int8 / 64.

## What the chip does
For a 2×2 output-stationary array, the MX blocks run along K (the reduction dimension):
- Row i of A has one shared exponent per 32 elements: EA[i][b]
- Column j of W has one shared exponent per 32 elements: EW[j][b]

Each PE computes

    acc(i,j) = Σ_k ((a_ik · w_kj) << (a_sh_ik + w_sh_kj))

where `a_sh = EA − refA` and `w_sh = EW − refW` are **2-bit exponent offsets** (0..3).
The PE adds the activation and weight exponent offsets to the bit index, then shifts the weight by that combined amount. This widens the possible shift from 0-7 to 0-13.

The host converts back:

    C(i,j) = acc(i,j) · 2^(refA_i + refW_j − 12)

This is the usual block-floating-point flow: integer multiply, apply 2^(EA+EW), wide integer accumulate. The accumulator is the higher-precision fixed-point register, 28 bits wide (sign-extended to 32 bits / 4 bytes on readout).

## Why offsets, not full 8-bit exponents
- Fewer wires: each operand carries 2 extra bits through the array instead of 8, and the accumulator is 28 bits instead of the hundreds of bits a full E8M0 range would need in fixed point.
- Each operand supports four consecutive exponent values using 2-bit offsets (0 ≤ EA − refA ≤ 3). Blocks that fall below this range are requantized by the host to fit the window. This saves hardware at the cost of some precision for the smaller blocks. In INT8 mode (all offsets 0) nothing changes.

**Accumulator width:** with both offsets at 3, the largest product is (-128 × -128) × 2^6 = 2^20. A signed 28-bit accumulator can hold 127 such products without overflowing; the 128th would reach 2^27, one above the maximum 2^27 − 1. That is about four worst-case 32-element blocks.

**Area tradeoff:** 28 bits instead of 32 saves area and was needed to fit the 1x2 tile. The maximum safe reduction length K for real data depends on the operands and how the sum grows.

## Interface (compared to the INT8 version)
- Command 7 `LOAD_SH`: `ui_in = {w1_sh, w0_sh, a1_sh, a0_sh}` (2 bits each). It is staged on STEP together with the data, so it travels with its operands through the skew. Send it once per block, i.e. every 32 STEPs, or whenever an offset changes.
- `SELECT` byte 3 is now valid (28-bit results sign-extended to 32 bits, 4 bytes).
- Reset sets all offsets to 0, so the chip behaves exactly like INT8 mode.

## Files
- `src/aigaio_pe_mx.v`, `src/aigaio_array_mx.v`, `src/tt_um_ageorgis_aigaionpu_mx.v` (the build in `info.yaml`)
- `test/pe_mx/`, `test/array_mx/` (unit tests), `test/test_mx.py` (pin-level), `test/mxint8.py` (host quantizer + golden model)
- The `_bs` (bit-serial INT8) and plain (parallel INT8) files are earlier versions, kept for the area comparison.

## Area notes (1x2 tile, SKY130)

| Implementation | Cell area | Placement utilization | Result |
|---|---|---|---|
| Parallel INT8 | 29,387 µm² | 101.5% | Did not fit |
| Bit-serial INT8 | 16,980 µm² | 59.2% | Passed |
| Initial MXINT8 | 24,950 µm² | 87.3% | Detailed placement failed |
| Optimized MXINT8 (before INT4 mode) | 22,289 µm² | 78.0% | Passed (GDS, precheck, gate-level tests) |
| Final: MXINT8 + INT4 activations | 22,767 µm² | 79.5% | Passed (GDS, precheck, gate-level tests) |

The first MXINT8 implementation used 32-bit accumulators and separate add and subtract paths.
Negating the weight before shifting let each PE use a single accumulator adder, and reducing the
accumulator to 28 bits brought utilization down to 78%. Adding INT4 activation mode afterwards cost about 2% more area (79.5%).

## INT4 activations
`CLEAR` with `ui[0] = 1` makes each beat 4 clocks, with bit 3 of the activation as the sign bit
(INT4 activations x INT8 weights). The same PE handles both precisions, with INT4 using 4-clock
beats instead of 8.
