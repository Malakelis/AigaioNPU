#!/usr/bin/env python3
"""Fail on any Magic DRC error that is not a known one inside IHP's SRAM.

An error is accepted only if its rule is in KNOWN and it lies fully inside the SRAM.
Everything else fails, including any other rule inside the SRAM.

Usage: check_magic_drc.py <LibreLane run folder>

SPDX-License-Identifier: Apache-2.0
"""
import collections
import pathlib
import re
import sys

# SRAM footprint in um: placed at (130, 28) in config.yaml, 74.87 x 702.83 when upright.
# Its layout overhangs the left edge by 0.225 um.
SRAM = (129.775, 28.0, 204.87, 730.83)

# Rules on device layers and Via1, where only the SRAM itself has shapes
KNOWN = {
    "V1.c1": "exempted for SRAMs by IHP-Open-PDK pull request 1421",
    "Cnt.c": "KLayout allows less overlap inside SRAMs, see IHP-Open-PDK issue 1024",
    "pSD.i": "left open by IHP-Open-PDK pull request 1421",
}

BOX = re.compile(r"\s*(-?[\d.]+)um\s+(-?[\d.]+)um\s+(-?[\d.]+)um\s+(-?[\d.]+)um\s*$")


def main():
    reports = list(pathlib.Path(sys.argv[1]).glob("*-magic-drc/reports/drc.magic.rpt"))
    if len(reports) != 1:
        raise SystemExit(f"Expected one Magic DRC report, found {len(reports)}")
    text = reports[0].read_text()
    known, bad, rule = collections.Counter(), collections.Counter(), None
    for line in text.splitlines():
        box = BOX.match(line)
        if box:
            x0, y0, x1, y1 = map(float, box.groups())
            inside = x0 >= SRAM[0] and y0 >= SRAM[1] and x1 <= SRAM[2] and y1 <= SRAM[3]
            name = next((k for k in KNOWN if re.search(rf"\({re.escape(k)}\b", rule)), None)
            if inside and name:
                known[name] += 1
            else:
                bad[rule, "inside the SRAM" if inside else "in our layout"] += 1
        elif line.strip() and not line.startswith("-"):
            rule = line.strip()
    count = re.search(r"COUNT: (\d+)", text)
    if not count or int(count[1]) != sum(known.values()) + sum(bad.values()):
        raise SystemExit("Could not read every error in the report")
    print("| Magic DRC error | Where | Count | |\n|---|---|---|---|")
    for name, n in known.most_common():
        print(f"| {name} | inside the SRAM | {n} | known: {KNOWN[name]} |")
    for (why, where), n in bad.most_common():
        print(f"| {why} | {where} | {n} | **fails** |")
    print(f"\nMagic DRC: {sum(known.values())} known SRAM errors, {sum(bad.values())} others")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
