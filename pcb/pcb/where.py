# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb where: every clear spot a part fits on a board, ranked; the nearest
clear spot for a via.

A part is tried at every point of a grid around an origin, at 0, 90, 180
and 270 degrees. A spot is clear when, in the claims grid the router and
tuck share, the part's extent meets no other part's body and no edge,
its pads meet no copper on their layers (a pad, a track, a via), and the
extent lies inside the outline. Copper under the body is not in the way.
A track that ends on one of the part's own pads is its own wire, carried
by a move, and refuses nothing. A via on a poured net with no track
ending on it is a stitching via: under a pad it does not refuse the
spot, it is listed, and the best spot names a drag that moves it clear.
A connector's legend band (route.legend_bands: the strip its pin names
take on the silk) refuses a part's body as another part would, but for a
small part (SMALL) beside a connector whose names can move: its pins are
through-hole and no part stands under the band on the back, so `pcb silk
--pins J --side bottom` prints them there. Such a spot is offered, ranked
BAND_COST mm behind a band-free one, and named with the move it costs
(svf: three 0603s to ground on the output tracks found no spot
beside those tracks, the strip between the caps and J1 being J1's band).
Spots are ranked on ratline: millimetres of
straight line from each of the part's pads to the nearest pad of that
net on another part, poured nets left out, since the pour joins them.
With --near, distance from that pin comes first.

The origin is the centre of the pads the part connects to, or --near's
pin, or --at's point. Nothing is written to the board. The
MIDI opto's spot took two scratch searches and four tuck trials by
hand, and "four tuck trials is a missing verb".
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

from . import board as B
from .route import Claims, Rules, extent, legend_bands, say_bands
from .tuck import _place

ANGLES = (0, 90, 180, 270)
FOLD = 2.0          # mm: a spot this close to a better one at the same angle is folded into it
SMALL = 4.0         # mm: a part no longer than this, courtyard and all, may stand in a band whose names can move (an 0603 is 3.3, a SOT-23 3.6)
BAND_COST = 1.0     # mm added to a band spot's leading figure (near, else ratline): a band-free spot that close wins


@dataclass
class Via:
    x: float            # board frame, Y up
    y: float
    r: float
    net: str
    tracks: int         # track ends on it
    stitch: bool        # a poured net, no track on it


@dataclass
class Context:
    pour: set           # net names with a zone
    vias: list          # Via
    bands: list = field(default_factory=list)    # route.Band: each connector's legend strip


@dataclass
class Spot:
    x: float
    y: float
    angle: int
    ratline: float
    dist: float
    box: tuple
    near: float = 0.0
    vias: list = field(default_factory=list)
    now: bool = False
    pads: list = field(default_factory=list)     # each pad's box at this spot: what a stitching via must clear
    band: list = field(default_factory=list)     # the connectors whose legend band the part stands in; their names go to the back
    by_near: bool = False                        # ranked on near first (--near)

    @property
    def key(self):
        cost = BAND_COST if self.band else 0.0
        return (round(self.near + (cost if self.by_near else 0.0), 1), round(self.ratline + (0.0 if self.by_near else cost), 1),
                len(self.vias), round(self.dist, 1))

    def command(self, ref: str) -> str:
        return f"put {ref} {self.x:g} {self.y:g} {self.angle}"


def context(doc: list, b: B.Board) -> Context:
    """Pour nets and every via, from the file: the loaded board keeps a via
    only as a zero-length trace per layer, with no word of what ends on it."""
    from lcsc2kicad import sx
    from .kicad import _net_table
    names = _net_table(doc)
    def net_name(n) -> str:
        q = sx.get(n, "net")
        if q is None or len(q) < 2:
            return ""
        if len(q) > 2:
            return str(q[2])
        return str(q[1]) if isinstance(q[1], sx.Str) or not str(q[1]).lstrip("-").isdigit() else names.get(int(q[1]), "")
    pour = {net_name(z) for z in doc if isinstance(z, list) and z and z[0] == "zone"} - {""}
    ends: dict[tuple, int] = {}
    for n in doc:
        if isinstance(n, list) and n and n[0] == "segment":
            for k in ("start", "end"):
                x, y = sx.floats(n, k)
                key = (round(x, 3), round(y, 3))
                ends[key] = ends.get(key, 0) + 1
    vias = []
    for n in doc:
        if isinstance(n, list) and n and n[0] == "via":
            x, y = sx.floats(n, "at")
            net = net_name(n)
            t = ends.get((round(x, 3), round(y, 3)), 0)
            vias.append(Via(x, -y, (sx.floats(n, "size") or [0.6])[0] / 2, net, t, t == 0 and net in pour))
    return Context(pour, vias, legend_bands(b, doc))


def _inside(poly, x, y) -> bool:
    hit = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def movable_bands(b: B.Board, bands: list) -> list:
    """The bands whose names can print on the back instead: a connector
    with through-hole pins (silk._lines reads them from the back) and no
    part's body on the other side over the band."""
    out = []
    for bd in bands:
        c = b.component(bd.ref)
        if c is None or not [p for p in c.pads if p.numbered and p.side == "Both"]:
            continue
        back = "Top" if bd.layer == 1 else "Bottom"
        x0, y0, x1, y1 = bd.box
        if any(o.side == back and o.ref != bd.ref and (e := extent(o))[0] < x1 and e[2] > x0 and e[1] < y1 and e[3] > y0
               for o in b.components):
            continue
        out.append(bd)
    return out


def _grid(cl: Claims, lay: int, own: set, x0, y0, x1, y1, kind: str, open_bands: set = frozenset()):
    """A summed-area table of blocked cells over a window: a box test in four
    lookups. kind "body": other parts' bodies and the edge, what a part's
    extent must clear. kind "copper": pads, tracks, vias and the edge, what
    a part's pads must clear. kind "band": only the bands in open_bands,
    which kind "body" then leaves open. Copper under a body is not in the way: traces
    run under bodies (route.Claims.blocker), and on the dock a via under the
    MIDI opto's middle refused the spot it sat in, routed."""
    i0, j0 = Claims.cell(x0, y0)
    i1, j1 = Claims.cell(x1, y1)
    W, H = i1 - i0 + 1, j1 - j0 + 1
    blocked = [bytearray(W) for _ in range(H)]
    for (i, j), o in cl.cells[lay].items():
        if not (i0 <= i <= i1 and j0 <= j <= j1) or o in own:
            continue
        copper = "." in o or o in ("trace", "edge", "keepout")
        if (kind == "copper" and copper) or (kind == "body" and (not copper or o in ("edge", "keepout"))):
            blocked[j - j0][i - i0] = 1
    if kind in ("body", "band"):          # a legend band: taken for bodies, open to copper
        for (i, j), o in cl.bands[lay].items():
            if i0 <= i <= i1 and j0 <= j <= j1 and o not in own and (o in open_bands) == (kind == "band"):
                blocked[j - j0][i - i0] = 1
    S = [[0] * (W + 1)]
    for jj in range(H):
        row, prev, cur = 0, S[jj], [0] * (W + 1)
        line = blocked[jj]
        for ii in range(W):
            row += line[ii]
            cur[ii + 1] = prev[ii + 1] + row
        S.append(cur)
    return i0, j0, W, H, S


def _blocked(g, x0, y0, x1, y1) -> bool:
    i0, j0, W, H, S = g
    a0, b0 = Claims.cell(x0, y0)
    a1, b1 = Claims.cell(x1, y1)
    a0, a1, b0, b1 = a0 - i0, a1 - i0, b0 - j0, b1 - j0
    if a0 < 0 or b0 < 0 or a1 >= W or b1 >= H:
        return True
    return S[b1 + 1][a1 + 1] - S[b0][a1 + 1] - S[b1 + 1][a0] + S[b0][a0] > 0


def spots(b: B.Board, r: Rules, ctx: Context, ref: str, near: str | None = None, at: tuple | None = None,
          radius: float = 20.0, step: float = 0.5, fold: bool = True, held: dict | None = None, edge: bool = True,
          accept=None, checked: int = 25):
    """(ranked spots, how many fit, origin, near net name). Board frame, Y up, degrees as put takes them.
    held: ref -> [x0, y0, x1, y1, layer], spots offered to other parts, refused as a body would be.
    accept(spot) -> (kind, why) or None: the caller's own refusal (`pcb where`: put's check and the
    near gate's landing), asked of the spots in rank order, best first, until `checked` are taken; a
    spot it refuses is not ranked, and refused["accept"] counts each kind with its first reason.
    The board edge is a wall only round an origin on the board, tuck's rule: an
    origin off the outline (a block staged alone), or edge=False (seed's placeholder outline),
    searches with no edge, and refused["island"] says so."""
    part = b.component(ref)
    if part is None:
        raise SystemExit(f"no component {ref!r}; refs: " + " ".join(sorted(c.ref for c in b.components)))
    pour_ids = {k for k, v in b.nets.items() if v in ctx.pour}
    stitch = [v for v in ctx.vias if v.stitch]
    sv = {(round(v.x, 3), round(v.y, 3)) for v in stitch}
    b2 = copy.copy(b)
    b2.traces = [t for t in b.traces if not (len(t.points) == 2 and t.points[0][:2] == t.points[1][:2]
                                             and (round(t.points[0][0], 3), round(t.points[0][1], 3)) in sv)]
    # a track that ends on one of the part's own pads is the part's own wire:
    # a move carries it, so it refuses no spot. Counted as an obstacle, the
    # dock's U6 fit nowhere, not even where it sat routed
    def on_own_pad(x, y) -> bool:
        for q in part.pads:
            hw, hh = q.style.width / 2 + 0.01, (q.style.height or q.style.width) / 2 + 0.01
            dx, dy = x - q.x, y - q.y
            if abs(dx * math.cos(q.angle) + dy * math.sin(q.angle)) <= hw and abs(-dx * math.sin(q.angle) + dy * math.cos(q.angle)) <= hh:
                return True
        return False
    b2.traces = [t for t in b2.traces if not (len(t.points) == 2 and t.points[0][:2] != t.points[1][:2]
                                              and (on_own_pad(*t.points[0][:2]) or on_own_pad(*t.points[1][:2])))]
    bands = [bd for bd in ctx.bands if bd.ref != ref]      # a connector's own band moves with it
    say_bands(bands)
    lay = 1 if part.side == "Bottom" else 0
    own = {part.ref} | {f"{part.ref}.{p.number}" for p in part.pads}
    partners: dict[int, list] = {}
    for c in b.components:
        if c.ref == ref:
            continue
        for p in c.pads:
            if p.net >= 0 and p.net not in pour_ids:
                partners.setdefault(p.net, []).append((p.x, p.y))
    near_net = None
    if near:
        nref, _, num = near.partition(".")
        nc = b.component(nref)
        q = next((p for p in (nc.pads if nc else []) if p.number == num), None)
        if q is None:
            raise SystemExit(f"--near {near}: no such pad")
        ox, oy, near_net = q.x, q.y, q.net
    elif at:
        ox, oy = at
    else:
        pts = [pt for p in part.pads if p.net in partners for pt in partners[p.net]]
        ox, oy = (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts)) if pts else (part.x, part.y)
    poly = [(x, y) for x, y, _ in b.outline]
    island = len(poly) > 2 and (not edge or not _inside(poly, ox, oy))
    if island:
        b2.outline = []                                   # no edge to keep to, and none claimed
        poly = []
    cl = Claims(b2, r, bands)
    shapes = {a: _place(part, 0.0, 0.0, a) for a in ANGLES}
    exts = {a: extent(c0) for a, c0 in shapes.items()}
    reach = radius + max(max(abs(v) for v in e) for e in exts.values()) + 1.0
    # the window takes in where the part stands now as well as the origin: a box
    # outside it reads as blocked, so a part clear where it sat, searched around
    # its partners with a small radius, was reported refused by a body
    win = (min(ox, part.x) - reach, min(oy, part.y) - reach, max(ox, part.x) + reach, max(oy, part.y) + reach)
    ex = exts[0]
    small = max(ex[2] - ex[0], ex[3] - ex[1]) <= SMALL
    open_bands = {bd.owner for bd in movable_bands(b, bands) if bd.layer == lay} if small else set()
    gbody = _grid(cl, lay, own, *win, kind="body", open_bands=open_bands)
    gband = _grid(cl, lay, own, *win, kind="band", open_bands=open_bands) if open_bands else None
    gcu = {lay: _grid(cl, lay, own, *win, kind="copper")}
    if any(p.side == "Both" for p in part.pads):
        gcu[1 - lay] = _grid(cl, 1 - lay, own, *win, kind="copper")
    n = max(1, int(round(radius / step)))
    cands = [(round(ox + i * step, 4), round(oy + j * step, 4)) for i in range(-n, n + 1) for j in range(-n, n + 1) if i * i + j * j <= n * n]
    now_deg = int(round(math.degrees(part.angle))) % 360
    out = []
    refused = {"outline": 0, "body": 0, "copper": 0, "held": 0, "island": island, "accept": {}}
    holds = [h[:4] for k, h in (held or {}).items() if k != ref and (len(h) < 5 or h[4] == lay)]
    nearest_blocked: list = []                  # (distance, box) of refused spots, for naming what is in the way
    for a in ANGLES:
        c0 = shapes[a]
        x0, y0, x1, y1 = exts[a]
        # each pad's axis-aligned half size at this turn, and the copper layers it is on
        pbox = []
        for q in c0.pads:
            hw, hh = q.style.width / 2, (q.style.height or q.style.width) / 2
            ca, sa = abs(math.cos(q.angle)), abs(math.sin(q.angle))
            layers = tuple(gcu) if q.side == "Both" else (lay,)
            pbox.append((q.x, q.y, hw * ca + hh * sa, hw * sa + hh * ca, layers))
        pads = [(p.net, p.x, p.y) for p in c0.pads if p.net in partners]
        pts = cands + ([(part.x, part.y)] if a == now_deg else [])
        for cx, cy in pts:
            bx0, by0, bx1, by1 = cx + x0, cy + y0, cx + x1, cy + y1
            if poly and len(poly) > 2 and not all(_inside(poly, px, py) for px, py in ((bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1))):
                refused["outline"] += 1
                continue
            # other bodies are claimed grown by the clearance, so this box shrinks by
            # it: extents may touch, as KiCad's courtyard rule allows, and may not
            # overlap. Unshrunk, U7 was refused a hand-given spot, 0.2 mm off C19
            sh = min(r.clearance, (bx1 - bx0) / 4, (by1 - by0) / 4)
            if _blocked(gbody, bx0 + sh, by0 + sh, bx1 - sh, by1 - sh):
                refused["body"] += 1
                nearest_blocked.append((math.hypot(cx - ox, cy - oy), (bx0, by0, bx1, by1)))
                continue
            if any(bx0 + sh < h[2] and h[0] < bx1 - sh and by0 + sh < h[3] and h[1] < by1 - sh for h in holds):
                refused["held"] += 1
                continue
            if any(_blocked(gcu[L], cx + px - hx, cy + py - hy, cx + px + hx, cy + py + hy) for px, py, hx, hy, ls in pbox for L in ls):
                refused["copper"] += 1
                nearest_blocked.append((math.hypot(cx - ox, cy - oy), (bx0, by0, bx1, by1)))
                continue
            rat = sum(min(math.hypot(cx + px - qx, cy + py - qy) for qx, qy in partners[net]) for net, px, py in pads)
            nd = min((math.hypot(cx + p.x - ox, cy + p.y - oy) for p in c0.pads if p.net == near_net), default=0.0) if near_net is not None else 0.0
            m = r.clearance
            boxes = [(cx + px - hx, cy + py - hy, cx + px + hx, cy + py + hy) for px, py, hx, hy, _ls in pbox]
            under = [v for v in stitch if any(x0_ - v.r - m <= v.x <= x1_ + v.r + m and y0_ - v.r - m <= v.y <= y1_ + v.r + m for x0_, y0_, x1_, y1_ in boxes)]
            now = a == now_deg and abs(cx - part.x) < 1e-6 and abs(cy - part.y) < 1e-6
            band = []
            if gband is not None and _blocked(gband, bx0 + sh, by0 + sh, bx1 - sh, by1 - sh):
                m = r.clearance
                band = [bd.ref for bd in bands if bd.owner in open_bands and bx0 + sh < bd.box[2] + m and bx1 - sh > bd.box[0] - m
                        and by0 + sh < bd.box[3] + m and by1 - sh > bd.box[1] - m]
            out.append(Spot(cx, cy, a, rat, math.hypot(cx - ox, cy - oy), (bx0, by0, bx1, by1), nd, under, now, boxes, band, near_net is not None))
    out.sort(key=lambda s: s.key)
    if accept is not None:
        # the caller's refusal, best first: a spot `where` ranks and `put` then refuses, or the gate
        # cannot lay a run from, is no spot (summer: `best:` refused by put, "C1 on U1", rank 2
        # taken; ch32: C2's best under U3, where its run to U3.1 would not lay). Past `checked` spots
        # taken the rest stand unasked: only the top of the list is printed
        took, kept_, asked = 0, [], []
        for s in out:
            if took < checked and not (fold and any(k.angle == s.angle and math.hypot(k.x - s.x, k.y - s.y) < FOLD for k in asked)):
                no = accept(s)
                if no is not None:
                    kind, why = no
                    n_, first = refused["accept"].get(kind, (0, why))
                    refused["accept"][kind] = (n_ + 1, first)
                    continue
                took += 1
                asked.append(s)
            kept_.append(s)
        out = kept_
    fitting = len(out)
    if fold:
        kept = []
        for s in out:
            if s.now or not any(k.angle == s.angle and math.hypot(k.x - s.x, k.y - s.y) < FOLD for k in kept):
                kept.append(s)
        out = kept
    # what stands in the nearest refused spots, by owner: a part, "trace" for copper, "edge"
    from collections import Counter
    owners: Counter = Counter()
    for _d, (bx0, by0, bx1, by1) in sorted(nearest_blocked, key=lambda t: t[0])[:24]:
        i0, j0 = Claims.cell(bx0, by0)
        i1, j1 = Claims.cell(bx1, by1)
        seen = set()
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                o = cl.cells[lay].get((i, j))
                if o is not None and o not in own:
                    seen.add(o.split(".")[0] if o not in ("trace", "edge") else ("copper" if o == "trace" else o))
                o = cl.bands[lay].get((i, j))
                if o is not None:
                    seen.add(f"{o.split(':')[1]}'s legend band")
        owners.update(seen)
    refused["in_the_way"] = [o for o, _n in owners.most_common(6)]
    return out, fitting, (ox, oy), (b.nets.get(near_net, "") if near_net is not None else None), refused


def via_spots(b: B.Board, r: Rules, ctx: Context, x: float, y: float, keep_out=(), radius: float = 5.0, step: float = 0.1, top: int = 3):
    """(the via, [(x, y, mm moved), ...], clear where it is): the nearest
    spots, 0.3 mm or more from where it sits, where the via clears other
    nets' copper, other vias, pads, the edge and any keep-out box."""
    v = min(ctx.vias, key=lambda q: math.hypot(q.x - x, q.y - y), default=None)
    if v is None or math.hypot(v.x - x, v.y - y) > 0.05:
        raise SystemExit(f"where via ({x:g}, {y:g}): no via centred there; board frame, KiCad's Y negated")
    vid = next((k for k, name in b.nets.items() if name == v.net), -2)
    segs = []
    for t in b.traces:
        for (ax, ay, lay, _w0, _), (bx, by, _l, w, _) in zip(t.points, t.points[1:]):
            if (ax, ay) != (bx, by):
                segs.append((t.net, ax, ay, bx, by, w))
    pads = [p for c in b.components for p in c.pads]
    poly = [(px, py) for px, py, _ in b.outline]
    clr, hole = r.clearance, max(r.clearance, 0.25)
    def seg_d(px, py, ax, ay, bx, by):
        L2 = (bx - ax) ** 2 + (by - ay) ** 2
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / L2))
        return math.hypot(ax + t * (bx - ax) - px, ay + t * (by - ay) - py)
    def clear(px, py) -> bool:
        e = v.r + 0.3
        if poly and len(poly) > 2 and not all(_inside(poly, qx, qy) for qx, qy in ((px - e, py - e), (px + e, py - e), (px + e, py + e), (px - e, py + e))):
            return False
        for x0, y0, x1, y1 in keep_out:
            if x0 - v.r - clr <= px <= x1 + v.r + clr and y0 - v.r - clr <= py <= y1 + v.r + clr:
                return False
        for net, ax, ay, bx, by, w in segs:
            if net != vid and seg_d(px, py, ax, ay, bx, by) - v.r - w / 2 < clr:
                return False
        for o in ctx.vias:
            if o is not v and math.hypot(o.x - px, o.y - py) - v.r - o.r < hole:
                return False
        for p in pads:
            hw, hh = p.style.width / 2, (p.style.height or p.style.width) / 2
            dx, dy = px - p.x, py - p.y
            u = abs(dx * math.cos(p.angle) + dy * math.sin(p.angle)) - hw
            w_ = abs(-dx * math.sin(p.angle) + dy * math.cos(p.angle)) - hh
            gap = math.hypot(max(u, 0.0), max(w_, 0.0)) - v.r if (u > 0 or w_ > 0) else -1.0
            if gap < (clr if p.net != vid else 0.0):
                return False
        return True
    here = clear(v.x, v.y)
    n = int(round(radius / step))
    order = sorted(((i * step) ** 2 + (j * step) ** 2, i, j) for i in range(-n, n + 1) for j in range(-n, n + 1) if i * i + j * j <= n * n)
    found = []
    for _, i, j in order:
        px, py = round(v.x + i * step, 4), round(v.y + j * step, 4)
        # the spot it sits in is answered by `here`, not offered as a zero drag (the dock's GND via at 178.1)
        if math.hypot(px - v.x, py - v.y) < 0.3 or any(math.hypot(px - fx, py - fy) < 0.3 for fx, fy, _ in found):
            continue
        if clear(px, py):
            found.append((px, py, math.hypot(px - v.x, py - v.y)))
            if len(found) >= top:
                break
    return v, found, here
