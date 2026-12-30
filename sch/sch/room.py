# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""`room REF SIDE N`: the gap past REF on that side is N grids.

Read on a finished drawing of one tile, whatever placer drew it: the
empty strip between REF and what stands next to it on SIDE is set to N
grids, opened or closed, by moving everything past the strip. A
Manhattan drawing takes that cut whole: a run across the strip grows or
shrinks with it, a run along the strip moves with its side, and nothing
that stands on the strip is split, since the strip is empty.

What REF is measured from: a chip or a connector, its figure (the unit
with every part, run and symbol wired to it: a section's own drawing,
so `room U1A down 3` is the gap from U1A's section to the next one);
where nothing stands past its figure on that side, the part itself with
its symbols. A passive, the part with its own symbols.

Between two figures the gap is set both ways. Inside one figure (a
part measured by itself, with parts wired to it) the gap is the
placer's -- a lane, a text's clearance -- and the line only opens it:
there N is the least (softpower-fet's `room Q1 left 1`, a bridge one
grid off the source, draws as the placer drew it).

Where the strip is: in REF's row (or column, for up and down), the band
of the tile between the empty strips across it, so a housekeeping cell's
room is measured along the housekeeping row and nothing over it moves.
Where a run leaves that band past the strip, the whole tile's height (or
width) is cut instead; where no empty strip stands past REF at all, the
line says so and nothing moves.

The step is whole grids, so every pin stays on the grid: the gap comes
out at least N and less than N + 1. SCH_ROOM=0 reads no line."""
from __future__ import annotations

import math
import os

from .model import GRID as G, Layout

EPS = 1e-6


def _canon(side: str):
    """(to, delta): `to` maps a sheet point into the frame where SIDE is +u,
    `delta(d)` the sheet move of d along +u."""
    if side == "right":
        return (lambda x, y: (x, y)), (lambda d: (d, 0.0))
    if side == "left":
        return (lambda x, y: (-x, y)), (lambda d: (-d, 0.0))
    if side == "up":
        return (lambda x, y: (y, x)), (lambda d: (0.0, d))
    return (lambda x, y: (-y, x)), (lambda d: (0.0, -d))


def _rect(to, r):
    a, b = to(r[0], r[1]), to(r[2], r[3])
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def rules(circuit) -> list:
    if os.environ.get("SCH_ROOM", "1") == "0":
        return []
    return [r for r in getattr(circuit, "rules", ()) or () if r.verb == "room"]


def apply(layout: Layout) -> list[str]:
    """Set every `room` line's gap on `layout`, in the file's order. Returns
    the report's lines: what moved, or why nothing did."""
    out = []
    for rule in rules(layout.circuit):
        ref = rule.refs[0][0]
        if ref not in layout.placements:
            out.append(f"draw:    room `{rule.text()}`: {ref} is not on this tile")
            continue
        out.append(_one(layout, ref, rule.side, rule.grids, rule.text()))
    return out


def _items(layout: Layout, to):
    """Everything drawn, in the canonical frame: parts and ports as
    rects, and each wire segment, split into posts (along u = const, they
    stand on a cut) and spans (along v = const, a cut stretches them)."""
    from .place import part_item
    from .scene import item_bbox, item_rects, port_item
    # a part as `sch rules` measures it: its pins and texts with their margins
    parts = {ref: _rect(to, _union(item_rects(part_item(layout, ref)))) for ref in layout.placements}
    ports = {po.id: _rect(to, item_bbox(port_item(po), pad=0.0)) for po in layout.ports}
    posts, spans = [], []
    for i, w in enumerate(layout.wires):
        for a, b in zip(w.points, w.points[1:]):
            r = _rect(to, (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))
            if r[2] - r[0] < EPS and r[3] - r[1] < EPS:
                continue
            (posts if r[2] - r[0] < EPS else spans).append((i, r))
    return parts, ports, posts, spans


def _figures(layout: Layout) -> dict:
    """{node: root}: parts, ports and wires joined by the runs between them."""
    up: dict = {}

    def find(a):
        up.setdefault(a, a)
        while up[a] != a:
            up[a] = up[up[a]]
            a = up[a]
        return a

    def join(a, b):
        up[find(a)] = find(b)
    for ref in layout.placements:
        find(("part", ref))
    for po in layout.ports:
        find(("port", po.id))
    for pin, pid in layout.port_for.items():
        join(("part", pin[0]), ("port", pid))
    for i, w in enumerate(layout.wires):
        me = ("wire", i)
        find(me)
        for e in (w.end1, w.end2):
            if e[0] == "pin":
                join(me, ("part", e[1]))
            elif e[0] == "port":
                join(me, ("port", e[1]))
            elif e[0] == "wire":
                join(me, ("wire", e[1]))
    return {k: find(k) for k in list(up)}


def _union(rects):
    rects = list(rects)
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def _own(layout: Layout, ref: str, parts, ports, posts, spans) -> tuple:
    """The part with the symbols on its own pins: a port it carries, or one
    a single run from its pin ends at."""
    rs = [parts[ref]]
    for pin, pid in layout.port_for.items():
        if pin[0] == ref and pid in ports:
            rs.append(ports[pid])
    for w in layout.wires:
        ends = (w.end1, w.end2)
        if any(e[0] == "pin" and e[1] == ref for e in ends):
            for e in ends:
                if e[0] == "port" and e[1] in ports:
                    rs.append(ports[e[1]])
    return _union(rs)


def _figure(layout: Layout, ref: str, figs, parts, ports, posts, spans) -> tuple:
    root = figs[("part", ref)]
    rs = [parts[r] for r in parts if figs.get(("part", r)) == root]
    rs += [ports[p] for p in ports if figs.get(("port", p)) == root]
    rs += [r for i, r in posts + spans if figs.get(("wire", i)) == root]
    return _union(rs)


def _band(ext, parts, ports, posts, spans):
    """The v-interval of the band across the tile holding `ext`: bounded by
    the strips nothing drawn lies in but posts running across them."""
    ivs = sorted([(r[1], r[3]) for r in list(parts.values()) + list(ports.values())] +
                 [(r[1], r[3]) for _i, r in spans] + [(ext[1], ext[3])])
    lo, hi = ext[1], ext[3]
    grew = True
    while grew:
        grew = False
        for a, b in ivs:
            if a < hi + EPS and b > lo - EPS and (a < lo - EPS or b > hi + EPS):
                lo, hi, grew = min(lo, a), max(hi, b), True
    return lo, hi


def _gap(edge: float, ivs) -> tuple | None:
    """The first empty u-interval past `edge` among the u-intervals `ivs`."""
    cur, found = edge, None
    for a, b in sorted(iv for iv in ivs if iv[1] > edge + EPS):
        if a > cur + EPS:
            found = (cur, a)
            break
        cur = max(cur, b)
    return found


def _plan(ext, band, parts, ports, posts, spans):
    """(a, b, v-band) of the strip to set, or None. `band` None: the whole tile."""
    inside = (lambda r: True) if band is None else (lambda r: r[1] > band[0] - EPS and r[3] < band[1] + EPS)
    crossing = (lambda r: False) if band is None else \
        (lambda r: r[3] > band[0] + EPS and r[1] < band[1] - EPS and not inside(r))
    ivs = [(r[0], r[2]) for r in list(parts.values()) + list(ports.values()) if inside(r)]
    ivs += [(r[0], r[2]) for _i, r in posts if inside(r) or crossing(r)]
    g = _gap(ext[2], ivs)
    if g is None:
        return None
    # a run leaving the band past the strip would be torn: the band will not do
    if band is not None and any(crossing(r) and r[0] > g[0] + EPS for _i, r in posts):
        return None
    return g[0], g[1], band


def _one(layout: Layout, ref: str, side: str, grids: float, text: str) -> str:
    to, delta = _canon(side)
    parts, ports, posts, spans = _items(layout, to)
    figs = _figures(layout)
    kind = layout.circuit.parts[ref].kind
    root = figs[("part", ref)]
    alone = not any(figs.get(("part", r)) == root for r in parts if r != ref)
    # (extent, whole): `whole` when the extent is all of REF's figure
    exts = []
    if kind in ("ic", "connector") and not alone:
        exts.append((_figure(layout, ref, figs, parts, ports, posts, spans), True))
    exts.append((_own(layout, ref, parts, ports, posts, spans), alone))
    plan = None
    for ext, whole in exts:
        band = _band(ext, parts, ports, posts, spans)
        plan = _plan(ext, band, parts, ports, posts, spans) or _plan(ext, None, parts, ports, posts, spans)
        if plan is not None:
            break
    if plan is None:
        return f"draw:    room `{text}`: nothing stands clear past {ref} on its {side}; nothing moved"
    a, b, band = plan
    want = grids * G
    have = b - a
    if have < want - EPS:
        d = math.ceil((want - have) / G - 1e-6) * G
    elif have > want + G - EPS and whole:
        d = -math.floor((have - want) / G + 1e-6) * G
    else:
        # inside a figure the gap is the placer's (a lane, a text's clearance):
        # the line only opens it there, and the line's grids are the least
        return f"draw:    room `{text}`: {have / G:.1f} grids past {ref} already"
    d = round(d, 4)
    inside = (lambda v0, v1: True) if band is None else (lambda v0, v1: v0 > band[0] - EPS and v1 < band[1] + EPS)
    dx, dy = delta(d)
    for r, rc in parts.items():
        if rc[0] > b - EPS and inside(rc[1], rc[3]):
            pl = layout.placements[r]
            pl.x, pl.y = round(pl.x + dx, 4), round(pl.y + dy, 4)
    moved_ports = set()
    for po in layout.ports:
        rc = ports[po.id]
        if rc[0] > b - EPS and inside(rc[1], rc[3]):
            po.x, po.y = round(po.x + dx, 4), round(po.y + dy, 4)
            moved_ports.add(id(po))
            if getattr(po, "dx", None) is not None:
                po.dx = po.dy = None
    # a pinned port that is not the drawn one itself, standing for it
    moved_ids = {po.id for po in layout.ports if id(po) in moved_ports}
    for _pin, po in getattr(layout, "pinned", None) or ():
        if id(po) not in moved_ports and po.id in moved_ids:
            po.x, po.y = round(po.x + dx, 4), round(po.y + dy, 4)
    mid = (a + b) / 2
    for w in layout.wires:
        pts = []
        for x, y in w.points:
            u, v = to(x, y)
            if u > mid and inside(v, v):
                x, y = round(x + dx, 4), round(y + dy, 4)
            pts.append((x, y))
        w.points = pts
    layout.room_moved = True
    return f"draw:    room `{text}`: {have / G:.1f} grids past {ref} made {(have + d) / G:.1f}, " \
           f"what stands past it moved {d / G:+.0f}"
