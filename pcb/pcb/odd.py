# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb odd BOARD [--kind K] [--against OTHER] [--net GLOB] [--json] — the places where a routed board's copper is drawn strangely, counted by kind, each with its net, layer and X,Y

    pcb odd BOARD                  each kind with its count and its worst few places
    pcb odd BOARD --kind jog       every place of one kind (--kind all: every place of every kind)
    pcb odd BOARD --against OTHER  the two boards side by side, a row per kind, and the nets that have track on one and not the other
    pcb odd BOARD --net 'USB_*'    only the nets a glob names
    pcb odd BOARD --json           the same as one plain JSON object, every place in it

KiCad's DRC says whether copper is legal. This counts where it is drawn in a way a person looking at the
board stops at. It reads the board file alone: tracks, arcs, vias, pads and the pours as filled. No net
class and no rule file, but the board's minimum track width where a NAME.kicad_pro beside it gives one
(covers reads it). It gives no score and no total: every count is a list of places, the kinds are compared
one by one, and a kind's count on two boards means something only where the two route the same nets, which
--against checks and says. X,Y is the pcb frame (mm, Y up) that `pcb near BOARD X,Y` takes and
`pcb look BOARD X,Y,W,H` takes as a window's corner. Runs, bends, vias, mm of track and mm past the straight
way are printed as plain facts; vias are no kind. It writes nothing and its exit is 0 whatever it finds.

A run is the track between two places where something else joins: a pad, a via, a fork, the side of another
track of its net (an end on that track's copper, or whose own round end overlaps it by more than 0.02 mm;
a line or an arc). Its corners
are its bends. An arc is read by its true centre and sweep: a corner where its end tangents meet, an arc of
more than 90 degrees as that many equal corners. Two pieces within 3 degrees of one line are one straight
piece. The kinds, every number as the code has it:

    wrong-way  a run turns 180 degrees or more one way (179.5, for rounding) within 6 mm of track, and that
               turn is within 3 mm of a pad the run ends on: it left the pad and came back round. A bend
               inside that pad whose corner's copper shows 0.05 mm or less past the pad's edge is hidden
               and is not part of the turn
    curl       the same turn somewhere along a run, at no pad
    detour     a run more than 2 mm and a third longer than the straight way between its ends (the way on
               the eight headings). The 2 mm is steep: one routed 547-part board had 34 places at 1 mm,
               25 at 2 mm, 8 at 3 mm
    jog        two bends, one each way and within 10 degrees of equal, that move a track less than 0.45 mm
               to the side
    covers     a track more than 0.02 mm wider than the pad it ends on, measured across the track's heading;
               once a pad. A track wider than its via is not counted: that is the net class and the via
               size, the same on every route. Nor is a track no wider than the board's minimum track
               width: the board allows no narrower one (pcb via's stub on a pad narrower than that)
    grazes     a track that lies more than 0.02 mm over a pad of its own net and does not go into it; once a
               pad; the arms of a fork whose stem goes into the pad are not counted
    bead       a run that goes thinner in its middle and wider again, or wider for less than 1 mm, by
               0.05 mm or more of width
    sharp      one bend of more than 93 degrees
    twice      a track drawn over another on its layer between the same two ends (lengths within 0.05 mm,
               its middle on the other's copper); the narrower is named
    loop       a ring of track more than 1 mm round that joins what is joined already and does not lie
               within one pad or via; a via in a pad is that pad. The run named is the ring's longest, the
               longer way round
    dead-end   a run's end more than 0.02 mm clear of every pad, via and track of its net and not in its
               net's pour on that layer

The worst of a kind is the largest: degrees turned, mm past the straight way, mm to the side,
mm wider, mm of overlap, mm of width change, degrees, mm drawn twice, mm round the ring, mm of dead
track. A pad is read as its size box turned to its angle, a round or oval one as its true shape; a rounded
rectangle's corners are read square. What the file does not say is guessed and said in a `guess:` line with
its count: a custom or trapezoid pad read as its size box, a track with no width (0.2 mm) or no layer
(F.Cu), a via with no size (0.8 mm) or no layers (every layer), a pour with no fill in the file (its
outline). Copper joined only through a pour is not seen as joined: a ring closed through a pour is not
counted.
"""
from __future__ import annotations

import fnmatch
import json
import math
from pathlib import Path

KINDS = ("wrong-way", "curl", "detour", "jog", "covers", "grazes", "bead", "sharp", "twice", "loop", "dead-end")
SAYS = {
    "wrong-way": "a pad left the wrong way: the run comes back round within 6 mm",
    "curl": "a run turns back on itself, at no pad",
    "detour": "a run over 2 mm and a third past the straight way",
    "jog": "two bends that move a track under 0.45 mm aside",
    "covers": "a track wider than the pad it ends on",
    "grazes": "a track over the edge of a pad of its net, not into it",
    "bead": "a width that changes in the middle of a run",
    "sharp": "one bend of more than 93 degrees",
    "twice": "a track drawn over another between the same two ends",
    "loop": "a ring of track that joins what is joined already",
    "dead-end": "a track end on no pad, via, track or pour of its net",
}
UNIT = {"wrong-way": "deg", "curl": "deg", "detour": "mm over", "jog": "mm aside", "covers": "mm wider",
        "grazes": "mm over", "bead": "mm of width", "sharp": "deg", "twice": "mm", "loop": "mm round", "dead-end": "mm"}

CURL_DEG = 180.0        # a turn one way of this much or more: the track comes back
DEG_SLACK = 0.5         # less this, for rounding
CURL_MM = 6.0           # within this much run
PAD_MM = 3.0            # a curl this near a run's pad end is the pad left the wrong way
DETOUR_MM, DETOUR_X = 2.0, 4.0 / 3.0
JOG_MM = 0.45
JOG_DEG = 10.0          # a jog's two bends are equal within this
STRAIGHT_DEG = 3.0      # two pieces within this of one line are one straight piece
SHARP_DEG = 93.0
BEAD_MM = 1.0           # a wide stretch shorter than this
BEAD_STEP = 0.05        # a width change smaller than this is none
HIDDEN_MM = 0.05        # a bend in the run's end pad whose corner shows no more than this past the pad is hidden
OVER_MM = 0.02          # covers, grazes and dead-end: less than this is nothing
TWICE_MM = 0.05         # two tracks between the same ends are one drawn twice when their lengths agree within this
LOOP_MM = 1.0           # a ring shorter than this is none
WORST = 4               # places printed per kind without --kind

hyp = math.hypot


def _q(p):
    return (round(p[0] * 500), round(p[1] * 500))


def _turn(u, v) -> float:
    """The turn from heading u to heading v in degrees, signed, -180 to 180."""
    return math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]))


def _octile(a, b) -> float:
    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
    return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)


def _seg_dist(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
    return hyp(a[0] + t * dx - p[0], a[1] + t * dy - p[1])


class _Pad:
    """A pad as a box of half sizes hw x hh grown by r, turned to its angle: a circle is a point grown by its
    radius, an oval a line grown by half its width, anything else its size box with r 0."""

    def __init__(self, ref, p, net, layers):
        st = p.style
        w, h = st.width, st.height or st.width
        self.name, self.net, self.x, self.y, self.layers = f"{ref}.{p.number}", net, p.x, p.y, layers
        self.r = min(w, h) / 2 if st.name in ("circle", "oval") else 0.0
        self.hw, self.hh = w / 2 - self.r, h / 2 - self.r
        self.ca, self.sa = math.cos(p.angle), math.sin(p.angle)
        self.guess = st.name not in ("circle", "oval", "rect", "roundrect")
        e = hyp(w, h) / 2
        self.bb = (p.x - e, p.y - e, p.x + e, p.y + e)

    def on(self, layer) -> bool:
        return self.layers is None or layer in self.layers

    def _loc(self, p):
        dx, dy = p[0] - self.x, p[1] - self.y
        return dx * self.ca + dy * self.sa, -dx * self.sa + dy * self.ca

    def dist(self, p) -> float:
        """From a point to the pad's copper, 0 inside it."""
        u, v = self._loc(p)
        return max(hyp(max(abs(u) - self.hw, 0.0), max(abs(v) - self.hh, 0.0)) - self.r, 0.0)

    def dist_seg(self, a, b) -> float:
        """From a line a-b to the pad's copper, 0 where it goes in."""
        a, b = self._loc(a), self._loc(b)
        hw, hh = self.hw, self.hh
        # (the line clipped to the box: any of it left is inside)
        t0, t1, dx, dy = 0.0, 1.0, b[0] - a[0], b[1] - a[1]
        hit = True
        for d, lo, hi in ((dx, -hw - a[0], hw - a[0]), (dy, -hh - a[1], hh - a[1])):
            if abs(d) < 1e-12:
                if lo > 1e-12 or hi < -1e-12:
                    hit = False
                    break
            else:
                x, y = lo / d, hi / d
                t0, t1 = max(t0, min(x, y)), min(t1, max(x, y))
                if t0 > t1:
                    hit = False
                    break
        if hit:
            return 0.0
        d = min(hyp(max(abs(p[0]) - hw, 0.0), max(abs(p[1]) - hh, 0.0)) for p in (a, b))
        d = min([d] + [_seg_dist(c, a, b) for c in ((hw, hh), (hw, -hh), (-hw, hh), (-hw, -hh))])
        return max(d - self.r, 0.0)

    def inside(self, p) -> float:
        """How far inside the pad's edge a point in it lies."""
        u, v = self._loc(p)
        if self.r:
            return self.r - hyp(max(abs(u) - self.hw, 0.0), max(abs(v) - self.hh, 0.0))
        return min(self.hw - abs(u), self.hh - abs(v))

    def across(self, u) -> float:
        """How wide the pad is across heading u."""
        nx, ny = -u[1], u[0]
        return 2 * (self.hw * abs(nx * self.ca + ny * self.sa) + self.hh * abs(-nx * self.sa + ny * self.ca) + self.r)


def _arc_piece(layer, width, c, r, a0, sw, a=None, b=None) -> dict:
    """A piece of track along an arc: centre c, radius r, from angle a0 through sweep sw (radians, signed).
    Its corners stand for it in a run: one where the end tangents meet, an arc over 90 degrees as equal parts."""
    at = lambda t: (c[0] + r * math.cos(t), c[1] + r * math.sin(t))
    n = max(1, math.ceil(abs(sw) / (math.pi / 2) - 1e-9))
    sub = sw / n
    k = r / math.cos(sub / 2)
    corners = [(c[0] + k * math.cos(a0 + sub * (i + 0.5)), c[1] + k * math.sin(a0 + sub * (i + 0.5))) for i in range(n)]
    m = max(2, math.ceil(abs(sw) / math.radians(6)))
    pts = [at(a0 + sw * i / m) for i in range(m + 1)]
    pts[0], pts[-1] = a or pts[0], b or pts[-1]
    return dict(layer=layer, width=width, a=pts[0], b=pts[-1], corners=corners, pts=pts, len=r * abs(sw), arc=(c, r, a0, sw))


def _circle(a, m, b):
    """The arc from a through m to b: its centre, radius, start angle and signed sweep; None for three points on a line."""
    (x1, y1), (xm, ym), (x2, y2) = a, m, b
    d = 2 * (x1 * (ym - y2) + xm * (y2 - y1) + x2 * (y1 - ym))
    if abs(d) < 1e-9:
        return None
    ux = ((x1 * x1 + y1 * y1) * (ym - y2) + (xm * xm + ym * ym) * (y2 - y1) + (x2 * x2 + y2 * y2) * (y1 - ym)) / d
    uy = ((x1 * x1 + y1 * y1) * (x2 - xm) + (xm * xm + ym * ym) * (x1 - x2) + (x2 * x2 + y2 * y2) * (xm - x1)) / d
    a1, am, a2 = (math.atan2(y - uy, x - ux) for x, y in (a, m, b))
    tau = 2 * math.pi
    sw = (a2 - a1) % tau if ((am - a1) % tau) < ((a2 - a1) % tau) else -((a1 - a2) % tau)
    return (ux, uy), hyp(x1 - ux, y1 - uy), a1, sw


def _in_poly(p, poly) -> bool:
    x, y = p
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        (xi, yi), (xj, yj) = poly[i], poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _read(path: Path):
    """The board's pads, track pieces, vias and pours by net name, in the pcb frame (Y up), and what was guessed."""
    from lcsc2kicad import sx
    from . import kicad
    doc = kicad._doc(path)
    b = kicad.load(path, doc)
    guess = dict(width=0, layer=0, via_size=0, via_layers=0)
    cu = kicad.copper_index(doc)
    order = sorted(cu, key=lambda n: 0 if n == "F.Cu" else (10 ** 6 if n == "B.Cu" else cu[n]))

    def net_of(node) -> str:
        n = sx.get(node, "net")
        if n is None or len(n) < 2:
            return ""
        v = n[1]
        if isinstance(v, sx.Str) or (isinstance(v, str) and not v.lstrip("-").isdigit()):
            return str(v)
        return b.nets.get(int(v), "")

    def lay(node) -> str:
        if sx.get(node, "layer"):
            return str(sx.get(node, "layer")[1])
        guess["layer"] += 1
        return "F.Cu"

    def wid(node) -> float:
        if sx.get(node, "width"):
            return sx.floats(node, "width", 1)[0]
        guess["width"] += 1
        return 0.2

    pads: dict[str, list[_Pad]] = {}
    for c in b.components:
        for p in c.pads:
            name = b.nets.get(p.net, "")
            if not name or not p.copper:
                continue
            layers = None if p.side == "Both" else (("B.Cu",) if p.side == "Bottom" else ("F.Cu",))
            pads.setdefault(name, []).append(_Pad(c.ref, p, name, layers))
    pieces: dict[str, list[dict]] = {}
    vias: dict[str, list[tuple]] = {}
    for n in doc:
        if not (isinstance(n, list) and n):
            continue
        if n[0] == "segment" or (n[0] == "arc" and sx.get(n, "mid")):
            if not net_of(n):
                continue
            (ax, ay), (bx, by) = sx.floats(n, "start"), sx.floats(n, "end")
            a, e = (ax, -ay), (bx, -by)
            circ = None
            if n[0] == "arc":
                mx, my = sx.floats(n, "mid")
                circ = _circle(a, (mx, -my), e)
            if circ:
                pc = _arc_piece(lay(n), wid(n), *circ, a=a, b=e)
            else:
                pc = dict(layer=lay(n), width=wid(n), a=a, b=e, corners=[], len=hyp(ax - bx, ay - by), pts=[a, e], arc=None)
            if pc["len"] > 1e-6:
                pieces.setdefault(net_of(n), []).append(pc)
        elif n[0] == "via":
            vx, vy = sx.floats(n, "at")
            if sx.get(n, "size"):
                size = sx.floats(n, "size", 1)[0]
            else:
                size = 0.8
                guess["via_size"] += 1
            span = None                                   # every layer
            names = [str(x) for x in (sx.get(n, "layers") or [])[1:]]
            if len(names) >= 2 and all(x in order for x in names):
                i, j = sorted(order.index(x) for x in (names[0], names[-1]))
                span = frozenset(order[i:j + 1])
            else:
                guess["via_layers"] += 1
            vias.setdefault(net_of(n), []).append((vx, -vy, size, span))
    pours: dict = {}
    for z in b.pours or []:
        name, layer = b.nets.get(z.net, ""), kicad.copper_name(z.layer)
        for poly in (z.fills or [z.points]):
            if len(poly) >= 3:
                xs, ys = [q[0] for q in poly], [q[1] for q in poly]
                pours.setdefault((name, layer), []).append((min(xs), min(ys), max(xs), max(ys), poly, bool(z.fills)))
    return pads, pieces, vias, pours, guess


def _split(pieces: list[dict]) -> tuple[list[dict], dict]:
    """A track that ends on the side of another of its net and layer makes a fork there: the other, a line or
    an arc, is cut at that point, and the end is known by the cut's place (the dict returned: an end's place
    -> the place it joins)."""
    count: dict = {}
    for p in pieces:
        for e in (p["a"], p["b"]):
            k = (p["layer"], _q(e))
            count[k] = count.get(k, 0) + 1
    boxes = []
    for o in pieces:
        w = o["width"] / 2
        boxes.append((min(q[0] for q in o["pts"]) - w, min(q[1] for q in o["pts"]) - w, max(q[0] for q in o["pts"]) + w, max(q[1] for q in o["pts"]) + w))
    cuts: dict[int, list] = {}
    canon: dict = {}
    for i, p in enumerate(pieces):
        for e in (p["a"], p["b"]):
            if count[(p["layer"], _q(e))] != 1:
                continue
            for j, o in enumerate(pieces):
                bx, h = boxes[j], p["width"] / 2
                if j == i or o["layer"] != p["layer"] or e[0] < bx[0] - h or e[0] > bx[2] + h or e[1] < bx[1] - h or e[1] > bx[3] + h:
                    continue
                # (on the other's copper, or its own round end overlapping it)
                a, b, w = o["a"], o["b"], max(o["width"] / 2, o["width"] / 2 + h - OVER_MM)
                if o["arc"]:
                    c, r, a0, sw = o["arc"]
                    rel = ((math.atan2(e[1] - c[1], e[0] - c[0]) - a0) * (1 if sw > 0 else -1)) % (2 * math.pi)
                    if rel > abs(sw) or abs(hyp(e[0] - c[0], e[1] - c[1]) - r) > w:
                        continue
                    t = rel / abs(sw)
                    s = (c[0] + r * math.cos(a0 + sw * t), c[1] + r * math.sin(a0 + sw * t))
                else:
                    if _seg_dist(e, a, b) > w:
                        continue
                    t = max(0.0, min(1.0, ((e[0] - a[0]) * (b[0] - a[0]) + (e[1] - a[1]) * (b[1] - a[1])) / (o["len"] ** 2)))
                    s = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                if t * o["len"] < 4e-3:
                    s = a
                elif (1 - t) * o["len"] < 4e-3:
                    s = b
                else:
                    cuts.setdefault(j, []).append((t, s))
                ke, ks = (p["layer"], _q(e)), (p["layer"], _q(s))
                ks = canon.get(ks, ks)                    # (two ends that meet each other are one place, not each the other's)
                if ks != ke:
                    canon[ke] = ks
                break
    out = []
    for j, o in enumerate(pieces):
        if j not in cuts:
            out.append(o)
            continue
        stops = [(0.0, o["a"])] + sorted(cuts[j]) + [(1.0, o["b"])]
        for (t0, u), (t1, v) in zip(stops, stops[1:]):
            if hyp(u[0] - v[0], u[1] - v[1]) <= 1e-6:
                continue
            if o["arc"]:
                c, r, a0, sw = o["arc"]
                out.append(_arc_piece(o["layer"], o["width"], c, r, a0 + sw * t0, sw * (t1 - t0), a=u, b=v))
            else:
                out.append(dict(o, a=u, b=v, pts=[u, v], len=hyp(u[0] - v[0], u[1] - v[1])))
    return out, canon


def _along(way, far):
    """The point `far` mm along a run's corners."""
    for a, b in zip(way, way[1:]):
        s = hyp(b[0] - a[0], b[1] - a[1])
        if far <= s:
            f = far / max(s, 1e-9)
            return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        far -= s
    return way[-1]


def find(path: Path, nets: str | None = None) -> dict:
    """Every odd place on the board at `path`, and what its copper adds up to. `nets`: a glob, only those nets."""
    pads_by, pieces_by, vias_by, pours_by, guess = _read(Path(path))
    from . import kicad
    floor = kicad.min_track_width(Path(path)) or 0.0      # covers: a track at the board's minimum is as narrow as the board allows
    places: list[dict] = []
    tot = dict(runs=0, mm=0.0, astray=0.0, bends=0, vias=0)
    guessed = 0
    unfilled = 0
    with_track = []
    for net in sorted(pieces_by):
        if nets and not fnmatch.fnmatchcase(net, nets):
            continue
        with_track.append(net)
        pads, vias = pads_by.get(net, []), vias_by.get(net, [])
        tot["vias"] += len(vias)
        guessed += sum(1 for p in pads if p.guess)
        pieces, canon = _split(pieces_by[net])

        def key(l, at):
            k = (l, _q(at))
            return canon.get(k, k)

        def pad_at(l, at, reach=1e-6):
            best = None
            for i, p in enumerate(pads):
                if p.on(l) and p.bb[0] - reach <= at[0] <= p.bb[2] + reach and p.bb[1] - reach <= at[1] <= p.bb[3] + reach and p.dist(at) <= reach:
                    d = hyp(p.x - at[0], p.y - at[1])
                    if best is None or d < best[0]:
                        best = (d, i)
            return None if best is None else best[1]

        def via_at(l, at, reach=0.0):
            for i, v in enumerate(vias):
                if (v[3] is None or l in v[3]) and hyp(v[0] - at[0], v[1] - at[1]) <= v[2] / 2 + reach:
                    return i
            return None

        ends: dict = {}
        for k, p in enumerate(pieces):
            ends.setdefault(key(p["layer"], p["a"]), []).append((k, False))
            ends.setdefault(key(p["layer"], p["b"]), []).append((k, True))
        stop_memo: dict = {}

        def stops(l, at) -> bool:
            """Where a run stops: not just two pieces meeting, or a pad's middle, or a via's, or two tracks
            that leave a pad two ways."""
            k = key(l, at)
            if k in stop_memo:
                return stop_memo[k]
            e = ends.get(k, [])
            r = len(e) != 2
            if not r:
                v = via_at(l, at)
                r = v is not None and hyp(vias[v][0] - at[0], vias[v][1] - at[1]) < 0.06
            if not r:
                p = pad_at(l, at)
                if p is not None:
                    def out(x):
                        pc = pieces[x[0]]
                        a, b = (pc["b"], pc["corners"][-1] if pc["corners"] else pc["a"]) if x[1] else (pc["a"], pc["corners"][0] if pc["corners"] else pc["b"])
                        return b[0] - a[0], b[1] - a[1]
                    r = hyp(pads[p].x - at[0], pads[p].y - at[1]) < 0.03 or abs(_turn(out(e[0]), out(e[1]))) < 120.0
            stop_memo[k] = r
            return r

        # ---- the runs
        runs: list[dict] = []
        used = [False] * len(pieces)
        for rnd in (0, 1):                                    # (the second round takes rings, which stop nowhere)
            for s in range(len(pieces)):
                for back in (False, True):
                    if used[s]:
                        break
                    frm = pieces[s]["b"] if back else pieces[s]["a"]
                    if rnd == 0 and not stops(pieces[s]["layer"], frm):
                        continue
                    way, lst, ln, widths = [frm], [], 0.0, []
                    k, rev = s, back
                    while True:
                        used[k] = True
                        lst.append(k)
                        p = pieces[k]
                        way.extend(reversed(p["corners"]) if rev else p["corners"])
                        to = p["a"] if rev else p["b"]
                        way.append(to)
                        ln += p["len"]
                        if widths and abs(widths[-1][0] - p["width"]) < 2e-3:
                            widths[-1][1] += p["len"]
                        else:
                            widths.append([p["width"], p["len"]])
                        if stops(p["layer"], to):
                            break
                        nxt = next((e for e in ends[key(p["layer"], to)] if not used[e[0]]), None)
                        if nxt is None:
                            break
                        k, rev = nxt
                    w2: list = []                             # corners only: a point on a straight line is none
                    for p in way:
                        if w2 and hyp(w2[-1][0] - p[0], w2[-1][1] - p[1]) < 4e-3:
                            continue
                        if len(w2) >= 2 and abs(_turn((w2[-1][0] - w2[-2][0], w2[-1][1] - w2[-2][1]), (p[0] - w2[-1][0], p[1] - w2[-1][1]))) < STRAIGHT_DEG:
                            w2.pop()
                        w2.append(p)
                    if len(w2) < 2:
                        continue
                    l = pieces[s]["layer"]
                    v = via_at(l, w2[0])                       # a speck that lies in its via's own copper is no run
                    if v is not None and all(hyp(vias[v][0] - p[0], vias[v][1] - p[1]) <= vias[v][2] / 2 for p in w2):
                        continue
                    runs.append(dict(layer=l, way=w2, len=ln, widths=widths, pieces=lst, pad=[pad_at(l, w2[0]), pad_at(l, w2[-1])],
                                     via=[via_at(l, w2[0]), via_at(l, w2[-1])], ends=[frm, to], width=max(w[0] for w in widths)))
        # (the order of the file is not the order of the report)
        runs.sort(key=lambda r: (r["layer"], min(r["way"][0], r["way"][-1]), max(r["way"][0], r["way"][-1]), r["len"], r["width"]))

        def say(kind, layer, at, size, what):
            places.append(dict(kind=kind, net=net, layer=layer, x=round(at[0], 3), y=round(at[1], 3), size=round(size, 3), what=what))

        # ---- what each run joins: the pad, via or fork each end lies in. A via in a pad is that pad
        via_pad: dict = {}
        for i, v in enumerate(vias):
            for l in (v[3] or ("F.Cu", "B.Cu")):
                p = pad_at(l, (v[0], v[1]))
                if p is not None:
                    via_pad[i] = p
                    break
        for r in runs:
            names = []
            for e in (0, 1):
                if r["via"][e] is not None:
                    v = r["via"][e]
                    names.append(("p", via_pad[v]) if v in via_pad else ("v", v))
                elif r["pad"][e] is not None:
                    names.append(("p", r["pad"][e]))
                else:
                    names.append(("n", key(r["layer"], r["ends"][e])))
            r["joins"] = names
        # ---- twice: a track drawn over another between the same two ends; the widest stays, the others are named
        groups: dict = {}
        for r in runs:
            if r["joins"][0] != r["joins"][1]:
                groups.setdefault((r["layer"], frozenset(r["joins"])), []).append(r)
        for g in groups.values():
            kept: list = []
            for r in sorted(g, key=lambda r: -r["width"]):
                mid = _along(r["way"], r["len"] / 2)
                over = next((k for k in kept if abs(k["len"] - r["len"]) < TWICE_MM
                             and min(_seg_dist(mid, a, b) for a, b in zip(k["way"], k["way"][1:])) <= (k["width"] + r["width"]) / 2), None)
                if over is None:
                    kept.append(r)
                    continue
                r["twice"] = True
                say("twice", r["layer"], mid, r["len"], f"{r['len']:.2f} mm of {r['width']:g} mm track drawn over a {over['width']:g} mm track between the same two ends")
        # ---- loops: the runs as a graph; the shortest runs make the tree, and every run left over closes a ring
        # and is its longest run
        tree: dict = {}
        up: dict = {}

        def root(a):
            while up.setdefault(a, a) != a:
                up[a] = up[up[a]]
                a = up[a]
            return a

        def path_len(a, b) -> float:
            seen, todo = {a: 0.0}, [a]
            while todo:
                x = todo.pop()
                for y, ln in tree.get(x, []):
                    if y not in seen:
                        seen[y] = seen[x] + ln
                        todo.append(y)
            return seen.get(b, 0.0)

        for r in sorted((r for r in runs if not r.get("twice")), key=lambda r: (r["len"], r["layer"], min(r["way"][0], r["way"][-1]), max(r["way"][0], r["way"][-1]))):
            a, b = r["joins"]
            if a == b:
                # (a run that leaves a pad or via and comes back to it is a ring; one that stays in its copper is none)
                def within(pt):
                    if a[0] == "n":
                        return False
                    if a[0] == "p" and pads[a[1]].dist(pt) <= r["width"] / 2:
                        return True
                    return any(hyp(v[0] - pt[0], v[1] - pt[1]) <= v[2] / 2 for i, v in enumerate(vias) if (a[0] == "v" and i == a[1]) or (a[0] == "p" and via_pad.get(i) == a[1]))
                ring = r["len"] if not all(within(pt) for pt in r["way"]) else 0.0
            elif root(a) != root(b):
                up[root(a)] = root(b)
                tree.setdefault(a, []).append((b, r["len"]))
                tree.setdefault(b, []).append((a, r["len"]))
                continue
            else:
                ring = r["len"] + path_len(a, b)
            if ring > LOOP_MM:
                say("loop", r["layer"], _along(r["way"], r["len"] / 2), ring, f"a ring {ring:.1f} mm round joins what is joined already; this run, {r['len']:.1f} mm, is its longest")

        # ---- dead ends: a run's end on nothing of its net
        for r in runs:
            w = r["width"] / 2
            for e in (0, 1):
                at = r["way"][0] if e == 0 else r["way"][-1]
                if len(ends.get(key(r["layer"], r["ends"][e]), [])) != 1:
                    continue
                if pad_at(r["layer"], at, w - OVER_MM) is not None or via_at(r["layer"], at, w - OVER_MM) is not None:
                    continue
                inp = False
                for x0, y0, x1, y1, poly, filled in pours_by.get((net, r["layer"]), []):
                    if x0 <= at[0] <= x1 and y0 <= at[1] <= y1 and _in_poly(at, poly):
                        inp = True
                        unfilled += 0 if filled else 1
                        break
                if not inp:
                    say("dead-end", r["layer"], at, r["len"], f"a {r['len']:.2f} mm run ends on no pad, via, track or pour of its net")

        # ---- a pad a track of its net lies over without going in
        for p in pads:
            worst, into = {}, set()
            for r in runs:
                if not p.on(r["layer"]):
                    continue
                over = 0.0
                for k in r["pieces"]:
                    t = pieces[k]
                    w = t["width"] / 2
                    lo = min(q[0] for q in t["pts"]), min(q[1] for q in t["pts"])
                    hi = max(q[0] for q in t["pts"]), max(q[1] for q in t["pts"])
                    if lo[0] - w > p.bb[2] or hi[0] + w < p.bb[0] or lo[1] - w > p.bb[3] or hi[1] + w < p.bb[1]:
                        continue
                    near = min(p.dist_seg(u, v) for u, v in zip(t["pts"], t["pts"][1:]))
                    if near <= 1e-6:                          # its middle line goes into the pad: it is in it
                        over = 0.0
                        into |= {key(r["layer"], e) for e in r["ends"]}
                        break
                    if near < w - OVER_MM:
                        over = max(over, w - near)
                if over:
                    worst.setdefault(r["layer"], []).append((over, r))
            for l, found in worst.items():
                # (a fork beside the pad whose stem goes in: its arms are the stem's, not a track over the side)
                found = [o for o, r in found if not any(key(l, e) in into for e in r["ends"])]
                if found:
                    say("grazes", l, (p.x, p.y), max(found), f"a track lies {max(found):.2f} mm over the side of {p.name} and does not go in")

        # ---- each run by itself
        covered: dict = {}
        covers: dict = {}
        for r in runs:
            l, way, n = r["layer"], r["way"], len(r["way"])
            dirs = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(way, way[1:])]
            turns = [_turn(u, v) for u, v in zip(dirs, dirs[1:])]
            steps = [hyp(*d) for d in dirs]
            tot["runs"] += 1
            tot["mm"] += r["len"]
            tot["bends"] += len(turns)

            def shows(e, pt) -> float | None:
                """How far the copper of a corner at pt shows past the pad at end e; None when pt is not in that pad."""
                if r["pad"][e] is None or pads[r["pad"][e]].dist(pt) > 1e-6:
                    return None
                return (r["widths"][0][0] if e == 0 else r["widths"][-1][0]) / 2 - pads[r["pad"][e]].inside(pt)

            # (a bend hidden inside the pad the run ends on is no part of a turn back)
            seen = [0.0 if any((s := shows(e, way[i + 1])) is not None and s <= HIDDEN_MM for e in (0, 1)) else t for i, t in enumerate(turns)]
            k = 0
            while k < len(seen):                              # the most a run turns one way within CURL_MM
                acc, far, e, best = 0.0, 0.0, k, (0.0, k)
                while e < len(seen):
                    if e > k:
                        far += steps[e]
                    if far > CURL_MM:
                        break
                    acc += seen[e]
                    if abs(acc) > best[0]:
                        best = (abs(acc), e)
                    e += 1
                if best[0] >= CURL_DEG - DEG_SLACK:
                    lead, tail = sum(steps[:k + 1]), sum(steps[best[1] + 1:])
                    who = r["pad"][0] if lead < PAD_MM and r["pad"][0] is not None else (r["pad"][1] if tail < PAD_MM else None)
                    at = way[(k + best[1]) // 2 + 1]
                    if who is not None:
                        say("wrong-way", l, at, best[0], f"turns {best[0]:.0f} degrees out of {pads[who].name}")
                    else:
                        say("curl", l, at, best[0], f"turns {best[0]:.0f} degrees")
                    k = best[1] + 1
                else:
                    k += 1
            straight = _octile(way[0], way[-1])
            tot["astray"] += max(r["len"] - straight, 0.0)
            if r["len"] > straight * DETOUR_X + DETOUR_MM:
                say("detour", l, way[n // 2], r["len"] - straight, f"{r['len']:.1f} mm where the straight way is {straight:.1f}")
            for k in range(len(turns)):
                if abs(turns[k]) > SHARP_DEG:
                    say("sharp", l, way[k + 1], abs(turns[k]), f"{abs(turns[k]):.0f} degrees at one point")
                if k + 1 < len(turns) and turns[k] * turns[k + 1] < 0 and abs(turns[k] + turns[k + 1]) < JOG_DEG:
                    aside = steps[k + 1] * math.sin(math.radians(abs(turns[k])))
                    if aside < JOG_MM:
                        say("jog", l, ((way[k + 1][0] + way[k + 2][0]) / 2, (way[k + 1][1] + way[k + 2][1]) / 2), aside, f"{aside:.2f} mm to the side")
            for e in (0, 1):
                at, nxt = (way[0], way[1]) if e == 0 else (way[-1], way[-2])
                w = r["widths"][0][0] if e == 0 else r["widths"][-1][0]
                if r["pad"][e] is None:
                    continue
                p = pads[r["pad"][e]]
                d = (nxt[0] - at[0], nxt[1] - at[1])
                h = max(hyp(*d), 1e-9)
                wide = p.across((d[0] / h, d[1] / h))
                if w > wide + OVER_MM and w > floor + 1e-6 and covered.get((l, r["pad"][e]), 0.0) < w - wide:
                    covered[(l, r["pad"][e])] = w - wide
                    covers[(l, r["pad"][e])] = (at, f"{w:g} mm track on {p.name}, {wide:.3g} mm across")
            ws = r["widths"]
            for k in range(1, len(ws) - 1):
                (w, ln), a, b = ws[k], ws[k - 1][0], ws[k + 1][0]
                step = min(a, b) - w if w < a else w - max(a, b)
                if step < BEAD_STEP or not ((w < a and w < b) or (w > a and w > b and ln < BEAD_MM)):
                    continue
                at = _along(way, min(sum(x[1] for x in ws[:k]) + ln / 2, sum(steps)))   # (along the corners: near the place on a run with arcs)
                say("bead", l, at, step, f"{w:g} mm between {a:g} and {b:g}" if w < a else f"{w:g} mm for {ln:.2f} mm, between {a:g} and {b:g}")
        for (l, _), (at, what) in covers.items():
            say("covers", l, at, covered[(l, _)], what)
    counts = {k: sum(1 for p in places if p["kind"] == k) for k in KINDS}
    places.sort(key=lambda p: (KINDS.index(p["kind"]), -p["size"], p["net"], p["x"], p["y"]))
    guesses = [f"{n} {what}" for n, what in (
        (guessed, "pad(s) of a custom or trapezoid shape on routed nets read as their size box"),
        (guess["width"], "track(s) with no width in the file read as 0.2 mm"),
        (guess["layer"], "track(s) with no layer in the file read as F.Cu"),
        (guess["via_size"], "via(s) with no size in the file read as 0.8 mm"),
        (guess["via_layers"], "via(s) with no layers in the file read as on every layer"),
        (unfilled, "track end(s) taken as in a pour by the pour's outline: the file holds no fill for it")) if n]
    return dict(board=str(path), counts=counts, nets=with_track, runs=tot["runs"], mm=round(tot["mm"], 1), astray=round(tot["astray"], 1),
                bends=tot["bends"], vias=tot["vias"], guesses=guesses, places=places)


def _head(r: dict) -> str:
    return (f"{Path(r['board']).name}: {r['runs']} runs on {len(r['nets'])} nets with track; {r['mm']:.0f} mm of track, {r['astray']:.0f} mm of it past "
            f"the straight way; {r['bends']} bends; {r['vias']} vias")


def _line(p: dict, w: int) -> str:
    return f"      {p['net']:<{w}}  {p['layer']:<6} {p['x']:.2f},{p['y']:.2f}  {p['what']}"


def run(a) -> int:
    """pcb odd BOARD [--kind K] [--against OTHER] [--net GLOB] [--json]."""
    for f in (a.file, a.against):
        if f is not None and not Path(f).exists():
            raise SystemExit(f"{f}: no such board")
    if a.kind and a.kind != "all" and a.kind not in KINDS:
        raise SystemExit(f"pcb odd: no kind {a.kind}; the kinds are {', '.join(KINDS)}, or all")
    r = find(a.file, a.net)
    o = find(a.against, a.net) if a.against else None
    only = None
    if o is not None:
        only = {"board": sorted(set(r["nets"]) - set(o["nets"])), "against": sorted(set(o["nets"]) - set(r["nets"]))}
    if a.json:
        out = dict(r)
        if o is not None:
            out["against"] = o
            out["by_kind"] = {k: {"board": r["counts"][k], "against": o["counts"][k], "change": r["counts"][k] - o["counts"][k]} for k in KINDS}
            out["nets_with_track_on_one_only"] = only
        print(json.dumps(out, indent=1))
        return 0
    for x in (r, o):
        if x is not None:
            print(_head(x))
            for g in x["guesses"]:
                print(f"  guess: {g}")
    if o is not None:
        names = [Path(r["board"]).name, Path(o["board"]).name]
        if names[0] == names[1]:
            names = [str(r["board"]), str(o["board"])]
        w = max(len(n) for n in names + ["change"])
        print(f"  {'':<10}" + "".join(f"  {n:>{w}}" for n in names + ["change"]))
        for k in KINDS + ("runs", "bends", "vias", "mm", "astray"):
            x, y = (r["counts"][k], o["counts"][k]) if k in KINDS else (r[k], o[k])
            d = x - y
            print(f"  {k:<10}  {x:>{w}g}  {y:>{w}g}  {('%+g' % round(d, 1)) if d else '.':>{w}}" + (f"    {SAYS[k]}" if k in KINDS else ""))
        print("  change is the first board less the second, a kind at a time; astray is the mm of track past the straight way")
        print(f"  nets with track: {len(r['nets'])} on {names[0]}, {len(o['nets'])} on {names[1]}"
              + ("; the same nets on both" if not (only["board"] or only["against"]) else ""))
        for name, nets in ((names[0], only["board"]), (names[1], only["against"])):
            if nets:
                print(f"  track on {name} only, {len(nets)} net(s), so the rows above are not like for like: {' '.join(nets)}")
        if not a.kind:
            return 0
    w = max((len(p["net"]) for p in r["places"]), default=0)
    for k in KINDS:
        if a.kind and a.kind not in ("all", k):
            continue
        mine = [p for p in r["places"] if p["kind"] == k]
        if not a.kind:
            print(f"  {k:<10}{len(mine):>5}   {SAYS[k]}")
        else:
            print(f"  {k}: {len(mine)}, {SAYS[k]}; the largest first, by {UNIT[k]}")
        for p in mine if a.kind else mine[:WORST]:
            print(_line(p, w))
        if not a.kind and len(mine) > WORST:
            print(f"      ... {len(mine) - WORST} more: pcb odd {a.file} --kind {k}")
    if r["places"] and not a.kind:
        p = r["places"][0]
        print(f"a place in a picture, a 4 mm window about it: pcb look {a.file} \" {p['x'] - 2:.1f},{p['y'] - 2:.1f},4,4\"")
    return 0
