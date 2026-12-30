# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb gaps BOARD [--min MM] [--layer L] [--all] [--json] — every place copper stands closer to copper than the board's minimum clearance without touching, whatever the nets, each with its layer, X,Y, nets and the pieces

    pcb gaps BOARD                 the count by layer and the narrowest few places; exit 1 when there is one
    pcb gaps BOARD --all           every place
    pcb gaps BOARD --min 0.15      another minimum, mm, in place of the project's
    pcb gaps BOARD --layer B.Cu    one layer (the flag again for more)
    pcb gaps BOARD --json          the same as one plain JSON object, every place in it

KiCad's DRC measures clearance between different nets only. A fabricator checks the gerbers, which carry no
nets: two pieces of one net 0.03 mm apart that do not touch pass KiCad and are rejected there ("minimum trace
gap cannot be less than 0.127mm"). This measures the copper alone, as the gerbers show it. `pcb drc` runs it
after its refill, on the board it has just saved filled, and prints the count as one line, reported and not
among its errors, its exit unchanged. This verb is the same check alone, and its exit is 1 on any gap. It
reads the board file as saved, the pours as filled in the file, runs no KiCad and writes nothing. A board routed or moved since its last fill: `pcb refill BOARD` first, or `pcb drc BOARD`.

The minimum is the board's own: Board Setup, Constraints, minimum clearance (`min_clearance` in the
NAME.kicad_pro beside the board, or --project's). --min replaces it. A project with none, or 0: nothing is
judged, said in a line, exit 2. A gap passes at the minimum less 0.000001 mm, the file's resolution.

What is copper, per layer: tracks and arcs at their width with round ends, vias on every layer of their
span, pads in their true shape (circle, oval, rect, roundrect and its chamfers, trapezoid, a custom pad's
primitives and anchor, the drill's offset), drawings on a copper layer, and each pour as its filled_polygon
records. A round edge is a chord every 5.6 degrees, its corners on the arc: the copper there is drawn up to
0.0012 mm per mm of radius short, and a gap to it reads that much wide.

How a gap is found: a layer's copper is joined into one shape, and its boundary is searched for facing
pairs. A pair is two points of the boundary under the minimum apart, with the line between them clear of
copper and square to the edge at each end; at a corner of the boundary, within the corner's normal cone (to
neither side of the corner does the copper come nearer). Two level edges side by side count along the whole
stretch they run beside each other. An inside corner of any angle has no such pair: along either of its
edges the other only nears, down to the corner. So a track joining a track or a pad at any angle is no gap,
and neither is a wedge however sharp. A slot, a notch, a hole and two pieces side by side or nose to nose
are, at any length. Two numbers are hand-picked:

    0.0002 mm    copper nearer than this is touching. KiCad joins a fill's hole to its outline by a slit, there
                 and back on one line; as written its two sides stand up to 0.00001 mm apart. A fill is shut
                 by this much, and points of the joined boundary under half of it off line are dropped
    0.000002 mm  an edge is level with the other side when it nears it by less than this over its length

Pairs between the same two edges, and pairs whose middles lie within the minimum of each other, are one place.
Each place: the layer, X,Y in the pcb frame (mm, Y up; `pcb near BOARD X,Y` and `pcb look BOARD X,Y,W,H`
take it) at its narrowest pair, the gap there (the true distance between the two edges), the length the
edges run under the minimum from each other, the net or nets, and the pieces of copper at the two points.
The list is narrowest first.

Not read, each said in a `not read:` line with its count when the board has one: text on a copper layer; a
pad with a padstack (per-layer shapes), read as its front shape on every layer; a pad or via with unused
layers removed, read as copper on every layer of its span.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

TOUCH_MM = 0.0002       # copper nearer than this is touching: a fill's fracture slits are under 0.00001 mm open as written
RES_MM = 0.000001       # the file's resolution: a gap passes at the minimum less this
FLAT_MM = 0.000002      # an edge that nears the other side by less than this along one of its segments runs level with it
QUAD = 16               # chords per quarter circle: one every 5.6 degrees
WORST = 5               # places printed without --all

hyp = math.hypot


def minimum(board: Path, project: Path | None = None) -> tuple[float | None, str]:
    """The board's minimum clearance, mm, and where it is written; None with why when there is none."""
    pro = Path(project) if project else Path(board).with_suffix(".kicad_pro")
    try:
        r = json.loads(pro.read_text()).get("board", {}).get("design_settings", {}).get("rules", {})
    except OSError:
        return None, f"no {pro.name} beside the board"
    except (ValueError, AttributeError):
        return None, f"{pro.name} is not a KiCad project"
    try:
        v = float(r.get("min_clearance") or 0)
    except (TypeError, ValueError, AttributeError):
        v = 0.0
    if v <= 0:
        return None, f"{pro.name} carries no minimum clearance (Board Setup, Constraints)"
    return v, f"min_clearance of {pro.name}"


def _need():
    try:
        import shapely
    except ImportError:
        import sys
        raise SystemExit(f"pcb gaps wants shapely, and it is not in this Python ({sys.executable}); "
                         f"pip install 'shapely>=2.0' into it (~/tools/.venv has it)")
    return shapely


def _arc(a, m, b) -> list:
    """The points of the arc from a through m to b, a chord every 5.6 degrees."""
    from .odd import _circle
    c = _circle(a, m, b)
    if c is None:
        return [a, b]
    (ux, uy), r, a0, sw = c
    n = max(2, math.ceil(abs(sw) / math.radians(90 / QUAD)))
    pts = [(ux + r * math.cos(a0 + sw * i / n), uy + r * math.sin(a0 + sw * i / n)) for i in range(n + 1)]
    pts[0], pts[-1] = a, b
    return pts


def _stroke(shapely, pts, w):
    """A line through pts drawn w wide with round ends and joins."""
    if len(pts) == 1 or all(hyp(p[0] - pts[0][0], p[1] - pts[0][1]) < 1e-9 for p in pts):
        return shapely.Point(pts[0]).buffer(w / 2, quad_segs=QUAD)
    return shapely.LineString(pts).buffer(w / 2, quad_segs=QUAD)


def _poly(shapely, pts):
    """The area a ring of points encloses, a fill's slits and all: valid, or None when it encloses none."""
    if len(pts) < 3:
        return None
    g = shapely.Polygon(pts)
    if not g.is_valid:
        g = shapely.make_valid(g)
        parts = [p for p in getattr(g, "geoms", [g]) if p.geom_type in ("Polygon", "MultiPolygon") and not p.is_empty]
        if not parts:
            return None
        g = shapely.union_all(parts) if len(parts) > 1 else parts[0]
    return None if g.is_empty or g.area <= 0 else g


def _xy(n) -> tuple[float, float]:
    return float(n[1]), float(n[2])


def _ring(pts_node) -> list:
    """The points of a (pts ...) node, its (arc ...) entries as chords."""
    out = []
    for q in (pts_node or [])[1:]:
        if not (isinstance(q, list) and q):
            continue
        if q[0] == "xy":
            out.append(_xy(q))
        elif q[0] == "arc":
            from lcsc2kicad import sx
            s, m, e = (sx.floats(q, k) for k in ("start", "mid", "end"))
            if s and m and e:
                out.extend(_arc(tuple(s), tuple(m), tuple(e)))
    return out


def _graphic(shapely, sx, g, kind: str):
    """A drawn shape (line, rect, circle, arc, poly, curve; gr_ or fp_ or a custom pad's) as copper in its own
    frame: its stroke at its width, its inside too when it is filled. None for a kind this does not read."""
    st = sx.get(g, "stroke")
    w = sx.floats(st, "width", 1)[0] if st is not None and sx.get(st, "width") else \
        (sx.floats(g, "width", 1)[0] if sx.get(g, "width") else 0.0)
    fill = sx.get(g, "fill")
    filled = fill is not None and len(fill) > 1 and str(fill[1]) not in ("none", "no")
    parts = []
    if kind == "line":
        pts = [tuple(sx.floats(g, "start")), tuple(sx.floats(g, "end"))]
    elif kind == "arc":
        pts = _arc(tuple(sx.floats(g, "start")), tuple(sx.floats(g, "mid")), tuple(sx.floats(g, "end")))
    elif kind == "rect":
        (x0, y0), (x1, y1) = sx.floats(g, "start"), sx.floats(g, "end")
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    elif kind == "circle":
        (cx, cy), (ex, ey) = sx.floats(g, "center"), sx.floats(g, "end")
        r = hyp(ex - cx, ey - cy)
        ring = shapely.Point(cx, cy).buffer(r, quad_segs=QUAD)
        pts = list(ring.exterior.coords)
    elif kind == "poly":
        pts = _ring(sx.get(g, "pts"))
        if pts and pts[0] != pts[-1]:
            pts = pts + [pts[0]]
        filled = filled or fill is None           # a polygon with no fill word is filled (a custom pad's gr_poly)
    elif kind in ("curve", "bezier"):
        c = _ring(sx.get(g, "pts"))
        if len(c) != 4:
            return None
        pts = [tuple(sum(k * p[i] for k, p in zip(((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3), c)) for i in (0, 1))
               for t in (j / 32 for j in range(33))]
    else:
        return None
    if len(pts) < 2:
        return None
    if w > 0:
        parts.append(_stroke(shapely, pts, w))
    if filled and kind in ("rect", "circle", "poly"):
        a = _poly(shapely, pts[:-1])
        if a is not None:
            parts.append(a)
    if not parts:
        return None
    return shapely.union_all(parts) if len(parts) > 1 else parts[0]


def _pad_shape(shapely, sx, p, notes: dict):
    """A pad's copper about its own centre, unturned (the file's frame, Y down)."""
    from shapely import affinity
    shape = str(p[3]) if len(p) > 3 else "rect"
    w, h = sx.floats(p, "size") or (0.0, 0.0)
    if sx.get(p, "padstack") is not None:
        notes["padstack"] += 1
    box = lambda: shapely.box(-w / 2, -h / 2, w / 2, h / 2)

    def round_box(r, corners=(1, 1, 1, 1), cham=0.0, cut=()):
        # corners in KiCad's order: top_left, top_right, bottom_left, bottom_right (Y down)
        if r <= 0 and not cut:
            return box()
        g = shapely.box(-w / 2 + r, -h / 2 + r, w / 2 - r, h / 2 - r).buffer(r, quad_segs=QUAD) if r > 0 else box()
        for name, (sx_, sy_) in (("top_left", (-1, -1)), ("top_right", (1, -1)), ("bottom_left", (-1, 1)), ("bottom_right", (1, 1))):
            if name in cut and cham > 0:
                cx, cy = sx_ * w / 2, sy_ * h / 2
                # a chamfered corner is square, cut by a 45 degree line
                sq = shapely.box(min(cx, cx - sx_ * max(r, cham)), min(cy, cy - sy_ * max(r, cham)),
                                 max(cx, cx - sx_ * max(r, cham)), max(cy, cy - sy_ * max(r, cham)))
                tri = shapely.Polygon([(cx, cy), (cx - sx_ * cham, cy), (cx, cy - sy_ * cham)])
                g = g.union(sq.intersection(box())).difference(tri)
        return g

    if w <= 0 or h <= 0:
        g = None
    elif shape == "circle":
        g = shapely.Point(0, 0).buffer(w / 2, quad_segs=QUAD)
    elif shape == "oval":
        r = min(w, h) / 2
        g = _stroke(shapely, [(-(w / 2 - r), 0), (w / 2 - r, 0)] if w >= h else [(0, -(h / 2 - r)), (0, h / 2 - r)], 2 * r)
    elif shape == "roundrect":
        rr = sx.floats(p, "roundrect_rratio", 1) if sx.get(p, "roundrect_rratio") else (0.0,)
        cr = sx.floats(p, "chamfer_ratio", 1)[0] if sx.get(p, "chamfer_ratio") else 0.0
        cut = tuple(str(x) for x in (sx.get(p, "chamfer") or [])[1:])
        g = round_box(min(w, h) * rr[0], cham=min(w, h) * cr, cut=cut)
    elif shape == "trapezoid":
        d = sx.floats(p, "rect_delta") or (0.0, 0.0)
        dy, dx = d[0] / 2, d[1] / 2            # rect_delta: the first grows the left side's height, the second the bottom's width
        g = _poly(shapely, [(-w / 2 - dx, h / 2 + dy), (-w / 2 + dx, -h / 2 - dy), (w / 2 - dx, -h / 2 + dy), (w / 2 + dx, h / 2 - dy)])
    elif shape == "custom":
        op = sx.get(p, "options")
        anc = sx.get(op, "anchor") if op is not None else None
        parts = [shapely.Point(0, 0).buffer(w / 2, quad_segs=QUAD) if anc is None or str(anc[1]) == "circle" else box()]
        for q in (sx.get(p, "primitives") or [])[1:]:
            if isinstance(q, list) and q and str(q[0]).startswith("gr_"):
                s = _graphic(shapely, sx, q, str(q[0])[3:])
                if s is None:
                    notes["primitive"] += 1
                else:
                    parts.append(s)
        g = shapely.union_all(parts)
    else:                                        # rect
        g = box()
    if g is None:
        return None
    dr = sx.get(p, "drill")
    off = sx.get(dr, "offset") if dr is not None else None
    if off is not None and len(off) > 2:
        g = affinity.translate(g, float(off[1]), float(off[2]))
    return g


def copper(path: Path) -> tuple[dict, list[str], dict]:
    """The board's copper by layer, in the file's frame (Y down): layer -> [(shape, net, what)], the copper
    layers in stack order, and what was not read (kind -> count)."""
    shapely = _need()
    from shapely import affinity
    from lcsc2kicad import sx
    from . import kicad
    doc = kicad._doc(Path(path))
    if not doc or doc[0] != "kicad_pcb":
        raise SystemExit(f"{path}: not a KiCad board")
    cu = kicad.copper_index(doc)
    order = sorted(cu, key=lambda n: 0 if n == "F.Cu" else (10 ** 6 if n == "B.Cu" else cu[n]))
    table = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    notes = dict(text=0, padstack=0, unused=0, primitive=0, graphic=0, fill=0)
    out: dict = {l: [] for l in order}

    def net_of(node) -> str:
        nn = sx.get(node, "net_name")
        if nn is not None and len(nn) > 1 and str(nn[1]):
            return str(nn[1])
        n = sx.get(node, "net")
        if n is None or len(n) < 2:
            return ""
        v = n[1]
        if isinstance(v, sx.Str) or (isinstance(v, str) and not v.lstrip("-").isdigit()):
            return str(v)
        return str(n[2]) if len(n) > 2 else table.get(int(v), "")

    def layers_of(node) -> list[str]:
        names = [str(v) for v in (sx.get(node, "layers") or sx.get(node, "layer") or [])[1:] if not isinstance(v, list)]
        got = []
        for n in names:
            if n == "*.Cu":
                got += order
            elif n == "F&B.Cu":
                got += ["F.Cu", "B.Cu"]
            elif n in cu:
                got.append(n)
        return list(dict.fromkeys(got))

    def unused(node) -> None:
        r = sx.get(node, "remove_unused_layers")
        if r is not None and (len(r) < 2 or str(r[1]) != "no"):
            notes["unused"] += 1

    for n in doc:
        if not (isinstance(n, list) and n):
            continue
        k = n[0]
        if k == "segment" or (k == "arc" and sx.get(n, "mid")):
            ls = layers_of(n)
            w = sx.floats(n, "width", 1)[0] if sx.get(n, "width") else 0.0
            if not ls or w <= 0:
                continue
            a, e = tuple(sx.floats(n, "start")), tuple(sx.floats(n, "end"))
            pts = _arc(a, tuple(sx.floats(n, "mid")), e) if k == "arc" else [a, e]
            out[ls[0]].append((_stroke(shapely, pts, w), net_of(n), "track"))
        elif k == "via":
            x, y = sx.floats(n, "at")
            size = sx.floats(n, "size", 1)[0] if sx.get(n, "size") else 0.0
            names = [str(v) for v in (sx.get(n, "layers") or [])[1:]]
            span = order
            if len(names) >= 2 and all(v in order for v in names):
                i, j = sorted(order.index(v) for v in (names[0], names[-1]))
                span = order[i:j + 1]
            unused(n)
            if size > 0:
                g = shapely.Point(x, y).buffer(size / 2, quad_segs=QUAD)
                for l in span:
                    out[l].append((g, net_of(n), "via"))
        elif k == "footprint":
            ref = kicad._prop(n, "Reference") or "?"
            fx, fy, rot = kicad.fp_xy(n)
            for p in n:
                if not (isinstance(p, list) and p):
                    continue
                if p[0] == "pad":
                    ls = layers_of(p)
                    if not ls or (len(p) > 2 and str(p[2]) == "np_thru_hole"):
                        continue
                    g = _pad_shape(shapely, sx, p, notes)
                    if g is None:
                        continue
                    unused(p)
                    px, py, pa = sx.floats(p, "at", 3)
                    # the pad's own angle is the file's whole turn, the footprint's in it; its place turns by the footprint's
                    g = affinity.rotate(g, -pa, origin=(0, 0))
                    fa = math.radians(rot)
                    g = affinity.translate(g, fx + px * math.cos(fa) + py * math.sin(fa), fy - px * math.sin(fa) + py * math.cos(fa))
                    for l in ls:
                        out[l].append((g, net_of(p), f"pad {ref}.{p[1]}"))
                elif str(p[0]).startswith("fp_"):
                    ls = layers_of(p)
                    if not ls:
                        continue
                    if p[0] == "fp_text":
                        notes["text"] += 1
                        continue
                    g = _graphic(shapely, sx, p, str(p[0])[3:])
                    if g is None:
                        notes["graphic"] += 1
                        continue
                    g = affinity.translate(affinity.rotate(g, -rot, origin=(0, 0)), fx, fy)
                    for l in ls:
                        out[l].append((g, net_of(p), f"drawing of {ref}"))
                elif p[0] == "property":
                    if layers_of(p) and not (sx.get(p, "hide") is not None and str(sx.get(p, "hide")[-1]) == "yes"):
                        notes["text"] += 1
        elif k == "zone":
            if sx.get(n, "keepout") is not None:
                continue
            net = net_of(n)
            name = sx.get(n, "name")
            what = f"pour {name[1]}" if name is not None and len(name) > 1 and str(name[1]) else "pour"
            for f in n:
                if not (isinstance(f, list) and f and f[0] == "filled_polygon"):
                    continue
                ls = layers_of(f)
                g = _poly(shapely, [_xy(q) for q in (sx.get(f, "pts") or [])[1:] if isinstance(q, list) and q and q[0] == "xy"])
                if g is None or not ls:
                    notes["fill"] += g is None and bool(ls)
                    continue
                # the slits KiCad writes to join a fill's holes to its outline, their two sides one line: shut
                g = g.buffer(TOUCH_MM / 2, join_style="mitre").buffer(-TOUCH_MM / 2, join_style="mitre")
                out[ls[0]].append((g, net, what))
        elif str(k).startswith("gr_"):
            ls = layers_of(n)
            if not ls:
                continue
            if k in ("gr_text", "gr_text_box"):
                notes["text"] += 1
                continue
            g = _graphic(shapely, sx, n, str(k)[3:])
            if g is None:
                notes["graphic"] += 1
                continue
            for l in ls:
                out[l].append((g, net_of(n), "drawing"))
    return out, order, notes


SAYS = {
    "text": "text on a copper layer",
    "padstack": "pad(s) with a padstack, read as the front shape on every layer",
    "unused": "pad(s) or via(s) with unused layers removed, read as copper on every layer of the span",
    "primitive": "custom pad primitive(s) of a kind not known",
    "graphic": "drawing(s) on copper of a kind not known",
    "fill": "filled piece(s) of a pour that enclose no area",
}


def _facing(shapely, np, u, bound: float):
    """The facing pairs on a shape's boundary: arrays (px, py, qx, qy, d). p is a vertex of the boundary and q the
    nearest point of an edge it is not on, d under `bound` and over touching; the line p-q is square to the
    edge at q or within the normal cone of the vertex there, within the normal cone at p, and its middle is
    clear of copper. An inside corner has none: along either of its edges the other only nears."""
    from shapely.strtree import STRtree
    rings = shapely.get_rings(shapely.get_parts(u))
    xy, ring = shapely.get_coordinates(rings, return_index=True)
    if len(xy) < 4:
        return np.zeros((5, 0)), np.zeros((0, 2), dtype=int), []
    last = np.r_[ring[1:] != ring[:-1], True]             # each ring's closing point, a copy of its first
    a, b, rg = xy[~last], xy[1:][~last[:-1]], ring[~last]
    n = len(a)
    first = np.r_[True, rg[1:] != rg[:-1]]
    end = np.r_[rg[1:] != rg[:-1], True]
    start_of = np.maximum.accumulate(np.where(first, np.arange(n), 0))
    end_of = np.minimum.accumulate(np.where(end, np.arange(n), n)[::-1])[::-1]
    prev = np.where(first, end_of, np.arange(n) - 1)       # the segment before each, round its ring
    nxt = np.where(end, start_of, np.arange(n) + 1)
    tree = STRtree(shapely.linestrings(np.stack([a, b], axis=1)))
    vi, si = tree.query(shapely.points(a), predicate="dwithin", distance=bound)
    keep = (si != vi) & (si != prev[vi])
    vi, si = vi[keep], si[keep]
    v, sa, sb = a[vi], a[si], b[si]
    ab = sb - sa
    t = np.clip(((v - sa) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-30), 0.0, 1.0)
    q = sa + ab * t[:, None]
    w = q - v
    d = np.hypot(w[:, 0], w[:, 1])
    keep = (d > TOUCH_MM) & (d < bound)
    vi, si, v, q, w, d, t = vi[keep], si[keep], v[keep], q[keep], w[keep], d[keep], t[keep]
    wu = w / d[:, None]

    def cone(at, before, after, way):
        """Along neither edge at this vertex does the other side come nearer (by more than the file's resolution)."""
        return (((at - before) * way).sum(1) >= -FLAT_MM) & (((at - after) * way).sum(1) >= -FLAT_MM)
    at0, at1 = t <= 0.0, t >= 1.0                          # q on an end of its edge: that vertex's cone, from the other side
    ok = cone(v, a[prev[vi]], b[vi], wu)
    ok &= ~at0 | cone(a[si], a[prev[si]], b[si], -wu)
    ok &= ~at1 | cone(b[si], a[si], b[nxt[si]], -wu)
    # two level edges side by side have no vertex between them to stand for the pair: an edge at p square to the
    # line, the edge at q square to it too, and the edge at p running on beside the edge at q from here
    level = np.abs((ab[keep] * wu).sum(1)) <= FLAT_MM
    for other in (a[prev[vi]], b[vi]):
        along = ((other - v) * ab[keep]).sum(1)
        ok |= level & (np.abs(((other - v) * wu).sum(1)) <= FLAT_MM) & ((~at0 & ~at1) | (at0 & (along > 0)) | (at1 & (along < 0)))
    v, q, d, vi, si = v[ok], q[ok], d[ok], vi[ok], si[ok]
    if len(d):
        shapely.prepare(u)
        m = (v + q) / 2
        air = ~shapely.contains_xy(u, m[:, 0], m[:, 1])
        v, q, d, vi, si = v[air], q[air], d[air], vi[air], si[air]
    # how far each pair's edges run under the bound from each other: the ends of the two edges at p, where the
    # edge at q is that near, as the middles of their own lines across
    run = []
    for k in range(len(d)):
        pts = [((v[k][0] + q[k][0]) / 2, (v[k][1] + q[k][1]) / 2)]
        sa, sb = a[si[k]], b[si[k]]
        ab = sb - sa
        for e in (a[prev[vi[k]]], b[vi[k]]):
            t = min(1.0, max(0.0, float(((e - sa) * ab).sum() / max(float((ab * ab).sum()), 1e-30))))
            f = sa + ab * t
            if hyp(*(f - e)) < bound:
                pts.append(((e[0] + f[0]) / 2, (e[1] + f[1]) / 2))
        run.append(pts)
    return np.array([v[:, 0], v[:, 1], q[:, 0], q[:, 1], d]), np.stack([np.minimum(vi, si), np.maximum(vi, si)], axis=1), run


def find(path: Path, min_mm: float | None = None, layers=None, project: Path | None = None) -> dict:
    """Every gap in the board's copper under the minimum: the result as plain data. `min_mm` None reads the
    project's; with none there, judged is False and why says so."""
    t0 = time.time()
    source = "--min"
    if min_mm is None:
        min_mm, source = minimum(path, project)
    res = {"board": str(path), "judged": min_mm is not None, "min_mm": min_mm, "min_from": source,
           "touch_mm": TOUCH_MM, "flat_mm": FLAT_MM, "res_mm": RES_MM, "count": 0, "by_layer": {}, "places": [], "not_read": []}
    if min_mm is None:
        res["seconds"] = round(time.time() - t0, 1)
        return res
    shapely = _need()
    import numpy as np
    from shapely.strtree import STRtree
    items, order, notes = copper(path)
    res["not_read"] = [f"{n} {SAYS[k]}" for k, n in notes.items() if n]
    bound = min_mm - RES_MM
    for layer in order:
        if layers and layer not in layers:
            continue
        its = items[layer]
        res["by_layer"][layer] = 0
        if not its:
            continue
        geoms = [g for g, _, _ in its]
        # the joined copper, its points under half of touching off the line between their neighbours taken out:
        # an edge's two segments an arithmetic step apart would read as a vertex with no edge beyond it
        u = shapely.union_all(geoms).simplify(TOUCH_MM / 2)
        (px, py, qx, qy, d), edges, run = _facing(shapely, np, u, bound)
        if not len(d):
            continue
        # one place: pairs between the same two edges, and pairs whose middles lie within the minimum of each other
        mx, my = (px + qx) / 2, (py + qy) / 2
        mids = shapely.points(mx, my)
        group = list(range(len(d)))

        def root(i):
            while group[i] != i:
                group[i] = group[group[i]]
                i = group[i]
            return i

        def join(i, j):
            ri, rj = root(int(i)), root(int(j))
            if ri != rj:
                group[ri] = rj
        for i, j in zip(*STRtree(mids).query(mids, predicate="dwithin", distance=min_mm)):
            join(i, j)
        seen: dict = {}
        for i, key in enumerate(map(tuple, edges.tolist())):
            join(i, seen.setdefault(key, i))
        places: dict = {}
        for i in range(len(d)):
            places.setdefault(root(i), []).append(i)
        tree = STRtree(geoms)
        for ids in places.values():
            k = min(ids, key=lambda i: d[i])
            pts = [p for i in ids for p in run[i]]
            if len(pts) > 300:
                pts = pts[::len(pts) // 150]
            length = max((hyp(p[0] - o[0], p[1] - o[1]) for n, p in enumerate(pts) for o in pts[n + 1:]), default=0.0)
            ends = [shapely.Point(px[k], py[k]), shapely.Point(qx[k], qy[k])]
            near = sorted({(its[i][1], its[i][2]) for e in ends for i in tree.query(e, predicate="dwithin", distance=1e-5)})
            nets = sorted({n for n, _ in near})
            res["places"].append({"layer": layer, "x": round(float(mx[k]), 3), "y": round(-float(my[k]), 3),
                                  "gap_mm": round(float(d[k]), 4), "length_mm": round(length, 3), "nets": nets,
                                  "same_net": len(nets) <= 1, "between": [w for _, w in near]})
            res["by_layer"][layer] += 1
    res["places"].sort(key=lambda p: (p["gap_mm"], p["layer"], p["x"], p["y"]))
    res["count"] = len(res["places"])
    res["seconds"] = round(time.time() - t0, 1)
    return res


def _mil(mm: float) -> str:
    return f"{mm:g} mm ({mm / 0.0254:.1f} mil)"


def place_line(p: dict) -> str:
    """One place as one line, the text `pcb drc` quotes too."""
    names = list(dict.fromkeys(p["between"]))
    if len(names) == 1:
        between = f"{names[0]} and itself"
    else:
        between = " / ".join(names[:4]) + (f" / {len(names) - 4} more" if len(names) > 4 else "")
    nets = ("net " + (p["nets"][0] if p["nets"] and p["nets"][0] else "none")) if p["same_net"] \
        else "nets " + ", ".join(n or "none" for n in p["nets"])
    return (f"{p['layer']} ({p['x']:.3f}, {p['y']:.3f}) {p['gap_mm']:.4f} mm apart for {p['length_mm']:.2f} mm, "
            f"{'same net, ' if p['same_net'] else ''}{nets}: {between}")


def head(res: dict) -> str:
    """The one line: the count, the minimum and where it came from, the count by layer."""
    if not res["judged"]:
        return (f"copper gaps: NOT JUDGED, {res['min_from']}: pcb gaps {res['board']} --min MM, "
                f"or pcb rules {res['board']} --template NAME writes the fab's minimums into the project")
    by = ", ".join(f"{l} {n}" for l, n in res["by_layer"].items() if n)
    return (f"copper gaps under {_mil(res['min_mm'])}, {res['min_from']}, any nets: {res['count']}"
            + (f" ({by})" if by else ""))


def drc_line(res: dict) -> str:
    """The one line `pcb drc` prints: the count, how many between one net's copper and how many between two
    nets', by layer, and the verb that lists them. Reported; not one of drc's errors."""
    if not res["judged"] or not res["count"]:
        return head(res)
    same = sum(1 for p in res["places"] if p["same_net"])
    by = ", ".join(f"{l} {n}" for l, n in res["by_layer"].items() if n)
    return (f"copper gaps under {_mil(res['min_mm'])}, {res['min_from']}, any nets: {res['count']}, same net {same}, "
            f"different nets {res['count'] - same} ({by}); reported, not among the errors; each place: pcb gaps {res['board']} --all")


_LOOK_LAYER = {"F.Cu": "top", "B.Cu": "bottom", "In1.Cu": "in1", "In2.Cu": "in2"}


def lines(res: dict, every: bool = False) -> list[str]:
    """The report: the head line, the places (the narrowest few, or every one), what was not read, the next step."""
    out = [head(res)]
    if not res["judged"]:
        return out
    show = res["places"] if every else res["places"][:WORST]
    out += ["  " + place_line(p) for p in show]
    if len(res["places"]) > len(show):
        out.append(f"  ... {len(res['places']) - len(show)} more: pcb gaps {res['board']} --all")
    out += [f"  not read: {n}" for n in res["not_read"]]
    if res["places"]:
        p = res["places"][0]
        b = res["board"]
        lay = _LOOK_LAYER.get(p["layer"], p["layer"])
        out.append(f"next: pcb look {b} \" {p['x'] - 1:.1f},{p['y'] - 1:.1f},2,2\" --layer {lay}")
    return out


def run(a) -> int:
    """pcb gaps BOARD [--min MM] [--layer L] [--all] [--json]."""
    if not Path(a.file).exists():
        raise SystemExit(f"{a.file}: no such board")
    if Path(a.file).suffix.lower() != ".kicad_pcb":
        raise SystemExit("gaps takes a KiCad board (.kicad_pcb)")
    if a.min is not None and a.min <= 0:
        raise SystemExit("--min is a width in mm, over 0")
    res = find(Path(a.file), a.min, set(a.layer) if a.layer else None, a.project)
    if a.json:
        print(json.dumps(res, indent=1))
    else:
        print(f"{Path(a.file).name}: " + "\n".join(lines(res, a.all)))
        if res["judged"]:
            print(f"  read the pours as filled in the file, {res['seconds']:g} s; pcb drc {a.file} refills them first and runs this")
    return 2 if not res["judged"] else (1 if res["count"] else 0)
