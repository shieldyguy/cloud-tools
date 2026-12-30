# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The circuit file's `tap PIN PAD` lines on the board: PIN's
only copper is one run from PAD, a leaf off its net. A buck's FB sensed at
the output cap, a VDD pin fed through its bypass cap, a Kelvin pin off a
shunt pad. Three readers: `pcb wire --near` lays each tap run first and
lands nothing else on the pin or the run; the run and the pin are fenced
(a keepout, tracks and vias) so the router joins the net elsewhere, and `pcb
keepout --strip` takes the fence off after the route; `pcb drc`'s grade
names each tap whose pin has other copper.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Tap:
    pin: str            # REF.NUMBER on the board, "U3.1"
    pad: str            # "C9.2"
    said: str           # the line as written, "tap U3.FB C9.2"


def near_pads(board: Path) -> set[str]:
    """Every pad (REF.NUMBER) a circuit file's `near` line names: placement
    intent for a short top run, which `pcb wire --near` lays."""
    from . import cli
    rules, fns, _said = cli._bypass_rules(board)
    norm = lambda t: t.lower().replace(" ", "").replace("_", "")
    nums: dict[str, set[str]] = {}
    by_fn: dict[tuple[str, str], str] = {}
    for (ref, num), fn in fns.items():
        nums.setdefault(ref, set()).add(num)
        for part in fn.split("/"):
            by_fn.setdefault((ref, norm(part)), num)

    def pad(ref, pin):
        if pin in nums.get(ref, ()) or ref not in nums:
            return f"{ref}.{pin}"
        return f"{ref}.{by_fn.get((ref, norm(pin)), pin)}"
    return {pad(*rf) for r in rules if getattr(r, "verb", "") == "near" for rf in r.refs}


def read(board: Path) -> tuple[list[Tap], list[str]]:
    """The circuit file's tap lines, each pin resolved to a pad number on the
    board (a pin named by function through the pad's pinfunction), and a
    line to print for each the board cannot place."""
    from . import cli
    rules, fns, said = cli._bypass_rules(board)
    norm = lambda t: t.lower().replace(" ", "").replace("_", "")
    nums: dict[str, set[str]] = {}
    by_fn: dict[tuple[str, str], str] = {}
    for (ref, num), fn in fns.items():
        nums.setdefault(ref, set()).add(num)
        for part in fn.split("/"):
            by_fn.setdefault((ref, norm(part)), num)
    out, notes = [], list(said)

    def pad(ref, pin):
        if pin in nums.get(ref, ()) or ref not in nums:
            return f"{ref}.{pin}"
        return f"{ref}.{by_fn.get((ref, norm(pin)), pin)}"
    for r in rules:
        if getattr(r, "verb", "") != "tap":
            continue
        out.append(Tap(pad(*r.refs[0]), pad(*r.refs[1]), r.text()))
    return out, notes


def inside(pad, x: float, y: float, grow: float = 0.0) -> bool:
    """Whether (x, y) is on the pad's copper, its rectangle in its own frame."""
    c, s = math.cos(-pad.angle), math.sin(-pad.angle)
    u, v = (x - pad.x) * c - (y - pad.y) * s, (x - pad.x) * s + (y - pad.y) * c
    return abs(u) <= pad.style.width / 2 + grow and abs(v) <= pad.style.height / 2 + grow


def outline(pad, grow: float = 0.0) -> list[tuple[float, float]]:
    """The pad's rectangle, grown, as four board-frame corners."""
    c, s = math.cos(pad.angle), math.sin(pad.angle)
    hw, hh = pad.style.width / 2 + grow, pad.style.height / 2 + grow
    return [(pad.x + u * c - v * s, pad.y + u * s + v * c) for u, v in ((-hw, -hh), (-hw, hh), (hw, hh), (hw, -hh))]


def shared(taps: list, t) -> list[str]:
    """The other pins tapped at `t`'s pad: taps to one pad may share a run
    (two sense pins to one point), so each one's copper may reach the others."""
    return [o.pin for o in taps if o.pad == t.pad and o.pin != t.pin]


def pin_copper(b, net: int, pin: str, pad: str, extra: list = (), more: list = (), mates: list = ()) -> dict:
    """What the tapped pin's copper is, PAD taken as the far end: copper that
    meets only on PAD (two runs ending on its centre) is joined through PAD,
    not to each other. Returns {segs: [((ax, ay), (bx, by), layer, width)],
    vias, pads: other pads reached without PAD, reaches: whether the copper
    touches PAD}. `extra`, `more`: tracks and vias not on the board yet,
    as _NetCopper takes them. `mates`: the other pins tapped at PAD
    (`shared`), which are not other pads to this pin."""
    from . import cli, route
    nc = cli._NetCopper(b, net, list(extra), list(more))
    P = route.find_pad(b, pin)[1]
    Q = route.find_pad(b, pad)[1]
    segs, vias = nc.segs, nc.vias
    half = nc.half
    parent: dict = {}

    def find(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a, b_):
        parent[find(a)] = find(b_)

    def on(pt, s, r):
        (ax, ay), (bx, by) = s
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0 if L2 == 0 else max(0, min(1, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2))
        return math.dist(pt, (ax + t * dx, ay + t * dy)) <= max(r, 0.01)

    def reach(p, lay):
        return p.side == "Both" or (p.side == "Top") == (lay == 0)
    at_q = lambda pt: inside(Q, *pt)
    pads = [(n, p) for n, p in nc.pads if p is not Q and n not in mates]
    for k, (s0, s1, lay) in enumerate(segs):
        find(("s", k))
        for n, p in pads:
            if reach(p, lay) and any(inside(p, *e) for e in (s0, s1)):
                union(("s", k), n)
        for m, (o0, o1, l2) in enumerate(segs[:k]):
            if l2 != lay:
                continue
            meet = [e for e in (s0, s1) if on(e, (o0, o1), half[m])] + [e for e in (o0, o1) if on(e, (s0, s1), half[k])]
            if any(not at_q(e) for e in meet):
                union(("s", k), ("s", m))
    for k, (x, y) in enumerate(vias):
        find(("v", k))
        if at_q((x, y)):
            continue                                 # a via in PAD is PAD's
        for m, (s0, s1, _l) in enumerate(segs):
            if on((x, y), (s0, s1), half[m]):
                union(("v", k), ("s", m))
        for n, p in pads:
            if inside(p, x, y):
                union(("v", k), n)
    root = find(pin)
    mine_s = [k for k in range(len(segs)) if find(("s", k)) == root]
    return {"segs": [(segs[k][0], segs[k][1], segs[k][2], 2 * half[k]) for k in mine_s],
            "vias": [vias[k] for k in range(len(vias)) if find(("v", k)) == root],
            "pads": sorted(n for n, _p in pads if n != pin and find(n) == root),
            "reaches": any(reach(Q, segs[k][2]) and (at_q(segs[k][0]) or at_q(segs[k][1])) for k in mine_s)}


def lanes(b, tap: Tap, cu: dict) -> list[tuple[tuple, tuple, int, float]]:
    """The tap run's tracks (a, z, layer, width), each end in PAD cut back to
    where the run leaves PAD's copper: the part of the run nothing else may
    touch, while the rest of the net may still land on PAD."""
    from . import route
    Q = route.find_pad(b, tap.pad)[1]
    out = []
    for a, z, lay, w in cu["segs"]:
        for _ in range(2):
            if inside(Q, *z) and not inside(Q, *a):
                lo, hi = 0.0, 1.0                        # the fraction along a -> z where PAD begins
                for _i in range(30):
                    mid = (lo + hi) / 2
                    if inside(Q, a[0] + (z[0] - a[0]) * mid, a[1] + (z[1] - a[1]) * mid):
                        hi = mid
                    else:
                        lo = mid
                z = (a[0] + (z[0] - a[0]) * lo, a[1] + (z[1] - a[1]) * lo)
            a, z = z, a
        if (inside(Q, *a) and inside(Q, *z)) or math.dist(a, z) < 1e-3:
            continue
        out.append((a, z, lay, w))
    return out


def fences(b, tap: Tap, runs: list) -> list[tuple[list[str], list[tuple[float, float]], str]]:
    """The keepouts (layers, board-frame polygon, name) round a tap: the pin's
    pad on its layers, and each of `lanes` on its layer."""
    from . import kicad, route
    P = route.find_pad(b, tap.pin)[1]
    name = f"tap {tap.pin}"
    pin_layers = ["F.Cu"] if P.side == "Top" else ["B.Cu"] if P.side == "Bottom" else ["*.Cu"]
    out = [(pin_layers, outline(P), name)]
    for a, z, lay, w in runs:
        # KiCad's own name, never the board's label: an import may call F.Cu "Top", which reads as no layer
        out.append(([kicad.copper_name(lay)], kicad.lane_polygon(a, z, w), name))
    return out


POUR_GAP = 0.25     # mm of bare board a ground tap keeps between itself and its own net's pour


def pour_fences(b, tap: Tap, runs: list, gap: float = POUR_GAP) -> list[tuple[list[str], list[tuple[float, float]], str]]:
    """The no-pour keepouts round a ground tap: `fences`, each grown by `gap`.
    A keepout the width of the track lets the net's own pour fill to the
    track's edge and touch it (same net, so KiCad leaves no clearance), and
    the tapped pin is then on the pour along its whole run (quick-quack's
    PT100 return, 12/28). A lane's end in PAD stays where PAD's copper
    begins; every other end runs on past the bend or the pin."""
    from . import kicad, route
    P = route.find_pad(b, tap.pin)[1]
    Q = route.find_pad(b, tap.pad)[1]
    name = f"tap {tap.pin}"
    pin_layers = ["F.Cu"] if P.side == "Top" else ["B.Cu"] if P.side == "Bottom" else ["*.Cu"]
    out = [(pin_layers, outline(P, gap), name)]
    for a, z, lay, w in runs:
        d = math.dist(a, z)
        ux, uy = (z[0] - a[0]) / d, (z[1] - a[1]) / d
        more = w / 2 + gap
        if not inside(Q, *a, 0.02):
            a = (a[0] - ux * more, a[1] - uy * more)
        if not inside(Q, *z, 0.02):
            z = (z[0] + ux * more, z[1] + uy * more)
        out.append(([kicad.copper_name(lay)], kicad.lane_polygon(a, z, w + 2 * gap), name))
    return out


def _pour_meets_run(b, tap: Tap, cu: dict, fills: list, net: str) -> list[str]:
    """The layers on which the net's own pour touches the tap's run: a point
    just off the track's edge, anywhere along it outside PAD and the pin,
    that a fill polygon covers."""
    from . import kicad, route
    P = route.find_pad(b, tap.pin)[1]
    Q = route.find_pad(b, tap.pad)[1]
    hit = set()
    for a, z, lay, w in lanes(b, tap, cu):
        name = kicad.copper_name(lay)
        polys = [poly for flay, fnet, ps in fills if flay == name and fnet == net for poly in ps]
        if not polys:
            continue
        d = math.dist(a, z)
        ux, uy = (z[0] - a[0]) / d, (z[1] - a[1]) / d
        off = w / 2 + 0.05
        for k in range(int(d / 0.2) + 1):
            x, y = a[0] + ux * 0.2 * k, a[1] + uy * 0.2 * k
            for side in (1, -1):
                px, py = x - uy * off * side, y + ux * off * side
                if inside(Q, px, py, 0.15) or inside(P, px, py, 0.15):
                    continue
                if any(_in_poly(px, py, poly) for poly in polys):
                    hit.add(name)
    return sorted(hit)


def grade_line(board: Path) -> str:
    """pcb drc's line: `taps: N kept`, or each broken tap named."""
    from . import kicad, route
    try:
        taps, _notes = read(board)
    except Exception as e:                                   # noqa: BLE001
        return f"  taps: not read ({e})"
    if not taps:
        return "  taps: none"
    b = kicad.load(board)
    fills = _fills(board)
    bad = []
    for t in taps:
        try:
            P = route.find_pad(b, t.pin)[1]
            Q = route.find_pad(b, t.pad)[1]
        except SystemExit as e:
            bad.append(f"{t.said}: {e}")
            continue
        if P.net != Q.net:
            bad.append(f"{t.said}: {t.pin} and {t.pad} are on different nets on the board")
            continue
        cu = pin_copper(b, P.net, t.pin, t.pad, mates=shared(taps, t))
        why = []
        if cu["pads"]:
            why.append(f"joined to {' '.join(cu['pads'])} other than through {t.pad}")
        if not cu["reaches"]:
            why.append(f"no run from {t.pad}" if not cu["segs"] else f"its copper does not reach {t.pad}")
        poured = [lay for lay, net, polys in fills if net == b.nets.get(P.net) and _poly_meets_pad(P, lay, polys)]
        if poured:
            why.append(f"a {b.nets.get(P.net)} pour on {', '.join(sorted(set(poured)))} reaches it")
        along = [] if poured else _pour_meets_run(b, t, cu, fills, b.nets.get(P.net))
        if along:
            why.append(f"a {b.nets.get(P.net)} pour on {', '.join(along)} touches its run: the tap's no-pour strip is no wider than its track "
                       f"(pcb wire --near lays it {POUR_GAP} mm wider; on a routed board pcb keepout BOARD --add LAYER --lane X1,Y1 X2,Y2 --width MIL --forbid copperpour)")
        if why:
            bad.append(f"{t.said}: " + "; ".join(why))
    if not bad:
        return f"  taps: {len(taps)} kept"
    return f"  taps: {len(taps) - len(bad)} of {len(taps)} kept; broken: " + " | ".join(bad)


def _fills(board: Path) -> list[tuple[str, str, list]]:
    """(layer, net name, [polygon points, board frame]) for every filled pour."""
    from lcsc2kicad import sx
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    out = []
    for z in (n for n in doc if isinstance(n, list) and n and n[0] == "zone"):
        nn = sx.get(z, "net_name")
        net = str(nn[1]) if nn and len(nn) > 1 else ""
        if not net:
            # KiCad 10.99 writes (net "GND") and no net_name; an older file's (net 3) is a number, not a name
            n = sx.get(z, "net")
            net = str(n[1]) if n and len(n) > 1 and not str(n[1]).lstrip("-").isdigit() else ""
        if not net:
            continue
        for fp in (q for q in z if isinstance(q, list) and q and q[0] == "filled_polygon"):
            lay = sx.get(fp, "layer")
            pts = sx.get(fp, "pts")
            if not lay or not pts:
                continue
            poly = [(float(p[1]), -float(p[2])) for p in pts[1:] if isinstance(p, list) and p and p[0] == "xy"]
            out.append((str(lay[1]), net, [poly]))
    return out


def _poly_meets_pad(P, lay: str, polys) -> bool:
    """Whether a fill polygon on `lay` touches the pad: a vertex on the pad (a
    spoke's end) or a pad corner inside the polygon."""
    if P.side != "Both" and lay != {"Top": "F.Cu", "Bottom": "B.Cu"}.get(P.side):
        return False
    for poly in polys:
        if any(inside(P, x, y, 0.01) for x, y in poly):
            return True
        if any(_in_poly(x, y, poly) for x, y in outline(P)):
            return True
    return False


def _in_poly(x, y, poly) -> bool:
    hit = False
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit
