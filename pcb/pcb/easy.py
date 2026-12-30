# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Easy's test: does a run fit between two pads -- a straight, an L or one 45,
nothing of another net in the way, no longer than STRETCH times the gap.

`pcb wire --near --easy` lays a run where this says it fits; `pcb tuck`
places a near line's part where it says so; `pcb report` calls a near line
met only when it does. One test, so a placement the report reads as tight is
one easy can lay (power-buck-2: tuck and the report read the loop as
tight by pad distance, and easy skipped every run of it, "the pads are not in
line", "straight run blocked by C1.1").

Two pads on opposite sides of the board join through it: through(), one via
beside one of them and a run from each to it, held to the same length.

A near line spans nets (a cap's two pads with the pins they span): each net's
pads on it must join by runs that fit, one spanning tree; a ground net's are
the pour's and the vias', placement only, and a pad alone on its net on the
line is placement only.
"""
from __future__ import annotations

import math

from . import units as U
from . import route
from .tuck import is_ground

STRETCH = 1.5           # a run at most this times the pads' straight gap, and 0.2 mm (pcb wire's own)
VIA_REACH = 1.0         # mm: a through link's via stands no farther than this past OWN_PAD off the pad it is beside (pcb via's --reach)
VIA_STEP = 0.1          # mm: its spots are this far apart along each line out of the pad (pcb via's step)


class Run(list):
    """A run's corners, with each segment's width (`widths`): a run that
    leaves a pin by a neck is narrower for its first or last leg."""
    widths: list = []


def fit(cl, pads, p1, n1: str, p2, n2: str, lay: int, wd: float, clearance: float,
        pad_rule: dict | None = None, stretch: float = STRETCH, net_clear: dict | None = None, veto=None):
    """(path, how) when a run fits from p1 to p2 (a pad or a route.Landing) on
    layer `lay` at width `wd`, else (None, why). `cl` is a route.Claims grown
    for `wd`; `pads` every (ref, pad) on the layer, checked exactly in each
    pad's own frame (the claim grid is a cell coarser than the clearance).
    `net_clear`: net id to its class clearance; a run keeps the larger of
    its own net's and the pad's net's off a pad (hbridge: ISENSE's
    1.5 mm run 0.233 mm off OUT1 and OUT2, both in the 0.3 mm MOTOR class).
    `veto(path)`: the caller's own refusal of a shape the grid and the pads
    leave clear, a reason or None (pcb wire's tapped pins and tap runs, of
    the run's own net, which the grid lets it touch); a vetoed shape is
    passed over for the next shortest, never the whole pair refused for it.

    A run that will not lay straight off a pin of a part with a row of pads
    leaves it by a neck (escape()): out along the pad's own axis past its
    tip at the pad's narrow side (or the run's width, if less), until the
    full width clears the pads beside it, then the run from there. hbridge's
    ISENSE off a 1.27 mm SOIC pin, ch32's USB and LED pins off a 0.4 mm QFN.
    The path comes back a Run with each leg's width."""
    plain = _fit(cl, pads, p1, n1, p2, n2, lay, wd, clearance, pad_rule, stretch, net_clear, None, None, veto)
    if plain[0] is not None:
        return plain
    e1 = escapes(pads, p1, wd, lay, clearance, pad_rule, net_clear)
    # a landing on a pad (pcb wire's) necks off that pad as a pad end does
    q2 = p2 if hasattr(p2, "number") else (next((q for r, q in pads if f"{r}.{q.number}" == p2.on), None)
                                             if getattr(p2, "kind", "") == "pad" else None)
    e2 = escapes(pads, q2, wd, lay, clearance, pad_rule, net_clear) if q2 is not None else []
    for a, b in [(x, None) for x in e1] + [(None, y) for y in e2] + [(x, y) for x in e1[:6] for y in e2[:6]]:
        got = _fit(cl, pads, p1, n1, p2, n2, lay, wd, clearance, pad_rule, stretch, net_clear, a, b, veto)
        if got[0] is not None:
            return got
    return plain


def _lower(p, q, pad) -> float:
    """A bound under cli._seg_rect_gap(p, q, pad), cheap: the pad's centre off
    the segment less its half diagonal."""
    hw, hh = pad.style.width / 2, (pad.style.height or pad.style.width) / 2
    (ax, ay), (bx, by) = p, q
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((pad.x - ax) * dx + (pad.y - ay) * dy) / L2))
    return math.hypot(pad.x - ax - t * dx, pad.y - ay - t * dy) - math.hypot(hw, hh) - 1e-6


def _need(pad_rule, net_clear, ref, clearance, n1, n2) -> float:
    nc = net_clear or {}
    return max((pad_rule or {}).get(ref, clearance), nc.get(n1, 0.0), nc.get(n2, 0.0))


def escapes(pads, p, wd: float, lay: int, clearance: float, pad_rule=None, net_clear=None) -> list:
    """A pad's ways out by a neck, nearest first: (the neck's far end, its
    width, how far past the pad's edge). Out along the pad's own axis away
    from its part's centre, then on a two-pad part along the perpendiculars
    (a cap's pad left by its side, hbridge's C8.1 beside its own GND pad);
    never in, and never sideways along a pin row; at
    the pad's narrow side or `wd` if less, to each point, 0.05 mm a step
    past the edge and up to 1.5 mm, where the neck clears every other net's
    pad and a run `wd` wide could start; off a two-pad part only when the run
    is wider than the pad. The first few spots per direction:
    a nearer one where the run from it turns into a neighbour, a farther
    one past it (hbridge's ISENSE, up past OUT1's and OUT2's pin tips)."""
    from .cli import _seg_rect_gap
    from .power import _pad_axes
    ref = next((r for r, q in pads if q is p), None)
    mine = [q for r, q in pads if r == ref]
    if ref is None or len(mine) < 2:
        return []
    if len(mine) == 2 and wd <= min(p.style.width, p.style.height or p.style.width) + 1e-6:
        return []           # a two-pad part's pad as wide as the run needs no neck: no new shape off it (io's 19 mm R3.1 run)
    cx, cy = sum(q.x for q in mine) / len(mine), sum(q.y for q in mine) / len(mine)
    centre = type("C", (), {"x": cx, "y": cy})()
    wn = min(wd, p.style.width, p.style.height or p.style.width)
    others = [(r, q) for r, q in pads if q.net != p.net]
    out = []
    # sideways only off a two-pad part: along a pin row a sideways neck runs past the next pin
    for ux, uy, ext in _pad_axes(centre, p)[:3 if len(mine) == 2 else 1]:
        took = 0
        for i in range(0, 31):
            t = 0.05 * i
            S = (round(p.x + ux * (ext + t), 4), round(p.y + uy * (ext + t), 4))
            ok = True
            for r, q in others:
                need = _need(pad_rule, net_clear, r, clearance, p.net, q.net)
                if _lower((p.x, p.y), S, q) >= max(wn, wd) / 2 + need:
                    continue            # too far off for either test: the bound is never more than the gap
                if _seg_rect_gap((p.x, p.y), S, q) < wn / 2 + need - 1e-4 or _seg_rect_gap(S, S, q) < wd / 2 + need - 1e-4:
                    ok = False
                    break
            if ok:
                out.append((S, wn, t))
                took += 1
                if took >= 12:
                    break
    return sorted(out, key=lambda e: e[2])


def _fit(cl, pads, p1, n1, p2, n2, lay, wd, clearance, pad_rule, stretch, net_clear, e1, e2, veto=None):
    from .cli import _seg_rect_gap
    A = route.Landing(*e1[0], p1.side, p1.net, None, "neck", n1) if e1 else p1
    B = route.Landing(*e2[0], p2.side, p2.net, None, "neck", n2) if e2 else p2
    owners = (n1, n2)
    if e1 or e2:
        # the neck's far end stands in its neighbours' grown cells; the pads are checked exactly below
        owners += tuple(f"{r}.{q.number}" for r, q in pads)
    fits, why = route.shapes(cl, A, B, owners, lay)
    if not fits:
        return None, why + "; no straight, L or 45 fits"
    gap = math.dist((p1.x, p1.y), (p2.x, p2.y))
    # every shape the grid leaves clear, checked exactly; the shortest wins, and between two of one
    # length (the two L's, the two 45's) the one whose bend keeps the run farther off other pads
    best, refused, others = None, "", None
    for mid, how in fits:
        path = Run(([(p1.x, p1.y)] if e1 else []) + list(mid) + ([(p2.x, p2.y)] if e2 else []))
        path.widths = ([e1[1]] if e1 else []) + [wd] * (len(mid) - 1) + ([e2[1]] if e2 else [])
        run = sum(math.dist(p, q) for p, q in zip(path, path[1:]))
        if run > stretch * gap + 0.2:
            refused = refused or f"a {run:.2f} mm run for a {gap:.2f} mm gap"
            continue
        why_not = veto(path) if veto else None
        if why_not:
            # the shortest shape grazes what the caller keeps clear (a tap's fence: the
            # shortest-first 45 ran along T1's tap run, and the L that fits was never tried)
            refused = refused or why_not
            continue
        # a pair is read exactly only where its bound says it could matter: the pad's centre
        # off the segment less its half diagonal is never more than the exact gap (io-mcp23017,
        # Night: every pad sampled at 0.02 mm along every shape, 585 s of tuck)
        # (the bound inline, each pad's half diagonal and rule read once a fit; a pair 10 mm clear
        # by the bound is never read, room being capped at 10: io, 39 million bounds)
        if others is None:
            others = [(ref, pad, pad.x, pad.y,
                       math.hypot(pad.style.width / 2, (pad.style.height or pad.style.width) / 2) + 1e-6,
                       _need(pad_rule, net_clear, ref, clearance, p1.net, pad.net))
                      for ref, pad in pads if pad.net != p1.net]
        pairs = []
        for (p, q), w in zip(zip(path, path[1:]), path.widths):
            (ax, ay), (bx, by) = p, q
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            x0, x1, y0, y1 = min(ax, bx), max(ax, bx), min(ay, by), max(ay, by)
            for ref, pad, px, py, rad, nd in others:
                need = w / 2 + nd
                far = 10.0 + need + rad
                if px < x0 - far or px > x1 + far or py < y0 - far or py > y1 + far:
                    continue
                t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
                pairs.append((math.hypot(px - ax - t * dx, py - ay - t * dy) - rad - need, p, q, need, ref, pad))
        bad, spares = None, {}
        for i, (lo, p, q, need, ref, pad) in enumerate(pairs):
            if lo < -1e-4:              # the first pair in the order that breaks the clearance, as said
                spares[i] = _seg_rect_gap(p, q, pad) - need
                if spares[i] < -1e-4:
                    bad = f"within the clearance of {ref}.{pad.number}"
                    break
        if bad:
            refused = refused or bad
            continue
        room = min(spares.values(), default=math.inf)
        for lo, i in sorted((t[0], i) for i, t in enumerate(pairs)):
            if lo >= min(room, 10.0):
                break                   # no pair farther can make the room less
            if i not in spares:
                _lo, p, q, need, _ref, pad = pairs[i]
                room = min(room, _seg_rect_gap(p, q, pad) - need)
        key = (round(run, 3), -round(min(room, 10.0), 3))
        if best is None or key < best[0]:
            best = (key, path, how, run)
    if best is None:
        return None, refused
    _k, path, how, run = best
    necks = [f"necked {U.mil(e[1])} off {n} to {e[2]:.2f} mm past its edge" for e, n in ((e1, n1), (e2, n2)) if e]
    return path, f"{how}, {run:.2f} mm, {U.mil(wd)}" + "".join(f", {x}" for x in necks)


class Link:
    """A through link as laid: the via's spot, and each pad's run to it as
    (layer, Run), the pad's end first."""

    def __init__(self, via, legs, run, gap):
        self.via, self.legs, self.run, self.gap = via, legs, run, gap


def via_spots(p1, p2, via: float) -> list:
    """Every spot the via of a through link between two pads may stand, with
    nothing but the two pads on the board: (mm of straight line pad centre
    to spot to pad centre, x, y), least first. A spot is beside one of the
    two pads as pcb via puts a pad's via: on a line from that pad's centre
    at 0, 45 or 90 degrees, VIA_STEP apart, the via's copper near.OWN_PAD
    (0.15 mm) off that pad's copper and up to VIA_REACH (1 mm) further,
    and OWN_PAD or more off the other pad's: never in a pad. The first
    spot's length is the pair's gap."""
    from .cli import _seg_rect_gap
    from .near import OWN_PAD
    r = via / 2
    seen, out = set(), []
    for p, o in ((p1, p2), (p2, p1)):
        for ux, uy in route.DIRS:
            k = 0
            while True:
                k += 1
                x, y = round(p.x + ux * k * VIA_STEP, 4), round(p.y + uy * k * VIA_STEP, 4)
                g = _seg_rect_gap((x, y), (x, y), p) - r
                if g > OWN_PAD + VIA_REACH + 1e-6:
                    break
                if g < OWN_PAD - 1e-6 or (x, y) in seen or _seg_rect_gap((x, y), (x, y), o) - r < OWN_PAD - 1e-6:
                    continue
                seen.add((x, y))
                out.append((math.dist((p1.x, p1.y), (x, y)) + math.dist((x, y), (p2.x, p2.y)), x, y))
    out.sort()
    return out


def through(cl, pads, p1, n1: str, p2, n2: str, wd: float, via: float, clearance: float,
            pad_rule: dict | None = None, stretch: float = STRETCH, net_clear: dict | None = None,
            veto=None, via_why=None):
    """(Link, how) when two pads of one net on opposite sides of the board
    join through it, else (None, why): one via and a run from each pad to
    it on that pad's side, each run by fit()'s test (a straight, an L or
    one 45, nothing of another net in the way). `pads`: layer -> every
    (ref, pad) on it; `cl` a route.Claims grown for `wd`.

    The via stands on one of via_spots(): beside one of the two pads, on a
    line from its centre at 0, 45 or 90 degrees, off both. The pair's gap
    is the least copper the link could be, pad centre to via to pad centre,
    were the two pads alone on the board (the first spot's straight
    length): for pads apart, their straight gap by way of the nearest
    spot; for a pad over a pad, out to where a via stands clear of both
    and back. The link laid is the one of least copper among the spots where
    the via fits (`via_why(x, y)`: what stops a via there, or None) and
    both runs lay, and it is no more than `stretch` times the gap and
    0.2 mm, the limit a run on one side keeps. `veto(path, lay)`: as fit()'s.

    The why is the nearest spot's that got farthest: its second run's,
    else its first run's, else what stands on the via."""
    lay1, lay2 = (1 if p1.side == "Bottom" else 0), (1 if p2.side == "Bottom" else 0)
    spots = via_spots(p1, p2, via)
    if not spots:
        return None, f"through the board: no spot beside {n1} or {n2} for a {U.mil(via)} via"
    gap = spots[0][0]
    limit = stretch * gap + 0.2
    allow = {n1, n2, n1.split(".")[0], n2.split(".")[0]}
    best, why, tried = None, (0, ""), 0
    for d, x, y in spots:
        if d > limit + 1e-9 or (best is not None and d >= best.run - 1e-9):
            break
        tried += 1
        c = cl.cell(x, y)
        on = next((cl.cells[l].get(c) for l in (lay1, lay2) if not cl.free(l, *c, allow, p1.net)), None)
        if on is not None:
            if why[0] < 1:
                why = (1, f"the via at ({x:.2f}, {y:.2f}) is within the clearance of {on}")
            continue
        stop = via_why(x, y) if via_why else None
        if stop:
            if why[0] < 1:
                why = (1, f"the via at ({x:.2f}, {y:.2f}) is stopped by {stop}")
            continue
        V = route.Landing(x, y, "Both", p1.net, None, "via", f"via {x:.2f},{y:.2f}")
        legs, run = [], 0.0
        for k, (p, n, lay) in enumerate(((p1, n1, lay1), (p2, n2, lay2))):
            path, how = fit(cl, pads[lay], p, n, V, V.on, lay, wd, clearance, pad_rule, stretch, net_clear,
                            veto=(lambda pth, lay=lay: veto(pth, lay)) if veto else None)
            if path is None:
                if why[0] < 2 + k:
                    why = (2 + k, f"with the via at ({x:.2f}, {y:.2f}), {n} to it: {how}")
                break
            legs.append((lay, path))
            run += sum(math.dist(a, b) for a, b in zip(path, path[1:]))
        else:
            if run > limit:
                if why[0] < 4:
                    why = (4, f"a {run:.2f} mm link for a {gap:.2f} mm gap")
                continue
            if best is None or run < best.run:
                best = Link((x, y), legs, run, gap)
    if best is None:
        return None, f"through the board, no via beside {n1} or {n2} lays ({tried} spot(s) within {limit:.2f} mm): {why[1]}"
    return best, f"through the board, a {U.mil(via)} via at ({best.via[0]:.2f}, {best.via[1]:.2f}), {best.run:.2f} mm for a {gap:.2f} mm gap, {U.mil(wd)}"


class Runs:
    """Easy's test on one board as it stands: a claims grid per track width,
    every pad by layer, the board's own clearances."""

    def __init__(self, b, clearance: float, width_of=lambda net_name: 0.2, pad_rule: dict | None = None,
                 via_of=lambda net_name: (0.6, 0.3)):
        self.b, self.clearance, self.width_of, self.pad_rule, self.via_of = b, clearance, width_of, pad_rule or {}, via_of
        self.grids: dict[float, object] = {}
        self.judges: dict[str, object] = {}
        self.pads = {0: [], 1: []}
        for c in b.components:
            for p in c.pads:
                if not p.copper:
                    continue  # a paste window: no copper to keep off
                for l in ((0, 1) if p.side == "Both" else ((0,) if p.side == "Top" else (1,))):
                    self.pads[l].append((c.ref, p))

    def grid(self, wd: float):
        if wd not in self.grids:
            self.grids[wd] = route.Claims(self.b, route.Rules(width=wd, clearance=self.clearance))
        return self.grids[wd]

    def judge(self, name: str, via: float, drill: float):
        if name not in self.judges:
            from .freevia import Judge
            self.judges[name] = Judge(self.b, name, via, drill, self.clearance, {}, mouth=self.width_of(name))
        return self.judges[name]

    def fit(self, n1: str, p1, n2: str, p2):
        lay = 1 if p1.side == "Bottom" or p2.side == "Bottom" else 0
        wd = self.width_of(self.b.nets.get(p1.net, ""))
        if {p1.side, p2.side} == {"Top", "Bottom"}:
            # a pad on each side: the link through the board (through()), the via held to what pcb via --at holds one
            name = self.b.nets.get(p1.net, "")
            via, drill = self.via_of(name)
            link, how = through(self.grid(wd), self.pads, p1, n1, p2, n2, wd, via, self.clearance, self.pad_rule,
                                via_why=self.judge(name, via, drill).beside((p1, p2), VIA_REACH + 0.15 + via / 2).why)
            return (None if link is None else [q for _l, path in link.legs for q in path]), how
        return fit(self.grid(wd), self.pads[lay], p1, n1, p2, n2, lay, wd, self.clearance, self.pad_rule)


def line_unmet(runs: Runs, names: list[str], laid=None) -> list[tuple[str, str, float]]:
    """A near line read by easy's test: (pad, why no run fits, mm to the
    nearest pad of its net on the line) per pad its net's runs cannot reach,
    each net's pads joined as a spanning tree, shortest fitting runs first.
    Empty when the line is met. Ground and a pad alone on its net: none.
    `laid` (cli.rail_links): a net with a pour is read as pcb wire --near
    lays it, its bypass pairs alone."""
    b = runs.b
    pads = []
    for n in names:
        try:
            pads.append((n, route.find_pad(b, n)[1]))
        except SystemExit:
            continue
    out = []
    by_net: dict[int, list] = {}
    for q in pads:
        by_net.setdefault(q[1].net, []).append(q)
    for net, group in by_net.items():
        if len(group) < 2 or net < 0 or is_ground(b.nets.get(net, "")):
            continue
        only = laid(net) if laid else None
        if only is not None:
            for (na, pa), (nb, pb) in ((x, y) for i, x in enumerate(group) for y in group[:i] if frozenset((x[0], y[0])) in only):
                path, how = runs.fit(na, pa, nb, pb)
                if path is None:
                    out.append((na, f"to {nb}: {how}", math.dist((pa.x, pa.y), (pb.x, pb.y))))
            continue
        root = {n: n for n, _p in group}
        def find(n):
            while root[n] != n:
                root[n] = root[root[n]]
                n = root[n]
            return n
        pairs = sorted(((math.dist((p.x, p.y), (q.x, q.y)), i, j) for i, (_a, p) in enumerate(group)
                        for j, (_b, q) in enumerate(group) if i < j))
        why: dict[str, str] = {}
        for d, i, j in pairs:
            (na, pa), (nb, pb) = group[i], group[j]
            if find(na) == find(nb):
                continue
            path, how = runs.fit(na, pa, nb, pb)
            if path is None:
                why.setdefault(na, f"to {nb}: {how}")
                why.setdefault(nb, f"to {na}: {how}")
                continue
            root[find(na)] = find(nb)
        big = find(group[0][0])             # the line's first pad on the net (its anchor's, as written) is where the rest join
        for n, p in group:
            if find(n) != big:
                d = min(math.dist((p.x, p.y), (q.x, q.y)) for m, q in group if find(m) == big)
                out.append((n, why.get(n, "no run fits"), d))
    return out


REACH = 5.0             # how far out from a pin's tip its way out is read
STEP = 0.05


class Rows:
    """Every surface-mount pin of a part with a row of pads (three pads or
    more), its way out: a lane from the pad's tip straight out along its own
    axis, as wide as its net's track (or the pad's narrow side, if less).

    `cuts()` reads a run against the lanes of the pins still open (no copper
    of their own yet) on other nets: the open pins whose lanes the run
    crosses, per part and side, must fit side by side between the row and
    the run, one track and one clearance each, or the run walls them in.
    faders-b: easy laid U4.16's +5V feed, necked up off the pin and
    then east 0.3 mm past the tips of pins 15 to 9; the mux's three select
    pins (9, 10, 11) and its inputs were left no way out on the top, and the
    router could not join them after."""

    def __init__(self, b, clearance: float, width_of):
        from .power import _pad_axes
        self.clearance = clearance
        self.lanes = {0: [], 1: []}
        count: dict = {}
        for c in b.components:
            for p in c.pads:
                if p.net is not None and p.net >= 0:
                    count[p.net] = count.get(p.net, 0) + 1
        for c in b.components:
            if len(c.pads) < 3:
                continue
            cx, cy = sum(q.x for q in c.pads) / len(c.pads), sum(q.y for q in c.pads) / len(c.pads)
            centre = type("C", (), {"x": cx, "y": cy})()
            for p in c.pads:
                if p.side == "Both" or p.net is None or p.net < 0 or count.get(p.net, 0) < 2:
                    continue            # a through pin leaves on the other side; a pin alone on its net needs no way out
                if math.hypot(p.x - cx, p.y - cy) < 1e-6:
                    continue            # a centre pad (a QFN's paddle) has no row to leave
                ux, uy, ext = _pad_axes(centre, p)[0]
                narrow = min(p.style.width, p.style.height or p.style.width)
                lw = min(width_of(b.nets.get(p.net, "")), narrow)
                tip = (p.x + ux * ext, p.y + uy * ext)
                lay = 1 if p.side == "Bottom" else 0
                self.lanes[lay].append((c.ref, f"{c.ref}.{p.number}", p.net, tip, (ux, uy), lw,
                                        (round(ux, 3), round(uy, 3))))

    def cuts(self, segs, lay: int, net: int, is_open) -> str | None:
        """None when the run leaves every open pin of another net a way out,
        else why not. `segs`: ((x0, y0), (x1, y1), width) per leg; `is_open`
        (pin name, net) -> whether that pin still has no copper of its own."""
        hit: dict = {}
        for ref, name, n, (tx, ty), (ux, uy), lw, side in self.lanes[lay]:
            if n == net:
                continue
            ex, ey = tx + ux * REACH, ty + uy * REACH
            first = None
            for (ax, ay), (bx, by), w in segs:
                need = w / 2 + lw / 2 + self.clearance
                if (max(ax, bx) < min(tx, ex) - need or min(ax, bx) > max(tx, ex) + need
                        or max(ay, by) < min(ty, ey) - need or min(ay, by) > max(ty, ey) + need):
                    continue
                dx, dy = bx - ax, by - ay
                L2 = dx * dx + dy * dy
                for i in range(int(REACH / STEP) + 1):
                    t = i * STEP
                    if first is not None and t >= first:
                        break
                    px, py = tx + ux * t, ty + uy * t
                    s = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
                    if math.hypot(px - ax - s * dx, py - ay - s * dy) < need - 1e-4:
                        first = t
                        break
            if first is None or not is_open(name, n):
                continue
            hit.setdefault((ref, side), []).append((first, name, lw))
        for (ref, _side), pins in sorted(hit.items()):
            room = min(t for t, _n, _w in pins)
            want = sum(w + self.clearance for _t, _n, w in pins)
            if room < want - STEP:           # the first hit is read a step at a time
                names = " ".join(sorted((n for _t, n, _w in pins), key=lambda s: (len(s), s)))
                return (f"walls in {names}: {room:.2f} mm past their tips, "
                        f"{want:.2f} mm wanted for their way out")
        return None
