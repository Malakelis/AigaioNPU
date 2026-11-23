<!---
This file is used to generate your project datasheet.
-->

## How it works

AigaioNPU is a 2x2 output-stationary systolic array that multiplies signed INT8 matrices.
Each of the four processing elements (PEs) multiplies an activation by a weight every step and
adds the product into its own 21-bit accumulator. Activations flow right and weights flow down,
so data moves through the array in diagonal waves.

The host loads numbers one byte at a time on `ui[7:0]`. A 3-bit command on `uio[2:0]` says what
the byte is for, and each command runs once when `GO` (`uio[3]`) goes from 0 to 1.

| `uio[2:0]` | Command | Action |
|---|---|---|
| 0 | LOAD_A0 | `ui` -> activation, row 0 |
| 1 | LOAD_A1 | `ui` -> activation, row 1 |
| 2 | LOAD_W0 | `ui` -> weight, column 0 |
| 3 | LOAD_W1 | `ui` -> weight, column 1 |
| 4 | STEP | push the four loaded values into the array |
| 5 | CLEAR | zero all four accumulators |
| 6 | SELECT | `ui[1:0]` = PE (0=PE00, 1=PE01, 2=PE10, 3=PE11), `ui[3:2]` = byte (0=low, 1=mid, 2=high) |

`uo[7:0]` shows the selected byte of the selected PE's result (sign-extended to 24 bits).

## How to test

To compute C = A x W, where A is 2xK and W is Kx2:

1. Send CLEAR.
2. For each k: LOAD_A0 = A[0][k], LOAD_A1 = A[1][k], LOAD_W0 = W[k][0], LOAD_W1 = W[k][1], then STEP.
3. For each PE, SELECT bytes 0, 1 and 2 and read `uo`. Combine them into a signed 24-bit number.

Example: A = [[1, 2], [3, 4]], W = [[5, 6], [7, 8]] gives C = [[19, 22], [43, 50]].

## External hardware

None. The demo board's microcontroller drives the pins.
