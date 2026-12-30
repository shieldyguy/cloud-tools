# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Egress: is each pin's own straight lane out open, and if not, what is in it.


 A block is placed once and
stamped on many boards, so every pin of a chip the block does not use is the
block's product for those boards: a pin blocked now is blocked on every board
that stamps the block. An agent set a cap tight against one pin and reasoned
that the pins beside it were on no net, so nothing was blocked; that is the
mistake this check names.

So every pin of every part with three or more pads (chips, connectors,
modules), used or not, on a net or on none, ground or not, gets one question:
is its own straight lane out open. The lane runs from the pad TIP (not the
centre) along the pad's own axis, as wide as the pad, to open space: a point
past every placed part's courtyard by the clearance, the block's edge, or
its own net's copper on another part (a bypass cap's pad in front of its
supply pin). Nothing of another net may stand within the clearance of it;
the part's own pads count whatever their net.

Two answers: `clear`, or `blocked by X at D mil`, X the first thing in the
lane (a part's pad, a track or via by its net, a part's courtyard when the
lane runs under it with no way out) and D the gap from the pin's copper.

No 45, no via, no neck: the moment the check says "you can get
out at 45" it has made a routing decision for the agent, and a wrong one,
because the 45 spends the next pin's lane. Whether a blocked pin is saved by
a via or a bend is the agent's call with the picture.

A pad under the body (an exposed pad, a split thermal pad: pads of its part
beyond it on all four sides) is skipped. A through pin's lane runs either way
across its row, on either layer. It reports; it moves nothing and refuses
nothing. `pcb egress`, `pcb look --egress` and `pcb report`'s rule 1 all read
this one check.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from . import board as B
from . import near as N
from . import units as U
from .tuck import is_fine
from .tuck import _axis, _half

STEP = 0.05          # mm a step along a lane
RUN = 6.0            # mm, the longest lane looked at
YARD = 0.25          # mm round a part's pads when its footprint carries no courtyard
NAMES = {(1, 0): "right", (-1, 0): "left", (0, 1): "up", (0, -1): "down"}


@dataclass
class Pin:
    ref: str
    number: str
    net: str
    state: str                       # clear | blocked
    x: float                         # pad centre, board frame
    y: float
    tip: tuple[float, float]         # where the lane leaves
    out: tuple[float, float]         # unit, the lane's way
    layer: int = 0
    how: str = ""                    # clear: the way, and what it lands on
    by: str = ""                     # blocked: REF.PIN, track NET, via NET, REF (its courtyard)
    by_ref: str = ""                 # the part to move, "" for a track or the pin's own part
    at: float | None = None          # mm, the pin's copper to what blocks it
    length: float = 0.0              # mm, the lane to open space (clear) or to the blocker
    fine: bool = False               # its part has a fine row (tuck.is_fine)

    @property
    def name(self) -> str:
        return f"{self.ref}.{self.number}"

    def as_dict(self) -> dict:
        return {"pin": self.name, "ref": self.ref, "number": self.number, "net": self.net, "state": self.state,
                "x": round(self.x, 3), "y": round(self.y, 3), "tip": [round(v, 3) for v in self.tip],
                "out": [round(v, 3) for v in self.out], "how": self.how, "by": self.by or None, "by_ref": self.by_ref or None,
                "at_mm": None if self.at is None else round(self.at, 3), "lane_mm": round(self.length, 3),
                "fine_pitch": self.fine}


def word(u) -> str:
    """A direction in the board frame (Y up) in words."""
    k = (round(u[0]), round(u[1]))
    if abs(u[0] - k[0]) < 1e-6 and abs(u[1] - k[1]) < 1e-6 and k in NAMES:
        return NAMES[k]
    v = ("up" if u[1] > 0 else "down") if abs(u[1]) > 0.38 else ""
    h = ("right" if u[0] > 0 else "left") if abs(u[0]) > 0.38 else ""
    return "-".join(x for x in (v, h) if x)


def exposed(c: B.Component) -> set[int]:
    """Pad ids under the body: a pad with pads of its own part beyond it on
    all four sides (a QFN's exposed pad, a QFP's split thermal pad, a BGA's
    inner balls). A pin on a row, a USB-C's shell pads, a header's pins have
    an open side and are checked."""
    out = set()
    for p in c.pads:
        hx, hy = _half(p, 1, 0), _half(p, 0, 1)
        others = [q for q in c.pads if q is not p]
        if any(q.x < p.x - hx for q in others) and any(q.x > p.x + hx for q in others) \
                and any(q.y < p.y - hy for q in others) and any(q.y > p.y + hy for q in others):
            out.add(p.id)
    return out


def bare(b: B.Board, c: B.Component) -> set[int]:
    """exposed() and the part's exposed pad by power.exposed_pad's test when it is on no net: a pad the
    sheet leaves open under the body needs no lane out (the SHT40's EP, a 4-pin DFN's centre pad that
    exposed() reads as a row pin: "U1.5 (no net) blocked by R2.2")."""
    from .power import exposed_pad
    out = exposed(c)
    e = exposed_pad(c)
    if e is not None and not _real(b.nets.get(e.net, "") if e.net is not None else ""):
        out.add(e.id)
    return out


def checked(c: B.Component) -> bool:
    """A part with a row of pins: three numbered pads or more, not a mounting hole."""
    return not c.mounting and len({p.number for p in c.pads if p.numbered and p.number}) >= 3


def _real(net: str) -> bool:
    return bool(net) and net not in ("-", "?") and not net.startswith("unconnected-")


def _box(it: N.Item) -> tuple[float, float, float, float]:
    pts = [q for s in it.segs for q in s] + list(it.poly or [])
    return (min(q[0] for q in pts) - it.r, min(q[1] for q in pts) - it.r,
            max(q[0] for q in pts) + it.r, max(q[1] for q in pts) + it.r)


def _natural(s: str):
    import re
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


class Check:
    """The question on one board as it stands: its copper (near.items), its
    courtyards, its clearance."""

    def __init__(self, b: B.Board, clearance: float, net_clear: dict | None = None):
        self.b, self.cl = b, clearance
        self.net_clear = net_clear or {}
        self._was: dict = {}             # (ref, pad id) -> its lane's state before new copper (blocks)
        every = N.items(b)
        self.items = [it for it in every if it.kind != "edge"]
        self.edge = next((it for it in every if it.kind == "edge"), None) if b.outline else None
        self.edge_poly = [s_[0] for s_ in self.edge.segs] if self.edge else None
        self.boxes = [_box(it) for it in self.items]
        self.pads_named: dict[str, list[N.Item]] = {}
        for it in self.items:
            if it.kind == "pad":
                self.pads_named.setdefault(it.name, []).append(it)
        self.yards: dict[int, list[tuple[str, tuple]]] = {0: [], 1: []}
        for c in b.components:
            if not c.pads:
                continue
            boxes = [B.pad_box(p) for p in c.pads]
            span = (min(q[0] for q in boxes), min(q[1] for q in boxes), max(q[2] for q in boxes), max(q[3] for q in boxes))
            side = ("B.", "Bottom") if c.side == "Bottom" else ("F.", "Top")
            pts = [q for s in c.shapes if s.layer.endswith("Courtyard") and s.layer.startswith(side) for q in s.points] \
                or [q for s in c.shapes if s.layer.endswith("Courtyard") for q in s.points]
            box = (min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts)) if pts \
                else (span[0] - YARD, span[1] - YARD, span[2] + YARD, span[3] + YARD)
            self.yards[1 if c.side == "Bottom" else 0].append((c.ref, box))     # a courtyard is its side's

    def _open(self, x: float, y: float, lay: int) -> bool:
        """Open space: past every courtyard by the clearance, or at the block's edge."""
        if self.edge is not None:
            if not N._inside(self.edge_poly, (x, y)):
                return True
            if N.gap(N.Item("point", "", "", (lay,), [((x, y), (x, y))]), self.edge) < self.cl:
                return True
        g = self.cl
        return not any(b0 - g < x < b2 + g and b1 - g < y < b3 + g for _r, (b0, b1, b2, b3) in self.yards[lay])

    def _yard_at(self, x: float, y: float, lay: int, own: str) -> str:
        return next((r for r, (b0, b1, b2, b3) in self.yards[lay] if r != own and b0 < x < b2 and b1 < y < b3), "")

    def _need(self, net: str, other: str) -> float:
        return max(self.cl, self.net_clear.get(net, 0.0), self.net_clear.get(other, 0.0))

    def outs(self, c: B.Component, p: B.Pad, ep: set[int]) -> list[tuple[float, float]]:
        """The pad's axis out: a long pad along its own axis, away from its
        part's middle (tuck._axis); a through or square pad both ways across
        its row (a header's pin), never into its part's middle."""
        w, h = p.style.width, p.style.height or p.style.width
        if max(w, h) <= 1.2 * min(w, h) or p.side == "Both":
            others = [q for q in c.pads if q is not p and q.id not in ep and q.numbered]
            if others:
                q = min(others, key=lambda q: math.hypot(q.x - p.x, q.y - p.y))
                rx, ry = q.x - p.x, q.y - p.y
                along = (1.0, 0.0) if abs(rx) >= abs(ry) else (0.0, 1.0)
                n1, n2 = (-along[1], along[0]), (along[1], -along[0])
                mid = (sum(k.x for k in c.pads) / len(c.pads), sum(k.y for k in c.pads) / len(c.pads))
                off = (p.x - mid[0], p.y - mid[1])
                ways = [n for n in (n1, n2) if n[0] * off[0] + n[1] * off[1] > -0.05]
                if p.side == "Both":
                    return sorted(ways or [n1, n2], key=lambda n: -(n[0] * off[0] + n[1] * off[1]))
                if ways:
                    return sorted(ways, key=lambda n: -(n[0] * off[0] + n[1] * off[1]))[:1]
        ax = _axis(c, p)
        return [(float(ax[0]), float(ax[1]))]

    def _lane(self, c, p, own, net, tip, u, lay, wd, local) -> dict:
        """Walk the lane a step at a time: {clear, how, length} or {blocked, item, length}."""
        n = int(RUN / STEP + 1e-9)
        prev = tip
        for i in range(1, n + 1):
            t = i * STEP
            P = (tip[0] + u[0] * t, tip[1] + u[1] * t)
            seg = N.Item("lane", "", net, (lay,), [(prev, P)], wd / 2)
            sx0, sx1 = min(prev[0], P[0]) - wd, max(prev[0], P[0]) + wd
            sy0, sy1 = min(prev[1], P[1]) - wd, max(prev[1], P[1]) + wd
            hits, onto = [], None
            for it, (b0, b1, b2, b3) in local:
                if lay not in it.layers or it is own or not N.blocks(it, "tracks"):
                    continue
                need = 0.0 if it.kind == "keepout" else self._need(net, it.net)
                if b0 > sx1 + need or b2 < sx0 - need or b1 > sy1 + need or b3 < sy0 - need:
                    continue
                mine = it.kind == "pad" and it.name.rsplit(".", 1)[0] == c.ref
                if mine:
                    # the part's own pads hold the clearance whatever their net, or their own spacing where the
                    # footprint sets them closer (a 0.4 mm QFN's 0.15 mm gaps under a 0.2 mm rule)
                    need = min(need, N.gap(own, it))
                g = N.gap(seg, it)
                if not mine and _real(net) and it.net == net and it.kind in ("pad", "track", "via"):
                    if g == 0.0 and onto is None:
                        onto = it
                    continue
                if (it.kind == "keepout" and g == 0.0) or (it.kind != "keepout" and g < need - 1e-6):
                    hits.append((g, it))
            if hits:
                return {"state": "blocked", "item": min(hits, key=lambda gi: gi[0])[1], "length": t - STEP}
            if onto is not None:
                name = onto.name if onto.kind == "pad" else f"{onto.kind} {onto.net}"
                return {"state": "clear", "how": f"{word(u)} onto {name}", "length": t}
            if self._open(P[0], P[1], lay):
                return {"state": "clear", "how": word(u), "length": t}
            prev = P
        # copper-free all the way, and still under courtyards: the first part it runs under
        yard = ""
        for i in range(1, n + 1):
            yard = self._yard_at(tip[0] + u[0] * i * STEP, tip[1] + u[1] * i * STEP, lay, c.ref)
            if yard:
                break
        return {"state": "blocked", "item": None, "yard": yard, "length": RUN}

    def pin(self, c: B.Component, p: B.Pad, ep: set[int] | None = None) -> Pin:
        ep = exposed(c) if ep is None else ep
        net = self.b.nets.get(p.net, "-") if p.net >= 0 else "-"
        # the pad's own item; a part that repeats a number (a shell's pads) has several: the one at this pad
        cands = self.pads_named.get(f"{c.ref}.{p.number}") or [N._poly_item("pad", f"{c.ref}.{p.number}", net, (0,), N._pad_outline(p))]
        own = min(cands, key=lambda it: math.dist(N._centre(it), (p.x, p.y)))
        lays = (0, 1) if p.side == "Both" else ((1,) if p.side == "Bottom" else (0,))
        fine = is_fine(c)               # tuck.standoff's fine row: under 1 mm, more than four pins
        r = RUN + 2.0
        local = [(it, bx) for it, bx in zip(self.items, self.boxes)
                 if bx[0] < p.x + r and bx[2] > p.x - r and bx[1] < p.y + r and bx[3] > p.y - r]
        first = None
        for u in self.outs(c, p, ep):
            tip = (p.x + u[0] * _half(p, *u), p.y + u[1] * _half(p, *u))
            wd = 2 * _half(p, -u[1], u[0])                  # the lane is as wide as the pad across it
            for lay in lays:
                got = self._lane(c, p, own, net, tip, u, lay, wd, local)
                if got["state"] == "clear":
                    return Pin(c.ref, p.number, net, "clear", p.x, p.y, tip, u, lay, got["how"], length=got["length"], fine=fine)
                if first is None:
                    first = (tip, u, lay, got)
        tip, u, lay, got = first
        it = got["item"]
        by, by_ref, at = "", "", None
        if it is None:
            by = got["yard"] or f"no open space within {RUN:g} mm"
            by_ref = got["yard"]
        elif it.kind == "pad":
            by = it.name
            r_ = it.name.rsplit(".", 1)[0]
            by_ref = "" if r_ == c.ref else r_
            at = N.gap(own, it)
        elif it.kind in ("track", "via"):
            by, at = f"{it.kind} {it.net}", N.gap(own, it)
        else:
            by, at = f"{it.kind} {it.name}", N.gap(own, it)
        return Pin(c.ref, p.number, net, "blocked", p.x, p.y, tip, u, lay, "", by, by_ref, at, got["length"], fine)

    def part(self, c: B.Component) -> list[Pin]:
        ep = bare(self.b, c)
        pads = sorted((p for p in c.pads if p.numbered and p.number and p.id not in ep), key=lambda p: _natural(p.number))
        return [self.pin(c, p, ep) for p in pads]

    def add(self, items: list) -> None:
        """New copper (near.Item tracks and vias) laid since the board was read:
        it stands in every lane from now on."""
        for it in items:
            self.items.append(it)
            self.boxes.append(_box(it))
        self._was = {}

    def blocks(self, items: list) -> list[str]:
        """The pins whose lane is clear now and would be blocked with `items`
        added (pcb ground --drops: a drop's via on a crooked stub walled
        the LDO's U2.3). Only lanes whose run can reach the new copper are
        walked again. Adds nothing."""
        if not items:
            return []
        boxes = [_box(it) for it in items]
        was = self._was
        reach = RUN + 1.0
        out = []
        for c in self.b.components:
            if not checked(c) or not any(b0 - reach < c.x < b2 + reach and b1 - reach < c.y < b3 + reach
                                         for b0, b1, b2, b3 in boxes):
                continue
            ep = bare(self.b, c)
            for p in c.pads:
                if not p.numbered or not p.number or p.id in ep:
                    continue
                wd = max(p.style.width, p.style.height or p.style.width) + 1.0
                hit = False
                for u in self.outs(c, p, ep):
                    tip = (p.x + u[0] * _half(p, *u), p.y + u[1] * _half(p, *u))
                    end = (tip[0] + u[0] * RUN, tip[1] + u[1] * RUN)
                    l0, l1 = min(tip[0], end[0]) - wd, min(tip[1], end[1]) - wd
                    l2, l3 = max(tip[0], end[0]) + wd, max(tip[1], end[1]) + wd
                    if any(b0 < l2 and b2 > l0 and b1 < l3 and b3 > l1 for b0, b1, b2, b3 in boxes):
                        hit = True
                        break
                if not hit:
                    continue
                key = (c.ref, p.id)
                if key not in was:
                    was[key] = self.pin(c, p, ep).state
                if was[key] != "clear":
                    continue
                n = len(items)
                self.items += items
                self.boxes += boxes
                try:
                    now = self.pin(c, p, ep).state
                finally:
                    del self.items[-n:]
                    del self.boxes[-n:]
                if now != "clear":
                    out.append(f"{c.ref}.{p.number}")
        return out

    def board(self, refs=None) -> list[Pin]:
        parts = [c for c in self.b.components if checked(c) and (not refs or c.ref in refs)]
        out = []
        for c in sorted(parts, key=lambda c: _natural(c.ref)):
            out += self.part(c)
        return out


MOUTH = 0.85        # mm straight out of a fine-pitch pin's tip that is the pin's own: astar's fence (0.35) and mouth (0.5)


def mouths(b: B.Board) -> list[tuple]:
    """The mouth of every fine-pitch pin's way out: (REF.PIN, net, tip, the point MOUTH mm straight out of
    it, the pad's narrow side). A pin on a net of two pads or more, in a row under 1 mm pitch of more than
    four pins (tuck.rows' fine), its pad longer than wide and on one side of the board. Such a pad takes
    no via of its own and leaves by one track straight off its tip; on a row whose nets interleave (a
    USB-C's two D+ and two D-) a track turns across its neighbours' tips there. astar puts no via of
    another net in it (its fences pass: "no foreign via may stand in its mouth"); a via laid before the
    route is fixed copper to astar, so the verbs that lay one keep the same rule (in_mouth)."""
    from .tuck import rows
    count: dict[int, int] = {}
    for c in b.components:
        for p in c.pads:
            if p.net is not None and p.net >= 0:
                count[p.net] = count.get(p.net, 0) + 1
    out = []
    for c in b.components:
        for r in rows(c):
            if not r["fine"]:
                continue
            u = r["axis"]
            for p in r["pads"]:
                net = b.nets.get(p.net, "") if p.net is not None and p.net >= 0 else ""
                along, across = _half(p, *u), _half(p, -u[1], u[0])
                if not _real(net) or count.get(p.net, 0) < 2 or p.side == "Both" or not p.copper or along < 1.3 * across:
                    continue
                tip = (p.x + u[0] * along, p.y + u[1] * along)
                out.append((f"{c.ref}.{p.number}", net, tip, (tip[0] + u[0] * MOUTH, tip[1] + u[1] * MOUTH), 2 * across))
    return out


def in_mouth(ms: list[tuple], net: str, x: float, y: float, vr: float, clearance: float, width: float,
             net_clear: dict | None = None) -> str | None:
    """The fine-pitch pin (REF.PIN) of another net whose mouth a via of `net` at (x, y), radius `vr`,
    stands in, or None: the via's copper within the clearance of a track run straight out of the pin's
    tip for MOUTH mm, `width` wide or the pad's narrow side where that is less."""
    net_clear = net_clear or {}
    for name, other, a, z, narrow in ms:
        if other == net:
            continue
        need = vr + max(clearance, net_clear.get(net, 0.0), net_clear.get(other, 0.0)) + min(width, narrow) / 2
        if abs(x - a[0]) > need + MOUTH or abs(y - a[1]) > need + MOUTH:
            continue
        if N._seg_pt(a, z, (x, y)) < need - 1e-6:
            return name
    return None


def for_board(path: Path, b: B.Board | None = None) -> Check:
    """The check with the board's own numbers: KiCad's clearance (kicad.rules)
    and each class's clearance."""
    from . import kicad
    from .cli import _class_clearances, _load
    b = b or _load(path)
    return Check(b, kicad.rules(path).clearance, _class_clearances(path, list(b.nets.values())))


def counts(pins: list[Pin]) -> dict:
    return {"pins": len(pins), "clear": sum(p.state == "clear" for p in pins), "blocked": sum(p.state == "blocked" for p in pins)}


def summary(name: str, pins: list[Pin]) -> str:
    k = counts(pins)
    return f"{name}: {k['pins']} pins, {k['blocked']} blocked"


def line(p: Pin, w: int = 0) -> str:
    if p.state == "clear":
        what = f"clear    {p.how}"
    else:
        what = f"BLOCKED  by {p.by}" + (f" at {U.mil(p.at)}" if p.at is not None else "")
    return f"  {p.name:<{w}}  {what}  {p.net if _real(p.net) else '(no net)'}"


def run(a) -> int:
    """pcb egress BOARD [REF ...] [--json]."""
    import json
    chk = for_board(a.file)
    refs = set(a.refs or [])
    missing = sorted(refs - {c.ref for c in chk.b.components})
    if missing:
        raise SystemExit(f"no part {', '.join(missing)} on {a.file.name}")
    pins = chk.board(refs or None)
    blocked = [p for p in pins if p.state == "blocked"]
    by_part: dict[str, list[Pin]] = {}
    for p in pins:
        by_part.setdefault(p.ref, []).append(p)
    if a.json:
        print(json.dumps({"board": str(a.file), "clearance": chk.cl, "pins": [p.as_dict() for p in pins],
                          "parts": [{"ref": r, **counts(ps), "fine_pitch": ps[0].fine} for r, ps in by_part.items()],
                          "counts": counts(pins), "blocked": [p.name for p in blocked]}, indent=1))
        return 1 if blocked else 0
    w = max((len(p.name) for p in pins), default=0)
    for p in pins:
        print(line(p, w))
    for r, ps in by_part.items():
        print(summary(r, ps))
    print(summary("board", pins) + f"  (clearance {U.mil(chk.cl)})")
    if blocked:
        movers = sorted({p.by_ref for p in blocked if p.by_ref}, key=_natural)
        first = next((p for p in blocked if p.by_ref), blocked[0])
        said = ", ".join(sorted({p.name for p in blocked}, key=_natural))
        print(f"next: {said} blocked; " + (f"pcb where {a.file} {first.by_ref} --near {first.name} offers spots for "
              f"{', '.join(movers)}, pcb put {a.file} \"move {first.by_ref} DX DY\" takes one; " if movers else "")
              + f"pcb report {a.file} says each move; pcb look {a.file} --egress shows them")
    else:
        print(f"next: pcb look {a.file} --egress, the picture of it")
    return 1 if blocked else 0
