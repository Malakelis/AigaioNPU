#!/usr/bin/env python3
"""Fail on any Magic DRC error that is not a known one inside one of IHP's SRAMs.

An error is accepted only if its rule is in KNOWN and it lies fully inside an SRAM. The SRAM
positions come from the run itself. Everything else fails, including any other rule inside
an SRAM.

Usage: check_magic_drc.py <LibreLane run folder>

SPDX-License-Identifier: Apache-2.0
"""
import collections
import json
import pathlib
import re
import sys

SIZE = 784.48, 336.46        # um, RM_IHPSG13_1P_1024x64_c2_bm_bist, from its LEF
OVERHANG = 0.3               # its layout sticks out of its outline by up to this much

# Rules on device layers and Via1, where only the SRAM itself has shapes
KNOWN = {
    "V1.c1": "exempted for SRAMs by IHP-Open-PDK pull request 1421",
    "Cnt.c": "KLayout allows less overlap inside SRAMs, see IHP-Open-PDK issue 1024",
    "pSD.i": "left open by IHP-Open-PDK pull request 1421",
}

BOX = re.compile(r"\s*(-?[\d.]+)um\s+(-?[\d.]+)um\s+(-?[\d.]+)um\s+(-?[\d.]+)um\s*$")


def srams(run):
    """Outlines of the SRAMs, from the settings of the run"""
    out = []
    for macro in json.loads((run / "resolved.json").read_text())["MACROS"].values():
        for place in macro["instances"].values():
            x, y = map(float, place["location"])
            w, h = SIZE if place["orientation"] in ("N", "S", "FN", "FS") else SIZE[::-1]
            out.append((x - OVERHANG, y - OVERHANG, x + w + OVERHANG, y + h + OVERHANG))
    return out


def main():
    run = pathlib.Path(sys.argv[1])
    reports = list(run.glob("*-magic-drc/reports/drc*.rpt"))
    if len(reports) != 1:
        raise SystemExit(f"Expected one Magic DRC report, found {len(reports)}")
    text, boxes = reports[0].read_text(), srams(run)
    known, bad, rule = collections.Counter(), collections.Counter(), None
    for line in text.splitlines():
        box = BOX.match(line)
        if box:
            x0, y0, x1, y1 = map(float, box.groups())
            inside = any(x0 >= b[0] and y0 >= b[1] and x1 <= b[2] and y1 <= b[3] for b in boxes)
            name = next((k for k in KNOWN if re.search(rf"\({re.escape(k)}\b", rule)), None)
            if inside and name:
                known[name] += 1
            else:
                bad[rule, "inside an SRAM" if inside else "in our layout"] += 1
        elif line.strip() and not line.startswith("-"):
            rule = line.strip()
    count = re.search(r"COUNT: (\d+)", text)
    if not count or int(count[1]) != sum(known.values()) + sum(bad.values()):
        raise SystemExit("Could not read every error in the report")
    print("| Magic DRC error | Where | Count | |\n|---|---|---|---|")
    for name, n in known.most_common():
        print(f"| {name} | inside the SRAMs | {n} | known: {KNOWN[name]} |")
    for (why, where), n in bad.most_common():
        print(f"| {why} | {where} | {n} | **fails** |")
    print(f"\nMagic DRC: {sum(known.values())} known SRAM errors, {sum(bad.values())} others")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
