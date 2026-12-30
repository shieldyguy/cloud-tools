# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb cleanup: hand-drawn or imported copper tidied. A board pcb astar routed needs none.

KiCad 10's Python has no TRACKS_CLEANER and kicad-cli no cleanup, so the steps
are ours:

  1. collinear segments merged: two segments of one net, layer and width
     meeting end to end in a straight line, with nothing else at the joint
     (no third track, no via, no pad), become one.
  2. staircases straightened: a run of steps under 0.1 mm between two longer
     legs (a router's grid snapping, 33 segments on a client board's NRST)
     becomes the corner where the legs' lines meet, or one chord, or the leg
     run on into the via a stair ends in; each kept
     only if KiCad's DRC finds no new copper fault.
  3. detours cut: a chain of three or more segments between two anchors,
     longer than 1.25x their gap, laid again as a straight, an L or one 45
     (a router weaving on its grid); DRC-gated the same way.
  4. snap: an end KiCad counts connected only by overlap -- inside a pad or
     via off its centre, or on another track's middle -- is put on the anchor
     under it, or the track it tees into splits there, so KiCad's drag carries
     it; DRC-gated where the fix leaves the old copper. KiCad's
     own Python plans it and checks the result. No track turns off 0, 45 or
     90: the via moves, or the joint slides, or a leg runs on.
  5. square: a track still off 0, 45 or 90 is laid again as an L or one 45;
     then the steps snap and square laid are straightened as in step 2.

It takes off no loop, hanging via or dead-end stub: pcb odd names them, pcb
strip BOARD --at X,Y takes one off. A round that leaves a net with more open
connections by KiCad's DRC is taken back.

Every change that leaves the old copper is kept only if KiCad's DRC, pours
refilled on a scratch copy, finds no copper fault the board came in without.
Those DRCs are the time (0.9 to 1.3 s each: start, load, fill, check; KiCad
10's Python cannot run one and the API has no call for it), so two run at
once (_ahead): the trial a gate waits for and the one it will most likely
ask next. The gates ask the same boards in the same order either way;
PCB_CLEANUP_AHEAD=1 runs one at a time, a larger number more at once on the
stairs. --batch gates the staircases together (_straighten_batch): fewer
DRCs, the same judge, and a choice of stairs that can differ.
"""
from __future__ import annotations

import json
import math
import subprocess
from collections import defaultdict
from pathlib import Path

from lcsc2kicad import sx

from .nm import num as _num, xy

TOL = 0.005        # mm: two ends at one joint
STRAIGHT = 1e-3    # |sin| between the legs: one line


def _on_angle(p, q, tol: float = 0.1) -> bool:
    """p to q at 0, 45 or 90 degrees, to tol degrees."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    if dx == 0 and dy == 0:
        return True
    d = math.degrees(math.atan2(dy, dx)) % 45
    return min(d, 45 - d) < tol


def _xy(p) -> list[str]:
    return xy(p[0], p[1])


def _pt(node, key):
    n = sx.get(node, key)
    return (float(n[1]), float(n[2])) if n is not None else None


def merge_collinear(board: Path, out: Path | None = None) -> int:
    """Merge every pair of collinear segments that meet alone at a joint; how many joints went."""
    from . import kicad
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    b = kicad.load(board)
    # pad copper as circles, KiCad's frame (Y down): a joint on a pad stays a joint
    pads = []
    for c in b.components:
        for p in c.pads:
            r = max(p.style.width, p.style.height) / 2
            pads.append((p.x, -p.y, r, p.style.through, p.side))
    vias = [_pt(v, "at") for v in doc if isinstance(v, list) and v and v[0] == "via"]
    merged = 0
    while True:
        segs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment" and sx.get(n, "locked") is None]
        ends = defaultdict(list)
        for s in segs:
            lay = str(sx.get(s, "layer")[1])
            for k in ("start", "end"):
                x, y = _pt(s, k)
                ends[(lay, round(x / TOL), round(y / TOL))].append((s, k))
        done = set()
        did = 0
        for (lay, gx, gy), hits in ends.items():
            if len(hits) != 2:
                continue
            (a, ka), (c, kc) = hits
            if a is c or id(a) in done or id(c) in done:
                continue
            if (sx.get(a, "net")[1:] != sx.get(c, "net")[1:] or sx.get(a, "width")[1:] != sx.get(c, "width")[1:]):
                continue
            jx, jy = _pt(a, ka)
            if any(math.hypot(vx - jx, vy - jy) < 0.05 for vx, vy in vias):
                continue
            if any(math.hypot(px - jx, py - jy) <= r for px, py, r, thru, side in pads
                   if thru or (side == "Top") == (lay == "F.Cu")):
                continue
            # a third track whose copper the joint sits in (a T) keeps it, a locked one too: two
            # runs landing on a locked lamp strip from either side would merge into one
            # crossing it with no end on it, and KiCad joins tracks only at their ends. Its
            # copper, not its centre line: snap split an X on the svf's SVF_BP at two points
            # 0.04 mm apart, tidy took the bridge between them, and this merge made the X
            # again with no end in the other track, C3 and C6 cut off
            fa = _pt(a, "end" if ka == "start" else "start")
            fc = _pt(c, "end" if kc == "start" else "start")
            # (a track ending on a's or c's far end stays joined there, whatever the joint)
            if any(s is not a and s is not c and str(sx.get(s, "layer")[1]) == lay and _in_copper(s, (jx, jy))
                   and not any(math.dist(_pt(s, k), f) < TOL for k in ("start", "end") for f in (fa, fc))
                   for s in doc if isinstance(s, list) and s and s[0] == "segment"):
                continue
            ux, uy = fa[0] - jx, fa[1] - jy
            vx, vy = fc[0] - jx, fc[1] - jy
            la, lc = math.hypot(ux, uy), math.hypot(vx, vy)
            if la < TOL or lc < TOL:
                continue
            if abs(ux * vy - uy * vx) / (la * lc) > STRAIGHT or ux * vx + uy * vy > 0:
                continue
            node = sx.get(a, ka)
            node[1:3] = _xy(fc)
            doc.remove(c)
            done.update((id(a), id(c)))
            did += 1
        merged += did
        if not did:
            break
    if merged:
        kicad_dump(doc, out or board)
    return merged


SHORT = 0.1       # mm: a step in a staircase
SLIVER = 0.025    # mm: no piece cleanup lays is shorter (under TOL's reach two ends read as one joint)
NEAR = 0.3        # mm: how far past the stair the legs' corner may fall
COPPER_DRC = {"clearance", "shorting_items", "tracks_crossing", "hole_clearance", "copper_edge_clearance",
              "track_dangling", "via_dangling", "unconnected_items", "items_not_allowed"}
# copper in a rule area (the router's lane and fader fences) is filed with the rest but no change is judged by
# it (_no_worse): the faders-b came in with 134 and round 1 lays 36 more through the gates as they stand; by
# count each split of a fenced track is one more, and gated by it the faders-b's detours cut 8 of 19 (11/16).
# A round after the first that adds one is taken back (_run): rounds 2-4 stood once they no longer left snap's steps
ROUND_DRC = {"items_not_allowed"}
BETWEEN_NETS = {"clearance", "shorting_items", "hole_clearance", "copper_edge_clearance", "tracks_crossing"}


def stairs(doc, pads, vias) -> list[tuple[list, list, list, tuple[float, float] | None]]:
    """The staircases on the board: (leg_a, steps, leg_b, corner); leg_a None when the stair ends in a via. A staircase is a run of segments under
    SHORT, of one net, layer and width, between two longer legs, every joint plain (two ends, no via, no
    pad, no third track): the grid's 0.02 mm jogs a router leaves where a straight line would not snap.
    corner is where the legs' lines meet, when that falls within NEAR of the stair; None means a chord,
    and a list of points a 45 and a straight where the chord would be off 0, 45 or 90."""
    segs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment" and sx.get(n, "locked") is None]
    ends = defaultdict(list)
    for s in segs:
        lay = str(sx.get(s, "layer")[1])
        for k in ("start", "end"):
            x, y = _pt(s, k)
            ends[(lay, round(x / TOL), round(y / TOL))].append((s, k))

    def via_at(jx, jy, w):              # a via whose copper this end's track reaches: (x, y, r)
        for v in vias:
            vx, vy, r = (v if len(v) == 3 else (*v, 0.0))
            if math.hypot(vx - jx, vy - jy) < max(r + w / 2, 0.05):
                return vx, vy, r
        return None

    def plain(lay, key, jx, jy):
        hits = ends[key]
        if len(hits) != 2 or any(math.hypot(v[0] - jx, v[1] - jy) < 0.05 for v in vias):
            return None
        if any(math.hypot(px - jx, py - jy) <= r for px, py, r, thru, side in pads
               if thru or (side == "Top") == (lay == "F.Cu")):
            return None
        (a, _ka), (c, _kc) = hits
        if any(s is not a and s is not c and str(sx.get(s, "layer")[1]) == lay and _on(s, (jx, jy)) for s in segs):
            return None
        return hits

    def length(s):
        (ax, ay), (bx, by) = _pt(s, "start"), _pt(s, "end")
        return math.hypot(bx - ax, by - ay)

    def far(s, k):                     # the other end of s from its end k
        return _pt(s, "end" if k == "start" else "start")

    out, used = [], set()
    for s in segs:
        if id(s) in used or length(s) >= SHORT:
            continue
        lay, net, w = str(sx.get(s, "layer")[1]), sx.get(s, "net")[1:], sx.get(s, "width")[1:]
        same = lambda o: sx.get(o, "net")[1:] == net and sx.get(o, "width")[1:] == w
        # walk both ways from s through plain joints while the segments stay short
        run, legs = [s], []
        for k0 in ("start", "end"):
            cur, k = s, k0
            while True:
                x, y = _pt(cur, k)
                key = (lay, round(x / TOL), round(y / TOL))
                hits = plain(lay, key, x, y)
                if not hits:
                    v = via_at(x, y, float(w[0])) if len(ends[key]) == 1 else None
                    legs.append(("via", v, (cur, k)) if v else None)
                    break
                others = [(o, ko) for o, ko in hits if o is not cur]
                if len(others) != 1:   # both ends of cur on this joint (a zero-length piece): no stair
                    legs.append(None)
                    break
                (o, ko), = others
                if not same(o):
                    legs.append(None)
                    break
                if length(o) >= SHORT:
                    legs.append((o, ko))
                    break
                if id(o) in {id(r) for r in run}:
                    legs.append(None)
                    break
                run.append(o) if k0 == "end" else run.insert(0, o)
                cur, k = o, ("end" if ko == "start" else "start")
        if None in legs or all(l[0] == "via" for l in legs):
            continue
        if any(l[0] == "via" for l in legs):
            # one end in a via's copper: the leg's line run on to its nearest point to the via's centre,
            # kept when that point is inside the via by half its radius (the stair's other end, gone)
            (_t, (vx, vy, r), (last, klast)), (b, kb) = legs if legs[0][0] == "via" else legs[::-1]
            q0, q1 = far(b, kb), _pt(b, kb)
            dx, dy = q1[0] - q0[0], q1[1] - q0[1]
            L2 = dx * dx + dy * dy
            t = ((vx - q0[0]) * dx + (vy - q0[1]) * dy) / L2
            fx, fy = q0[0] + t * dx, q0[1] + t * dy
            lx, ly = _pt(last, klast)
            if len(run) == 1 and math.hypot(lx - vx, ly - vy) <= TOL and math.hypot(fx - vx, fy - vy) > TOL:
                # one step from the leg onto the via's centre: snap's leg into its anchor, the end attached. Run on
                # off the centre, it was loose again and snap laid the step back the next round (faders-a, 11/16)
                continue
            if t > 0 and math.hypot(fx - vx, fy - vy) < r / 2:
                used.update(id(x) for x in run)
                out.append((None, run, (b, kb), (round(fx, 6), round(fy, 6))))
            continue
        (a, ka), (b, kb) = legs
        used.update(id(r) for r in run)
        # the corner: leg a's line (from its far end through the stair) meets leg b's
        p0, p1 = far(a, ka), _pt(a, ka)
        q0, q1 = far(b, kb), _pt(b, kb)
        ux, uy = p1[0] - p0[0], p1[1] - p0[1]
        vx, vy = q1[0] - q0[0], q1[1] - q0[1]
        den = ux * vy - uy * vx
        corner = None
        if abs(den) > 1e-9:
            t = ((q0[0] - p0[0]) * vy - (q0[1] - p0[1]) * vx) / den
            u = ((q0[0] - p0[0]) * uy - (q0[1] - p0[1]) * ux) / den
            cx, cy = p0[0] + t * ux, p0[1] + t * uy
            mx, my = (p1[0] + q1[0]) / 2, (p1[1] + q1[1]) / 2
            if t > 0 and u > 0 and math.hypot(cx - mx, cy - my) <= max(NEAR, math.hypot(q1[0] - p1[0], q1[1] - p1[1])):
                corner = (round(cx, 6), round(cy, 6))
        if corner is None and len(run) == 1:
            # a chord over one step is that step: straighten reported it done every run and the next run found it
            # again, 18 on the headlight, most a 0.025 mm jog between two parallel legs
            continue
        if corner is None and not _on_angle(_pt(a, ka), _pt(b, kb)):
            # a chord off 0, 45 or 90 is no straighter than the stair: one 45 and a straight instead
            (px, py), (qx, qy) = _pt(a, ka), _pt(b, kb)
            d = min(abs(qx - px), abs(qy - py))
            corner = [(px, py), (round(px + math.copysign(d, qx - px), 6), round(py + math.copysign(d, qy - py), 6)), (qx, qy)]
            if any(math.dist(u, w) < SLIVER for u, w in zip(corner, corner[1:])):
                continue                # too short a piece to lay
        out.append(((a, ka), run, (b, kb), corner))
    return out


def _straighten(doc, stair) -> None:
    a_leg, run, (b, kb), corner = stair
    if a_leg is None:                   # one end in a via: leg b runs on into it
        sx.get(b, kb)[1:3] = _xy(corner)
        for r in run:
            doc.remove(r)
        return
    a, ka = a_leg
    if isinstance(corner, list):        # a 45 and a straight across the stair
        keep, *rest = run
        for r in rest:
            doc.remove(r)
        at = doc.index(keep)
        doc.remove(keep)
        _replace_at(doc, keep, at, corner)
        return
    if corner:
        sx.get(a, ka)[1:3] = _xy(corner)
        sx.get(b, kb)[1:3] = _xy(corner)
        for r in run:
            doc.remove(r)
    else:                               # a chord across the stair, one segment
        keep, *rest = run
        sx.get(keep, "start")[1:3] = _xy(_pt(a, ka))
        sx.get(keep, "end")[1:3] = _xy(_pt(b, kb))
        for r in rest:
            doc.remove(r)


DETOUR = 1.25      # a chain this many times its anchors' gap is a detour worth trying to cut
WIGGLE = 3         # or this many bends, however short: the control board's +12V from K1.A2 wobbled 0.4 mm ten times
                   # over 3.3 mm, 1.17x its gap, and no step looked at it


def _bends(chain, A) -> int:
    """How many times the chain from A turns: a straight 0, an L or one 45 1."""
    pts, at = [A], A
    for c in chain:
        s, e = _pt(c, "start"), _pt(c, "end")
        at = e if math.dist(s, at) < math.dist(e, at) else s
        pts.append(at)
    turn = 0
    for p, q, r in zip(pts, pts[1:], pts[2:]):
        ux, uy, vx, vy = q[0] - p[0], q[1] - p[1], r[0] - q[0], r[1] - q[1]
        if abs(ux * vy - uy * vx) > STRAIGHT * math.hypot(ux, uy) * math.hypot(vx, vy):
            turn += 1
    return turn


def detours(doc, pads, vias) -> list[tuple[list, list[tuple[float, float]]]]:
    """Chains of three or more unlocked segments of one net, layer and width
    between two anchors (a pad, a via, a junction or a locked track: any end
    that is not a plain two-segment joint) whose length runs past DETOUR times
    the anchors' gap plus 0.2 mm, or that turn WIGGLE times or more: the router weaving on its grid where a
    straight line was open (a client board's +12V into D5.1, its +3.3V down the
    east side). Each with its replacement shapes, shortest first:
    straight when the gap is at 0, 45 or 90 degrees, else the two Ls and the
    two one-45 shapes."""
    segs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment" and sx.get(n, "locked") is None]
    ends = defaultdict(list)
    for s in segs:
        lay = str(sx.get(s, "layer")[1])
        for k in ("start", "end"):
            x, y = _pt(s, k)
            ends[(lay, round(x / TOL), round(y / TOL))].append((s, k))
    allsegs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment"]

    def plain(lay, x, y):
        hits = ends[(lay, round(x / TOL), round(y / TOL))]
        if len(hits) != 2 or any(math.hypot(v[0] - x, v[1] - y) < max(v[2] if len(v) == 3 else 0, 0.05) for v in vias):
            return None
        if any(math.hypot(px - x, py - y) <= r for px, py, r, thru, side in pads if thru or (side == "Top") == (lay == "F.Cu")):
            return None
        (a, _), (c, _) = hits
        if any(o is not a and o is not c and str(sx.get(o, "layer")[1]) == lay and _on(o, (x, y)) for o in allsegs):
            return None
        return hits

    seen, out = set(), []
    for s in segs:
        if id(s) in seen:
            continue
        lay, net, w = str(sx.get(s, "layer")[1]), sx.get(s, "net")[1:], sx.get(s, "width")[1:]
        chain, anchors = [s], []
        for k0 in ("start", "end"):
            cur, k = s, k0
            while True:
                x, y = _pt(cur, k)
                hits = plain(lay, x, y)
                nxt = [(o, ko) for o, ko in hits if o is not cur] if hits else []
                if not nxt or sx.get(nxt[0][0], "net")[1:] != net or sx.get(nxt[0][0], "width")[1:] != w \
                        or any(nxt[0][0] is c for c in chain):
                    anchors.append((x, y))
                    break
                o, ko = nxt[0]
                chain.append(o) if k0 == "end" else chain.insert(0, o)
                cur, k = o, ("end" if ko == "start" else "start")
        seen.update(id(c) for c in chain)
        if len(chain) < 3:
            continue
        A, B = anchors
        length = sum(math.dist(_pt(c, "start"), _pt(c, "end")) for c in chain)
        gap = math.dist(A, B)
        if gap < 1e-6 or (length <= DETOUR * gap + 0.2 and _bends(chain, A) < WIGGLE):
            continue
        dx, dy = B[0] - A[0], B[1] - A[1]
        shapes = []
        if min(abs(dx), abs(dy)) < 0.01 or abs(abs(dx) - abs(dy)) < 0.01:
            shapes.append([A, B])
        else:
            shapes += [[A, (B[0], A[1]), B], [A, (A[0], B[1]), B]]
            d = min(abs(dx), abs(dy))
            sxn, syn = math.copysign(d, dx), math.copysign(d, dy)
            shapes += [[A, (A[0] + sxn, A[1] + syn), B], [A, (B[0] - sxn, B[1] - syn), B]]
        shapes.sort(key=lambda pts: sum(math.dist(p, q) for p, q in zip(pts, pts[1:])))
        out.append((chain, shapes))
    return out


HAIRPIN = 0.3      # mm: a run that turns back along itself for this long is a leg to nothing


def hairpins(doc) -> list[dict]:
    """Runs that go out and come back beside themselves: along a chain of
    plain joints (two tracks of one net, layer and width, no via or pad),
    a track and the next one past a joint piece under 0.6 mm pointing the
    opposite way, both over HAIRPIN long. The copper out past the turn
    ends in nothing, though no end of it is loose, so neither KiCad's
    dangling check nor check_orphan_stubs names it (svf run 3, row 32:
    SIG down to 15.5, -46.2 and back up 2.2 mm to a via). Each as {net,
    layer, at (board frame), spur mm}."""
    segs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment"]
    vias = [_pt(v, "at") for v in doc if isinstance(v, list) and v and v[0] == "via"]
    pads = set()
    for fp in (n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        at = sx.floats(fp, "at")
        if not at:
            continue
        fx, fy = at[0], at[1]
        rot = math.radians(at[2]) if len(at) > 2 else 0.0
        for pd in (q for q in fp if isinstance(q, list) and q and q[0] == "pad"):
            pa = sx.floats(pd, "at")
            if pa:
                px, py = pa[0], pa[1]
                pads.add((round(fx + px * math.cos(rot) + py * math.sin(rot), 2), round(fy - px * math.sin(rot) + py * math.cos(rot), 2)))
    names = {str(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    ends = defaultdict(list)
    for g in segs:
        lay = str(sx.get(g, "layer")[1])
        for k in ("start", "end"):
            x, y = _pt(g, k)
            ends[(lay, round(x / TOL), round(y / TOL))].append((g, k))

    def nxt(g, k):
        lay = str(sx.get(g, "layer")[1])
        x, y = _pt(g, k)
        hits = ends[(lay, round(x / TOL), round(y / TOL))]
        if len(hits) != 2 or any(math.dist(v, (x, y)) < 0.05 for v in vias) or (round(x, 2), round(y, 2)) in pads:
            return None
        o, ko = next(h for h in hits if h[0] is not g)
        if sx.get(o, "net")[1:] != sx.get(g, "net")[1:]:
            return None
        return o, ("end" if ko == "start" else "start")
    seen, out = set(), []
    for g in segs:
        if id(g) in seen:
            continue
        # walk back to one end of the chain, then forward, each track as (entry, exit)
        cur, k, guard = g, "start", 0
        while (b := nxt(cur, k)) is not None and b[0] is not g and guard < 10000:
            cur, k = b[0], b[1]
            guard += 1
        walk, here, hk = [], cur, ("end" if k == "start" else "start")
        while here is not None and id(here) not in seen:
            seen.add(id(here))
            a, z = _pt(here, "end" if hk == "start" else "start"), _pt(here, hk)
            walk.append((here, a, z))
            b = nxt(here, hk)
            here, hk = (b[0], b[1]) if b else (None, None)
        for i, (gi, a, z) in enumerate(walk):
            li = math.dist(a, z)
            if li < HAIRPIN:
                continue
            between = 0.0
            for gj, a2, z2 in walk[i + 1:i + 3]:
                lj = math.dist(a2, z2)
                if lj >= HAIRPIN:
                    dot = ((z[0] - a[0]) * (z2[0] - a2[0]) + (z[1] - a[1]) * (z2[1] - a2[1])) / (li * lj)
                    if dot < -0.9:
                        nn = sx.get(gi, "net")
                        net = names.get(str(nn[1]), str(nn[1])) if nn is not None else "?"
                        out.append({"net": net, "layer": str(sx.get(gi, "layer")[1]), "at": [round(z[0], 2), round(-z[1], 2)],
                                    "spur": round(min(li, lj), 2)})
                    break
                between += lj
                if between >= 0.6:
                    break
    return out


def hairpin_lines(board: Path) -> list[str]:
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    return [f"  hairpin: {h['net']} at ({h['at'][0]:g}, {h['at'][1]:g}) {h['layer']}: the run goes {h['spur']:g} mm out "
            f"and back beside itself, a leg that ends in nothing; pcb strip {board} --net {h['net']} and route it again"
            for h in hairpins(doc)]


def _replace(doc, chain, pts) -> None:
    """The chain off the board, the shape on, as copies of its first segment."""
    tmpl = chain[0]
    at = doc.index(tmpl)
    for c in chain:
        doc.remove(c)
    _replace_at(doc, tmpl, at, pts)


def _replace_at(doc, tmpl, at, pts) -> None:
    """The shape pts laid at doc[at] as copies of tmpl, each its own uuid."""
    doc[at:at] = _shape_segs(tmpl, pts)


def _shape_segs(tmpl, pts) -> list:
    """The shape pts as copies of tmpl, each its own uuid."""
    import copy
    import uuid
    out = []
    for p, q in zip(pts, pts[1:]):
        n = copy.deepcopy(tmpl)
        sx.get(n, "start")[1:3] = _xy(p)
        sx.get(n, "end")[1:3] = _xy(q)
        u = sx.get(n, "uuid")
        if u is not None:
            u[1] = type(u[1])(str(uuid.uuid4())) if not isinstance(u[1], str) else str(uuid.uuid4())
        out.append(n)
    return out


def shortcut(board: Path) -> tuple[int, int]:
    """Every detour cut that KiCad's DRC lets stand, each shape tried shortest
    first: (cut, left as they were). The detours' next shapes are gated together,
    one DRC for the batch (_gate_batch); a batch that adds a fault is split and
    checked again. The faders board ran one DRC with a refill per shape,
    250 of them: 20 minutes for 2 cuts."""
    from . import kicad
    b = kicad.load(board)
    pads = [(p.x, -p.y, max(p.style.width, p.style.height) / 2, p.style.through, p.side) for c in b.components for p in c.pads]
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    vias = [(*_pt(v, "at"), float(sx.get(v, "size")[1]) / 2) for v in doc if isinstance(v, list) and v and v[0] == "via"]
    found = detours(doc, pads, vias)
    if not found:
        return 0, 0
    # a detour every shape of which was refused on copper as it is here now is refused again: the faders-b
    # tried its same 35 again each round, 13 s for nothing. Only a refusal is remembered, so this
    # can skip a cut, never make one
    near = _Near(doc)
    keys = [near.key(chain, [p for s in shapes for p in s]) for chain, shapes in found]
    skipped = sum(1 for k in keys if _TRIED is not None and k in _TRIED)
    if skipped:
        keep_ = [i for i, k in enumerate(keys) if k not in _TRIED]
        found = [found[i] for i in keep_]
        if not found:
            return 0, skipped
    # a shape laid over another net's track, via or pad is a short KiCad's DRC refuses: not asked. Only
    # copper that stays counts, no detour's chain (one cut in the same batch can clear the way: KEY_KS1
    # across LED_COM0 on the faders-b). found holds each detour's chain, the shapes still to try, and all
    # its shapes (the memo's key)
    names = {str(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    solid = [(p.x, -p.y, min(p.style.width, p.style.height) / 2, p.style.through, p.side, b.nets.get(p.net, ""))
             for c in b.components for p in c.pads if p.style.shape in ("Ellipse", "Obround", "Rectangle")]
    moving = {id(c) for chain, _s in found for c in chain}
    stays = _Near([n for n in doc if id(n) not in moving])
    found = [(chain, [s for s in shapes if not _shorts(s, chain, stays, solid, names)], shapes) for chain, shapes in found]
    shorted = sum(1 for _c, o, _a in found if not o)
    found = [f for f in found if f[1]]
    skipped += shorted
    if not found:
        return 0, skipped
    original = board.read_text(encoding="utf-8")
    owner = {id(c): i for i, (chain, _s, _a) in enumerate(found) for c in chain}
    first: dict = {}                                 # the shape goes where its chain's first segment in the file was
    for n in doc:
        if id(n) in owner and owner[id(n)] not in first.values():
            first[id(n)] = owner[id(n)]
    segs: dict = {}                                  # (detour, shape) -> its segments, one uuid each for every trial

    texts: dict = {}

    def nodes(trial: dict) -> list:
        """The board's tree with each detour in trial cut to its shape, the rest as they came."""
        out = []
        for n in doc:
            i = owner.get(id(n))
            if i is None or i not in trial:
                out.append(n)
            elif id(n) in first:
                out += segs.setdefault((i, trial[i]), _shape_segs(n, found[i][1][trial[i]]))
        return out

    def text(trial: dict) -> str:
        """nodes(trial) as text; the last few trials kept."""
        k = tuple(sorted(trial.items()))
        if k not in texts:
            texts[k] = kicad.dump(nodes(trial)) + "\n"
            while len(texts) > 4:
                del texts[next(iter(texts))]
        return texts[k]

    lay = lambda trial: board.write_text(text(trial), encoding="utf-8")
    if _DRC is not None and _limit() > 1 and _state(board, True) not in _DRC:
        _ahead(board, original)                      # the base, and beside it the first batch
        _ahead(board, text({i: 0 for i in range(len(found))}))
    base = _copper_faults(board, refill=True)
    if base is None:
        return 0, len(found) + skipped

    kept: dict = {}
    nxt = {i: 0 for i in range(len(found))}
    while nxt:
        try_ = list(nxt.items())
        ok = _gate_batch(board, lay, kept, try_, base, lambda c: {str(sx.get(n, "uuid")[1]) for n in segs.get(c, [])}, text=text)
        for i, k in try_:
            if (i, k) in ok:
                kept[i] = k
                del nxt[i]
            elif k + 1 < len(found[i][1]):
                nxt[i] = k + 1
            else:
                del nxt[i]
    if kept:
        lay(kept)
    else:
        board.write_text(original, encoding="utf-8")
    if _TRIED is not None and len(kept) < len(found):
        # each refused one filed against the copper around it as written, the cuts kept beside it included
        after = _Near(nodes(kept)) if kept else near
        for i, (chain, _open, shapes) in enumerate(found):
            if i not in kept:
                _TRIED.add(after.key(chain, [p for s in shapes for p in s]))
    return len(kept), len(found) - len(kept) + skipped


_TRIED: set | None = None    # detours refused this cleanup run, by their copper and the copper around them


def _shorts(pts, chain, near, pads, names) -> bool:
    """The shape pts, laid as chain's track, overlaps another net's copper: a track or via (near's items,
    an arc aside) or a pad's inscribed circle (pads as (x, y, r, through, side, net)) on its layer. Only
    copper certainly crossed: a short is a fault under any clearance rule."""
    lay = str(sx.get(chain[0], "layer")[1])
    net = str(sx.get(chain[0], "net")[1:])
    n = sx.get(chain[0], "net")
    v = str(n[-1]) if len(n) > 2 or not str(n[1]).lstrip("-").isdigit() else names.get(str(n[1]), "")
    w = float(sx.get(chain[0], "width")[1])
    segs = list(zip(pts, pts[1:]))
    x0, x1 = min(p[0] for p in pts) - w, max(p[0] for p in pts) + w
    y0, y1 = min(p[1] for p in pts) - w, max(p[1] for p in pts) + w
    for (a, b, c, d), ilay, ipts, iw, it in near.items:
        if a > x1 or c < x0 or b > y1 or d < y0 or it[1] == net or it[0] == "arc":
            continue
        if ilay is None:
            if it[2] != "F.Cu B.Cu" and lay not in it[2].split():
                continue
        elif ilay != lay:
            continue
        mine = list(zip(ipts, ipts[1:])) if len(ipts) > 1 else [(ipts[0], ipts[0])]
        if any(_seg_dist(p, q, u, z) < (w + iw) / 2 - 1e-3 for p, q in segs for u, z in mine):
            return True
    for px, py, r, thru, side, pnet in pads:
        if pnet == v or not (thru or (side == "Top" and lay == "F.Cu") or (side == "Bottom" and lay == "B.Cu")):
            continue
        if px + r < x0 or px - r > x1 or py + r < y0 or py - r > y1:
            continue
        if any(_seg_dist(p, q, (px, py), (px, py)) < w / 2 + r - 1e-3 for p, q in segs):
            return True
    return False


class _Near:
    """The copper on a board's tree, uuids aside, to name a change by the copper around it: KiCad's DRC
    refuses a change for what lies within its clearance of the change's own copper, on its layer or in a
    via, and REACH holds more than any clearance here. A box around a whole detour held the crumbs snap
    takes off at its anchors and missed every one the round before had refused (faders-b)."""
    REACH = 0.5                  # mm past the edges of the change's copper

    def __init__(self, doc):
        self.items = []
        self.nets = {}                          # a net's name -> how its copper's net reads here
        lines = defaultdict(list)               # one straight run of tracks: its pieces' spans along it
        for n in doc:
            if not (isinstance(n, list) and n and n[0] in ("segment", "arc", "via")):
                continue
            net = str(sx.get(n, "net")[1:]) if sx.get(n, "net") is not None else ""
            if sx.get(n, "net") is not None:
                self.nets.setdefault(str(sx.get(n, "net")[-1]), net)
            lay = sx.get(n, "layer") or sx.get(n, "layers")
            lay = " ".join(map(str, lay[1:])) if lay else ""
            locked = sx.get(n, "locked") is not None
            if n[0] == "via":
                drill = sx.get(n, "drill")
                self._add(None, [_pt(n, "at")], float(sx.get(n, "size")[1]),
                          ("via", net, lay, locked, str(drill[1:]) if drill is not None else ""))
                continue
            w = float(sx.get(n, "width")[1])
            if n[0] == "arc":
                self._add(lay, [_pt(n, k) for k in ("start", "mid", "end")], w, ("arc", net, lay, round(w, 4), locked))
                continue
            (ax, ay), (bx, by) = _pt(n, "start"), _pt(n, "end")
            L = math.hypot(bx - ax, by - ay)
            if L < 1e-9:
                self._add(lay, [(ax, ay)], w, ("segment", net, lay, round(w, 4), locked))
                continue
            ux, uy = (bx - ax) / L, (by - ay) / L
            if ux < -1e-12 or (abs(ux) <= 1e-12 and uy < 0):
                ux, uy = -ux, -uy
            ang = round(math.atan2(uy, ux), 6)
            off = round(-uy * ax + ux * ay, 4)
            t0, t1 = sorted((ux * ax + uy * ay, ux * bx + uy * by))
            lines[(net, lay, round(w, 4), locked, ang, off)].append((t0, t1, ux, uy))
        # a track split at a T, or two laid end to end, is the same copper: one run, from end to end
        for (net, lay, w, locked, ang, off), spans in lines.items():
            spans.sort()
            runs = []
            for t0, t1, ux, uy in spans:
                if runs and t0 <= runs[-1][1] + 1e-4:
                    runs[-1][1] = max(runs[-1][1], t1)
                else:
                    runs.append([t0, t1, ux, uy])
            for t0, t1, ux, uy in runs:
                pts = [(ux * t + -uy * off, uy * t + ux * off) for t in (t0, t1)]
                self._add(lay, pts, w, ("segment", net, lay, w, locked))

    def _add(self, lay, pts, w, what) -> None:
        box = (min(p[0] for p in pts) - w / 2, min(p[1] for p in pts) - w / 2,
               max(p[0] for p in pts) + w / 2, max(p[1] for p in pts) + w / 2)
        self.items.append((box, lay, pts, w, (*what, round(w, 4), *sorted((round(p[0], 4), round(p[1], 4)) for p in pts))))

    def key(self, chain, pts) -> tuple:
        """A detour or a stair, chain its segments, laid again through pts, by the copper around both."""
        mine = sorted(tuple(sorted((round(p[0], 4), round(p[1], 4)) for p in (_pt(c, "start"), _pt(c, "end")))) for c in chain)
        w = max(float(sx.get(c, "width")[1]) for c in chain)
        lay = str(sx.get(chain[0], "layer")[1])
        paths = [list(pts)] + [[_pt(c, "start"), _pt(c, "end")] for c in chain]
        net = str(sx.get(chain[0], "net")[1:])
        return self.around(paths, lay, (net, lay, tuple(mine)), w, net)

    def around(self, paths, lay, what, w: float, net: str | None = None) -> tuple:
        """what, a change whose copper runs w wide along paths (each a list of points) on layer lay (None:
        every layer), with every copper item within REACH of that copper's edge; of net's own tracks, those
        that touch it: they make no fault between nets, and their crumbs near the change's ends are what
        snap and square take off."""
        segs = [(p, q) for path in paths for p, q in (zip(path, path[1:]) if len(path) > 1 else [(path[0], path[0])])]
        x0 = min(min(p[0], q[0]) for p, q in segs) - w / 2 - self.REACH
        y0 = min(min(p[1], q[1]) for p, q in segs) - w / 2 - self.REACH
        x1 = max(max(p[0], q[0]) for p, q in segs) + w / 2 + self.REACH
        y1 = max(max(p[1], q[1]) for p, q in segs) + w / 2 + self.REACH
        out = []
        for (a, b, c, d), ilay, ipts, iw, it in self.items:
            if a > x1 or c < x0 or b > y1 or d < y0 or (lay is not None and ilay is not None and ilay != lay):
                continue
            # the net's own tracks only where they touch the change's copper: a joint, a dangling end
            reach = (w + iw) / 2 + (0.01 if net is not None and ilay is not None and it[1] == net else self.REACH)
            mine = list(zip(ipts, ipts[1:])) if len(ipts) > 1 else [(ipts[0], ipts[0])]
            if any(_seg_dist(p, q, u, v) < reach for p, q in segs for u, v in mine):
                out.append(it)
        return (what, tuple(sorted(out)))


    def entry(self, e) -> tuple:
        """A snap or square entry, its fixes as planned, by the copper around them."""
        paths, lay = [[tuple(e["at"]), tuple(e["to"])]], e["layer"]
        for f in e["fixes"]:
            paths += [[tuple(p) for p in g["pts"]] for g in f.get("legs", [])]
            paths += [[tuple(m["at"]), tuple(m["to"])] for m in f.get("moves", [])]
            paths += [[tuple(r["a"]), tuple(r["b"])] for r in f.get("drop", [])]
            if f.get("via"):
                paths.append([tuple(f["via"]["at"]), tuple(f["via"]["to"])])
                lay = None
        return self.around(paths, lay, json.dumps(e, sort_keys=True), 1.0, self.nets.get(e["net"]))


def _seg_dist(p, q, u, v) -> float:
    """The least distance between segments pq and uv."""
    def pt_seg(x, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x[0] - a[0]) * dx + (x[1] - a[1]) * dy) / L2))
        return math.hypot(a[0] + t * dx - x[0], a[1] + t * dy - x[1])

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2, d3, d4 = cross(u, v, p), cross(u, v, q), cross(p, q, u), cross(p, q, v)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 and d2 and d3 and d4:
        return 0.0
    return min(pt_seg(p, u, v), pt_seg(q, u, v), pt_seg(u, p, q), pt_seg(v, p, q))


def _gate_batch(board: Path, lay, kept: dict, batch: list, base, uuids, text=None) -> set:
    """The changes in batch (each (key, choice)) that stand on top of kept, as the
    one-at-a-time gate would keep them in that order, with few DRCs: the whole
    batch at once; on a new fault between nets, a change whose copper KiCad names in
    it, alone of the batch, is refused and the rest checked again; a fault naming none splits the batch
    in two, the first half settled before the second is tried on it. A clean batch
    is one DRC, a bad change about log2 of the batch. lay(trial) writes the board
    with trial's choices; uuids(change) are the ids of the copper it lays. text(trial) is the board
    lay would write: with it, the first half's trial is begun beside the batch's (_ahead)."""
    if not batch:
        return set()
    _tick(f"DRC gate, {len(kept)} cut, {len(batch)} tried")
    if text is not None and _DRC is not None and _limit() > 1:
        _ahead(board, text({**kept, **dict(batch)}))
        if len(batch) > 1:
            _ahead(board, text({**kept, **dict(batch[:len(batch) // 2])}))
    lay({**kept, **dict(batch)})
    f = _copper_faults(board, refill=True, items=True)
    if f is None:
        return set()
    counts, finds = f
    if _no_worse(counts, base):
        return set(batch)
    if len(batch) == 1:
        return set()
    # only a fault between two nets is told by its own text; a dangling end or an unconnected item is
    # counted by kind, and a change that rewrites one (its new track now the one named) is no cause:
    # refusing by those let a good SEL0 cut go on the faders. Those are found by halving
    over = {k for k, n in counts.items() if n > base.get(k, 0) and k[0] in BETWEEN_NETS}
    # a fault naming two changes' copper is between them, each clear alone: halving keeps the first
    bad = set()
    for k, u in finds:
        hit = [c for c in batch if uuids(c) & set(u)] if k in over else []
        if len(hit) == 1:
            bad.add(hit[0])
    if bad:
        return _gate_batch(board, lay, kept, [c for c in batch if c not in bad], base, uuids, text=text)
    h = len(batch) // 2
    left = _gate_batch(board, lay, kept, batch[:h], base, uuids, text=text)
    return left | _gate_batch(board, lay, {**kept, **{k: v for k, v in left}}, batch[h:], base, uuids, text=text)


def _copper_faults(board: Path, refill: bool = False, items: bool = False):
    """KiCad's copper findings, each by kind and its own text. A change is kept only when it adds a
    finding the board did not have (_no_worse): a sum let a detour cut through a via stand on the
    headlight, its five shorts paid for by the unconnected items they joined; a count by
    kind let a straightened +3.3V run stand 0.1946 mm off HORN_1 on the control board, a stale fill's
    clearance finding gone in its place."""
    from . import kicad
    key = None
    if _DRC is not None:
        # one board state, one DRC: a gate's base is often the board a step before it was last checked as
        key = _state(board, refill)
        if key in _DRC:
            counts, keyed = _DRC[key]
            return (dict(counts), list(keyed)) if items else dict(counts)
    if key is not None and refill:
        if key not in _AHEAD:
            _begin(board, key)
        found, why = _collect(key)
    elif refill:
        # the pours filled first, on a copy: against the fill the board was saved with, a track moved
        # in a pour's gap reads as a clearance fault the next fill would not leave (snap). The
        # stair and detour gates ran without it and refused every shortcut through a pour (control board)
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory(prefix="pcb-snap-") as td:
            for f in board.parent.glob(board.stem + ".kicad_*"):
                shutil.copy(f, Path(td) / f.name)
            found, why = kicad.drc(Path(td) / board.name, parity=False, refill=True, **({"items": True} if items or key else {}))
    else:
        found, why = kicad.drc(board, parity=False, **({"items": True} if items or key else {}))
    if why:
        return None
    counts, keyed = _keyed(found)
    if key is not None:
        _DRC[key] = (dict(counts), list(keyed))
    return (counts, keyed) if items else counts


def _keyed(found: list) -> tuple[dict, list]:
    # a fault between two nets is told apart by its text, the rest are counted by kind: a moved
    # track end rewrites its own dangling or unconnected finding without adding one
    from collections import Counter
    keyed = [((f[1], f[2] if f[1] in BETWEEN_NETS else ""), f[3] if len(f) > 3 else ()) for f in found if f[1] in COPPER_DRC]
    return dict(Counter(k for k, _u in keyed)), keyed


_DRC: dict | None = None     # board state -> its copper findings, for the length of one cleanup run
_AHEAD: dict = {}            # board state -> (its DRC under way, the scratch folder it runs in)
AHEAD = 2                    # KiCad DRCs at once: the trial asked and the one most likely asked next (PCB_CLEANUP_AHEAD=1: one)


def _state(board: Path, refill: bool, text: str | None = None) -> tuple:
    """The board's state as _DRC files it: its own files by name and bytes; with text, the state
    the board would be in holding that text."""
    import hashlib
    h = hashlib.blake2b(digest_size=16)
    for f in sorted(board.parent.glob(board.stem + ".kicad_*")):
        data = text.encode("utf-8") if text is not None and f.name == board.name else f.read_bytes()
        h.update(f.name.encode() + b"\0" + data + b"\0")
    return (str(board.resolve()), refill, h.hexdigest())


def _begin(board: Path, key: tuple, text: str | None = None) -> None:
    """KiCad's DRC begun on a scratch copy of the board (holding text when given), pours refilled there."""
    import shutil
    import tempfile
    from . import kicad
    while len(_AHEAD) >= _limit():                  # never more at once than the limit: the oldest answers first
        _collect(next(iter(_AHEAD)), keep=True)
    td = tempfile.TemporaryDirectory(prefix="pcb-snap-")
    for f in board.parent.glob(board.stem + ".kicad_*"):
        if text is not None and f.name == board.name:
            (Path(td.name) / f.name).write_text(text, encoding="utf-8")
        else:
            shutil.copy(f, Path(td.name) / f.name)
    _AHEAD[key] = (kicad.drc_begin(Path(td.name) / board.name, parity=False, refill=True, items=True, save=False), td)


def _collect(key: tuple, keep: bool = False):
    """The DRC under way for key, waited for: (found, why); with keep, filed in _DRC instead."""
    run, td = _AHEAD.pop(key)
    try:
        found, why = run.result()
    finally:
        td.cleanup()
    if keep and not why and _DRC is not None:
        counts, keyed = _keyed(found)
        _DRC[key] = (dict(counts), list(keyed))
    return found, why


def _limit() -> int:
    import os
    try:
        return max(1, int(os.environ.get("PCB_CLEANUP_AHEAD", AHEAD)))
    except ValueError:
        return AHEAD


def _ahead(board: Path, text: str) -> None:
    """KiCad's DRC begun now on the board as it would be holding text, beside the trial being waited
    for: when a gate then asks for that state, its answer is here or on its way. Only the state a
    gate will ask for next if things go as they mostly do (a trial refused, the next tried on the
    same board): the answers and their order are the gate's own, two DRCs at once at most. The
    four-layer control board: 304 DRCs one after another, 289 s of cleanup's 403."""
    if _DRC is None or _limit() < 2:
        return
    key = _state(board, True, text)
    if key in _DRC or key in _AHEAD:
        return
    for k in [k for k, (run, _td) in _AHEAD.items() if run.done()]:
        _collect(k, keep=True)
    if len(_AHEAD) < _limit():
        _begin(board, key, text)


def _ahead_end() -> None:
    """Every DRC still under way stopped, its scratch folder gone."""
    for run, td in _AHEAD.values():
        run.end()
        td.cleanup()
    _AHEAD.clear()


def _no_worse(f: dict[tuple[str, str], int] | None, base: dict[tuple[str, str], int]) -> bool:
    return f is not None and all(n <= base.get(k, 0) for k, n in f.items() if k[0] not in ROUND_DRC)


def ground_traced(board: Path) -> float:
    """The mm of ground track `pcb drc` names as traced past its stubs: the top of a 2-layer board,
    every layer on more. KiCad's DRC has no word for it, so the gates ask this too."""
    from . import house
    two = house.copper_layers(board) == 2
    return sum(L for _n, L, _p in house.ground_runs(board, house.STUB, skip_layer="B.Cu" if two else None,
                                                    exempt=house._tap_tracks(board)))


def straighten(board: Path) -> tuple[int, int]:
    """Every staircase straightened that KiCad's DRC lets stand: (straightened, kept as they were).
    All at once first; when that adds a copper fault, one at a time, each kept only if it adds none."""
    import copy
    from . import kicad
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    b = kicad.load(board)
    pads = [(p.x, -p.y, max(p.style.width, p.style.height) / 2, p.style.through, p.side) for c in b.components for p in c.pads]
    vias = [(*_pt(v, "at"), float(sx.get(v, "size")[1]) / 2) for v in doc if isinstance(v, list) and v and v[0] == "via"]
    found = stairs(doc, pads, vias)
    if not found:
        return 0, 0
    # a stair KiCad's DRC refused straight on this same copper is refused again, unasked: the control board's 62,
    # tried one at a time after square as after step 2 and again the next round, 30 s each time
    skip: set = set()
    if _TRIED is not None:
        near = _Near(doc)
        skip = {j for j, st in enumerate(found) if _stair_key(near, st) in _TRIED}
        if len(skip) == len(found):
            return 0, len(found)
    original = board.read_text(encoding="utf-8")
    trial = copy.deepcopy(doc)
    for j, st in enumerate(stairs(trial, pads, vias)):
        if j not in skip:
            _straighten(trial, st)
    found = [st for j, st in enumerate(found) if j not in skip]
    all_text = kicad.dump(trial) + "\n"
    if _DRC is not None and _limit() > 1 and _state(board, True) not in _DRC:
        _ahead(board, original)         # the base, and beside it all at once
        _ahead(board, all_text)
    base = _copper_faults(board, refill=True)
    if base is None:
        return 0, len(found) + len(skip)  # no DRC to check against: change nothing

    wants = [_pt(st[1][0], "start") for st in found]
    read: list = [None, None, None]     # the text last parsed, its tree, the stairs on it

    def one(i: int, text: str) -> str | None:
        """The board text with the i-th stair of the original list straightened, None when it is gone.
        The board is parsed and its stairs found once for a text; each trial is that tree with the one
        stair's own tracks copied and straightened (a parse and a stair hunt per trial were 0.3 s of
        each of the control board's 190)."""
        if read[0] != text:
            cur = sx.parse(text)[0]
            read[:] = [text, cur, stairs(cur, pads, vias)]
        _t, cur, here = read
        # found again by its first step's position
        match = [st for st in here if any(_pt(r, "start") == wants[i] for r in st[1])]
        if not match:
            return None
        a_leg, run, (b, kb), corner = match[0]
        mine = {id(n): _copy(n) for n in ([a_leg[0]] if a_leg else []) + list(run) + [b]}
        doc2 = [mine.get(id(n), n) for n in cur]
        _straighten(doc2, ((mine[id(a_leg[0])], a_leg[1]) if a_leg else None, [mine[id(r)] for r in run], (mine[id(b)], kb), corner))
        return kicad.dump(doc2) + "\n"

    def nxt(i: int, text: str, ready: dict) -> int | None:
        """The first stair from i on still on the board holding text, its trial laid in ready; None past the last."""
        while i < len(found):
            if i not in ready:
                ready[i] = one(i, text)
            if ready[i] is not None:
                return i
            i += 1
        return None

    _ahead(board, all_text)
    ready: dict = {}                    # stair -> its trial on the board as it stands, laid once
    if _DRC is not None and _limit() > 1 and (j := nxt(0, original, ready)) is not None:
        _ahead(board, ready[j])         # if all at once is refused, this is the trial asked next
    board.write_text(all_text, encoding="utf-8")
    after = _copper_faults(board, refill=True)
    if _no_worse(after, base):
        return len(found), len(skip)
    board.write_text(original, encoding="utf-8")
    if BATCH[0]:
        done, kept = _straighten_batch(board, original, found, wants, pads, vias, base)
        return done, kept + len(skip)
    nears: list = [None, None]          # the text read[] holds, its copper as _Near files it
    done, now, i = 0, original, 0
    while (i := nxt(i, now, ready)) is not None:
        _tick(f"{i} of {len(found)} tried one at a time, {done} straightened")
        # most are refused, and the next is then tried on this same board: its DRC runs beside this one
        if _DRC is not None and _limit() > 1:
            _ahead(board, ready[i])
            j = i
            for _ in range(_limit() - 1):           # PCB_CLEANUP_AHEAD=4: the next three
                if (j := nxt(j + 1, now, ready)) is None:
                    break
                _ahead(board, ready[j])
        board.write_text(ready[i], encoding="utf-8")
        f = _copper_faults(board, refill=True)
        if _no_worse(f, base):
            done += 1
            now, ready = ready[i], {}
        else:
            board.write_text(now, encoding="utf-8")
            if _TRIED is not None and read[0] == now:
                # filed against the copper it was refused on: the board as it stood, the ones kept before it
                if nears[0] != now:
                    nears[:] = [now, _Near(read[1])]
                match = [st for st in read[2] if any(_pt(r, "start") == wants[i] for r in st[1])]
                if match:
                    _TRIED.add(_stair_key(nears[1], match[0]))
        i += 1
    return done, len(found) - done + len(skip)


def _stair_key(near, st) -> tuple:
    """A stair as straighten finds it, by its copper, the shape it would be laid as and the copper around them."""
    a_leg, run, (b, kb), corner = st
    own = ([a_leg[0]] if a_leg else []) + list(run) + [b]
    if isinstance(corner, list):
        pts = corner
    elif corner:
        pts = ([_pt(*a_leg)] if a_leg else []) + [corner, _pt(b, kb)]
    else:
        pts = [_pt(*a_leg), _pt(b, kb)]
    return near.key(own, pts)


BATCH = [False]    # pcb cleanup --batch: the staircases all at once refused are gated as the detours are


def _straighten_batch(board: Path, original: str, found: list, wants: list, pads, vias, base) -> tuple[int, int]:
    """straighten's second way through the stairs all at once was refused for (pcb cleanup --batch): gated
    together as the detours are (_gate_batch) -- a stair whose own copper KiCad names in a new fault
    between nets is refused, a fault naming none halves the batch -- where the default tries each alone
    on the ones kept before it. A few DRCs for the four-layer control board's 65 stairs instead of 65. The board
    written has passed KiCad's DRC against the same base either way; which stairs stand can differ
    where two changes meet, so it is a flag, not the default."""
    import uuid
    from . import kicad
    cur = sx.parse(original)[0]
    here = stairs(cur, pads, vias)
    by = {}
    for i, w in enumerate(wants):
        m = [st for st in here if any(_pt(r, "start") == w for r in st[1])]
        if m:
            by[i] = m[0]
    uid = lambda n: str(sx.get(n, "uuid")[1]) if sx.get(n, "uuid") is not None else ""
    ids: dict = {}                      # stair -> the uuids of the copper its straightening moves or lays

    def text(trial: dict) -> str:
        own = lambda i: ([by[i][0][0]] if by[i][0] else []) + list(by[i][1]) + [by[i][2][0]]
        mine = {id(n): _copy(n) for i in trial for n in own(i)}
        doc2 = [mine.get(id(n), n) for n in cur]
        for i in sorted(trial):
            a_leg, run, (b, kb), corner = by[i]
            had = {id(n) for n in doc2}
            _straighten(doc2, ((mine[id(a_leg[0])], a_leg[1]) if a_leg else None, [mine[id(r)] for r in run], (mine[id(b)], kb), corner))
            new = [n for n in doc2 if id(n) not in had]
            for k, n in enumerate(new):                 # the same uuid every time this stair is laid: a fault names it
                if sx.get(n, "uuid") is not None:
                    u = sx.get(n, "uuid")
                    u[1] = type(u[1])(str(uuid.uuid5(uuid.NAMESPACE_OID, f"stair:{uid(run[0])}:{k}")))
            ids[i] = {uid(mine[id(n)]) for n in own(i)} | {uid(n) for n in new}
        return kicad.dump(doc2) + "\n"

    lay = lambda trial: board.write_text(text(trial), encoding="utf-8")
    ok = _gate_batch(board, lay, {}, [(i, 0) for i in sorted(by)], base, lambda c: ids.get(c[0], set()), text=text)
    if ok:
        lay(dict(ok))
    else:
        board.write_text(original, encoding="utf-8")
    return len(ok), len(found) - len(ok)


def _in_copper(s, pt, w: float = 0.0) -> bool:
    """pt within track s's copper, or within w/2 of it: a track end there touches s."""
    (ax, ay), (bx, by) = _pt(s, "start"), _pt(s, "end")
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2))
    return math.hypot(ax + t * dx - pt[0], ay + t * dy - pt[1]) < (float(sx.get(s, "width")[1]) + w) / 2


def _on(s, pt) -> bool:
    (ax, ay), (bx, by) = _pt(s, "start"), _pt(s, "end")
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return False
    t = ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2
    if t <= 0.001 or t >= 0.999:
        return False
    return math.hypot(ax + t * dx - pt[0], ay + t * dy - pt[1]) < TOL


# KiCad's Python measures and says (pcbnew: exact pad shapes, KiCad's own
# connectivity); this file writes. An end is attached when an item connected
# to it on its layer has an anchor exactly there, as CONNECTIVITY_DATA::
# GetConnectedItemsAtAnchor decides (its type list has no Python binding).
# No fix it offers turns a track off 0, 45 or 90 degrees (the
# control board's routed-12 came out of snap with 62 tracks bent, HORN 3.6 degrees over
# 17 mm): a via moves onto the ends, or a joint slides where every track at it
# stays on its angle, or a leg of 90s and 45s runs on into the anchor; when
# none clears, the end stays loose and is named.
_SNAP = r'''import sys, json, math, time, pcbnew
board, mode = sys.argv[1], sys.argv[2]
_t0 = [time.monotonic()]


def tick(stage, i, n):
    """A PROGRESS: line every 20 s at most, for the parent to say (the faders' snap ran 4-5 min silent,
    and builders kill a step silent 5 min)."""
    now = time.monotonic()
    if now - _t0[0] >= 20:
        _t0[0] = now
        print(f"PROGRESS:{mode} {stage}: {i} of {n}", flush=True)


b = pcbnew.LoadBoard(board)
b.BuildConnectivity()
cn = b.GetConnectivity()
mm = pcbnew.ToMM
ERR = pcbnew.FromMM(0.002)
TOL = pcbnew.FromMM(0.005)
LEFT = 1e7                                  # nm^2, 0.00001 mm^2: copper a change adds outside what is there
NEAR = pcbnew.FromMM(0.5)                   # judge's reach past the new copper's box into what is there
ANG = 0.1                                   # degrees: on 0, 45 or 90
TRACK = (pcbnew.PCB_TRACE_T, pcbnew.PCB_ARC_T)
V = pcbnew.VECTOR2I


def on_angle(a, e):
    dx, dy = e[0] - a[0], e[1] - a[1]
    if dx == 0 and dy == 0:
        return True
    d = math.degrees(math.atan2(dy, dx)) % 45
    return min(d, 45 - d) < ANG


MIN = pcbnew.FromMM(0.025)                  # no piece shorter (SLIVER)


def shapes(A, B):
    """A to B in 90s and 45s: straight when it is on its angle, else the two Ls and the two one-45 shapes;
    none with a piece under MIN."""
    if on_angle(A, B):
        out = [[A, B]]
    else:
        dx, dy = B[0] - A[0], B[1] - A[1]
        d = min(abs(dx), abs(dy))
        sx_, sy_ = int(math.copysign(d, dx)), int(math.copysign(d, dy))
        out = [[A, (B[0], A[1]), B], [A, (A[0], B[1]), B], [A, (A[0] + sx_, A[1] + sy_), B], [A, (B[0] - sx_, B[1] - sy_), B]]
    out = [[p for k, p in enumerate(s) if k == 0 or p != s[k - 1]] for s in out]
    return [s for s in out if all(math.dist(u, w) >= MIN for u, w in zip(s, s[1:]))]


def nearest_on_angle(a, e):
    """The point on a 0, 45 or 90 degree line from a nearest e, in nanometres; None at a itself."""
    best = None
    for k in range(8):
        ux, uy = math.cos(math.radians(45 * k)), math.sin(math.radians(45 * k))
        t = (e[0] - a[0]) * ux + (e[1] - a[1]) * uy
        if t <= 0:
            continue
        q = (a[0] + round(t * ux), a[1] + round(t * uy))
        if k % 2:                            # a 45: equal legs, to the nanometre
            d = round(t / math.sqrt(2))
            q = (a[0] + int(math.copysign(d, ux)), a[1] + int(math.copysign(d, uy)))
        if best is None or math.dist(q, e) < math.dist(best, e):
            best = q
    return best


def anchors(it):
    if it.Type() in TRACK:
        return [it.GetStart(), it.GetEnd()]
    return [it.GetPosition()]


def poly(it, lay, err):
    ps = pcbnew.SHAPE_POLY_SET()
    it.TransformShapeToPolygon(ps, lay, 0, ERR, err)
    return ps


def what(o):
    if o.Type() == pcbnew.PCB_PAD_T:
        return "pad " + o.GetParentFootprint().GetReference() + "." + o.GetNumber()
    return "via" if o.Type() == pcbnew.PCB_VIA_T else "track end"


def interior(o, p):
    """p on o's centre line, clear of its ends: a T with no joint."""
    a, e = o.GetStart(), o.GetEnd()
    dx, dy = e.x - a.x, e.y - a.y
    L2 = dx * dx + dy * dy
    if not L2:
        return False
    t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / L2
    if t <= 0.001 or t >= 0.999:
        return False
    fx, fy = a.x + t * dx, a.y + t * dy
    return (fx - p.x) ** 2 + (fy - p.y) ** 2 < TOL * TOL


def piece(like, lay, p, q):
    s = pcbnew.PCB_TRACK(b)
    s.SetStart(V(*p))
    s.SetEnd(V(*q))
    s.SetWidth(like.GetWidth())
    s.SetLayer(lay)
    s.SetNetCode(like.GetNetCode())
    return s


def lname(lay):
    return pcbnew.LayerName(lay) if hasattr(pcbnew, "LayerName") else b.GetLayerName(lay)


RANK = {pcbnew.PCB_PAD_T: 0, pcbnew.PCB_VIA_T: 1, pcbnew.PCB_TRACE_T: 2, pcbnew.PCB_ARC_T: 3}


def stable(items):
    """Connected items in one order every run: GetConnectedItems hands them in pointer order, so an end
    on a pad and a track end at one point sat on either, and its fix read inside or not, run to run
    (faders). A pad first, then a via, then copper, then by place and uuid."""
    def key(o):
        p = o.GetPosition()
        return (RANK.get(o.Type(), 9), p.x, p.y, o.m_Uuid.AsString())
    return sorted(items, key=key)


def ref(t):
    """A track as the writer finds it: its layer and ends (a uuid pcbnew could not read, it replaces)."""
    s, e = t.GetStart(), t.GetEnd()
    return {"layer": lname(t.GetLayer()), "a": [mm(s.x), mm(s.y)], "b": [mm(e.x), mm(e.y)]}


zones = list(b.Zones())
tracks = [x for x in b.GetTracks() if x.Type() in TRACK]
others = [x for x in b.GetTracks()] + [x for x in b.GetPads()]
at_end = {}                                 # (layer, x, y) -> the tracks with an end there
for t in tracks:
    for p in (t.GetStart(), t.GetEnd()):
        at_end.setdefault((t.GetLayer(), p.x, p.y), []).append(t)


def judge(new, have_items, lays, net):
    """(inside, clear) for new copper: inside when it adds no area outside have_items' copper on its layers;
    clear when it is inside, or touches no other net's track, via or pad by the larger clearance."""
    inside = True
    for lay in lays:
        mine = [n for n in new if n.IsOnLayer(lay)]
        if not mine:
            continue
        add = pcbnew.SHAPE_POLY_SET()
        for n in mine:
            add.BooleanAdd(poly(n, lay, pcbnew.ERROR_INSIDE))
        # only the copper near the new: a ground track's connected items are its whole net, and adding them
        # one by one was 116 of square's 120 s on the faders-b; what lies off add's box takes nothing off it
        box = add.BBox()
        box.Inflate(NEAR)
        have = pcbnew.SHAPE_POLY_SET()
        for h in have_items:
            if h.IsOnLayer(lay) and h.GetBoundingBox().Intersects(box):
                have.BooleanAdd(poly(h, lay, pcbnew.ERROR_OUTSIDE))
        add.BooleanSubtract(have)
        inside = inside and add.Area() < LEFT
    clear = inside or not any(
        x.GetNetCode() != net and x.IsOnLayer(lay) and n.IsOnLayer(lay)
        and n.GetEffectiveShape(lay).Collide(x.GetEffectiveShape(lay), max(n.GetOwnClearance(lay), x.GetOwnClearance(lay)))
        for n in new for x in others for lay in lays)
    return inside, clear



def xy(p):
    return [mm(p[0]), mm(p[1])]


def slide(lay, p, a):
    """The joint at p moved onto a, when every track ending at p stays on its angle: (moves, new copper) or None."""
    new = []
    for t in at_end.get((lay, p[0], p[1]), []):
        s, e = (t.GetStart(), t.GetEnd())
        far = (e.x, e.y) if (s.x, s.y) == p else (s.x, s.y)
        if far == a:
            continue                         # a track from the anchor to the joint: a point once moved, dropped
        if not on_angle(far, a) or math.dist(far, a) < MIN:
            return None
        new.append(piece(t, lay, far, a))
    return [{"layer": lname(lay), "at": xy(p), "to": xy(a)}], new


def legs(like, lay, p, a, o):
    """The leg shapes from p into a, each (legs, inside, clear), the ones inside the copper there first, shortest next."""
    out = []
    have = [o] + at_end.get((lay, p[0], p[1]), [])
    for pts in shapes(p, a):
        new = [piece(like, lay, u, w) for u, w in zip(pts, pts[1:])]
        inside, clear = judge(new, have, [lay], like.GetNetCode())
        L = sum(math.dist(u, w) for u, w in zip(pts, pts[1:]))
        out.append((not inside, L, {"legs": [{"layer": lname(lay), "like": ref(like), "pts": [xy(q) for q in pts]}],
                                    "inside": inside, "clear": clear}))
    out.sort(key=lambda r: r[:2])
    return [r[2] for r in out]


def joint_fixes(t, lay, p, o, a):
    """Every way onto the anchor a for the joint p, best first: the joint slid, then the legs."""
    fixes = []
    sl = slide(lay, p, a)
    if sl is not None:
        moves, new = sl
        inside, clear = judge(new, [o] + at_end.get((lay, p[0], p[1]), []), [lay], t.GetNetCode())
        fixes.append({"moves": moves, "inside": inside, "clear": clear})
    return fixes + legs(t, lay, p, a, o)


def via_fixes(v, joints):
    """The via moved onto its loose ends: every track end in its copper, on any layer, onto one point q,
    each track staying on its angle. One fix per q that works."""
    c = v.GetPosition()
    cu = list(v.GetLayerSet().CuStack())
    try:
        r = max(v.GetWidth(l) for l in cu) // 2
    except TypeError:
        r = v.GetWidth() // 2
    ends = []
    for t in tracks:
        if t.GetNetCode() != v.GetNetCode() or not v.IsOnLayer(t.GetLayer()):
            continue
        for p, far in ((t.GetStart(), t.GetEnd()), (t.GetEnd(), t.GetStart())):
            if (p.x - c.x) ** 2 + (p.y - c.y) ** 2 <= r * r:
                ends.append((t, (p.x, p.y), (far.x, far.y)))
    out = []
    for q in dict.fromkeys(p for _l, p in joints):
        if any(p != q and (not on_angle(far, q) or math.dist(far, q) < MIN) for _t, p, far in ends):
            continue
        nv = pcbnew.PCB_VIA(v)
        nv.SetPosition(V(*q))
        new = [nv] + [piece(t, t.GetLayer(), far, q) for t, p, far in ends if p != q]
        _inside, clear = judge(new, [v] + [t for t, _p, _f in ends], cu, v.GetNetCode())
        moves = [{"layer": lname(t.GetLayer()), "at": xy(p), "to": xy(q)} for t, p, _f in ends if p != q]
        out.append({"via": {"at": xy((c.x, c.y)), "to": xy(q)}, "moves": list({json.dumps(m): m for m in moves}.values()),
                    "inside": False, "clear": clear})
    return out


BEND = pcbnew.FromMM(1.5)                   # how far square may slide a bend along its track


def bends(t, lay, A, B):
    """Track t from A to B: the joint at A slid along the one other track there (on its own angle) until
    t from it to B is on 0, 45 or 90 -- how a hand fixes a run into a pad, where an L or a 45 laid between
    A and B hooks past the centre and back (J5's pins on the control board). Each (moves, new copper), the
    shortest slide first."""
    there = [o for o in at_end.get((lay, A[0], A[1]), []) if o is not t]
    if len(there) != 1 or any(o.HitTest(V(*A), 0) for o in others
                              if o.Type() in (pcbnew.PCB_VIA_T, pcbnew.PCB_PAD_T) and o.IsOnLayer(lay)):
        return []
    c = there[0]
    s, e = c.GetStart(), c.GetEnd()
    F = (e.x, e.y) if (s.x, s.y) == A else (s.x, s.y)
    if not on_angle(F, A):
        return []
    ux, uy = A[0] - F[0], A[1] - F[1]
    out = []
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        den = ux * dy - uy * dx
        if den == 0:
            continue
        r = ((B[0] - F[0]) * dy - (B[1] - F[1]) * dx) / den
        q = (F[0] + round(r * ux), F[1] + round(r * uy))
        if r <= 0 or math.dist(q, A) > BEND or math.dist(F, q) < MIN or math.dist(q, B) < MIN or not on_angle(q, B):
            continue
        out.append((math.dist(q, A), q))
    fixes = []
    for _d, q in sorted(out):
        new = [piece(c, lay, F, q), piece(t, lay, q, B)]
        inside, clear = judge(new, [t, c], [lay], t.GetNetCode())
        fixes.append({"moves": [{"layer": lname(lay), "at": xy(A), "to": xy(q)}], "inside": inside, "clear": clear})
    return fixes


def square():
    """Every unlocked track off 0, 45 or 90 degrees, with the ways to lay it again: a bend slid first, then
    the shapes between its own ends."""
    out = []
    for i, t in enumerate(tracks):
        tick("tracks looked at for an angle", i, len(tracks))
        if t.Type() != pcbnew.PCB_TRACE_T or t.IsLocked():
            continue
        s, e = t.GetStart(), t.GetEnd()
        A, B = (s.x, s.y), (e.x, e.y)
        if A == B or on_angle(A, B):
            continue
        lay = t.GetLayer()
        have = [t] + stable(o for o in cn.GetConnectedItems(t) if o.IsOnLayer(lay)
                            and o.Type() in TRACK + (pcbnew.PCB_VIA_T, pcbnew.PCB_PAD_T))
        fixes = []
        for pts in shapes(A, B):
            new = [piece(t, lay, u, w) for u, w in zip(pts, pts[1:])]
            inside, clear = judge(new, have, [lay], t.GetNetCode())
            L = sum(math.dist(u, w) for u, w in zip(pts, pts[1:]))
            fixes.append((not inside, L, {"drop": [ref(t)],
                                          "legs": [{"layer": lname(lay), "like": ref(t), "pts": [xy(q) for q in pts]}],
                                          "inside": inside, "clear": clear}))
        fixes.sort(key=lambda r: r[:2])
        fixes = [f[2] for f in fixes]
        # no shape inside the copper there: the end in an anchor's copper pulled back onto the 0/45/90 line
        # from the other end, still in that copper -- loose by overlap, which KiCad counts connected and snap
        # names -- or, a crumb shorter than a sliver, gone, when the other end is in that copper already.
        # Before any L that leaves the copper: 7 um loose in C21's pad beats a 1.2 mm detour (NRST)
        back = []
        for end, far in ((B, A), (A, B)):
            if any(f["inside"] for f in fixes) or back:
                break
            anchor = next((o for o in have[1:] if o.Type() in (pcbnew.PCB_PAD_T, pcbnew.PCB_VIA_T)
                           and o.HitTest(V(*end), 0)), None)
            if anchor is None:
                continue
            if math.dist(A, B) < MIN:
                if anchor.HitTest(V(*far), 0):
                    back.append({"drop": [ref(t)], "inside": True, "clear": True})
                continue
            q = nearest_on_angle(far, end)
            if q is None or math.dist(far, q) < MIN or not anchor.HitTest(V(*q), 0):
                continue
            new = [piece(t, lay, far, q)]
            inside, clear = judge(new, have, [lay], t.GetNetCode())
            back.append({"drop": [ref(t)], "legs": [{"layer": lname(lay), "like": ref(t), "pts": [xy(far), xy(q)]}],
                         "inside": inside, "clear": clear})
        k = sum(1 for f in fixes if f["inside"])
        fixes = bends(t, lay, A, B) + bends(t, lay, B, A) + fixes[:k] + back + fixes[k:]
        out.append({"net": t.GetNetname(), "layer": lname(lay), "at": xy(A), "to": xy(B), "what": "off its angle",
                    "fixes": fixes})
    return out


if mode == "square":
    print("JSON:" + json.dumps({"entries": square()}))
    sys.exit(0)
if mode == "check+square":                  # square's plan, then the anchor check, on one board read: nothing here changes it
    print("SQUARE:" + json.dumps({"entries": square()}), flush=True)
    mode = "check"

out = {"attached": 0, "poured": 0, "entries": [], "splits": [], "left": [], "dangling": []}
by_via, seen = {}, set()
for i, t in enumerate(tracks):
    tick("track ends looked at", 2 * i, 2 * len(tracks))
    lay = t.GetLayer()
    me = t.m_Uuid.AsString()
    # in the order KiCad hands them; put in stable()'s order only for an end that is planned, where the first
    # match counts: most ends are attached, any() asks no order, and the sort with its uuid strings was 2.8 s
    # of the 4.7 a plan or a check took on the faders-b's 1764 tracks
    near = [o for o in cn.GetConnectedItems(t) if o.IsOnLayer(lay)
            and o.Type() in TRACK + (pcbnew.PCB_VIA_T, pcbnew.PCB_PAD_T) and o.m_Uuid.AsString() != me]
    ordered = False
    for k, p in (("start", t.GetStart()), ("end", t.GetEnd())):
        if any(a.x == p.x and a.y == p.y for o in near for a in anchors(o)):
            out["attached"] += 1
            continue
        where = [t.GetNetname(), mm(p.x), mm(p.y), lname(lay)]
        # hanging as CN_ANCHOR::IsDangling decides it, written out: KiCad's own call reads every end of a
        # one-pad net hanging, for it builds no cluster there
        if not any(o.HitTest(p, t.GetWidth() // 2) for o in near):
            if any(z.HitTestFilledArea(lay, p, 0) for z in zones if z.GetNetCode() == t.GetNetCode() and z.IsOnLayer(lay)):
                out["poured"] += 1
            else:
                out["dangling"].append(where)
            continue
        if mode == "check":
            out["left"].append(where + [""])
            continue
        if (lay, p.x, p.y) in seen:          # a joint of two loose ends: one entry
            continue
        seen.add((lay, p.x, p.y))
        if not ordered:
            near, ordered = stable(near), True
        # the nearest anchor of the copper holding this end: KiCad's anchor, not its overlap
        tee = next((o for o in near if o.Type() == pcbnew.PCB_TRACE_T and interior(o, p)), None)
        if tee is not None:
            out["splits"].append({"layer": where[3], "net": where[0], "at": [mm(p.x), mm(p.y)]})
            continue
        cands = []
        for o in near:
            if not o.HitTest(p, 0):
                continue
            for a in anchors(o):
                d2 = (a.x - p.x) ** 2 + (a.y - p.y) ** 2
                # another track's end only when it is under this end's copper: moved to that track's
                # far end, this track would be laid along it twice
                if o.Type() in TRACK and d2 > (o.GetWidth() / 2) ** 2:
                    continue
                cands.append((d2, a.x, a.y, o))
        cands.sort(key=lambda c: c[0])     # stable: a tie keeps near's order, the pad first
        if not cands:
            out["left"].append(where + ["on copper with no anchor in reach"])
            continue
        _d, ax, ay, o = cands[0]
        fixes = joint_fixes(t, lay, (p.x, p.y), o, (ax, ay))
        if o.Type() == pcbnew.PCB_VIA_T:
            # every loose end in one via is one entry: the via moved serves them all, or each its own way
            e = by_via.setdefault(o.m_Uuid.AsString(), {"via": o, "joints": [], "each": []})
            e["joints"].append((lay, (p.x, p.y)))
            e["each"].append((where, fixes))
            continue
        out["entries"].append({"net": where[0], "layer": where[3], "at": where[1:3], "to": [mm(ax), mm(ay)],
                               "what": what(o), "fixes": fixes})
for i, e in enumerate(by_via.values()):
    tick("vias with loose ends planned", i, len(by_via))
    (where, _f), *_ = e["each"]
    fixes = via_fixes(e["via"], e["joints"])
    # or each joint its own way: the first of its fixes inside the copper there, else its first
    each = [next((f for f in fx if f["inside"]), fx[0] if fx else None) for _w, fx in e["each"]]
    if all(each):
        fixes.append({"moves": [m for f in each for m in f.get("moves", [])], "legs": [g for f in each for g in f.get("legs", [])],
                      "inside": all(f["inside"] for f in each), "clear": all(f["clear"] for f in each)})
    c = e["via"].GetPosition()
    out["entries"].append({"net": where[0], "layer": where[3], "at": where[1:3], "to": [mm(c.x), mm(c.y)],
                           "what": "via", "fixes": fixes})
print("JSON:" + json.dumps(out))
'''


_PLANS: dict = {}    # the board's state -> square's plan, made beside the anchor check that came before it


def _anchors(board: Path, mode: str) -> dict | None:
    """KiCad's Python on the board: mode plan, check or square. check+square is the check, with square's
    plan for the same board filed for the square() that follows (one start, read and connectivity build
    of KiCad less a round: 1-3 s on the faders-b)."""
    from . import kicad
    if mode == "square":
        got = _PLANS.pop(_state(board, False), None)
        _PLANS.clear()
        if got is not None:
            return got
    py = kicad.kicad_python()
    if py is None:
        return None
    # read as it runs: the script's PROGRESS: lines said with the clock, its JSON: line kept
    proc = subprocess.Popen([str(py), "-c", _SNAP, str(kicad.for_kicad_python(board)), mode], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, env=kicad.kicad_env())
    import threading
    timer = threading.Timer(900, proc.kill)
    timer.start()
    lines, line, sq = [], None, None
    try:
        for raw in proc.stdout:
            raw = raw.rstrip("\n")
            if raw.startswith("PROGRESS:"):
                _say(f"    {_STEP[0] or 'snap'}: KiCad's Python, {raw[9:]}")
            elif raw.startswith("SQUARE:"):
                sq = raw
            elif raw.startswith("JSON:"):
                line = raw
            else:
                lines.append(raw)
        proc.wait()
    finally:
        timer.cancel()
    if line is None:
        raise SystemExit("cleanup snap: KiCad's Python failed reading the board:\n  "
                         + "\n  ".join("\n".join(lines).strip().splitlines()[-8:]))
    if sq is not None:
        _PLANS.clear()
        _PLANS[_state(board, False)] = json.loads(sq[7:])
    return json.loads(line[5:])


def _apply(text: str, fixes: list, splits: list = (), board_name: str = "") -> str:
    """The fixes written: segments dropped, vias moved, every end at a move's point moved, legs laid as
    copies of their like; tracks split at a T; then any track left a point goes."""
    from . import kicad
    return kicad.dump(_apply_doc(text, sx.parse(text)[0], fixes, splits, board_name)) + "\n"


def _apply_doc(text: str, doc: list, fixes: list, splits: list = (), board_name: str = "") -> list:
    """_apply on doc, text's own tree (parsed or a _copy of it), changed in place and returned."""
    fold, finish = _applier(text, board_name)
    return finish(fold(doc, fixes), splits)


def _applier(text: str, board_name: str = ""):
    """_apply's two halves on a tree of text's, sharing one uuid source: fold(doc, fixes) lays the
    fixes in turn, finish(doc, splits) splits the Ts and takes the points off. Each changes doc in
    place and returns it; fold(fold(d, a), b) is fold(d, a + b)."""
    import copy
    from . import kicad
    near = lambda a, b: abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6
    import hashlib
    import re
    # seeded by the board's text, never a uuid the board already has: seeded by its length alone, a
    # later round dealt the same uuids again, two tracks shared one, and a loop leg's drop
    # took its twin too -- U1.3's only run to C1 (svf)
    taken = set(re.findall(r'\(uuid "?([0-9a-fA-F-]{36})', text))
    seq = kicad._Ids(f"snap:{board_name}:{hashlib.sha1(text.encode()).hexdigest()}")

    def ids():
        u = seq()
        while str(u) in taken:
            u = seq()
        taken.add(str(u))
        return u

    def find(segs, r):
        return next((n for n in segs if str(sx.get(n, "layer")[1]) == r["layer"]
                     and {tuple(map(lambda v: round(v, 6), _pt(n, k))) for k in ("start", "end")}
                     == {tuple(map(lambda v: round(v, 6), r[k])) for k in ("a", "b")}), None)

    def fold(doc, fixes):
        # the tracks indexed by layer and ends, kept as the fixes change them: a search of every track for
        # each leg's template, drop and move was most of a fold, and the faders-b's snap folds 145 fixes a trial
        r6 = lambda p: (round(p[0], 6), round(p[1], 6))
        by_ends: dict = defaultdict(list)            # (layer, {its two ends}) -> tracks, as find matches them
        by_end: dict = defaultdict(list)             # (layer, an end) -> [track, start|end]

        def add(n):
            lay = str(sx.get(n, "layer")[1])
            by_ends[(lay, frozenset(r6(_pt(n, k)) for k in ("start", "end")))].append(n)
            for k in ("start", "end"):
                by_end[(lay, *r6(_pt(n, k)))].append((n, k))

        def gone(n):                                 # by identity: two tracks can read alike
            lay = str(sx.get(n, "layer")[1])
            key = (lay, frozenset(r6(_pt(n, k)) for k in ("start", "end")))
            by_ends[key] = [o for o in by_ends[key] if o is not n]
            for k in ("start", "end"):
                key = (lay, *r6(_pt(n, k)))
                by_end[key] = [(o, ko) for o, ko in by_end[key] if o is not n]

        def find_in(r):
            got = by_ends.get((r["layer"], frozenset(r6(r[k]) for k in ("a", "b"))), [])
            if len(got) < 2:
                return got[0] if got else None
            return find([n for n in doc if isinstance(n, list) and n and n[0] == "segment"], r)   # first in the file

        for n in doc:
            if isinstance(n, list) and n and n[0] == "segment":
                add(n)
        for f in fixes:
            templates = [find_in(g["like"]) for g in f.get("legs", [])]
            for r in f.get("drop", []):
                n = find_in(r)
                if n is not None:
                    doc.remove(n)
                    gone(n)
            if f.get("via"):
                for n in doc:
                    if isinstance(n, list) and n and n[0] == "via" and near(_pt(n, "at"), f["via"]["at"]):
                        sx.get(n, "at")[1:3] = [_num(f["via"]["to"][0]), _num(f["via"]["to"][1])]
                        break
            for m in f.get("moves", []):
                x, y = r6(m["at"])
                hit = [(sg, k) for dx in (-1e-6, 0, 1e-6) for dy in (-1e-6, 0, 1e-6)
                       for sg, k in by_end.get((m["layer"], round(x + dx, 6), round(y + dy, 6)), [])
                       if near(_pt(sg, k), m["at"])]
                for sg in list(dict.fromkeys(id(sg) for sg, _k in hit)):
                    sg = next(s_ for s_, _k in hit if id(s_) == sg)
                    gone(sg)
                    for k in ("start", "end"):
                        if near(_pt(sg, k), m["at"]):
                            sx.get(sg, k)[1:3] = [_num(m["to"][0]), _num(m["to"][1])]
                    add(sg)
            for g, tmpl in zip(f.get("legs", []), templates):
                if tmpl is None:
                    continue
                at = doc.index(tmpl) + 1 if tmpl in doc else len(doc)
                for k, (p, q) in enumerate(zip(g["pts"], g["pts"][1:])):
                    n = copy.deepcopy(tmpl)
                    for key in ("locked",):
                        while sx.get(n, key) is not None:
                            n.remove(sx.get(n, key))
                    sx.get(n, "start")[1:3] = [_num(p[0]), _num(p[1])]
                    sx.get(n, "end")[1:3] = [_num(q[0]), _num(q[1])]
                    sx.get(n, "uuid")[1] = ids()
                    doc.insert(at + k, n)
                    add(n)
        return doc

    def finish(doc, splits):
        for sp in splits:
            at = tuple(sp["at"])
            sg = next((n for n in doc if isinstance(n, list) and n and n[0] == "segment"
                       and str(sx.get(n, "layer")[1]) == sp["layer"] and _on(n, at)), None)
            if sg is None:
                continue
            two = copy.deepcopy(sg)
            sx.get(two, "uuid")[1] = ids()
            sx.get(sg, "end")[1:3] = [_num(at[0]), _num(at[1])]
            sx.get(two, "start")[1:3] = [_num(at[0]), _num(at[1])]
            doc.insert(doc.index(sg) + 1, two)
        # a short track whose far end was moved onto its near one is now a point: KiCad draws it
        # as a dot and DRC calls it a via in the pad (the control board's U1.31); it joins nothing
        doc[:] = [n for n in doc if not (isinstance(n, list) and n and n[0] == "segment"
                                         and near(_pt(n, "start"), _pt(n, "end")))]
        return doc

    return fold, finish


def _copy(n):
    """A parsed tree copied, its lists new and its atoms (immutable) shared: a parse without the parsing."""
    return [_copy(c) if isinstance(c, list) else c for c in n]


def _ground_copper(doc) -> tuple:
    """What ground_traced reads off the copper: every ground track and every via, whole but for its uuid
    (a split's new half is dealt the next uuid, which shifts with every leg laid before it), in file
    order. Two boards alike in this and in their footprints trace the same ground."""
    from . import house
    table, _names = house._net_names(sx, doc)
    return tuple(repr([c for c in n if not (isinstance(c, list) and c and c[0] == "uuid")]) for n in doc
                 if isinstance(n, list) and n and (n[0] == "via" or n[0] in ("segment", "arc")
                                                   and house.GROUND.match(house._net_of(n, sx, table) or "")))


def _gate(board: Path, entries: list, splits: list = ()) -> tuple[list, list]:
    """Each entry's first fix that stands: one inside the copper there is written as it is; one that
    leaves it, only when pcbnew found it clear of other nets, and kept only if KiCad's DRC then finds
    no kind of copper fault grown, each entry's fixes tried in turn, the entries gated together
    (_settle). (done, left) as entries."""
    from . import kicad
    original = board.read_text(encoding="utf-8")
    name = board.name
    tree0 = sx.parse(original)[0]                   # parsed once; each board laid from a copy (_copy), not a parse
    apply = lambda fixes: kicad.dump(_apply_doc(original, _copy(tree0), fixes, splits, name)) + "\n"
    viable = [(e, [f for f in e["fixes"] if f["inside"] or f["clear"]]) for e in entries]
    left = [e for e, fx in viable if not fx]
    viable = [(e, fx) for e, fx in viable if fx]
    safe = [(e, fx[0]) for e, fx in viable if fx[0]["inside"]]
    tried = [(e, fx) for e, fx in viable if not fx[0]["inside"]]
    near, keys = None, {}
    if tried and _TRIED is not None:
        # an entry every fix of which KiCad's DRC refused on this same copper is refused again, unasked
        near = _Near(tree0)
        keys = {id(e): near.entry(e) for e, _fx in tried}
        left += [e for e, _fx in tried if keys[id(e)] in _TRIED]
        tried = [(e, fx) for e, fx in tried if keys[id(e)] not in _TRIED]
    done = list(safe)
    texts: dict = {}

    def text(picks):                                # the board with these fixes; the last few sets of picks kept
        k = tuple(id(f) for _e, f in picks)
        if k not in texts:
            texts[k] = apply([f for _e, f in picks])
            while len(texts) > 4:
                del texts[next(iter(texts))]
        return texts[k]
    lay = lambda picks: board.write_text(text(picks), encoding="utf-8")
    if tried:
        if _DRC is not None and _limit() > 1 and _state(board, True) not in _DRC:
            _ahead(board, original)                 # the base, and beside it the first trial
            _ahead(board, text(done + [(e, fx[0]) for e, fx in tried]))
        base = _copper_faults(board, refill=True)
        if base is None:                            # no DRC to confirm against: the fixes inside the old copper only
            left += [e for e, _fx in tried]
        else:
            done = _settle(board, lay, done, tried, base, text=text)
            took = {id(e) for e, _f in done}
            left += [e for e, _fx in tried if id(e) not in took]
            if _TRIED is not None:
                _TRIED.update(keys[id(e)] for e, _fx in tried if id(e) not in took)
    lay(done)
    # a fix inside the old copper skips KiCad's DRC, and traced ground is no DRC finding: a fix that
    # traces ground past its stub is left as it was (svf run 5, row 25: snap's leg into U1.11's via
    # became 1.7 mm of top GND that drc named after cleanup)
    if done:
        lay([])
        g0 = ground_traced(board)
        lay(done)
        if ground_traced(board) > g0 + 1e-6:
            # one by one, in order; a fix that leaves the ground copper as the ones kept had it traces what they
            # traced, under g0, and is kept unmeasured: the faders-b's square measured 101 fixes, 1 s each.
            # The kept ones stay folded into one tree, each trial that tree and one fix more: laid again from the
            # start each time, the 101 cost a quadratic of segment searches
            fold, finish = _applier(original, name)
            folded = _copy(tree0)
            # the fix is folded into the one tree where it stands, no copy: a refusal is rare, and then the kept
            # ones are folded again from the start. finish changes a tree's tracks only where it splits one, so
            # with no splits it is handed the tree's list alone (two copies of the faders-b's tree a fix were 12
            # of square's 29 s)
            view = lambda tree: finish(_copy(tree) if splits else list(tree), splits)
            keep, have = [], _ground_copper(view(folded))
            for i, (e, f) in enumerate(done):
                _tick(f"ground traced, {i} of {len(done)} fixes checked one by one")
                fold(folded, [f])
                doc = view(folded)
                cu = _ground_copper(doc)
                if cu != have:
                    with kicad.pinned(board, doc):              # ground_traced's readers take this tree, the file unwritten
                        worse = ground_traced(board) > g0 + 1e-6
                    if worse:
                        left.append(e)
                        folded = fold(_copy(tree0), [g for _e, g in keep])
                        continue
                keep.append((e, f))
                have = cu
            done = keep
            board.write_text(apply([f for _e, f in done]), encoding="utf-8")
    return [e for e, _f in done], left


def _settle(board: Path, lay, kept: list, todo: list, base, failed: bool = False, text=None) -> list:
    """kept and, in todo's order, each todo entry's first fix that stands on top of the ones before
    it, as one at a time would choose them, with few DRCs: every entry's next fix at once; a batch
    that adds a fault is split in two, the first half settled before the second is tried on it, and
    a lone entry's refused fix gives way to its next. todo is [(entry, fixes)], kept [(entry, fix)];
    lay(picks) writes the board with those fixes. failed: this very trial is known to add a fault.
    text(picks) is the board lay would write: with it, the trial a refusal leads to (the first half's,
    a lone entry's next fix) is begun beside this one (_ahead).
    The faders: 63 ends off their old copper, one DRC with a refill each, 60 s of snap's 70."""
    if not todo:
        return kept
    trial = kept + [(e, fx[0]) for e, fx in todo]
    if not failed:
        _tick(f"DRC gate, {len(kept)} fix(es) standing, {len(todo)} more tried")
        if text is not None and _DRC is not None and _limit() > 1:
            _ahead(board, text(trial))
            if len(todo) > 1:
                _ahead(board, text(kept + [(e, fx[0]) for e, fx in todo[:len(todo) // 2]]))
            elif len(todo[0][1]) > 1:
                _ahead(board, text(kept + [(todo[0][0], todo[0][1][1])]))
        lay(trial)
        if _no_worse(_copper_faults(board, refill=True), base):
            return trial
    if len(todo) == 1:
        e, fx = todo[0]
        return _settle(board, lay, kept, [(e, fx[1:])], base, text=text) if len(fx) > 1 else kept
    h = len(todo) // 2
    first = _settle(board, lay, kept, todo[:h], base, text=text)
    # the first half standing whole on its first fixes makes the second half's trial the one just refused
    whole = len(first) == len(kept) + h and all(f is fx[0] for (_e, f), (_e2, fx) in zip(first[len(kept):], todo[:h]))
    return _settle(board, lay, first, todo[h:], base, failed=whole, text=text)


def snap(board: Path, tidy_follows: bool = False, square_follows: bool = False) -> dict | None:
    """Every track end KiCad counts connected by overlap but not attached
    (drag left them behind) put on the anchor of the pad, via
    or track end under it, no track turned off 0, 45 or 90 degrees:
    the via moved onto the ends, or the joint slid where its tracks keep their
    angles, or a leg of 90s and 45s laid on into the anchor; a track with
    another ending on its middle split there, so the T is a joint. A fix that
    leaves the old copper is tried only when pcbnew finds it clear of other
    nets, and kept only if KiCad's DRC then finds no kind of copper fault
    grown; the rest stay loose and are named. Then KiCad's anchor check on
    the written board: {"moved", "kept", "splits", "attached", "left",
    "dangling"}; None without KiCad's Python."""
    plan = _anchors(board, "plan")
    if plan is None:
        return None
    entries, pairs = [], set()
    for e in plan["entries"]:
        key = (e["layer"], *map(lambda v: round(v, 6), e["at"]), *map(lambda v: round(v, 6), e["to"]))
        if (key[0], *key[3:], *key[1:3]) in pairs:     # two ends reaching for each other: one goes
            continue
        pairs.add(key)
        entries.append(e)
    done, kept = _gate(board, entries, plan["splits"])
    r = {"moved": len(done), "kept": kept, "splits": len(plan["splits"])}
    if tidy_follows and (done or plan["splits"]):
        return r                        # the caller tidies the moves and asks KiCad's anchor check once, after
    check = _anchors(board, "check+square" if square_follows else "check")
    return {**r, "attached": check["attached"], "left": check["left"], "dangling": check["dangling"]}


def square(board: Path) -> tuple[int, list] | None:
    """Every unlocked track still off 0, 45 or 90 degrees -- the router's last
    0.05 mm into a pad centre, mostly (control board routed-12) -- laid again
    between its own ends as an L or one 45, gated as snap is: (squared, the
    ones left); None without KiCad's Python."""
    plan = _anchors(board, "square")
    if plan is None:
        return None
    if not plan["entries"]:
        return 0, []
    done, left = _gate(board, plan["entries"])
    return len(done), left


def kicad_dump(doc, path: Path) -> None:
    from .kicad import dump
    path.write_text(dump(doc) + "\n", encoding="utf-8")


def _copper(board: Path) -> frozenset:
    """Every segment and via as net, layer and coordinates, uuids aside: a round that only writes the file
    again (one dump normalising it) changed nothing."""
    out = set()
    for n in sx.parse(board.read_text(encoding="utf-8"))[0]:
        if isinstance(n, list) and n and n[0] in ("segment", "via"):
            out.add((n[0], str(sx.get(n, "net")[1:]), str(sx.get(n, "layer") or sx.get(n, "layers")),
                     _pt(n, "start") or _pt(n, "at"), _pt(n, "end")))
    return frozenset(out)


def left_items(board: Path) -> tuple[list[dict], list[dict]]:
    """The staircases and detours on the board as saved, each {net, layer,
    at, key}: what `pcb drc` counts and what cleanup records it left."""
    from . import kicad
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    b = kicad.load(board)
    # cleanup's frame is the file's: the loader's Y negated back, as straighten() builds them
    pads = [(p.x, -p.y, max(p.style.width, p.style.height) / 2, p.style.through, p.side) for c in b.components for p in c.pads]
    vias = [(*_pt(v, "at"), float(sx.get(v, "size")[1]) / 2) for v in doc if isinstance(v, list) and v and v[0] == "via"]
    names = {str(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}

    def item(segs):
        net = str(sx.get(segs[0], "net")[1]) if sx.get(segs[0], "net") is not None else "?"
        lay = str(sx.get(segs[0], "layer")[1])
        pts = sorted({(round(x, 2), round(y, 2)) for g in segs for x, y in (_pt(g, "start"), _pt(g, "end"))})
        x, y = _pt(segs[0], "start")
        return {"net": names.get(net, net), "layer": lay, "at": [round(x, 2), round(-y, 2)],
                "key": f"{names.get(net, net)}|{lay}|" + ";".join(f"{a:g},{c:g}" for a, c in pts)}
    st = [item(steps) for _a, steps, _b, _c in stairs(doc, pads, vias) if steps]
    dt = [item(chain) for chain, _shapes in detours(doc, pads, vias) if chain]
    return st, dt


LEFT = "cleanup-left.json"     # in build/pcb: the stairs and detours cleanup's last run declined, by copper hash


def copper_hash(board: Path) -> str:
    """The board's tracks and vias, net by name, uuids aside, as a short hash: a copy of a cleaned
    board (copy_board onto the project board) has the same one under another file name."""
    import hashlib
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    names = {str(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    rows = []
    for n in doc:
        if isinstance(n, list) and n and n[0] in ("segment", "arc", "via"):
            net = sx.get(n, "net")
            net = str(net[-1]) if net is not None else ""
            lay = sx.get(n, "layer") or sx.get(n, "layers")
            pts = [_pt(n, k) for k in ("start", "mid", "end", "at")]
            rows.append("|".join([n[0], names.get(net, net), " ".join(map(str, lay[1:])) if lay else "",
                                  ";".join(f"{p[0]:.4f},{p[1]:.4f}" for p in pts if p)]))
    return hashlib.sha1("\n".join(sorted(rows)).encode()).hexdigest()[:12]


def _left_file(board: Path) -> dict:
    from .cli import _work
    f = _work(board) / LEFT
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except ValueError:
        return {}


def record_left(board: Path) -> None:
    """What cleanup left, by key, for `pcb drc` to name instead of sending the
    board back to cleanup (svf run 3, row 29: drc said "run pcb cleanup" for
    the nine detours cleanup had just declined). Filed under the copper's hash,
    not the file's name: svf run 5, row 26, the board copied onto
    kicad/svf.kicad_pcb was sent back to cleanup."""
    from .cli import _work
    st, dt = left_items(board)
    name = board.resolve().name
    data = {k: v for k, v in _left_file(board).items() if isinstance(v, dict) and v.get("board") != name}
    data[copper_hash(board)] = {"board": board.resolve().name, "left": sorted(i["key"] for i in st + dt)}
    f = _work(board) / LEFT
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, indent=1))


def declined(board: Path) -> set[str]:
    """The keys cleanup's last run on this copper left, whatever the file is called; on copper changed
    since, its last run on this file's name (a net rerouted leaves the other nets' record standing)."""
    data = _left_file(board)
    got = data.get(copper_hash(board))
    if not isinstance(got, dict):
        got = next((v for v in data.values() if isinstance(v, dict) and v.get("board") == board.resolve().name), None)
    return set(got["left"]) if isinstance(got, dict) else set()


def _stand(k: int) -> str:
    return f"rounds 1-{k - 1} stand" if k > 2 else "round 1 stands" if k == 2 else "the board is as it came in"


ROUNDS = 4        # cleanup again until the board stops changing: one fix opens the next (control board: 3 rounds)


def _round_faults(board: Path) -> int | None:
    """KiCad's findings of the kinds a round is judged by (ROUND_DRC), pours refilled; None with no DRC. A
    round mostly ends on a board its last gate checked, and starts on the one the round before ended on:
    those answers are reused."""
    f = _copper_faults(board, refill=True)
    return None if f is None else sum(n for k, n in f.items() if k[0] in ROUND_DRC)


def _open(board: Path):
    """Net to its open connections by KiCad's own DRC, the fill as saved; None with no DRC. KiCad joins only an
    end on copper: the dock's VBUS at U2.8 lost two short segments at a wide arc's end, one connection open."""
    from collections import Counter

    from . import kicad, netcheck
    found, why = kicad.drc(board, parity=False)
    if why:
        return None
    return Counter(m.group(1) for _sev, typ, txt in found if typ == "unconnected_items" and (m := netcheck._DRC_NET.search(txt)))


def _split(board: Path, opened) -> list[str]:
    """The nets with more open connections by KiCad's DRC than `opened`, what _open said at the start."""
    now = _open(board) if opened is not None else None
    return [n for n in sorted(now or ()) if now[n] > opened[n]]


_LAST: list = []
_STEP = [""]       # the step the round is in, for _tick's lines
TICK = 30.0        # s: the longest a long step goes without a line (builders kill a step silent 5 min)


def _tick(line: str) -> None:
    """A progress line inside a long step, said only when TICK seconds have passed since the last
    line: the faders-b's snap and square ran 4-5 minutes with no word."""
    import time
    if _LAST and time.time() - _LAST[0] >= TICK:
        _say(f"    {_STEP[0]}: {line}")


def _say(line: str) -> None:
    """A cleanup log line with the clock and the seconds since the last one: the log shows
    where the time goes (the faders' 20-minute detour pass, was found by subtracting)."""
    import time
    now = time.time()
    gap = f" +{now - _LAST[0]:.1f}s" if _LAST else ""
    _LAST[:] = [now]
    print(f"{time.strftime('%H:%M:%S', time.localtime(now))}{gap} {line}", flush=True)


def run(board: Path, keep, batch: bool = False) -> int:
    """Exit 0 when the board is written with every net's pads joined as before; 1 when a round
    cut a net: that round is taken back, the rounds before it stand, and the net is named. A
    board worse than its input is never written (svf run 4: "WORSE: SVF_BP" printed over
    a written board with C3 and C6 cut off). An end left loose or a detour kept is said, not
    failed: the svf's cleanup exited 1 on five loose ends with its board written.
    batch: the staircases gated together (_straighten_batch), not one at a time."""
    global _DRC, _TRIED
    _DRC, _TRIED = {}, set()
    BATCH[0] = batch
    from . import house
    try:
        with house.fixed_pads(board):           # cleanup moves copper, never a footprint
            return _run(board, keep)
    finally:
        _DRC, _TRIED = None, None
        BATCH[0] = False
        _ahead_end()


def _run(board: Path, keep) -> int:
    _LAST.clear()
    keep(board, "cleanup")
    opened = _open(board)
    if opened is None:
        print("cleanup: KiCad's DRC did not run, and it judges every change; the board is as it was")
        return 1
    g0, st0 = ground_traced(board), {i["key"] for i in left_items(board)[0]}
    loose: list = []
    cut: list[str] = []
    for k in range(1, ROUNDS + 1):
        before = _copper(board)
        text = board.read_text(encoding="utf-8")
        r0 = _round_faults(board) if k > 1 else None
        _say(f"round {k}")
        prev, loose = loose, _round(board)
        cut = _split(board, opened)
        if cut:
            board.write_text(text, encoding="utf-8")
            loose = prev
            _say(f"round {k} left {', '.join(cut)} with more open connections than before cleanup: round {k} taken back, "
                  + _stand(k))
            break
        # what drc names that the board came in without: traced ground, a staircase. Each step's gate
        # cannot see a staircase another step lays later in the round (svf run 5, row 25: a snap end
        # rebuilt the step straighten had just taken off), and gating each fix on it left 31 ends loose
        # instead of 12, a snap's small step being one the next round's straighten takes off
        g, new = ground_traced(board), [i for i in left_items(board)[0] if i["key"] not in st0]
        # and, after the first round, copper laid in a rule area: no gate asks it, and the first round's
        # are main's own (the faders-b's round 2 laid 22.6 mm of GND along a fence, 11/16)
        fence = []
        if k > 1 and r0 is not None and (r1 := _round_faults(board)) is not None and r1 > r0:
            fence = [f"{r1 - r0} more item(s) in a rule area (KiCad's items_not_allowed)"]
        if g > g0 + 1e-6 or new or fence:
            board.write_text(text, encoding="utf-8")
            loose = prev
            what = ([f"{g - g0:.1f} mm more ground traced"] if g > g0 + 1e-6 else []) + \
                   [f"a staircase on {i['net']} at ({i['at'][0]:g}, {i['at'][1]:g}) {i['layer']}" for i in new] + \
                   fence
            _say(f"round {k} left {'; '.join(what)}: round {k} taken back, "
                  + _stand(k))
            break
        if _copper(board) == before:
            _say(f"round {k} changed no copper: done")
            break
    else:
        _say(f"still changing after {ROUNDS} rounds: something undoes another step's work; diff the rounds")
    for line in hairpin_lines(board):
        _say(line)
    if loose:
        _say(f"  not snapped: {len(loose)} end(s) KiCad counts connected only by overlap, no 0/45/90 way onto their anchor "
              "clearing DRC: " + "; ".join(f"{e[0]} at ({e[1]:g}, {-e[2] + 0.0:g}) {e[3]}" for e in loose)
              + "; KiCad's drag leaves them behind, a hand nudge")
    record_left(board)
    print(board)
    return 1 if cut else 0


def _round(board: Path) -> list:
    """One pass of the five steps; the ends snap left loose, as (net, x, y, layer, why)."""
    _STEP[0] = "1. collinear"
    _say("  1. collinear segments")
    _say(f"  {merge_collinear(board)} joint(s) merged")
    _STEP[0] = "2. staircases"
    _say("  2. staircases")
    done, kept = straighten(board)
    _say(f"  {done} straightened" + (f", {kept} left as they were (straight would add a DRC fault)" if kept else ""))
    if done:
        merge_collinear(board)
    _STEP[0] = "3. detours"
    _say("  3. detours")
    cut, kept = shortcut(board)
    _say(f"  {cut} cut short" + (f", {kept} left as they were (no shorter shape clears DRC)" if kept else ""))
    if cut:
        merge_collinear(board)
    _STEP[0] = "4. snap"
    _say("  4. snap: every end KiCad counts connected attached to an anchor")
    r = snap(board, tidy_follows=True, square_follows=True)
    loose = []
    if r is None:
        _say("  not run: KiCad's Python is not here, and the anchor check is its")
    else:
        if r["moved"] or r["splits"]:
            merge_collinear(board)
            # snap left its own anchor check to this one, after the merge (4 s a time on the faders-b)
            r.update({k: v for k, v in _anchors(board, "check+square").items() if k in ("attached", "left", "dangling")})
        _say(f"  {r['moved']} end(s) put on a pad, via or track end; {r['splits']} track(s) split at a T"
              + (f"; {len(r['kept'])} left where they were (no 0/45/90 way onto the anchor clears)" if r["kept"] else ""))
        _say(f"  KiCad: {r['attached']} end(s) attached, {len(r['left'])} loose, {len(r['dangling'])} hanging")
        loose = r["left"]
        # board frame, Y up, as every other line here (KiCad's own frame read +8.4 beside a look: line's -8.4
        # ); a loose end is joined by overlap, not end to end: the net is still connected
        for net, x, y, lay, *why in r["left"]:
            _say(f"    loose: {net} at ({x:g}, {-y + 0.0:g}) {lay}, joined by overlap only, the net still whole"
                  + (f", {why[0]}" if why and why[0] else ""))
        for net, x, y, lay in r["dangling"]:
            _say(f"    hanging: {net} at ({x:g}, {-y + 0.0:g}) {lay}")
    _STEP[0] = "5. square"
    _say("  5. square: every unlocked track off 0, 45 or 90 laid again as an L or one 45")
    q = square(board)
    if q is None:
        _say("  not run: KiCad's Python is not here")
    else:
        n, stuck = q
        if n:
            merge_collinear(board)
        _say(f"  {n} squared" + (f", {len(stuck)} left (no shape clears DRC)" if stuck else ""))
        for e in stuck:
            _say(f"    off angle: {e['net']} ({e['at'][0]:g}, {e['at'][1]:g}) to ({e['to'][0]:g}, {e['to'][1]:g}) {e['layer']}")
    # an L laid where a track was bent, or a snap leg laid into its anchor, leaves a step under SHORT between
    # two legs: its corner. Asked after snap too, whatever square did: a round whose square found
    # nothing kept snap's steps, and every board's last round was taken back for them
    if (q and q[0]) or (r and (r["moved"] or r["splits"])):
        done, _kept = straighten(board)
        if done:
            merge_collinear(board)
            _say(f"  {done} staircase(s) snap and square left straightened")
    return loose
