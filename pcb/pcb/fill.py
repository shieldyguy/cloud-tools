# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A board's pours filled by KiCad, and the filled pieces read back.

`refill` is what `pcb current --refill` and `pcb bus`'s pour check run before they read copper;
`fills` is each filled piece by (net, layer). Kept from pcb returns, the geometric return-path
check now retired: it reported gaps in a plane, not the problems a gap causes.
"""
from __future__ import annotations

from pathlib import Path

CRUMB = 2.0     # mm2: a fill piece smaller is a crumb, not a piece of the pour


def refill(board: Path, out: Path) -> str | None:
    """`board` with every pour filled by KiCad (the pinned build's filler over
    the IPC API; the same polygons as 10.0.6's on pots), written to
    `out`; why not, else None."""
    from .kicad import NO_KIPY, kipy_python, kipy_run
    if kipy_python() is None:
        return NO_KIPY
    r = kipy_run("refill.py", board.resolve(), out.resolve(), writes=out.resolve(), timeout=1800)
    if not out.exists():
        return "refill failed: " + " ".join((r.stderr or r.stdout).strip().splitlines()[-2:])
    return None


def fills(path: Path) -> dict[tuple[str, str], list[list[tuple[float, float]]]]:
    """Every filled pour piece on the board: (net, layer) -> outlines in the
    board frame (KiCad's Y negated). KiCad writes one filled_polygon per piece,
    its holes joined to the outline by slits."""
    from lcsc2kicad import sx
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    table = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    out: dict = {}
    for z in (n for n in doc if isinstance(n, list) and n and n[0] == "zone"):
        if sx.get(z, "keepout") is not None:
            continue
        nn, net = sx.get(z, "net_name"), sx.get(z, "net")
        name = str(nn[1]) if nn is not None and len(nn) > 1 else ""
        if not name and net is not None and len(net) > 1:
            v = net[1]
            name = str(v) if isinstance(v, sx.Str) or not str(v).lstrip("-").isdigit() else table.get(int(v), "")
        for f in (c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"):
            lay = sx.get(f, "layer")
            pts = [(float(q[1]), -float(q[2])) for q in sx.find(sx.get(f, "pts") or [], "xy")]
            if lay is not None and len(pts) >= 3:
                out.setdefault((name, str(lay[1])), []).append(pts)
    return out
