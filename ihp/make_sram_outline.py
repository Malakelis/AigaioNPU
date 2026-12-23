#!/usr/bin/env python3
"""Turn a macro's LEF into the outline view that Magic uses as a DRC black box.

The outline has the macro's pins, power straps and blockages, but none of its
internal layout. ihp/config.yaml loads it through MAGIC_DRC_MAGLEFS.

Usage: make_sram_outline.py <macro.lef> <output.mag>

SPDX-License-Identifier: Apache-2.0
"""
import pathlib
import sys

UNITS_PER_UM = 200          # Magic's "magscale 1 2" grid for this process: 5 nm
SKIP = {"Via1", "Via2", "Via3", "Via4"}


def parse(lef):
    """Returns (macro name, (width, height), {magic layer: [rects]})."""
    name = size = layer = None
    in_obs = False
    layers = {}
    to_units = lambda v: round(float(v) * UNITS_PER_UM)
    for line in lef.read_text().splitlines():
        words = line.split("#")[0].split()
        if not words:
            continue
        key = words[0]
        if key == "MACRO":
            name = words[1]
        elif key == "SIZE":
            size = (to_units(words[1]), to_units(words[3]))
        elif key == "OBS":
            in_obs = True
        elif key == "LAYER":
            layer = words[1]
        elif key == "RECT" and layer not in SKIP:
            if not layer.startswith("Metal"):
                raise SystemExit(f"Unexpected layer {layer}")
            magic_layer = ("obsm" if in_obs else "metal") + layer[len("Metal"):]
            layers.setdefault(magic_layer, []).append(tuple(map(to_units, words[1:5])))
    return name, size, layers


def main():
    lef, out = map(pathlib.Path, sys.argv[1:3])
    name, (width, height), layers = parse(lef)
    if out.stem != name:
        raise SystemExit(f"Output must be called {name}.mag: Magic names the cell after the file")
    text = ["magic", "tech ihp-sg13g2", "magscale 1 2", "timestamp 0"]
    for layer in sorted(layers, key=lambda n: (n[-1], n)):
        text.append(f"<< {layer} >>")
        text += ["rect %d %d %d %d" % r for r in layers[layer]]
    text += ["<< properties >>", f"string FIXED_BBOX 0 0 {width} {height}",
             "string LEFclass BLOCK", "string LEFview TRUE", "<< end >>", ""]
    out.write_text("\n".join(text))


if __name__ == "__main__":
    main()
