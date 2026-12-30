# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""`pcb move BOARD REF X Y [--rot DEG] [--save] [--socket URL] [--relay]`: one
placed part moved in the open KiCad 11 PCB editor with its copper, one commit.

Two paths:

  shove    a window whose pin carries patch 0002 (the DragFootprint message):
           KiCad's router drags the part as its D key does, the part's tracks
           following, another net's line under a moved pad walked around the
           pads and what the tracks hit shoved aside; one undo step. KiCad's
           DRC on a saved copy gates it: a new error or a net left open is
           undone and the relay runs instead. The router turns nothing, so a
           --rot that changes the turn goes to the relay.
  relay    headless, without the patch, on --relay, or when the router cannot
           clear the way: the move is worked out on a copy of what the editor
           holds and pushed as one commit:

  follow   each track off one of the part's pads keeps its far end and is bent
           at 45/90 onto the pad where it now is, when the bend clears every
           other net; a via in a pad goes with the pad; a pour's stitching
           via the part lands on steps to the nearest clear spot in its pour
  relay    what still breaks (a stub that cannot bend clear, another net's
           copper the part now lands on) is taken up back to the next via,
           pad or branch, at most the pad's travel plus RELAY_MM, and astar
           routes those nets again, every other track kept as it is and
           each run at its net's class width
  settle   KiCad's DRC on the copy: what it calls dangling that was not before
           (a run's tail astar joined elsewhere) is taken off; a new error or
           dangling item refuses the move, the editor untouched

With --relay, or with no PCB editor on the socket, the relay runs on the
board file alone: --save writes the relaid copy over it (the file as it was
kept in build/pcb/move/), else the file is untouched and the copy's path
and put line are printed.
"""
from __future__ import annotations

import copy
import json
import math
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from lcsc2kicad import sx

from . import kicad, live
from . import units as U

RELAY_MM = 1.0           # track laid again past the pad's own travel, so astar has room to bend into the run
CU_LAYERS = ("F.Cu", "B.Cu") + tuple(f"In{i}.Cu" for i in range(1, 31))


# ---- the file side: what the move breaks, and astar on it ----------------------------

def _uuid(n) -> str:
    u = sx.get(n, "uuid")
    return str(u[1]) if u is not None and len(u) > 1 else ""


def _layers(n) -> tuple[str, ...]:
    if n[0] == "via":
        lays = [str(v) for v in (sx.get(n, "layers") or [])[1:]]
        if len(lays) == 2 and lays != ["F.Cu", "B.Cu"]:          # a blind or buried via: its span
            a, b = CU_LAYERS.index(lays[0]) if lays[0] in CU_LAYERS else 0, CU_LAYERS.index(lays[1]) if lays[1] in CU_LAYERS else 1
            return tuple(CU_LAYERS[i] for i in range(min(a, b), max(a, b) + 1))
        return CU_LAYERS                                         # through: every copper layer
    lay = sx.get(n, "layer")
    return (str(lay[1]),) if lay is not None else ("F.Cu",)


class Copper:
    """The tracks, arcs and vias of a board file, KiCad's frame (mm, Y down),
    with their nets by name and an index of track ends."""

    def __init__(self, doc: list):
        table = kicad._net_table(doc)
        self.doc = doc
        self.items = [n for n in doc if isinstance(n, list) and n and n[0] in ("segment", "arc", "via")]
        self.net = {}
        for n in self.items:
            nn = sx.get(n, "net")
            v = nn[-1] if nn is not None and len(nn) > 1 else ""
            self.net[id(n)] = str(v) if isinstance(v, sx.Str) or not str(v).lstrip("-").isdigit() else table.get(int(v), str(v))
        self.ends: dict[tuple, list] = {}
        for n in self.items:
            if n[0] != "via":
                for p in self.pts(n):
                    self.ends.setdefault((round(p[0], 3), round(p[1], 3), _layers(n)[0]), []).append(n)

    @staticmethod
    def pts(n) -> list[tuple[float, float]]:
        if n[0] == "via":
            return [tuple(sx.floats(n, "at")[:2])]
        return [tuple(sx.floats(n, "start")[:2]), tuple(sx.floats(n, "end")[:2])]

    @staticmethod
    def half(n) -> float:
        if n[0] == "via":
            return (sx.floats(n, "size", 1) or [0.6])[0] / 2
        return (sx.floats(n, "width", 1) or [0.2])[0] / 2

    def via_at(self, p, lay):
        for v in self.items:
            if v[0] == "via" and lay in _layers(v):
                x, y = sx.floats(v, "at")[:2]
                if math.hypot(x - p[0], y - p[1]) <= self.half(v) + 0.005:
                    return v
        return None


class Pads:
    """Every pad's metal as a turned rectangle, KiCad's frame: (ref, number, net, layers, x, y, cos, sin, hw, hh)."""

    def __init__(self, b):
        self.all = []
        for c in b.components:
            for p in c.pads:
                lays = CU_LAYERS if p.side == "Both" else (("F.Cu",) if p.side == "Top" else ("B.Cu",))
                hw, hh = p.style.width / 2, (p.style.height or p.style.width) / 2
                self.all.append((c.ref, p.id, b.nets.get(p.net, ""), lays, p.x, -p.y, math.cos(p.angle), math.sin(p.angle), hw, hh))

    @staticmethod
    def gap(pad, x: float, y: float) -> float:
        """Distance from (x, y) to the pad's metal; 0 inside."""
        _r, _n, _net, _l, px, py, c, s, hw, hh = pad
        dx, dy = x - px, y - py
        u, w = dx * c + dy * s, -dx * s + dy * c
        return math.hypot(max(abs(u) - hw, 0.0), max(abs(w) - hh, 0.0))

    def on(self, x, y, lay, skip=None):
        return next((p for p in self.all if lay in p[3] and p[0] != skip and self.gap(p, x, y) <= 0.005), None)


def _seg_gap(pad, a, b, half: float) -> float:
    """Distance from a track's copper (a to b, half its width) to the pad's metal, sampled every 0.02 mm."""
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    n = max(1, int(L / 0.02))
    return min(Pads.gap(pad, a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n) for t in range(n + 1)) - half


def _run(cu: Copper, pads: Pads, start, frm, taken: set, budget: float) -> None:
    """Take up `start` and the run past it away from `frm` (both ways when
    `frm` is None), track by track, to the first via, pad or branch, or
    once `budget` mm of track is up: astar lays it again from where the run
    now ends, so a small move redoes a short piece, as a drag bends only
    the last legs. A via met on the way stays."""
    todo = [(start, frm, budget)]
    while todo:
        n, frm, left = todo.pop()
        if id(n) in taken:
            continue
        taken.add(id(n))
        if n[0] == "via":
            p = cu.pts(n)[0]
            for lay in _layers(n):
                for m in cu.ends.get((round(p[0], 3), round(p[1], 3), lay), []):
                    todo.append((m, p, left))
            continue
        a, b = cu.pts(n)
        left -= math.hypot(b[0] - a[0], b[1] - a[1])
        if frm is None:
            fars = [a, b]
        else:
            fars = [b if math.hypot(a[0] - frm[0], a[1] - frm[1]) < math.hypot(b[0] - frm[0], b[1] - frm[1]) else a]
        lay = _layers(n)[0]
        for far in fars:
            if left <= 0 or cu.via_at(far, lay) is not None or pads.on(far[0], far[1], lay) is not None:
                continue
            nxt = [m for m in cu.ends.get((round(far[0], 3), round(far[1], 3), lay), []) if id(m) not in taken]
            if len(nxt) == 1:
                todo.append((nxt[0], far, left))


def plan(doc: list, old_b, new_b, ref: str, clearance: float) -> dict:
    """What the move of `ref` breaks, from the board before (`old_b`) and
    after (`new_b`) the part was turned; `doc` is the file with the copper
    as it was. Returns the stubs bent (uuid -> legs), the vias carried or
    stepped aside (uuid -> spot), the items to take up with their nets and
    widths, and any pad the part would land on."""
    cu = Copper(doc)
    old, new = Pads(old_b), Pads(new_b)
    taken: set = set()
    carried: dict = {}                                       # a via in a moved pad goes with the pad, as it would under a hand
    stepped: dict = {}
    stubs: list = []                                         # (track, old pad, the end on the pad)
    pours: dict[str, list] = {}
    for z in doc:
        if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is None and kicad._zone_net(z):
            pours.setdefault(kicad._zone_net(z), []).append((kicad._zone_layers(z), kicad._zone_pts(z)))
    mine = [p for p in old.all if p[0] == ref and p[2]]
    went = {(q[1], q[2]): (q[4], q[5]) for q in new.all if q[0] == ref}
    reach = max((math.hypot(went[(p[1], p[2])][0] - p[4], went[(p[1], p[2])][1] - p[5]) for p in mine if (p[1], p[2]) in went), default=0.0)
    budget = reach + RELAY_MM                                 # how much of each run is laid again: the pad's travel and a little
    for p in mine:                                           # the part's own stubs
        for n in cu.items:
            if cu.net[id(n)] != p[2] or not set(_layers(n)) & set(p[3]):
                continue
            if n[0] == "via":
                if Pads.gap(p, *cu.pts(n)[0]) <= 0.005 and (p[1], p[2]) in went:
                    carried[id(n)] = (n, p, went[(p[1], p[2])])
                continue
            a, b = cu.pts(n)
            if Pads.gap(p, *a) <= 0.005 or Pads.gap(p, *b) <= 0.005:
                stubs.append((n, p, a if Pads.gap(p, *a) <= 0.005 else b))
    landed = []
    for p in (q for q in new.all if q[0] == ref):            # what it lands on
        for q in new.all:
            if q[0] != ref and q[2] != p[2] and set(q[3]) & set(p[3]) and _pad_overlap(p, q, clearance):
                landed.append(f"{ref}.{p[1]} on {q[0]}.{q[1]}")
        for n in cu.items:
            if id(n) in taken or id(n) in carried or (p[2] and cu.net[id(n)] == p[2]) or not set(_layers(n)) & set(p[3]):
                continue
            pts = cu.pts(n)
            g = (Pads.gap(p, *pts[0]) - cu.half(n)) if n[0] == "via" else _seg_gap(p, pts[0], pts[1], cu.half(n))
            if g < clearance - 0.001:
                spot = _aside(cu, new, pours, n, clearance) if n[0] == "via" and cu.net[id(n)] in pours else None
                if spot is not None:                         # a stitching via steps aside, as a shove would push it
                    stepped[_uuid(n)] = spot
                    continue
                _run(cu, new, n, None, taken, RELAY_MM + 2 * max(p[8], p[9]))   # room to go round the pad
    turn = math.radians(_fp_rot(new_b, ref) - _fp_rot(old_b, ref))
    c_, s_ = math.cos(turn), math.sin(turn)
    def follow(p, pt):
        """Where a point on old pad p goes with the pad."""
        nx, ny = went[(p[1], p[2])]
        dx, dy = pt[0] - p[4], pt[1] - p[5]
        return (round(nx + dx * c_ + dy * s_, 4), round(ny - dx * s_ + dy * c_, 4))
    laid: list = []                                          # legs already bent, (a, b, half, net, layer)
    bent: dict = {}
    for n, p, on in stubs:                                   # each stub follows its pad, bent at 45/90 if it can
        if id(n) in taken or n[0] != "segment" or (p[1], p[2]) not in went:
            if id(n) not in taken:
                _run(cu, old, n, on, taken, budget)
            continue
        a, b = cu.pts(n)
        far = b if on == a else a
        legs = _legs(far, follow(p, on))
        lay, half, net = _layers(n)[0], cu.half(n), cu.net[id(n)]
        pick = next((L for L in legs if all(_clear(cu, new, taken, laid, net, lay, q0, q1, half, clearance, skip=n)
                                              for q0, q1 in L)), None)
        if pick is None:
            _run(cu, old, n, on, taken, budget)
            continue
        bent[_uuid(n)] = [(q0, q1) for q0, q1 in pick if math.hypot(q1[0] - q0[0], q1[1] - q0[1]) > 0.005]
        laid += [(q0, q1, half, net, lay) for q0, q1 in pick]
    gone = [n for n in cu.items if id(n) in taken]
    widths: dict[str, float] = {}
    for n in gone:
        if n[0] != "via" and cu.net[id(n)]:
            widths[cu.net[id(n)]] = max(widths.get(cu.net[id(n)], 0.0), round(2 * cu.half(n), 4))
    carry = {}
    for n, p, _to in carried.values():
        carry[_uuid(n)] = follow(p, cu.pts(n)[0])
    carry.update(stepped)
    return {"gone": gone, "nets": sorted({cu.net[id(n)] for n in gone if cu.net[id(n)]}), "widths": widths,
            "carry": carry, "stepped": sorted(stepped), "bent": bent, "landed": sorted(set(landed))}


def _legs(f, t) -> list[list[tuple]]:
    """Ways from f to t at 0/45/90: straight when it is one, else a 45 then
    straight, or straight then a 45."""
    dx, dy = t[0] - f[0], t[1] - f[1]
    if abs(dx) < 1e-4 or abs(dy) < 1e-4 or abs(abs(dx) - abs(dy)) < 1e-4:
        return [[(f, t)]]
    d = min(abs(dx), abs(dy))
    sx_, sy_ = math.copysign(1, dx), math.copysign(1, dy)
    k1 = (round(f[0] + sx_ * d, 4), round(f[1] + sy_ * d, 4))         # the 45 first
    k2 = (round(t[0] - sx_ * d, 4), round(t[1] - sy_ * d, 4))         # the 45 last, into the pad
    return [[(f, k2), (k2, t)], [(f, k1), (k1, t)]]


def _clear(cu: Copper, pads: Pads, taken: set, laid: list, net: str, lay: str, a, b, half: float, clearance: float, skip=None) -> bool:
    """A leg a-b, `half` its width, on `lay`: clear of every other net's track, via, pad and leg laid this move."""
    need = clearance - 0.001
    for q in pads.all:
        if q[2] != net and lay in q[3] and _seg_gap(q, a, b, half) < need:
            return False
    for m in cu.items:
        if m is skip or id(m) in taken or cu.net[id(m)] == net or lay not in _layers(m):
            continue
        ps = cu.pts(m)
        if m[0] == "via":
            d = _seg_dist(ps[0], a, b)
        else:
            d = _seg_seg(a, b, ps[0], ps[1])
        if d - half - cu.half(m) < need:
            return False
    for q0, q1, h, nt, ly in laid:
        if nt != net and ly == lay and _seg_seg(a, b, q0, q1) - half - h < need:
            return False
    return True


def _seg_seg(a, b, c, d) -> float:
    """Distance between segments a-b and c-d."""
    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)):
        return 0.0
    return min(_seg_dist(a, c, d), _seg_dist(b, c, d), _seg_dist(c, a, b), _seg_dist(d, a, b))


def _inside(pt, poly) -> bool:
    x, y = pt
    hit = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def _seg_dist(pt, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / L))
    return math.hypot(a[0] + t * dx - pt[0], a[1] + t * dy - pt[1])


def _aside(cu: Copper, pads: Pads, pours: dict, via, clearance: float):
    """The nearest spot, within 2.5 mm, where a pour's via clears every other
    net's copper and every pad, and still lands in its net's pour on every
    layer the pour covers there. None when there is none."""
    net, r = cu.net[id(via)], cu.half(via)
    x0, y0 = cu.pts(via)[0]
    zones = pours.get(net, [])
    others = [m for m in cu.items if m is not via and cu.net[id(m)] != net]
    for k in range(2, 26):
        d = k / 10
        for j in range(16):
            a = math.pi * j / 8
            pt = (round(x0 + d * math.cos(a), 3), round(y0 + d * math.sin(a), 3))
            if not any(_inside(pt, poly) for _l, poly in zones):
                continue
            if any(Pads.gap(q, *pt) - r < clearance + 0.01 for q in pads.all if q[2] != net):
                continue
            if any(Pads.gap(q, *pt) <= r for q in pads.all):     # nor into a pad of its own net
                continue
            ok = True
            for m in others:
                ps = cu.pts(m)
                dist = math.hypot(ps[0][0] - pt[0], ps[0][1] - pt[1]) if m[0] == "via" else _seg_dist(pt, ps[0], ps[1])
                if dist - cu.half(m) - r < clearance + 0.01:
                    ok = False
                    break
            if ok:
                return pt
    return None


def _fp_rot(b, ref: str) -> float:
    return next(math.degrees(c.angle) for c in b.components if c.ref == ref)


def _pad_overlap(p, q, clearance: float) -> bool:
    """Two pads closer than the clearance, by sampling q's outline against p's metal."""
    _r, _n, _net, _l, qx, qy, c, s, hw, hh = q
    for i in range(-4, 5):
        for j in range(-4, 5):
            if abs(i) != 4 and abs(j) != 4:
                continue
            u, w = hw * i / 4, hh * j / 4
            if Pads.gap(p, qx + u * c - w * s, qy + u * s + w * c) < clearance - 0.001:
                return True
    return Pads.gap(p, qx, qy) <= 0.005


def astar_route(src: Path, out: Path, nets: list[str], log: Path) -> list[str]:
    """`astar route` on `src` for `nets`, written to `out`: every track already
    there kept, each net at its class width; the nets still open after it. A
    ground or a rail with no pour is routed as a track (astar's --tracks)."""
    from . import astar
    exe = astar.binary()
    if not exe:
        raise SystemExit("pcb move: astar is not installed: clone github.com/shieldyguy/astar-router and run its ./install.sh "
                         "(it puts astar in ~/.local/bin); or name a binary in $ASTAR")
    args = ["--nets", ",".join(nets)]
    bare = astar.unpoured(src, args)
    if bare:
        args += ["--tracks", ",".join(bare)]
    r = subprocess.run([exe, "route", str(src), "-o", str(out), "--plan", str(log.with_name("astar-plan.json")), *args],
                       capture_output=True, text=True, timeout=900)
    log.write_text(r.stderr + r.stdout, encoding="utf-8")
    if r.returncode in (2, 4) or not out.exists():
        raise SystemExit(f"pcb move: astar did not route (exit {r.returncode}); its log: {log}")
    return sorted(_open_nets(out) & set(nets))


def _thinner(widths: dict[str, float], board: Path) -> str:
    """The nets whose taken-up run was wider than their class, which astar lays at the class width."""
    cls = kicad.NetClasses(board)
    wide = {n: w for n, w in widths.items() if w > cls.width(n) + 1e-4}
    return ", ".join(f"{n} {U.mil(w)}, its class {U.mil(cls.width(n))}" for n, w in wide.items())


def relay(board_copy: Path, ref: str, x: float, y: float, rot: float, work: Path, say) -> dict:
    """The move on a file: `board_copy` (what the editor holds) with `ref`
    turned to (x, y, rot) in KiCad's frame, its broken copper taken up and
    routed again by astar. Writes work/moved.kicad_pcb (taken up and moved)
    and work/routed.kicad_pcb; returns the plan and the nets astar left open."""
    doc = sx.parse(board_copy.read_text(encoding="utf-8"))[0]
    fps = kicad._fp_by_ref(doc)
    if ref not in fps:
        raise SystemExit(f"pcb move: no footprint {ref} on {board_copy.name}")
    fp = fps[ref]
    if sx.get(fp, "locked") is not None and str(sx.get(fp, "locked")[1]) == "yes":
        raise SystemExit(f"pcb move: {ref} is locked; unlock it in the editor or `pcb put BOARD \"lock {ref} off\"` first")
    old_b = kicad.load(board_copy)
    kicad._turn(fp, x, y, rot)
    moved = work / "moved.kicad_pcb"
    for ext in (".kicad_pro", ".kicad_dru"):
        side = board_copy.with_suffix(ext)
        if side.exists():
            shutil.copy(side, moved.with_suffix(ext))
    moved.write_text(kicad.dump(doc) + "\n", encoding="utf-8")
    new_b = kicad.load(moved)
    doc0 = sx.parse(board_copy.read_text(encoding="utf-8"))[0]   # the copper as it was, for the plan
    clearance = kicad.rules(moved).clearance
    p = plan(doc0, old_b, new_b, ref, clearance)
    say(f"follow:  {len(p['bent'])} stub(s) bent after their pads, {len(p['carry']) - len(p['stepped'])} via(s) in a pad carried, "
        f"{len(p['stepped'])} pour via(s) stepped aside (clearance {U.mil(clearance)})")
    if p["gone"]:
        say(f"relay:   {len(p['gone'])} track(s) and via(s) the move breaks taken up, on {' '.join(p['nets'])}")
    if p["landed"]:
        raise SystemExit(f"pcb move: {ref} would land on another part's pad ({'; '.join(p['landed'])}); nothing moved")
    gone = {_uuid(n) for n in p["gone"]}
    doc[:] = [n for n in doc if not (isinstance(n, list) and n and n[0] in ("segment", "arc", "via") and _uuid(n) in gone)]
    for n in doc:
        if isinstance(n, list) and n and n[0] == "via" and _uuid(n) in p["carry"]:
            sx.get(n, "at")[1:3] = list(p["carry"][_uuid(n)])
    for i in reversed(range(len(doc))):                      # a stub bent after its pad: its legs, each a track of its own
        n = doc[i]
        if isinstance(n, list) and n and n[0] == "segment" and _uuid(n) in p["bent"]:
            legs = []
            for a, b in p["bent"][_uuid(n)]:
                m = copy.deepcopy(n)
                sx.get(m, "start")[1:3] = list(a)
                sx.get(m, "end")[1:3] = list(b)
                sx.get(m, "uuid")[1] = sx.Str(str(uuid.uuid4())) if hasattr(sx, "Str") else str(uuid.uuid4())
                legs.append(m)
            doc[i:i + 1] = legs
    moved.write_text(kicad.dump(doc) + "\n", encoding="utf-8")
    routed = work / "routed.kicad_pcb"
    for ext in (".kicad_pro", ".kicad_dru"):
        if moved.with_suffix(ext).exists():
            shutil.copy(moved.with_suffix(ext), routed.with_suffix(ext))
    failed: list[str] = []
    if p["nets"]:
        say(f"astar:   {len(p['nets'])} net(s) routed again")
        t = time.time()
        thin = _thinner(p["widths"], moved)
        if thin:
            say(f"         at the class width, narrower than the run taken up: {thin}")
        failed = astar_route(moved, routed, p["nets"], work / "astar.log")
        say(f"         {time.time() - t:.1f} s; log {work / 'astar.log'}")
    else:
        shutil.copy(moved, routed)
    return {"plan": p, "failed": failed, "clearance": clearance, "moved": moved, "routed": routed}


def _key(n, net: str) -> tuple:
    """A copper item by what it is: kind, points to the micron, layers, width or size, net."""
    pts = tuple((round(x, 3), round(y, 3)) for x, y in Copper.pts(n))
    if n[0] == "arc":
        pts += (tuple(round(v, 3) for v in sx.floats(n, "mid")[:2]),)
    if n[0] == "segment" and pts[1] < pts[0]:
        pts = (pts[1], pts[0])
    return (n[0], pts, _layers(n), round(Copper.half(n), 4), net)


def _index(path: Path) -> tuple[Copper, dict]:
    cu = Copper(sx.parse(path.read_text(encoding="utf-8"))[0])
    return cu, {_uuid(n): n for n in cu.items}


def diff(before: Path, after: Path) -> tuple[list[str], list, Copper]:
    """Copper in `before` that `after` lacks or changed (uuids), and the nodes of
    `after` that `before` lacks or changed, item by item through the uuid astar keeps;
    and `after`'s copper, whose nets the new nodes carry."""
    ca, a = _index(before)
    cb, b = _index(after)
    ka = lambda u: _key(a[u], ca.net[id(a[u])])
    kb = lambda u: _key(b[u], cb.net[id(b[u])])
    gone = [u for u in a if u not in b or ka(u) != kb(u)]
    new = [b[u] for u in b if u not in a or ka(u) != kb(u)]
    return gone, new, cb


def same_copper(a: Path, b: Path) -> tuple[list, list]:
    """Copper keys only in `a`, only in `b`: the editor gives what it creates uuids of its own."""
    from collections import Counter
    ca, _ = _index(a)
    cb, _ = _index(b)
    x = Counter(_key(n, ca.net[id(n)]) for n in ca.items)
    y = Counter(_key(n, cb.net[id(n)]) for n in cb.items)
    return sorted((x - y).elements()), sorted((y - x).elements())


HANGING = ("track_dangling", "via_dangling")


def drc_items(board: Path) -> list[tuple[str, str, list[str]]]:
    """KiCad's DRC on a copy of `board` (project beside it), pours refilled:
    (severity, type, the uuids of the items named)."""
    import tempfile
    exe = kicad.cli(board)
    if not exe:
        raise SystemExit("pcb move: kicad-cli not found; nothing moved")
    with tempfile.TemporaryDirectory(prefix="pcb-move-drc-") as tmp:
        c = Path(tmp) / "board.kicad_pcb"
        shutil.copy(board, c)
        for ext in (".kicad_pro", ".kicad_dru"):
            if board.with_suffix(ext).exists():
                shutil.copy(board.with_suffix(ext), c.with_suffix(ext))
        rep = Path(tmp) / "drc.json"
        r = subprocess.run([exe, "pcb", "drc", "--format", "json", "--severity-all", "--refill-zones", "-o", str(rep), c.name],
                           cwd=tmp, capture_output=True, text=True, timeout=600, env=kicad.kicad_env())
        if not rep.exists():
            raise SystemExit(f"pcb move: KiCad's DRC did not run ({(r.stderr or r.stdout).strip()[-200:]}); nothing moved")
        d = json.loads(rep.read_text())
    return [(v.get("severity", "error"), v.get("type", key), [i.get("uuid", "") for i in v.get("items", [])])
            for key in ("violations", "unconnected_items") for v in d.get(key, [])]


def settle(before: Path, after: Path, say) -> list[str]:
    """Take off what the relay left hanging, by KiCad's own reading: each track
    end or via DRC calls dangling that was not dangling before the move (a run
    tail astar joined elsewhere, the via it led to), round after round. Then the
    gate: each error kind, and each dangling kind, that the move adds. Empty
    when it adds none; `after` is rewritten without the tails."""
    from collections import Counter
    was = drc_items(before)
    old = {u for _s, t, us in was if t in HANGING for u in us}
    doc = sx.parse(after.read_text(encoding="utf-8"))[0]
    took = 0
    for _ in range(12):
        now = drc_items(after)
        tails = {u for _s, t, us in now if t in HANGING for u in us} - old
        if not tails:
            break
        n0 = len(doc)
        doc[:] = [n for n in doc if not (isinstance(n, list) and n and n[0] in ("segment", "arc", "via") and _uuid(n) in tails)]
        took += n0 - len(doc)
        after.write_text(kicad.dump(doc) + "\n", encoding="utf-8")
    if took:
        say(f"         {took} piece(s) left hanging where astar joined a run elsewhere, taken off")
    return _worse(was, now)


def _worse(was: list, now: list) -> list[str]:
    """Each error kind, and each dangling kind, that `now` has more of than `was` (drc_items lists)."""
    from collections import Counter
    count = lambda found: Counter(t for sev, t, _ in found if sev == "error" or t in HANGING)
    a, b = count(was), count(now)
    return [f"{t} {a[t]} -> {n}" for t, n in sorted(b.items()) if n > a[t]]


# ---- the editor side -------------------------------------------------------------

def _kiitem(door: live.Door, n, net_of):
    """A file's segment, arc or via node as a kipy item for create_items."""
    from kipy.board_types import ArcTrack, Track, Via, Net
    from kipy.proto.board.board_types_pb2 import BoardLayer
    lay = lambda s: getattr(BoardLayer, "BL_" + s.replace(".", "_"))
    V = door.Vector2
    if n[0] == "via":
        v = Via()
        x, y = sx.floats(n, "at")[:2]
        v.position = V.from_xy_mm(x, y)
        v.diameter = round((sx.floats(n, "size", 1) or [0.6])[0] * live.MM)
        v.drill_diameter = round((sx.floats(n, "drill", 1) or [0.3])[0] * live.MM)
        v.net = Net(name=net_of(n))
        return v
    t = ArcTrack() if n[0] == "arc" else Track()
    t.start = V.from_xy_mm(*sx.floats(n, "start")[:2])
    t.end = V.from_xy_mm(*sx.floats(n, "end")[:2])
    if n[0] == "arc":
        t.mid = V.from_xy_mm(*sx.floats(n, "mid")[:2])
    t.width = round((sx.floats(n, "width", 1) or [0.2])[0] * live.MM)
    t.layer = lay(_layers(n)[0])
    t.net = Net(name=net_of(n))
    return t


def push(door: live.Door, ref: str, x: float, y: float, rot: float, gone: list[str], new: list, net_of) -> dict:
    """The part's pose, the copper taken up and the copper laid, in one commit."""
    from kipy.proto.common.types import KIID
    b = door.b
    f = door.items()[ref]
    c = b.begin_commit()
    try:
        f.position = door.Vector2.from_xy_mm(x, y)
        f.orientation = door.Angle.from_degrees(rot)
        done = b.update_items([f])
        if gone:
            b.remove_items_by_id([KIID(value=u) for u in gone])
        made = b.create_items([_kiitem(door, n, net_of) for n in new]) if new else []
    except Exception:
        b.drop_commit(c)
        raise
    b.push_commit(c, f"pcb move: {ref}")
    return {"moved": len(done), "removed": len(gone), "created": len(made)}


def push_copper(door: live.Door, gone: list[str], new: list, net_of, message: str) -> dict:
    """Copper taken up and copper laid, in one commit; no footprint moves."""
    from kipy.proto.common.types import KIID
    b = door.b
    c = b.begin_commit()
    try:
        if gone:
            b.remove_items_by_id([KIID(value=u) for u in gone])
        made = b.create_items([_kiitem(door, n, net_of) for n in new]) if new else []
    except Exception:
        b.drop_commit(c)
        raise
    b.push_commit(c, message)
    return {"removed": len(gone), "created": len(made)}


UNDO = "common.Interactive.undo"


def _turn_differs(a: float, b: float) -> bool:
    return abs((a - b + 180) % 360 - 180) > 1e-3


def _undo(door: live.Door, ref: str, was, say, why: str) -> bool:
    """Edit > Undo of the router's drag; True when `ref` is back at `was`."""
    door.k.run_action(UNDO)
    undone = live.same(was, door.pose(door.items()[ref]))
    say(f"shove:   {why}; " + ("undone in the editor" if undone else "Edit > Undo did not put it back, look in the window"))
    return undone


def _open_nets(board: Path) -> set[str]:
    from . import netcheck
    return {n for n, r in netcheck.check(board).items() if not n.startswith("__") and r["verdict"] in ("incomplete", "unrouted")}


def shove(door: live.Door, board: Path, ref: str, kx: float, ky: float, was, held: Path, work: Path, say):
    """KiCad's router drags `ref` to (kx, ky) (KiCad's frame) in the window with
    shove (patch 0002, DragFootprint): other nets' copper pushed aside by the
    pads and the tracks that follow them. When only taking up the part's own
    tracks clears the way (allow_cut), the pads shove alone and astar lays the
    nets left open on a copy, every other track kept, the result pushed as a
    second commit. KiCad's DRC against `held` (the editor before, `ref` at
    `was`) gates it. Returns (True, the relaid copy or None) when done; (None,
    None) when the relay runs, the editor as it was; (False, None) when an undo
    did not put the editor back."""
    b = door.b
    if not hasattr(b, "drag_footprint"):
        say("path:    relay (this kipy has no drag_footprint; the Braid build's kicad-python carries it)")
        return None, None
    from kipy.proto.board import board_commands_pb2 as bc
    t = time.time()
    try:
        r = b.drag_footprint(door.items()[ref], door.Vector2.from_xy_mm(kx, ky), shove=True, allow_cut=True)
    except Exception as e:                                    # kipy's ApiError: headless, or a pin without the handler
        msg = str(e)
        if "headless" in msg:
            say("path:    relay (the editor is headless; KiCad's router drags only in a window)")
        else:
            say(f"path:    relay (the editor has no DragFootprint: {msg.strip()[:160]}; patch 0002)")
        return None, None
    if r.status != bc.DFS_OK:
        say(f"shove:   KiCad's router could not clear the way: {r.message or bc.DragFootprintStatus.Name(r.status)}; "
            "the editor untouched")
        say("path:    relay")
        return None, None
    how = (f"{r.cut} of its own line(s) taken up, the pads shoving" if r.cut
           else f"its tracks following{f', {r.walked} walked round its other pads' if r.walked else ''}")
    say(f"path:    shove{' + relay' if r.cut else ''}: KiCad's router dragged {ref} in {time.time() - t:.2f} s, {how}: "
        f"{len(r.changed)} track(s) and via(s) reshaped, {len(r.removed)} off, {len(r.added)} laid; "
        f"nets {' '.join(r.nets) or 'none'}")
    after = work / f"{board.stem}.shoved{board.suffix}"
    door.save_copy(after)
    for ext in (".kicad_pro", ".kicad_dru"):
        if board.with_suffix(ext).exists():
            shutil.copy(board.with_suffix(ext), after.with_suffix(ext))
    routed = None
    if r.cut:
        open_ = sorted(_open_nets(after) - _open_nets(held))
        cu = Copper(sx.parse(held.read_text(encoding="utf-8"))[0])
        gone = {k.value for k in r.removed}
        widths: dict[str, float] = {}
        for n in cu.items:
            net = cu.net[id(n)]
            if n[0] != "via" and _uuid(n) in gone and net in open_:
                widths[net] = max(widths.get(net, 0.0), 2 * Copper.half(n))
        routed = work / f"{board.stem}.shoved.routed{board.suffix}"
        for ext in (".kicad_pro", ".kicad_dru"):
            if after.with_suffix(ext).exists():
                shutil.copy(after.with_suffix(ext), routed.with_suffix(ext))
        if open_:
            say(f"astar:   the {len(open_)} net(s) left open routed again: {' '.join(open_)}")
            thin = _thinner(widths, after)
            if thin:
                say(f"         at the class width, narrower than the run taken up: {thin}")
            t = time.time()
            failed = astar_route(after, routed, open_, work / "astar.log")
            say(f"         {time.time() - t:.1f} s; log {work / 'astar.log'}")
            if failed:
                if not _undo(door, ref, was, say, f"astar could not finish {' '.join(failed)} (its try: {routed})"):
                    return False, None
                say("path:    relay")
                return None, None
        else:
            shutil.copy(after, routed)
        t = time.time()
        worse = settle(held, routed, say)
    else:
        t = time.time()
        worse = _worse(drc_items(held), drc_items(after))
    if worse:
        if not _undo(door, ref, was, say, f"KiCad's DRC finds more than before: {'; '.join(worse)} "
                                          f"({routed or after})"):
            return False, None
        say("path:    relay")
        return None, None
    say(f"drc:     no new error, no net left open ({time.time() - t:.1f} s)")
    if routed is not None:
        gone_, new, cu2 = diff(after, routed)
        res = push_copper(door, gone_, new, lambda n: cu2.net.get(id(n), ""), f"pcb move: {ref}'s nets laid again")
        say(f"relaid:  {res['removed']} track(s) and via(s) off, {res['created']} laid by astar; a second commit")
    return True, routed


def _window(door: live.Door, board: Path, ref: str, want, save: bool, work: Path, say) -> tuple[int, Path]:
    """After the move: the pours refilled, the board saved or a copy of the
    window written, and `ref`'s pose there checked against `want`."""
    zones = door.b.get_zones()
    if zones:
        t = time.time()
        door.b.refill_zones()
        say(f"refill:  {len(zones)} zones, {time.time() - t:.1f} s; its own undo step, after the move's")
    if save:
        door.b.save()
        say(f"saved:   {board} by KiCad, in the 11 format")
        got = board
    else:
        got = work / f"{board.stem}.window{board.suffix}"
        door.save_copy(got)
        for ext in (".kicad_pro", ".kicad_dru"):                 # its rules beside it, so a DRC on the copy reads the board's own
            if board.with_suffix(ext).exists():
                shutil.copy(board.with_suffix(ext), got.with_suffix(ext))
        say(f"window:  holds it unsaved; a copy at {got}; Cmd+S there or --save writes {board.name}")
    pose = live.file_poses(got).get(ref)
    if pose is None or not live.same(want, pose):
        say(f"differs: {ref} is at {live.fmt(pose) if pose else 'nowhere'} in the editor, not {live.fmt(want)}")
        return 1, got
    return 0, got


def headless(board: Path, ref: str, x: float, y: float, rot: float | None, save: bool, work: Path, say, why: str) -> int:
    """The relay on the board file, no editor: the pose and the held copy
    from the file, relay() and settle() on the copy as the editor path does,
    then --save writes the relaid copy over the board (the file as it was
    kept as work/BOARD), else the board is untouched and the copy's path and
    put line are said."""
    poses = live.file_poses(board)
    if ref not in poses:
        say(f"pcb move: {board.name} has no {ref}")
        return 2
    was = poses[ref]
    kx, ky, deg = x, -y, (was[2] if rot is None else rot)
    want = (round(kx, 4), round(ky, 4), deg, was[3])
    say(f"path:    relay on the file ({why}); {ref} at {was[0]:g},{-was[1]:g} {was[2] % 360:g} in {board.name} (board frame, Y up)")
    held = work / board.name                                 # the board as it was: the undo
    shutil.copy(board, held)
    for ext in (".kicad_pro", ".kicad_dru"):
        if board.with_suffix(ext).exists():
            shutil.copy(board.with_suffix(ext), held.with_suffix(ext))
    r = relay(held, ref, kx, ky, deg, work, say)
    if r["failed"]:
        say(f"refused: astar could not finish {' '.join(r['failed'])}; {board.name} untouched (its try: {r['routed']})")
        return 1
    t = time.time()
    worse = settle(held, r["routed"], say)
    if worse:
        say(f"refused: KiCad's DRC on the relaid copy finds more than before: {'; '.join(worse)}; {board.name} untouched "
            f"(the try: {r['routed']}); a shorter move, or pcb put (its copper stretches) and the nets DRC names routed again by pcb reroute")
        return 1
    say(f"drc:     no new error, no new dangling copper ({time.time() - t:.1f} s)")
    pose = live.file_poses(r["routed"]).get(ref)
    if pose is None or not live.same(want, pose):
        say(f"differs: {ref} is at {live.fmt(pose) if pose else 'nowhere'} in the relaid copy, not {live.fmt(want)}; {board.name} untouched")
        return 1
    if save:
        shutil.copy(r["routed"], board)
        _v, err = kicad.drc(board, parity=False, refill=True)          # the pours filled as the DRC above saw them
        say(f"saved:   {board}, {ref} at {x:g},{y:g} {deg % 360:g} with its copper" + (f" (refill: {err})" if err else ", pours refilled"))
        say(f"kept:    {held} (the board before the move)")
        return 0
    say(f"moved:   on the copy {r['routed']}; {board.name} is untouched")
    say(f"next:    pcb look {r['routed']}; --save writes it over {board.name}; the part alone, no copper: "
        f"pcb put {board} \"{live.put_line(ref, pose)}\"")
    return 0


def run(board: Path, ref: str, x: float, y: float, rot: float | None, socket: str, save: bool = False,
        work: Path | None = None, say=print, relay_only: bool = False) -> int:
    """`pcb move`. X Y in the board frame like put (mm, Y up); `work` holds the copies (cli: build/pcb/move)."""
    board = Path(board).resolve()
    if board.suffix.lower() != ".kicad_pcb" or not board.is_file():
        say(f"pcb move is for a KiCad board; {board} is not one")
        return 2
    work = Path(work or board.parent / "build" / "pcb" / "move").resolve()
    work.mkdir(parents=True, exist_ok=True)
    if relay_only:
        return headless(board, ref, x, y, rot, save, work, say, "--relay")
    try:
        door = live.Door(socket, board, verb="pcb move")
    except SystemExit as e:
        if "no kipy" not in str(e):
            raise                                            # an editor with another board open: said as it was
        say(f"editor:  none ({e}); the relay on the file instead")
        return headless(board, ref, x, y, rot, save, work, say, "no editor")
    except Exception as e:
        # only KiCad's project manager on the socket answers "no handler available for request of
        # type GetOpenDocuments"; no socket at all, a refused connection (the night runs)
        say(f"editor:  none on {socket} ({type(e).__name__}: {str(e)[:120]}); the relay on the file instead")
        return headless(board, ref, x, y, rot, save, work, say, "no editor")
    have = door.items()
    if ref not in have:
        say(f"pcb move: the editor's {door.b.name} has no {ref}")
        return 2
    was = door.pose(have[ref])
    kx, ky, deg = x, -y, (was[2] if rot is None else rot)
    want = (round(kx, 4), round(ky, 4), deg, was[3])
    say(f"editor:  {socket} has {door.b.name} open; {ref} at {was[0]:g},{-was[1]:g} {was[2] % 360:g} (board frame, Y up)")
    held = work / board.name                                 # what the editor holds, saved or not
    door.save_copy(held)
    for ext in (".kicad_pro", ".kicad_dru"):
        if board.with_suffix(ext).exists():
            shutil.copy(board.with_suffix(ext), held.with_suffix(ext))
    if relay_only:
        say("path:    relay (--relay)")
    elif _turn_differs(deg, was[2]):
        say("path:    relay (a turn: KiCad's router drags, it does not rotate)")
    else:
        done, routed = shove(door, board, ref, kx, ky, was, held, work, say)
        if done is not None:
            if not done:
                return 1
            steps = "two commits (the drag, astar's copper)" if routed else "one commit"
            say(f"moved:   {ref} to {x:g},{y:g} {deg % 360:g} by KiCad's router; {steps}, Edit > Undo takes it back")
            rc, got = _window(door, board, ref, want, save, work, say)
            if routed is not None:
                g2, n2 = same_copper(routed, got)
                if g2 or n2:
                    rc = 1
                    say(f"differs: the editor's copper is not the relaid copy's: {len(g2)} item(s) only in the copy, "
                        f"{len(n2)} only in the editor")
                else:
                    say("same:    the editor's copper is the relaid copy's, item for item")
            say(f"kept:    {held} (the editor before the move)")
            if not save:
                n = 3 if routed else 2
                say(f"next:    look in the window; pcb pull --live {board} for the put line, or Edit > Undo {n} times "
                    f"(the refill, {'the relay, ' if routed else ''}then the move); {board.name} is untouched")
            return rc
    r = relay(held, ref, kx, ky, deg, work, say)
    if r["failed"]:
        say(f"refused: astar could not finish {' '.join(r['failed'])}; nothing moved in the editor (its try: {r['routed']})")
        return 1
    t = time.time()
    worse = settle(held, r["routed"], say)
    if worse:
        say(f"refused: KiCad's DRC on the relaid copy finds more than before: {'; '.join(worse)}; nothing moved in the editor "
            f"(the try: {r['routed']}); a shorter move, or pcb put (its copper stretches) and the nets DRC names routed again by pcb reroute")
        return 1
    say(f"drc:     no new error, no new dangling copper ({time.time() - t:.1f} s)")
    gone, new, cu = diff(held, r["routed"])
    net_of = lambda n: cu.net.get(id(n), "")
    res = push(door, ref, kx, ky, deg, gone, new, net_of)
    say(f"moved:   {ref} to {x:g},{y:g} {deg % 360:g}; {res['removed']} track(s) and via(s) off, {res['created']} laid; "
        "one commit, Edit > Undo takes it back")
    rc, got = _window(door, board, ref, want, save, work, say)
    g2, n2 = same_copper(r["routed"], got)
    if g2 or n2:
        rc = 1
        say(f"differs: the editor's copper is not the relaid copy's: {len(g2)} item(s) only in the copy, {len(n2)} only in the editor")
    else:
        say("same:    the editor's copper is the relaid copy's, item for item")
    say(f"kept:    {held} (the editor before the move)")
    if not save:
        say(f"next:    look in the window; pcb pull --live {board} for the put line, or Edit > Undo twice (the refill, then the move); "
            f"{board.name} is untouched")
    return rc
