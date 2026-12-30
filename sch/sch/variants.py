# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Bake rotation and flip into symbol geometry.

Every orientation a part is used in becomes its own drawing, and the
placed part is that drawing unrotated; kicad_out folds them back onto
one library entry per part, turned by the instance.
"""
from __future__ import annotations

import math

from lcsc2kicad.part import Arc, Circle, ComponentData, Line, Pin, Polyline, Rectangle, Symbol

from .model import S, turn


def _xf(angle: float, hflip: bool):
    c, s = turn(angle)

    def f(x: float, y: float) -> tuple[float, float]:
        # part units (Y down) -> mm Y up -> transform -> back
        mx, my = x * S, -y * S
        if hflip:
            mx = -mx
        rx, ry = mx * c - my * s, mx * s + my * c
        return rx / S, -ry / S
    return f


def _orient(dx: float, dy: float) -> str:
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left"
    return "down" if dy > 0 else "up"


def transform(comp: ComponentData, angle: float, hflip: bool) -> ComponentData:
    if abs(angle) < 1e-9 and not hflip:
        return comp
    f = _xf(angle, hflip)
    sym = comp.symbol
    pins = []
    for p in sym.pins:
        dx, dy = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[p.orientation]
        tx, ty = f(p.x, p.y)
        bx, by = f(p.x - p.length * dx, p.y - p.length * dy)
        pins.append(p.model_copy(update={"x": round(tx, 6), "y": round(ty, 6),
                                         "orientation": _orient(tx - bx, ty - by)}))
    rects = []
    for r in sym.rectangles:
        (x0, y0), (x1, y1) = f(r.x, r.y), f(r.x + r.width, r.y + r.height)
        rects.append(r.model_copy(update={"x": min(x0, x1), "y": min(y0, y1),
                                          "width": abs(x1 - x0), "height": abs(y1 - y0)}))
    lines = []
    for ln in sym.lines:
        (x1, y1), (x2, y2) = f(ln.x1, ln.y1), f(ln.x2, ln.y2)
        lines.append(ln.model_copy(update={"x1": x1, "y1": y1, "x2": x2, "y2": y2}))
    polys = [pl.model_copy(update={"points": [f(x, y) for x, y in pl.points]}) for pl in sym.polylines]
    circles = []
    for c in sym.circles:
        cx, cy = f(c.cx, c.cy)
        circles.append(c.model_copy(update={"cx": cx, "cy": cy}))
    arcs = []
    for a in sym.arcs:
        (sx, sy), (ex, ey) = f(a.start_x, a.start_y), f(a.end_x, a.end_y)
        arcs.append(a.model_copy(update={"start_x": sx, "start_y": sy, "end_x": ex, "end_y": ey,
                                         "sweep": (not a.sweep) if hflip else a.sweep}))
    texts = [t.model_copy(update=dict(zip(("x", "y"), f(t.x, t.y)))) for t in sym.text]
    new_sym = Symbol(pins=pins, rectangles=rects, lines=lines, arcs=arcs, circles=circles, polylines=polys, text=texts)
    return comp.model_copy(update={"symbol": new_sym})


def variant_key(angle: float, hflip: bool) -> str:
    q = int(round(angle / (math.pi / 2))) % 4
    return f"r{q}{'f' if hflip else ''}"
