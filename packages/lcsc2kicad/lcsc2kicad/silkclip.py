# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Silk cut back off exposed pads: a footprint's silk lines, arcs, circles,
rectangles and open polygons, each with every stretch that would print on a
pad's mask opening taken out, the rest kept as it was drawn.

One rule for the library and the board. The writer (writers/kicad.py) clips
a footprint's silk off its own pads when it files one (EasyEDA draws the
outline of a USB-C shell straight across its shell pads, J2 on the dock,
TYPE-C_16PIN_2MD(073)); `pcb silk BOARD --trim` clips each part's silk off
every pad on the board, its neighbours' too (a 0603 tucked against a QFN,
its outline over the QFN's pads, C22 on the dock). `check` says the same
without writing: the library check (`parts library check`) and `pcb drc`'s
tally read it.

The clearance: a silk stroke's edge CLEAR (0.1 mm, pcb's label placer's
labels.CLEAR, ink to any hard obstacle) off the pad's mask opening: the pad
grown by its own solder_mask_margin, else the footprint's, else the
board's pad_to_mask_clearance (0 in a library). A pad with no mask opening
on the silk's side (bare copper under mask) is no obstacle. A pad is taken
as its convex hull, so a rounded corner counts as square: the cut is never
short. Filled silk (a pin-1 triangle, a filled polygon) is never cut; it is
reported as `filled`. A piece left shorter than MIN_PIECE is dropped:
it would print as a dot.

Frames. A board footprint's children are in its own frame, unturned (back
parts already mirrored); a point's place on the page is anchor + R(rot) . p
with R taking (x, y) to (x cos + y sin, -x sin + y cos) (KiCad, Y down). A
pad's own angle in a board file carries the footprint's turn
(pcb/pcb/fpgeom.py says the same). A library footprint is its own page.
Stdlib only, as sx is."""
from __future__ import annotations

import math

CLEAR = 0.1             # mm, silk ink off a mask opening: pcb's labels.CLEAR, the label placer's ink to a hard obstacle
MIN_PIECE = 0.2         # mm: a cut piece shorter than this would print as a dot, and is dropped
STEP = 0.01             # mm between samples along a stroke; each crossing is then found by bisection
SILK = {"F.SilkS": "F", "F.Silkscreen": "F", "B.SilkS": "B", "B.Silkscreen": "B"}
SHAPES = ("fp_line", "fp_arc", "fp_circle", "fp_rect", "fp_poly")


# ---------------------------------------------------------------- reading

def _kid(n, h):
    for k in n[1:]:
        if isinstance(k, list) and k and str(k[0]) == h:
            return k
    return None


def _kids(n, h):
    return [k for k in n[1:] if isinstance(k, list) and k and str(k[0]) == h]


def _nums(n) -> list[float]:
    out = []
    for x in (n[1:] if n else []):
        if isinstance(x, list):
            continue
        try:
            out.append(float(x))
        except (TypeError, ValueError):
            pass
    return out


def _pt(n, h):
    q = _kid(n, h)
    v = _nums(q) if q is not None else []
    return (v[0], v[1]) if len(v) >= 2 else None


def anchor(fp) -> tuple[float, float, float]:
    """(x, y, rot) of a board footprint, 10.0's (at ...) or 10.99's (transform ...); a library footprint (0, 0, 0)."""
    a = _kid(fp, "at")
    if a is not None:
        v = _nums(a) + [0.0, 0.0, 0.0]
        return v[0], v[1], v[2]
    tr = _kid(fp, "transform")
    if tr is not None:
        t = _nums(_kid(tr, "translate")) + [0.0, 0.0]
        r = (_nums(_kid(tr, "rotate")) or [0.0])[0]
        return t[0], t[1], r
    return 0.0, 0.0, 0.0


def turn(x: float, y: float, rot: float) -> tuple[float, float]:
    a = math.radians(rot)
    c, s = math.cos(a), math.sin(a)
    return x * c + y * s, -x * s + y * c


def to_page(fp, pts):
    ax, ay, r = anchor(fp)
    return [(ax + dx, ay + dy) for dx, dy in (turn(x, y, r) for x, y in pts)]


def to_local(fp, pts):
    ax, ay, r = anchor(fp)
    return [turn(x - ax, y - ay, -r) for x, y in pts]


def stroke_width(n) -> float:
    st = _kid(n, "stroke")
    w = _kid(st, "width") if st is not None else _kid(n, "width")
    v = _nums(w) if w is not None else []
    return v[0] if v else 0.0


def filled(n) -> bool:
    f = _kid(n, "fill")
    return f is not None and len(f) > 1 and str(f[1]) in ("yes", "solid")


def layer(n) -> str:
    ly = _kid(n, "layer")
    return str(ly[1]) if ly is not None and len(ly) > 1 else ""


def ref_of(fp) -> str:
    for p in _kids(fp, "property"):
        if len(p) > 2 and str(p[1]) == "Reference":
            return str(p[2])
    for t in _kids(fp, "fp_text"):
        if len(t) > 2 and str(t[1]) == "reference":
            return str(t[2])
    return "?"


# ---------------------------------------------------------------- pads

def _hull(pts):
    pts = sorted(set((round(x, 6), round(y, 6)) for x, y in pts))
    if len(pts) <= 2:
        return pts

    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]
    return half(pts) + half(pts[::-1])


def _ring(cx, cy, r, n=32):
    R = r / math.cos(math.pi / n)                  # circumscribed: the hull is never inside the true round
    return [(cx + R * math.cos(2 * math.pi * i / n), cy + R * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _pad_own(p) -> tuple[list, float]:
    """The pad's copper in its own frame (centre at 0, unturned) as points whose hull it is, and any
    extra reach (a custom pad's primitive strokes)."""
    shape = str(p[3]) if len(p) > 3 else "rect"
    sz = _nums(_kid(p, "size")) + [0.0, 0.0]
    w, h = sz[0], sz[1]
    if shape == "circle":
        return _ring(0, 0, w / 2), 0.0
    if shape == "oval":
        r = min(w, h) / 2
        if w >= h:
            return _ring(-(w / 2 - r), 0, r, 16) + _ring(w / 2 - r, 0, r, 16), 0.0
        return _ring(0, -(h / 2 - r), r, 16) + _ring(0, h / 2 - r, r, 16), 0.0
    rect = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    if shape == "trapezoid":
        d = _nums(_kid(p, "rect_delta")) + [0.0, 0.0]
        g = max(abs(d[0]), abs(d[1])) / 2
        rect = [(-w / 2 - g, -h / 2 - g), (w / 2 + g, -h / 2 - g), (w / 2 + g, h / 2 + g), (-w / 2 - g, h / 2 + g)]
    if shape != "custom":
        return rect, 0.0
    op = _kid(p, "options")
    anc = _kid(op, "anchor") if op is not None else None
    pts, extra = list(rect if anc is not None and len(anc) > 1 and str(anc[1]) == "rect" else _ring(0, 0, w / 2, 16)), 0.0
    prim = _kid(p, "primitives")
    for g in (_kids(prim, "gr_poly") + _kids(prim, "gr_line") + _kids(prim, "gr_arc") + _kids(prim, "gr_rect")) if prim else []:
        for k in ("start", "mid", "end"):
            q = _pt(g, k)
            if q:
                pts.append(q)
        for xy in (_kids(_kid(g, "pts"), "xy") if _kid(g, "pts") is not None else []):
            v = _nums(xy)
            pts.append((v[0], v[1]))
        extra = max(extra, stroke_width(g) / 2)
    for g in _kids(prim, "gr_circle") if prim else []:
        c, e = _pt(g, "center"), _pt(g, "end")
        if c and e:
            pts += _ring(c[0], c[1], math.dist(c, e) + stroke_width(g) / 2, 16)
    return pts, extra


def _mask_sides(p) -> set[str]:
    ly = _kid(p, "layers")
    L = {str(s) for s in (ly[1:] if ly else []) if not isinstance(s, list)}
    out = set()
    if "*.Mask" in L or "F&B.Mask" in L:
        out |= {"F", "B"}
    if "F.Mask" in L:
        out.add("F")
    if "B.Mask" in L:
        out.add("B")
    return out


def pads(fp, board_mask: float = 0.0, board: bool = True) -> list[dict]:
    """Every pad of a footprint with a mask opening: {num, sides, poly (page frame, or the
    footprint's own for a library footprint), reach (mask margin + extra), box}."""
    _ax, _ay, rot = anchor(fp) if board else (0.0, 0.0, 0.0)
    fpm = _nums(_kid(fp, "solder_mask_margin"))
    out = []
    for p in _kids(fp, "pad"):
        sides = _mask_sides(p)
        if not sides:
            continue
        at = _nums(_kid(p, "at")) + [0.0, 0.0, 0.0]
        own, extra = _pad_own(p)
        a = at[2] - rot                       # the pad's angle in its footprint's frame
        loc = [(at[0] + dx, at[1] + dy) for dx, dy in (turn(x, y, a) for x, y in own)]
        poly = _hull(to_page(fp, loc) if board else loc)
        pm = _nums(_kid(p, "solder_mask_margin"))
        m = pm[0] if pm else (fpm[0] if fpm else board_mask)
        xs, ys = [x for x, _ in poly], [y for _, y in poly]
        out.append({"num": str(p[1]) if len(p) > 1 else "", "sides": sides, "poly": poly, "reach": max(m, 0.0) + extra,
                    "box": (min(xs), min(ys), max(xs), max(ys))})
    return out


# ---------------------------------------------------------------- the cut

def _inside(x, y, poly) -> bool:
    c = False
    n = len(poly)
    for i in range(n):
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            c = not c
    return c


def _dist(x, y, poly) -> float:
    if len(poly) >= 3 and _inside(x, y, poly):
        return 0.0
    best = math.inf
    n = len(poly)
    for i in range(n):
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


class Path:
    """One stroke: a segment or an arc, P(t) for t in [0, 1]."""

    def __init__(self, kind, a, b, c=None, sweep=None, closed=False):
        self.kind, self.closed = kind, closed
        if kind == "line":
            self.a, self.b = a, b
            self.length = math.dist(a, b)
        else:                                   # arc: centre a, radius b, start angle c, sweep (radians)
            self.c, self.r, self.a0, self.sw = a, b, c, sweep
            self.length = abs(sweep) * b

    def at(self, t):
        if self.kind == "line":
            return (self.a[0] + (self.b[0] - self.a[0]) * t, self.a[1] + (self.b[1] - self.a[1]) * t)
        u = self.a0 + self.sw * t
        return (self.c[0] + self.r * math.cos(u), self.c[1] + self.r * math.sin(u))

    def box(self, g):
        if self.kind == "line":
            xs, ys = (self.a[0], self.b[0]), (self.a[1], self.b[1])
        else:
            pts = [self.at(i / 32) for i in range(33)]
            xs, ys = [x for x, _ in pts], [y for _, y in pts]
        return (min(xs) - g, min(ys) - g, max(xs) + g, max(ys) + g)


def _arc3(s, m, e):
    """(centre, radius, start angle, sweep) of the arc through s, m, e; None for three points in line."""
    ax, ay = s
    bx, by = m
    cx, cy = e
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.dist((ux, uy), s)
    a0, am, a1 = (math.atan2(p[1] - uy, p[0] - ux) for p in (s, m, e))
    ccw = (a1 - a0) % (2 * math.pi)
    sweep = ccw if (am - a0) % (2 * math.pi) <= ccw else ccw - 2 * math.pi
    return (ux, uy), r, a0, sweep


def paths(n) -> list[Path] | None:
    """A silk shape's strokes, in its footprint's frame; None for one this cannot cut (a curve, an arc in a polygon)."""
    k = str(n[0])
    if k == "fp_line":
        s, e = _pt(n, "start"), _pt(n, "end")
        return [Path("line", s, e)] if s and e else None
    if k == "fp_arc":
        s, m, e = _pt(n, "start"), _pt(n, "mid"), _pt(n, "end")
        if not (s and m and e):
            return None
        g = _arc3(s, m, e)
        return [Path("line", s, e)] if g is None else [Path("arc", g[0], g[1], g[2], g[3])]
    if k == "fp_circle":
        c, e = _pt(n, "center"), _pt(n, "end")
        if not (c and e):
            return None
        return [Path("arc", c, math.dist(c, e), math.atan2(e[1] - c[1], e[0] - c[0]), 2 * math.pi, closed=True)]
    if k == "fp_rect":
        s, e = _pt(n, "start"), _pt(n, "end")
        if not (s and e):
            return None
        q = [s, (e[0], s[1]), e, (s[0], e[1])]
        return [Path("line", q[i], q[(i + 1) % 4]) for i in range(4)]
    if k == "fp_poly":
        pl = _kid(n, "pts")
        if pl is None or _kids(pl, "arc"):
            return None
        q = [tuple(_nums(xy)[:2]) for xy in _kids(pl, "xy")]
        if len(q) < 2:
            return None
        return [Path("line", q[i], q[(i + 1) % len(q)]) for i in range(len(q) if len(q) > 2 else 1)]
    return None


def _keep(path: Path, obs, half: float, clear: float = CLEAR):
    """(the stretches of t clear of every obstacle, the obstacles touched); obs: (poly, reach, tag, box)."""
    near = []
    for o in obs:
        g = o[1] + half + clear
        bx = path.box(g)
        if bx[0] <= o[3][2] and o[3][0] <= bx[2] and bx[1] <= o[3][3] and o[3][1] <= bx[3]:
            near.append(o)
    if not near:
        return [(0.0, 1.0)], set()
    hit = set()

    def bad(t, note=False):
        x, y = path.at(t)
        out = False
        for poly, reach, tag, _b in near:
            if _dist(x, y, poly) < reach + half + clear - 1e-6:
                if not note:
                    return True
                hit.add(tag)
                out = True
        return out

    n = max(16, int(math.ceil(path.length / STEP)))
    ts = [i / n for i in range(n + 1)]
    flags = [bad(t, note=True) for t in ts]
    if not any(flags):
        return [(0.0, 1.0)], set()

    def edge(t0, t1):                       # t0 clear, t1 not (either order): the crossing between
        for _ in range(30):
            tm = (t0 + t1) / 2
            if bad(tm):
                t1 = tm
            else:
                t0 = tm
        return t0

    keep, start = [], None
    for i, f in enumerate(flags):
        if not f and start is None:
            start = 0.0 if i == 0 else edge(ts[i], ts[i - 1])
        if f and start is not None:
            keep.append((start, edge(ts[i - 1], ts[i])))
            start = None
    if start is not None:
        keep.append((start, 1.0))
    if path.closed and len(keep) > 1 and keep[0][0] == 0.0 and keep[-1][1] == 1.0:
        keep = [(keep[-1][0], keep[0][1] + 1.0)] + keep[1:-1]     # a circle's piece through its start
    keep = [(a, b) for a, b in keep if (b - a) * path.length >= MIN_PIECE]
    return keep, hit


def _r(v: float) -> float:
    return round(v + 0.0, 4)


def _piece(n, kind: str, pts, newid):
    """A new shape from n (its stroke, layer and the rest), drawn through pts, with a new uuid."""
    keep = [c for c in n[1:] if not (isinstance(c, list) and c and str(c[0]) in ("start", "mid", "end", "center", "pts", "uuid", "fill", "tstamp"))]
    geo = [["start", _r(pts[0][0]), _r(pts[0][1])]] + ([["mid", _r(pts[1][0]), _r(pts[1][1])]] if kind == "fp_arc" else []) \
        + [["end", _r(pts[-1][0]), _r(pts[-1][1])]]
    out = [kind] + geo + keep
    if newid is not None:
        out.append(["uuid", newid()])
    return out


def cut(n, obs, newid=None, clear: float = CLEAR):
    """One silk shape against obstacles (poly, reach, tag, box) in its frame:
    (None, set()) clear; (pieces, tags) cut, pieces [] when nothing is left;
    ("filled" | "uncut", tags) touched but not cut (filled, or a shape this does not draw)."""
    half = stroke_width(n) / 2
    ps = paths(n)
    if ps is None:
        if str(n[0]) not in SHAPES:
            return None, set()
        return "uncut", set()                 # an arc inside a polygon, a curve: not cut, and not judged
    if filled(n):
        tags = set()
        for p in ps:
            tags |= _keep(p, obs, half, clear)[1]
        return ("filled", tags) if tags else (None, set())
    pieces, tags, whole = [], set(), True
    cuts = []
    for p in ps:
        k, t = _keep(p, obs, half, clear)
        tags |= t
        whole &= not t
        cuts.append((p, k))
    if whole:
        return None, set()
    for p, k in cuts:
        for a, b in k:
            if p.kind == "line":
                pieces.append(_piece(n, "fp_line", [p.at(a), p.at(b)], newid))
            else:
                pieces.append(_piece(n, "fp_arc", [p.at(a), p.at((a + b) / 2), p.at(b)], newid))
    u = _kid(n, "uuid")
    if pieces and u is not None:                # the first piece keeps the shape's own uuid
        pieces[0] = [c for c in pieces[0] if not (isinstance(c, list) and c and str(c[0]) == "uuid")] + [list(u)]
    return pieces, tags


def silk_shapes(fp):
    """(index, node, side) of each silk shape a footprint draws."""
    return [(i, n, SILK[layer(n)]) for i, n in enumerate(fp) if isinstance(n, list) and n and str(n[0]) in SHAPES
            and layer(n) in SILK]


def clip_footprint(fp, obs_page_by_side, newid=None, board: bool = True, write: bool = True,
                   clear: float = CLEAR) -> list[dict]:
    """Each of fp's silk shapes cut off the obstacles (page frame, per side "F"/"B": (poly, reach, tag, box));
    fp is edited in place when write. One row a shape touched: {kind, tags, fate: cut|gone|filled|uncut}."""
    rows, edits = [], []
    shapes = silk_shapes(fp)
    if not shapes:
        return rows
    for i, n, side in shapes:
        obs = obs_page_by_side.get(side) or []
        if not obs:
            continue
        if board:
            # the obstacles into this footprint's frame, only those near its silk
            loc = []
            for poly, reach, tag, _b in obs:
                q = to_local(fp, poly)
                xs, ys = [x for x, _ in q], [y for _, y in q]
                loc.append((q, reach, tag, (min(xs), min(ys), max(xs), max(ys))))
        else:
            loc = obs
        res, tags = cut(n, loc, newid, clear)
        if res is None:
            continue
        kind = {"fp_line": "line", "fp_arc": "arc", "fp_circle": "circle", "fp_rect": "rectangle", "fp_poly": "polygon"}[str(n[0])]
        if isinstance(res, str):
            if tags:
                rows.append({"kind": kind, "tags": tags, "fate": res})
            continue
        rows.append({"kind": kind, "tags": tags, "fate": "cut" if res else "gone", "pieces": len(res)})
        edits.append((i, res))
    if write:
        for i, res in sorted(edits, key=lambda e: -e[0]):
            fp[i:i + 1] = res
    return rows


def own_obstacles(fp, board_mask: float = 0.0) -> dict:
    """A library footprint's own pads as obstacles in its own frame, per side."""
    out: dict = {}
    for p in pads(fp, board_mask, board=False):
        for s in p["sides"]:
            out.setdefault(s, []).append((p["poly"], p["reach"], p["num"], p["box"]))
    return out


def clip_own(fp, newid=None, write: bool = True, clear: float = CLEAR) -> list[dict]:
    """A library footprint's silk cut off its own pads (the writer's step, and the library check with write=False)."""
    return clip_footprint(fp, own_obstacles(fp), newid, board=False, write=write, clear=clear)


# ---------------------------------------------------------------- the library check

def check_library(pretty, clear: float = CLEAR) -> list[tuple[str, list[dict]]]:
    """Every footprint in a .pretty folder whose silk prints on its own pads: (name, rows), by name.
    Reads only; `parts library check` prints it."""
    from pathlib import Path as _P
    from .sx import parse
    out = []
    for f in sorted(_P(pretty).glob("*.kicad_mod")):
        try:
            fp = parse(f.read_text(encoding="utf-8"))[0]
        except (OSError, UnicodeDecodeError, IndexError):
            continue
        rows = clip_own(fp, write=False, clear=clear)
        if rows:
            out.append((f.stem, rows))
    return out
