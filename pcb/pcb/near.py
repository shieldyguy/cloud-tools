# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""What is near a pad, a part or a point, and what stands on a straight run.

Text, not a picture: every answer is a gap in mm, edge to edge, against
the clearance KiCad's DRC will hold (kicad.rules). Routing the dock's
switches was a string of these questions answered with throwaway
pcbnew dumps and claim-grid printouts: where is SW1.1 and how big, which
net is the copper beside it and how far, does a via fit here, what walls
off this run.

Every item is a shape: a set of segments swept by a radius. A pad is its
outline (radius 0, and a point inside it is at 0); a track is its centre
line swept by half its width; a via is a point swept by its radius.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import board as B
from . import units as U


@dataclass
class Item:
    kind: str            # pad, track, via, keepout, edge
    name: str            # SW1.1, the net for copper, the keepout's name
    net: str
    layers: tuple        # copper layers it is on
    segs: list           # [((ax, ay), (bx, by))]
    r: float = 0.0
    poly: list | None = None   # a closed outline: a point inside is at 0
    where: str = ""
    forbid: frozenset | None = None   # a keepout's: what it forbids (tracks, vias); None, everything


def blocks(it: Item, what: str) -> bool:
    """A keepout stands in the way of `what` ("vias", "tracks") only when it forbids it: a rule area
    that forbids only copperpour refused a GND via beside the SHT40's U1.4."""
    return it.kind != "keepout" or it.forbid is None or what in it.forbid


def _seg_pt(a, b, p) -> float:
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(ax + t * dx - px, ay + t * dy - py)


def _cross(a, b, c, d) -> bool:
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (o(a, b, c) > 0) != (o(a, b, d) > 0) and (o(c, d, a) > 0) != (o(c, d, b) > 0)


def _seg_seg(a, b, c, d) -> float:
    if _cross(a, b, c, d):
        return 0.0
    return min(_seg_pt(a, b, c), _seg_pt(a, b, d), _seg_pt(c, d, a), _seg_pt(c, d, b))


def _inside(poly, p) -> bool:
    from .route import inside
    return inside(p[0], p[1], poly)


def gap(s: Item, t: Item) -> float:
    """Edge to edge, 0 when they touch or one holds the other."""
    for u, v in ((s, t), (t, s)):
        if u.poly:
            pts = [q for seg in v.segs for q in seg]
            if any(_inside(u.poly, q) for q in pts):
                return 0.0
    d = min(_seg_seg(a, b, c, e) for a, b in s.segs for c, e in t.segs)
    return max(0.0, d - s.r - t.r)


def box(it: Item) -> tuple[float, float, float, float]:
    """The item's box, its radius included: two items whose boxes are apart do not touch."""
    pts = [q for seg in it.segs for q in seg] + list(it.poly or [])
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    return (min(xs) - it.r, min(ys) - it.r, max(xs) + it.r, max(ys) + it.r)


def touching(its: list) -> list[tuple[int, int]]:
    """The pairs (i, j), i < j, of items whose boxes overlap: every pair with gap() 0 is among them (a
    gap of 0 is the two shapes meeting, so their boxes do). A net of 2 000 tracks, vias and pads is two
    million pairs taken one against the other; by 2 mm cells it is the few thousand that are near."""
    boxes = [box(it) for it in its]
    cells: dict[tuple, list] = {}
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        for cx in range(int(x0 // 2.0), int(x1 // 2.0) + 1):
            for cy in range(int(y0 // 2.0), int(y1 // 2.0) + 1):
                cells.setdefault((cx, cy), []).append(i)
    out = set()
    for members in cells.values():
        for a in range(len(members)):
            i = members[a]
            bi = boxes[i]
            for j in members[a + 1:]:
                bj = boxes[j]
                if bi[0] <= bj[2] and bj[0] <= bi[2] and bi[1] <= bj[3] and bj[1] <= bi[3]:
                    out.add((i, j) if i < j else (j, i))
    return sorted(out)


def _pad_outline(p: B.Pad) -> list:
    st = p.style
    w, h = st.width, st.height or st.width
    c, s = math.cos(p.angle), math.sin(p.angle)
    if st.shape in ("Ellipse", "Obround", "Fiducial") and abs(w - h) < 1e-6:
        pts = [(w / 2 * math.cos(k * math.pi / 8), w / 2 * math.sin(k * math.pi / 8)) for k in range(16)]
    elif st.shape == "Polygon" and st.points:
        pts = list(st.points)
    else:
        pts = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    return [(p.x + x * c - y * s, p.y + x * s + y * c) for x, y in pts]


def _poly_item(kind, name, net, layers, poly, where="") -> Item:
    return Item(kind, name, net, layers, list(zip(poly, poly[1:] + poly[:1])), 0.0, poly, where)


def items(b: B.Board) -> list[Item]:
    out = []
    cu = b.through()                      # a through pad, a via and the edge are on every copper layer
    lay_of = {"Top": (0,), "Bottom": (1,), "Both": cu}
    for c in b.components:
        for p in c.pads:
            st = p.style
            where = f"({p.x:.3f}, {p.y:.3f}) {st.width:g} x {st.height or st.width:g}"
            out.append(_poly_item("pad", f"{c.ref}.{p.number}", b.nets.get(p.net, "-"), lay_of[p.side], _pad_outline(p), where))
    seen_via = set()
    for t in b.traces:
        for (ax, ay, _, _, _), (bx, by, lay, w, _) in zip(t.points, t.points[1:]):
            if (ax, ay) == (bx, by):          # the loader's via: a dot per layer
                key = (round(ax, 4), round(ay, 4))
                if key in seen_via:
                    continue
                seen_via.add(key)
                out.append(Item("via", b.nets.get(t.net, "?"), b.nets.get(t.net, "?"), cu, [((ax, ay), (ax, ay))], w / 2,
                                where=f"({ax:.3f}, {ay:.3f}) {U.mil(w)}"))
            else:
                out.append(Item("track", b.nets.get(t.net, "?"), b.nets.get(t.net, "?"), (lay,), [((ax, ay), (bx, by))], w / 2,
                                where=f"({ax:.3f}, {ay:.3f})-({bx:.3f}, {by:.3f}) {U.mil(w)}"))
    for k in getattr(b, "keepouts", None) or []:
        what = frozenset(k.what or ())
        if what and not what & {"tracks", "vias"}:
            continue                          # a pour or footprint rule area: no copper of ours is kept out
        it = _poly_item("keepout", k.name, "", k.layers, list(k.points), "no " + ", ".join(sorted(k.what)))
        it.forbid = what or None
        out.append(it)
    if b.outline:
        pts = [(x, y) for x, y, _ in b.outline]
        out.append(Item("edge", "board edge", "", cu, list(zip(pts, pts[1:] + pts[:1]))))
    return out


def target(b: B.Board, what: str, all_items: list[Item]) -> tuple[Item, str]:
    """REF.PIN, REF, or X,Y in the board frame."""
    if "," in what:
        x, y = (float(v) for v in what.split(",")[:2])
        return Item("point", f"({x:g}, {y:g})", "", b.through(), [((x, y), (x, y))]), ""
    if "." in what:
        for it in all_items:
            if it.kind == "pad" and it.name == what:
                return it, it.net
        raise SystemExit(f"no pad {what}")
    c = b.component(what)
    if c is None:
        raise SystemExit(f"no part {what}: give REF, REF.PIN, or X,Y in the board frame (KiCad's Y negated)")
    xs, ys = [], []
    for it in all_items:
        if it.kind == "pad" and it.name.split(".")[0] == what:
            xs += [q[0] for q in it.poly]; ys += [q[1] for q in it.poly]
    box = [(min(xs), min(ys)), (max(xs), min(ys)), (max(xs), max(ys)), (min(xs), max(ys))]
    lays = (1,) if c.side == "Bottom" else (0,)
    return _poly_item("part", what, "", lays, box, f"pads span ({min(xs):.3f}, {min(ys):.3f})-({max(xs):.3f}, {max(ys):.3f})"), ""


def around(b: B.Board, tgt: Item, own_ref: str, all_items: list[Item], radius: float, layers) -> list[tuple[float, Item]]:
    out = []
    for it in all_items:
        if it is tgt or (own_ref and it.kind == "pad" and it.name.split(".")[0] == own_ref and tgt.kind == "part"):
            continue
        if not set(it.layers) & set(layers):
            continue
        g = gap(tgt, it)
        if g <= radius:
            out.append((g, it))
    out.sort(key=lambda t: t[0])
    return out


def via_fit(tgt: Item, all_items: list[Item], via: float, clearance: float, net: str = "") -> tuple[bool, list]:
    """Does a via of diameter `via` centred on the point clear every pad, track,
    via, keepout and the edge by `clearance` on both layers? The blockers when not.
    Copper of `net` does not block."""
    (x, y), _ = tgt.segs[0]
    v = Item("via", "new via", net, (0, 1), [((x, y), (x, y))], via / 2)
    blockers = []
    for it in all_items:
        if it.kind in ("pad", "track", "via") and net and it.net == net:
            continue
        if not blocks(it, "vias"):
            continue
        g = gap(v, it)
        need = 0.0 if it.kind == "keepout" else clearance
        if (it.kind == "keepout" and g == 0.0) or (it.kind != "keepout" and g < need):
            blockers.append((g, it))
    return not blockers, sorted(blockers, key=lambda t: t[0])


def nearest_fit(tgt: Item, all_items: list[Item], via: float, clearance: float, net: str = "", reach: float = 3.0,
                score=None, accept=None):
    """(distance, x, y) of the nearest 0.1 mm grid spot within `reach` of the
    target's first point where a via fits, or None. `score(x, y, d)` ranks
    the spots in place of the distance; `accept(x, y)` is a further test a
    spot must pass (pcb via's own-pad gap, stub path and pours)."""
    (x0, y0), _ = tgt.segs[0]
    step = 0.1
    near = [it for it in all_items if gap(Item("p", "", "", (0, 1), [((x0, y0), (x0, y0))], reach + via), it) == 0.0 or it.kind in ("keepout", "edge")]
    n = int(reach / step)
    spots = []
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            d = math.hypot(i * step, j * step)
            if d <= reach:
                x, y = round(x0 + i * step, 4), round(y0 + j * step, 4)
                spots.append((score(x, y, d) if score else d, d, x, y))
    spots.sort()
    for _s, d, x, y in spots:
        p = Item("point", "", "", (0, 1), [((x, y),) * 2])
        if via_fit(p, near, via, clearance, net)[0] and (accept is None or accept(x, y)):
            return d, x, y
    return None


def along(tgt_a: Item, tgt_b: Item, all_items: list[Item], width: float, clearance: float, layers, net: str) -> list:
    """Everything a straight run from a to b, `width` wide, passes within
    `clearance` of, by distance along the run. Copper of `net` does not count."""
    (ax, ay), _ = tgt_a.segs[0] if tgt_a.kind == "point" else ((_centre(tgt_a)), None)
    (bx, by), _ = tgt_b.segs[0] if tgt_b.kind == "point" else ((_centre(tgt_b)), None)
    run = Item("run", "", net, tuple(layers), [((ax, ay), (bx, by))], width / 2)
    L = math.hypot(bx - ax, by - ay) or 1.0
    out = []
    for it in all_items:
        if it is tgt_a or it is tgt_b or not set(it.layers) & set(layers):
            continue
        if net and it.net == net and it.kind in ("pad", "track", "via"):
            continue
        if not blocks(it, "tracks"):
            continue
        g = gap(run, it)
        if (it.kind == "keepout" and g == 0.0) or (it.kind != "keepout" and g < clearance):
            pts = [q for seg in it.segs for q in seg]
            t = min(((q[0] - ax) * (bx - ax) + (q[1] - ay) * (by - ay)) / L for q in pts)
            out.append((max(0.0, t), g, it))
    out.sort(key=lambda t: t[0])
    return out, (ax, ay), (bx, by), L


def _centre(it: Item):
    pts = it.poly or [q for seg in it.segs for q in seg]
    return (sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts))


OWN_PAD = 0.15      # mm, a via's copper off its own pad's edge: solder wicks down a via that touches the pad


def via_spots(b: B.Board, pad: Item, all_items: list[Item], via: float, clearance: float, n: int = 3,
              reach: float = 2.0, step: float = 0.05) -> tuple[list[tuple[float, float, float]], str]:
    """Up to n spots a via of diameter `via` fits beside a pad, outboard, nearest
    first: ((distance from the pad centre, x, y), ...) and the neighbour it keeps
    away from. Beside, not in: the via's copper stands OWN_PAD (0.15 mm) off the
    pad's own outline, as pcb ground --drops keeps it (solder wicks down a via
    that touches its pad), and outside the span of
    its part's pads (never under the body). Outboard: on the far side of the pad from
    its part's nearest neighbour (by extent), snapped to the board's axes; the
    pad's own net does not block. The spots stand a via apart, so each is a
    different choice (the LDO agents: `near` offered only the pad centre)."""
    from .route import extent
    ref = pad.name.split(".")[0]
    own = b.component(ref)
    cx, cy = _centre(pad)
    E = extent(own)
    def box_gap(o):
        F = extent(o)
        return math.hypot(max(0.0, F[0] - E[2], E[0] - F[2]), max(0.0, F[1] - E[3], E[1] - F[3]))
    others = [c for c in b.components if c.ref != ref and c.pads]
    nb = min(others, key=box_gap) if others else None
    ox = oy = 0.0
    if nb is not None:
        dx, dy = own.x - nb.x, own.y - nb.y
        ox, oy = (math.copysign(1.0, dx), 0.0) if abs(dx) >= abs(dy) else (0.0, math.copysign(1.0, dy))
    from .route import pad_box
    boxes = [pad_box(p) for p in own.pads]
    body = (min(q[0] for q in boxes), min(q[1] for q in boxes), max(q[2] for q in boxes), max(q[3] for q in boxes))
    near = [it for it in all_items if it.kind in ("keepout", "edge")
            or gap(Item("p", "", "", (0, 1), [((cx, cy), (cx, cy))], reach + via), it) == 0.0]
    k = int(reach / step)
    cands = []
    for i in range(-k, k + 1):
        for j in range(-k, k + 1):
            x, y = round(cx + i * step, 4), round(cy + j * step, 4)
            d = math.hypot(x - cx, y - cy)
            if d > reach or (x - cx) * ox + (y - cy) * oy < -1e-9:
                continue
            cands.append((d, x, y))
    cands.sort()
    out = []
    for d, x, y in cands:
        if any(math.hypot(x - px, y - py) < via - 1e-9 for _d, px, py in out):
            continue
        pt = Item("point", "", "", (0, 1), [((x, y), (x, y))])
        if gap(pt, pad) < via / 2 + OWN_PAD - 1e-9:
            continue                                      # in the pad, over its edge, or closer than OWN_PAD
        if body[0] < x < body[2] and body[1] < y < body[3]:
            continue                                      # inside the span of its part's pads: under the body
        if via_fit(pt, near, via, clearance, pad.net)[0]:
            out.append((d, x, y))
            if len(out) >= n:
                break
    return out, (nb.ref if nb is not None else "")
