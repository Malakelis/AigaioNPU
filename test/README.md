# Testing AigaioNPU

The cocotb tests check the RTL against Python reference models.

- `test/`: full-chip tests through the Tiny Tapeout pins, covering INT8, MXINT8 and INT4 activations: signed arithmetic, random matrices, exponent offsets, precision switching, reset, and result readout.
- `test/pe_mx/`: tests for a single bit-serial processing element.
- `test/array_mx/`: tests for the complete 2x2 systolic array.

Run `make -B` from each directory to run the RTL tests.

For gate-level simulation, copy the hardened netlist to `test/gate_level_netlist.v` and run `make -B GATES=yes`.

View waveforms with `gtkwave tb.fst tb.gtkw` or `surfer tb.fst`.
