# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""The layer description that the sequencer reads: four 64-bit words."""

from dataclasses import dataclass, fields

# name: (word, lowest bit, bits). Counts are stored minus one.
FIELDS = {
    "a_type": (0, 0, 3), "w_type": (0, 3, 3), "o_type": (0, 6, 3), "a_mx": (0, 9, 1), "w_mx": (0, 10, 1),
    "w_keep": (0, 11, 1), "last": (0, 12, 1), "drains": (0, 14, 2), "a_ref": (0, 16, 8), "w_ref": (0, 24, 8),
    "w_base": (0, 32, 12), "o_base": (0, 44, 12),
    "a_base": (1, 0, 12), "a_pix": (1, 12, 12), "a_row": (1, 24, 12), "a_rows": (1, 36, 12), "a_grp": (1, 48, 12),
    "n_c": (2, 0, 10), "n_kx": (2, 10, 6), "n_ky": (2, 16, 6), "n_grp": (2, 22, 7), "n_x": (2, 29, 6), "n_y": (2, 35, 10),
    "strip": (3, 0, 6), "height": (3, 6, 10), "sx": (3, 16, 2), "sy": (3, 18, 2), "y_first": (3, 20, 11),
    "x_off": (3, 31, 12), "x_col": (3, 43, 6), "x_lane": (3, 49, 4),
}
MINUS_ONE = {"drains", "n_c", "n_kx", "n_ky", "n_grp", "n_x", "n_y", "strip", "height"}
SIGNED = {"y_first", "x_lane"}
ADDRESS = {"a_base", "a_pix", "a_row", "a_rows", "a_grp", "w_base", "o_base", "x_off"}   # wrap at 4096


@dataclass
class Layer:
    # Element types and MX block scales
    a_type: int = 0
    w_type: int = 0
    o_type: int = 0
    a_mx: int = 0        # activations have scale words
    w_mx: int = 0        # weights have scale words
    a_ref: int = 0       # scale byte that means "shift by 0"
    w_ref: int = 0
    # Memory (word addresses)
    a_base: int = 0      # pixel column 0 of the first kernel row (before the image with padding)
    w_base: int = 0
    o_base: int = 0
    a_pix: int = 0       # step from pixel to pixel
    a_row: int = 0       # from kernel row to kernel row
    a_rows: int = 0      # from output row to output row
    a_grp: int = 0       # from output group to output group
    # Loops, outermost first
    n_y: int = 1
    n_x: int = 1
    n_grp: int = 1       # groups of 8 output channels
    n_ky: int = 1
    n_kx: int = 1
    n_c: int = 1         # MAC beats per pixel: channels, or pairs of channels in 4-bit mode
    drains: int = 1      # parameter words per group, in eights
    # Image geometry
    strip: int = 1       # pixels per lane
    height: int = 1      # rows
    sx: int = 1          # strides
    sy: int = 1
    y_first: int = 0     # row number of the first kernel row
    x_off: int = 0       # first kernel column: address offset,
    x_col: int = 0       #   column within a strip,
    x_lane: int = 0      #   lane shift
    # Flow
    w_keep: int = 0      # use the same weights for every kernel position
    last: int = 0

    def pack(self):
        words = [0, 0, 0, 0]
        for name, (word, low, bits) in FIELDS.items():
            v = getattr(self, name) - (name in MINUS_ONE)
            if name in ADDRESS:
                v %= 4096
            ok = -(1 << bits - 1) <= v < (1 << bits - 1) if name in SIGNED else 0 <= v < (1 << bits)
            if not ok:
                raise ValueError(f"{name} = {getattr(self, name)} does not fit in {bits} bits")
            words[word] |= (v & ((1 << bits) - 1)) << low
        return words

    @classmethod
    def unpack(cls, words):
        out = {}
        for name, (word, low, bits) in FIELDS.items():
            v = (int(words[word]) >> low) & ((1 << bits) - 1)
            if name in SIGNED and v >> (bits - 1):
                v -= 1 << bits
            out[name] = v + (name in MINUS_ONE)
        return cls(**out)

    @property
    def mode4(self):
        return bool(self.a_type & 4)

    @property
    def wide(self):      # 4-bit weights with 8-bit activations: a weight byte lasts two beats
        return bool(self.w_type & 4) and not self.mode4


assert {f.name for f in fields(Layer)} == set(FIELDS)
