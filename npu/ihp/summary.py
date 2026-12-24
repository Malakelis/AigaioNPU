#!/usr/bin/env python3
"""Print the main numbers of a layout run as a table.

Usage: summary.py <LibreLane run folder>

SPDX-License-Identifier: Apache-2.0
"""
import json
import pathlib
import sys

CORNERS = {"slow": "nom_slow_1p08V_125C", "typical": "nom_typ_1p20V_25C", "fast": "nom_fast_1p32V_m40C"}
METRICS = [
    ("Die (um2)", "design__die__area"),
    ("Logic cells (um2)", "design__instance__area__stdcell"),
    ("SRAMs (um2)", "design__instance__area__macros"),
    ("Routing DRC errors", "route__drc_errors"),
    ("KLayout DRC errors", "klayout__drc_error__count"),
    ("Magic DRC errors (see check_magic_drc.py)", "magic__drc_error__count"),
    ("Magic illegal overlaps", "magic__illegal_overlap__count"),
    ("LVS errors", "design__lvs_error__count"),
    ("Antenna violations (nets)", "antenna__violating__nets"),
    ("KLayout antenna errors", "klayout__antenna_error__count"),
    ("KLayout density errors", "klayout__density_error__count"),
    ("Power grid violations", "design__power_grid_violation__count"),
    ("KLayout/Magic layout differences", "design__xor_difference__count"),
    ("Max slew violations", "design__max_slew_violation__count"),
    ("Max load violations", "design__max_cap_violation__count"),
] + [(f"{kind} slack, {name} corner (ns)", f"timing__{key}__ws__corner:{corner}")
     for kind, key in (("Setup", "setup"), ("Hold", "hold")) for name, corner in CORNERS.items()]


def main():
    run = pathlib.Path(sys.argv[1])
    states = sorted(run.glob("[0-9]*/state_out.json"), key=lambda p: int(p.parent.name.split("-")[0]))
    if not states:
        raise SystemExit("No steps finished")
    metrics = json.loads(states[-1].read_text()).get("metrics", {})
    print(f"Last step: `{states[-1].parent.name}`\n\n| Metric | Value |\n|---|---|")
    for name, key in METRICS:
        value = metrics.get(key, "not reached")
        print(f"| {name} | {f'{value:.3f}'.rstrip('0').rstrip('.') if isinstance(value, float) else value} |")


if __name__ == "__main__":
    main()
