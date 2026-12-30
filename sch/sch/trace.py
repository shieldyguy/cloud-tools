# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch trace: the drawn path of each net, as text, from the written file.

    sch trace NAME.kicad_sch            every net
    sch trace NAME.kicad_sch TRI HYST   these nets

One line per wire: where it starts, each segment as grids and a
direction, where it ends — a pin (with its tip), a flag of the net's
name, or a join onto another wire. Pins of the net that no wire
touches are listed last. A cross-check of the picture, not a
substitute for looking at it: the tiles catch what text cannot.
"""
from __future__ import annotations

from .model import GRID


def _end(e, sc) -> str:
    if e[0] == "pin":
        t = sc.tips.get((e[1], e[2]))
        return f"{e[1]}.{e[2]}" + (f" tip ({t[0]:.2f}, {t[1]:.2f})" if t else "")
    if e[0] == "port":
        return f"flag {e[1]}"
    if e[0] == "wire":
        return f"wire {e[1]}"
    return "open end"


def _segments(pts) -> str:
    out = []
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        dx, dy = x2 - x1, y2 - y1
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            continue
        if abs(dx) >= abs(dy):
            out.append(f"{abs(dx) / GRID:g} {'right' if dx > 0 else 'left'}")
        else:
            out.append(f"{abs(dy) / GRID:g} {'up' if dy > 0 else 'down'}")
    return ", ".join(out) if out else "0"


def trace(sc, nets: dict, names: list[str] | None = None) -> str:
    """`sc` and `nets` from check.read. Grids are 2.54 mm."""
    lines = []
    for name in (names or sorted(sc.trace)):
        wires = sc.trace.get(name)
        if wires is None:
            lines.append(f"{name}: not in the file")
            continue
        lines.append(f"{name}")
        touched = set()
        for wid, pts, e1, e2 in sorted(wires):
            for e in (e1, e2):
                if e[0] == "pin":
                    touched.add((e[1], e[2]))
            x, y = pts[0]
            lines.append(f"  wire {wid}: {_end(e1, sc)}")
            lines.append(f"    -> {_segments(pts)}  ({len(pts) - 1} segment{'s' if len(pts) != 2 else ''})  -> {_end(e2, sc)}")
        for ref, num in sorted(nets.get(name, set()) - touched):
            t = sc.tips.get((ref, num))
            lines.append(f"  {ref}.{num}: no wire" + (f", tip ({t[0]:.2f}, {t[1]:.2f})" if t else ""))
    return "\n".join(lines)
