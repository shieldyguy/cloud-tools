# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The row's spots for pcb propose: every satellite stood in its chip side's row, in the order of
the pins it serves, one more slot the search may take beside its pad slots.

A side is a row of pins (tuck.rows: the pads that leave one side of a part of three pads or
more). A satellite of a side is a part one of whose links (score.links: the near lines, then
the bypass lines; ground pads no link) names a pin of that row. Its key is that pin's spot along
the row: several pins of one side, their mean (the codec's C3 on 13 and 14, a USB clamp on DM
and DP); a second cap on a pin shares the key and follows in line order; ties go to line order.
A part whose links name pins on two sides is a corner part: it is solved into both rows, at the
end of each, and the search takes either. A part with no line is no satellite.

The row solve, per side: the satellites in key order, each at its pose (standing, its linked
pad toward the pin, for a part one pad of which serves the row; lying along the row for a
two-pad part both pads of which do; a part of three pads or more in the turn that keeps its
pads level with their pins best), courtyards touching their neighbours (a hand-laid U11
column on Micro J, style.md rule 2), each moved least from its key with the order fixed: the
one-dimensional legalisation (isotonic regression, pool-adjacent-violators: exact, linear).
Out from the row, the whole column at one distance: the row's standoff (tuck.standoff, or the
owner's `tuck REF MIL` when wider, or the part's own when wider; `--gap MIL` sets it for a
look). Overflow past the row's ends is allowed, as the hand does it; where two sides' overflow
meets at a corner (or a part would land on the owner), the part with the lighter line stops
short (its pad slots remain), said. A part already placed when its owner comes
down (the USB clamp on the ch32, placed about U1 before J1 is placed about it) holds its spot
in the row, and the others take their places round it.

Each satellite is one put line about its pin: `C8.1 beside U1.22, C8.2 up` (beside: the row's
word; the pose word stands it out), `gap MIL` when the row's distance is not the ruled one,
and a trailing `move C8 DX DY` when the solve stands it off its pin's axis (today's grammar,
as the AP63203 record carries its offsets). Each spot is checked against put itself (score.spots
with the legaliser on), so a draft replays exactly. No new word.

Order is measured, never scored (`inversions`): per side, the satellites standing on it,
their order along the row against their keys, the number of pairs out of order.
"""
from __future__ import annotations

import math
import sys
import types
from contextlib import redirect_stdout
from dataclasses import dataclass, field

from . import board as B
from . import units as U

DIRW = {(0, 1): "up", (0, -1): "down", (-1, 0): "left", (1, 0): "right"}
SIDEW = {(0, 1): "top", (0, -1): "bottom", (-1, 0): "left", (1, 0): "right"}
FIXED_W = 1e6            # a part already placed: it holds its spot in the row
LOOSE_MIL = 500.0        # the row picture's distance (half an inch)


def _natural(ref: str):
    import re
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", ref)]


@dataclass
class Tie:
    """A part's links to one side of an owner: its own pads, the owner's pins, the line."""
    ref: str
    own: list            # own pad numbers linked to this side's pins
    pins: list           # owner pin numbers on this side
    weight: int          # the heaviest of its links to this side
    line: int            # the earliest line


@dataclass
class Spot:
    cmd: str
    part: B.Component
    owner: str
    side: tuple          # the row's outward axis
    split: float = 0.0   # mm off the pin's axis along the row


def _pava(y: list[float], w: list[float]) -> list[float]:
    """Isotonic (non-decreasing) least squares fit of y with weights w: pool adjacent violators."""
    blocks = []                      # [mean, weight, count]
    for yi, wi in zip(y, w):
        blocks.append([yi, wi, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0] + 1e-12:
            m2, w2, n2 = blocks.pop()
            m1, w1, n1 = blocks.pop()
            ww = w1 + w2
            blocks.append([(m1 * w1 + m2 * w2) / ww, ww, n1 + n2])
    out = []
    for m, _w, n in blocks:
        out += [m] * n
    return out


def solve_1d(lo: list[float], hi: list[float], target: list[float], weight: list[float]) -> list[float]:
    """Shifts s_i (in the order given) so the intervals [lo_i + s_i, hi_i + s_i] do not overlap
    and keep their order, each least from target_i (weighted squares): exact."""
    n = len(lo)
    if not n:
        return []
    cum, c = [], 0.0
    for i in range(n):
        cum.append(c)
        c += hi[i] - lo[i]
    # z_i = lo_i + s_i, z_{i+1} >= z_i + width_i  <=>  Z_i = z_i - cum_i non-decreasing
    Z = _pava([lo[i] + target[i] - cum[i] for i in range(n)], weight)
    return [Z[i] + cum[i] - lo[i] for i in range(n)]


class RowStage:
    """The satellites of every part with rows, their keys and the row solve, for one search."""

    def __init__(self, comps: dict, links: list, nets: dict, clearance: float, tuck: dict | None = None,
                 lever_mil: float | None = None, geo=None, legal=None):
        """`comps` REF -> Component; `links` score.links; `tuck` REF -> MIL; `lever_mil` --gap;
        `geo`, `legal`: the search's walls (propose.Geo and propose.legal)."""
        self.comps = comps
        self.links = links
        self.nets = nets
        self.cl = clearance
        self.tuck = tuck or {}
        self.lever = lever_mil
        self.geo = geo
        self.legal = legal
        self.owner: dict[str, str] = {}          # satellite -> its owner (the first part with rows it ties to that went down)
        self.dropped: dict[str, str] = {}        # satellite -> why the row did not stand it (the last time it was solved)
        self.lever_said = ""
        self._ties: dict = {}
        self._cache: dict = {}
        self._rowpads: dict = {}

    # ---- who is whose ---------------------------------------------------------------------------

    def _row_of(self, owner: B.Component) -> dict:
        """pin number -> [(axis, pad)] for the owner's row pads (tuck.rows), by its current pose."""
        key = (owner.ref, round(owner.x, 4), round(owner.y, 4), round(owner.angle, 6))
        got = self._rowpads.get(key)
        if got is None:
            from .tuck import rows
            got = {}
            for r in rows(owner):
                for p in r["pads"]:
                    got.setdefault(p.number, []).append((r["axis"], p))
            self._rowpads[key] = got
        return got

    def ties(self, ref: str, owner: str) -> dict:
        """axis -> Tie: ref's links to pins of owner's rows, by side; {} when none."""
        oc = self.comps.get(owner)
        k = (ref, owner, round(oc.angle, 6) if oc is not None else None)
        if k in self._ties:
            return self._ties[k]
        out: dict = {}
        if oc is not None and ref != owner:
            rp = self._row_of(oc)
            for lk in self.links:
                if {lk.a, lk.b} != {ref, owner}:
                    continue
                own, pins = (lk.a_pads, lk.b_pads) if lk.a == ref else (lk.b_pads, lk.a_pads)
                for pin in pins:
                    for axis, _p in rp.get(pin, ()):
                        t = out.get(axis)
                        if t is None:
                            t = out[axis] = Tie(ref, [], [], lk.weight, lk.line)
                        for q in own:
                            if q not in t.own:
                                t.own.append(q)
                        if pin not in t.pins:
                            t.pins.append(pin)
                        t.weight = max(t.weight, lk.weight)
                        t.line = min(t.line, lk.line)
        self._ties[k] = out
        return out

    def has_rows(self, ref: str) -> bool:
        c = self.comps.get(ref)
        return c is not None and bool(self._row_of(c))

    def claim(self, down_ref: str, todo: list[str]) -> list[str]:
        """down_ref has gone down: each part of todo with no owner yet that ties to its rows is
        its satellite now. Returns them, by side and key along the row."""
        if not self.has_rows(down_ref):
            return []
        got = []
        big = self._area(down_ref)
        for r in todo:
            # a satellite is smaller than the part it serves: the USB-C tied to its clamp's pins is the
            # clamp's anchor, not its satellite
            if r not in self.owner and self._area(r) < big and self.ties(r, down_ref):
                self.owner[r] = down_ref
                got.append(r)
        return self.in_row_order(down_ref, got)

    def in_row_order(self, owner: str, refs: list[str]) -> list[str]:
        """refs by their first side (sides in the order of their earliest line), then key, line."""
        oc = self.comps[owner]
        rp = self._row_of(oc)

        def first(r):
            ts = self.ties(r, owner)
            axis, t = min(ts.items(), key=lambda kv: (kv[1].line, kv[0]))
            rx, ry = -axis[1], axis[0]
            pts = [p.x * rx + p.y * ry for pin in t.pins for ax, p in rp.get(pin, ()) if ax == axis]
            return axis, t, (sum(pts) / len(pts) if pts else 0.0)
        got = {r: first(r) for r in refs}
        # each side read from the end its lines start at (the U11 column, written from pin 32 down)
        way = {}
        for axis in {a for a, _t, _k in got.values()}:
            ms = [(k, t.line) for a, t, k in got.values() if a == axis]
            mk = sum(m[0] for m in ms) / len(ms)
            ml = sum(m[1] for m in ms) / len(ms)
            way[axis] = -1 if sum((m[0] - mk) * (m[1] - ml) for m in ms) < -1e-9 else 1

        def k(r):
            axis, t, key = got[r]
            side_line = min(tt.line for a, tt, _k in got.values() if a == axis)
            return (side_line, axis, round(way[axis] * key, 4), t.line, _natural(r))
        return sorted(refs, key=k)

    def _area(self, ref: str) -> float:
        from .against import court
        c = self.comps.get(ref)
        if c is None:
            return 0.0
        b = court(c)
        return (b[2] - b[0]) * (b[3] - b[1])

    def sats_of(self, owner: str) -> list[str]:
        return [r for r, o in self.owner.items() if o == owner]

    # ---- the solve ------------------------------------------------------------------------------

    def _dist(self, owner: B.Component, q: B.Pad, m: B.Component, pp: B.Pad) -> tuple[float, float]:
        """(the row's distance, mm; the ruled default the line need not name)."""
        from .tuck import default_gap, standoff
        ruled, _w = default_gap(owner, q)
        d = ruled
        t = self.tuck.get(owner.ref) or 0.0
        if t * U.MIL > d + 1e-6 and standoff(owner, q) is not None:
            d = t * U.MIL
        if self.lever is not None:
            if self.lever * U.MIL + 1e-6 < d:
                self.lever_said = (f"--gap {self.lever:g}: below {owner.ref}'s standoff ({d / U.MIL:g} mil), "
                                   "which holds: the row stands at the standoff")
            d = max(d, self.lever * U.MIL)
        mine = standoff(m, pp)
        own = max(mine[0] if mine else 0.0, self.tuck.get(m.ref) or 0.0)
        if own * U.MIL > d + 1e-6:
            d = own * U.MIL
        return d, ruled

    def _poses(self, owner: B.Component, m: B.Component, axis: tuple, t: Tie) -> list[tuple[str, B.Component]]:
        """(the line's head, the part where it puts it on the pin's axis) for each pose the row
        takes: standing (one pad serves the row), lying (two pads do), or for a part of three
        pads or more, beside in each turn its far pad's word gives."""
        from .score import spots
        rp = self._row_of(owner)
        rx, ry = -axis[1], axis[0]
        pts = [(p.x * rx + p.y * ry, pin, p) for pin in t.pins for ax, p in rp.get(pin, ()) if ax == axis]
        key = sum(v for v, _n, _p in pts) / len(pts)
        _v, qpin, qpad = min(pts, key=lambda z: (abs(z[0] - key), z[0]))
        p0 = t.own[0]
        pp = next(k for k in m.pads if k.number == p0)
        d, ruled = self._dist(owner, qpad, m, pp)
        g = "" if abs(d - ruled) < 1e-6 else f" gap {round(d / U.MIL, 2):g}"
        head = f"{m.ref}.{p0} beside {owner.ref}.{qpin}{g}"
        nums = sorted({k.number for k in m.pads})
        forms = []
        if len(nums) == 2:
            other = next(n for n in nums if n != p0)
            if other in t.own:
                # lying along the row: its other pad toward the pin it serves
                opin = next((pin for pin in t.pins if pin != qpin), qpin)
                forms.append(f"{head}, {m.ref}.{other} toward {owner.ref}.{opin}")
            else:
                forms.append(f"{head}, {m.ref}.{other} {DIRW[axis]}")
        else:
            far = max(m.pads, key=lambda k: (math.hypot(k.x - pp.x, k.y - pp.y), k.number)).number
            forms.append(head)
            for w in ("up", "down", "left", "right"):
                forms.append(f"{head}, {m.ref}.{far} {w}")
        out, seen = [], set()
        for f in forms:
            view = types.SimpleNamespace(components=[owner, m])
            try:
                with redirect_stdout(sys.stderr):
                    got = spots(view, f, clearance=self.cl, legalise=False)[m.ref]
            except SystemExit:
                continue
            pose = (round(got.x, 4), round(got.y, 4), round(math.degrees(got.angle)) % 360)
            if pose in seen:
                continue
            seen.add(pose)
            out.append((f, got))
        return out

    def _member(self, owner: B.Component, axis: tuple, t: Tie):
        """(head, base part, live point along the row, key, courtyard lo, hi) at the best pose."""
        from .against import court
        from .score import box_gap
        rp = self._row_of(owner)
        rx, ry = -axis[1], axis[0]
        pins = [p for pin in t.pins for ax, p in rp.get(pin, ()) if ax == axis]
        key = sum(p.x * rx + p.y * ry for p in pins) / len(pins)
        m = self.comps[t.ref]
        best = None
        for head, part in self._poses(owner, m, axis, t):
            own = [k for k in part.pads if k.number in t.own]
            live = sum(k.x * rx + k.y * ry for k in own) / len(own)
            d = key - live
            shifted = types.SimpleNamespace(pads=[types.SimpleNamespace(**{**k.__dict__, "x": k.x + d * rx, "y": k.y + d * ry}) for k in own])
            # the turn that keeps each own pad nearest the pins it serves, once stood on its key
            cost = sum(min(box_gap(k, p) for p in pins) for k in shifted.pads)
            lo, hi = self._reach(court(part), rx, ry)
            cand = (round(cost, 4), head, part, live, key, lo, hi)
            if best is None or cand[0] < best[0]:
                best = cand
        if best is None:
            return None
        return best[1:]

    @staticmethod
    def _reach(box, rx, ry):
        vals = [x * rx + y * ry for x in (box[0], box[2]) for y in (box[1], box[3])]
        return min(vals), max(vals)

    def spots(self, owner_ref: str, placed: dict, free: list[str]) -> dict:
        """REF -> [Spot] for each free satellite of owner (one per side it ties to), by the row
        solve at the owner's pose in `placed`; satellites already in `placed` hold their spots.
        Each Spot is where put lands its line (checked by score.spots, the legaliser on)."""
        oc = placed[owner_ref]
        saved = self.comps
        self.comps = dict(self.comps)
        self.comps[owner_ref] = oc
        try:
            # every part placed that ties to the owner's pins holds its spot in the row (the ch32's clamp,
            # placed about U1 before J1 was placed about it, in J1's column), whoever's satellite it is
            fixed_sats = [r for r in sorted(placed, key=_natural) if r != owner_ref and r not in free and self.ties(r, owner_ref)]
            key = (owner_ref, round(oc.x, 4), round(oc.y, 4), round(oc.angle, 6), tuple(sorted(free)),
                   tuple((r, round(placed[r].x, 4), round(placed[r].y, 4), round(placed[r].angle, 6)) for r in fixed_sats))
            if key in self._cache:
                got, why = self._cache[key]
                self.dropped.update(why)
                return got
            got, why = self._solve(owner_ref, oc, placed, free, fixed_sats)
        finally:
            self.comps = saved
        self._cache[key] = (got, why)
        self.dropped.update(why)
        return got

    def _solve(self, owner_ref, oc, placed, free, fixed_sats):
        from .against import court
        from .tuck import _place
        sides: dict = {}
        for r in free:
            for axis, t in self.ties(r, owner_ref).items():
                sides.setdefault(axis, []).append(t)
        out_side: dict = {}
        why: dict = {}
        drop: dict = {axis: set() for axis in sides}          # refs that stop short on that side

        def solve_side(axis):
            rx, ry = -axis[1], axis[0]
            rows = []
            for t in sides[axis]:
                if t.ref in drop[axis]:
                    continue
                mem = self._member(oc, axis, t)
                if mem is None:
                    continue
                head, base, live, k, lo, hi = mem
                rows.append((k, t.line, _natural(t.ref), t, head, base, lo, hi, k - live, 1.0))
            # the satellites already placed hold their spots: in the order by where they stand
            for r in fixed_sats:
                if not self.ties(r, owner_ref).get(axis):
                    continue
                c = placed[r]
                ux, uy = axis
                cy = court(c)
                tip = max(self._reach(B.pad_box(p), ux, uy)[1] for _n, lst in self._row_of(oc).items() for ax, p in lst if ax == axis)
                if self._reach(cy, ux, uy)[1] <= tip + 1e-6:
                    continue                          # it stands elsewhere: an obstacle, not in this row
                lo, hi = self._reach(cy, rx, ry)
                rows.append(((lo + hi) / 2, -1, _natural(r), None, None, c, lo, hi, 0.0, FIXED_W))
            # ties go to line order, read the way the side's lines run: where the earlier lines serve the
            # higher pins (a hand-laid U11 column, written top to bottom from pin 32 down to 23), the earlier
            # line of a tie stands at the higher end too
            free_rows = [z for z in rows if z[3] is not None]
            n = len(free_rows)
            run = 0.0
            if n > 1:
                mk = sum(z[0] for z in free_rows) / n
                ml = sum(z[1] for z in free_rows) / n
                run = sum((z[0] - mk) * (z[1] - ml) for z in free_rows)
            way = -1 if run < -1e-9 else 1
            rows.sort(key=lambda z: (round(z[0], 6), way * z[1], z[2]))
            s = solve_1d([z[6] for z in rows], [z[7] for z in rows], [z[8] for z in rows], [z[9] for z in rows])
            res = {}
            for z, sh in zip(rows, s):
                t = z[3]
                if t is None:
                    continue
                base = z[5]
                dx, dy = round(sh * rx, 4) + 0.0, round(sh * ry, 4) + 0.0
                part = _place(base, base.x + dx, base.y + dy, math.degrees(base.angle))
                cmd = z[4] + (f"; move {t.ref} {dx:.4f} {dy:.4f}" if abs(dx) > 5e-5 or abs(dy) > 5e-5 else "")
                res[t.ref] = Spot(cmd, part, owner_ref, axis, abs(sh) if abs(sh) > 5e-5 else 0.0)
            return res

        for axis in sides:
            out_side[axis] = solve_side(axis)
        # the corners and the owner: a part on the owner, or on a part of another side, stops short
        # (the lighter line), and its side is solved again without it
        weight = {(axis, t.ref): (t.weight, -t.line) for axis, ts in sides.items() for t in ts}
        for _round in range(64):
            bad = None
            og = self.geo(oc) if self.geo else None
            items = [(axis, r, sp) for axis, d in out_side.items() for r, sp in d.items()]
            for axis, r, sp in items:
                if og is not None and not self.legal(self.geo(sp.part), og, self.cl):
                    bad = (axis, r, f"its spot in {owner_ref}'s {SIDEW.get(axis, 'row')} row lands on {owner_ref}")
                    break
                for r2 in fixed_sats:
                    if not self.legal(self.geo(sp.part), self.geo(placed[r2]), self.cl):
                        bad = (axis, r, f"its spot in {owner_ref}'s {SIDEW.get(axis, 'row')} row lands on {r2}, placed before {owner_ref}")
                        break
                if bad:
                    break
            if bad is None:
                for i, (a1, r1, s1) in enumerate(items):
                    for a2, r2, s2 in items[i + 1:]:
                        if a1 == a2 or r1 == r2:
                            continue
                        if not self.legal(self.geo(s1.part), self.geo(s2.part), self.cl):
                            lose = (a1, r1, r2, a2) if weight[(a1, r1)] < weight[(a2, r2)] or (
                                weight[(a1, r1)] == weight[(a2, r2)] and _natural(r1) > _natural(r2)) else (a2, r2, r1, a1)
                            bad = (lose[0], lose[1], f"the corner: its spot in {owner_ref}'s {SIDEW.get(lose[0], 'row')} row meets "
                                                     f"{lose[2]}'s in the {SIDEW.get(lose[3], 'other')} row, whose line weighs more")
                            break
                    if bad:
                        break
            if bad is None:
                break
            axis, r, w = bad
            drop[axis].add(r)
            why[r] = w
            out_side[axis] = solve_side(axis)
        # each spot where put lands its line, the legaliser on (a draft replays as drafted)
        got: dict = {}
        from .score import spots
        for axis, d in out_side.items():
            for r, sp in d.items():
                view = types.SimpleNamespace(components=[oc, self.comps[r]])
                try:
                    with redirect_stdout(sys.stderr):
                        land = spots(view, sp.cmd, clearance=self.cl, legalise=True)[r]
                except SystemExit:
                    why[r] = f"put would not take `{sp.cmd}`"
                    continue
                if math.hypot(land.x - sp.part.x, land.y - sp.part.y) > 0.005:
                    why[r] = f"put lands `{sp.cmd}` {math.hypot(land.x - sp.part.x, land.y - sp.part.y):.2f} mm off the row's spot"
                    continue
                got.setdefault(r, []).append(sp)
        for r in got:
            why.pop(r, None)
        return got, why


# ---- the instrument -----------------------------------------------------------------------------

def inversions(b: B.Board, links: list) -> list[dict]:
    """Per side of every part with rows that a line ties parts to: the satellites standing on
    that side (beyond its pin tips, nearer that side than any other), along the row, and the
    pairs whose order is not their keys' order. Measured, never scored."""
    from .against import court
    from .tuck import rows
    comps = {c.ref: c for c in b.components}
    st = RowStage(comps, links, b.nets, 0.2)
    owners = sorted({r for lk in links for r in (lk.a, lk.b) if r in comps and st.has_rows(r)}, key=_natural)
    out = []
    for o in owners:
        oc = comps[o]
        ocy = court(oc)
        cx, cy = (ocy[0] + ocy[2]) / 2, (ocy[1] + ocy[3]) / 2
        by_side: dict = {}
        for r in sorted(comps, key=_natural):
            if r == o:
                continue
            ts = st.ties(r, o)
            if not ts:
                continue
            c = comps[r]
            # the side it stands on: the outward axis its centre is furthest past the owner's courtyard along
            best = None
            for r_ in rows(oc):
                ux, uy = r_["axis"]
                half = ((ocy[2] - ocy[0]) * abs(ux) + (ocy[3] - ocy[1]) * abs(uy)) / 2
                past = (c.x - cx) * ux + (c.y - cy) * uy - half
                if best is None or past > best[0]:
                    best = (past, r_["axis"])
            if best is None or best[0] <= 0 or best[1] not in ts:
                continue
            axis = best[1]
            t = ts[axis]
            rp = st._row_of(oc)
            rx, ry = -axis[1], axis[0]
            pins = [p for pin in t.pins for ax, p in rp.get(pin, ()) if ax == axis]
            key = sum(p.x * rx + p.y * ry for p in pins) / len(pins)
            own = [k for k in c.pads if k.number in t.own]
            at = sum(k.x * rx + k.y * ry for k in own) / len(own) if own else c.x * rx + c.y * ry
            by_side.setdefault(axis, []).append((r, key, at))
        for axis, ms in sorted(by_side.items(), key=lambda kv: SIDEW.get(kv[0], "")):
            if len(ms) < 2:
                inv = []
            else:
                inv = [(a, b_) for i, a in enumerate(ms) for b_ in ms[i + 1:]
                       if abs(a[1] - b_[1]) > 1e-6 and (a[1] - b_[1]) * (a[2] - b_[2]) < 0]
            rx, ry = -axis[1], axis[0]
            word = {(-1, 0): ("left", "right"), (1, 0): ("right", "left"), (0, 1): ("above", "below"), (0, -1): ("below", "above")}[(rx, ry)]
            pairs = []
            for a, b_ in inv:
                hi_ = a if a[2] > b_[2] else b_
                lo_ = b_ if hi_ is a else a
                pairs.append(f"{hi_[0]} {word[0]} of {lo_[0]}")
            ms_sorted = [m[0] for m in sorted(ms, key=lambda m: m[2])]
            out.append({"owner": o, "side": SIDEW.get(axis, str(axis)), "parts": ms_sorted, "inversions": len(inv), "pairs": pairs})
    return out


def inversions_said(rep: list[dict]) -> str:
    """One line: the sides with an inversion named, then how many are sorted."""
    if not rep:
        return "order: no satellite stands in a row"
    bad = [d for d in rep if d["inversions"]]
    good = sum(1 for d in rep if not d["inversions"] and len(d["parts"]) > 1)       # a side of one part is no order
    parts = [f"{d['owner']} {d['side']} row {d['inversions']} inversion{'s' if d['inversions'] != 1 else ''}, {'; '.join(d['pairs'])}" for d in bad]
    if not bad and not good:
        return "order: no row has two satellites"
    return "order: " + ("; ".join(parts) + f"; {good} other side{'s' if good != 1 else ''} of two or more sorted" if bad
                        else f"every side sorted ({good} side{'s' if good != 1 else ''} of two or more)")
