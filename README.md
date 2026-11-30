[![GDS](https://github.com/Malakelis/AigaioNPU/actions/workflows/gds.yaml/badge.svg)](https://github.com/Malakelis/AigaioNPU/actions/workflows/gds.yaml) [![Tests](https://github.com/Malakelis/AigaioNPU/actions/workflows/test.yaml/badge.svg)](https://github.com/Malakelis/AigaioNPU/actions/workflows/test.yaml) [![Docs](https://github.com/Malakelis/AigaioNPU/actions/workflows/docs.yaml/badge.svg)](https://github.com/Malakelis/AigaioNPU/actions/workflows/docs.yaml)

# AigaioNPU

Αιγαίο (Aigaio) is Greek for the Aegean Sea. Computation moves through the systolic array in diagonal waves.

AigaioNPU is a 2x2 output-stationary systolic-array AI accelerator for Tiny Tapeout, written in Verilog for SkyWater SKY130. It supports signed INT8 matrix multiplication, MXINT8 block scaling, and INT4 activations with INT8 weights. The design fits within Tiny Tapeout's 1x2 tile footprint.

## Architecture

```
             W0              W1
              |               |
              v               v
A0 ----->  [PE00] --a-->   [PE01]
              |               |
              w               w
              v               v
A1 ----->  [PE10] --a-->   [PE11]
```

Activations move right, weights move down, and each processing element (PE) keeps its own 28-bit accumulator.

The PEs use bit-serial shift-and-add multiplication instead of full multipliers. This cut cell area by 42% in the original INT8 design (29,387 → 16,980 µm²).

Each PE processes an INT8 activation in 8 clocks, or an INT4 activation in 4. For MXINT8, each operand carries a 2-bit block-exponent offset that shifts its product before accumulation.

## Documentation

- [Datasheet: interface, commands, and how to test](docs/info.md)
- [MXINT8 design notes](docs/mxint8.md)
- [Testing](test/README.md)
