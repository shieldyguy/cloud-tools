# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Drawing geometry the sheet writers share.

`arc_centre` turns an arc given by its two ends, its radius and its
direction into a centre and a pair of angles; `junctions` finds the
points of a Layout where a dot belongs -- a wire ending on another
wire, or any point three or more connections share.
"""
from __future__ import annotations

import math

from .model import Layout


def arc_centre(x1, y1, x2, y2, r, large, ccw):
    """Centre and start/end angles (degrees, drawn counter-clockwise
    from start to end) of the arc from (x1,y1) to (x2,y2), Y up. Of the
    two centres the chord allows, the one whose sweep in the asked
    direction is the long way round iff `large`."""
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    dx, dy = x2 - x1, y2 - y1
    d = math.hypot(dx, dy)
    if d < 1e-9:
        return mx, my, 0.0, 360.0
    r = max(r, d / 2)
    h = math.sqrt(max(r * r - (d / 2) ** 2, 0.0))
    nx, ny = -dy / d, dx / d
    for sgn in (1, -1):
        cx, cy = mx + sgn * h * nx, my + sgn * h * ny
        a1 = math.degrees(math.atan2(y1 - cy, x1 - cx)) % 360
        a2 = math.degrees(math.atan2(y2 - cy, x2 - cx)) % 360
        s, e = (a1, a2) if ccw else (a2, a1)
        span = (e - s) % 360
        if (span > 180) == bool(large) or h < 1e-9:
            return cx, cy, s, e
    return cx, cy, s, e


def junctions(layout: Layout) -> list[tuple[float, float]]:
    """Sheet-mm points of one net where three or more ways out meet: each
    direction a wire leaves the point by, a placed pin as the way into its
    part, a port a wire ends on as one. A wire ending on another wire's
    middle is a tee (three ways); a wire ending on another's end is a
    corner (two ways) and takes no dot.
    Counted by wire ends alone, a run ending on a foot whose own run
    leaves it, or two wires meeting at a pin tip, drew a T with no dot
    (can-port rewired: CANL at R3.2 and R4.2, SPLIT at R1.2 and R2.2).
    Dotting every wire end that names a wire put a dot on a run split in
    two at its bend (lt3092-basic-source under U1's OUT) and on a tip one
    wire leaves (lt3092-remote-temp at R1.2). A corner lying along
    another wire of its net is three ways out of one point
    (powerin-protected-rail: Q1.5's run up the drain column over D3's)."""
    def sgn(d: float) -> int:
        d = round(d, 3)
        return (d > 0) - (d < 0)

    # each placed pin is one way out of its tip, the way into the part: a
    # wire run back along the pin is that way again, not another (+VS on
    # U1.7's tip and a wire laid over the pin, ad620-ac-coupled-input)
    tips: dict[tuple[float, float], set] = {}
    pin_dir = getattr(layout, "pin_dir", None)  # a hand-built layout in a test has none
    for ref in layout.placements:
        # a stack is one drawn pin (sch/pinstack.py), so it counts as one
        # tip: a receptacle's four VBUS pads counted four and put a dot on
        # the pin with one wire on it (usb-c-input)
        sym = layout.circuit.parts[ref].comp.symbol
        stacks = getattr(sym, "stacks", None)     # a hand-built symbol in a test has none
        behind = {n for g in stacks() for n in g[1:]} if callable(stacks) else set()
        for q in sym.pins:
            if q.number in behind:
                continue
            tx, ty = layout.pin_tip(ref, q.number)
            key = (round(tx, 3), round(ty, 3))
            if callable(pin_dir):
                dx, dy = pin_dir(ref, q.number)
                way = (sgn(-dx), sgn(-dy))
            else:
                way = ("pin", ref, q.number)
            tips.setdefault(key, set()).add(way)
    # a flag or a power symbol a wire ends on is one way out too, its own
    # stub: VCC2's symbol standing on the run from U1.6 on to C2 is a tee
    # (74lvc1t45-bidirectional), the run's two wires along one line. Two
    # ports on one point draw as one symbol and count one: a crystal's two
    # grounds on one spot (5p49v6965-crystal) are one stub, not a tee
    ports = {(round(pt[0], 3), round(pt[1], 3))
             for w in layout.wires for end, pt in ((w.end1, w.points[0]), (w.end2, w.points[-1]))
             if end[0] == "port"}
    segs: dict[str, list] = {}
    for w in layout.wires:
        for a, b in zip(w.points, w.points[1:]):
            if abs(a[0] - b[0]) > 1e-6 or abs(a[1] - b[1]) > 1e-6:
                segs.setdefault(w.net, []).append((a, b))

    pts = set()
    for w in layout.wires:
        for v in w.points:
            key = (round(v[0], 3), round(v[1], 3))
            if key in pts:
                continue
            ways = set()
            for a, b in segs.get(w.net, ()):
                for p, q in ((a, b), (b, a)):
                    if abs(p[0] - v[0]) < 1e-3 and abs(p[1] - v[1]) < 1e-3:
                        ways.add((sgn(q[0] - p[0]), sgn(q[1] - p[1])))
                horiz = abs(a[1] - b[1]) < 1e-6
                vert = abs(a[0] - b[0]) < 1e-6
                if not (horiz or vert):
                    continue
                lo, hi = sorted((a[0], b[0]) if horiz else (a[1], b[1]))
                along, across = (v[0], v[1] - a[1]) if horiz else (v[1], v[0] - a[0])
                if abs(across) < 1e-3 and lo + 1e-3 < along < hi - 1e-3:
                    ways.update(((1, 0), (-1, 0)) if horiz else ((0, 1), (0, -1)))
            if len(ways | tips.get(key, set())) + (key in ports) >= 3:
                pts.add(key)
    return sorted(pts)


