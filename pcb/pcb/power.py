# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Ground and power, the house way.

Ground is never routed: a copper pour on each layer, and a via beside
every surface-mount ground pad so the pad reaches the bottom pour too
(a through pad is its own via). A supply is a bus: one horizontal
track on the bottom layer, and from every pin a vertical drop on the
top layer to a via on the bus; where the top is blocked the via sits
beside the pad and the drop runs on the bottom instead. Every via and
track is checked against the claims grid before it is placed, and
claims it afterwards, so the next one knows.

`via` puts a via to its pour beside every ground and power pad before
routing, each tied to its pad by a straight stub.

Numbers: via 0.8 mm with a 0.4 mm hole, bus and drops 0.5 mm, KiCad's
default 0.2 mm clearance; all overridable.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field

from . import board as B
from . import units as U
from .route import CELL, Claims, Rules


@dataclass
class Copper:
    segments: list[tuple[float, float, float, float, int, float, int]] = field(default_factory=list)   # ax ay bx by layer width net
    vias: list[tuple[float, float, int]] = field(default_factory=list)                                 # x y net
    zones: list[tuple[int, str, list[tuple[float, float]]]] = field(default_factory=list)             # net layer polygon
    notes: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)                                         # pad, why and the fix
    caged: set[str] = field(default_factory=set)                                                       # fanout: live pins left with no via and no way out
    bare: list[tuple[str, str, str]] = field(default_factory=list)                                     # thermal: REF.PAD, net, why no via fits in it


def _free(cl: Claims, lay: int, x0, y0, x1, y1, allow: set[str]) -> str | None:
    """The first pad, trace or edge inside the box not in `allow`; a
    part's body does not block copper (a via under a chip is fine)."""
    i0, j0 = cl.cell(x0, y0); i1, j1 = cl.cell(x1, y1)
    for i in range(i0, i1 + 1):
        for j in range(j0, j1 + 1):
            o = cl.cells[lay].get((i, j))
            if o is not None and o not in allow and ("." in o or o in ("trace", "edge", "keepout")):
                return o
    return None


def _via_free(cl: Claims, x, y, r, allow) -> str | None:
    for lay in cl.cells:                          # a via is on every copper layer, the inner ones too
        o = _free(cl, lay, x - r, y - r, x + r, y + r, allow)
        if o:
            return o
    return None


def _hard(cl: Claims, lay: int, ax, ay, bx, by, halfw: float, owner: str) -> None:
    """Copper claims that win over clearance rings and bodies (Claims._claim_seg hard)."""
    cl._claim_seg(lay, ax, ay, bx, by, halfw, owner, hard=True)


def _claim_via(cl: Claims, x, y, r, owner: str = "trace") -> None:
    for lay in cl.cells:
        _hard(cl, lay, x, y, x, y, r, owner)


def _pad_hit(b: B.Board, nid: int, ax, ay, bx, by, halfw: float, clearance: float, lay: int) -> str | None:
    """The first pad of another net on this layer closer to the segment
    than clearance plus half the track, measured against the pad's own
    rectangle (a QFN pad is 0.25 by 0.7: a circle of its long half
    refused a track that clears its tip by 0.25 mm)."""
    need = halfw + clearance
    for c in b.components:
        for p in c.pads:
            if p.net == nid:
                continue
            if p.side != "Both" and (0 if p.side == "Top" else 1) != lay:
                continue
            R = _pad_half(p) + need
            # cheap reject: the pad's circumscribing circle against the segment
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((p.x - ax) * dx + (p.y - ay) * dy) / L2))
            if math.hypot(ax + t * dx - p.x, ay + t * dy - p.y) >= R:
                continue
            # then the rectangle: sample the segment, distance from each sample to the box in the pad's frame
            hw, hh = p.style.width / 2, (p.style.height or p.style.width) / 2
            cs, sn = math.cos(p.angle), math.sin(p.angle)
            n = max(1, int(math.sqrt(L2) / 0.05))
            for k in range(n + 1):
                x, y = ax + dx * k / n, ay + dy * k / n
                u, v = (x - p.x) * cs + (y - p.y) * sn, -(x - p.x) * sn + (y - p.y) * cs
                du, dv = max(abs(u) - hw, 0.0), max(abs(v) - hh, 0.0)
                if math.hypot(du, dv) < need:
                    return f"{c.ref}.{p.number}"
    return None


def _near(px, py, qx, qy, x, y) -> tuple[float, float]:
    """The point of segment p-q nearest (x, y)."""
    ux, uy = qx - px, qy - py
    L2 = ux * ux + uy * uy
    t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((x - px) * ux + (y - py) * uy) / L2))
    return px + t * ux, py + t * uy


def _seg_dist(ax, ay, bx, by, cx, cy, dx, dy) -> tuple[float, float, float]:
    """The gap between two segments' centrelines and the point on the first
    nearest the second: 0 where they cross, else the least of the four
    end-to-segment distances."""
    def side(px, py, qx, qy, x, y):
        return (qx - px) * (y - py) - (qy - py) * (x - px)
    d1, d2 = side(cx, cy, dx, dy, ax, ay), side(cx, cy, dx, dy, bx, by)
    d3, d4 = side(ax, ay, bx, by, cx, cy), side(ax, ay, bx, by, dx, dy)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 and d2 and d3 and d4:
        t = d1 / (d1 - d2)
        return 0.0, ax + (bx - ax) * t, ay + (by - ay) * t
    best = []
    for x, y in ((ax, ay), (bx, by)):
        qx, qy = _near(cx, cy, dx, dy, x, y)
        best.append((math.hypot(x - qx, y - qy), x, y))
    for x, y in ((cx, cy), (dx, dy)):
        qx, qy = _near(ax, ay, bx, by, x, y)
        best.append((math.hypot(x - qx, y - qy), qx, qy))
    return min(best)


def _clash(b: B.Board, nid: int, ax, ay, bx, by, halfw: float, clearance: float, lay: int) -> str | None:
    """Another net's pad, hole or track (a via too) nearer this copper than
    the clearance, edge to edge: its name and where, or None. Read from the
    board itself, not the claims grid, which a bus's own hard claim writes
    over (the MCP23017's +3V3 bus ran through J2.2)."""
    need = halfw + clearance - 1e-6
    L = math.hypot(bx - ax, by - ay)
    # the board edge: the outline's box inset by the edge rule (0.3 mm, jlc-2layer)
    # plus half the copper. The bus's end via sat 0.25 mm off the ADS1115
    # rebuild's edge and KiCad refused the board
    if b.outline:
        ox = [q[0] for q in b.outline]; oy = [q[1] for q in b.outline]
        inset = halfw + 0.3 - 1e-6
        for x, y in ((ax, ay), (bx, by)):
            if x < min(ox) + inset or x > max(ox) - inset or y < min(oy) + inset or y > max(oy) - inset:
                return f"the board edge at {x:.2f},{y:.2f}"
    for c in b.components:
        for p in c.pads:
            if p.net == nid and nid > 0:
                continue
            if p.side != "Both" and (0 if p.side == "Top" else 1) != lay:
                continue
            hw = max(p.style.width, p.style.hole) / 2
            hh = max(p.style.height or p.style.width, p.style.hole_h or p.style.hole) / 2
            qx, qy = _near(ax, ay, bx, by, p.x, p.y)
            if math.hypot(qx - p.x, qy - p.y) >= math.hypot(hw, hh) + need:
                continue                                 # its circumscribing circle is clear
            cs, sn = math.cos(p.angle), math.sin(p.angle)
            n = max(1, int(L / 0.02))
            for k in range(n + 1):                       # then its rectangle, the segment sampled at 0.02 mm
                x, y = ax + (bx - ax) * k / n, ay + (by - ay) * k / n
                u, v = (x - p.x) * cs + (y - p.y) * sn, -(x - p.x) * sn + (y - p.y) * cs
                if math.hypot(max(abs(u) - hw, 0.0), max(abs(v) - hh, 0.0)) < need:
                    return f"{c.ref}.{p.number} at {x:.2f},{y:.2f}"
    for t in b.traces:
        if t.net == nid and nid > 0:
            continue
        (cx, cy, l1, w, _), (dx, dy, _l2, _w2, _) = t.points[0], t.points[1]
        if l1 != lay:
            continue
        d, x, y = _seg_dist(ax, ay, bx, by, cx, cy, dx, dy)
        if d < need + w / 2:
            what = "a via" if (cx, cy) == (dx, dy) else "a track"
            return f"{what} of {b.nets.get(t.net, t.net)} at {x:.2f},{y:.2f}"
    return None


def _blocker_at(cl: Claims, lay: int, ax, ay, bx, by, allow: set[str]) -> str | None:
    """Claims.blocker with where: the first owner along the run not in
    `allow`, a track named by its net, and the point it was met."""
    n = max(1, int(math.dist((ax, ay), (bx, by)) / (CELL / 2)))
    for k in range(n + 1):
        x, y = ax + (bx - ax) * k / n, ay + (by - ay) * k / n
        key = cl.cell(x, y)
        o = cl.cells[lay].get(key)
        if o is not None and o not in allow and ("." in o or o in ("trace", "edge", "keepout")):
            if o == "trace":
                t = cl.tnet[lay].get(key)
                o = f"a track of {cl.b.nets.get(t, t)}" if t not in (None, -2) else "a track"
            elif o == "edge":
                o = "the board edge"
            return f"{o} at {x:.2f},{y:.2f}"
    return None


def _net_id(b: B.Board, name: str) -> int:
    for i, n in b.nets.items():
        if n == name:
            return i
    raise SystemExit(f"no net {name!r} on the board; nets: {', '.join(sorted(b.nets.values()))}")


def _pad_half(p: B.Pad) -> float:
    return max(p.style.width, p.style.height or p.style.width) / 2


def _outward(c: B.Component, p: B.Pad) -> list[tuple[float, float]]:
    """Directions to try for a pad's via: away from the part's centre
    along the dominant axis first, then the perpendiculars, then in."""
    dx, dy = p.x - c.x, p.y - c.y
    if abs(dx) >= abs(dy):
        first = (1.0 if dx >= 0 else -1.0, 0.0)
    else:
        first = (0.0, 1.0 if dy >= 0 else -1.0)
    perp = [(first[1], first[0]), (-first[1], -first[0])]
    return [first] + perp + [(-first[0], -first[1])]


def _in_poly(poly, x, y) -> bool:
    inside = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return inside


def ground(b: B.Board, r: Rules, net: str = "GND", via: float = 0.8, drill: float = 0.4, stub: float = 0.3,
           stitch: bool = False, fences: list | None = None) -> Copper:
    """A via beside every surface-mount pad on `net`, no track to it (the
    pour makes that join), and one unfilled pour over the board on both
    layers. `stub` is kept for the signature and unused.

    stitch: the same vias on a routed board and no pour, the board's pours
    already there; a spot inside `fences` (another net's pour, polygons in
    the board frame, the VIN band under the H-bridge drivers) is refused,
    since a ground via there reaches no ground on that layer. A pad with no
    free spot is passed over."""
    cl = Claims(b, r)
    gid = _net_id(b, net)
    out = Copper()
    grow = r.clearance + CELL + 0.25              # clearance, a cell of slack (the grid is 0.1 mm), and half of the widest track a later drop lays (0.5 mm), since blocker() samples a centreline
    vr = via / 2
    placed = skipped = 0
    for c in b.components:
        for p in c.pads:
            if p.net != gid or p.side == "Both":
                continue
            owner = f"{c.ref}.{p.number}"
            # no stub: the pour joins pad and via,
            # so the via sits one clearance off the pad
            d = _pad_half(p) + r.clearance + vr + 0.1
            hit = None
            for ddx, ddy in _outward(c, p):
                for k in (1.0, 1.4, 1.8):
                    x, y = p.x + ddx * d * k, p.y + ddy * d * k
                    # and never in a pad's metal, its own net's included: beside
                    # one of the ESP32's 0.9 mm ground pads it landed inside the
                    # next, via-in-pad, which is not taken here
                    if (_via_free(cl, x, y, vr + grow, {owner}) is None
                            and _pad_hit(b, gid, x, y, x, y, vr, r.clearance, 0) is None and _pad_hit(b, gid, x, y, x, y, vr, r.clearance, 1) is None
                            and _pad_hit(b, -999, x, y, x, y, vr, 0.0, 0) is None and _pad_hit(b, -999, x, y, x, y, vr, 0.0, 1) is None
                            and not any(_in_poly(f, x + ex, y + ey) for f in fences or () for ex, ey in ((0, 0), (vr, 0), (-vr, 0), (0, vr), (0, -vr)))):
                        hit = (x, y)
                        break
                if hit:
                    break
            if hit is None:
                if not stitch:
                    out.notes.append(f"{owner}: no room for a ground via beside it; the pour still reaches the pad on its own layer")
                skipped += 1
                continue
            x, y = round(hit[0], 3), round(hit[1], 3)
            out.vias.append((x, y, gid))
            _claim_via(cl, x, y, vr + grow)
            placed += 1
    if stitch:
        out.notes.insert(0, f"{net}: {placed} stitching via(s) beside surface-mount pads, {skipped} pad(s) without room passed over")
        return out
    poly = [(x, y) for x, y, _ in b.outline]
    out.zones.append((gid, "F.Cu B.Cu", poly))          # one zone on both layers, unfilled: it is filled last, once the return paths are settled
    out.notes.insert(0, f"{net}: {placed} via(s) beside surface-mount pads, {skipped} without room, one unfilled pour on F.Cu and B.Cu")
    return out


def stitch(b: B.Board, r: Rules, net: str = "GND", via: float = 0.6, reach: float = 2.0, fences: list | None = None,
           hole_gap: float = 0.25) -> Copper:
    """After routing: for every surface-mount pad on `net`, the nearest spot
    within `reach` mm of its edge where a via clears every other net's pad,
    track and via and the edge by the board clearance, keeps 0.15 mm off
    every pad of its own net (no via-in-pad, nor in paste drawn past a pad), keeps `hole_gap` off the
    ground vias already there, and lies in no other net's pour (`fences`,
    board frame). A pad with no such spot is passed over: the pour still
    reaches it on its own layer. These go in last by hand, so a
    router is not walled in by them.

    No track to the via, on any layer count: on four layers the outer GND
    pours laid after routing join pad and via, and the via reaches In1.Cu
    (ground is never traced, no stub at an odd angle). The
    planned 4-layer way is `pcb via` before routing; this is the pass
    after it, for what routing left room for."""
    from . import near as N
    gid = _net_id(b, net)
    items = N.items(b)
    cu = b.through()
    vr = via / 2
    own = [(it.segs[0][0], it.r) for it in items if it.kind == "via" and it.net == net]
    out = Copper()
    placed = skipped = 0
    for c in b.components:
        for p in c.pads:
            if p.net != gid or p.side == "Both":
                continue
            pad = next(it for it in items if it.kind == "pad" and it.name == f"{c.ref}.{p.number}")
            # a via already within reach of this pad serves it
            if any(N.gap(N.Item("via", "", net, cu, [(q, q)], rr), pad) <= 0.3 for q, rr in own):
                continue
            box = N.Item("p", "", "", cu, pad.segs, reach + via)
            near = [it for it in items if it.kind in ("keepout", "edge") or N.gap(box, it) == 0.0]
            best = None
            step = 0.1
            n = int((_pad_half(p) + reach) / step)
            for i in range(-n, n + 1):
                for j in range(-n, n + 1):
                    x, y = p.x + i * step, p.y + j * step
                    v = N.Item("via", "", net, cu, [((x, y), (x, y))], vr)
                    d = N.gap(v, pad)
                    if d < 0.15 or d > reach or (best and d >= best[0]):
                        continue
                    ok, _ = N.via_fit(N.Item("point", "", "", cu, [((x, y), (x, y))]), near, via, r.clearance, net)
                    # 0.15 off its own net's pads too: R6 and R9 draw their paste past the pad, and a via 0.07 mm into it wicks
                    if not ok or any(it.kind == "pad" and it.net == net and N.gap(v, it) < 0.15 for it in near):
                        continue
                    if any(math.hypot(x - q[0], y - q[1]) < vr + rr + hole_gap for q, rr in own):
                        continue
                    if any(_in_poly(f, x + ex, y + ey) for f in fences or () for ex, ey in ((0, 0), (vr, 0), (-vr, 0), (0, vr), (0, -vr))):
                        continue
                    best = (d, x, y)
            if best is None:
                skipped += 1
                continue
            _, x, y = best
            x, y = round(x, 3), round(y, 3)
            out.vias.append((x, y, gid))
            v = N.Item("via", net, net, cu, [((x, y), (x, y))], vr)
            items.append(v)
            own.append(((x, y), vr))
            placed += 1
    out.notes.insert(0, f"{net}: {placed} stitching via(s) beside surface-mount pads, {skipped} pad(s) without room passed over")
    return out


def _pad_axes(c: B.Component, p: B.Pad) -> list[tuple[float, float, float]]:
    """(dx, dy, half the pad along it) in the pad's own frame: away from
    the part's centre along whichever of the pad's axes that leans on
    most, then the two perpendiculars, then back in. A pad at the part's
    centre starts along its long side. A stub to a via on one of these
    runs straight down the pad's own axis, whatever the part's turn."""
    w, h = p.style.width, p.style.height or p.style.width
    cs, sn = math.cos(p.angle), math.sin(p.angle)
    u, v = (cs, sn), (-sn, cs)
    dx, dy = p.x - c.x, p.y - c.y
    pu, pv = dx * cs + dy * sn, -dx * sn + dy * cs
    if abs(pu) < 1e-6 and abs(pv) < 1e-6:
        pu, pv = (1.0, 0.0) if w >= h else (0.0, 1.0)
    if abs(pu) >= abs(pv):
        s = 1.0 if pu >= 0 else -1.0
        first, perp, e1, e2 = (s * u[0], s * u[1]), v, w / 2, h / 2
    else:
        s = 1.0 if pv >= 0 else -1.0
        first, perp, e1, e2 = (s * v[0], s * v[1]), u, h / 2, w / 2
    return [(first[0], first[1], e1), (perp[0], perp[1], e2), (-perp[0], -perp[1], e2), (-first[0], -first[1], e1)]


def via(b: B.Board, r: Rules, nets: list[str], via: float = 0.6, width: float = 0.3, pours=(), served: float = 1.0,
        hole_gap: float = 0.25, reach: float = 1.0, fallback: float = 0.0,
        only: str | None = None, judge=None, edge: float = 0.0, fp_clear: dict | None = None, sliver: float = 0.127,
        drops: bool = False, classes: dict | None = None, prefer: tuple[float, float] | None = None,
        leave: frozenset = frozenset(), among: frozenset | None = None, min_width: float = 0.0) -> Copper:
    """Before routing, on a board whose planes are poured: a through via
    beside every surface-mount pad of each net in `nets`, its low-impedance
    way to the plane. Spots are tried along the pad's own
    axis off its outer end, then the perpendiculars, then in, from 0.15 mm
    off the pad out to `reach` mm further, 0.1 mm a step; the first that
    clears every other net's copper and the edge by the clearance, keeps
    0.15 mm off the net's own pads, `hole_gap` off its vias, lies in no
    other net's outer pour and inside one of the net's own pours wins.
    With `fallback`, a pad the axes leave without a spot takes the nearest
    one within that many mm (near.nearest_fit), a straight stub at any angle.

    Every via is joined to its pad by a straight stub from the pad's centre,
    the pad's narrow side or `width`, whichever is less: ground's too, on
    every stackup, so no pour is what joins pad and via. On two layers the
    spokes and a crowded pin row left U11.47 on Micro J off its pour. On
    four, astar takes a via with no copper to a pad as no pad's and lays the
    pad a track and a via of its own: of the 41 bare ground vias `pcb astar`
    laid on the g474 (12/18, ground poured on In1 alone) 33 were left joined
    to nothing, 17 of 20 on the dock, and the boards carried 153 and 78 vias
    where stubbed ones leave 111 and 62 and no ground traced.
    A ground via stands at most house.STUB (1.5 mm) off its pad's edge, and
    takes no second stub: past that it is traced ground, and `pcb drc`
    counts it.

    Left alone: a through pad (its own via), a pad whose copper already
    reaches a via within `fallback` mm of the pad's edge (`reach` when
    there is no fallback), and every pad of a net with no pour on the
    board (named). Copper is the net's tracks, vias and the pads they
    touch on a shared layer, never a pour; a pad joined by it to a via, or
    to a pad given or already having one, is served through copper,
    decided after every pad is tried. The limit is `fallback` (--near)
    because that is the farthest this verb lays a via of its own: a via
    the copper reaches inside it is as good as one laid here, and one
    beyond it is someone else's. a client board's buck had U3.4,
    C15.2, C8.1 and C9.1 tied by short top tracks and all four left to one
    via 3.9 mm from U3.4; with no limit the knot got one via. Past the
    limit the pad is tried as if the copper were not there, and refused
    when it has no room. A pad with a same-net via within `served` mm and
    nothing between gets a stub to it.

    A pad left without a via is in `failed`, with its fix, and in its net's
    note: `no spot inside a NET pour:` when no spot has the net's own pour
    winning on one of its layers, `in another net's pour` when every spot
    that fits lies in one (Micro J's +3V3 on B.Cu over the whole MCU end,
    where a ground via reaches no ground),
    `no room:` when every spot fails a clearance; its fix names the copper
    that stands on the nearest spot tried.

    A ground pad no copper serves falls back to the pour, when `judge` is
    given: judge(copper laid so far, [REF.PIN]) -> (served, islands), as
    through_pour on a filled copy of the board with that copper (the cli
    fills a scratch copy, never the board). A pad its spokes join to an
    island that reaches a via is served through the pour; an island that
    reaches none is named once in the note, each pad refused with it. The
    pour is the fallback: a pad with room still takes its own via first.
    Vias are never put in a pad, an LGA module's included.

    `only` (REF.PIN): that pad alone, nearest spot first, no axis order
    (pcb via BOARD U11.47); a net with no pour takes a via anywhere.
    `leave` (REF.PIN ...): a pad named there whose copper reaches a via of
    the net is served by it at any distance (pcb astar: a pin its near run
    joins to its bypass cap, the via beside the cap).
    `among` (REF.PIN ...): of each net only those pads are tried; the rest are left as they are
    and counted nowhere (pcb reroute: the pads of the parts it was given).
    With `prefer`, the point of the chip pin a bypass cap's pad serves
    (pcb astar), the spot is `_beside_cap`'s: beside the pad first, the pin
    last.

    A spot in the mouth of another net's fine-pitch pin (egress.mouths: the
    first 0.85 mm straight out of the tip of a pin in a row under 1 mm
    pitch) is passed for the next, as astar passes it for a via of its own:
    the g474's U3.2, an ESD chip's ground pin facing its USB-C, had its via
    in the 1.4 mm between the two, in the mouth of J1.A6 and J1.A7, and
    astar joined 41 of 42 nets where it joins 42 with no via laid first. The
    net's note names each pad whose via stands elsewhere for it, and the pin.
    Not for `drops`, which holds a drop off every pin's whole lane.

    `sliver`: the least copper between two same-net vias (Board Setup's
    minimum connection or the pours' minimum width); a via keeps at least
    that, and `hole_gap`, off every via of its net.

    `edge`: a via keeps this far off the board edge when it is more than
    the clearance (Board Setup's copper-to-edge, 0.5 mm on the client control board,
    where one via landed 0.44 mm off it). `fp_clear`: REF -> mm, a
    via keeps that far off every other net's pad of REF (a .kicad_dru rule
    scoped to the footprint, kicad.footprint_clearances).

    `drops`: a block laid out alone (pcb ground --drops). Every surface
    ground pad its own via, tied by a straight stub on the pad's layer:
    Every ground pad needs its via down, so that
    makes something ready to stamp in and is claiming its via space". No
    pour is needed (the host's pour does the rest) and a local one of the
    net is no limit; no via is shared between pads; a spot under any part's
    body (inside the box its pad centres span, the via's radius round it)
    is refused, so the drop goes off the pad's open end. The spot is pcb
    near PAD --via's (near.via_spots: outboard, nearest first, the via's
    copper near.OWN_PAD, 0.15 mm, off the pad's edge), the first that fits
    with a stub straight out along one of the pad's own axes, from beside
    the pad's centre when the spot is a little off its centre line; a spot whose
    via or stub would wall another pin's straight lane out (egress.Check,
    the LDO's U2.3 walled by a drop on a crooked stub) is passed for
    the next, here and in every fallback below. The stub is a track at the
    width given (pcb ground --drops: the net's class track width,
    no more fat stubs), at most the pad's narrow side. An exposed pad
    takes pcb thermal's vias, never a drop. A crowded pin (round 2 of the
    five blocks: io-mcp23017's U1.10, the chip's only VSS,
    hemmed by C2 at 0.85 mm; ldo's U2.2; ch32's U3.2 and U2.2) tries, after
    the pad's own axis and the nearest straight spot: a stub out past the
    pad's tip then 45 degrees outward, then out and sideways, then, on a
    part with no exposed pad, straight in under its own body (pcb fanout's
    inward rule), each within house.STUB of the pad; the stub at its width,
    then at the board's track width where that will not pass.

    `classes`: net name to its class clearance, where more than the
    board's: a via and its stub keep that far off that net's copper
    (hbridge: a drop stub 0.25 mm off the 0.3 mm MOTOR class's +24V).

    pours: (net, layers, outline, priority) per zone, board frame,
    kicad.zone_polys' form. The notes are one line per net."""
    from . import near as N
    from .tuck import is_ground
    items = N.items(b)
    cu = b.through()
    from . import egress as E
    mouths = [] if drops else E.mouths(b)
    vr = via / 2
    bodies = _bodies(b, vr) if drops else []
    # a drop never walls another pin's straight lane out (pcb egress; the LDO's U2.3)
    lanes = None
    if drops:
        from . import egress as E
        lanes = E.Check(b, r.clearance, classes)
    if drops:
        served = 0.0
    outer = {"F.Cu", "B.Cu", "*.Cu", "F&B.Cu"}
    out = Copper()
    if only is not None:
        pad_it = next((it for it in items if it.kind == "pad" and it.name == only), None)
        if pad_it is None:
            raise SystemExit(f"no pad {only}")
        nets = [pad_it.net]
        fallback = max(fallback, 3.0)
    for net in nets:
        gid = _net_id(b, net)
        own_pours = [pts for n, _lays, pts, _pri in pours if n == net]
        if not own_pours and only is None and not drops:
            out.notes.append(f"{net}: no pour of {net} anywhere on the board, no vias laid; "
                             f"its plane first: pcb pour BOARD --add {net} LAYER")
            continue
        mine = {l for n, lays, _pts, _pri in pours if n == net for l in lays}
        watched = {l for _n, lays, _pts, _pri in pours for l in lays if l in outer or l in mine}

        def winner(layer, x, y):
            """The net whose pour holds this spot on `layer`: highest priority wins, as KiCad fills."""
            best = None
            for n, lays, pts, pri in pours:
                if layer in lays and _in_poly(pts, x, y) and (best is None or pri > best[1]):
                    best = (n, pri)
            return best[0] if best else None

        def fence(x, y, side=None):
            """Another net's pour owning this spot on one of the via's own plane layers or an outer layer, as words.
            On four layers an outer ground flood is no fence: it is the copper left over, and clears round a
            via as it clears round every track (the control board's +3.3V: B.Cu's GND flood refused all 17
            surface pads their drop to In2). Micro J's fence was two layers, where it is the plane.
            `side`: the pad's own layer, for a via its stub joins there. The via is tied to its pad on that
            layer and to its own plane on another (on_plane), so another net's pour on the pad's side clears
            round via and stub as round any track (Tally, 12/18: +3V3 poured on F.Cu over a B.Cu ground
            refused all 17 ground pads)."""
            for l in sorted(watched):
                if l == side:
                    continue
                for ex, ey in ((0, 0), (vr, 0), (-vr, 0), (0, vr), (0, -vr)):
                    w_ = winner(l, x + ex, y + ey)
                    if w_ not in (None, net) and not (len(cu) > 2 and l in outer and l not in mine and is_ground(w_)):
                        return f"{l} here is {w_}'s pour"
            return None
        # a ground stub longer than house.STUB is traced ground, and pcb drc counts it
        from .house import STUB
        cap = STUB if is_ground(net) else math.inf
        laid = stubs = grouped = joined = 0
        thermal_left: list[str] = []
        pending: list = []      # (comp, name, kind, why, fence): refused unless a group-mate gets a via later
        pad_of: dict = {}
        no_room: list[str] = []
        off_pour: list[str] = []
        fenced: dict[str, str] = {}
        off_mouth: dict[str, str] = {}      # REF.PIN -> the fine-pitch pin whose mouth its nearer spot stood in
        # the net's copper groups: pads, tracks and vias that touch. A pad whose group already
        # holds a via is served; a group tuck wired together without one gets one at its first pad
        same = [it for it in items if it.net == net and it.kind in ("pad", "track", "via")]
        parent = list(range(len(same)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i, j in N.touching(same):            # (the pairs whose boxes meet: no other pair has a gap of 0)
            if same[i].kind == "pad" and same[j].kind == "pad":
                continue
            if set(same[i].layers) & set(same[j].layers) and N.gap(same[i], same[j]) == 0.0:
                parent[find(i)] = find(j)
        comp_of = {id(it): find(i) for i, it in enumerate(same)}

        def on_plane(x, y):
            """A via here reaches the net's plane: the net's pour wins that spot on one of its layers."""
            return drops or not own_pours or any(winner(l, x, y) == net for l in mine)
        # copper group -> the vias it reaches, those standing on the plane: laid ones join as they go
        with_via: dict[int, list] = {}
        for i, it in enumerate(same):
            if it.kind == "via" and on_plane(it.segs[0][0][0], it.segs[0][0][1]):
                with_via.setdefault(find(i), []).append(it)
        own = fallback if fallback > 0 else reach     # the farthest this call lays a via of its own

        def served_by(pad, comp) -> bool:
            """The pad's copper reaches a via within `own` mm of the pad's edge (the docstring says why)."""
            return any(pad.name in leave or N.gap(pad, v) <= own + 1e-6 for v in with_via.get(comp, ()))

        def what(it) -> str:
            """A blocker in words: U3.5, a BACKUP track on B.Cu, the board edge."""
            if it.kind == "pad":
                return it.name
            if it.kind == "edge":
                return "the board edge"
            if it.kind == "keepout":
                return f"keepout {it.name}".strip()
            lay = it.layers[0] if len(it.layers) == 1 else None
            on = "" if lay is None else " on " + ("F.Cu" if lay == 0 else "B.Cu" if lay == 1 else f"In{lay - 1}.Cu")
            return f"a {it.net} {it.kind}{on}"
        # a ground knot shares one drop:
        # the pads within tuck.AT_PIN of each other, edge to edge, one via
        shared: set[str] = set()
        share_lines: list[str] = []
        if drops and only is None:
            share_lines, shared = _share_drops(b, r, net, gid, items, served_by, comp_of, with_via, out, bodies,
                                               via, width, cap, classes, edge, fp_clear, hole_gap, sliver,
                                               fence if own_pours else None, what, lanes, min_width=min_width)
        for c in b.components:
            for p in c.pads:
                if p.net != gid or p.side == "Both":
                    continue
                name = f"{c.ref}.{p.number}"
                if only is not None and name != only:
                    continue
                if among is not None and name not in among:
                    continue
                if name in shared:
                    continue
                pad = next(it for it in items if it.kind == "pad" and it.name == name)
                comp = comp_of.get(id(pad))
                pad_of[name] = pad
                if served_by(pad, comp):
                    grouped += 1
                    continue
                if drops and exposed_pad(c) is p:
                    thermal_left.append(name)
                    continue
                lay = 1 if p.side == "Bottom" else 0
                w = max(min_width, min(width, p.style.width, p.style.height or p.style.width))
                box = N.Item("p", "", "", cu, [((p.x, p.y), (p.x, p.y))], _pad_half(p) + max(reach, fallback) + via + 0.5)
                near = [it for it in items if it.kind in ("keepout", "edge") or N.gap(box, it) == 0.0]

                def leg_hits(a_, b_):
                    """What a straight run from a_ to b_, `w` wide, passes within the clearance of on the
                    pad's layer: the board's, or a classed net's own where more (`classes`)."""
                    run = N.Item("run", "", net, (lay,), [(a_, b_)], w / 2)
                    hits = N.along(N.Item("point", "", "", (lay,), [(a_, a_)]),
                                   N.Item("point", "", "", (lay,), [(b_, b_)]), near, w, r.clearance, (lay,), net)[0]
                    if classes:
                        hits += [(0.0, g_, it) for it in near if it.kind in ("pad", "track", "via") and it.net != net
                                 and classes.get(it.net, 0.0) > r.clearance and lay in it.layers
                                 and r.clearance <= (g_ := N.gap(run, it)) < classes[it.net] - 1e-6]
                    return hits

                def bridged(x, y, path=None):
                    """A run from the pad's centre to (x, y) (along `path`'s legs when given), `w` wide, clear of
                    other nets' copper on the pad's layer: the stub's path (U1.9 on
                    a 0.5 mm row is not)."""
                    legs = path or [(p.x, p.y), (x, y)]
                    return not any(leg_hits(a_, b_) for a_, b_ in zip(legs, legs[1:]))
                close = sorted(((math.hypot(it.segs[0][0][0] - p.x, it.segs[0][0][1] - p.y), it) for it in items
                               if it.kind == "via" and it.net == net and math.hypot(it.segs[0][0][0] - p.x, it.segs[0][0][1] - p.y) <= served
                               and on_plane(*it.segs[0][0]) and bridged(*it.segs[0][0])
                               # a ground via with a stub already: a second stub to it would make one run of two
                               and not (cap < math.inf and any(t.kind == "track" and t.net == net and N.gap(t, it) == 0.0 for t in items))),
                               key=lambda t: t[0])
                if close:
                    vx, vy = close[0][1].segs[0][0]
                    out.segments.append((p.x, p.y, vx, vy, lay, w, gid))
                    items.append(N.Item("track", net, net, (lay,), [((p.x, p.y), (vx, vy))], w / 2))
                    joined += 1
                    if comp is not None:
                        with_via.setdefault(comp, []).append(close[0][1])
                    continue
                state = {"plane": False, "fence": None, "crowd": None, "lane": None, "mouth": None}

                def drop_items(x, y, path=None):
                    """The via at (x, y) and its stub's legs as near.Items."""
                    legs = path or [(p.x, p.y), (x, y)]
                    return ([N.Item("via", net, net, cu, [((x, y), (x, y))], vr)]
                            + [N.Item("track", net, net, (lay,), [(a_, b_)], w / 2) for a_, b_ in zip(legs, legs[1:])])

                def fits(x, y, path=None, own_body=False):
                    # off-plane first: a spot another net's pour wins on every one of this
                    # net's plane layers is no place for its via, whatever the fences say;
                    # tested after fence(), such pads read "no room"
                    if (cap < math.inf and N.gap(N.Item("point", "", "", cu, [((x, y), (x, y))]), pad) > cap + 1e-6) or not on_plane(x, y):
                        return False
                    state["plane"] = True
                    v = N.Item("via", net, net, cu, [((x, y), (x, y))], vr)
                    # a classed net's copper keeps its own clearance off the via (hbridge's MOTOR 0.3)
                    if classes and any(it.kind in ("pad", "track", "via") and it.net != net and classes.get(it.net, 0.0) > r.clearance
                                       and N.gap(v, it) < classes[it.net] - 1e-6 for it in near):
                        return False
                    # 0.15 off its own pad; a track width off every other pad of its net, or
                    # a router's plane step reads the via as that pad's graze and bridges the two
                    # with a track centre to centre (svf C1.1's via 0.17 off R14.1: 1.1 mm
                    # of top-side ground that pcb drc then counted as traced)
                    if any(it.kind == "pad" and it.net == net and N.gap(v, it) < (N.OWN_PAD - 1e-6 if it is pad else max(0.15, r.width + 0.01))
                           for it in near):
                        return False
                    if edge > r.clearance and any(it.kind == "edge" and N.gap(v, it) < edge for it in near):
                        return False
                    if bodies and _under([bd for bd in bodies if not (own_body and bd[-1] == c.ref)], x, y):
                        return False
                    if fp_clear and any(it.kind == "pad" and it.net != net and it.name.split(".")[0] in fp_clear
                                        and N.gap(v, it) < fp_clear[it.name.split(".")[0]] for it in near):
                        return False
                    # copper to a same-net via: the hole rule, and never under `sliver` (pcb fanout's neck)
                    if any(it.kind == "via" and it.net == net and N.gap(v, it) < max(hole_gap, sliver) for it in near):
                        return False
                    if not bridged(x, y, path):
                        if state["crowd"] is None:
                            legs = path or [(p.x, p.y), (x, y)]
                            hits = [h for a_, b_ in zip(legs, legs[1:]) for h in leg_hits(a_, b_)]
                            state["crowd"] = what(hits[0][2]) if hits else None
                        return False
                    # a net with no plane: another's pour gives way round it
                    f = fence(x, y, ("F.Cu", "B.Cu")[lay]) if own_pours else None
                    if f:
                        state["fence"] = state["fence"] or f
                        return False
                    # the last test, so the pin named is one whose mouth alone refused a spot
                    m = E.in_mouth(mouths, net, x, y, vr, r.clearance, r.width, classes) if mouths else None
                    if m:
                        state["mouth"] = state["mouth"] or m
                        return False
                    if lanes is not None:
                        walled = lanes.blocks(drop_items(x, y, path))
                        if walled:
                            state["lane"] = state["lane"] or walled[0]
                            return False
                    return True
                hit = hit_path = None
                if drops and only is None:
                    # a drop's spot is pcb near --via's (the LDO's agent was offered 1.0 mm off U2.2's
                    # centre and the drop went 0.2 mm further, on a crooked stub): near.via_spots, outboard,
                    # nearest first, the first one that fits with a stub straight out along one of the pad's own
                    # axes: from the pad's centre, or from beside it inside the pad when the spot stands a little
                    # off the centre line (U2.2 against C3.1, 0.05 mm up), the track's edge kept inside the pad
                    cs, sn = math.cos(p.angle), math.sin(p.angle)
                    hu, hv = p.style.width / 2, (p.style.height or p.style.width) / 2
                    spots, _nb = N.via_spots(b, pad, items, via, r.clearance, n=12,
                                             reach=_pad_half(p) + vr + N.OWN_PAD + (cap if cap < math.inf else STUB))
                    for _d, x, y in spots:
                        u_, v_ = (x - p.x) * cs + (y - p.y) * sn, -(x - p.x) * sn + (y - p.y) * cs
                        if abs(u_) >= abs(v_):            # out along u, off the centre line by v_
                            if abs(v_) > hv - w / 2 + 1e-6:
                                continue                  # the stub would leave the pad's side: an odd angle
                            start = (p.x - v_ * sn, p.y + v_ * cs)
                        else:                             # out along v, off the centre line by u_
                            if abs(u_) > hu - w / 2 + 1e-6:
                                continue
                            start = (p.x + u_ * cs, p.y + u_ * sn)
                        start = (round(start[0], 4), round(start[1], 4))
                        state["plane"] = True
                        if fits(x, y, [start, (x, y)]):
                            hit, hit_path = (round(x, 3), round(y, 3)), [start, (round(x, 3), round(y, 3))]
                            break
                if hit is None and only is None:
                    for ux, uy, ext in _pad_axes(c, p):
                        for k in range(int(round(reach / 0.1)) + 1):
                            d = ext + vr + 0.15 + 0.1 * k
                            x, y = round(p.x + ux * d, 3), round(p.y + uy * d, 3)
                            if not on_plane(x, y):
                                continue
                            state["plane"] = True
                            ok, blockers = N.via_fit(N.Item("point", "", "", cu, [((x, y), (x, y))]), near, via, r.clearance, net)
                            if not ok:
                                if state["crowd"] is None and blockers:
                                    state["crowd"] = what(blockers[0][1])     # the nearest spot's, the one tried first
                                continue
                            if fits(x, y):
                                hit = (x, y)
                                break
                        if hit:
                            break
                if hit is None and only is not None and prefer is not None:
                    hit = _beside_cap(b, c, p, prefer, near, via, vr, r.clearance, net, _pad_half(p) + fallback, fits, out, name)
                if hit is None and fallback > 0 and prefer is None:
                    cs, sn = math.cos(p.angle), math.sin(p.angle)

                    def score(x, y, d):
                        """Nearest first; a spot off the pad's own axes waits 0.25 mm (a stub at an odd angle)."""
                        u, v_ = (x - p.x) * cs + (y - p.y) * sn, -(x - p.x) * sn + (y - p.y) * cs
                        return d + (0.0 if min(abs(u), abs(v_)) < 0.05 else 0.25)
                    best = N.nearest_fit(N.Item("point", "", "", cu, [((p.x, p.y), (p.x, p.y))]), near, via, r.clearance, net,
                                         reach=_pad_half(p) + fallback, score=score, accept=fits)
                    if best:
                        hit = (round(best[1], 3), round(best[2], 3))
                if hit is None and drops and only is None:
                    # a crowded pin (io's U1.10): out past the tip then 45 or sideways,
                    # then in under its own body; the pad's narrow side first, then the track width
                    inward = exposed_pad(c) is None
                    narrow = max(r.width, 0.25)
                    for w in [w] + ([narrow] if w > narrow + 1e-6 else []):
                        for path, own_body in _drop_paths(c, p, vr, cap if cap < math.inf else STUB, inward):
                            x, y = path[-1]
                            ok, blockers = N.via_fit(N.Item("point", "", "", cu, [((x, y), (x, y))]), near, via, r.clearance, net)
                            if ok and fits(x, y, path, own_body):
                                hit, hit_path = (x, y), path
                                break
                        if hit:
                            break
                if hit is None:
                    if not state["plane"]:
                        pending.append((comp, name, "off", f"no spot inside a {net} pour near it: its plane first, "
                                                           f"pcb pour BOARD --add {net} LAYER", None))
                    elif state["fence"]:
                        reach_ = f", so a {net} via there reaches no {net} plane" if len(cu) == 2 else ""
                        pending.append((comp, name, "fence", f"every spot that fits: {state['fence']}{reach_}; give {net} that layer "
                                                             f"here (a smaller pour, or that net routed by width), or move the part",
                                        state["fence"]))
                    else:
                        crowd = f"{state['crowd']} stands on the nearest spot; " if state["crowd"] else ""
                        if state["lane"]:
                            crowd += f"every spot that fits walls another pin's lane out ({state['lane']}: pcb egress BOARD); "
                        if state["mouth"]:
                            crowd += f"every spot that fits stands in the mouth of a fine-pitch pin's way out ({state['mouth']}); "
                        pending.append((comp, name, "room", f"no room for a {net} via: {crowd}what {'else ' if crowd else ''}crowds it: pcb near BOARD {name}; "
                                        + (f"move that or this part (a ground stub stops at {cap:g} mm)" if cap < math.inf
                                           else f"a farther spot: pcb via BOARD {name} --reach 3; else move the part"), None))
                    continue
                x, y = hit
                if state["mouth"]:
                    off_mouth[name] = state["mouth"]
                if lanes is not None:
                    lanes.add(drop_items(x, y, hit_path))
                out.vias.append((x, y, gid))
                v = N.Item("via", net, net, cu, [((x, y), (x, y))], vr)
                items.append(v)
                if comp is not None:
                    with_via.setdefault(comp, []).append(v)
                legs = hit_path or [(p.x, p.y), (x, y)]
                for (ax, ay), (bx, by) in zip(legs, legs[1:]):
                    out.segments.append((ax, ay, bx, by, lay, w, gid))
                    items.append(N.Item("track", net, net, (lay,), [((ax, ay), (bx, by))], w / 2))
                stubs += 1
                laid += 1
        # a pad with no room of its own, whose copper reaches a via laid or found after it was tried, inside `own`
        left = []
        for item in pending:
            if served_by(pad_of[item[1]], item[0]):
                grouped += 1
            else:
                left.append(item)
        by_pour: list[str] = []
        island_of: dict[str, str] = {}
        islands: list[str] = []
        if left and judge is not None and is_ground(net):
            by_pour, flagged = judge(out, [it[1] for it in left])
            for where, pads, _n in flagged:
                islands.append(f"the {net} island on {where} holds {' '.join(pads)} and reaches no via")
                for n_ in pads:
                    island_of[n_] = (f"in the {net} island on {where} with {' '.join(pads)}, which no via joins to another "
                                     f"layer's {net}: a stitching via in that island")
        pour_n = 0
        for comp, name, kind, why, f in left:
            if name in by_pour:
                pour_n += 1
                continue
            if name in island_of:
                out.failed.append((name, island_of[name]))
                continue
            out.failed.append((name, why))
            if kind == "off":
                off_pour.append(name)
            elif kind == "fence":
                fenced[name] = f
            else:
                no_room.append(name)
        n_shared = sum(1 for s in share_lines if " serves " in s)
        if drops and n_shared:
            line = (f"{net}: {laid + n_shared} drop via(s): {n_shared} shared by {len(shared)} pads within "
                    f"{_AT_PIN:g} mm of each other, {laid} each tied to its own pad by a stub")
        else:
            line = (f"{net}: {laid} drop via(s), each tied to its pad by a stub" if drops
                    else f"{net}: {laid} via(s), {stubs} with a stub")
        if thermal_left:
            line += f"; exposed pad(s) {' '.join(thermal_left)} left to pcb thermal BOARD {' '.join(sorted({n.split('.')[0] for n in thermal_left}))}"
        if joined:
            line += f"; {joined} stub(s) to a via already there"
        if drops and grouped:
            line += f"; left: {grouped} already tied to a via by copper (an exposed pad's thermal vias, an earlier drop)"
        elif grouped:
            line += f"; left: {grouped} served through copper to a via"
        if pour_n:
            line += f"; {pour_n} served through the pour"
        for isl in islands:
            line += f"; {isl}"
        if off_mouth:
            line += "; laid clear of a fine-pitch pin's way out: " + " ".join(f"{n} ({m})" for n, m in off_mouth.items())
        if no_room:
            line += f"; no room: {' '.join(no_room)}"
        if off_pour:
            line += f"; no spot inside a {net} pour: {' '.join(off_pour)}"
        for why in sorted(set(fenced.values())):
            line += f"; in another net's pour ({why}): {' '.join(n for n, f in fenced.items() if f == why)}"
        out.notes.append(line)
        out.notes.extend(share_lines)
    return out


_AT_PIN = 3.0     # tuck.AT_PIN, the near pass's "at the pin": ground pads this close share a drop


def _share_drops(b, r, net, gid, items, served_by, comp_of, with_via, out, bodies, via, width, cap,
                 classes, edge, fp_clear, hole_gap, sliver, fence, what, lanes=None, min_width: float = 0.0):
    """pcb ground --drops: the surface ground pads within AT_PIN of each
    other, pad edge to pad edge (a chain of them is one knot), share one
    via.
    The spot is the one
    whose longest stub is least, each member within `cap` (house.STUB) of
    it from its pad's edge, clear as a single drop's is, never under a body
    or on a pad; each member is tied by its own straight stub, an L along
    its pad's axes where straight will not lay. A knot with no such spot
    splits at its widest gap and tries again; a pad left alone takes its own
    drop in the caller's loop. A spot whose via or stubs would wall another
    pin's straight lane out (`lanes`, an egress.Check) is passed for the
    next. Lays into `out` and `items`; returns (log lines, the pads
    served)."""
    from . import near as N
    from .tuck import AT_PIN
    assert AT_PIN == _AT_PIN
    vr = via / 2
    cu = b.through()
    cand = []
    for c in b.components:
        ep = exposed_pad(c)
        for p in c.pads:
            if p.net != gid or p.side == "Both" or p is ep:
                continue
            name = f"{c.ref}.{p.number}"
            pad = next(it for it in items if it.kind == "pad" and it.name == name)
            if served_by(pad, comp_of.get(id(pad))):
                continue
            cand.append((c, p, name, pad, 1 if p.side == "Bottom" else 0))
    parent = list(range(len(cand)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(cand)):
        for j in range(i + 1, len(cand)):
            if cand[i][4] == cand[j][4] and N.gap(cand[i][3], cand[j][3]) <= AT_PIN + 1e-6:
                parent[find(i)] = find(j)
    knots: dict[int, list] = {}
    for i, m in enumerate(cand):
        knots.setdefault(find(i), []).append(m)
    lines: list[str] = []
    served: set[str] = set()

    def stub_w(p):
        return max(min_width, min(width, p.style.width, p.style.height or p.style.width))

    def clear_run(a_, b_, lay, w):
        """What a straight run a_ to b_, `w` wide on `lay`, comes within the clearance (a classed net's own
        where more) of; None when clear."""
        run = N.Item("run", "", net, (lay,), [(a_, b_)], w / 2)
        for it in items:
            if it.kind not in ("pad", "track", "via", "keepout", "edge") or lay not in it.layers:
                continue
            if it.kind in ("pad", "track", "via") and it.net == net:
                continue
            if not N.blocks(it, "tracks"):                # a stub is a track: a vias-only rule area lets it by
                continue
            g = N.gap(run, it)
            need = max(r.clearance, (classes or {}).get(it.net, 0.0))
            if (it.kind == "keepout" and g == 0.0) or (it.kind != "keepout" and g < need - EPS):
                return it
        return None

    def odd(m, x, y):
        """1 when the straight stub from the member's pad centre to (x, y) is off 0, 45 and 90."""
        a = math.degrees(math.atan2(y - m[1].y, x - m[1].x)) % 45.0
        return 0 if min(a, 45.0 - a) < 0.05 or math.hypot(x - m[1].x, y - m[1].y) < 1e-3 else 1

    def paths_for(m, x, y):
        """The member's stub to (x, y), every leg at 0, 45 or 90 (cleanup's square pass relays any other,
        and a sliver it leaves at a shared via loops): straight from its pad's centre when that is one
        of those angles, else two legs, straight then 45 or 45 then straight, else an L; the bend
        outside the pad and the via."""
        c, p, _name, _pad, lay = m
        w = stub_w(p)
        a = (p.x, p.y)
        dx, dy = x - p.x, y - p.y
        if not odd(m, x, y):
            hit = clear_run(a, (x, y), lay, w)
            return ([a, (x, y)], None) if hit is None else (None, hit)
        sx, sy = math.copysign(1.0, dx), math.copysign(1.0, dy)
        d = min(abs(dx), abs(dy))
        if abs(dx) >= abs(dy):
            corners = [(p.x + dx - sx * d, p.y), (p.x + sx * d, p.y + dy)]
        else:
            corners = [(p.x, p.y + dy - sy * d), (p.x + dx, p.y + sy * d)]
        corners += [(x, p.y), (p.x, y)]
        first = None
        for k in corners:
            k = (round(k[0], 3), round(k[1], 3))
            # the bend clear of the via's copper and off the pad: a joint inside either reads as a
            # second way in, a loop cleanup cuts and the square pass lays again (ldo's C3.2)
            if math.hypot(x - k[0], y - k[1]) < vr + 0.05 or N.gap(N.Item("point", "", "", (lay,), [(k, k)]), m[3]) == 0.0:
                continue
            hit = clear_run(a, k, lay, w) or clear_run(k, (x, y), lay, w)
            if hit is None:
                return [a, k, (x, y)], None
            first = first or hit
        return None, first

    def star(knot, x, y, paths):
        """The shared via and every member's stub legs as near.Items."""
        return ([N.Item("via", net, net, cu, [((x, y), (x, y))], vr)]
                + [N.Item("track", net, net, (m[4],), [(a_, b_)], stub_w(m[1]) / 2)
                   for m, path in zip(knot, paths) for a_, b_ in zip(path, path[1:])])

    def spot(knot):
        """(x, y, paths, gaps) for the knot's shared via, or (None, why)."""
        pts = [q for m in knot for s in m[3].segs for q in s]
        x0, x1 = min(q[0] for q in pts) - cap, max(q[0] for q in pts) + cap
        y0, y1 = min(q[1] for q in pts) - cap, max(q[1] for q in pts) + cap
        names = {m[2] for m in knot}
        # the 0.1 mm grid, and where two members' 0/45/90 rays cross: a stub at one of those
        # angles is one cleanup's square pass leaves alone
        cands = {(round(x0 + 0.1 * i, 3), round(y0 + 0.1 * j, 3))
                 for i in range(int((x1 - x0) / 0.1) + 1) for j in range(int((y1 - y0) / 0.1) + 1)}
        dirs = [(math.cos(k * math.pi / 4), math.sin(k * math.pi / 4)) for k in range(4)]
        for i, ma in enumerate(knot):
            for mb in knot[i + 1:]:
                for da in dirs:
                    for db in dirs:
                        det = da[0] * -db[1] + db[0] * da[1]
                        if abs(det) < 1e-9:
                            continue
                        rx, ry = mb[1].x - ma[1].x, mb[1].y - ma[1].y
                        t = (rx * -db[1] + db[0] * ry) / det
                        cands.add((round(ma[1].x + da[0] * t, 3), round(ma[1].y + da[1] * t, 3)))

        spots = []
        for x, y in cands:
            pt = N.Item("point", "", "", cu, [((x, y), (x, y))])
            gs = [N.gap(pt, m[3]) for m in knot]
            if max(gs) <= cap + 1e-6:
                spots.append((max(gs), sum(odd(m, x, y) for m in knot), sum(gs), x, y, gs))
        if not spots:
            return None, f"no spot within {cap:g} mm of every pad's edge"
        # the least longest stub, within 0.3 mm of it the fewest stubs at an odd angle first
        least = min(t[0] for t in spots)
        spots.sort(key=lambda t: (t[0] > least + 0.3, t[1], round(t[0], 3), t[2]))
        why = None
        for _mx, _odd, _sm, x, y, gs in spots:
            v = N.Item("via", net, net, cu, [((x, y), (x, y))], vr)
            ok, blockers = N.via_fit(N.Item("point", "", "", cu, [((x, y), (x, y))]), items, via, r.clearance, net)
            if not ok:
                why = why or f"{what(blockers[0][1])} stands on the best spot"
                continue
            if classes and any(it.kind in ("pad", "track", "via") and it.net != net and classes.get(it.net, 0.0) > r.clearance
                               and N.gap(v, it) < classes[it.net] - 1e-6 for it in items):
                continue
            if any(it.kind == "pad" and it.net == net and N.gap(v, it) < (0.15 if it.name in names else max(0.15, r.width + 0.01))
                   for it in items):
                why = why or "the best spot is on a pad"
                continue
            if edge > r.clearance and any(it.kind == "edge" and N.gap(v, it) < edge for it in items):
                continue
            if bodies and _under(bodies, x, y):
                why = why or "the best spot is under a part's body"
                continue
            if fp_clear and any(it.kind == "pad" and it.net != net and it.name.split(".")[0] in fp_clear
                                and N.gap(v, it) < fp_clear[it.name.split(".")[0]] for it in items):
                continue
            if any(it.kind == "via" and it.net == net and N.gap(v, it) < max(hole_gap, sliver) for it in items):
                continue
            if fence and fence(x, y):
                why = why or fence(x, y)
                continue
            paths = []
            for m in knot:
                path, hit = paths_for(m, x, y)
                if path is None:
                    why = why or f"{m[2]}'s stub meets {what(hit) if hit is not None else 'copper'}"
                    break
                paths.append(path)
            else:
                walled = lanes.blocks(star(knot, x, y, paths)) if lanes is not None else []
                if walled:
                    why = why or f"the best spot walls {walled[0]}'s lane out"
                    continue
                return (x, y, paths, gs), None
        return None, why or "no clear spot"

    def pieces(ms):
        """`ms` regrouped by AT_PIN, each piece one chain."""
        idx = {id(m): i for i, m in enumerate(cand)}
        roots: dict[int, list] = {}
        sub = list(range(len(ms)))

        def f2(i):
            while sub[i] != i:
                i = sub[i]
            return i
        for i in range(len(ms)):
            for j in range(i + 1, len(ms)):
                if N.gap(ms[i][3], ms[j][3]) <= AT_PIN + 1e-6:
                    sub[f2(i)] = f2(j)
        for i, m in enumerate(ms):
            roots.setdefault(f2(i), []).append(m)
        return sorted(roots.values(), key=lambda g: idx[id(g[0])])

    def best_part(knot):
        """The largest chain of the knot's pads, fewest left out first, that has a shared spot: (members, hit)."""
        from itertools import combinations
        n = len(knot)
        for k in range(n - 1, 1, -1):
            if n > 7 and k < n - 2:
                break                       # a big knot: the near splits only, the rest each its own drop
            for combo in combinations(knot, k):
                if len(pieces(list(combo))) != 1:
                    continue
                hit, _why = spot(list(combo))
                if hit is not None:
                    return list(combo), hit
        return None, None

    def lay_knot(knot):
        if len(knot) < 2:
            return
        hit, why = spot(knot)
        if hit is None:
            part, hit = best_part(knot)
            rest = [m for m in knot if part is None or m not in part]
            # each pad left out within AT_PIN of the shared one's members, and what kept it off that via
            apart = []
            for m in rest:
                if part and any(N.gap(m[3], q[3]) <= AT_PIN + 1e-6 for q in part):
                    apart.append(f"{m[2]} ({spot(part + [m])[1]})")
                else:
                    apart.append(m[2])
            lines.append(f"{net}: {' '.join(m[2] for m in knot)} share no spot ({why}); "
                         + (f"{' '.join(m[2] for m in part)} share one, " if part else "")
                         + f"apart: {', '.join(apart)}")
            if part is None:
                return
            put(part, hit)
            for piece in pieces(rest):
                lay_knot(piece)
            return
        put(knot, hit)

    def put(knot, hit):
        x, y, paths, gs = hit
        if lanes is not None:
            lanes.add(star(knot, x, y, paths))
        out.vias.append((x, y, gid))
        v = N.Item("via", net, net, cu, [((x, y), (x, y))], vr)
        items.append(v)
        ls = []
        for m, path in zip(knot, paths):
            w = stub_w(m[1])
            for (ax, ay), (bx, by) in zip(path, path[1:]):
                out.segments.append((ax, ay, bx, by, m[4], w, gid))
                items.append(N.Item("track", net, net, (m[4],), [((ax, ay), (bx, by))], w / 2))
            comp = comp_of.get(id(m[3]))
            if comp is not None:
                with_via.setdefault(comp, []).append(v)
            served.add(m[2])
            if len(path) > 2:
                ls.append(m[2])
        # the board's frame negates KiCad's Y: the log reads as KiCad shows it
        lines.append(f"{net}: via at ({x:.2f}, {-y:.2f}) serves {' '.join(m[2] for m in knot)} "
                     f"(stubs {' '.join(f'{g:.1f}' for g in gs)} mm)"
                     + (f"; {' '.join(ls)} by two legs, a straight stub there off 0, 45 and 90" if ls else ""))
    for knot in knots.values():
        lay_knot(knot)
    return lines, served


BESIDE = ("beside the cap", "next to the cap, toward the chip", "along the run", "at the pin")


def _beside_cap(b: B.Board, c: B.Component, p: B.Pad, pin: tuple[float, float], near: list, via: float, vr: float,
                clearance: float, net: str, reach: float, fits, out: Copper, name: str):
    """A bypass cap's rail pad's via (pcb astar, after the near runs): the
    spot that fits, in this order (the author 12/15, "the VIA should strongly
    prefer the cap over the pin itself": power reaches the cap first, then
    the pin): beside the pad, off its sides across the line from `pin` to
    the pad, close to it; then next to the pad toward the chip; then
    further along the run; at the pin (nearer it than the pad) only when
    nothing else fits, said in a note. Never under the cap's own body.
    Where both sides fit, the one with more room to other nets' copper.
    Nearest first within each; a stub off the pad's axes waits 0.25 mm."""
    from . import near as N
    L = math.hypot(p.x - pin[0], p.y - pin[1]) or 1.0
    ux, uy = (p.x - pin[0]) / L, (p.y - pin[1]) / L            # pin -> pad
    cs, sn = math.cos(p.angle), math.sin(p.angle)
    hw, hh = p.style.width / 2, (p.style.height or p.style.width) / 2
    h = abs(hw * (ux * cs + uy * sn)) + abs(hh * (-ux * sn + uy * cs))   # the pad's half extent along the run
    close = _pad_half(p) + vr + N.OWN_PAD + 0.5
    body = [bd for bd in _bodies(b, vr) if bd[-1] == c.ref]
    cands = []
    n = int(reach / 0.1)
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            dx, dy = i * 0.1, j * 0.1
            d = math.hypot(dx, dy)
            if d > reach:
                continue
            x, y = round(p.x + dx, 4), round(p.y + dy, 4)
            if _under(body, x, y):
                continue
            al, ac = dx * ux + dy * uy, -dx * uy + dy * ux
            if math.hypot(x - pin[0], y - pin[1]) <= d:
                tier = 3
            elif d > close:
                tier = 2
            elif abs(al) <= h:
                tier = 0
            else:
                tier = 1
            u, v = dx * cs + dy * sn, -dx * sn + dy * cs
            cands.append((tier, d + (0.0 if min(abs(u), abs(v)) < 0.05 else 0.25), x, y, 1 if ac > 0 else -1))
    cands.sort()
    sides: dict = {}
    for tier, _s, x, y, side in cands:
        if sides and tier > 0:
            break
        if tier == 0 and side in sides:
            continue
        pt = N.Item("point", "", "", b.through(), [((x, y), (x, y))])
        if not (N.via_fit(pt, near, via, clearance, net)[0] and fits(x, y)):
            continue
        if tier > 0:
            if tier == 3:
                out.notes.append(f"{name}: its via at the pin, {math.hypot(x - pin[0], y - pin[1]):.1f} mm from it: nothing nearer the cap fits")
            return x, y
        sides[side] = (x, y)
        if len(sides) == 2:
            break
    if not sides:
        return None

    def room(xy):
        v_ = N.Item("via", net, net, b.through(), [(xy, xy)], vr)
        return min((N.gap(v_, it) for it in near if it.net != net and it.kind in ("pad", "track", "via", "edge")), default=9.0)
    return max(sides.values(), key=room)


def _bodies(b: B.Board, grow: float) -> list:
    """Each part's body as (cx, cy, cos, sin, u0, v0, u1, v1, ref): the box
    its surface pads' centres span in its own frame, `grow` mm round it. A
    via centre inside one is under that part (hbridge's U2: a stitch
    via landed under the body beside the exposed pad)."""
    out = []
    for c in b.components:
        smd = [p for p in c.pads if p.side != "Both"]
        if len(smd) < 2:
            continue
        cs, sn = math.cos(-c.angle), math.sin(-c.angle)
        us = [(p.x - c.x) * cs - (p.y - c.y) * sn for p in smd]
        vs = [(p.x - c.x) * sn + (p.y - c.y) * cs for p in smd]
        out.append((c.x, c.y, cs, sn, min(us) - grow, min(vs) - grow, max(us) + grow, max(vs) + grow, c.ref))
    return out


def _drop_paths(c: B.Component, p: B.Pad, vr: float, cap: float, inward: bool, step: float = 0.1):
    """A crowded ground pin's drop stubs, as ([pad centre, ..., via], under
    its own body): out along the pad's own axis past its tip, then 45
    degrees outward, either hand; then out and sideways; then, when
    `inward` (no exposed pad), straight in under the part's own body (pcb
    fanout's rule for a part with none). Shortest first within each kind;
    the via within `cap` (house.STUB) of the pad's edge, the cap read again
    by the caller exactly."""
    ux, uy, ext = _pad_axes(c, p)[0]
    vx, vy = -uy, ux
    h = math.sqrt(0.5)
    # the stub starts inside the pad, half its narrow side back from the tip it leaves: a 2.3 mm
    # SOIC pin's centre start traced 1.2 mm of ground inside its own pad (io U1.10)
    ins = min(p.style.width, p.style.height or p.style.width) / 2
    out0 = (round(p.x + ux * max(ext - ins, 0.0), 3), round(p.y + uy * max(ext - ins, 0.0), 3))
    in0 = (round(p.x - ux * max(ext - ins, 0.0), 3), round(p.y - uy * max(ext - ins, 0.0), 3))
    reach = cap + vr + 0.2
    diag, side = [], []
    for i in range(int(round(reach / step)) + 1):
        k = i * step                                        # past the tip, along the axis
        tip = (p.x + ux * (ext + k), p.y + uy * (ext + k))
        for j in range(1, int(round(reach / step)) + 1):
            d = j * step
            for s in (1.0, -1.0):
                dv = (round(tip[0] + (ux + s * vx) * h * d, 3), round(tip[1] + (uy + s * vy) * h * d, 3))
                diag.append((k + d, [out0, tip, dv]))
                sv = (round(tip[0] + s * vx * d, 3), round(tip[1] + s * vy * d, 3))
                if k > 0:
                    side.append((k + d, [out0, tip, sv]))
    for _l, path in sorted(diag, key=lambda t: t[0]):
        yield path, False
    for _l, path in sorted(side, key=lambda t: t[0]):
        yield path, False
    if inward:
        for i in range(int(round(reach / step)) + 1):
            d = ext + vr + 0.15 + i * step
            yield [in0, (round(p.x - ux * d, 3), round(p.y - uy * d, 3))], True


def _under(bodies, x, y) -> bool:
    for cx, cy, cs, sn, u0, v0, u1, v1, *_ref in bodies:
        u, v = (x - cx) * cs - (y - cy) * sn, (x - cx) * sn + (y - cy) * cs
        if u0 < u < u1 and v0 < v < v1:
            return True
    return False


def _touches(it, isl, isl_box) -> bool:
    """Does copper item `it` overlap filled island `isl` (a poly Item)? A
    spoke into a pad, a via inside the fill or on its spokes, a track
    running onto it. Island segments are cut to the item's box first: a
    plane's outline runs to thousands of points."""
    from . import near as N
    from .route import inside, poly_index
    pts = [q for s in it.segs for q in s] + list(it.poly or [])
    x0, x1 = min(q[0] for q in pts) - it.r, max(q[0] for q in pts) + it.r
    y0, y1 = min(q[1] for q in pts) - it.r, max(q[1] for q in pts) + it.r
    if x1 < isl_box[0] or x0 > isl_box[2] or y1 < isl_box[1] or y0 > isl_box[3]:
        return False
    index = poly_index(isl.poly)                  # the island's edges by height: the same tests, on the edges near
    if any(index.inside(q[0], q[1]) for q in pts):
        return True
    segs = [(a, b) for a, b in index.edges(y0, y1) if not (max(a[0], b[0]) < x0 or min(a[0], b[0]) > x1)]
    if it.poly and any(inside(q[0], q[1], it.poly) for s in segs for q in s):
        return True
    return any(N._seg_seg(a, b, c, d) <= it.r + 1e-6 for a, b in it.segs for c, d in segs)


def through_pour(b: B.Board, refused: list[str], islands: list) -> tuple[list[str], list[tuple[str, list[str], str]]]:
    """The ground pads `via` refused, judged again on a filled board: a pad
    is served through the pour when its spokes join it to an island of its
    net, and that island, by its own copper or the pads and tracks it
    touches, reaches a via or a through pad (another layer's ground). An
    island that holds refused pads and reaches none is named once.

    `b` is the board after the ground step's copper, `islands` its fill
    (kicad.fill_islands). Returns (pads served, [(island, its pads, net)]),
    an island as `LAYER at (x, y)`."""
    from . import near as N
    from .kicad import copper_name
    items = N.items(b)
    by_name = {it.name: it for it in items if it.kind == "pad"}
    served: list[str] = []
    flagged: dict[int, tuple[str, list[str], str]] = {}
    for net in sorted({by_name[n].net for n in refused if n in by_name}):
        same = [it for it in items if it.net == net and it.kind in ("pad", "track", "via")]
        isl = [N._poly_item("pour", "", net, (lay,), pts) for n, lay, pts in islands if n == net and len(pts) > 2]
        boxes = [(min(q[0] for q in i.poly), min(q[1] for q in i.poly), max(q[0] for q in i.poly), max(q[1] for q in i.poly)) for i in isl]
        nodes = same + isl
        parent = list(range(len(nodes)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i, j in N.touching(same):            # (the pairs whose boxes meet: no other pair has a gap of 0)
            if same[i].kind == "pad" and same[j].kind == "pad":
                continue
            if set(same[i].layers) & set(same[j].layers) and N.gap(same[i], same[j]) == 0.0:
                parent[find(i)] = find(j)
        for k, island in enumerate(isl):
            for i, it in enumerate(same):
                if island.layers[0] in it.layers and _touches(it, island, boxes[k]):
                    parent[find(i)] = find(len(same) + k)
        reach = {find(i) for i, it in enumerate(same) if it.kind == "via" or (it.kind == "pad" and len(it.layers) > 1)}
        for name in refused:
            pad = by_name.get(name)
            if pad is None or pad.net != net:
                continue
            i = next(k for k, it in enumerate(same) if it is pad)
            # an island the pad itself touches, by its spokes: one reached only through a track to
            # some via (the inner plane round a far via) is the copper via() already judged
            mine = [k for k in range(len(isl)) if isl[k].layers[0] in pad.layers and _touches(pad, isl[k], boxes[k])]
            if not mine:
                continue                                  # no island reaches it: refused as it was
            if find(i) in reach:
                served.append(name)
                continue
            k = mine[0]
            bx = boxes[k]
            where = f"{copper_name(isl[k].layers[0])} at ({(bx[0] + bx[2]) / 2:.2f}, {(bx[1] + bx[3]) / 2:.2f})"
            flagged.setdefault(find(i), (where, [], net))[1].append(name)
    return served, list(flagged.values())


def widths(path, nets: list[str] | None = None) -> list[str]:
    """Track length per net and per width, read from the file: every net
    named, else every net in a class other than Default and every net
    with a track wider than the Default class width (a neck-down under it
    is the router's, and every fanned-out signal has one). A net in a class
    whose width is wider than the width most of its length runs at is
    flagged `<- thin`. Segments and arcs (an arc by its chord) count;
    `(net N)` and `(net "NAME")` both read."""
    from pathlib import Path
    from lcsc2kicad import sx
    from .kicad import NetClasses
    path = Path(path)
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    table = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}

    def name_of(n):
        v = n[1]
        return str(v) if isinstance(v, sx.Str) or not str(v).lstrip("-").isdigit() else table.get(int(v), f"#{v}")

    cls = NetClasses(path)
    runs: dict[str, dict[float, float]] = {}
    for s in doc:
        if not (isinstance(s, list) and s and s[0] in ("segment", "arc")):
            continue
        n = sx.get(s, "net")
        if n is None or len(n) < 2:
            continue
        name = name_of(n)
        (ax, ay), (bx, by) = sx.floats(s, "start"), sx.floats(s, "end")
        w = round(sx.floats(s, "width", 1)[0], 3) if sx.get(s, "width") else 0.2
        runs.setdefault(name, {})
        runs[name][w] = runs[name].get(w, 0.0) + math.hypot(bx - ax, by - ay)
    dflt = cls.default
    if nets:
        pick = list(nets)
    else:
        pick = sorted({n for n in runs if cls.of(n) != "Default" or any(w > dflt + 1e-6 for w in runs[n])}
                      | {n for n in table.values() if n and cls.of(n) != "Default"})
    out = []
    wide = max((len(n) for n in pick), default=0)
    for net in pick:
        by_w = runs.get(net, {})
        total = sum(by_w.values())
        c, cw = cls.of(net), cls.width(net)
        parts = "  ".join(f"{U.mil(w)} {L:.1f} mm" for w, L in sorted(by_w.items()) if L >= 0.05)
        line = f"{net:<{wide}}  {total:6.1f} mm  {c} {U.mil(cw)}  {parts or 'no tracks'}"
        if by_w and c != "Default" and max(by_w.items(), key=lambda t: t[1])[0] < cw - 1e-6:
            line += "  <- thin"
        out.append(line)
    return out


def thermal_pad(c: B.Component) -> list[B.Pad]:
    """A part's exposed pad as the pieces it is drawn in: its surface pads
    grouped by number, the group lying under the body (centre strictly
    inside the box the other pads span, in the part's frame) and the
    largest such, else the largest group by area. The largest single pad
    was pad 1 of an ESP32-S3-WROOM-1 (1.5 x 0.9), whose exposed pad 41 is
    nine 0.9 mm squares."""
    groups: dict[str, list[B.Pad]] = {}
    for p in c.pads:
        if p.side != "Both" and p.numbered:            # an unnumbered pad is a stencil window, pcb thermal's own
            groups.setdefault(p.number, []).append(p)
    if not groups:
        return []
    area = lambda g: sum(p.style.width * (p.style.height or p.style.width) for p in g)
    cs, sn = math.cos(-c.angle), math.sin(-c.angle)
    local = lambda x, y: ((x - c.x) * cs - (y - c.y) * sn, (x - c.x) * sn + (y - c.y) * cs)
    inside = []
    for num, g in groups.items():
        rest = [local(q.x, q.y) for k, h in groups.items() if k != num for q in h]
        if len(rest) < 2:
            continue
        u, v = local(sum(p.x for p in g) / len(g), sum(p.y for p in g) / len(g))
        if (min(q[0] for q in rest) + 0.01 < u < max(q[0] for q in rest) - 0.01
                and min(q[1] for q in rest) + 0.01 < v < max(q[1] for q in rest) - 0.01):
            inside.append(g)
    return max(inside or groups.values(), key=area)


def no_net(b: B.Board, p: B.Pad) -> bool:
    """A pad on no net: none, or KiCad's own unconnected-(...) for a pin the sheet leaves open."""
    n = b.nets.get(p.net, "") if p.net is not None and p.net >= 0 else ""
    return not n or n.startswith("unconnected-")


def _on_pad(p: B.Pad, x: float, y: float) -> bool:
    """(x, y) on a pad's rectangle, the pad's own turn taken."""
    w, h = p.style.width, p.style.height or p.style.width
    c, s = math.cos(p.angle), math.sin(p.angle)
    u, v = (x - p.x) * c + (y - p.y) * s, -(x - p.x) * s + (y - p.y) * c
    return abs(u) <= w / 2 and abs(v) <= h / 2


#: The widest box pcb thermal lays by default, mm: past it the vias leave the die's shadow
THERMAL_SPAN = 2.5

#: What pcb thermal lays in a pad when no flag says, in the order tried: vias a side, via and hole (mm).
#: The first whose paste windows keep kicad.PASTE_FLOOR of the pad is laid (thermal_plan)
THERMAL_TRIES = ((2, 0.6, 0.3), (1, 0.6, 0.3))


def _thermal_box(w: float, h: float, grid: int, via: float, pitch: float | None = None) -> tuple[float, float, list[tuple[float, float]]]:
    """(pitch, span, spots) of a grid x grid box of vias on a w x h pad, the spots in the pad's frame, centre 0.
    With no pitch the box is as wide as the pad holds, each `via` ring at the pad's edge, THERMAL_SPAN at most."""
    pp = pitch
    if pp is None:
        span = max(0.0, min(min(w, h) - via, THERMAL_SPAN)) if grid > 1 else 0.0
        pp = span / (grid - 1) if grid > 1 else 0.0
    span = pp * (grid - 1)
    return pp, span, [(-span / 2 + i * pp, -span / 2 + j * pp) for i in range(grid) for j in range(grid)]


def _vias_on(b: B.Board, g: list[B.Pad]) -> list[tuple[float, float]]:
    """The board's vias standing on an exposed pad's pieces."""
    return [(x, y) for x, y, _d in (b.via_holes or []) for q in g if _on_pad(q, x, y)]


def thermal_plan(b: B.Board, refs: list[str], small: tuple[float | None, float | None] | None = None,
                 gap: float | None = None) -> tuple[list[tuple[tuple[int, float, float], list[str]]], list[str], list[tuple[str, str, str]]]:
    """What `pcb thermal` lays in each part's exposed pad when no flag says: the first of THERMAL_TRIES, then
    one via of the board's own smaller size (`small`: via and hole, mm, the Default class's), whose paste
    windows keep kicad.PASTE_FLOOR of the pad. The share is read off the windows the verb then cuts
    (kicad.paste_share), the vias where thermal() lays them (_thermal_box). Four 0.6 mm vias in a QFN-16's
    1.5 mm pad left it no paste, the pad's paste stayed as drawn and every via read as via-in-paste
    (Pocket Tilt's U3, 12/27): that pad takes one. Returns ([((grid, via, hole), [refs])], notes, bare):
    a pad that takes less than the first try is noted; one no try leaves its paste on gets no via and is
    named in bare ((REF.PAD, net, why)), since a via under paste is a board pcb fab refuses. A pad drawn in
    pieces, one with vias in it already and a ref thermal() refuses take the first try: thermal() says the rest."""
    from . import kicad
    gap = kicad.PASTE_GAP if gap is None else gap
    tries = list(THERMAL_TRIES)
    if small and small[0] and small[1] and float(small[0]) < tries[-1][1] - 1e-6:
        tries.append((1, float(small[0]), float(small[1])))
    how = lambda grid, via: f"{'four' if grid == 2 else 'one' if grid == 1 else grid * grid} {via:g} mm via{'s' if grid > 1 else ''}"

    def share(w: float, h: float, grid: int, via: float) -> float:
        _pp, span, spots = _thermal_box(w, h, grid, via)
        if via >= min(w, h) or (grid > 1 and span <= 1e-6):
            return 0.0                                  # the via as wide as the pad, or a box with no room to open
        return kicad.paste_share(w, h, [(u, v, via / 2 + gap) for u, v in spots])[1]

    groups: dict[tuple[int, float, float], list[str]] = {}
    notes: list[str] = []
    bare: list[tuple[str, str, str]] = []
    for ref in refs:
        c = b.component(ref)
        g = thermal_pad(c) if c is not None else []
        pick = tries[0]
        if len(g) == 1 and not no_net(b, g[0]) and not _vias_on(b, g):
            p = g[0]
            w, h = p.style.width, p.style.height or p.style.width
            got = [(t, share(w, h, t[0], t[1])) for t in tries]
            pick = next((t for t, sh in got if sh >= kicad.PASTE_FLOOR - 1e-9), None)
            name, net = f"{ref}.{p.number}", b.nets.get(p.net, "?")
            less = [f"{how(t[0], t[1])} {'leave' if i == 0 else ''} {sh:.0%}".replace("  ", " ")
                    for i, (t, sh) in enumerate(got[:tries.index(pick) if pick else len(got)])]
            if pick is None:
                why = (f"no via leaves {kicad.PASTE_FLOOR:.0%} of the {w:g} x {h:g} pad for its paste ({', '.join(less)}), and a via "
                       "under paste is one pcb fab refuses; --grid, --via and --drill lay what they are given")
                bare.append((name, net, why))
                notes.append(f"thermal: {name} ({net}): no via laid: {why}")
                continue
            if pick is not tries[0]:
                notes.append(f"{name} ({net}, {w:g} x {h:g}): {how(pick[0], pick[1])}"
                             + (", the Default class's," if pick[1] < tries[0][1] - 1e-6 else "")
                             + f" at the centre, where the paste keeps {dict(got)[pick]:.0%} of the pad; {', '.join(less)}: "
                               f"under {kicad.PASTE_FLOOR:.0%} the paste would stay as drawn, over the vias")
        groups.setdefault(pick, []).append(ref)
    return list(groups.items()), notes, bare


def _thermal_clear(b: B.Board, out: Copper, start: int, via: float, clearance: float, others: list, name: str) -> list[str]:
    """Drop each via laid since `start` that touches or comes within `clearance` of another net's pad,
    track or via (`others`, near.Item), and say so in a note. What stood in each dropped via's way. A via
    on a routed board landed on +5V's track under the buttons board's U1."""
    from . import near as N
    laid, kept, why = out.vias[start:], [], []

    def hits(me, it):
        if it.kind == "keepout":
            return N.blocks(it, "vias") and N.gap(me, it) == 0.0
        return it.net != me.net and N.gap(me, it) < clearance - 1e-6
    for x, y, net in laid:
        me = N.Item("via", "", b.nets.get(net, "?"), b.through(), [((x, y), (x, y))], via / 2)
        hit = next((it for it in others if hits(me, it)), None)
        if hit is None:
            kept.append((x, y, net))
        else:
            why.append(f"({x:.2f}, {y:.2f}) by {hit.kind} {hit.name} [{hit.net}] {hit.where}".rstrip())
    out.vias[start:] = kept
    if why and kept:
        out.notes.append(f"{name}: {len(why)} via(s) dropped, another net's copper within {clearance:g} mm: " + "; ".join(why))
    return why


def thermal(b: B.Board, refs: list[str], grid: int = 2, pitch: float | None = None, via: float = 0.6,
            clearance: float = 0.2) -> Copper:
    """Vias in each part's exposed pad (thermal_pad): a grid x grid box
    `pitch` apart on the pad's centre, turned with the pad, or one at the
    centre for grid 1. With no pitch the box is as wide as the pad holds,
    each `via` ring at the pad's edge, THERMAL_SPAN at most: the paste then
    has the pad's middle (a 2.5 mm pad keeps 64 % against 21 % at 1.2 mm). Four in a box on a DRV8876, one on
    the CH32, open vias, not filled and capped (the paid process). Open vias take no paste:
    the verb then cuts the pad's paste into windows clear of them
    (kicad.paste_windows), JLC filling and capping vias free
    only on 6-20 layer boards. A box wider than the pad is
    refused. An exposed pad drawn in pieces gets one via in each piece's
    centre, grid 1 the piece nearest the middle: a box on the group's
    centre lands in the gaps between them. An exposed pad with a via in it
    already gets none more. The pad's net is any net: the vias are that
    net's, to its pour where it has one, else copper on the far side for
    the router to land on. A via that would touch or come within
    `clearance` of another net's pad, track or via, or stands on a keepout
    that forbids vias, is dropped and the rest laid; where no spot of the box fits, the pad's centre is tried. A pour
    of another net is in no via's way: KiCad's fill stands off the via by
    the pour's clearance, on every layer. A pad no via fits in is named in
    `bare` ((REF.PAD, net, what stood in the way)) and gets none; the
    others are laid."""
    from . import near as N
    # an unnumbered surface pad is a stencil window (paste, no copper): never in a via's way
    windows = {f"{c.ref}.{p.number}" for c in b.components for p in c.pads if not p.numbered and p.side != "Both"}
    others = [it for it in N.items(b) if it.kind in ("pad", "track", "via", "keepout") and not (it.kind == "pad" and it.name in windows)]
    out = Copper()

    def held(start, name, net, spots, centre):
        # the vias kept of those laid since `start`; with none kept, the pad's centre; with none still, the pad named
        why = _thermal_clear(b, out, start, via, clearance, others, name)
        if len(out.vias) > start or not why:
            return ""
        said = f"none of the {spots} spot(s) fits, another net's copper within {clearance:g} mm: " + "; ".join(why)
        if centre is not None:
            out.vias.append(centre)
            why2 = _thermal_clear(b, out, start, via, clearance, others, name)
            if not why2:
                return f", at the pad's centre ({said})"
            said += "; nor the pad's centre: " + "; ".join(why2)
        out.bare.append((name, b.nets.get(net, "?"), said))
        out.notes.append(f"thermal: {name} ({b.nets.get(net, '?')}): no via laid: {said}")
        return None

    for ref in refs:
        start = len(out.vias)
        c = b.component(ref)
        if c is None:
            raise SystemExit(f"thermal: no part {ref!r}")
        g = thermal_pad(c)
        if not g:
            raise SystemExit(f"thermal: {ref} has no surface pad")
        if all(no_net(b, q) for q in g):
            # a pad the sheet leaves open stays bare: vias in it would join it to nothing, or to the pour
            # (the SHT40's EP, which Sensirion says not to solder)
            raise SystemExit(f"thermal: {ref}.{g[0].number} is on no net; its exposed pad stays bare, no vias")
        had = _vias_on(b, g)
        if had:
            # run again, or on a board whose vias are in: the paste is windowed around them, none added
            out.notes.append(f"{ref}.{g[0].number}: {len(had)} via(s) in it already, none laid")
            continue
        if len(g) > 1:
            mx, my = sum(p.x for p in g) / len(g), sum(p.y for p in g) / len(g)
            at = [min(g, key=lambda p: math.hypot(p.x - mx, p.y - my))] if grid == 1 else g
            for p in at:
                out.vias.append((p.x, p.y, p.net))
            if held(start, f"{ref}.{g[0].number}", g[0].net, len(at), None) is None:
                continue
            w, h = g[0].style.width, g[0].style.height or g[0].style.width
            out.notes.append(f"{ref}.{g[0].number} ({b.nets.get(g[0].net, '?')}, {len(g)} pieces of {w:g} x {h:g}): "
                             f"{len(out.vias) - start} open via(s), one per piece" + (", the middle one" if grid == 1 else ""))
            continue
        p = g[0]
        w, h = p.style.width, p.style.height or p.style.width
        pp, span, offs = _thermal_box(w, h, grid, via, pitch)
        if span >= min(w, h):
            raise SystemExit(f"thermal: a {grid}x{grid} box at {pp} mm is {span:g} mm, and {ref}.{p.number} is {w:g} x {h:g}; --pitch smaller")
        cs, sn = math.cos(p.angle), math.sin(p.angle)
        for u, v in offs:
            out.vias.append((p.x + u * cs - v * sn, p.y + u * sn + v * cs, p.net))
        at_centre = held(start, f"{ref}.{p.number}", p.net, len(offs), (p.x, p.y, p.net) if grid > 1 else None)
        if at_centre is None:
            continue
        out.notes.append(f"{ref}.{p.number} ({b.nets.get(p.net, '?')}, {w:g} x {h:g}): {len(out.vias) - start} open via(s){at_centre}")
    return out


def _stub_via(b: B.Board, cl: Claims, r: Rules, c: B.Component, p: B.Pad, nid: int, ok: set[str], vr: float, grow: float,
              lay: int) -> tuple[tuple[float, float, float] | None, list[str]]:
    """The shape every fine-pitch pin wants: a stub out the pad's tip at
    the pad's own narrow width (at least 0.2 mm; a 0.5 mm track cannot
    leave a QFN pin) to a via one clearance off. Outward first,
    then the perpendiculars, then in; five distances each. (via x, via
    y, stub width), or None and what stood in the way."""
    narrow = max(0.2, min(0.5, min(p.style.width, p.style.height or p.style.width)))
    d = _pad_half(p) + grow + vr + 0.1
    why: list[str] = []
    for ddx, ddy in _outward(c, p):
        for k in (1.0, 1.4, 1.8, 2.2, 2.6):
            vx, vy = round(p.x + ddx * d * k, 3), round(p.y + ddy * d * k, 3)
            # the grid's rings carry the clearance already: the via is measured by its own radius and a cell
            blk = (_via_free(cl, vx, vy, vr + CELL, ok) or cl.blocker(lay, p.x, p.y, vx, vy, ok)
                   or _pad_hit(b, nid, p.x, p.y, vx, vy, narrow / 2, r.clearance, lay)
                   or _pad_hit(b, nid, vx, vy, vx, vy, vr, r.clearance, 0) or _pad_hit(b, nid, vx, vy, vx, vy, vr, r.clearance, 1))
            if blk:
                if blk not in why:
                    why.append(blk)
                continue
            return (vx, vy, narrow), why
    return None, why


def exposed_parts(b: B.Board) -> list[str]:
    """The parts with an exposed pad on a net: the ones `pcb thermal` is for (pcb astar runs it on them). An
    exposed pad on no net is no thermal pad: it stays bare (the SHT40's EP: EP=U1 sent vias into it)."""
    return [c.ref for c in b.components if not c.mounting and (e := exposed_pad(c)) is not None and not no_net(b, e)]


def exposed_pad(c: B.Component) -> B.Pad | None:
    """The pad lying inside the part's body: its centre strictly inside the
    box the other pads' centres span in the part's frame (a QFN's centre
    pad), or one pad over four times the median pad's area (a SOT-223's
    tab). None for a part whose pads all sit on its edge (an LQFP), and
    for one with two or more numbered pads inside (the TPS2121's IN1, IN2
    and OUT bars between its side rows): those are pins, each its own net,
    and a via in one is a via in a 0.3 mm pad."""
    # a paste window `pcb thermal` cut is no pad: counted, the biggest one was the answer, on no net, and a
    # board stripped and routed again got no thermal vias (dock-h503's U2 U6 U7 U8, 12/15)
    smd = [p for p in c.pads if p.side != "Both" and p.copper]
    if len(smd) < 3:
        return None
    cs, sn = math.cos(-c.angle), math.sin(-c.angle)

    def local(p):
        dx, dy = p.x - c.x, p.y - c.y
        return dx * cs - dy * sn, dx * sn + dy * cs
    area = {id(p): p.style.width * (p.style.height or p.style.width) for p in smd}
    med = statistics.median(area.values())
    inside = []
    for p in smd:
        if area[id(p)] > 4 * med:
            return p
        u, v = local(p)
        rest = [local(q) for q in smd if q.number != p.number] or [local(q) for q in smd if q is not p]
        if (min(q[0] for q in rest) + 0.01 < u < max(q[0] for q in rest) - 0.01
                and min(q[1] for q in rest) + 0.01 < v < max(q[1] for q in rest) - 0.01):
            inside.append(p)
    if len({p.number for p in inside}) != 1:
        return None
    return inside[0]


EPS = 3e-4     # a gap equal to the rule passes: a 0.3 mm stub down a 0.3 mm pad at 0.5 mm pitch clears its neighbours by 0.2 exactly, +3V3's class clearance, and lost to float rounding; under KiCad's own ~0.5 um DRC tolerance: at 1e-3 the control board's HORN_2 via stood 0.1994 off a pad on a 0.2 rule and KiCad failed it


class Lanes:
    """A fanout via's way out on the other layer of a two-layer board: a
    flood fill on a 0.05 mm grid, from the via to the first cell outside
    the part's courtyard (the pads' box plus 0.5 mm, in the part's frame),
    through cells where a `width` track's centre clears every other net's
    copper on that layer by `clearance`. Each lane found is kept: no later
    via of another net may sit on it, nor its lane cross it, so the lanes
    are one set of ways out, not each its own. U11 on Micro J: vias
    under the body between their neighbours, and a bottom track under the
    pad row sealed USB_G4_DP's in."""
    CELL = 0.05

    def __init__(self, items, layer: int, centre, angle: float, box, width: float, clearance: float):
        from . import near as N
        self.N, self.layer, self.w, self.cl = N, layer, width, clearance
        self.cx, self.cy = centre
        self.cs, self.sn = math.cos(-angle), math.sin(-angle)
        u0, u1, v0, v1 = box
        self.box = (u0 - 0.5, u1 + 0.5, v0 - 0.5, v1 + 0.5)
        # the grid: the courtyard and a cell ring past it, as a board-frame box
        m = 0.5
        corners = [self.world(u, v) for u in (self.box[0] - m, self.box[1] + m) for v in (self.box[2] - m, self.box[3] + m)]
        self.x0, self.x1 = min(q[0] for q in corners), max(q[0] for q in corners)
        self.y0, self.y1 = min(q[1] for q in corners), max(q[1] for q in corners)
        self.block: dict[tuple[int, int], set[str]] = {}
        self.lane: dict[tuple[int, int], str] = {}
        for it in items:
            if layer in it.layers and it.kind in ("pad", "track", "via", "keepout", "edge") and self.N.blocks(it, "tracks"):
                self.add(it)

    def local(self, x, y):
        dx, dy = x - self.cx, y - self.cy
        return dx * self.cs - dy * self.sn, dx * self.sn + dy * self.cs

    def world(self, u, v):
        return self.cx + u * self.cs + v * self.sn, self.cy - u * self.sn + v * self.cs

    def cell(self, x, y):
        return round(x / self.CELL), round(y / self.CELL)

    def inside(self, i, j):
        u, v = self.local(i * self.CELL, j * self.CELL)
        u0, u1, v0, v1 = self.box
        return u0 <= u <= u1 and v0 <= v <= v1

    def add(self, it) -> None:
        """Every grid cell a track centre may not take for want of clearance to this item."""
        N = self.N
        pts = [q for s in it.segs for q in s]
        grow = it.r + self.cl + self.w / 2
        x0, x1 = max(self.x0, min(q[0] for q in pts) - grow), min(self.x1, max(q[0] for q in pts) + grow)
        y0, y1 = max(self.y0, min(q[1] for q in pts) - grow), min(self.y1, max(q[1] for q in pts) + grow)
        if x0 > x1 or y0 > y1:
            return
        net = "*" if it.kind in ("keepout", "edge") else it.net
        (i0, j0), (i1, j1) = self.cell(x0, y0), self.cell(x1, y1)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                x, y = i * self.CELL, j * self.CELL
                g = N.gap(N.Item("p", "", "", (self.layer,), [((x, y), (x, y))], self.w / 2), it)
                if (it.kind == "keepout" and g == 0.0) or (it.kind != "keepout" and g < self.cl - EPS):
                    self.block.setdefault((i, j), set()).add(net)

    def free(self, c, net) -> bool:
        b = self.block.get(c)
        return not b or b <= {net}

    def find(self, x, y, net):
        """The cells of a way out from (x, y) for `net`, or None."""
        from collections import deque
        s = self.cell(x, y)
        if not self.inside(*s):
            return [s]
        prev = {s: None}
        q = deque([s])
        while q:
            c = q.popleft()
            if not self.inside(*c):
                path = []
                while c is not None:
                    path.append(c)
                    c = prev[c]
                return path[::-1]
            for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (c[0] + d[0], c[1] + d[1])
                if n in prev or not self.free(n, net):
                    continue
                prev[n] = c
                q.append(n)
        return None

    def via_ok(self, x, y, r, net) -> bool:
        """A via of `net` here leaves every kept lane of another net its clearance."""
        R = r + self.cl + self.w / 2
        k = int(R / self.CELL) + 1
        ci, cj = self.cell(x, y)
        for i in range(ci - k, ci + k + 1):
            for j in range(cj - k, cj + k + 1):
                o = self.lane.get((i, j))
                if o is not None and o != net and math.hypot(i * self.CELL - x, j * self.CELL - y) < R - EPS:
                    return False
        return True

    def keep(self, path, net) -> None:
        """The lane, reserved: its centre cells, and every cell within a track and a clearance of them closed to other nets."""
        k = int((self.w + self.cl) / self.CELL) + 1
        for (ci, cj) in path:
            self.lane[(ci, cj)] = net
            for i in range(ci - k, ci + k + 1):
                for j in range(cj - k, cj + k + 1):
                    if math.hypot(i - ci, j - cj) * self.CELL < self.w + self.cl - EPS:
                        self.block.setdefault((i, j), set()).add(net)


def fanout(b: B.Board, r: Rules, ref: str, **kw) -> Copper:
    """_fanout below, run until it boxes no pin in: each pass keeps the ways
    out of every live pin an earlier pass left with no via and no way out,
    so the pins that took the cage's vias go elsewhere or route on the top.
    A part no pass cages comes out as one pass would have it."""
    protect: set[str] = set()
    while True:
        cu = _fanout(b, r, ref, protect=frozenset(protect), **kw)
        if not cu.caged or cu.caged <= protect:
            return cu
        protect |= cu.caged


def _fanout(b: B.Board, r: Rules, ref: str, via: float = 0.45, drill: float = 0.2, nets: set[str] = frozenset(),
           reach: float = 2.5, classes: dict[str, float] | None = None, hole_gap: float = 0.25, served: float = 1.0,
           nc: bool = False, skip: set[str] = frozenset(), lanes: bool | None = None, edge: float = 0.0,
           sliver: float = 0.127, tapped: set[str] = frozenset(), last: set[str] = frozenset(),
           near_pads: set[str] = frozenset(), protect: frozenset = frozenset()) -> Copper:
    """A stub and a via for every surface pad of `ref` whose net reaches
    another part and is in `nets` (all when empty), at the board's own
    clearances, no 5 mil rule. The verb picks the nets: on
    four layers every one, ground and planes too; on two only what must
    change layer, power and plane nets, ground left to `pcb via`
    and signals routing on top (Micro J).

    The stub is the pad's own width, at most 0.3 mm, and leaves the pad's
    centre along the pad's own axis, never slanted: outward past its tip,
    or inward under the body when the part has no exposed pad
    (exposed_pad). Straight spots first, from 0.15 mm + via/2 off the
    pad's end, 0.1 mm a step, out to `reach`; at each distance one
    direction then the other, outward first on every other pad of a row
    and inward first on its neighbours, so neighbours stagger. Then one
    jog: the first leg runs along the axis until its edge clears the pad's
    end by the clearance, then a 90 or 45 degree leg of up to 1 mm; the
    shortest such stub that fits.

    A spot is taken when the via clears other nets' copper and the edge by
    the larger of the board clearance and each net's class clearance
    (`classes`, net name to mm), keeps 0.15 mm off its own net's pads and
    `hole_gap` hole to hole off every via and through hole, each leg of the
    stub is clear by the same clearance, and an inward via has its centre inside the
    box the part's pads span (the body, as the pads draw it). Each via and
    stub laid is an obstacle for the next pin.

    A spot within `via` + `sliver` mm of a same-net via (Board Setup's
    minimum connection or the pours' minimum width, whichever is more) is
    never a new via: the pad's stub runs to that via instead when it stands
    on the pad's own axis, the stub is clear and, on ground, no longer than
    house.STUB off the pad; otherwise the next spot is tried. Two ground vias 0.45 mm
    apart under a client board's U1 passed the hole-to-hole rule
    and left KiCad a 0.09 mm neck on In2, where no pour fills between them.

    Left alone: a pad a same-net track already touches, and a pad with a
    same-net via within `served` mm of its centre. Skipped unless `nc`: a
    pad on no net or on KiCad's `unconnected-(...)`; no-net pads all share
    net 0, so they counted as a net that goes somewhere (MCP23017).
    `skip`: nets left for another step (a differential pair, routed first).
    `tapped`: pads (REF.NUMBER) a circuit file's `tap` line gives one run
    from another pad and nothing else; `pcb wire --near` lays it.
    `near_pads`: pads a circuit file's `near` line names, ground's excepted:
    `pcb wire --near` joins them on the top, so they take no via.
    No via or stub is laid across another live pin's way out: the straight
    run of track width, at the clearance, from its pad out past `reach`,
    kept for every pin of a net that leaves the part until that pin has its
    own copper. A fanout that boxes a pin in has failed (the
    control board's U1 took a via on every other pin of its 0.5 mm rows and caged the
    pins between; at 0.5 mm pitch the pins escape side by side on the top).
    `last`: nets fanned after every other pin, ground and the planes: a pour
    reaches their pads, a signal pin has only its via. Fanned in pin order,
    the control board's U1.24 (GND) and U1.26 took 0.6 vias 0.9 mm apart and caged
    U1.25 (HORN_2) between them for any track.

    On two layers (`lanes`, the default there) every via must have a way
    out on the other layer (Lanes): a spot whose via has none is passed
    over for the next, so an inward via that would be walled in moves out
    past the tip, and a pin with no spot that has a lane is left to route on
    top; its line says so. After the last pin every via's lane is checked
    again with all the vias down, and one that lost it comes off.

    The first note is the summary, the second the exposed-pad finding, the
    NC count when there is one, then one per pin."""
    from . import near as N
    classes = classes or {}
    c = b.component(ref)
    if c is None:
        raise SystemExit(f"no component {ref!r}")
    items = N.items(b)
    cu = b.through()
    vr = via / 2
    lay = 1 if c.side == "Bottom" else 0
    out = Copper()
    count: dict[int, int] = {}          # each net's pads on other parts: a net that never leaves `ref` gets no via
    for cc in b.components:             # (the control board's ANT_IN, U1.6 to U1.7: one straight run, laid by pcb wire)
        if cc is c:
            continue
        for pp in cc.pads:
            count[pp.net] = count.get(pp.net, 0) + 1
    holes = [(x, y, d) for x, y, d in (b.via_holes or [])]
    holes += [(p.x, p.y, p.style.hole) for cc in b.components for p in cc.pads if p.side == "Both" and p.style.hole]
    ep = exposed_pad(c)
    # the part's frame: the box its pads span (an inward via stays inside it), and each pad's rank along its row
    cs, sn = math.cos(-c.angle), math.sin(-c.angle)

    def local(x, y):
        dx, dy = x - c.x, y - c.y
        return dx * cs - dy * sn, dx * sn + dy * cs
    corners = [local(x, y) for p in c.pads for x, y in N._pad_outline(p)]
    ux0, ux1 = min(q[0] for q in corners), max(q[0] for q in corners)
    uy0, uy1 = min(q[1] for q in corners), max(q[1] for q in corners)

    def under_body(x, y):
        u, v = local(x, y)
        return ux0 <= u <= ux1 and uy0 <= v <= uy1         # the centre: a TSSOP's body runs past its end pins, its pads' box does not
    if lanes is None:
        lanes = len(cu) == 2
    other = next((l for l in cu if l != lay), None)
    lane = Lanes(items, other, (c.x, c.y), c.angle, (ux0, ux1, uy0, uy1), r.width, r.clearance) if lanes and other is not None else None
    walled: list[str] = []
    moved: list[str] = []
    stubs_of: dict[tuple[float, float], list] = {}       # a via's stub segments, for the validity check to take off
    rows: dict[tuple, list] = {}
    for p in c.pads:
        if p is ep or p.side == "Both":
            continue
        ax, ay, _e = _pad_axes(c, p)[0]
        rows.setdefault((round(ax, 3), round(ay, 3)), []).append(p)
    rank: dict[int, int] = {}
    for (ax, ay), ps in rows.items():
        for i, p in enumerate(sorted(ps, key=lambda q: -ay * q.x + ax * q.y)):
            rank[id(p)] = i

    def cl_of(net: str) -> float:
        return max(r.clearance, classes.get(net, 0.0))
    laid = n_out = n_in = n_jog = left = joined = 0
    total = skipped = 0
    no_room: list[str] = []
    lines: list[str] = []
    ways: dict[str, tuple] = {}         # each live pin's way out on its own layer, while it has no copper
    topside: list[tuple[str, str]] = []  # pins with no via spot whose way out is kept
    caged: set[str] = set()              # live pins left with neither: the next pass keeps their ways out
    for q in c.pads:
        qn = b.nets.get(q.net, "")
        if q is ep or q.side == "Both" or q.net <= 0 or not qn or qn.startswith("unconnected-") or qn in last or not count.get(q.net):
            continue
        qo = f"{c.ref}.{q.number}"
        if qo not in protect:
            continue
        qpad = next((it for it in items if it.kind == "pad" and it.name == qo), None)
        if qpad is not None and any(it.kind == "track" and it.net == qn and N.gap(it, qpad) == 0.0 for it in items):
            continue
        qx, qy, qe = _pad_axes(c, q)[0]
        far = qe + reach + via
        ways[qo] = (N.Item("run", f"{qo}'s way out", qn, (lay,), [((q.x, q.y), (q.x + qx * far, q.y + qy * far))], r.width / 2), qn)
    for p in sorted(c.pads, key=lambda q: b.nets.get(q.net, "") in last):
        name = b.nets.get(p.net, "")
        owner = f"{c.ref}.{p.number}"
        if p.side == "Both":
            continue
        if not nc and (p.net <= 0 or not name or name.startswith("unconnected-")):
            skipped += 1
            continue
        if p.net < 0 or (nets and name not in nets) or name in skip:
            continue
        if not count.get(p.net) and name not in nets:     # named with --net, a net with one pad is fanned: a donor's pin a later board wires (a backbone's mux channels, 11/14)
            lines.append(f"{owner} ({name}): the net joins only {ref}'s own pads; left for pcb wire")
            continue
        total += 1
        if owner in tapped:
            lines.append(f"{owner} ({name}): tapped, its only copper is its tap run (pcb wire --near); left")
            left += 1
            continue
        if owner in near_pads:
            lines.append(f"{owner} ({name}): a near line's pad, joined on the top by pcb wire --near; left")
            left += 1
            continue
        pad = next(it for it in items if it.kind == "pad" and it.name == owner)
        if any(it.kind == "track" and it.net == name and N.gap(it, pad) == 0.0 for it in items):
            lines.append(f"{owner} ({name}): a track already leaves it; left")
            left += 1
            continue
        if any(it.kind == "via" and it.net == name and math.hypot(it.segs[0][0][0] - p.x, it.segs[0][0][1] - p.y) <= served for it in items):
            lines.append(f"{owner} ({name}): a {name} via within {served:g} mm; left")
            left += 1
            continue
        cn = cl_of(name)
        w = min(0.3, p.style.width, p.style.height or p.style.width)
        ux, uy, ext = _pad_axes(c, p)[0]
        box = N.Item("p", "", "", cu, [((p.x, p.y), (p.x, p.y))], ext + reach + via + 1.0)
        near = [it for it in items if it.kind in ("keepout", "edge") or N.gap(box, it) == 0.0]
        classed = [it for it in near if it.kind in ("pad", "track", "via") and it.net != name and classes.get(it.net, 0.0) > cn]
        dirs = [(1.0, "out"), (-1.0, "in")]
        if ep is not None:
            dirs = dirs[:1]
        elif p is not ep and rank.get(id(p), 0) % 2:
            dirs.reverse()
        why: list[str] = []
        pad_pt = N.Item("point", "", "", (lay,), [((p.x, p.y), (p.x, p.y))])

        def blocked(x, y, path, word):
            """What stands in the way of a via at (x, y) fed by `path` (points from the pad's centre); [] when nothing."""
            if word == "in" and not under_body(x, y):
                return [(0.0, N.Item("edge", "the body's edge", "", cu, [((x, y), (x, y))]))]
            v = N.Item("via", name, name, cu, [((x, y), (x, y))], vr)
            ok, blk = N.via_fit(N.Item("point", "", "", cu, [((x, y), (x, y))]), near, via, cn - EPS, name)
            if ok:
                blk = [(g, it) for it in classed if (g := N.gap(v, it)) < classes[it.net] - EPS]
            if not blk:
                blk = [(g, it) for it in near if it.kind == "pad" and it.net == name and (g := N.gap(v, it)) < 0.15 - EPS]
            if not blk:
                hh = next(((hx, hy) for hx, hy, hd in holes if math.hypot(x - hx, y - hy) - drill / 2 - hd / 2 < hole_gap - EPS), None)
                if hh:
                    blk = [(0.0, N.Item("via", f"a hole at ({hh[0]:g}, {hh[1]:g})", "", cu, [(hh, hh)]))]
            for (ax_, ay_), (bx_, by_) in zip(path, path[1:]):
                if blk:
                    break
                a_ = pad_pt if (ax_, ay_) == (p.x, p.y) else N.Item("point", "", "", (lay,), [((ax_, ay_), (ax_, ay_))])
                b_ = N.Item("point", "", "", (lay,), [((bx_, by_), (bx_, by_))])
                blk = [(g, it) for _t, g, it in N.along(a_, b_, near, w, cn - EPS, (lay,), name)[0]]
                if not blk:
                    run = N.Item("run", "", name, (lay,), [((ax_, ay_), (bx_, by_))], w / 2)
                    blk = [(g, it) for it in classed if lay in it.layers and (g := N.gap(run, it)) < classes[it.net] - EPS]
            if not blk and edge > cn:
                # Board Setup's copper-to-edge where it is wider than the clearance: U1's fanout on the
                # headlight stood vias and stubs 0.21 mm off the edge against 0.3
                blk = [(g, it) for it in near if it.kind == "edge" and (g := N.gap(v, it)) < edge - EPS]
                for (ax_, ay_), (bx_, by_) in zip(path, path[1:]):
                    if blk:
                        break
                    run = N.Item("run", "", name, (lay,), [((ax_, ay_), (bx_, by_))], w / 2)
                    blk = [(g, it) for it in near if it.kind == "edge" and (g := N.gap(run, it)) < edge - EPS]
            for o, (wy, wn) in ways.items():
                if blk:
                    break
                if o == owner:
                    continue
                need = max(cn, cl_of(wn)) - EPS
                if (g := N.gap(v, wy)) < need:
                    blk = [(g, wy)]
                    break
                for (ax_, ay_), (bx_, by_) in zip(path, path[1:]):
                    run = N.Item("run", "", name, (lay,), [((ax_, ay_), (bx_, by_))], w / 2)
                    if (g := N.gap(run, wy)) < need:
                        blk = [(g, wy)]
                        break
            for _g, it in blk[:2]:
                tag = it.name if it.kind in ("pad", "edge", "run") else f"{it.kind} {it.name}"
                if tag not in why:
                    why.append(tag)
            return blk

        # straight: rows of spots along the pad's axis, one direction then the other at each distance
        cands = []
        steps = int(round((reach - 0.15 - vr) / 0.1)) + 1
        for k in range(max(steps, 1)):
            off = 0.15 + vr + 0.1 * k
            for sgn, word in dirs:
                d = ext + off
                cands.append((round(p.x + sgn * ux * d, 4), round(p.y + sgn * uy * d, 4), word, off, None))
        # then one jog: a first leg along the axis until its edge clears the pad's end by the
        # clearance (past the neighbours' ends), then a 90 or 45 degree leg; shortest stub first
        jogs = []
        px_, py_ = -uy, ux
        for sgn, word in dirs:
            for i in range(int(round(reach / 0.1)) + 1):
                l1 = cn + w / 2 + 0.1 * i
                if l1 > reach:
                    break
                ex, ey = p.x + sgn * ux * (ext + l1), p.y + sgn * uy * (ext + l1)
                for side in (1.0, -1.0):
                    for ang, (jx, jy) in ((90, (side * px_, side * py_)),
                                          (45, ((sgn * ux + side * px_) / math.sqrt(2), (sgn * uy + side * py_) / math.sqrt(2)))):
                        for j in range(1, 11):
                            L = 0.1 * j
                            x, y = round(ex + jx * L, 4), round(ey + jy * L, 4)
                            jogs.append((l1 + L, (x, y, word, None, (round(ex, 4), round(ey, 4), ang))))
        jogs.sort(key=lambda t: t[0])
        hit = None
        shut = None                                       # the first spot that fit but had no lane out
        from .house import STUB
        from .tuck import is_ground
        pitch = via + sliver
        mates = [it for it in near if it.kind == "via" and it.net == name]
        tried: set = set()
        for x, y, word, off, bend in cands + [j for _L, j in jogs]:
            path = [(p.x, p.y)] + ([bend[:2]] if bend else []) + [(x, y)]
            mate = next((m for m in mates if math.hypot(m.segs[0][0][0] - x, m.segs[0][0][1] - y) < pitch - EPS), None)
            if mate is not None:
                # a new via here would leave a sliver against this one: share it, by a straight stub, or move on
                mx, my = mate.segs[0][0]
                # on the pad's own axis only: a stub is never slanted
                # and a ground stub no longer than house.STUB off the pad (pcb drc counts a longer one as traced ground)
                if ((mx, my) not in tried and abs(-uy * (mx - p.x) + ux * (my - p.y)) < 0.01
                        and not (is_ground(name) and N.gap(pad, mate) > STUB + EPS)):
                    tried.add((mx, my))
                    to = N.Item("point", "", "", (lay,), [((mx, my), (mx, my))])
                    if not N.along(pad_pt, to, near, w, cn - EPS, (lay,), name)[0]:
                        hit = (mx, my, "join", None, None)
                        break
                continue
            if not blocked(x, y, path, word):
                if lane is not None:
                    way = lane.find(x, y, name) if lane.via_ok(x, y, vr, name) else None
                    if way is None:
                        shut = shut or word
                        continue
                    lane.keep(way, name)
                hit = (x, y, word, off, bend)
                break
        if hit is None:
            if shut:
                lines.append(f"{owner} ({name}): no spot with a lane out on the other layer; left to route on its own")
                walled.append(f"{name} ({owner})")
                continue
            if owner in ways:
                # no via spot; its way out on the top stays open (checked again with every via down)
                lines.append(f"{owner} ({name}): no via spot within {reach:g} mm ({', '.join(why[:4]) or 'nothing named'}); routes out on the top")
                topside.append((owner, name))
                continue
            lines.append(f"{owner} ({name}): no room within {reach:g} mm; in the way: {', '.join(why[:4]) or 'nothing named'}")
            no_room.append(f"{name} ({owner})")
            if name not in last and lane is None:
                caged.add(owner)
            continue
        if shut:
            moved.append(owner)
        x, y, word, off, bend = hit
        ways.pop(owner, None)
        if word == "join":
            out.segments.append((p.x, p.y, x, y, lay, w, p.net))
            items.append(N.Item("track", name, name, (lay,), [((p.x, p.y), (x, y))], w / 2))
            joined += 1
            lines.append(f"{owner} ({name}): its spot stood within {pitch:g} mm of a {name} via; stub {U.mil(w)} wide to that via "
                         f"at ({x:g}, {y:g}), no via of its own")
            continue
        path = [(p.x, p.y)] + ([bend[:2]] if bend else []) + [(x, y)]
        for (ax_, ay_), (bx_, by_) in zip(path, path[1:]):
            out.segments.append((ax_, ay_, bx_, by_, lay, w, p.net))
            stubs_of.setdefault((x, y), []).append(out.segments[-1])
            items.append(N.Item("track", name, name, (lay,), [((ax_, ay_), (bx_, by_))], w / 2))
        out.vias.append((x, y, p.net))
        items.append(N.Item("via", name, name, cu, [((x, y), (x, y))], vr))
        if lane is not None:
            lane.add(items[-1])
        holes.append((x, y, drill))
        laid += 1
        if word == "out":
            n_out += 1
        else:
            n_in += 1
        if bend:
            n_jog += 1
            lines.append(f"{owner} ({name}): {word} and a {bend[2]} degree jog, stub {U.mil(w)} wide to a via at ({x:g}, {y:g})")
        else:
            where = "past the tip" if word == "out" else "in from the inner end, under the body"
            lines.append(f"{owner} ({name}): {word}, straight stub {U.mil(w)} wide to a via at ({x:g}, {y:g}), {off:.2f} mm {where}")
    off: list[str] = []
    if lane is not None:
        # the validity check: every via's way out again, with every via down
        for x, y, nid in list(out.vias):
            nm = b.nets.get(nid, "")
            if lane.find(x, y, nm) is None:
                off.append(f"{nm} at ({x:g}, {y:g})")
                out.vias.remove((x, y, nid))
                gone = stubs_of.get((x, y), [])
                out.segments = [s for s in out.segments if s not in gone]
                laid -= 1
                lines.append(f"{nm} via at ({x:g}, {y:g}): its lane was lost to a later via; came off, the pin routes on its own")
    on_top = []
    for o, nm in topside:
        wy, wn = ways[o]
        hit = [it for it in items if it.kind in ("pad", "track", "via", "keepout", "edge") and it.net != wn
               and it.name != o and N.gap(wy, it) < (max(cl_of(wn), cl_of(it.net)) if it.kind in ("pad", "track", "via") else 0.0) - EPS]
        if hit:
            no_room.append(f"{nm} ({o})")
            lines.append(f"{o} ({nm}): its way out is shut by {', '.join(it.name for it in hit[:3])}")
        else:
            on_top.append(f"{nm} ({o})")
    head = f"{ref}: {laid} of {total} fanned, {n_out} out, {n_in} in, {n_jog} with a jog"
    if on_top:
        head += f"; on the top, way out kept: {' '.join(on_top)}"
    if joined:
        head += f"; {joined} stubbed to a same-net via within {via + sliver:g} mm, no via of their own"
    if left:
        head += f"; left: {left} tracked or on a via"
    if no_room:
        head += f"; no room: {' '.join(no_room)}"
    if lane is not None:
        side = "B.Cu" if other == 1 else "F.Cu"
        head += f"; every via has a lane out of the courtyard on {side}"
        if moved:
            head += f"; moved for a lane: {' '.join(moved)}"
        if walled:
            head += f"; no spot with a lane, left to the router: {' '.join(walled)}"
        if off:
            head += f"; came off, lane lost: {' '.join(off)}"
    out.notes.append(head)
    out.notes.append(f"{ref}: exposed pad {ref}.{ep.number}, outward only" if ep is not None
                     else f"{ref}: no exposed pad (every pad on the body's edge), vias under the body " + ("where a lane leads out" if lane else "allowed"))
    if skipped:
        out.notes.append(f"{ref}: {skipped} NC pad(s) skipped, no net or unconnected-(...); --nc fans them too")
    if protect:
        out.notes.append(f"{ref}: ways out kept for {' '.join(sorted(protect, key=lambda o: int(o.split('.')[1]) if o.split('.')[1].isdigit() else 0))}, "
                         "pins an earlier pass boxed in")
    out.notes += lines
    out.caged = caged
    return out


def _link(b: B.Board, cl: Claims, nid: int, c: B.Component, p: B.Pad, dropped, lay: int, width: float, r: Rules, mine: str, y: float,
          reach: float = 10.0) -> tuple[str, list[tuple[float, float]]] | None:
    """A same-net pad already on the bus, by a drop or by a link of its
    own, nearer than the bus row is, joined by one track on this layer:
    straight, or one bend either way. The nearest that works, as (its
    name, the path). A link may chain: C7 to C6 to the chip's pin is
    the rail a hand would lay."""
    owner = f"{c.ref}.{p.number}"
    cands = sorted(((abs(q.x - p.x) + abs(q.y - p.y), d, q) for d, q in dropped
                    if q.side == "Both" or (1 if q.side == "Bottom" else 0) == lay), key=lambda t: t[0])
    for dist, d, q in cands:
        if dist > reach or dist >= abs(p.y - y):
            return None                                  # sorted by length: the rest are longer than the drop would be
        ok = {owner, f"{d.ref}.{q.number}", mine}
        if abs(p.x - q.x) < 0.05 or abs(p.y - q.y) < 0.05:
            paths = [[(p.x, p.y), (q.x, q.y)]]
            # in a row with another pad between (C6.2 sits between C6.1 and C7.1):
            # off the row, along it, back; the shorter U first
            along_x = abs(p.y - q.y) < 0.05
            for off in (1.0, 1.5, 2.0, 2.5, 3.0):
                for sign in (1.0, -1.0):
                    if along_x:
                        paths.append([(p.x, p.y), (p.x, p.y + sign * off), (q.x, q.y + sign * off), (q.x, q.y)])
                    else:
                        paths.append([(p.x, p.y), (p.x + sign * off, p.y), (q.x + sign * off, q.y), (q.x, q.y)])
        else:
            paths = [[(p.x, p.y), (q.x, p.y), (q.x, q.y)], [(p.x, p.y), (p.x, q.y), (q.x, q.y)]]
        for path in paths:
            L = sum(abs(bx - ax) + abs(by - ay) for (ax, ay), (bx, by) in zip(path, path[1:]))
            if L > reach or L >= abs(p.y - y):
                continue
            if all(cl.blocker(lay, ax, ay, bx, by, ok) is None and _pad_hit(b, nid, ax, ay, bx, by, width / 2, r.clearance, lay) is None
                   for (ax, ay), (bx, by) in zip(path, path[1:])):
                return f"{d.ref}.{q.number}", path
    return None


def _where(lay: int) -> str:
    """A copper index said as the notes say it: the bottom, the top, In1.Cu."""
    return "the bottom" if lay == 1 else "the top" if lay == 0 else f"In{lay - 1}.Cu"


def _fork(cl: Claims) -> Claims:
    """The grid as it is, to claim on without touching the original."""
    import copy
    c2 = copy.copy(cl)
    c2.cells = {lay: cells.copy() for lay, cells in cl.cells.items()}   # the inner layers too: a band on In1.Cu
    return c2


def bus(b: B.Board, r: Rules, net: str, y: float | None = None, width: float = 0.5, via: float = 0.8, drill: float = 0.4,
        pins: set[str] | None = None, xspan: tuple[float, float] | None = None,
        joins: list[tuple[float, float]] | None = None, layer: int = 1) -> Copper:
    """One horizontal track on the bottom (or on `layer`, a Board copper
    index: 0 top, 1 bottom, 2 In1.Cu and on; faders A: a +5V band on
    the bottom split the ground pour there, and the band was drawn by hand
    on the top), a vertical drop from every
    pad on the top layer to a via on it; a through pad drops on the
    bottom with no via; a pad whose top drop is blocked gets a via
    beside it and drops on the bottom; the rest are named. The row is
    `y` when given; else every whole millimetre of the board's span is
    tried and the row reaching the most pads is laid (the median row
    crossed a jack hole on its first try). Every row's copper, as
    laid, is measured against the board's other nets (pads, holes,
    tracks, vias) at its width plus clearance; a row that comes near one
    is out, and with none left the three rows nearest the pads are named
    with what each crosses, at X,Y. A given `y` is one straight run: never
    laid around copper, refused naming its blocker.

    On a routed board: `pins` (REF or REF.PIN) and `xspan` (x0, x1) take
    only those pads, and each of `joins` (a point on this net's copper,
    a via or a track end, board frame) gets a straight bottom drop from
    the bus, so the bus joins the net where it already runs. The net's
    own tracks never block its bus (the display board's +5V across the
    touch keys: a row of LED caps fed by one bus, not a weave)."""
    cl = Claims(b, r)
    nid = _net_id(b, net)
    mine = f"{net}.bus"
    for lay, cells in cl.cells.items():                  # this net's own tracks are the bus's to touch
        for k, o in cells.items():
            if o == "trace" and cl.tnet[lay].get(k) == nid:
                cells[k] = mine
    pads = [(c, p) for c in b.components for p in c.pads if p.net == nid]
    if pins:
        pads = [(c, p) for c, p in pads if c.ref in pins or f"{c.ref}.{p.number}" in pins]
    if xspan:
        pads = [(c, p) for c, p in pads if min(xspan) <= p.x <= max(xspan)]
    joins = list(joins or [])
    if not pads and not joins:
        raise SystemExit(f"no pad on {net}" + (" among --pins/--x" if pins or xspan else ""))
    if y is not None:
        out, reached, blk = _bus_at(b, r, _fork(cl), nid, net, pads, y, width, via, joins, layer)
        if out is None:
            raise SystemExit(f"{net}: the bus at y={y:g} on {_where(layer)} crosses {blk}; a straight run only, never laid "
                             f"around copper: pick another --y, or leave --y off and every row is tried")
        return out
    ys = [oy for _x, oy, _a in b.outline]
    if not ys:
        raise SystemExit(f"{net}: no outline to scan rows across; give --y")
    lo, hi = math.ceil(min(ys) + 1.0), math.floor(max(ys) - 1.0)
    median = statistics.median([p.y for _c, p in pads] + [jy for _jx, jy in joins])
    runs: list[tuple[int, int, str]] = []                # y from, y to, the score as text: runs of equal score for the report
    blocked: dict[int, str] = {}                         # row: what it crosses, for the refusal
    best = None
    for yc in range(lo, hi + 1):
        out, reached, blk = _bus_at(b, r, _fork(cl), nid, net, pads, float(yc), width, via, joins, layer)
        if out is None:
            text = "blocked"
            blocked[yc] = blk
        else:
            text = f"{reached}/{len(pads) + len(joins)}"
            copper = sum(math.hypot(bx - ax, by - ay) for ax, ay, bx, by, _l, _w, _n in out.segments)
            key = (reached, -copper, -abs(yc - median))     # most pads, then the least copper, then nearest the pads' median row
            if best is None or key > best[0]:
                best = (key, yc, out)
        if runs and runs[-1][2] == text and runs[-1][1] == yc - 1:
            runs[-1] = (runs[-1][0], yc, text)
        else:
            runs.append((yc, yc, text))
    if best is None:
        near = sorted(blocked, key=lambda yc: (abs(yc - median), yc))[:3]
        raise SystemExit(f"{net}: every row from y={lo} to {hi} crosses another net's copper on {_where(layer)}; "
                         f"nearest the pads (median y={median:.1f}): "
                         + "; ".join(f"y={yc}: {blocked[yc]}" for yc in near))
    _key, yc, out = best
    scan = ", ".join((f"{a}" if a == b_ else f"{a}..{b_}") + f" {t}" for a, b_, t in runs)
    out.notes.insert(1, f"{net}: rows scanned at 1 mm, y={lo} to {hi}: {scan}; laid at y={yc}")
    return out


def ipc2221_width(amps: float, oz: float = 1.0, inner: bool = False, rise: float = 10.0) -> float:
    """The track width, mm, that carries `amps` at a `rise` degree C rise by
    IPC-2221's chart fit: I = k dT^0.44 A^0.725, A in square mil, k 0.048 on
    an outer layer and 0.024 inside; 1 oz copper 1.378 mil thick."""
    k = 0.024 if inner else 0.048
    area = (amps / (k * rise ** 0.44)) ** (1 / 0.725)
    return area / (1.378 * oz) * 0.0254


def copper_oz(board, layer: str) -> float:
    """The copper weight of `layer` from the board's stackup, oz (0.035 mm a
    ounce); 1 oz when the board has no stackup (KiCad's default)."""
    import re
    from pathlib import Path
    text = Path(board).read_text(encoding="utf-8", errors="replace")
    m = re.search(r'\(layer "' + re.escape(layer) + r'"\s*\(type "copper"\)\s*\(thickness ([\d.]+)\)', text)
    return float(m.group(1)) / 0.035 if m else 1.0


def _zone_layers(lays: list[str], layer: str) -> bool:
    return layer in lays or "*.Cu" in lays or (layer in ("F.Cu", "B.Cu") and "F&B.Cu" in lays)


def _pip(poly, xs, ys):
    """Even-odd inside for many points against one polygon (numpy)."""
    import numpy as np
    px = np.array([p[0] for p in poly]); py = np.array([p[1] for p in poly])
    qx, qy = np.roll(px, -1), np.roll(py, -1)
    inside = np.zeros(len(xs), dtype=bool)
    for x, y, i in zip(xs, ys, range(len(xs))):
        cross = (py > y) != (qy > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            xi = px + (y - py) * (qx - px) / (qy - py)
        inside[i] = bool(np.count_nonzero(cross & (x < xi)) % 2)
    return inside


def _area(poly) -> float:
    return abs(sum(ax * by - bx * ay for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]))) / 2


def pour_cuts(before, after, layer: str, net: str) -> tuple[list[str], str | None]:
    """What the bus on `after` does to every other net's pour on `layer`,
    against `before`: each pour piece it splits, named by the piece it cuts
    off (area, box, the pads it holds), and each pad that touched its pour
    and touches none now. Both boards are filled by KiCad on copies with
    islands kept, so a piece the band cuts off shows instead of vanishing.
    (findings, why it was not checked or None). Faders A: the +5V
    band on the bottom split the ground pour there."""
    import re
    import shutil
    import tempfile
    from pathlib import Path
    from . import fill, kicad
    before, after = Path(before), Path(after)
    others = sorted({n for n, lays, _p, _pri in kicad.zone_polys(after) if n != net and n and _zone_layers(lays, layer)})
    if not others:
        return [], None
    with tempfile.TemporaryDirectory(prefix="pcb-bus-pours-") as tmp:
        filled = {}
        for src, name in ((before, "before"), (after, "after")):
            dst = Path(tmp) / f"{name}.kicad_pcb"
            text = src.read_text(encoding="utf-8")
            text = re.sub(r"\(island_removal_mode \d\)", "(island_removal_mode 1)", text)
            text = re.sub(r"\(fill yes(?![^()]*\(island_removal_mode)", "(fill yes (island_removal_mode 1)", text) \
                if "(island_removal_mode" not in text else text
            dst.write_text(text, encoding="utf-8")
            # the board's rules with it: the pour's clearance is the class's
            for suf in (".kicad_pro", ".kicad_dru"):
                for own in (src.with_suffix(suf), before.with_suffix(suf)):     # an -o output has none of its own yet
                    if own.exists():
                        shutil.copy(own, dst.with_suffix(suf))
                        break
            out = Path(tmp) / f"{name}.filled.kicad_pcb"
            why = fill.refill(dst, out)
            if why:
                return [], why
            filled[name] = fill.fills(out)
    b = kicad.load(after)
    li = {"F.Cu": 0, "B.Cu": 1}.get(layer, int(layer[2:-3]) + 1 if layer.startswith("In") else -1)
    findings: list[str] = []
    for n in others:
        nid = next((k for k, v in b.nets.items() if v == n), None)
        pb = [p for p in filled["before"].get((n, layer), []) if _area(p) >= fill.CRUMB]
        pa = [p for p in filled["after"].get((n, layer), []) if _area(p) >= fill.CRUMB]
        # each piece after under the piece before that holds most of its corners
        parent: list[int | None] = []
        for p in pa:
            step = max(1, len(p) // 24)
            xs, ys = [q[0] for q in p[::step]], [q[1] for q in p[::step]]
            hits = [int(_pip(q, xs, ys).sum()) if _bbox_hit(q, p) else 0 for q in pb]
            parent.append(max(range(len(pb)), key=lambda k: hits[k]) if pb and max(hits) > 0 else None)
        pads = [(c, p) for c in b.components for p in c.pads
                if nid is not None and p.net == nid and (p.side == "Both" or (0 if p.side == "Top" else 1) == li)]

        def touching(pieces):
            out = {}
            for c, p in pads:
                for k, poly in enumerate(pieces):
                    if _fill_touches_pad(poly, p):
                        out[f"{c.ref}.{p.number}"] = k
                        break
            return out
        tb, ta = touching(pb), touching(pa)
        for k in range(len(pb)):
            kids = sorted((j for j, par in enumerate(parent) if par == k), key=lambda j: -_area(pa[j]))
            for j in kids[1:]:
                xs = [q[0] for q in pa[j]]; ys = [q[1] for q in pa[j]]
                held = sorted(name for name, piece in ta.items() if piece == j)
                findings.append(f"{n} on {layer}: the band cuts off {_area(pa[j]):.1f} mm2 of it at x {min(xs):.1f}..{max(xs):.1f}, "
                                f"y {min(ys):.1f}..{max(ys):.1f}" + (f", holding {', '.join(held[:6])}" + (" ..." if len(held) > 6 else "")
                                                                     if held else ", no pad in it"))
        for name in sorted(set(tb) - set(ta)):
            c_, p_ = next((c, p) for c, p in pads if f"{c.ref}.{p.number}" == name)
            findings.append(f"{n} on {layer}: {name} at {p_.x:.2f},{p_.y:.2f} loses its pour (it touched the fill before the band, none after)")
    return findings, None


def _bbox_hit(a, b) -> bool:
    return not (max(q[0] for q in b) < min(q[0] for q in a) or min(q[0] for q in b) > max(q[0] for q in a)
                or max(q[1] for q in b) < min(q[1] for q in a) or min(q[1] for q in b) > max(q[1] for q in a))


def _fill_touches_pad(poly, p: B.Pad, grow: float = 0.1) -> bool:
    """A fill piece reaches the pad: a corner of the piece within the pad's
    rectangle grown by `grow` (a thermal spoke ends on the pad's edge, a
    solid connection takes the pad's own outline into the fill)."""
    hw = max(p.style.width, p.style.hole) / 2 + grow
    hh = max(p.style.height or p.style.width, p.style.hole_h or p.style.hole) / 2 + grow
    cs, sn = math.cos(p.angle), math.sin(p.angle)
    r = math.hypot(hw, hh)
    for x, y in poly:
        dx, dy = x - p.x, y - p.y
        if abs(dx) > r or abs(dy) > r:
            continue
        u, v = dx * cs + dy * sn, -dx * sn + dy * cs
        if abs(u) <= hw and abs(v) <= hh:
            return True
    return False


def _own_via(b: B.Board, nid: int, p) -> tuple[float, float] | None:
    """A via of the pad's net that one of the net's tracks joins to the pad:
    the pad's own escape on a routed board, which a bus drops to rather than
    setting a via beside it (three such pairs read hole_to_hole)."""
    lay = 1 if p.side == "Bottom" else 0
    vias = {(round(t.points[0][0], 3), round(t.points[0][1], 3)) for t in b.traces
            if t.net == nid and len(t.points) == 2 and t.points[0][:2] == t.points[1][:2]}
    reach = max(p.style.width, p.style.height or p.style.width) / 2 + 0.05
    for t in b.traces:
        if t.net != nid or len(t.points) != 2 or t.points[0][:2] == t.points[1][:2] or t.points[0][2] != lay:
            continue
        a, c = t.points[0][:2], t.points[1][:2]
        for near, far in ((a, c), (c, a)):
            if math.hypot(near[0] - p.x, near[1] - p.y) <= reach and (round(far[0], 3), round(far[1], 3)) in vias:
                return far
    return None


def _bus_at(b: B.Board, r: Rules, cl: Claims, nid: int, net: str, pads, y: float, width: float, via: float,
            joins: list[tuple[float, float]] | None = None, blay: int = 1) -> tuple[Copper | None, int, str | None]:
    """The bus at one row on a grid of its own: the copper, how many pads
    and joins it reached, or None and what the row crosses on its layer
    `blay` (the bottom unless given). A pad on that layer drops on it with
    no via; a pad on another layer drops on its own to a via on the bus."""
    out = Copper()
    grow = r.clearance + CELL + 0.25              # clearance, a cell of slack (the grid is 0.1 mm), and half of the widest track a later drop lays (0.5 mm), since blocker() samples a centreline
    vr = via / 2
    joins = joins or []
    xs = [p.x for _c, p in pads] + [jx for jx, _jy in joins]
    x0, x1 = min(xs), max(xs)
    mine = f"{net}.bus"                                  # this net's own copper: its vias and drops may touch it
    allow_bus = {f"{c.ref}.{p.number}" for c, p in pads} | {mine}
    # the row and every join's drop are each measured, and a refusal names
    # all that fail: on Micro J a join whose drop crossed another net
    # was refused naming only the row's blocker, and the join went unnamed
    blks = []
    blk = _blocker_at(cl, blay, x0, y, x1, y, allow_bus) or _clash(b, nid, x0, y, x1, y, width / 2, r.clearance, blay)
    if blk:
        blks.append(blk)
    for jx, jy in joins:                                 # a straight drop on the bus's layer to the net where it already runs
        blk = _blocker_at(cl, blay, jx, jy, jx, y, allow_bus) or _clash(b, nid, jx, jy, jx, y, width / 2, r.clearance, blay)
        if blk:
            blks.append(f"the drop to the join at {jx:g},{jy:g} crosses {blk}")
    if blks:
        return None, 0, "; and ".join(blks)
    bus_i = len(out.segments)                            # the bus is written last, spanning every via it gets
    out.segments.append((x0, y, x1, y, blay, width, nid))
    _hard(cl, blay, x0 - 4, y, x1 + 4, y, width / 2 + grow, mine)   # room for a via past either end
    done = 0
    for jx, jy in joins:
        if abs(jy - y) > 1e-6:
            out.segments.append((jx, jy, jx, y, blay, width, nid))
            _hard(cl, blay, jx, jy, jx, y, width / 2 + grow, mine)
        out.notes.append(f"join at {jx:g},{jy:g}: a drop of {abs(jy - y):.2f} mm on {_where(blay)}")
        done += 1
    dropped: list[tuple[B.Component, B.Pad]] = []            # pads on the bus, by a drop or a link: what a neighbour may link to
    unreached: list[tuple[B.Component, B.Pad, str]] = []      # pad and what stood in the way, for a second try at a link

    def lay_link(c, p, lay, link, narrow) -> None:
        other, path = link
        for (ax, ay), (bx, by) in zip(path, path[1:]):
            out.segments.append((ax, ay, bx, by, lay, narrow, nid))
            _hard(cl, lay, ax, ay, bx, by, narrow / 2 + grow, mine)
        L = sum(abs(bx - ax) + abs(by - ay) for (ax, ay), (bx, by) in zip(path, path[1:]))
        out.notes.append(f"{c.ref}.{p.number}: linked to {other} on the {'bottom' if lay else 'top'}, {L:.1f} mm, no drop of its own")

    for c, p in sorted(pads, key=lambda cp: cp[1].x):
        owner = f"{c.ref}.{p.number}"
        ok = {owner, mine}
        if p.side == "Both" and abs(p.y - y) < 1e-6:
            done += 1                                  # a through pad on the row is on the bus
            dropped.append((c, p))
            continue
        if p.side == "Both":
            if cl.blocker(blay, p.x, p.y, p.x, y, ok) is None:
                out.segments.append((p.x, p.y, p.x, y, blay, width, nid))
                _hard(cl, blay, p.x, p.y, p.x, y, width / 2 + grow, mine)
                done += 1
                dropped.append((c, p))
                continue
            # a through pad is on the bus's own layer: a via beside it is never the
            # answer (J1.1's via sat on the ADS1115 rebuild's edge); the route
            # pass joins it, and the note says so
            out.notes.append(f"{owner}: a through pad with no straight drop on {_where(blay)} to the bus; in the way: {cl.blocker(blay, p.x, p.y, p.x, y, ok)}; the route pass joins it")
            continue
        lay = 1 if p.side == "Bottom" else 0
        # the track off this pad is the pad's own narrow width (a 0.5 mm track
        # cannot leave a QFN pin), at least 0.2
        narrow = max(0.2, min(width, min(p.style.width, p.style.height or p.style.width)))
        # a same-net neighbour with its own drop, nearer than the bus: one
        # link, no second drop (C6 and C7, 3.6 mm apart on +3V3)
        link = _link(b, cl, nid, c, p, dropped, lay, narrow, r, mine, y)
        if link:
            lay_link(c, p, lay, link, narrow)
            done += 1
            dropped.append((c, p))
            continue
        # a via of its own already beside the pad (a routed board): a straight bottom drop to it, no second via
        if lay == blay:
            # a pad on the bus's own layer: straight onto the bus, no via (the J3.1 and
            # J4.1 drops of faders A's top band)
            blk = (cl.blocker(lay, p.x, p.y, p.x, y, ok) or _pad_hit(b, nid, p.x, p.y, p.x, y, narrow / 2, r.clearance, lay)
                   or _clash(b, nid, p.x, p.y, p.x, y, narrow / 2, r.clearance, lay))
            if blk is None:
                out.segments.append((p.x, p.y, p.x, y, lay, narrow, nid))
                _hard(cl, lay, p.x, p.y, p.x, y, narrow / 2 + grow, mine)
                done += 1
                dropped.append((c, p))
                continue
        own = _own_via(b, nid, p)
        if own and not cl.blocker(blay, own[0], own[1], own[0], y, ok):
            vx, vy = own
            out.segments.append((vx, vy, vx, y, blay, width, nid))
            _hard(cl, blay, vx, vy, vx, y, width / 2 + grow, mine)
            out.notes.append(f"{owner}: dropped to its own via at {vx:g},{vy:g}, {abs(vy - y):.1f} mm")
            done += 1
            dropped.append((c, p))
            continue
        # the top drop: straight down from the pad to a via on the bus. One pin's
        # current: under a wide band it stays 0.5 mm (a class-wide 100 mil drop
        # landed on U1's QFN, faders A)
        dw = min(width, POWER_WIDTH)
        placed = False
        why: list[str] = []                                   # what stood in the way, for the report
        near_row = abs(p.y - y) < _pad_half(p) + grow + vr + 0.1
        for dx in ((1.2, -1.2, 1.8, -1.8, 2.5, -2.5) if near_row else (0.0, 0.6, -0.6, 1.2, -1.2, 2.0, -2.0, 3.0, -3.0)):
            x = round(p.x + dx, 3)
            blk = _via_free(cl, x, y, vr + grow, ok)
            if blk:
                why.append(f"via spot at x={x:g}: {blk}"); continue
            blk = ((cl.blocker(lay, p.x, p.y, x, p.y, ok) or _pad_hit(b, nid, p.x, p.y, x, p.y, dw / 2, r.clearance, lay)) if dx else None) \
                or cl.blocker(lay, x, p.y, x, y, ok) or _pad_hit(b, nid, x, p.y, x, y, dw / 2, r.clearance, lay) \
                or _pad_hit(b, nid, x, y, x, y, vr, r.clearance, 0) or _pad_hit(b, nid, x, y, x, y, vr, r.clearance, 1)
            if blk:
                why.append(f"drop at x={x:g}: {blk}"); continue
            if dx:
                out.segments.append((p.x, p.y, x, p.y, lay, dw, nid))
                _hard(cl, lay, p.x, p.y, x, p.y, dw / 2 + grow, mine)
            out.segments.append((x, p.y, x, y, lay, dw, nid))
            _hard(cl, lay, x, p.y, x, y, dw / 2 + grow, mine)
            out.vias.append((x, y, nid))
            _claim_via(cl, x, y, vr + grow, mine)
            placed = True
            break
        if placed:
            done += 1
            dropped.append((c, p))
            continue
        # the top is blocked: a via beside the pad (the fanout shape), the drop on the bottom
        hit, why2 = _stub_via(b, cl, r, c, p, nid, ok, vr, grow, lay)
        if hit is not None:
            vx, vy, narrow = hit
            # straight down on the bottom, or one bend: sideways first, then down
            path = None
            for sdx in (0.0, 1.0, -1.0, 2.0, -2.0, 3.0, -3.0, 4.5, -4.5):
                tx = round(vx + sdx, 3)
                if sdx and (cl.blocker(blay, vx, vy, tx, vy, ok) or _pad_hit(b, nid, vx, vy, tx, vy, width / 2, r.clearance, blay)):
                    continue
                if cl.blocker(blay, tx, vy, tx, y, ok) or _pad_hit(b, nid, tx, vy, tx, y, width / 2, r.clearance, blay):
                    continue
                path = [(vx, vy)] + ([(tx, vy)] if sdx else []) + [(tx, y)]
                break
            if path is not None:
                out.segments.append((p.x, p.y, vx, vy, lay, narrow, nid))
                _hard(cl, lay, p.x, p.y, vx, vy, narrow / 2 + grow, mine)
                out.vias.append((vx, vy, nid))
                _claim_via(cl, vx, vy, vr + grow, mine)
                for (ax, ay), (bx, by) in zip(path, path[1:]):
                    out.segments.append((ax, ay, bx, by, blay, width, nid))
                    _hard(cl, blay, ax, ay, bx, by, width / 2 + grow, mine)
                placed = True
            else:
                why.append(f"drop on {_where(blay)} from the via at x={vx:g}: blocked")
        else:
            why += [f"via off the tip: {w}" for w in why2]
        if placed:
            done += 1
            dropped.append((c, p))
        else:
            seen: list[str] = []
            for w in why:
                b_ = w.split(": ", 1)[1]
                if b_ not in seen:
                    seen.append(b_)
            unreached.append((c, p, f"{owner}: no drop to the {net} bus; in the way: {', '.join(seen[:4]) or 'no via spot beside it'}"))
    for c, p, note in unreached:                              # a neighbour that dropped later may be the way in
        lay = 1 if p.side == "Bottom" else 0
        narrow = max(0.2, min(width, min(p.style.width, p.style.height or p.style.width)))
        link = _link(b, cl, nid, c, p, dropped, lay, narrow, r, mine, y)
        if link:
            lay_link(c, p, lay, link, narrow)
            done += 1
            dropped.append((c, p))
        else:
            out.notes.append(note)
    ends = [x for x, vy, _n in out.vias if abs(vy - y) < 1e-6] + [ax for ax, ay, bx, by, lay, _w, _n in out.segments[bus_i + 1:] if lay == blay and abs(by - y) < 1e-6 for ax in (bx,)]
    x0, x1 = min([x0] + ends), max([x1] + ends)
    out.segments[bus_i] = (x0, y, x1, y, blay, width, nid)
    # the copper as laid, against the board itself: the grid's hard claims wrote
    # over other nets' clearance rings, and the run grew past x0..x1 to reach
    # its end vias unchecked (through J2.2 on the MCP23017)
    for k, (ax, ay, bx, by, lay, w, _n) in enumerate(out.segments):
        blk = _clash(b, nid, ax, ay, bx, by, w / 2, r.clearance, lay)
        if blk:
            return None, 0, blk if k == bus_i else f"{blk} (a drop off the row)"
    for vx, vy, _n in out.vias:                          # a via too: its end via sat on the edge
        blk = _clash(b, nid, vx, vy, vx, vy, via / 2, r.clearance, 1)
        if blk and "board edge" in blk:
            return None, 0, f"{blk} (a via)"
    for vx, vy, _n in out.vias:
        blk = next((k for k in (_clash(b, nid, vx, vy, vx, vy, vr, r.clearance, lay) for lay in sorted({0, 1, blay})) if k), None)
        if blk:
            return None, 0, f"{blk} (a via at {vx:g},{vy:g})"
    out.notes.insert(0, f"{net}: bus on {_where(blay)}, {U.mil(width)} wide, at y={y:g} from x={x0:.1f} to {x1:.1f}, "
                     + (f"{done} of {len(pads) + len(joins)} pads and joins reached" if joins else f"{done} of {len(pads)} pads reached"))
    return out, done, None


# Power nets and their widths, and the design's circuit file, for a board.
# Moved here from recipe.py (the retired `pcb recipe`, removed): pcb fanout reads them.

def _classes(board: Path) -> list[tuple[str, float]]:
    """(net, width) for every net a non-Default class names wider than Default."""
    import json
    try:
        d = json.loads(board.with_suffix(".kicad_pro").read_text())
        ns = d["net_settings"]
        # track_width: wire_width is the schematic's wire, 6 mils in every class,
        # and read first it dropped the control board's HORN class (3.2 mm) and routed the
        # horn path at 0.2
        widths = {c["name"]: float(c.get("track_width", 0) or 0) for c in ns["classes"]}
        dflt = widths.get("Default", 0)
        out = []
        for p in ns.get("netclass_patterns") or []:
            w = widths.get(p.get("netclass"), 0)
            if w > dflt and "*" not in p.get("pattern", "*") and "?" not in p.get("pattern", ""):
                out.append((p["pattern"], w))
        return out
    except (OSError, ValueError, KeyError):
        return []


def circuit_file(board: Path) -> Path | None:
    """The design's circuit file, found as the sheet verbs find it
    (sch.project, else the one docs/*.txt beside the board's kicad/)."""
    import importlib
    try:
        c = importlib.import_module("sch.project").project(__import__("pathlib").Path(board).resolve()).circuit
    except (ImportError, SystemExit, OSError):
        c = None
    if not c or not c.exists():
        c = None
        # beside the board's kicad/, or up from a run folder under build/pcb/ (a chain's
        # copies live there; fanout found no power nets from one, thwart)
        try:
            pick = importlib.import_module("sch.project").circuit_of
        except (ImportError, AttributeError):
            def pick(up):
                txts = sorted((up / "docs").glob("*.txt"))
                if len(txts) == 1:
                    return txts[0]
                # docs/ beside sim cards too: the one named as the project (thermo)
                named = [t for t in txts if (up / "kicad" / f"{t.stem}.kicad_pro").exists()]
                return named[0] if len(named) == 1 else None
        for up in list(board.resolve().parents)[1:6]:
            if any((up / "docs").glob("*.txt")):
                c = pick(up)
                break
    return c


def circuit_power(board: Path) -> list[str]:
    """The nets on the circuit file's `power` lines, ground left out."""
    from . import house
    c = circuit_file(board)
    if not c:
        return []
    out: list[str] = []
    for line in c.read_text(errors="replace").splitlines():
        w = line.split("#")[0].split()
        if w and w[0] == "power":
            out += [n for n in w[1:] if not house.GROUND.match(n) and n not in out]
    return out


POWER_WIDTH = 0.5   # a power net with no class wider than Default


def power_widths(board: Path, pours: list[str], nets: set[str] | None = None, protected: set[str] = frozenset()) -> list[tuple[str, float]]:
    """(net, width) for the power nets: every net a class makes wider
    than Default, every net on the circuit's power line but ground, and every
    --pour net, at its class width where wider than Default, else 0.5 mm.
    Left to itself a router picked the width: Micro J's +3V3, poured on B.Cu with
    Default its only class, came out as 612 mm of 2 mm straps.
    `nets`, when given, keeps only nets on the board; `protected` (ground,
    planes) are never routed and take none."""
    cls = dict(_classes(board))
    out: dict[str, float] = dict(cls)
    for n in circuit_power(board) + [q.split("=", 1)[0] for q in pours]:
        out.setdefault(n, cls.get(n, POWER_WIDTH))
    return [(n, w) for n, w in out.items() if n not in protected and (nets is None or n in nets)]


def layer_nets(board: Path, b=None, poured: Path | None = None) -> set[str]:
    """The nets whose pins must change layer on two layers: every power net
    (power_widths: a wider class, the circuit's power line) and every net
    with a pour, ground left out (pcb via lays it). `board` finds the
    circuit file; `poured`, the copy the pours are on, when that is another
    file (a run folder has no docs/ beside it)."""
    from . import house, kicad
    b = b or kicad.load(poured or board)
    names = set(b.nets.values())
    out = {n for n, _w in power_widths(board, [], names)} | {n for n, _l, _p, _pri in kicad.zone_polys(poured or board)}
    return {n for n in out if n in names and not house.GROUND.match(n)}


def nc(name: str) -> bool:
    """A pad on no net, or on KiCad's unconnected-(...): nothing to fan out to."""
    return not name or name.startswith("unconnected-")
