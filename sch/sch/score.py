# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch score: numbers for how orderly a drawing is, from the written file.

    sch score NAME.kicad_sch

The report is the legal test; these are the drafter's. Lower is better
on every line and none of them fails a build:

    flags     net-flag ends on signal nets (a wire that could not be drawn)
    joins     ground symbols shared between parts: a chip's ground pins on their own
              bus to one symbol cost nothing; a pin on another part's
              ground wire costs one
    snakes    wires with more than two bends
    crossings wire crossings between different nets
    wire      total wire length, in grids
    sheet     extent of everything drawn, in grids, and the area

Compare two placements by these before looking; then look.
"""
from __future__ import annotations

from .model import GRID


def score(sc, power: set[str] = frozenset(), joins: int | None = None) -> dict:
    """`sc` from a sheet read back (its `trace` carries the wire ends).
    `joins` is the builder's own count when it has one
    (route._symbol_or_join), else it is read off the drawing."""
    flags = sum(1 for net, wires in sc.trace.items() if net not in power
                for _, _, e1, e2 in wires for e in (e1, e2) if e[0] == "port")
    if joins is None:
        joins = _joins(sc)
    snakes = sum(1 for _, pts in sc.wires if _bends(pts) > 2)
    length = sum(abs(x2 - x1) + abs(y2 - y1) for _, pts in sc.wires for (x1, y1), (x2, y2) in zip(pts, pts[1:]))
    crossings = _crossings(sc.wires)
    xs, ys = [], []
    for it in sc.items:
        for x1, y1, x2, y2 in it.segs:
            xs += [x1, x2]; ys += [y1, y2]
        for bx, by, tx, ty in it.pins:
            xs += [bx, tx]; ys += [by, ty]
    for _, pts in sc.wires:
        for x, y in pts:
            xs.append(x); ys.append(y)
    w = (max(xs) - min(xs)) / GRID if xs else 0.0
    h = (max(ys) - min(ys)) / GRID if ys else 0.0
    return {"flags": flags, "joins": joins, "snakes": snakes, "crossings": crossings,
            "wire": round(length / GRID, 1), "sheet_w": round(w, 1), "sheet_h": round(h, 1)}


def lines(s: dict) -> list[str]:
    return [f"score:   flags {s['flags']}  joins {s.get('joins', 0)}  snakes {s['snakes']}  crossings {s['crossings']}  "
            f"wire {s['wire']:g} grids  sheet {s['sheet_w']:g} x {s['sheet_h']:g} grids"]


def _joins(sc) -> int:
    """Ground symbols shared between parts. Per ground net, the wires
    are joined into components (a wire end on a pin, a port, another
    wire, or a shared corner), and each component costs the parts it
    holds beyond the ground symbols it holds. A chip's five ground pins
    on one bus to one symbol: one part, one symbol, nothing. Two caps
    on one symbol: one. A chip's bus with a cap joining it: one -- a
    bus is a chip's or a connector's, and a cap comes out horizontally
    and drops to its own ground.


     Until then the
    count was pins minus symbols per net, under a symbol-per-pin rule,
    and every pin-blocks sheet read as a cost (the stepper: 7).

    Not by counting wire ends that land on another wire. A reader splits
    an L into two wires meeting at the corner, and both ends read as
    landing on a wire, so every drop counted as two joins: a build
    reporting 0 and `sch score` reporting 11 on the file that build had
    just written, every other number identical."""
    from .place import kind_of_name
    total = 0
    for net, wires in sc.trace.items():
        if kind_of_name(net) != "gnd":
            continue
        parent: dict = {}
        def find(a):
            while parent.setdefault(a, a) != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a
        def union(a, b):
            parent[find(a)] = find(b)
        corner: dict = {}
        for wi, pts, e1, e2 in wires:
            node = ("wire", wi)
            find(node)
            for e in (e1, e2):
                if e[0] == "pin":
                    union(node, ("pin", e[1], e[2]))
                elif e[0] == "port":
                    union(node, ("port", wi))      # a symbol: the trace names it by net, one per wire end
                elif e[0] == "wire":
                    union(node, ("wire", e[1]))
            for pt in (pts[0], pts[-1]):
                key = (round(pt[0], 2), round(pt[1], 2))
                if key in corner:
                    union(node, corner[key])
                else:
                    corner[key] = node
        comps: dict = {}
        for n in list(parent):
            comps.setdefault(find(n), []).append(n)
        for members in comps.values():
            parts = {m[1] for m in members if m[0] == "pin"}
            syms = sum(1 for m in members if m[0] == "port")
            if parts:
                total += max(0, len(parts) - max(syms, 1)) if syms else len(parts)
    return total


def _bends(pts) -> int:
    n = 0
    for a, b, c in zip(pts, pts[1:], pts[2:]):
        if (b[0] - a[0] == 0) != (c[0] - b[0] == 0):
            n += 1
    return n


def _crossings(wires) -> int:
    """Horizontal segment of one net crossing a vertical segment of another,
    strictly inside both."""
    hs, vs = [], []
    for net, pts in wires:
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if abs(y1 - y2) < 1e-6 and abs(x1 - x2) > 1e-6:
                hs.append((net, min(x1, x2), max(x1, x2), y1))
            elif abs(x1 - x2) < 1e-6 and abs(y1 - y2) > 1e-6:
                vs.append((net, x1, min(y1, y2), max(y1, y2)))
    n = 0
    for hn, hx0, hx1, hy in hs:
        for vn, vx, vy0, vy1 in vs:
            if hn != vn and hx0 + 1e-6 < vx < hx1 - 1e-6 and vy0 + 1e-6 < hy < vy1 - 1e-6:
                n += 1
    return n
