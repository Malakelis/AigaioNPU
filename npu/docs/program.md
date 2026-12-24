<!-- SPDX-FileCopyrightText: 2026 Anthony Georgis -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# How to program AigaioNPU 8x8

A program is a chain of layers in the chip's memory. The host writes the program, the weights
and the input, sends one RUN command and reads the result. `model/compiler.py` writes programs
for you. This page is what it, the Verilog and the golden model (`model/golden.py`) agree on.

## Memory

32 KB: 4096 words of 64 bits in four banks of 1024. A word is 8 bytes, byte 0 in the low bits.

In every clock the chip can read activations and weights and write outputs. A bank has one port,
so **these three must be in different banks** while a layer runs. The fourth bank is free for the
host. If two of them meet in a bank, the result is wrong and the `clash` flag is set.

| Stream | One word is |
|---|---|
| Activations | one channel (or two 4-bit channels) for 8 lanes, byte *i* for lane *i* |
| Weights | one weight (or two 4-bit weights) for 8 output channels, byte *j* for column *j* |
| Outputs | one output channel (or two 4-bit channels) for 8 lanes |

Outputs have the layout of activations, so a layer can read what the previous one wrote.

## Number formats

| Code | Name | Values |
|---|---|---|
| 0 | INT8 | -128 ... 127 |
| 1 | UINT8 | 0 ... 255 (activations and outputs) |
| 2 | RAW | low byte of the shifted total, no saturation (outputs only) |
| 4 | INT4 | -8 ... 7 |
| 5 | UINT4 | 0 ... 15 |
| 6 | FP4 | 0, 0.5, 1, 1.5, 2, 3, 4, 6 and negatives (OCP MX E2M1) |

Two 4-bit elements share a byte, the first one in the low half. The array computes with integers.
FP4 elements count in halves there: 1.5 is 3.

| Activations | Weights | Multiplications per clock |
|---|---|---|
| 8-bit | INT8 | 64 |
| 8-bit | INT4, FP4 | 64, at half the weight storage |
| 4-bit | INT4, UINT4, FP4 | 128 |

## MX blocks

With `a_mx` or `w_mx` set, every 32 elements along the channels share a scale. The scales come
first: one word with a scale byte per lane (or column), then the elements of the block. At the
start of every pixel a new block begins.

A scale byte `e` is OCP E8M0 and means 2^(e - 127). The layer has a reference `a_ref` and `w_ref`.
A block is shifted left by `e - ref`:

- 0 to 7: used as it is
- below 0: the block counts as zero
- above 7: not possible, sets the `too_big` flag

## Images

An image is cut into 8 vertical strips, one per lane, so its width is 8 times `strip`. A kernel
that hangs over the edge of a strip takes its pixels from the neighbour lane. Outside the image
all activations are zero.

The word of row `y`, strip column `x`, channel word `c` is at `start + y * a_row + x * a_pix + c`.

A matrix is an image with `strip` 1: 8 matrix rows per image row, matrix columns as channels.

## One layer

```
for y in 0 ... n_y - 1                     output row
  for x in 0 ... n_x - 1                   output column within the strip
    for g in 0 ... n_grp - 1               8 output channels: one pass of the array
      for ky, for kx                       kernel position
        for c in 0 ... n_c - 1             total[lane][column] += activation[lane] * weight[column]
      for p in 0 ... 8 * drains - 1        output[lane] = round((total[lane][p % 8] + bias) >> shift)
```

Weights are read in exactly this order. With MX there is a scale word before every 32 elements.
Each group ends with its `8 * drains` parameter words. With 8-bit activations and 4-bit weights a
word lasts two beats, and an odd last one is used up. After the last group the weights start
again from `w_base` for the next pixel.

Outputs are written one after the other from `o_base`.

### Layer words

Four words. *n - 1* means that the field holds the count minus one. Unused bits are ignored.

| Word | Bits | Field | |
|---|---|---|---|
| 0 | 2:0, 5:3, 8:6 | `a_type`, `w_type`, `o_type` | number formats |
| 0 | 9, 10 | `a_mx`, `w_mx` | block scales present |
| 0 | 11 | `w_keep` | same weights for every kernel position (pooling) |
| 0 | 12 | `last` | the program ends after this layer |
| 0 | 15:14 | `drains` | *n - 1*, read the columns this many times |
| 0 | 23:16, 31:24 | `a_ref`, `w_ref` | reference scales |
| 0 | 43:32, 55:44 | `w_base`, `o_base` | addresses |
| 1 | 11:0 | `a_base` | strip column 0 of the first kernel row (before the image, with padding) |
| 1 | 23:12 | `a_pix` | step from pixel to pixel |
| 1 | 35:24 | `a_row` | step from kernel row to kernel row |
| 1 | 47:36 | `a_rows` | step from output row to output row |
| 1 | 59:48 | `a_grp` | step from group to group, 0 if every output sees every channel |
| 2 | 9:0 | `n_c` | *n - 1*, beats per pixel: channels, or channel pairs with 4-bit activations |
| 2 | 15:10, 21:16 | `n_kx`, `n_ky` | *n - 1*, kernel size |
| 2 | 28:22 | `n_grp` | *n - 1*, groups of 8 output channels |
| 2 | 34:29, 44:35 | `n_x`, `n_y` | *n - 1*, output size per strip |
| 3 | 5:0, 15:6 | `strip`, `height` | *n - 1*, input size per strip |
| 3 | 17:16, 19:18 | `sx`, `sy` | strides, 1 to 3 |
| 3 | 30:20 | `y_first` | row of the first kernel row, signed: minus the padding |
| 3 | 42:31 | `x_off` | first kernel column: `x_col * a_pix` |
| 3 | 48:43, 52:49 | `x_col`, `x_lane` | its strip column, and its lane shift (signed) |

### Parameter words

Bits 27:0 are the bias (signed), bits 36:32 the shift. To round to nearest, add half of the last
kept bit, 2^(shift - 1), to the bias. FP4 outputs are the exception: they want the shifted total in
quarters and no rounding constant.

With 4-bit activations every total is 16 times larger than the sum of products. Take that off with
the shift.

RAW outputs with `drains` = 4 and shifts 0, 8, 16, 24 give the full 28-bit totals, byte by byte (sign-extended to 32 bits).

## Run time

The chip never waits, so the clocks are known before it starts:

```
program = sum over layers (15 + passes * (kernel positions * (n_c + scale words) + 8 * drains))
passes  = n_y * n_x * n_grp
```

The status reply contains the count of the last program. It must equal this sum.

## Rules for the software

- The three streams of a layer are in different banks. Nothing overwrites the program.
- No total may exceed 28 bits: 4096 of the largest 8-bit products still fit. The compiler checks
  this from the weights.
- Kernels stay within columns `-8 * strip` to `8 * strip - 1`.
- UINT8 is for activations, not for weights.

## Host port

Bytes with valid/ready in both directions. Numbers are low byte first.

| Command | Then | |
|---|---|---|
| `01` | address (2), words (2), data | write memory |
| `02` | address (2), words (2) | read memory |
| `03` | address (2) | run the program at this address, after the current one |
| `04` | | wait until it is done, then reply with the status |
| `05` | | reply with the status now |

Other bytes are ignored. The status is 8 bytes: flags (bit 0 busy, bit 1 `clash`, bit 2 `too_big`),
`88` hex, two zeros, and the clocks of the last program (4 bytes).

Memory can be read and written while a program runs, for example to load the next weights. The
host waits while its bank is in use. The bank with the weights is in use in every clock of a layer,
so an access there waits for the end of the layer.
