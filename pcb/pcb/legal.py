# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The legaliser under every put: the asked spot, or the nearest legal one, and what bound it.

A put line is never refused for landing on something (a refusal is the tool
having an opinion). The part takes the nearest legal spot that keeps what the line asked,
nothing else moves, and the sentence names what bound it:

    C3 1.9 mm out instead of 1.5 (U1's standoff), then 2.4 (R2's courtyard)

Legal is put's one landing test, against.clash (courtyard on courtyard on one side; a pad
inside the board's clearance of another net's pad on a shared copper layer), and outside
every row's standoff (tuck.in_standoff: 100 mil off a fine-pitch row, 60 off a coarse one,
pad edge to the row's pin tips). A `gap` on the line names the standoff to its anchor's row;
a third part's row still binds. When the board has a real outline (not seed's placeholder)
and the asked spot is inside it, the outline's box is a wall.

The solve is exact, after the field's legaliser (difference constraints, the
pcbplace issue's local repair): every obstacle is an open box in displacement space (the set
of shifts that would clash), courtyards and standoffs exactly, a pad pair's clearance as its
square box (conservative at the corners only). The nearest legal shift is the origin, the
projection of the origin on a box edge, or a corner of two edges; every such candidate is
tried nearest first and the winner is re-measured with clash and in_standoff themselves. The binding chain is the boxes the straight path
from the asked spot to the taken one passes through, in the order it leaves them.

The search keeps the line's relation first (an `against` part slides out along the pin's
axis, the ray; a `beside` part slides along the edge and out, while it still faces the
anchor's edge), then drops it (off level, or past the edge's end) within REACH; the pose
never changes (a snap relocates a decision, it does not overrule it). Ties go to the open degree of freedom, then to a fixed order: the same board and line
give the same spot, so a record of the line as asked replays to the same place.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import board as B
from . import units as U

REACH = 5.0          # mm the legaliser looks from the asked spot
BEYOND = 20.0        # mm it looks for the nearest spot to name when REACH has none
EPS = 0.0001         # mm every box grows by, so a spot written to 0.1 um (put writes 4 places) still clears it
COURT_TOL = 0.01     # against.COURT_TOL, repeated to keep this module below against


@dataclass(frozen=True)
class Box:
    """Open box of shifts (dx, dy) of the moving part that land it on `ref`'s `kind`."""
    x0: float
    y0: float
    x1: float
    y1: float
    ref: str
    kind: str          # courtyard | pads | standoff | outline

    def said(self, mover: str) -> str:
        if self.kind == "standoff":
            return f"{self.ref}'s standoff"
        if self.kind == "standoff-own":
            return f"{mover}'s own standoff off {self.ref}'s pads"
        if self.kind == "pads":
            return f"{self.ref}'s pads"
        if self.kind == "outline":
            return "the outline"
        return f"{self.ref}'s courtyard"


def _bx(c: B.Component):
    from .against import court
    return court(c)


def _pads_box(c):
    from .tuck import _pads_box as pb
    return pb(c)


def _layers(p):
    return {"Top", "Bottom"} if p.side == "Both" else {p.side}


def _reach(box, nx, ny):
    vals = [x * nx + y * ny for x in (box[0], box[2]) for y in (box[1], box[3])]
    return min(vals), max(vals)


def _axis_box(u: tuple, iu: tuple, ir: tuple) -> tuple:
    """A box given as an interval along u (axis-aligned unit) and one along r = (-uy, ux), as x and y intervals."""
    ux, uy = u
    rx, ry = -uy, ux

    def to(axis_sign, iv):
        a, b = iv
        return (a, b) if axis_sign > 0 else (-b, -a)
    if ux != 0:
        xi, yi = to(ux, iu), to(ry, ir)
    else:
        yi, xi = to(uy, iu), to(rx, ir)
    return xi[0], yi[0], xi[1], yi[1]


def boxes(moving: list, others: list, clearance: float, need_for, excused=frozenset()) -> list[Box]:
    """The forbidden shifts of the rigid unit `moving` against each part of `others`.
    `need_for(m_ref, o_ref)` is the named standoff (mm) for that pair, or None for the ruled
    one; `excused` the (m, o) pairs that clashed before the line and stay excused (put's own
    rule: an old overlap is never deepened by refusal nor healed by force; repair is local)."""
    from .tuck import _row_said, rows
    out: list[Box] = []
    for m in moving:
        cm, pm = _bx(m), _pads_box(m)
        mrows = rows(m)
        for o in others:
            if (m.ref, o.ref) not in excused:
                cy = None
                if m.side == o.side:
                    co = _bx(o)
                    x0, x1 = co[0] - cm[2] + COURT_TOL, co[2] - cm[0] - COURT_TOL
                    y0, y1 = co[1] - cm[3] + COURT_TOL, co[3] - cm[1] - COURT_TOL
                    if x1 > x0 and y1 > y0:
                        cy = Box(x0 - EPS, y0 - EPS, x1 + EPS, y1 + EPS, o.ref, "courtyard")
                        out.append(cy)
                for p in m.pads:
                    bp = B.pad_box(p)
                    for q in o.pads:
                        if p.net >= 0 and p.net == q.net or not (_layers(p) & _layers(q)):
                            continue
                        bq = B.pad_box(q)
                        g = clearance + EPS
                        bx = Box(bq[0] - bp[2] - g, bq[1] - bp[3] - g, bq[2] - bp[0] + g, bq[3] - bp[1] + g, o.ref, "pads")
                        if cy is not None and cy.x0 <= bx.x0 and cy.y0 <= bx.y0 and bx.x1 <= cy.x1 and bx.y1 <= cy.y1:
                            continue        # inside the courtyard's box: it forbids nothing more
                        out.append(bx)
            need_named = need_for(m.ref, o.ref)
            # a row of o's, the moving part's pads coming at it (shift +d), and a row of m's, o's pads coming at it (shift -d)
            for owner, other, sign, kind in ((o, m, 1.0, "standoff"), (m, o, -1.0, "standoff-own")):
                orows = rows(owner) if owner is o else mrows
                for r in orows:
                    mil, _why = _row_said(owner, r)
                    need = need_named if need_named is not None else mil * U.MIL
                    u = r["axis"]
                    rx, ry = -u[1], u[0]
                    tip = max(_reach(B.pad_box(p), *u)[1] for p in r["pads"])
                    lo = min(_reach(B.pad_box(p), rx, ry)[0] for p in r["pads"])
                    hi = max(_reach(B.pad_box(p), rx, ry)[1] for p in r["pads"])
                    lays = set().union(*(_layers(p) for p in r["pads"]))
                    for q in other.pads:
                        if not (_layers(q) & lays):
                            continue
                        bq = B.pad_box(q)
                        n0, n1 = _reach(bq, *u)
                        l0, l1 = _reach(bq, rx, ry)
                        iu = (tip + 1e-3 - n1, tip + need - 0.005 - n0)        # the pad's relative shift along the row's axis
                        ir = (lo - l1 + 1e-3, hi - l0 - 1e-3)                   # and across the row's span
                        if iu[1] <= iu[0] or ir[1] <= ir[0]:
                            continue
                        x0, y0, x1, y1 = _axis_box(u, iu, ir)
                        if sign < 0:
                            x0, y0, x1, y1 = -x1, -y1, -x0, -y0
                        out.append(Box(x0 - EPS, y0 - EPS, x1 + EPS, y1 + EPS, o.ref, kind))
    return out


def wall_box(moving: list, wall: tuple | None) -> tuple | None:
    """The shifts that keep the unit inside the outline's box, when it stands inside it as asked."""
    if wall is None:
        return None
    bs = [_bx(m) for m in moving] + [_pads_box(m) for m in moving]
    u = (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))
    if u[0] < wall[0] or u[1] < wall[1] or u[2] > wall[2] or u[3] > wall[3]:
        return None             # asked off it, or across it: a staging move, not the wall's business
    return (wall[0] - u[0], wall[1] - u[1], wall[2] - u[2], wall[3] - u[3])


@dataclass
class Region:
    """Where a rung may look: `n` the out normal (shift . n >= 0 when set), `ray` on n alone,
    `t` the bounds of shift . e (e = n turned a quarter CCW) when set."""
    n: tuple | None = None
    ray: bool = False
    t: tuple | None = None

    def lines(self):
        xs, ys = [0.0], [0.0]
        if self.t is not None and self.n is not None:
            ex, ey = -self.n[1], self.n[0]
            for v in self.t:
                (xs if ex else ys).append(v * (ex or ey))
        return xs, ys


def solve(bxs: list[Box], region: Region, reach: float, wall: tuple | None, check=None, tries: int = 40):
    """The nearest shift in `region` within `reach` that is in no box and inside the wall,
    ties to the open degree of freedom; `check(dx, dy)` re-measures a candidate exactly
    (the boxes are conservative only at a pad pair's corners). None when there is none."""
    xs, ys = region.lines()
    lim = reach + 1e-9
    near = [b for b in bxs if b.x1 > -lim and b.x0 < lim and b.y1 > -lim and b.y0 < lim]
    for b in near:
        xs += [b.x0, b.x1]
        ys += [b.y0, b.y1]
    if wall is not None:
        xs += [wall[0], wall[2]]
        ys += [wall[1], wall[3]]
    xs = np.unique(np.round(np.array(xs), 9))
    ys = np.unique(np.round(np.array(ys), 9))
    xs, ys = xs[np.abs(xs) <= lim], ys[np.abs(ys) <= lim]
    if region.ray:
        nx, ny = region.n
        if nx:
            xs, ys = xs[xs * nx >= -1e-12], np.zeros(1)
        else:
            xs, ys = np.zeros(1), ys[ys * ny >= -1e-12]
    B0 = np.array([[b.x0, b.y0, b.x1, b.y1] for b in near]).reshape(-1, 4)
    keep_x, keep_y = [], []
    # line by line: the boxes that span this x forbid open intervals of y; the candidates left are the free ones
    for x in xs:
        sel = B0[(B0[:, 0] < x - 1e-8) & (B0[:, 2] > x + 1e-8)]
        Y = ys
        if len(sel):
            inside = ((Y[None, :] > sel[:, 1:2] + 1e-8) & (Y[None, :] < sel[:, 3:4] - 1e-8)).any(axis=0)
            Y = Y[~inside]
        if len(Y):
            keep_x.append(np.full(len(Y), x))
            keep_y.append(Y)
    if not keep_x:
        return None
    X, Y = np.concatenate(keep_x), np.concatenate(keep_y)
    D = np.hypot(X, Y)
    ok = D <= lim
    if region.n is not None:
        nx, ny = region.n
        ok &= X * nx + Y * ny >= -1e-9
        if region.t is not None:
            ex, ey = -ny, nx
            t = X * ex + Y * ey
            ok &= (t >= region.t[0] - 1e-9) & (t <= region.t[1] + 1e-9)
    if wall is not None:
        ok &= (X >= wall[0] - 1e-9) & (X <= wall[2] + 1e-9) & (Y >= wall[1] - 1e-9) & (Y <= wall[3] + 1e-9)
    X, Y, D = X[ok], Y[ok], D[ok]
    if not len(X):
        return None
    if region.n is not None:
        nx, ny = region.n
        s = X * nx + Y * ny
        t = X * -ny + Y * nx
        order = np.lexsort((Y, X, -t, np.abs(t), np.round(s, 6), np.round(D, 6)))     # least shift, then along the edge (less out), then less aside
    else:
        order = np.lexsort((Y, X, np.round(D, 6)))
    for i in order[:tries]:
        dx, dy = float(X[i]) + 0.0, float(Y[i]) + 0.0
        if check is None or check(dx, dy):
            return dx, dy
    return None


def chain(bxs: list[Box], dx: float, dy: float) -> list[tuple[Box, float]]:
    """The boxes the straight path from the asked spot to (dx, dy) passes through, each with
    how far along the path (mm) it lets go, in that order, one per part and kind."""
    L = math.hypot(dx, dy)
    out: dict[tuple[str, str], tuple[Box, float]] = {}
    for b in bxs:
        lo, hi = 0.0, 1.0
        for p0, d, a, z in ((0.0, dx, b.x0, b.x1), (0.0, dy, b.y0, b.y1)):
            if abs(d) < 1e-12:
                if not (a < p0 < z):
                    lo, hi = 1.0, 0.0
                continue
            t0, t1 = sorted(((a - p0) / d, (z - p0) / d))
            lo, hi = max(lo, t0), min(hi, t1)
        if hi > lo and lo < 1.0 - 1e-9:
            key = (b.ref, b.kind)
            if key not in out or hi > out[key][1] / max(L, 1e-12):
                out[key] = (b, hi * L)
    return sorted(out.values(), key=lambda v: (v[1], v[0].ref, v[0].kind))


def verify(moving: list, others: list, clearance: float, need_for, excused=frozenset()) -> list[str]:
    """What the exact gates still find at the unit's spot: [] when legal."""
    from .against import clash
    from .tuck import in_standoff
    bad = []
    for m in moving:
        for o in others:
            if (m.ref, o.ref) not in excused:
                w = clash(m, o, clearance)
                if w:
                    bad.append(f"{o.ref} {w[0]}")
            s = in_standoff(m, o, need_for(m.ref, o.ref))
            if s:
                bad.append(f"{o.ref} standoff")
    return bad
