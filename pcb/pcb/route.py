# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Claims on a board and a router that respects them.

The board is a grid of CELL mm cells per copper layer. Every pad's
copper, grown by the clearance and half a trace width, claims cells
for its owner; a through pad claims on both layers; every existing
trace segment claims likewise. A wire between two pads of one net
may pass only through cells claimed by nobody or by one of its two
end pads. The first path that works, in this order: one straight
segment at 0 or 90 degrees, an L either way, a 45-degree leg with a
straight one either way, then A* stepping cells at 0, 45 and 90 degrees
with a price on every bend, returned as its corners.
Anything else is a refusal that names what blocked the straight run.

Clearance and width come from the board's own rules (pcb.kicad.rules).
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

from .board import Board, Pad, pad_box

CELL = 0.1


@dataclass
class Rules:
    width: float
    clearance: float
    notes: list[str] = field(default_factory=list)


class OutsideWindow(Exception):
    """A cell asked of a Claims built for a window (`box`) that lies outside it: the window does not
    answer for it, and the caller builds the claims it needs (a larger window, or the whole board)."""


class _WindowCells(dict):
    """A layer's cells of a Claims built for a window: `get` answers inside the window and raises
    OutsideWindow outside it, so no reader takes an unclaimed cell there for a free one."""
    __slots__ = ("lo", "hi")

    def get(self, c, default=None):
        if not (self.lo[0] <= c[0] <= self.hi[0] and self.lo[1] <= c[1] <= self.hi[1]):
            raise OutsideWindow(c)
        return dict.get(self, c, default)


class Claims:
    """cells[layer][(i, j)] = owner: 'ref.pad' for a pad, 'trace' for copper, 'edge' for the board edge.

    `box` (x0, y0, x1, y1): the claims of that window alone. Only what reaches into the window is
    claimed, in the board's order, so every cell inside it reads as it does on the whole board's map
    (a cell's owner comes from the things that cover it and their order, nothing else); a cell outside
    it raises OutsideWindow when read. A pair of pads 3 mm apart is laid on its own few square mm: the
    whole 547-part routed interface is 24 000 tracks claimed cell by cell, 9 s, for one near run."""

    def __init__(self, b: Board, r: Rules, bands=(), box: tuple[float, float, float, float] | None = None):
        self.b, self.r, self.box = b, r, box
        allcu = b.through()
        if box is None:
            near = lambda x0, y0, x1, y1: True
            self.cells: dict[int, dict[tuple[int, int], str]] = {l: {} for l in allcu}
        else:
            bx0, by0, bx1, by1 = box
            m = 2 * CELL                               # a claim writes whole cells: two cells past its reach
            near = lambda x0, y0, x1, y1: x0 - m <= bx1 and x1 + m >= bx0 and y0 - m <= by1 and y1 + m >= by0
            self.cells = {l: _WindowCells() for l in allcu}
            for cells in self.cells.values():
                cells.lo, cells.hi = self.cell(bx0, by0), self.cell(bx1, by1)
        self._dist: dict[int, dict[tuple[int, int], float]] = {l: {} for l in allcu}
        # the net of the copper a 'trace' cell holds; -2 where it meets another net, a netless
        # claim, the edge or a keepout, so a cell a run of that net may cross is exactly one
        # whose only reason to block is that net's own copper (pcb wire landings)
        self.tnet: dict[int, dict[tuple[int, int], int]] = {l: {} for l in allcu}
        self.pad_net = {f"{c.ref}.{p.number}": p.net for c in b.components for p in c.pads}
        grow = r.clearance + r.width / 2
        for c in b.components:
            for p in c.pads:
                if box is not None:
                    R = math.hypot(p.style.width / 2 + grow, (p.style.height or p.style.width) / 2 + grow)
                    if not near(p.x - R, p.y - R, p.x + R, p.y + R):
                        continue
                layers = allcu if p.side == "Both" else ((0,) if p.side == "Top" else (1,))
                for lay in layers:
                    self._claim_pad(lay, p, grow, f"{c.ref}.{p.number}")
        # copper before bodies: a track or via under a part's outline is
        # copper first (a ground via under R1's silk went unrecorded and a
        # +5V drop ran 0.15 mm from it, output-board)
        for t in b.traces:
            for (ax, ay, _, _, _), (bx, by, lay, w, _) in zip(t.points, t.points[1:]):
                # a cell of slack: the grid samples cell centres, and a track 0.05 mm
                # past a via's ring read as clear while KiCad measured 0.15
                R = w / 2 + grow + CELL
                if box is not None and not near(min(ax, bx) - R, min(ay, by) - R, max(ax, bx) + R, max(ay, by) + R):
                    continue
                self._claim_seg(lay, ax, ay, bx, by, R, "trace", hard=True, net=t.net)
        for c in b.components:
            # the whole part claims its extent on its side: no part lies over another's silk
            x0, y0, x1, y1 = extent(c)
            if box is not None and not near(x0 - r.clearance, y0 - r.clearance, x1 + r.clearance, y1 + r.clearance):
                continue
            lay = 1 if c.side == "Bottom" else 0
            self._claim_box(lay, x0 - r.clearance, y0 - r.clearance, x1 + r.clearance, y1 + r.clearance, c.ref)
        for k in getattr(b, "keepouts", None) or []:
            if k.what & {"tracks", "vias"}:
                if box is not None and not near(min(q[0] for q in k.points), min(q[1] for q in k.points),
                                                max(q[0] for q in k.points), max(q[1] for q in k.points)):
                    continue
                for lay in (l for l in k.layers if l in self.cells):
                    self._claim_poly(lay, k.points, "keepout")
        if b.outline:
            pts = [(x, y) for x, y, _ in b.outline]
            for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
                if box is not None and not near(min(ax, bx) - grow, min(ay, by) - grow, max(ax, bx) + grow, max(ay, by) + grow):
                    continue
                for lay in allcu:
                    self._claim_seg(lay, ax, ay, bx, by, grow, "edge")
        # legend bands (legend_bands) are held apart from the cells: taken
        # for a part's body, open to copper, and a part already standing in
        # one does not hide it
        self.bands: dict[int, dict[tuple[int, int], str]] = {l: {} for l in allcu}
        for bd in bands:
            if bd.layer in self.bands:
                # grown by the clearance as a body is: where's shrunk test then keeps a part off the band itself
                m = r.clearance
                i0, j0 = self.cell(bd.box[0] - m, bd.box[1] - m); i1, j1 = self.cell(bd.box[2] + m, bd.box[3] + m)
                for i in range(i0, i1 + 1):
                    for j in range(j0, j1 + 1):
                        self.bands[bd.layer].setdefault((i, j), bd.owner)

    def add_part(self, c, wires=()) -> None:
        """A part placed since this map was built, with its wires: its pads,
        its extent on its side and each wire's copper claimed as __init__
        does, so a pass placing parts one by one keeps one map (tuck rebuilt
        it from the whole board per part, 1.3 s each on Micro J)."""
        r = self.r
        grow = r.clearance + r.width / 2
        allcu = self.b.through()
        for p in c.pads:
            layers = allcu if p.side == "Both" else ((0,) if p.side == "Top" else (1,))
            for lay in layers:
                self._claim_pad(lay, p, grow, f"{c.ref}.{p.number}")
        for w in wires:
            net, lay, width, pts = w[0], w[5], w[6], w[7]
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                self._claim_seg(lay, ax, ay, bx, by, width / 2 + grow + CELL, "trace", hard=True, net=net)
        x0, y0, x1, y1 = extent(c)
        lay = 1 if c.side == "Bottom" else 0
        self._claim_box(lay, x0 - r.clearance, y0 - r.clearance, x1 + r.clearance, y1 + r.clearance, c.ref)

    @staticmethod
    def cell(x: float, y: float) -> tuple[int, int]:
        return int(math.floor(x / CELL)), int(math.floor(y / CELL))

    def _claim_pad(self, lay: int, p: Pad, grow: float, owner: str) -> None:
        st = p.style
        hw, hh = st.width / 2 + grow, (st.height or st.width) / 2 + grow
        c, s = math.cos(p.angle), math.sin(p.angle)
        R = math.hypot(hw, hh)
        i0, j0 = self.cell(p.x - R, p.y - R); i1, j1 = self.cell(p.x + R, p.y + R)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                dx, dy = (i + 0.5) * CELL - p.x, (j + 0.5) * CELL - p.y
                u, v = dx * c + dy * s, -dx * s + dy * c            # into the pad's frame
                if abs(u) <= hw and abs(v) <= hh:
                    # copper is absolute: a cell inside the pad's own metal is that pad's,
                    # whoever else is near; only the clearance ring is contested, nearest wins
                    inside = abs(u) <= hw - grow and abs(v) <= hh - grow
                    d = -1.0 if inside else math.hypot(dx, dy)
                    if d < self._dist[lay].get((i, j), 1e9):
                        self._dist[lay][(i, j)] = d; self.cells[lay][(i, j)] = owner

    def _claim_poly(self, lay: int, pts, owner: str) -> None:
        """Every cell whose centre is inside the polygon, over whatever claimed it."""
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        i0, j0 = self.cell(min(xs), min(ys)); i1, j1 = self.cell(max(xs), max(ys))
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                if inside((i + 0.5) * CELL, (j + 0.5) * CELL, pts):
                    self.cells[lay][(i, j)] = owner

    def _claim_box(self, lay: int, x0, y0, x1, y1, owner: str) -> None:
        i0, j0 = self.cell(x0, y0); i1, j1 = self.cell(x1, y1)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                self.cells[lay].setdefault((i, j), owner)

    def box_free(self, lay: int, x0, y0, x1, y1, allow: set[str]) -> str | None:
        """The first owner inside the box that is not allowed, else None."""
        i0, j0 = self.cell(x0, y0); i1, j1 = self.cell(x1, y1)
        cells, bands = self.cells[lay], self.bands[lay]
        get, bget = cells.get, bands.get
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                o = get((i, j))
                if o is not None and o not in allow:
                    return o
                if bands:
                    o = bget((i, j))
                    if o is not None and o not in allow and o[len("legend:"):] not in allow:     # a connector may stand in its own band
                        return o
        return None

    def _claim_seg(self, lay: int, ax, ay, bx, by, halfw: float, owner: str, hard: bool = False, net: int | None = None) -> None:
        """Cells within halfw of the segment. `hard`: copper wins over a
        pad's clearance ring and over a part's body, never over a pad's
        own metal -- a via set inside a pad's ring stayed the pad's and
        that pad's own drop ran through it (output-board)."""
        n = max(1, int(math.dist((ax, ay), (bx, by)) / (CELL / 2)))
        R = halfw
        cells, dist, tnet, dget = self.cells[lay], self._dist[lay], self.tnet[lay], dict.get
        for k in range(n + 1):
            x, y = ax + (bx - ax) * k / n, ay + (by - ay) * k / n
            i0, j0 = self.cell(x - R, y - R); i1, j1 = self.cell(x + R, y + R)
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    if math.hypot((i + 0.5) * CELL - x, (j + 0.5) * CELL - y) <= R:
                        c = (i, j)
                        prev = dget(cells, c)                     # (a window's cells: a claim writes past it, a reader may not read there)
                        if hard and dist.get(c, 0.0) >= 0.0:      # not inside a pad's metal
                            cells[c] = owner
                        else:
                            cells.setdefault(c, owner)
                        if net is None:
                            if c in tnet:
                                tnet[c] = -2
                        elif (prev in ("edge", "keepout") or (prev == "trace" and c not in tnet)
                              or (prev is not None and "." in prev and self.pad_net.get(prev, net) != net)):
                            tnet[c] = -2              # the copper took a cell some other thing held
                        else:
                            tnet[c] = net if tnet.get(c, net) == net else -2

    def blocker(self, lay: int, ax, ay, bx, by, allow: set[str], own: int | None = None) -> str | None:
        """The first owner along the segment that is not allowed, else
        None. A part's body (owner without a dot) never blocks a wire:
        traces run under bodies, not through pads. `own`: the run's net,
        whose own copper is no obstacle to it. (free(), inline: a tuck
        asked it 900 000 cells.)"""
        n = max(1, int(math.dist((ax, ay), (bx, by)) / (CELL / 2)))
        cells = self.cells[lay]
        get, floor, dx, dy = cells.get, math.floor, bx - ax, by - ay
        for k in range(n + 1):
            c = (int(floor((ax + dx * k / n) / CELL)), int(floor((ay + dy * k / n) / CELL)))
            o = get(c)
            if o is None or o in allow or not ("." in o or o in BLOCKS):
                continue
            if o == "trace" and own is not None and own >= 0 and self.tnet[lay].get(c) == own:
                continue
            return o
        return None

    def free(self, lay: int, i: int, j: int, allow: set[str], own: int | None = None) -> bool:
        o = self.cells[lay].get((i, j))
        if o is None or o in allow or not ("." in o or o in BLOCKS):
            return True
        return o == "trace" and own is not None and own >= 0 and self.tnet[lay].get((i, j)) == own


BLOCKS = ("trace", "edge", "keepout")     # owners without a dot that copper may not cross


# ---- legend bands ----
#
# Every header pin's net name goes on the silk on the header's inner side,
# toward the parts, at 1.0 mm (silk.place_pins). The names can set a
# module's width, so placement keeps the strip free: header, band, parts,
# band, header. Parts may not stand in a band; copper may cross it.

LEGEND_GAP = 0.3          # mm past the longest name
LEGEND_CAP = 6.0          # mm: a band no wider than this


@dataclass
class Band:
    ref: str
    box: tuple            # x0, y0, x1, y1, board frame
    width: float          # mm across the row
    side: str             # "on the right", "on the left", "above", "below"
    layer: int
    name: str             # the longest pin name

    @property
    def owner(self) -> str:
        return f"legend:{self.ref}"

    def line(self) -> str:
        return f"{self.ref}: legend band {self.width:.1f} mm {self.side} ({self.name})"


def legend_bands(b: Board, doc=None) -> list[Band]:
    """One band per J part whose pins stand in a line: along the row, on
    the side away from the nearest board edge, from the part's extent out
    by the longest pin name at silk.PIN_SIZE in Helvetica plus LEGEND_GAP,
    at most LEGEND_CAP. Names as silk writes them (silk.pin_label) when
    the file's s-expression is given, else the net names."""
    from . import silk
    if not b.outline:
        return []
    bx0, bx1 = min(x for x, _, _ in b.outline), max(x for x, _, _ in b.outline)
    by0, by1 = min(y for _, y, _ in b.outline), max(y for _, y, _ in b.outline)
    pads = silk._pads_sx(doc) if doc is not None else None
    out = []
    for c in b.components:
        if not c.ref.startswith("J"):
            continue
        lines = [ln for ln in silk._lines(c) if len(ln[2]) >= 2]
        if not lines:
            continue
        names = []
        for _axis, _perp, lpads in lines:
            for p in lpads:
                if pads is not None:
                    n = silk.pin_label(c.ref, p.number, pads)[0]
                else:
                    n = b.nets.get(p.net, "").lstrip("/")
                    n = "" if n.lower().startswith("unconnected-") or n.lower().startswith("net-(") else n
                if n:
                    names.append(n)
        if not names:
            continue
        name = max(names, key=lambda n: silk.text_width(n, silk.PIN_SIZE, 0.15, "Helvetica"))
        w = min(LEGEND_CAP, silk.text_width(name, silk.PIN_SIZE, 0.15, "Helvetica") + LEGEND_GAP)
        axis = lines[0][0]
        perp = sum(ln[1] for ln in lines) / len(lines)
        x0, y0, x1, y1 = extent(c)
        if axis == "v":         # a column: the band beside it, left or right
            s = 1 if perp - bx0 <= bx1 - perp else -1
            box = (x1, y0, x1 + w, y1) if s > 0 else (x0 - w, y0, x0, y1)
            side = "on the right" if s > 0 else "on the left"
        else:                   # a row: above or below it (board frame, Y up)
            s = 1 if perp - by0 <= by1 - perp else -1
            box = (x0, y1, x1, y1 + w) if s > 0 else (x0, y0 - w, x1, y0)
            side = "above" if s > 0 else "below"
        out.append(Band(c.ref, box, w, side, 1 if c.side == "Bottom" else 0, name))
    return out


_SAID: set = set()


def say_bands(bands, say=print) -> None:
    """Each band's line, once per run: the first verb that uses it says it."""
    for bd in bands:
        if (bd.ref, bd.box) not in _SAID:
            _SAID.add((bd.ref, bd.box))
            say(f"  {bd.line()}")


def in_bands(c, bands) -> list[Band]:
    """The bands, other than its own, that a part's extent overlaps."""
    x0, y0, x1, y1 = extent(c)
    e = 0.01
    return [bd for bd in bands if bd.ref != c.ref and x0 < bd.box[2] - e and x1 > bd.box[0] + e
            and y0 < bd.box[3] - e and y1 > bd.box[1] + e]


def inside(x: float, y: float, pts) -> bool:
    """Even-odd: is (x, y) inside the closed polygon pts?"""
    n, hit = len(pts), False
    for k in range(n):
        (ax, ay), (bx, by) = pts[k], pts[(k + 1) % n]
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


class PolyIndex:
    """A closed polygon's edges sorted into horizontal bands, for the same even-odd test as inside() on
    a polygon of thousands of points: a point is tested against the edges of its own band alone, which
    are every edge that crosses its height, so the answer is inside()'s. A plane's fill is 5 000 to
    50 000 points, and a look or a via pass asks it a point at a time, a million times."""

    def __init__(self, pts):
        n = len(pts)
        ys = [q[1] for q in pts]
        xs = [q[0] for q in pts]
        self.box = (min(xs), min(ys), max(xs), max(ys)) if n else (0.0, 0.0, 0.0, 0.0)
        self.y0, self.y1 = self.box[1], self.box[3]
        self.nb = max(1, int(2 * math.sqrt(n)))
        self.h = (self.y1 - self.y0) / self.nb or 1.0
        self.bands: list[list] = [[] for _ in range(self.nb)]
        for k in range(n):
            (ax, ay), (bx, by) = pts[k], pts[(k + 1) % n]
            lo, hi = (ay, by) if ay <= by else (by, ay)
            for i in range(self._band(lo), self._band(hi) + 1):
                self.bands[i].append((ax, ay, bx, by))

    def _band(self, y: float) -> int:
        return max(0, min(self.nb - 1, int((y - self.y0) / self.h)))

    def inside(self, x: float, y: float) -> bool:
        if y < self.y0 or y > self.y1 or x < self.box[0] or x > self.box[2]:
            return False
        hit = False
        for ax, ay, bx, by in self.bands[self._band(y)]:
            if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                hit = not hit
        return hit

    def edges(self, y_lo: float, y_hi: float) -> list:
        """Every edge with a point between the two heights, as ((ax, ay), (bx, by)), each once."""
        seen: dict = {}
        for i in range(self._band(y_lo), self._band(y_hi) + 1):
            for e in self.bands[i]:
                seen[e] = None
        return [((ax, ay), (bx, by)) for ax, ay, bx, by in seen if not (max(ay, by) < y_lo or min(ay, by) > y_hi)]


_POLYS: dict = {}


def poly_index(pts) -> PolyIndex:
    """pts' PolyIndex, built once for a list and kept while the list is the same one."""
    got = _POLYS.get(id(pts))
    if got is None or got[0] is not pts or got[2] != len(pts):
        if len(_POLYS) >= 4096:
            _POLYS.clear()
        got = _POLYS[id(pts)] = (pts, PolyIndex(pts), len(pts))
    return got[1]


def extent(c) -> tuple[float, float, float, float]:
    """A part's footprint box: pads plus silk, courtyard and outline shapes (not assembly).
    A pad is its own turned rectangle: sized as a square of its longest side, L1's
    3.0 x 7.5 mm pads made a 10.2 mm inductor 14.2 mm wide, and its spot beside D3
    read as taken (power-buck-2)."""
    xs, ys = [], []
    for p in c.pads:
        x0, y0, x1, y1 = pad_box(p)
        xs += [x0, x1]; ys += [y0, y1]
    for s in c.shapes:
        if s.layer.endswith(("Silk", "Courtyard", "Outline")):
            for x, y in s.points:
                xs.append(x); ys.append(y)
    if not xs:
        return c.x, c.y, c.x, c.y
    return min(xs), min(ys), max(xs), max(ys)


DIRS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))   # 45 degrees apart
TURN = 4.0     # cells a 45-degree bend costs, twice that for 90: A* stepped 0.1 mm cells and R1's wire came out a 28-bend staircase (svf-bjt-3v3)


@dataclass
class Landing:
    """A point on a net's copper where a run may end (pcb wire): a
    pad, a via's centre, or a point on a track's centre line, where the
    run meets it in a T. wire() takes one in place of a pad."""
    x: float
    y: float
    side: str             # Top | Bottom | Both, as a pad's
    net: int
    group: object         # the union-find key of the copper it sits on
    kind: str             # pad | track | via
    on: str               # what it sits on, as said: R10.1, track 3.00,4.00-9.00,4.00 F.Cu, via 5.00,6.00


def wire(cl: Claims, a: Pad, b: Pad, owners: tuple[str, str], lay: int, search: bool = True) -> tuple[list[tuple[float, float]] | None, str]:
    """Path from a to b (a pad or a Landing) on layer lay, or (None,
    reason); a's net's own copper is no obstacle. search False: the
    shapes only (straight, an L, one 45), never A* (pcb wire --near)."""
    allow = set(owners) | {o.split(".")[0] for o in owners}
    own = getattr(a, "net", None)
    A, B = (a.x, a.y), (b.x, b.y)
    fits, reason = shapes(cl, a, b, owners, lay)
    if fits:
        return fits[0]
    if not search:
        return None, reason + "; no straight, L or 45 fits"
    path = _astar(cl, lay, A, B, allow, own=own)
    if path is None:
        return None, reason + "; no path found"
    return path, f"{len(path) - 2} bends"


def shapes(cl: Claims, a, b, owners: tuple[str, str], lay: int) -> tuple[list, str]:
    """Every shape from a to b the claims leave clear, ([(path, how)], why
    the straight would not): a straight (or one at 45 degrees on a
    diagonal), the two L's, the two one-45 bends, in that order: wire takes
    the first (tuck's straight-and-L test reads it), easy.fit the shortest
    that lays."""
    allow = set(owners) | {o.split(".")[0] for o in owners}
    own = getattr(a, "net", None)
    A, B = (a.x, a.y), (b.x, b.y)
    dx, dy = abs(A[0] - B[0]), abs(A[1] - B[1])
    aligned = dx < CELL / 2 or dy < CELL / 2
    blk = cl.blocker(lay, *A, *B, allow, own) if aligned else "not in line"
    if blk is None:
        return [([A, B], "straight")], ""
    reason = f"straight run blocked by {blk}" if aligned else "the pads are not in line"
    seen: list = []                    # what stands in each shape's way, for the reason when none fits

    def clear(*pts):
        blk_ = next((o for o in (cl.blocker(lay, *p, *q, allow, own) for p, q in zip(pts, pts[1:])) if o is not None), None)
        if blk_ is not None and blk_ not in seen:
            seen.append(blk_)
        return blk_ is None
    out = []
    # a pair on a diagonal goes straight before any L: an L was tried first and a
    # 45-degree landing came out the long way round
    if not aligned and abs(dx - dy) < CELL / 2 and clear(A, B):
        out.append(([A, B], "straight at 45 degrees"))
    for mid in ((B[0], A[1]), (A[0], B[1])):
        if clear(A, mid, B):
            out.append(([A, mid, B], "one bend"))
    if not aligned:
        d = min(dx, dy)
        sx, sy = math.copysign(d, B[0] - A[0]), math.copysign(d, B[1] - A[1])
        for mid in ((A[0] + sx, A[1] + sy), (B[0] - sx, B[1] - sy)):      # the 45-degree leg first, or last
            if clear(A, mid, B):
                out.append(([A, mid, B], "one bend at 45 degrees"))
    if not out and seen and not aligned:
        reason += f"; each L and 45 blocked by {', '.join(seen)}"
    return out, reason


def _astar(cl: Claims, lay: int, A, B, allow: set[str], limit: int = 200000, own: int | None = None):
    """Cells stepped at 0, 45 and 90 degrees, a bend costing TURN, no turn
    sharper than 90 and no corner cut; the path comes back as its corners,
    the first and last moved along their runs so the legs off the pads
    keep their angle."""
    start, goal = Claims.cell(*A), Claims.cell(*B)
    R2 = math.sqrt(2.0)

    def h(c):
        u, v = abs(c[0] - goal[0]), abs(c[1] - goal[1])
        return max(u, v) + (R2 - 1) * min(u, v)

    s0 = (start, -1)
    openq = [(h(start), 0.0, s0)]
    came: dict = {s0: None}
    g = {s0: 0.0}
    end = None
    seen: set = set()          # the budget is cells, as it was when a cell was one state: counted per state, node board's 55 mm J2 run ran out
    while openq:
        _, gc, st = heapq.heappop(openq)
        cur, k0 = st
        if cur == goal:
            end = st
            break
        if gc > g.get(st, 1e18):
            continue
        if cur not in seen:
            seen.add(cur)
            if len(seen) > limit:
                return None
        for k, (di, dj) in enumerate(DIRS):
            turn = 0 if k0 < 0 else min(abs(k - k0), 8 - abs(k - k0))
            if turn > 2:
                continue
            nb = (cur[0] + di, cur[1] + dj)
            if not cl.free(lay, nb[0], nb[1], allow, own):
                continue
            if di and dj and not (cl.free(lay, cur[0] + di, cur[1], allow, own) and cl.free(lay, cur[0], cur[1] + dj, allow, own)):
                continue
            ng = gc + (R2 if di and dj else 1.0) + TURN * turn
            ns = (nb, k)
            if ng < g.get(ns, 1e18):
                g[ns] = ng; came[ns] = st
                heapq.heappush(openq, (ng + h(nb), ng, ns))
    if end is None:
        return None
    states = []
    st = end
    while st is not None:
        states.append(st); st = came[st]
    states.reverse()
    centre = lambda c: ((c[0] + 0.5) * CELL, (c[1] + 0.5) * CELL)
    runs = [states[1][1]] if len(states) > 1 else []
    corners = []
    for (c, k), (_, k2) in zip(states[1:], states[2:]):
        if k2 != k:
            corners.append(centre(c)); runs.append(k2)
    if not corners:
        return [A, B]
    pts = [A] + corners + [B]
    snapped = list(pts)
    snapped[1] = _meet(A, DIRS[runs[0]], corners[1] if len(corners) > 1 else B, DIRS[runs[1]]) or pts[1]
    if len(corners) > 1:
        snapped[-2] = _meet(B, DIRS[runs[-1]], corners[-2], DIRS[runs[-2]]) or pts[-2]
    if all(cl.blocker(lay, *p, *q, allow, own) is None for p, q in zip(snapped, snapped[1:])):
        return snapped
    return pts


def _meet(P, d, Q, e):
    """Where the line through P along d meets the line through Q along e; None when parallel."""
    det = e[0] * d[1] - d[0] * e[1]
    if abs(det) < 1e-12:
        return None
    t = (e[0] * (Q[1] - P[1]) - e[1] * (Q[0] - P[0])) / det
    return (P[0] + t * d[0], P[1] + t * d[1])


VIA_COST = 15.0      # cells a layer change costs: 1.5 mm of path, so a run turns only when it must


def wire_hv(cl: Claims, a: Pad, b: Pad, owners: tuple[str, str], h_lay: int, via_r: float,
            limit: int = 400000) -> tuple[list[tuple[float, float, int]] | None, list[tuple[float, float]], str]:
    """Path from a to b with every horizontal run on layer h_lay and every
    vertical run on the other, a via at each turn.
    Returns (points as (x, y, layer), vias, how) or (None, [], reason).
    A via claims via_r plus the clearance on both layers and may not sit on
    any pad, the two end pads included."""
    allow = set(owners) | {o.split(".")[0] for o in owners}
    bodies = {o.split(".")[0] for o in owners}
    tnet = getattr(cl, "tnet", {0: {}, 1: {}})
    own = getattr(a, "net", None)
    ours = lambda lay, c: own is not None and cl.cells[lay].get(c) == "trace" and tnet[lay].get(c) == own
    A, B = (a.x, a.y), (b.x, b.y)
    la = 1 if a.side == "Bottom" else 0
    lb = 1 if b.side == "Bottom" else 0
    start, goal = Claims.cell(*A), Claims.cell(*B)
    R = via_r + cl.r.clearance
    via_ok: dict[tuple[int, int], bool] = {}

    def can_via(c):
        if c not in via_ok:
            x, y = (c[0] + 0.5) * CELL, (c[1] + 0.5) * CELL
            via_ok[c] = not any(_blocks(cl, lay, x, y, R, bodies, ours) for lay in (0, 1))
        return via_ok[c]

    def h(c, lay):
        return abs(c[0] - goal[0]) + abs(c[1] - goal[1]) + (0 if lay == lb else VIA_COST)

    # the outline claims only a ring of cells: outside it reads as open, so the search stops at its box
    if cl.b.outline:
        xs = [q[0] for q in cl.b.outline]; ys = [q[1] for q in cl.b.outline]
        (i0, j0), (i1, j1) = Claims.cell(min(xs), min(ys)), Claims.cell(max(xs), max(ys))
        inside = lambda c: i0 <= c[0] <= i1 and j0 <= c[1] <= j1
    else:
        inside = lambda c: True
    s0 = (start, la)
    openq = [(h(start, la), 0.0, s0)]
    came: dict = {s0: None}
    g = {s0: 0.0}
    end = None
    while openq:
        _, gc, st = heapq.heappop(openq)
        cur, lay = st
        if st == (goal, lb):
            end = st
            break
        if gc > g.get(st, 1e18):
            continue
        if len(g) > limit:
            return None, [], "no path within the search budget"
        steps = ((1, 0), (-1, 0)) if lay == h_lay else ((0, 1), (0, -1))
        moves = [(((cur[0] + di, cur[1] + dj), lay), 1.0) for di, dj in steps]
        if can_via(cur):
            moves.append(((cur, 1 - lay), VIA_COST))
        for (nb, nl), cost in moves:
            if nl == lay and not (inside(nb) and (cl.free(nl, nb[0], nb[1], allow) or ours(nl, nb))):
                continue
            ng = gc + cost
            if ng < g.get((nb, nl), 1e18):
                g[(nb, nl)] = ng; came[(nb, nl)] = st
                heapq.heappush(openq, (ng + h(nb, nl), ng, (nb, nl)))
    if end is None:
        return None, [], "no path with horizontal runs on one layer and vertical on the other"
    states = []
    st = end
    while st is not None:
        states.append(st); st = came[st]
    states.reverse()
    # runs of one layer; each change of layer is a via and a turn
    runs: list[list] = []
    for c, lay in states:
        if runs and runs[-1][0] == lay:
            runs[-1][1].append(c)
        else:
            runs.append([lay, [c]])
    centre = lambda v: (v + 0.5) * CELL
    fixed = []            # the coordinate a run holds: y for a horizontal run, x for a vertical one
    for k, (lay, cells) in enumerate(runs):
        horiz = lay == h_lay
        if k == 0:
            fixed.append(A[1] if horiz else A[0])
        elif k == len(runs) - 1:
            fixed.append(B[1] if horiz else B[0])
        else:
            fixed.append(centre(cells[0][1] if horiz else cells[0][0]))
    pts: list[tuple[float, float, int]] = [(A[0], A[1], runs[0][0])]
    vias = []
    for k in range(len(runs) - 1):
        l1 = runs[k][0]
        x = fixed[k + 1] if l1 == h_lay else fixed[k]
        y = fixed[k] if l1 == h_lay else fixed[k + 1]
        pts.append((x, y, runs[k + 1][0]))          # the segment leaving a corner is the next run's
        vias.append((x, y))
    pts.append((B[0], B[1], runs[-1][0]))
    return pts, vias, f"{len(vias)} via(s)"


def _blocks(cl: Claims, lay: int, x: float, y: float, r: float, allow: set[str], ours=lambda lay, c: False) -> bool:
    """A pad, trace or edge within r of (x, y) on lay that is not allowed;
    `ours(lay, cell)` says a cell of copper is the wire's own net."""
    i0, j0 = cl.cell(x - r, y - r); i1, j1 = cl.cell(x + r, y + r)
    for i in range(i0, i1 + 1):
        for j in range(j0, j1 + 1):
            o = cl.cells[lay].get((i, j))
            if o is not None and o not in allow and ("." in o or o in BLOCKS) and not ours(lay, (i, j)):
                return True
    return False

def find_pad(b: Board, name: str) -> tuple:
    """'U1.22' -> (component, pad); a pad number may repeat, the first wins."""
    ref, _, num = name.partition(".")
    c = b.component(ref)
    if c is None:
        raise SystemExit(f"no component {ref!r}")
    for p in c.pads:
        if p.number == num:
            return c, p
    raise SystemExit(f"{ref} has no pad {num!r}; pads: " + " ".join(p.number for p in c.pads))
