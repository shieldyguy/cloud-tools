# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""One rule for where a satellite stands: pcb propose places by it, pcb report judges by it.

One rule for propose and report. Before that, propose picked a two-pad part's spot by
its score (lanes, wire) and report judged it by style rules 2 and 6 and offered a spot of its own
(the pin's axis, else `pcb where`'s), so an agent got two answers to one question, and on the
buttons dry run report's answer stood R3 sideways between U1's south row and the board
edge: its ground pad had nowhere for its via but in front of U1's pins.

A satellite's spot has a class, two terms compared in order, lower better:

  walls  its ground pads with no room for a via: a house via (32 mil) one clearance off the pad,
         straight out or at 45 degrees, at most house.STUB past the pad's edge, inside the outline
         by the edge clearance, clear of every pad (via-in-pad is not taken) and out of every
         row's standoff band (the pins' way out, tuck.standoff, the band put's legaliser keeps
         pads out of: a via is held to it as a pad is)
  side   style rule 6 (a part on the side of a chip whose pins it serves; a corner is both
         sides): 1 when it serves pins of a chip and stands on none of their sides

A part the rule judges: rule 6's satellites (a two-to-four-pad part, not a chip or a connector,
not a bypass cap, not a series part or on a series part's node, sharing a pin's net with a chip)
for both terms, and a `bypass` cap for walls alone (its place on its pin's axis is rule 2's).

The spots compared are the slots propose searches (propose.Slots: put's own relative forms about
each pin the part serves, where put's legaliser lands each among the parts down). propose keeps,
of a part's slots, those of the best class there is, and searches on its score among them; report
names a part whose class is worse than the best of the same slots, and its move is that slot, as
the put line put lands it at. A pin side with no slot on the board (U1's south row 2.5 mm off the
edge) is no side to ask for: a part past the row's end is then as good as one can be, and both
verbs say so by saying nothing.
"""
from __future__ import annotations

import math

from . import board as B
from . import units as U

VIA = 0.6                # mm, the house via (0.6 / 0.3 mm, 24/12 mil)
EDGE = 0.3               # mm, copper to the board edge where the board does not say


class Rule:
    """The rule on one board: `rb` a report.Board (its nets, lines, chips and blocks), `outline`
    the board's outline as a polygon or None."""

    def __init__(self, rb, outline: list | None = None, edge: float | None = None, tuck: dict | None = None):
        self.rb = rb
        self.cl = rb.clear
        self.outline = outline
        if edge is None:
            edge = EDGE
            if getattr(rb, "given", None) is None:
                try:
                    from . import kicad
                    edge = kicad.edge_clearance(rb.path) or EDGE
                except Exception:
                    pass
        self.edge = edge
        self.tuck = tuck or {}
        self.chip_refs = {c.ref for c in rb.chips}
        from .cli import _bypass_pins
        self.bypass: dict[str, str] = {}           # cap -> the chip whose pin its bypass line names
        for chip in rb.chips:
            s, _ = _bypass_pins(chip.ref, rb.rules, rb.fns, {p.number for p in chip.pads})
            for cap in s:
                self.bypass.setdefault(cap, chip.ref)
        self._geo: dict = {}

    # what the rule judges --------------------------------------------------------------------

    def judges(self, ref: str) -> str:
        """"side" (both terms), "walls" (a bypass cap: walls alone) or "" (not judged)."""
        c = self.rb.b.component(ref)
        if c is None or c in self.rb.chips or c in self.rb.conns or not 2 <= len({p.number for p in c.pads if p.net > 0}) <= 4:
            return ""
        if ref in self.bypass:
            return "walls" if any(self.rb.ground(p.net) for p in c.pads) else ""
        if self._series_node(c):
            return ""
        return "side"

    def _series_node(self, c: B.Component) -> bool:
        from .report import series
        rb = self.rb
        if series(rb, c):
            return True
        nets = {k.net for k in c.pads if k.net > 0 and not rb.ground(k.net)}
        return any(series(rb, o) for n in nets for o, _q in rb.netpads.get(n, ()) if o.ref != c.ref)

    def served(self, part: B.Component, field: list) -> list:
        """[(chip as it stands in `field`, the chip pins part serves, their sides)]: rule 6's
        reading (a pin on part's nets, signal pins before power, never ground; a cap's live rail
        pins when it has no signal one), the chips of part's block first when it has one."""
        rb = self.rb
        nets = {k.net for k in part.pads if k.net > 0 and not rb.ground(k.net)}
        chips = [c for c in field if c.ref in self.chip_refs]
        block = rb.block_of.get(part.ref)
        mates = [c for c in chips if block and rb.block_of.get(c.ref) == block]
        out = []
        for chip in sorted(mates or chips, key=lambda c: _natural(c.ref)):
            links = [p for p in rb.pins(chip) if p.net in nets]
            sig = [p for p in links if rb.signal(p.net)]
            links = sig or ([p for p in links if rb.live(p.net)] if part.ref[:1] == "C" else [])
            if links:
                out.append((chip, links, sorted({rb.side(chip, p) for p in links})))
        return out

    # the two terms ---------------------------------------------------------------------------

    def off_side(self, part: B.Component, served: list) -> bool:
        """Rule 6: it serves pins of a chip and stands on none of their sides (inside the chip's
        box, over it, counts as on)."""
        if not served:
            return False
        for chip, _links, want in served:
            at = self.rb.sides_of(chip, part.x, part.y)
            if not at or set(want) & at:
                return False
        return True

    def chip_of(self, part: B.Component, field: list) -> B.Component | None:
        """The chip part stands for: its bypass line's, else the nearest chip whose pins it serves."""
        ref = self.bypass.get(part.ref)
        if ref is not None:
            return next((c for c in field if c.ref == ref), None)
        served = self.served(part, field)
        if not served:
            return None
        return min(served, key=lambda j: (round(math.dist((part.x, part.y), (j[0].x, j[0].y)), 4), _natural(j[0].ref)))[0]

    def walled(self, part: B.Component, field: list) -> list[str]:
        """Part's ground pads that have no room for a via, as REF.PAD."""
        out = []
        chip = None
        for p in sorted(part.pads, key=lambda q: (len(q.number), q.number)):
            if p.net > 0 and self.rb.ground(p.net):
                chip = chip or self.chip_of(part, field)
                if self.via(part, p, field, chip) is None:
                    out.append(f"{part.ref}.{p.number}")
        return out

    def via(self, part: B.Component, pad: B.Pad, field: list, chip: B.Component | None = None) -> tuple[float, float] | None:
        """Where pad's via goes, or None: the house via one clearance off the pad (power.ground's
        own reach: 1, 1.4 and 1.8 times that), away from the chip part stands for, straight or
        within 45 degrees of it (rule 2: the ground pad toward free board for its via; a via
        squeezed in between the part and its chip is in the pins' way, the buttons R3), else
        away from the part itself; at most house.STUB past the pad's edge."""
        from .house import STUB
        from .tuck import _rect_dist, _rect_of
        r = VIA / 2
        half = max(pad.style.width, pad.style.height or pad.style.width) / 2
        d = half + self.cl + r + 0.1
        o = chip or part
        ax, ay = pad.x - o.x, pad.y - o.y
        n = math.hypot(ax, ay) or 1.0
        ax, ay = ax / n, ay / n
        dirs = [(math.cos(k * math.pi / 4), math.sin(k * math.pi / 4)) for k in range(8)]
        dirs = [v for v in dirs if v[0] * ax + v[1] * ay > math.cos(math.radians(67.5)) - 1e-6]
        dirs.sort(key=lambda v: (-round(v[0] * ax + v[1] * ay, 6), round(v[0], 6), round(v[1], 6)))
        near = [o for o in field if o.ref != part.ref and abs(o.x - pad.x) < 12 and abs(o.y - pad.y) < 12] + [part]
        rects = [(_rect_of(q), q is pad) for o in near for q in o.pads if q is not pad]
        rows = [rw for o in near if o.ref != part.ref for rw in self._geo_of(o).rows]
        for k in (1.0, 1.4, 1.8):
            if k * d - half - r > STUB + 1e-9:
                break
            for ux, uy in dirs:
                x, y = pad.x + ux * k * d, pad.y + uy * k * d
                if not self._on_board(x, y, r + self.edge):
                    continue
                if any(_rect_dist(x, y, rc) < r + self.cl - 1e-6 for rc, _me in rects):
                    continue
                if any(self._in_band(x, y, r, rw) for rw in rows):
                    continue
                return (round(x, 3), round(y, 3))
        return None

    def _geo_of(self, c: B.Component):
        from .propose import Geo
        g = self._geo.get(id(c))
        if g is None or g.c is not c:
            g = self._geo[id(c)] = Geo(c, self.tuck.get(c.ref))
        return g

    def _in_band(self, x: float, y: float, r: float, rw) -> bool:
        """A via of radius r at (x, y) inside a row's standoff band: across the row's span and
        less than the standoff past its pad tips, edge to edge (propose.legal's test for a pad)."""
        ux, uy, tip, lo, hi, need, _lays = rw
        n = x * ux + y * uy
        t = x * -uy + y * ux
        if t + r <= lo + 1e-3 or t - r >= hi - 1e-3 or n + r <= tip + 1e-3:
            return False
        return max(0.0, n - r - tip) < need - 0.005

    def _on_board(self, x: float, y: float, m: float) -> bool:
        if not self.outline:
            return True
        from .where import _inside
        return all(_inside(self.outline, x + dx, y + dy) for dx, dy in ((0, 0), (m, 0), (-m, 0), (0, m), (0, -m)))

    # the class, and the best slot --------------------------------------------------------------

    def klass(self, part: B.Component, field: list, served: list | None = None) -> tuple[int, int]:
        """(ground pads walled in, off its pins' side): lower is better; (0, 0) for a part the
        rule does not judge."""
        how = self.judges(part.ref)
        if not how:
            return (0, 0)
        walls = len(self.walled(part, field))
        if how == "walls":
            return (walls, 0)
        if served is None:
            served = self.served(part, field)
        return (walls, int(self.off_side(part, served)))

    def said(self, part: B.Component, field: list, served: list) -> list[str]:
        """The class in words."""
        out = [f"{w} ({self.rb.name(next(p.net for p in part.pads if f'{part.ref}.{p.number}' == w))}) has no room for its via"
               for w in self.walled(part, field)]
        if self.judges(part.ref) == "side" and self.off_side(part, served):
            chip, links, want = min(served, key=lambda j: (round(math.dist((part.x, part.y), (j[0].x, j[0].y)), 4), _natural(j[0].ref)))
            at = sorted(self.rb.sides_of(chip, part.x, part.y))
            out.append(f"sits {'-'.join(at)} of {chip.ref}; it serves {' '.join(f'{chip.ref}.{p.number}' for p in links)} "
                       f"on the {' and '.join(want)} side")
        return out

    def best(self, part: B.Component, field: list, served: list, wall: tuple | None = None):
        """(class, Slot) of the best slot about the pins part serves (propose.Slots, where put lands
        each line among `field`); among equals the served pad nearest its pin, then the least move; None with no slot."""
        from .propose import Slots
        slots = Slots(self.cl, {k: v for k, v in self.tuck.items()}, self._geo_of, wall, None,
                      lambda c: self._on_board_part(c))
        got = []
        for chip, links, _want in served:
            for pin in links:
                for k in sorted(part.pads, key=lambda q: (len(q.number), q.number)):
                    if k.net != pin.net:
                        continue
                    for sl in slots.about(part, k.number, chip, pin.number, field=field):
                        if not self._on_board_part(sl.part):
                            continue
                        moved = math.hypot(sl.part.x - part.x, sl.part.y - part.y)
                        # among equals the shorter run to the pin (the score's wire), then the least move
                        kk = next(q for q in sl.part.pads if q.number == k.number)
                        run = math.hypot(kk.x - pin.x, kk.y - pin.y)
                        got.append((self.klass(sl.part, field, self.served(sl.part, field)), round(run, 3), round(moved, 3), sl.cmd, sl))
        if not got:
            return None
        got.sort(key=lambda t: t[:4])
        return got[0][0], got[0][4]

    def _on_board_part(self, c: B.Component) -> bool:
        if not self.outline:
            return True
        from .where import _inside
        g = self._geo_of(c)
        e = 0.01
        return all(_inside(self.outline, x, y) for bx in [q[:4] for q in g.pads] + [g.cy]
                   for x, y in ((bx[0] + e, bx[1] + e), (bx[2] - e, bx[1] + e), (bx[0] + e, bx[3] - e), (bx[2] - e, bx[3] - e)))

    # propose's door ------------------------------------------------------------------------------

    def judge(self, ref: str, part: B.Component, placed: dict) -> tuple[int, int]:
        """The class of `part` (ref at a slot) among the parts down: propose keeps the best."""
        if not self.judges(ref):
            return (0, 0)
        field = [c for r, c in placed.items() if r != ref]
        return self.klass(part, field)


def outline(rb) -> list | None:
    """The board's outline as a polygon, None when it has none or seed's placeholder."""
    b = rb.b
    if not b.outline:
        return None
    if getattr(rb, "given", None) is None:
        try:
            from . import cli
            if cli._placeholder(rb.path, b):
                return None
        except Exception:
            pass
    return [(q[0], q[1]) for q in b.outline]


def _natural(ref: str):
    import re
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", ref)]
