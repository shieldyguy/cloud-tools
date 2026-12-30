# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Tuck a part's satellites in against the pins they serve, the house way.

The anchor is any part you name; a satellite is any other part in its
block with a pad on a net that also lands on a pad of the anchor
(a connector block gets tucked around its
connector, a four-resistor block around the resistor you pick). The trace leaves the chip's pad
along the pad's own axis, at 90 degrees to the pad row, and runs
straight to the satellite: so the satellite's served pad sits on that
line, and the search is one-dimensional, outward from the pin. The
part lies along the pad row (`lie="along"`: the trace hits its pad
from the side) or points outward (`lie="out"`). It stops the pin's gap
off the chip's pad, edge to edge: standoff() below, the one definition
tuck, put, egress and report read (100 mil off a row pitched
under 1 mm with more than four pins, 60 mil off any other row, 0.5 mm
off a pin in no row), unless REF:MIL, a `tuck REF MIL` line or --gap
names one; and no spot inside any row's standoff is taken: tucking
something closer and then refusing it under the gap rule would be a
confusion of the rules. The earlier egress choice, tight where a landing
covered no pin that needed a lane, went with it.
The same gap holds off any part with a row of pins that a near line
names with the satellite, a connector too, and the part lands on that
pin's side (ch32's USB-C: "J1
should be treated the same way ICs are"). Neighbouring pins
that both take a part stagger, because the first one's extent claims
the space and the second must go further out.

A locked part (KiCad's lock) is a hand
placement: it is named in the report and never moved or parked. A
locked anchor is fine; the anchor does not move anyway.

A spot is taken only when the part's whole extent is clear there and
the wire is one straight segment. A part with no spot on its pin is
left where it was and named; it never falls through to a power pin.
A second pass takes every part the straight one left unwired or
without a spot and lets it off its pin's line with a dogleg (`_dogleg`),
saying a line per part, inside a time budget.
Links are tried in net order: signal nets first; a part whose only
links are power uses its power pin when its other pad is ground (a
decoupling cap), and is left for the part it serves when its other pad
is a signal the chip does not have (a collector load on VREF). Ground
never serves. A part with pads on two of the chip's pins (a cap across
CPO/CPI) lies across them, centred, its axis along the row.

`bands` are the connectors' legend strips (route.legend_bands): no
part's extent lands in one; a wire may cross it.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass

from . import board as B
from . import units as U
from .route import CELL, Claims, Rules, _astar, extent, say_bands, wire


@dataclass
class Result:
    ref: str
    moved: bool
    where: tuple[float, float, float] | None      # x, y, deg
    wires: list[tuple]                            # (net id, c1, p1, c2, p2, lay, width, pts)
    note: str


def is_ground(name: str) -> bool:
    """A ground net: named 0, or a name starting with GND."""
    n = name.upper()
    return n == "0" or n.startswith("GND")


def _served(b: B.Board, chip: B.Component, block: set[str] | None, power: set[str], skip: set[str] = frozenset(),
            serve: dict[str, set[str]] | None = None, elsewhere: list | None = None):
    """(part, links) per two-pad part in the block sharing a net with the
    chip. Links are (part pad, chip pad), best net class only: signal
    links when the part has any, else its power links. Ground never.
    `serve` names the chip pads a part is for (the circuit file's `bypass
    CAP REF.PIN` lines): its links are cut to those pads, so six caps on one
    rail each go to their own pin, not to whichever is free (Micro J).
    A part that meets the chip only on a power net and whose other pad is
    a signal elsewhere is not the chip's: it goes into `elsewhere` as
    (part, [REF.PIN it serves])."""
    chip_pads: dict[int, list[B.Pad]] = {}
    for p in chip.pads:
        if p.net >= 0:
            chip_pads.setdefault(p.net, []).append(p)
    out = []
    for c in b.components:
        if c is chip or (block is not None and c.ref not in block) or c.ref in skip:
            continue
        links = [(p, q) for p in c.pads if p.net in chip_pads and not is_ground(b.nets.get(p.net, "")) for q in chip_pads[p.net]]
        signal = [l for l in links if b.nets.get(l[0].net, "") not in power]
        if links and not signal and not (serve and c.ref in serve):
            # only power links: a decoupling cap's other pad is ground and it
            # serves the power pin; a part whose other pad is a signal the
            # chip does not have serves that signal's part, and the power
            # net's pin on the chip is only its source (svf run 3, row 20:
            # R10, Q3's collector load, tucked on U1's VREF pin)
            other = {p.net for p in c.pads if p.net >= 0 and p.net not in chip_pads
                     and not is_ground(b.nets.get(p.net, "")) and b.nets.get(p.net, "") not in power}
            served = [f"{o.ref}.{q.number}" for o in b.components if o is not c
                      for q in o.pads if q.net in other]
            if served:
                if elsewhere is not None:
                    elsewhere.append((c, served))
                continue
            if len({p.number for p in c.pads}) > 2:
                # a part of three pads or more that meets the chip only on a rail is another chip's
                # neighbour, not its satellite: sensor-mcu's LDO U3 was tucked behind U1 on +3V3
                if elsewhere is not None:
                    elsewhere.append((c, []))
                continue
        links = signal or links
        if serve and c.ref in serve:
            links = [l for l in links if l[1].number in serve[c.ref]] or links
        if links:
            out.append((c, links))
    return out


def _axis(chip: B.Component, pad: B.Pad) -> tuple[int, int]:
    """Outward unit vector of a chip pad, snapped to 90 degrees: along the
    pad's long side, away from the chip centre. A square pad goes by its
    offset from the centre alone, which on a long package is wrong at the
    row ends: SOIC-28 pin 13 sits 7 mm along the row and 5 mm out, and its
    wire ran up the row through pin 14 (MCP23017)."""
    dx, dy = pad.x - chip.x, pad.y - chip.y
    ax, ay = _half(pad, 1, 0), _half(pad, 0, 1)
    if ax > 1.2 * ay:
        return (1 if dx > 0 else -1, 0)
    if ay > 1.2 * ax:
        return (0, 1 if dy > 0 else -1)
    return (1 if dx > 0 else -1, 0) if abs(dx) >= abs(dy) else (0, 1 if dy > 0 else -1)


def _half(p: B.Pad, ux: float, uy: float) -> float:
    """Half extent of a pad along a direction, from its own rotated box."""
    c, s = math.cos(p.angle), math.sin(p.angle)
    w, h = p.style.width / 2, (p.style.height or p.style.width) / 2
    return abs(ux * c + uy * s) * w + abs(-ux * s + uy * c) * h


# the gap off a row's pins is standoff() (100 mil off a fine-pitch row,
# 60 mil off any other, pad edge to pad edge; put, egress and report read the same function):
# --gap informs where tuck tucks: tucking something closer and then refusing it under the
# gap rule would be a confusion of the rules.
# FINE_PITCH is rows()' fine test, TIGHT_MIL the gap off a pin in no row
FINE_PITCH = 1.0            # mm, pad centre to pad centre along a row; rows()' fine test
TIGHT_MIL = 0.5 / 0.0254    # 0.5 mm, pad edge to pad edge: the gap off a part with no row of pins


def pitch(chip: B.Component) -> float | None:
    """The finest pad pitch along any row of the part, mm: neighbours that
    leave the same side, the exposed pad left out (four times the median
    pad's area). None for a part with no row of two."""
    areas = sorted(p.style.width * (p.style.height or p.style.width) for p in chip.pads)
    med = areas[len(areas) // 2] if areas else 0
    rows: dict[tuple[int, int], list[float]] = {}
    for p in chip.pads:
        if len(chip.pads) >= 5 and p.style.width * (p.style.height or p.style.width) > 4 * med:
            continue
        ux, uy = _axis(chip, p)
        rows.setdefault((ux, uy), []).append(p.x * -uy + p.y * ux)
    steps = [b_ - a_ for ts in rows.values() for a_, b_ in zip(sorted(ts), sorted(ts)[1:]) if b_ - a_ > 0.05]
    return min(steps) if steps else None


# the standoff, the one definition: 100 mil off a fine-pitch row, 60 mil off any other,
# pad edge to pad edge. The gap is tuck's parameter, so it lives here; against, egress and report import it
FINE_MIL = 100.0                     # off a fine-pitch row
COARSE_MIL = 60.0                    # off any other row of pins
FINE_PINS = 4                        # a row is fine with more pins than this under FINE_PITCH: a SOT-23-6 at 0.95 is coarse


def rows(c: B.Component) -> list[dict]:
    """The part's rows of pins: the pads that leave one side (tuck's _axis), the exposed
    pad left out as tuck.pitch leaves it, two pads or more, on a part of three pads or more
    (egress's parts: a two-pad part has no row, though _axis reads a 1206's tall pads as
    both leaving one side). Each {axis, pads, pitch, n, fine}."""
    if len({p.number for p in c.pads}) < 3:
        return []
    areas = sorted(p.style.width * (p.style.height or p.style.width) for p in c.pads)
    med = areas[len(areas) // 2] if areas else 0
    by: dict[tuple[int, int], list[B.Pad]] = {}
    for p in c.pads:
        if len(c.pads) >= 5 and p.style.width * (p.style.height or p.style.width) > 4 * med:
            continue
        by.setdefault(_axis(c, p), []).append(p)
    out = []
    for (ux, uy), ps in by.items():
        ts = sorted(p.x * -uy + p.y * ux for p in ps)
        steps = [b_ - a_ for a_, b_ in zip(ts, ts[1:]) if b_ - a_ > 0.05]
        if not steps:
            continue
        pt = min(steps)
        n = len({round(t, 3) for t in ts})
        out.append({"axis": (ux, uy), "pads": ps, "pitch": pt, "n": n, "fine": pt < FINE_PITCH - 1e-3 and n > FINE_PINS})
    return out


def _row_said(c: B.Component, r: dict) -> tuple[float, str]:
    mil = FINE_MIL if r["fine"] else COARSE_MIL
    return mil, f"{mil:g} mil: {c.ref}'s pins are at {round(r['pitch'], 2):g} mm pitch, {r['n']} in the row"


def standoff(c: B.Component, pad: B.Pad | None = None) -> tuple[float, str] | None:
    """(mil, why) a part stands off this part's row: 100 mil off a fine-pitch
    row (pitch under 1 mm, more than four pins), 60 mil off any other; the row holding `pad`,
    else the part's finest. None for a part with no row of pins. tuck, put, egress and report
    read this one function; it lives here because the gap is tuck's parameter."""
    rs = rows(c)
    if pad is not None:
        rs = [r for r in rs if any(p is pad for p in r["pads"])]
    if not rs:
        return None
    return _row_said(c, max(rs, key=lambda r: (r["fine"], -r["pitch"])))


def is_fine(c: B.Component) -> bool:
    return any(r["fine"] for r in rows(c))


def default_gap(anchor: B.Component, pad: B.Pad | None = None) -> tuple[float, str]:
    """(mm, why) for a relative command that names no gap: the anchor row's standoff, else 0.5 mm."""
    st = standoff(anchor, pad)
    if st is not None:
        return st[0] * U.MIL, st[1]
    return TIGHT_MIL * 0.0254, f"{anchor.ref} has no row of pins"


def in_standoff(a: B.Component, b: B.Component, named_mm: float | None = None) -> tuple[str, str, float, float, str] | None:
    """The worst place a pad of one part stands inside the standoff of the other's row, pad
    edge to the row's pad tips, across the row's span, on a shared copper layer: (row's part,
    the other part, mm off, standoff mm, why); None when clear. `named_mm` (a `gap MIL` on
    the command) stands for the ruled standoff."""
    A, Bb = _pads_box(a), _pads_box(b)
    reach = FINE_MIL * U.MIL + 0.1
    if A[0] > Bb[2] + reach or Bb[0] > A[2] + reach or A[1] > Bb[3] + reach or Bb[1] > A[3] + reach:
        return None
    worst = None
    for owner, other in ((a, b), (b, a)):
        for r in rows(owner):
            mil, why = _row_said(owner, r)
            need = named_mm if named_mm is not None else mil * U.MIL
            if named_mm is not None:
                why = f"{U.mil(named_mm)} named"
            ux, uy = r["axis"]
            rx, ry = -uy, ux
            tip = max(_reach(B.pad_box(p), ux, uy)[1] for p in r["pads"])
            lo = min(_reach(B.pad_box(p), rx, ry)[0] for p in r["pads"])
            hi = max(_reach(B.pad_box(p), rx, ry)[1] for p in r["pads"])
            lays = set().union(*(_layers(p) for p in r["pads"]))
            for q in other.pads:
                if not (_layers(q) & lays):
                    continue
                bq = B.pad_box(q)
                n0, n1 = _reach(bq, ux, uy)
                l0, l1 = _reach(bq, rx, ry)
                if min(hi, l1) - max(lo, l0) <= 1e-3 or n1 <= tip + 1e-3:
                    continue
                d = max(0.0, n0 - tip)
                if d < need - 0.005 and (worst is None or need - d > worst[3] - worst[2]):
                    worst = (owner.ref, other.ref, d, need, why)
    return worst


def _out(anchor: B.Component, q: B.Pad) -> tuple[int, int]:
    """The outward axis of the anchor's pad q, snapped to 90 degrees: tuck's _axis for a part
    with a row of pins; on a two-pad part, away from its other pad along the body. _axis read a
    1206 by its pads' long side, so with F1 standing upright `D1.2 against F1.2` stood D1
    sideways onto F1 and the line read as resolving at F1's old spot (three agents)."""
    if len({p.number for p in anchor.pads}) == 2:
        o = [k for k in anchor.pads if k.number != q.number]
        dx = q.x - sum(k.x for k in o) / len(o)
        dy = q.y - sum(k.y for k in o) / len(o)
        if abs(dx) >= abs(dy):
            return (1 if dx > 0 else -1, 0)
        return (0, 1 if dy > 0 else -1)
    return _axis(anchor, q)


def _pads_box(c: B.Component) -> tuple:
    bs = [B.pad_box(p) for p in c.pads]
    if not bs:
        return (c.x, c.y, c.x, c.y)
    return (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))


def _layers(p: B.Pad) -> set[str]:
    return {"Top", "Bottom"} if p.side == "Both" else {p.side}


def _reach(box, nx: float, ny: float) -> tuple[float, float]:
    """A box's least and greatest reach along an axis-aligned direction."""
    vals = [x * nx + y * ny for x in (box[0], box[2]) for y in (box[1], box[3])]
    return min(vals), max(vals)



def gaps_said(chip: B.Component, named: float | None = None) -> str:
    """The gap line for an anchor, one clause per row kind: what each row of
    its pins stands a satellite off, and why (standoff()), or the
    named gap."""
    if named is not None:
        return f"{U.mil(named)} named, off every pin of {chip.ref}"
    said = []
    for r_ in rows(chip):
        mil, why = _row_said(chip, r_)
        if why not in said:
            said.append(why)
    if not said:
        return f"{U.mil(TIGHT_MIL * 0.0254)}: {chip.ref} has no row of pins"
    return "; ".join(said)


class Rows:
    """The rows of pins a satellite stands off, and by how much: the anchor's,
    and every part with a row of pins that a near line names with the
    satellite, a connector too (ch32's USB-C: "J1 should be
    treated the same way ICs are"). The gap off a row's pin is
    standoff() of its part and pad, or the gap named for the anchor
    (REF:MIL, a `tuck REF MIL` line, --gap); off a pin in no row (a two-pad
    anchor, an exposed pad) 0.5 mm. A spot inside any row's standoff is
    refused by in_standoff(), the test put and report hold a board to,
    so tuck never lands a part that rule then calls illegal.

    The lane test (a spot nearer than the standoff taken where it
    covered no pin that needed a lane) went with it: it chose the gap and
    nothing else. What stays of Egress is the partner bookkeeping: which
    parts a near line names with a satellite, so their rows are met as the
    anchor's are (out along the pin's axis, on the pin's side)."""

    def __init__(self, b: B.Board, chip: B.Component, named: float | None, near: list | None = None):
        self.b, self.chip, self.named = b, chip, named
        self.partners: dict[str, set[str]] = {}                  # ref: the refs its lines name with it
        for g in near or []:
            refs = {ref for ref, _p in g}
            for ref in refs:
                self.partners.setdefault(ref, set()).update(refs - {ref})
        self._has: dict[str, bool] = {}

    def gap(self, owner: B.Component, q: B.Pad) -> tuple[float, str]:
        """(mm, why) a satellite's pad stands off this pin, pad edge to pad edge."""
        if owner.ref == self.chip.ref and self.named is not None:
            return self.named, f"{U.mil(self.named)} named"
        st = standoff(owner, q)
        if st is None:
            return TIGHT_MIL * 0.0254, f"{U.mil(TIGHT_MIL * 0.0254)}: {owner.ref}.{q.number} is in no row of pins"
        return st[0] * U.MIL, st[1]

    def is_row(self, ref: str) -> bool:
        """A partner with a row of pins (rows())."""
        if ref not in self._has:
            c = self.b.component(ref)
            self._has[ref] = c is not None and bool(rows(c))
        return self._has[ref]

    def rows(self, cand: B.Component) -> list[B.Component]:
        """The parts whose rows this satellite stands off: the anchor, and every
        part with a row a near line names with it."""
        out = [self.chip]
        for ref in sorted(self.partners.get(cand.ref, set()) - {self.chip.ref, cand.ref}):
            c = self.b.component(ref)
            if c is not None and self.is_row(ref):
                out.append(c)
        return out

    def inside(self, cand: B.Component) -> str:
        """"" when the spot stands clear of every row's standoff, else what it
        stands inside, as in_standoff() says it."""
        for row in self.rows(cand):
            hit = in_standoff(row, cand, self.named if row is self.chip else None)
            if hit is not None:
                return f"{hit[1]} {U.mil(hit[2])} off {hit[0]}'s row, inside its {U.mil(hit[3])} ({hit[4]})"
        return ""

    def note(self, cand: B.Component) -> str:
        """The gap a landing took, per row, as put's line says it: the nearest
        pin, pad edge to pad edge, and the gap and why."""
        said = []
        for row in self.rows(cand):
            # the nearest pin, its own net's first on a tie: the pin served, not the one beside it
            d, k, q = min(((_pad_gap(k, q), k, q) for k in cand.pads for q in row.pads),
                          key=lambda t: (round(t[0], 3), t[1].net != t[2].net), default=(None, None, None))
            if d is None or d > 5.0:
                continue
            g, why = self.gap(row, q)
            # the standoff holds across a row's span (in_standoff); a part past the row's end,
            # nearer than the gap corner to corner, says so (the AP63203's C2 off U1.6)
            past = ""
            r_ = next((r_ for r_ in rows(row) if any(p_ is q for p_ in r_["pads"])), None)
            if r_ is not None and d < g - 0.005:
                rx, ry = -r_["axis"][1], r_["axis"][0]
                lo = min(_reach(B.pad_box(p_), rx, ry)[0] for p_ in r_["pads"])
                hi = max(_reach(B.pad_box(p_), rx, ry)[1] for p_ in r_["pads"])
                if all(min(hi, l1) - max(lo, l0) <= 1e-3 for l0, l1 in (_reach(B.pad_box(k_), rx, ry) for k_ in cand.pads)):
                    past = f", past the end of {row.ref}'s row, where the gap does not reach"
            said.append(f"{cand.ref}.{k.number} {U.mil(d)} off {row.ref}.{q.number}, pad edge to pad edge{past} "
                        f"(the gap {why if why.startswith(U.mil(g)) else f'{U.mil(g)}: {why}'})")
        return "; ".join(said)


def _edge_dist(x: float, y: float, p: B.Pad) -> float:
    """Distance from a point to the nearest point of a pad's rectangle. A
    near partner is measured here, not to the pad's centre: a 2.8 mm
    exposed pad's centre lies under the chip where no part can go, and
    measured there it pulled a bypass cap sideways off its supply pin
    (thermo C1); measured to its edge it is met from right beside
    the chip."""
    c, s_ = math.cos(-p.angle), math.sin(-p.angle)
    lx, ly = x - p.x, y - p.y
    ux, uy = lx * c - ly * s_, lx * s_ + ly * c
    w, h = p.style.width / 2, (p.style.height or p.style.width) / 2
    dx, dy = max(0.0, abs(ux) - w), max(0.0, abs(uy) - h)
    return math.hypot(dx, dy)


def _place(part: B.Component, x: float, y: float, deg: float) -> B.Component:
    """The part at x, y, deg with pads and shapes recomputed from their current offsets."""
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    ca, sa = math.cos(-part.angle), math.sin(-part.angle)
    def mv(px, py):
        lx, ly = px - part.x, py - part.y
        ux, uy = lx * ca - ly * sa, lx * sa + ly * ca
        return x + ux * c - uy * s, y + ux * s + uy * c
    pads = [B.Pad(p.id, p.number, p.style, *mv(p.x, p.y), a + (p.angle - part.angle), p.side, p.net) for p in part.pads]
    shapes = [B.Shape(sh.type, sh.layer, sh.width, [mv(px, py) for px, py in sh.points], sh.text, sh.size) for sh in part.shapes]
    return B.Component(part.id, part.ref, part.name, part.value, part.pattern, x, y, a, part.side, pads, shapes, part.holes, part.locked)


def _centre_for(part: B.Component, p: B.Pad, q: B.Pad, ux: float, uy: float, d: float, deg: float) -> tuple[float, float]:
    """Part centre that puts pad p on q's line, d out from q, at angle deg."""
    a = math.radians(deg); c, s = math.cos(a), math.sin(a)
    ca, sa = math.cos(-part.angle), math.sin(-part.angle)
    lx, ly = p.x - part.x, p.y - part.y
    fx, fy = lx * ca - ly * sa, lx * sa + ly * ca            # served pad offset in the footprint frame
    ox, oy = fx * c - fy * s, fx * s + fy * c
    return q.x + ux * d - ox, q.y + uy * d - oy


def _crosses_pad(path, pad: B.Pad, grow: float) -> bool:
    """Does a polyline pass through this pad's copper (grown by clearance)?"""
    c, s = math.cos(pad.angle), math.sin(pad.angle)
    hw, hh = pad.style.width / 2 + grow, (pad.style.height or pad.style.width) / 2 + grow
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        n = max(1, int(math.dist((ax, ay), (bx, by)) / (CELL / 2)))
        for k in range(n + 1):
            dx, dy = ax + (bx - ax) * k / n - pad.x, ay + (by - ay) * k / n - pad.y
            u, v = dx * c + dy * s, -dx * s + dy * c
            if abs(u) <= hw and abs(v) <= hh:
                return True
    return False


def _own_pads_clear(cand: B.Component, endpoint: B.Pad, path, r: Rules) -> bool:
    """The candidate is not in the claims yet (it is being placed), so a
    wire to one of its pads is checked against its other pads here."""
    return not any(_crosses_pad(path, k, r.clearance + r.width / 2) for k in cand.pads if k is not endpoint)


def _fits(cl: Claims, chip: B.Component, part: B.Component, cand: B.Component, p: B.Pad, q: B.Pad, lay: int, r: Rules, clear=None):
    own = {part.ref} | {f"{part.ref}.{k.number}" for k in part.pads}
    x0, y0, x1, y1 = extent(cand)
    blk = cl.box_free(lay, x0, y0, x1, y1, own)
    if blk is not None:
        return None, blk
    if not _in_outline(cl.b, (x0, y0, x1, y1)):
        return None, "the board edge"
    if clear is not None and not clear:
        clear.append(cand)                      # the first spot that is clear, whether or not it wires
    cp = next(k for k in cand.pads if k.number == p.number)
    # the straight pass wants a straight wire and nothing else: wire() would go
    # on to a board-wide A* at every 0.05 mm step out to reach, two orientations
    # each, and a part with no straight spot spent minutes learning so
    owners = (f"{chip.ref}.{q.number}", f"{part.ref}.{cp.number}")
    allow = set(owners) | {o.split(".")[0] for o in owners}
    A, Bp = (q.x, q.y), (cp.x, cp.y)
    if not (abs(A[0] - Bp[0]) < CELL / 2 or abs(A[1] - Bp[1]) < CELL / 2):
        return None, "the pads are not in line"
    blk = cl.blocker(lay, *A, *Bp, allow)
    if blk is not None:
        return None, f"straight run blocked by {blocker_name(blk)}"
    path = [A, Bp]
    if not _own_pads_clear(cand, cp, path, r):
        return None, f"{part.ref}'s other pad"
    return (q.net, chip.id, q.id, part.id, cp.id, lay, r.width, path), None


def _wire_near(cl: Claims, a: B.Pad, b: B.Pad, owners: tuple[str, str], lay: int, margin: float, search: bool = True):
    """route.wire with A* given the cells of the box around a and b grown
    by `margin` mm, enough for a dogleg of three bends. route's budget is
    200000 cells, and a goal walled in behind a pin spent all of them,
    5.7 s a spot, 400 spots a part (MCP23017).
    Returns (path or None, whether A* ran and found nothing); `search`
    False tries route.wire's shapes alone."""
    allow = set(owners) | {o.split(".")[0] for o in owners}
    A, Bp = (a.x, a.y), (b.x, b.y)
    clear = lambda *pts: all(cl.blocker(lay, *p, *q, allow) is None for p, q in zip(pts, pts[1:]))
    dx, dy = abs(A[0] - Bp[0]), abs(A[1] - Bp[1])
    aligned = dx < CELL / 2 or dy < CELL / 2
    if aligned and clear(A, Bp):
        return [A, Bp], False
    for mid in ((Bp[0], A[1]), (A[0], Bp[1])):
        if clear(A, mid, Bp):
            return [A, mid, Bp], False
    if not aligned:                               # route.wire's 45-degree shapes, in its order
        if abs(dx - dy) < CELL / 2 and clear(A, Bp):
            return [A, Bp], False
        d = min(dx, dy)
        sx, sy = math.copysign(d, Bp[0] - A[0]), math.copysign(d, Bp[1] - A[1])
        for mid in ((A[0] + sx, A[1] + sy), (Bp[0] - sx, Bp[1] - sy)):
            if clear(A, mid, Bp):
                return [A, mid, Bp], False
    if not search or not cl.free(lay, *Claims.cell(*Bp), allow):
        return None, False                        # a taken goal cell: A* would spend its whole budget learning it
    cells = int((dx + 2 * margin) / CELL + 1) * int((dy + 2 * margin) / CELL + 1)
    path = _astar(cl, lay, A, Bp, allow, limit=cells)
    return path, path is None


def _dogleg(cl: Claims, chip: B.Component, part: B.Component, links, lay: int, r: Rules,
            reach: float, lie: str, st: "Rows", mates=(), side: float = 2.0, bends: int = 3,
            cap: int = 100, misses: int = 24, deadline: float | None = None):
    """The second pass's spot: the served pad up to `side` mm off its pin's
    line along the row, the wire leaving the pin along its axis and then
    any path of at most `bends` corners. Nearest spot first, outward plus
    sideways distance, so a straight spot still wins when there is one.

    Why a second pass and not a reordered first one: on a 0.5 mm
    pitch the straight pass cannot serve two neighbouring pins in any
    order. The nearer 0603 (0.86 mm pads, plus clearance and half a
    track: 0.68 mm each side of its line) covers the next pin's line, and
    two parts on one pin stack on one line. Fewest-candidates-first
    reorders who gets boxed out; it does not stop it. So the leftovers
    step sideways, and one boxed in on both sides makes the tucked parts
    on its side of the chip lift and come back after it, off their lines
    too; if any of them then finds no spot, nothing moves.

    `mates` are (part, its pad, the chip pad it serves) already tucked: a
    second cap on one supply pin finds the pin's escape taken by the first
    cap's wire, so it may sit behind that cap and wire to its pad. Only a
    part on the same chip pad: a cap behind a pull-up's supply end
    decouples nothing.

    Bounded: at most `cap` spots are routed, each A* held to its
    own box; after `misses` searches that found nothing only route.wire's
    shapes are tried (behind a cap whose pad the first wire walls in,
    every search fails); nothing after `deadline`. A part that wires does
    so on its first spot (ADS1115, INA226) or within 100 (MCP23017's R6);
    one that did not spent 400 searches of the whole board, and the lifts
    on a SOIC-28 run this call a dozen times."""
    if len({id(q) for _, q in links}) > 1 and len({id(p) for p, _ in links}) == 2:
        return None                               # a part across two pins: the straight pass's or nothing
    tries = []
    for p, q in links:
        p = next(k for k in part.pads if k.number == p.number)      # the part as the first pass left it
        ux, uy = _out(chip, q)
        vx, vy = -uy, ux
        outdeg = math.degrees(math.atan2(uy, ux))
        degs = ((outdeg + 90, outdeg - 90) if lie == "along" else (outdeg, outdeg + 180))
        degs += tuple(a for a in (outdeg, outdeg + 180, outdeg + 90, outdeg - 90) if a not in degs)
        # the pin's gap (standoff(), or the one named) is the first rung
        ends = [(chip, q, _half(q, ux, uy) + st.gap(chip, q)[0], 0)]
        ends += [(m, t, _half(t, ux, uy) + r.clearance, 0) for m, t, pin in mates if t.net == q.net and pin == q.id]
        for e, (owner, t, off, i0) in enumerate(ends):
            d0 = off + _half(p, ux, uy)
            nd, ns = int((reach - d0) / CELL) + 1, int(side / CELL)
            for i in range(nd):
                for j in range(-ns, ns + 1):
                    for k, deg in enumerate(degs):
                        tries.append((i0 + i + abs(j), e, k, abs(j), owner, p, t, d0 + i * CELL, j * CELL, ux, uy, vx, vy, deg))
    tries.sort(key=lambda t: t[:4])
    own = {part.ref} | {f"{part.ref}.{k.number}" for k in part.pads}
    grow = r.clearance + r.width / 2
    rows = [k for k in chip.pads if k.side in ("Both", "Bottom" if lay else "Top")]
    routed = missed = 0
    seen: dict = {}            # the four turns of a part put its served pad on one spot: one search
    for _, _, _, _, owner, p, q, d, sd, ux, uy, vx, vy, deg in tries:
        cx, cy = _centre_for(part, p, q, ux, uy, d, deg)
        cand = _place(part, cx + vx * sd, cy + vy * sd, deg)
        if cl.box_free(lay, *extent(cand), own) is not None or not _in_outline(cl.b, extent(cand)):
            continue
        if st.inside(cand):
            continue
        cp = next(k for k in cand.pads if k.number == p.number)
        start = q
        if owner is chip:
            # off a chip pad along its own axis, clear of the row's rings,
            # before any bend: a wire that turned on the pad ran 0.01 mm
            # from the next pin (both boards)
            e = _half(q, ux, uy) + grow + CELL
            start = B.Pad(q.id, q.number, q.style, q.x + ux * e, q.y + uy * e, q.angle, q.side, q.net)
        key = (owner.ref, cp.number, round(start.x, 3), round(start.y, 3), round(cp.x, 3), round(cp.y, 3))
        if key not in seen:
            seen[key], miss = _wire_near(cl, start, cp, (f"{owner.ref}.{q.number}", f"{part.ref}.{cp.number}"), lay, 1.0,
                                         search=missed < misses)
            routed += 1; missed += miss
        path = seen[key]
        if routed > cap or (deadline is not None and time.monotonic() > deadline):
            break
        if path is None:
            continue
        if start is not q:
            path = [(q.x, q.y)] + path
        path = _straighten(path)
        if (len(path) - 2 <= bends and _own_pads_clear(cand, cp, path, r)
                and not any(_crosses_pad(path, k, grow) for k in rows if k is not q and k.net != q.net)):
            how = "straight" if len(path) == 2 else "one bend" if len(path) == 3 else f"{len(path) - 2} bends"
            return cand, (q.net, owner.id, q.id, part.id, cp.id, lay, r.width, path), how if owner is chip else f"behind {owner.ref}, {how}"
    return None


def _straighten(path):
    """The path without corners that do not turn."""
    out = [path[0]]
    for a, b in zip(path[1:], path[2:]):
        o = out[-1]
        if abs((a[0] - o[0]) * (b[1] - a[1]) - (a[1] - o[1]) * (b[0] - a[0])) > 1e-9:
            out.append(a)
    return out + [path[-1]]


def _park(b: B.Board, part: B.Component, w: float, h: float, box: tuple[float, float, float, float], clear: float) -> B.Component:
    """The first spot round `box` (the block's extent) where `part` overlaps
    no other part, `clear` mm from everything: down the right side 3 mm off,
    then the left, then along the bottom and the top, 1 mm a step, out to
    12 mm; past that, the right column as before."""
    bx0, by0, bx1, by1 = box
    others = [extent(c) for c in b.components if c.ref != part.ref]
    def free(cx, cy):
        x0, y0, x1, y1 = cx - w / 2 - clear, cy - h / 2 - clear, cx + w / 2 + clear, cy + h / 2 + clear
        return not any(x0 < ox1 and ox0 < x1 and y0 < oy1 and oy0 < y1 for ox0, oy0, ox1, oy1 in others)
    span_y = [by1 - h / 2 - i for i in range(0, int(by1 - by0) + 1)]
    span_x = [bx0 + w / 2 + i for i in range(0, int(bx1 - bx0) + 1)]
    for off in range(3, 13):
        rungs = ([(bx1 + off + w / 2, y) for y in span_y] + [(bx0 - off - w / 2, y) for y in span_y]
                 + [(x, by0 - off - h / 2) for x in span_x] + [(x, by1 + off + h / 2) for x in span_x])
        for cx, cy in rungs:
            if free(cx, cy):
                return _place(part, cx, cy, 0.0)
    return _place(part, bx1 + 3.0 + w / 2, by1 - h / 2, 0.0)



def _inside(poly, x, y) -> bool:
    hit = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def _in_outline(b: B.Board, box) -> bool:
    """Is the whole box inside the board's outline? True with no outline (an
    island staged off the board keeps to no edge). The claims map holds the
    edge as a ring of cells only, so a box wholly outside it read as clear:
    thermo R3 tucked to (-2.0, -22.7) and C3 to x 46.95 on a 45 mm board."""
    poly = [(x, y) for x, y, *_ in (b.outline or [])]
    if len(poly) < 3:
        return True
    x0, y0, x1, y1 = box
    return all(_inside(poly, x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))


def _pad_gap(a: B.Pad, b: B.Pad) -> float:
    """Pad edge to pad edge, mm, on the pads' boxes as turned."""
    ahx, ahy = _axis_box(a)
    bhx, bhy = _axis_box(b)
    dx = abs(a.x - b.x) - ahx - bhx
    dy = abs(a.y - b.y) - ahy - bhy
    return math.hypot(dx if dx > 0 else 0.0, dy if dy > 0 else 0.0)


def nearest_down(k: B.Pad, down) -> tuple[float, str]:
    """A near line's link (a line is a chain, not a clique):
    (mm, name) of the partner in `down`, (name, pad) pairs already down on
    the line, nearest pad `k`, pad edge to pad edge. Tuck scores a spot by
    it and `pcb wire --near` lays the same pair."""
    return min(((_pad_gap(k, q), n) for n, q in down), key=lambda t: t[0])


def blocker_name(owner: str) -> str:
    """A claims owner as a note names it: a pad with no number (a USB-C
    shell's tabs) is "J2's shell" on a connector, "an unnumbered pad of U1"
    elsewhere; the edge and copper by name. The notes printed "J2." (thermo
    run 2)."""
    if owner == "edge":
        return "the board edge"
    if owner == "trace":
        return "copper"
    ref, dot, num = owner.partition(".")
    if dot and not num:
        return f"{ref}'s shell" if ref.startswith("J") else f"an unnumbered pad of {ref}"
    if not dot and re.fullmatch(r"[A-Z]+\d+[A-Z]?", owner):
        return f"{owner}'s body"                   # its courtyard and silk, not a pad
    return owner


def on_board(b: B.Board, c: B.Component) -> bool:
    """Is the part's centre inside the outline? tuck keeps to the board edge
    around an anchor on the board, and has no edge around one staged off it
    (an island beside the board, no outline grown to tuck)."""
    poly = [(x, y) for x, y, *_ in (b.outline or [])]
    return not poly or _inside(poly, c.x, c.y)


def _near_where(lb: B.Board, placed: list, r: Rules, part: B.Component, links, bands, gap_at, keep=lambda cand: True,
                at_pin: float = 3.0):
    """(the part at the nearest spot `pcb where --near` finds within AT_PIN
    of a partner, the note) or (None, ""). The near pass walks out along
    four lines from each partner; `where` tries every point round it, and
    found thermo's C3 and R9 at their pins after tuck had walked them off.
    The board searched is the near pass's: the parts still to
    place stand nowhere, and an island has no edge."""
    import contextlib
    import copy
    import io
    from .where import Context, spots
    wb = copy.copy(lb)
    wb.components = list(lb.components) + list(placed) + [part]
    found = []
    e = extent(part)
    radius = at_pin + 3.0 + max(e[2] - e[0], e[3] - e[1]) / 2       # centres: a 14 mm inductor's lies 7 mm past its pad
    for _pn, o, op in links:
        try:
            with contextlib.redirect_stdout(io.StringIO()):         # where says the bands; tuck said them
                got, _n, _o, _net, _ref = spots(wb, r, Context(set(), [], list(bands)), part.ref, near=f"{o}.{op}",
                                           radius=radius, step=0.25 if radius <= 8 else 0.5, fold=False)
        except SystemExit:
            continue
        for s in got:
            cand = _place(part, s.x, s.y, s.angle)
            g = gap_at(cand, links)
            if g <= at_pin and not s.band and keep(cand):
                # at the pin, then the shortest lines: a series part leans toward
                # its other end (thermo R6, the 1 k into the ADC: 2.4 mm off C5.1
                # on the far side of J3 from U1, ranked by distance alone)
                found.append((round(s.ratline, 1), round(g, 1), s.x, s.y, s.angle, f"{o}.{op}"))
    if not found:
        return None, ""
    _rat, g, x, y, deg, at = min(found)
    return _place(part, x, y, deg), f"placed by `pcb where`'s search round {at}, {g:.1f} mm off it"


def _two_pad(c: B.Component) -> bool:
    return len({p.number for p in c.pads}) <= 2


def block_lines(b: B.Board, chip_ref: str, block: set[str] | None, lines: list, held: set[str] = frozenset()) -> list:
    """The near lines a tuck of `chip_ref` reads: every line naming the anchor
    or a part of its block, and every line naming a two-pad part such a line
    names, on out (hbridge-drv8870 alone: the block was U2 by itself,
    and `near R4.2 C8.2`, the shunt's and the cap's ground knot, the reason
    the lines exist, was never read; the nets play no part). A chip or a
    held part (a connector) on a line is a partner, never a way on: the
    neighbour block's own lines are its tuck's."""
    if block is None:
        return list(lines)
    reach = {chip_ref} | set(block)
    read: set[int] = set()
    grew = True
    while grew:
        grew = False
        for i, g in enumerate(lines):
            if i not in read and any(ref in reach for ref, _p in g):
                read.add(i); grew = True
                reach |= {ref for ref, _p in g if ref not in held and (c := b.component(ref)) is not None and _two_pad(c)}
    return [g for i, g in enumerate(lines) if i in read]


SLIDE = 0.25    # mm a near pad slides along its partner per try
_DEBUG = bool(__import__("os").environ.get("PCB_TUCK_DEBUG"))   # the scoot says each step it weighs
# clear spots a near part's walk refuses for want of an easy run before it stops
# and hands the part to `pcb where`'s search: R2 on ch32's USB-C, walled off its
# row by F1 and D1 at the standoff, ran 1 400 easy fits, minutes
EASY_MISSES = 60
WINDOW = 1.0    # mm past a near part's first clear rung still looked at
# a near part's named pad lands within this of its partner, pad edge to pad
# edge, or the part is not placed: a near line says the pads sit together.
# Thermo's signed placement has R6 2.85 mm off C5.1 and C5 2.3 mm off J3.1
# (the jack's body between); the tuck it replaced had R6 7 mm off, at J4
AT_PIN = 3.0


def _axis_box(p: B.Pad) -> tuple[float, float]:
    """(hx, hy): the pad's turned rectangle's half extents on the board axes
    (pad_box's), what _pad_gap measures with."""
    w, h = p.style.width / 2, (p.style.height or p.style.width) / 2
    ca, sa = abs(math.cos(p.angle)), abs(math.sin(p.angle))
    return w * ca + h * sa, w * sa + h * ca


def _rect_of(p: B.Pad) -> tuple:
    """A pad as a frame for point distances (_edge_dist's numbers, read once)."""
    return (p.x, p.y, math.cos(-p.angle), math.sin(-p.angle), p.style.width / 2, (p.style.height or p.style.width) / 2)


def _rect_dist(x: float, y: float, rect) -> float:
    px, py, c, s_, w, h = rect
    lx, ly = x - px, y - py
    ux, uy = lx * c - ly * s_, lx * s_ + ly * c
    dx, dy = abs(ux) - w, abs(uy) - h
    return math.hypot(dx if dx > 0 else 0.0, dy if dy > 0 else 0.0)


class _Turned:
    """A part turned the four ways, once: every spot tried after is one of
    these shapes moved. Per turn, each pad's offset from the centre with its
    axis box, and the body box's offsets (43 000 re-placed footprints took
    10 s on the AP63203 before this; the scorer then measured every
    pad with four cosines a call, 715 000 of them on eight parts)."""

    def __init__(self, part: B.Component):
        self.part = part
        self.pads: dict[int, dict[str, tuple]] = {}      # deg: pin -> (dx, dy, hx, hy)
        self.box: dict[int, tuple] = {}                   # deg: (x0, y0, x1, y1) offsets
        for deg in (0, 90, 180, 270):
            t = _place(part, part.x, part.y, deg)
            x0, y0, x1, y1 = extent(t)
            self.pads[deg] = {k.number: (k.x - part.x, k.y - part.y, *_axis_box(k)) for k in t.pads}
            self.box[deg] = (x0 - part.x, y0 - part.y, x1 - part.x, y1 - part.y)

    def at(self, x: float, y: float, deg: int) -> B.Component:
        return _place(self.part, x, y, deg)


def _near(b: B.Board, r: Rules, chip: B.Component, groups: list, block: set[str] | None, st: "Rows",
          reach: float, bands=(), serve: dict[str, set[str]] | None = None,
          power: set[str] = frozenset(), unplaced: set[str] = frozenset(), width_of=None, pad_rule=None) -> list[Result]:
    """The circuit file's `near REF.PIN REF.PIN ...` lines: pads
    that sit together. Before the pin-by-pin pass, every part a line names is
    placed, one at a time, once one of its named pads has a placed partner.

    Parts go in the order the lines first name them, and within a line in
    the order named: the order is the designer's, written once per block,
    and no rule reorders it. A board whose loop comes out wrong gets its
    lines reordered, never the tool (a switcher reorder here
    was the tool pretending it knew more than the file). Each is put with one
    named pad against one placed partner: out from a chip pin along the pin's
    axis, the pin's gap off it (Rows.gap: standoff(), or the gap
    named); off a passive's pad, any side. The nearest clear rung
    wins, and on that rung the turn and side whose named pads all land nearest
    their partners: so C15, named on VIN and GND, stands across them. A part
    met at one chip pin alone (whatever else it is named with) walks that
    pin's axis first.

    Round an anchor on the board, a part's whole extent stays inside the
    outline; round one staged off it there is no edge. A
    line is a chain, not a clique: each named pad links to
    its nearest partner already down on that line, and every link lands
    within AT_PIN; a spot is scored by each named pad's links to every
    partner down on its lines, summed (a fast node
    wants to be small), a spot with a link past that goes to the next tier,
    then to `pcb where`'s search round the partner, and with nothing there
    the part stays where it stood and the note says so. The block's other
    parts stand nowhere yet: the pin-by-pin pass tucks them after, and so
    does a part still at the seed's spot (`unplaced`). A part a line names
    against the anchor's own pin is placed here whatever its block (the
    input cap at a buck's VIN). A part met at a chip pin lands on the pin's
    side of the body, never across it, and a two-pad part turns its named pad
    to its partners (power-buck-2: L1 across U1 from SW, its SW pad
    away from D3). A spot counts as at its partner only where easy's own
    test (easy.fit: a straight, an L or one 45, nothing in the way) fits a
    run from the part's pad to a placed partner on its net, ground being the
    pour's; with no such spot the nearest clear one is taken and the note
    says why no run fits. Nothing is wired: the router lays it.

    The work per spot: the part is turned four ways once
    (_Turned), its partners' boxes are read once, and a spot's score, its
    longest link and its body box are arithmetic on those; the claims grid is
    asked only for a spot the anchor's and the placed parts' boxes do not
    already refuse, and the gates (pin side, egress, the kept runs, easy's
    run) only for a spot the grid clears. Same spots, same order, same
    answer as the walk this replaced; the AP63203's eight parts went from
    1.6 s to a third of a second.

    After the walk, the scoot (the block at the end): each placed part tries
    a step along each axis, pushing the placed parts in its way along, and
    takes it when the gap and jog summed over every line drop and every gate
    still holds. The walk is greedy in the designer's order; the scoot is what
    reaches a hand-laid AP63203 board, C1, C3 and C4 standing 1.4 mm left of
    the walk's spots so C3.1 sits straight under L1.2."""
    import copy
    lay = 1 if chip.side == "Bottom" else 0
    order: list[str] = []
    # the lines reached through a two-pad part another line names (block_lines): their two-pad
    # parts move, a chip on them stands as a partner (hbridge: `near R4.2 C8.2`)
    read = {id(g) for g in block_lines(b, chip.ref, block, groups)}
    for g in groups:
        for ref, _pin in g:
            c = b.component(ref)
            # a line moves every part it names, whichever block holds it, when it names the
            # anchor or a part of its block (C1-C3 in POWERIN never moved,
            # though U1's lines name them)
            at_chip = any(o == chip.ref or (block is not None and o in block) for o, _p in g)
            via_two = id(g) in read and c is not None and _two_pad(c)
            if ref != chip.ref and ref not in order and c is not None and not c.locked and (block is None or ref in block or at_chip or via_two):
                order.append(ref)
    pending = set(order)
    # the block's parts the pin-by-pin pass moves after this one stand nowhere
    # yet; every other part stands where it is and is in the way: a block
    # part on none of the chip's nets is never moved by this tuck (svf:
    # Q1 and C3 landed on R10, Q3 and R9 of the tune section, standing placed)
    later = {c.ref for c, _l in _served(b, chip, block, power, serve=serve) if not c.locked} - pending
    # the map holds what lies within reach of the chip, as the pin-by-pin pass's does
    cx0, cy0, cx1, cy1 = extent(chip)
    m = reach + 12.0
    near_ = lambda e: e[2] > cx0 - m and e[0] < cx1 + m and e[3] > cy0 - m and e[1] < cy1 + m
    lb = copy.copy(b)
    lb.components = [c for c in b.components if c.ref not in pending and c.ref not in later and c.ref not in unplaced
                     and near_(extent(c))]
    left: set[str] = set()                                # tried and not placed: no partner for the rest
    from . import easy as E
    width_of = width_of or (lambda name: r.width)
    grids: dict[float, Claims] = {}

    def grid(wd):
        if wd not in grids:
            g = copy.copy(lb)
            g.components = list(lb.components) + list(placed_now)
            grids[wd] = Claims(g, Rules(width=wd, clearance=r.clearance))
            for path, _need, net, l, w2 in kept:
                for (x0, y0), (x1, y1) in zip(path, path[1:]):
                    grids[wd]._claim_seg(l, x0, y0, x1, y1, w2 / 2 + r.clearance + wd / 2, "trace", net=net)
        return grids[wd]

    # the parts `pcb fanout` escapes before the gate (cli.chain_facts' FAN, connectors aside): a run
    # to one of their pins starts from its stub, not the pin; on ch32's 0.4 mm QFN no run leaves a
    # pin clear of the next
    from .cli import fine_pitch, _seg_gap, _seg_rect_gap
    fanned = {c.ref for c in b.components if not re.match(r"(J|CN|P|X|CON|USB)\d", c.ref) and fine_pitch(c) is not None}
    kept: list = []                     # (path, half width + clearance, net, layer): runs a placed part counts on
    last_run: list = []

    def on_a_run(cand) -> str | None:
        """A pad on a run an earlier part counts on: C3 placed after L1 sat on
        L1's run to U1.2, and easy skipped it. Read as the gate reads
        it: exactly, and on the claim grid (route.Claims.blocker, a cell
        coarser), where any pad but the run's two ends walls it off, of its
        own net too (ldo: SW1 landed after R1 with SW1.3 a cell
        from R1.2's run to C4.1, and the gate refused the run)."""
        lay_ = 1 if cand.side == "Bottom" else 0
        x0, y0, x1, y1 = extent(cand)
        for path, need, net, l, w in kept:
            if l != lay_:
                continue
            xs, ys = [p_[0] for p_ in path], [p_[1] for p_ in path]
            if min(xs) - 2 > x1 or max(xs) + 2 < x0 or min(ys) - 2 > y1 or max(ys) + 2 < y0:
                continue
            if any(abs(e_[0] - q.x) <= hx and abs(e_[1] - q.y) <= hy
                   for q in cand.pads for hx, hy in (_axis_box(q),) for e_ in (path[0], path[-1])):
                continue                # the run lands on this part's own pad: its own link, not a run it stands on
            for q in cand.pads:
                if any(_seg_rect_gap(a_, b_, q) < need - 1e-4 for a_, b_ in zip(path, path[1:])):
                    return f"the {b.nets.get(net, net)} run"
            tb = copy.copy(lb)
            tb.components, tb.traces, tb.outline, tb.keepouts = [cand], [], [], []
            tcl = Claims(tb, Rules(width=w, clearance=r.clearance))
            for a_, b_ in zip(path, path[1:]):
                o = tcl.blocker(l, *a_, *b_, set(), net)
                if o is not None and "." in o:
                    return f"the {b.nets.get(net, net)} run (its claim cells meet {o})"
        return None

    static_pads: list = []              # (ref, pad) on the layer for the parts standing, read once per part

    def easy_ok(cand, links) -> tuple[bool, str]:
        """Does the near gate's run lay from EACH of the part's named pads
        (ldo R1 landed with R1.1's run fitting and R1.2's not,
        and the gate refused it)? A pad's runs are tried to its placed
        partners on its net, nearest first, as easy.fit lays them (`pcb wire
        --near --easy`'s own test: a straight, an L or one 45) on the part's
        layer, through the claims as they stand with the part in place, and
        clear of every run kept so far. (True, "") with no such partner
        (ground, or one named on another net: placement only). The runs found
        are kept in `last_run` for the part that takes this spot."""
        lay_ = 1 if cand.side == "Bottom" else 0
        last_run.clear()
        by_pin: dict[str, list] = {}
        for pn, o, op in links:
            k = next((k for k in cand.pads if k.number == pn), None)
            m = pad(o, op)
            if k is None or m is None or k.net != m.net or k.net < 0 or is_ground(b.nets.get(k.net, "")):
                continue
            if o in fanned or cand.ref in fanned:
                continue            # the gate's run lands on pcb fanout's stub, laid first
            by_pin.setdefault(pn, []).append((o, op, m, k))
        if not by_pin:
            return True, ""
        pads_ = static_pads + [(cand.ref, q) for q in cand.pads if q.side == "Both" or (q.side == "Bottom") == (lay_ == 1)]
        runs: list = []
        for pn, partners in by_pin.items():
            partners.sort(key=lambda t: _pad_gap(t[3], t[2]))
            k = partners[0][3]
            wd = width_of(b.nets.get(k.net, ""))
            first_why = None
            for o, op, m, _k in partners:
                # the run as `pcb wire --near` lays it: from the new pad to its landing, which
                # orders route.wire's two L's; the runs kept so far claimed in the grid as wire's are
                path, how = E.fit(grid(wd), pads_, k, f"{cand.ref}.{pn}", m, f"{o}.{op}", lay_, wd, r.clearance, pad_rule)
                if path is not None:
                    crossed = next((n_ for pth, need, n_, l, w2 in kept + runs if l == lay_ and n_ != k.net
                                    and any(_seg_gap((a_, b_), (c_, d_)) < (wd + w2) / 2 + r.clearance
                                            for a_, b_ in zip(path, path[1:]) for c_, d_ in zip(pth, pth[1:]))), None)
                    if crossed is None:
                        runs.append((path, wd / 2 + r.clearance, k.net, lay_, wd))
                        break
                    how = f"crosses the {b.nets.get(crossed, crossed)} run"
                first_why = first_why or f"run {cand.ref}.{pn} -> {o}.{op} would not lay ({how})"
            else:
                return False, first_why or ""
        last_run.extend(runs)
        return True, ""
    if not on_board(b, chip):
        lb.outline = []                                   # an island: no edge to keep to
    lb.traces = [t for t in b.traces if any(cx0 - m < x < cx1 + m and cy0 - m < y < cy1 + m for x, y, *_ in t.points)]
    cl = Claims(lb, r, bands)
    # the edge is a wall only round an anchor on the board: an island staged off it has
    # none (an outline grown to stage islands ran its top edge through a client board's
    # buck and pushed L1 11 mm off U3). A keepout that
    # forbids tracks or vias is a wall for copper, not for a part; one that forbids
    # footprints is checked on its own
    no_parts = []
    for k in (getattr(b, "keepouts", None) or []):
        if "footprints" in k.what and k.points:
            xs, ys = [p[0] for p in k.points], [p[1] for p in k.points]
            no_parts.append((min(xs), min(ys), max(xs), max(ys)))
    # the boxes that refuse a spot before the grid is asked: the anchor's body and each placed
    # part's, grown by the clearance as the grid grows them. A box shrunk by the clearance that
    # overlaps one by more than a cell each way holds a claimed cell centre, whatever else the
    # grid knows; a keepout polygon can take a body's cells for its own, so with keepouts on the
    # board the grid alone answers
    walls: list[tuple[float, float, float, float]] = []
    if not (getattr(b, "keepouts", None) or []):
        x0_, y0_, x1_, y1_ = extent(chip)
        walls.append((x0_ - r.clearance, y0_ - r.clearance, x1_ + r.clearance, y1_ + r.clearance))

    def blocked(x0, y0, x1, y1, own):
        """What stands in the box: an owner from the claims map, a legend
        band ("legend:J3"), a keepout, or None when it is clear. The claims
        map grows every body by the clearance, so the box is tested shrunk by
        it: courtyard to courtyard is the gap, as `pcb where` reads it.
        Unshrunk, two 0.25 mm courtyard margins and 0.2 more kept every part
        a step off the 0.5 mm pad gap it was given ("the nearer spot blocked
        by U1's body", power-buck-2)."""
        c_ = min(r.clearance, (x1 - x0) / 4, (y1 - y0) / 4)
        o = cl.box_free(lay, x0 + c_, y0 + c_, x1 - c_, y1 - c_, own | {"keepout"})
        if o is not None:
            return o
        if any(x0 < k[2] and k[0] < x1 and y0 < k[3] and k[1] < y1 for k in no_parts):
            return "a footprint keepout"
        if not _in_outline(lb, (x0, y0, x1, y1)):
            return "the board edge"
        return None

    def walled(x0, y0, x1, y1) -> bool:
        """Surely blocked by a wall: the shrunk box overlaps one by more than a cell both ways."""
        c_ = min(r.clearance, (x1 - x0) / 4, (y1 - y0) / 4)
        sx0, sy0, sx1, sy1 = x0 + c_, y0 + c_, x1 - c_, y1 - c_
        for wx0, wy0, wx1, wy1 in walls:
            if min(sx1, wx1) - max(sx0, wx0) > CELL and min(sy1, wy1) - max(sy0, wy0) > CELL:
                return True
        return False

    def pad(ref, pin):
        c = b.component(ref)
        return next((k for k in c.pads if k.number == pin), None) if c else None

    def met_links(ref):
        return [(pin, o, op) for g in groups for rf, pin in g if rf == ref
                for o, op in g if o != ref and o not in pending and o not in left
                and (o not in unplaced or o in placed_refs) and pad(o, op) is not None]

    def placed(o):
        return o not in pending and o not in left and (o not in unplaced or o in placed_refs)

    def lines_of(ref):
        """The lines a part is scored by: those naming it; a bypass cap by
        its pin's lines (rule 2 stands it on that pin's axis, and a line to
        the exposed ground pad would lay it down sideways)."""
        mine = [g for g in groups if any(rf == ref for rf, _p in g)]
        served = (serve or {}).get(ref)
        if served:
            mine = [g for g in mine if any(o == chip.ref and pin in served for o, pin in g)] or mine
        return mine

    def chain(ref, pad_at, every: bool = False) -> list[tuple[str, float, str]]:
        """A near line is a chain, not a clique: each of the
        part's named pads links to its nearest partner already down on that
        line, pad edge to pad edge, one link per line naming the pad. Its pads
        are where `pad_at(pin)` puts them; the anchor's pins are down, a part
        still to place or at the seed's spot is not. (pin, mm, partner) per
        link. On a client board's ground line `near U3.4 C15.2 C8.1 C9.1`, C9.1
        links to C8.1 beside it; four 1206 grounds cannot all sit within 3 mm
        of each other, and the clique left C9 behind. `every`: every line
        naming the part, as the note prints them, the scoring filter off."""
        mine = [g for g in groups if any(rf == ref for rf, _p in g)] if every else lines_of(ref)
        out_ = []
        for g in mine:
            down = [(f"{rf}.{pin}", q) for rf, pin in g if rf != ref and placed(rf) and (q := pad(rf, pin)) is not None]
            if not down:
                continue
            for rf, pin in g:
                k = pad_at(pin) if rf == ref else None
                if k is not None:
                    d, who = nearest_down(k, down)
                    out_.append((pin, d, who))
        return out_

    def node(ref, pad_at) -> float:
        """A spot's score: a fast node wants to
        be small, and a pad belongs where its node is smallest with it in. Each
        of the part's named pads, on each line naming it, summed over its links
        to EVERY partner already down on that line, pad edge to pad edge; the
        gate stays the nearest partner's link (chain). Only partners on the
        same line count: L1.1 on `near D3.1 L1.1` is pulled to D3.1 alone, and
        to U1.2 only by a line naming both. The served filter is chain's."""
        t = 0.0
        for g in lines_of(ref):
            down = [q for rf, pin in g if rf != ref and placed(rf) and (q := pad(rf, pin)) is not None]
            for rf, pin in g:
                k = pad_at(pin) if rf == ref else None
                if k is not None:
                    t += sum(_pad_gap(k, q) for q in down)
        return t

    def pin_side_of(cand, links) -> bool:
            """Every chip pin the part meets is on its side of the body, and every
            pin of a fine-pitch connector row (ch32's J1). A chip's
            rows and fine rows only: a two-pin connector's round pads have no side
            to leave by (thermo J3: C5 across both its pins is what the line asks)."""
            for pn, o, op in links:
                c = chip if o == chip.ref else b.component(o)
                if c is None or len(c.pads) < 3:
                    continue
                if not ((o == chip.ref and re.match(r"(U|IC|Q)\d", o)) or (o != chip.ref and st.is_row(o))):
                    continue
                areas = sorted(q.style.width * (q.style.height or q.style.width) for q in c.pads)
                med = areas[len(areas) // 2]
                q = pad(o, op)
                if q.style.width * (q.style.height or q.style.width) > 4 * med or math.hypot(q.x - c.x, q.y - c.y) < 0.5:
                    continue                    # an exposed pad under the body has no side to leave by
                ux, uy = _axis(c, q)
                k = next((k for k in cand.pads if k.number == pn), None)
                if k is not None and (k.x - c.x) * ux + (k.y - c.y) * uy <= 0:
                    return False
            return True

    def chain_at(cand, every: bool = False):
        return chain(cand.ref, lambda pin: next((k for k in cand.pads if k.number == pin), None), every)

    def gap_at(cand, links):
        """The candidate's longest link (chain): over at_pin it is refused."""
        return max((d for _p, d, _w in chain_at(cand)), default=0.0)

    out = []
    placed_now: list = []
    placed_refs: set[str] = set()                         # placed by this pass: partners now, seed spot or not
    runs_of: dict[str, list] = {}                         # ref: the runs it counts on (kept, by owner)
    at_pin_of: dict[str, float] = {}
    hypot = math.hypot
    while pending:
        # the order is the designer's: parts go in the order the lines first
        # name them, each once it has a placed partner (the
        # order is figured out once per block, not guessed; four guessed
        # orders each broke a different part of the AP63203)
        nxt = next(((ref, links) for ref in order if ref in pending and (links := met_links(ref))), None)
        if nxt is None:
            break
        ref, links = nxt
        part = b.component(ref)
        own = {ref} | {f"{ref}.{k.number}" for k in part.pads}
        two = len(part.pads) == 2
        # met at the chip on one pin alone (L1.1 on SW, whatever else it is
        # named with): that pin's axis first, the sides after. A part with a
        # `bypass CAP REF.PIN` line the same: that pin's axis first, whatever
        # else it is named with (thermo C1: named against VDD and the
        # exposed pad, it took a side rung; its bypass line already said which
        # pin it is for). A ground partner counts like any other: a near line
        # naming a ground pad is intent (a switcher's PGND, a shunt's ground
        # side), measured to the pad's edge below
        on_chip = {(pn, op) for pn, o, op in links if o == chip.ref}
        one_pin = len(on_chip) == 1 and len({pn for pn, _o, _op in links}) == 1
        primary = {op for _pn, op in on_chip if op in (serve or {}).get(ref, set())}
        # every link a starting place: the named pad against that partner, out along its sides
        starts = []
        for pin, o, op in links:
            q = pad(o, op)
            if o == chip.ref or st.is_row(o):
                # a partner with a row of pins (J1, ch32's USB-C: "J1 should be treated
                # the same way ICs are") is met as the anchor is: out along its pin's axis first, then
                # the sides, the pin's gap off it (the gap informs where tuck tucks)
                owner = chip if o == chip.ref else b.component(o)
                ax = _out(owner, q)
                g0 = st.gap(owner, q)[0]
                starts.append((pin, q, [ax], g0))
                starts.append((pin, q, [(-ax[1], ax[0]), (ax[1], -ax[0])], g0))
            else:
                starts.append((pin, q, [(1, 0), (0, 1), (-1, 0), (0, -1)], 0.25))
        first_pins = {pad(chip.ref, op).id for op in primary} if primary else (
            {pad(chip.ref, op).id for _pn, op in on_chip} if one_pin else set())
        tiers = [[s for s in starts if len(s[2]) == 1 and s[1].id in first_pins],
                 [s for s in starts if not (len(s[2]) == 1 and s[1].id in first_pins)]] if first_pins else [starts]
        # the geometry, once per part: the four turns, the partners' boxes on each line, the
        # partners a two-pad part faces
        turned = _Turned(part)
        pairs: list[tuple[str, list]] = []                # (pin, [(qx, qy, qhx, qhy)]) per line naming the pad
        for g in lines_of(ref):
            down = [(q.x, q.y, *_axis_box(q)) for rf, pin in g if rf != ref and placed(rf) and (q := pad(rf, pin)) is not None]
            if down:
                pairs += [(pin, down) for rf, pin in g if rf == ref and pin in turned.pads[0]]
        facing: list = []                                 # two-pad: (pin, the other pin, the partner's frame)
        if two:
            for pn, o, op in links:
                m_ = pad(o, op)
                other = next((k for k in turned.pads[0] if k != pn), None)
                if m_ is not None and pn in turned.pads[0] and other is not None:
                    facing.append((pn, other, _rect_of(m_)))
        npins = len({pn for pn, _o, _op in links})
        static_pads = [(c.ref, q) for c in list(lb.components) + list(placed_now) for q in c.pads
                       if q.side == "Both" or (q.side == "Bottom") == (lay == 1)]
        placed_walls = walls + ([] if (getattr(b, "keepouts", None) or []) else
                                [(e[0] - r.clearance, e[1] - r.clearance, e[2] + r.clearance, e[3] + r.clearance)
                                 for e in (extent(c) for c in placed_now)])

        def score(cx, cy, deg) -> float:
            """node() at a spot, by arithmetic: each named pad's gap to every partner down on its
            lines, summed; a two-pad part whose other pad is nearer a partner than the named one
            pays the difference and a millimetre (L1's +5V pad between D3 and its SW pad, two vias
            under C1; power-buck-2)."""
            offs = turned.pads[deg]
            t = 0.0
            for pin, down in pairs:
                dx0, dy0, hx, hy = offs[pin]
                px, py = cx + dx0, cy + dy0
                for qx, qy, qhx, qhy in down:
                    dx = abs(px - qx) - hx - qhx
                    dy = abs(py - qy) - hy - qhy
                    t += hypot(dx if dx > 0 else 0.0, dy if dy > 0 else 0.0)
            for pn, other, rect in facing:
                a_, c_ = offs[pn], offs[other]
                dn = _rect_dist(cx + a_[0], cy + a_[1], rect)
                do = _rect_dist(cx + c_[0], cy + c_[1], rect)
                if do < dn:
                    t += (dn - do) + 1.0
            return t

        def longest(cx, cy, deg) -> float:
            """gap_at by arithmetic: the longest of each named pad's nearest links."""
            offs = turned.pads[deg]
            worst = 0.0
            for pin, down in pairs:
                dx0, dy0, hx, hy = offs[pin]
                px, py = cx + dx0, cy + dy0
                best_ = 1e9
                for qx, qy, qhx, qhy in down:
                    dx = abs(px - qx) - hx - qhx
                    dy = abs(py - qy) - hy - qhy
                    d = hypot(dx if dx > 0 else 0.0, dy if dy > 0 else 0.0)
                    if d < best_:
                        best_ = d
                if best_ > worst:
                    worst = best_
            return worst

        def pin_side(cand) -> bool:
            return pin_side_of(cand, links)

        # the rungs out from different partners do not line up (beside C8,
        # C9 clears a millimetre later than lying on top of it): a millimetre
        # past the first clear rung is looked at too, and the nearest fit taken.
        # On a rung the spots are tried nearest fit first, the first clear one its best
        best = None
        # at the pin is AT_PIN, or the part's own longest pad where that is more: a 14 mm
        # inductor's 7.5 mm pad is not at its pin 3 mm off (power-buck-2)
        at_pin = max(AT_PIN, max(max(k.style.width, k.style.height or 0) for k in part.pads))
        farthest = 1e9                      # the nearest clear spot refused for standing off its pin
        far_link = ""                       # its longest link, pad to partner
        how = ""
        clear_only: list = []               # clear spots no easy run reaches: the last resort
        easy_why = ""
        why: list[str] = []                 # per tier: what blocked its nearest spot
        # the slides per start, once: against is facing, not centred, and the pad may slide
        # along its partner while the two still overlap (L1 centred on pin 5 clipped C15;
        # 0.5 mm aside it fits); whole steps, and the room's own end (thermo C3 at U4.4, the
        # row's end pin, cleared U4.3 at 0.55 mm aside and not at 0.5)
        lattice = []                        # (pin, q, ux, uy, deg, ox, oy, d0, ks) per start, side and turn
        for tier_i, tier in enumerate(tiers):
            rows_ = []
            for pin, q, dirs, g0 in tier:
                qhx, qhy = _axis_box(q)
                for ux, uy in dirs:
                    qh = qhx if uy == 0 else qhy
                    qs = qhy if uy == 0 else qhx
                    for deg in (0, 90, 180, 270):
                        ox, oy, phx, phy = turned.pads[deg][pin]
                        # a two-pad part out from a chip pin points away from the
                        # chip: served pad at the pin, the other pad outward, where
                        # its via goes (style.md rule 2); never the other pad
                        # between the pin and the pad it serves
                        if two and len(dirs) == 1:
                            o2x, o2y, _h1, _h2 = next(v for k, v in turned.pads[deg].items() if k != pin)
                            if (o2x - ox) * ux + (o2y - oy) * uy <= 0:
                                continue
                        ph = phx if uy == 0 else phy
                        ps = phy if uy == 0 else phx
                        room = max(0.0, ps + qs - 0.2)
                        n = int(room / SLIDE)
                        ks = [k * SLIDE for k in range(-n, n + 1)]
                        if room - n * SLIDE > 0.02:
                            ks += [-room, room]
                        rows_.append((pin, q, ux, uy, deg, ox, oy, qh + g0 + ph, ks))
            lattice.append(rows_)
        for tier_i, tier in enumerate(tiers):
            rows_ = lattice[tier_i]
            step = 0
            found = []
            first = None
            tier_why = None
            while (tier and step * CELL <= reach and (first is None or (step - first) * CELL <= WINDOW)
                   and len(clear_only) < EASY_MISSES):
                spots = []
                out_ = step * CELL
                for pin, q, ux, uy, deg, ox, oy, d0, ks in rows_:
                    d = d0 + out_
                    cx, cy = q.x + ux * d - ox, q.y + uy * d - oy
                    for k in ks:
                        x, y = cx - uy * k, cy + ux * k
                        # a slide costs what it moves, for every named pad it moves along its partner: C9's
                        # 0.25 mm moved C9.1 off C8.1 and C9.2 off C8.2, and counted once it lost to the far
                        # pads' 0.27 (a client board); rule 2 wants the axis
                        spots.append((score(x, y, deg) + abs(k) * npins, len(spots), x, y, deg))
                spots.sort()                    # equal fits: the one tried first (VIN before GND for C15)
                for c, i, x, y, deg in spots:
                    bx = turned.box[deg]
                    box = (x + bx[0], y + bx[1], x + bx[2], y + bx[3])
                    if step > 0 and walled(*box):
                        continue                        # the anchor's or a placed part's body, surely
                    blk = blocked(*box, own)
                    cand = None
                    if blk is None:
                        cand = turned.at(x, y, deg)
                        if not pin_side(cand):
                            blk = f"{chip.ref}'s far side"
                    if blk is None and st.inside(cand):
                        continue                        # inside a row's standoff
                    if blk is None:
                        blk = on_a_run(cand)
                    if blk is None:
                        ok, ewhy = easy_ok(cand, links)
                        if not ok:
                            clear_only.append((c, step, i, x, y, deg))
                            easy_why = easy_why or ewhy
                            if len(clear_only) >= EASY_MISSES:
                                break                   # the walk has said what it can: `pcb where`'s search next
                            continue                    # clear, but no run easy lays: the next spot
                        found.append((c, step, i, x, y, deg))
                        if first is None:
                            first = step
                        break
                    if tier_why is None and step == 0:
                        tier_why = blocker_name(blk)
                step += 1
            # the nearest spot taken by something: said when the part found
            # nothing on this tier, or had to walk out past it (thermo C1:
            # a legend band under the pin, found by experiment because
            # tuck said nothing)
            if tier_why is not None and (not found or first):
                why.append(tier_why if not found else f"{tier_why} ({first * CELL:.1f} mm walked)")
            # at the pin or not at all: a spot whose named pads all sit
            # further than AT_PIN off their partners is the next tier's to beat
            close = [f for f in found if longest(f[3], f[4], f[5]) <= at_pin]
            if found and not close:
                far, fl = min(((longest(f[3], f[4], f[5]), f) for f in found), key=lambda t: t[0])
                if far < farthest:
                    farthest = far
                    pn_, _d, w_ = max(chain_at(turned.at(fl[3], fl[4], fl[5])), key=lambda t: t[1])
                    far_link = f"{ref}.{pn_} to {w_}"
            if close:
                *_k, x, y, deg = min(close)
                best = turned.at(x, y, deg)
                break
        if best is None:
            def keep_(cand):
                nonlocal easy_why
                if not (pin_side(cand) and on_a_run(cand) is None) or st.inside(cand):
                    return False
                ok, w = easy_ok(cand, links)
                easy_why = easy_why or w
                return ok
            best, how = _near_where(lb, placed_now, r, part, links, bands, gap_at, keep_, at_pin)
        if best is None and easy_why:
            # clear spots this near, and no run easy lays from any: the part stays where it stood,
            # as one with no spot does. Put in the way anyway, C3's run (laid first, its line
            # first in the file) cut L1's SW run on power-buck-2
            blocked_by_easy = f"; no clear spot this near where the gate lays its runs: {easy_why}"
        else:
            blocked_by_easy = ""
        pending.discard(ref)
        blocked_by = ("; the nearer spot blocked by " + ", ".join(dict.fromkeys(why))) if why else ""
        if how:
            blocked_by += f"; {how}" + (f", the walk out finding nothing within {at_pin:g} mm" if how.startswith("placed by") else "")
        if best is None:
            left.add(ref)
            to = ", ".join(f"{o}.{op}" for _p, o, op in links)
            off = f"; the nearest clear spot's longest link {farthest:.1f} mm, {far_link}" if farthest < 1e9 else ""
            out.append(Result(ref, False, None, [], f"near: no clear spot with every link within {at_pin:g} mm ({to}){off}{blocked_by}{blocked_by_easy}; "
                                                     f"left where it stood for `pcb where {ref} --near {links[0][1]}.{links[0][2]}`"))
            continue
        b.components[b.components.index(part)] = best
        cl.add_part(best)
        if easy_ok(best, links)[0]:
            kept.extend(last_run)
            runs_of[ref] = list(last_run)
            for path, _need, net, l, w2 in last_run:
                for wd_, g in grids.items():
                    for (x0, y0), (x1, y1) in zip(path, path[1:]):
                        g._claim_seg(l, x0, y0, x1, y1, w2 / 2 + r.clearance + wd_ / 2, "trace", net=net)
        for g in grids.values():
            g.add_part(best)
        placed_now.append(best)
        placed_refs.add(ref)
        at_pin_of[ref] = at_pin
        said = ", ".join(dict.fromkeys(f"{ref}.{pn} {d:.2f} mm to {w}" for pn, d, w in chain_at(best, every=True)))     # each pad's link and to whom, once
        tot = node(ref, lambda pin: next((k for k in best.pads if k.number == pin), None))
        said += f"; {tot:.2f} mm summed to every partner down"                                       # the spot's score
        if easy_why:
            said += f"; a nearer clear spot refused: {easy_why}"                                 # the gate would not lay its run
        out.append(Result(ref, True, (best.x, best.y, math.degrees(best.angle) % 360), [], f"near: {said}{blocked_by}"))
    # ---- the scoot. The walk is greedy in the designer's order, and a part down early
    # can wall a later one off its best spot: a hand-laid AP63203 board stands C1, C3 and C4 1.4 mm
    # left of where the walk leaves them, C3.1 straight under L1.2 and C3.2 1.4 mm off U1.4 instead
    # of 2.3, and the node summed over every line is smaller there (6.2 mm against 6.7); the walk
    # cannot get there because C1, down first on pin 3's axis, is in C3's way. So after the walk
    # each placed part tries a step along each axis, pushing the placed parts in its way along with
    # it, and takes the step when the links' gap and jog (`total`) drop by a quarter millimetre, no link
    # loosens, and every gate still holds
    # for every part moved: clear, inside the outline, the pin's side, egress, the kept runs, easy's
    # run, every link within AT_PIN. The anchor, a standing part and a held part never move, and a
    # step that would push one is not taken. Rounds until nothing moves.
    def jog(k: B.Pad, q: B.Pad) -> float:
        """The sideways step a run between two pads must make: how far the pads' centres stand off
        one line, past the wider pad's half width (a pin anywhere over a 1206's pad runs straight
        into it); 0 when a straight run joins them. The scoot's measure is the gap plus this: a box
        gap alone has no sense of a row, and on a client board it lifted C9 1.5 mm out of its row
        with C8 for a shorter link to U3.4; the rows stay aligned."""
        khx, khy = _axis_box(k)
        qhx, qhy = _axis_box(q)
        jx = abs(k.x - q.x) - max(khx, qhx)
        jy = abs(k.y - q.y) - max(khy, qhy)
        return min(jx if jx > 0 else 0.0, jy if jy > 0 else 0.0)

    def links_now(poses: dict) -> dict:
        """Every chain link as it stands, with `poses` standing in for the parts they name: (line,
        pad) -> (gap, jog) to the pad's nearest partner down on that line (a line is
        a chain). A served cap counts on its pin's lines only, as node() counts it."""
        out_: dict = {}
        for gi, g in enumerate(groups):
            down = []
            for rf, pin in g:
                if rf == chip.ref or placed(rf):
                    c = poses.get(rf) or b.component(rf)
                    k = next((k for k in c.pads if k.number == pin), None) if c is not None else None
                    if k is not None and (rf == chip.ref or rf not in placed_refs or g in lines_of(rf)):
                        down.append((f"{rf}.{pin}", k))
            for i, (n_, k) in enumerate(down):
                best_ = None
                for j, (_m, q) in enumerate(down):
                    if j != i:
                        d = _pad_gap(k, q)
                        if best_ is None or d < best_[0]:
                            best_ = (d, q)
                if best_ is not None:
                    out_[(gi, n_)] = (best_[0], jog(k, best_[1]))
        return out_

    def total(poses: dict) -> float:
        """The scoot's measure: every chain link's gap and jog, summed. The links alone, not every
        partner on the line: summed to every partner, the measure dropped L1 1.3 mm off the switch
        node on power-buck-2 for a shorter output side, and lifted a client board's C9 out of its row
        with C8 for a shorter reach to far U3.4."""
        return sum(g_ + j_ for g_, j_ in links_now(poses).values())

    def loosens(before_links: dict, poses: dict) -> str:
        """The first link a step makes longer by more than 0.1 mm, or "": a scoot tightens, it never
        loosens (a step may still trade a jog for a gap, within that)."""
        after = links_now(poses)
        for key, (g_, _j) in after.items():
            was_ = before_links.get(key)
            if was_ is not None and g_ > was_[0] + 0.1:
                return f"{key[1]}'s link {was_[0]:.2f} -> {g_:.2f} mm"
        return ""

    def pushed(ref: str, dx: float, dy: float, riders: tuple = ()) -> dict | None:
        """The parts that step with `ref`: `riders`, and those among the placed whose box a moved
        box overlaps (courtyards may touch, as the grid lets them), on out; None when it meets the
        anchor, a standing part or a held one. ref -> the part moved."""
        poses: dict = {}
        queue = [ref, *riders]
        while queue:
            r_ = queue.pop()
            if r_ in poses:
                continue
            c = b.component(r_)
            poses[r_] = _place(c, c.x + dx, c.y + dy, math.degrees(c.angle))
            x0, y0, x1, y1 = extent(poses[r_])
            for o in list(lb.components) + [b.component(p_) for p_ in placed_refs if p_ not in poses]:
                if o.ref in poses:
                    continue
                e = extent(o)
                if x0 < e[2] - 1e-6 and e[0] + 1e-6 < x1 and y0 < e[3] - 1e-6 and e[1] + 1e-6 < y1:
                    if o.ref not in placed_refs or o.locked:
                        return None
                    queue.append(o.ref)
        return poses

    def stacked(ref: str, dx: float, dy: float) -> list[str]:
        """The placed parts standing against `ref` across the step, nearest first, three at most: a
        column's neighbours for a step along the row, a row's for a step along the column. Each may
        ride along (C4 under C3 goes left with it, or C3 leaves C4's pads out of line and the step
        never pays); the subsets are weighed and the best taken."""
        c = b.component(ref)
        ox0, oy0, ox1, oy1 = extent(c)
        ride = r.clearance + 2 * CELL
        found = []
        for p_ in placed_refs:
            if p_ == ref:
                continue
            e = extent(b.component(p_))
            if dx != 0 and ox0 < e[2] - 1e-6 and e[0] + 1e-6 < ox1:
                d = max(e[1] - oy1, oy0 - e[3])
            elif dy != 0 and oy0 < e[3] - 1e-6 and e[1] + 1e-6 < oy1:
                d = max(e[0] - ox1, ox0 - e[2])
            else:
                continue
            if d < ride:
                found.append((d, p_))
        return [p_ for _d, p_ in sorted(found)[:3]]

    def still_good(poses: dict) -> bool:
        """Every gate, for every part moved, the moved parts standing where the step puts them: they
        stand on the board for the checks (a partner's pad is read from the board, and a run to a
        moved partner's old pad refused C3 for standing on it), and come off again when refused."""
        nonlocal static_pads
        was = {r_: b.component(r_) for r_ in poses}
        for r_, cand in poses.items():
            b.components[b.components.index(was[r_])] = cand
        ok = _still_good(poses, was)
        if not ok:
            for r_, cand in poses.items():
                b.components[b.components.index(cand)] = was[r_]
        return ok

    def _still_good(poses: dict, was: dict) -> bool:
        nonlocal static_pads
        names = set(poses) | {f"{r_}.{k.number}" for r_ in poses for k in b.component(r_).pads}
        for r_, cand in poses.items():
            x0, y0, x1, y1 = extent(cand)
            c_ = min(r.clearance, (x1 - x0) / 4, (y1 - y0) / 4)
            o_ = cl.box_free(lay, x0 + c_, y0 + c_, x1 - c_, y1 - c_, names | {"keepout"})
            if o_ is not None:
                _why[0] = f"{r_} on {o_}"; return False
            if any(x0 < k[2] and k[0] < x1 and y0 < k[3] and k[1] < y1 for k in no_parts) or not _in_outline(lb, (x0, y0, x1, y1)):
                _why[0] = f"{r_} off the board or in a keepout"; return False
            links_ = met_links(r_)
            if not pin_side_of(cand, links_):
                _why[0] = f"{r_} across the body"; return False
            if (ins := st.inside(cand)):
                _why[0] = ins; return False
            # the gap off a row's pins is the walk's rule (the pin's gap, Rows.gap), not the
            # grid's clearance: a step never brings a part nearer a row than the walk left it, or
            # than the gap (R1 slid 0.3 mm in under J1.9's 0.5, the usb-row test)
            for row in st.rows(cand):
                if row.ref == r_:
                    continue
                now_, q_ = min(((_pad_gap(k, q), q) for k in cand.pads for q in row.pads), key=lambda t: t[0], default=(9e9, None))
                then_ = min((_pad_gap(k, q) for k in was[r_].pads for q in row.pads), default=9e9)
                if q_ is not None and now_ < min(then_, st.gap(row, q_)[0]) - 1e-6:
                    _why[0] = f"{r_} {U.mil(now_)} off {row.ref}'s pins, nearer than the walk's {U.mil(then_)}"; return False
            if gap_at(cand, links_) > at_pin_of.get(r_, AT_PIN):
                _why[0] = f"{r_}'s link past {at_pin_of.get(r_, AT_PIN):g} mm"; return False
        # the runs: the others' kept, less any that landed on a moved part's old pad (R1's run to
        # C4.1 is C4's own link, and stood in C4's way when C4 stepped), then each moved part's laid
        # afresh among them, then those owners' laid afresh to the moved pads
        old_pts = {(round(k.x, 3), round(k.y, 3)) for c in was.values() for k in c.pads}
        relay = [r2 for r2, es in runs_of.items() if r2 not in poses
                 and any((round(pt[0], 3), round(pt[1], 3)) in old_pts for path, *_r in es for pt in (path[0], path[-1]))]
        kept[:] = [e for r2, es in runs_of.items() if r2 not in poses and r2 not in relay for e in es]
        fresh_runs: dict = {}
        standing = [(c.ref, q) for c in list(lb.components) + [b.component(p_) for p_ in placed_refs if p_ not in poses]
                    for q in c.pads if q.side == "Both" or (q.side == "Bottom") == (lay == 1)]
        done_ = []
        ok = True
        for r_ in [c.ref for c in placed_now if c.ref in poses] + [c.ref for c in placed_now if c.ref in relay]:
            cand = poses.get(r_) or b.component(r_)
            static_pads = standing + [(d.ref, q) for d in done_ for q in d.pads if q.side == "Both" or (q.side == "Bottom") == (lay == 1)]
            run_ = on_a_run(cand) if r_ in poses else None
            if run_ is not None:
                _why[0] = f"{r_} on {run_}"; ok = False; break
            ok_, why_ = easy_ok(cand, met_links(r_))
            if not ok_:
                _why[0] = f"{r_}: {why_}"; ok = False; break
            fresh_runs[r_] = list(last_run)
            kept.extend(last_run)
            done_.append(cand)
        if ok:
            runs_of.update(fresh_runs)
        kept[:] = [e for es in runs_of.values() for e in es]
        return ok

    by_ref = {x.ref: x for x in out}
    _why = [""]
    steps_ = (0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 2.5, 3.0)
    scooted = 0
    for _round in range(4):
        moved_any = False
        for ref in [c.ref for c in placed_now]:
            if b.component(ref) is None:
                continue
            before = total({})
            before_links = links_now({})
            tries = []
            from itertools import combinations
            for s_ in steps_:
                for dx, dy in ((s_, 0.0), (-s_, 0.0), (0.0, s_), (0.0, -s_)):
                    near_by = stacked(ref, dx, dy)
                    seen_: set = set()
                    for n_ in range(len(near_by) + 1):
                        for riders in combinations(near_by, n_):
                            poses = pushed(ref, dx, dy, riders)
                            if poses is None or frozenset(poses) in seen_:
                                continue
                            seen_.add(frozenset(poses))
                            gain = before - total(poses)
                            if _DEBUG and gain > 0:
                                print(f"    scoot? {ref} {dx:+.2f},{dy:+.2f} with {sorted(set(poses) - {ref})}: gain {gain:.2f}")
                            if gain > 0.25:
                                loose = loosens(before_links, poses)
                                if loose:
                                    if _DEBUG:
                                        print(f"    scoot {ref} {dx:+.2f},{dy:+.2f}: loosens {loose}")
                                    continue
                                tries.append((-round(gain, 1), -len(poses), s_, dx, dy, poses))
            # the most gained; on a tie the larger group, so a row stays a row (C9 beside C8)
            tries.sort(key=lambda t: t[:3])
            for _g, _n, _s, dx, dy, poses in tries[:3]:
                if not still_good(poses):
                    if _DEBUG:
                        print(f"    scoot {ref} {dx:+.2f},{dy:+.2f}: refused, {_why[0]}")
                    continue
                # taken: the parts move, the maps follow
                for r_, cand in poses.items():
                    placed_now[[c.ref for c in placed_now].index(r_)] = cand
                    x = by_ref[r_]
                    x.where = (cand.x, cand.y, math.degrees(cand.angle) % 360)
                    with_ = ", ".join(sorted(set(poses) - {r_}))
                    x.note += (f"; scooted {dx:+.1f},{dy:+.1f} mm" + (f" with {with_}" if with_ else "")
                               + f": the links' gap and jog {before:.2f} -> {total({}):.2f} mm")
                g_ = copy.copy(lb)
                g_.components = list(lb.components) + list(placed_now)
                cl = Claims(g_, r, bands)
                grids.clear()
                scooted += 1
                moved_any = True
                break
        if not moved_any:
            break
    for ref in order:
        if ref in pending:
            out.append(Result(ref, False, None, [], "near: no partner of its pads was ever placed"))
    return out


def tuck(b: B.Board, r: Rules, chip_ref: str, reach: float = 8.0, lie: str = "out",
         block: set[str] | None = None, power: set[str] = frozenset(), gap: float | None = None, skip: set[str] = frozenset(),
         budget: float = 20.0, say=lambda s: print(s, flush=True), bands=(),
         serve: dict[str, set[str]] | None = None, near: list | None = None,
         unplaced: set[str] = frozenset(), width_of=None, pad_rule=None, seed_at: dict | None = None) -> list[Result]:
    """`budget` seconds bound the second pass: a part reached after it keeps
    what the first pass gave it, parked if that was nothing, and says so.
    `gap` (mm) is a gap named for the anchor (REF:MIL, a `tuck REF MIL`
    line, --gap); None, each pin's own: standoff() of its row, 100
    mil off a fine-pitch row and 60 off any other (Rows). A
    satellite starts at its pin's gap and never lands inside any row's
    standoff; each placed part's note says its gap and why.
    `say` gets a line per part the second pass takes up. `near` is the
    circuit file's near lines, each a list of (ref, pin): those parts are
    placed first (`_near`) and the pin-by-pin pass leaves them be."""
    chip = b.component(chip_ref)
    if chip is None:
        raise SystemExit(f"no component {chip_ref!r}")
    lay = 1 if chip.side == "Bottom" else 0
    say_bands(bands, say)
    before = {c.ref: c for c in b.components}                # the poses as they were, for _no_landing
    # the rows a landing stands off: the anchor's, and any part with a row of pins a near line names
    # with the satellite, connectors included (ch32's USB-C)
    st = Rows(b, chip, gap, near)
    first = _near(b, r, chip, near, block, st, reach, bands, serve, power, unplaced, width_of, pad_rule) if near else []
    skip = set(skip) | {x.ref for x in first}
    elsewhere: list = []
    todo = _served(b, chip, block, power, skip, serve, elsewhere)
    # a locked part (KiCad's lock) is a hand placement: named, never moved, never parked
    locked = [part.ref for part, _ in todo if part.locked]
    todo = [(part, links) for part, links in todo if not part.locked]
    # already tucked: a part with a straight trace from one of its pads to the chip's
    # pad is done; running tuck again must leave it alone (in-place edits)
    def done(part, links):
        for p, q in links:
            for t in b.traces:
                if len(t.points) == 2:
                    (ax, ay, *_), (bx, by, *_) = t.points
                    ends = {(round(ax, 3), round(ay, 3)), (round(bx, 3), round(by, 3))}
                    if {(round(p.x, 3), round(p.y, 3)), (round(q.x, 3), round(q.y, 3))} == ends:
                        return q
        return None
    results = [Result(part.ref, False, None, [], f"already on {chip.ref}.{done(part, links).number}, wired; left") for part, links in todo if done(part, links)]
    todo = [(part, links) for part, links in todo if not done(part, links)]
    results = []
    # not parked: it stands where it is until its own part is placed
    away = [Result(part.ref, False, None, [],
                      f"serves {', '.join(served[:2])}, not {chip.ref}: it meets {chip.ref} only on a power net; "
                      f"left for `pcb where {part.ref} --near {served[0]}` or a tuck around {served[0].split('.')[0]}" if served else
                      f"meets {chip.ref} only on a rail, a part of {len(part.pads)} pads: not {chip.ref}'s satellite; "
                      f"left for `pcb put` or a tuck around {part.ref}")
               for part, served in elsewhere if not part.locked]
    # small parts first: they tuck closest, big ones go further out
    def area(c):
        x0, y0, x1, y1 = extent(c)
        return (x1 - x0) * (y1 - y0)
    todo.sort(key=lambda t: area(t[0]))
    pending = {part.ref for part, _ in todo}            # not placed yet: they claim nothing until they are
    # the map is built from what lies within reach of the chip: a 490 mm board's far
    # end can block nothing here, and building it 50 times a tuck cost minutes
    cx0, cy0, cx1, cy1 = extent(chip)
    m = reach + 12.0
    near = lambda c: (lambda e: e[2] > cx0 - m and e[0] < cx1 + m and e[3] > cy0 - m and e[1] < cy1 + m)(extent(c))
    island = not on_board(b, chip)
    def local(skip):
        import copy
        lb = copy.copy(b)
        lb.components = [c for c in b.components if c.ref not in skip and c.ref not in unplaced and near(c)]
        lb.traces = [t for t in b.traces if any(cx0 - m < x < cx1 + m and cy0 - m < y < cy1 + m for x, y, *_ in t.points)]
        if island:
            lb.outline = []                                # an island off the board: no edge to keep to
        return Claims(lb, r, bands)
    cl = local(pending)                                    # the board less the parts still to place; each one joins it as it lands

    def rungs(halves, g):
        """The centre distances a pass walks out from a pin: its gap `g` off it
        and CELL a step out to `reach`."""
        out, i = [], 0
        while halves + g + i * CELL <= reach + 1e-9:
            out.append(halves + g + i * CELL); i += 1
        return out
    for part, links in todo:
        found = None
        tried = []
        clear: list = []                         # first clear spot, for "place, don't route"
        pair = {id(l[0]) for l in links}
        if len(pair) == 2 and len(links) == 2 and links[0][1] is not links[1][1]:
            # across two chip pins: pointing out from the first, served pad on
            # its line; the second pin's wire may take one bend
            (p1, q1), (p2, q2) = links
            ux, uy = _out(chip, q1)
            outdeg = math.degrees(math.atan2(uy, ux))
            for d in rungs(_half(q1, ux, uy) + _half(p1, ux, uy), max(st.gap(chip, q1)[0], st.gap(chip, q2)[0])):
                if found:
                    break
                for deg in ((outdeg, outdeg + 180) if lie == "out" else (outdeg + 90, outdeg - 90)):
                    cand = _place(part, *_centre_for(part, p1, q1, ux, uy, d, deg), deg)
                    if st.inside(cand):
                        continue
                    w1, why = _fits(cl, chip, part, cand, p1, q1, lay, r, clear)
                    if not w1:
                        tried.append(why); continue
                    cp2 = next(k for k in cand.pads if k.number == p2.number)
                    path, how = wire(cl, q2, cp2, (f"{chip.ref}.{q2.number}", f"{part.ref}.{cp2.number}"), lay)
                    if path is None or how not in ("straight", "one bend") or not _own_pads_clear(cand, cp2, path, r):
                        tried.append(how if path is None else f"{part.ref}'s other pad"); continue
                    found = (cand, [w1, (q2.net, chip.id, q2.id, part.id, cp2.id, lay, r.width, path)]); break
        else:
            for p, q in links:
                if found:
                    break
                ux, uy = _out(chip, q)
                outdeg = math.degrees(math.atan2(uy, ux))
                # part orientation: along the row (perpendicular to the wire) or pointing out
                degs = (outdeg + 90, outdeg - 90) if lie == "along" else (outdeg, outdeg + 180)
                for d in rungs(_half(q, ux, uy) + _half(p, ux, uy), st.gap(chip, q)[0]):
                    if found:
                        break
                    for deg in degs:
                        cand = _place(part, *_centre_for(part, p, q, ux, uy, d, deg), deg)
                        if st.inside(cand):
                            continue
                        w, why = _fits(cl, chip, part, cand, p, q, lay, r, clear)
                        if w:
                            found = (cand, [w]); break
                        tried.append(why)
        if found is None and clear:
            # place, don't route. The spot is clear; the wire is not.
            found = (clear[0], [])
            blockers = sorted({blocker_name(t) for t in tried if t and not t.startswith("straight")})[:3]
            note = f"placed on {chip.ref}.{links[0][1].number}, not wired" + (f" (wire blocked by {', '.join(blockers)})" if blockers else "")
        elif found is None:
            blockers = sorted({blocker_name(t) for t in tried if t and not t.startswith("straight")})[:4]
            results.append(Result(part.ref, False, None, [], f"no spot on {chip.ref}.{'/'.join(sorted({q.number for _, q in links}))} within {reach} mm"
                                  + (f" (in the way: {', '.join(blockers)})" if blockers else "")))
            continue
        else:
            note = f"on {chip.ref}.{'/'.join(next(k.number for k in chip.pads if k.id == w[2]) for w in found[1])}"
        cand, ws = found
        pending.discard(part.ref)
        i = b.components.index(part)
        b.components[i] = cand
        for w in ws:
            b.traces.append(B.Trace(w[0], [(x, y, w[5], w[6], -1) for x, y in w[7]]))
        cl.add_part(cand, ws)
        results.append(Result(part.ref, True, (cand.x, cand.y, math.degrees(cand.angle) % 360), ws, note))
    # second pass: every part the straight pass left unwired or without
    # a spot tries again off its pin's line, wired with a dogleg; boxed in,
    # the tucked parts on its side of the chip lift, it goes first, and they
    # come back off their lines too, or nothing moves (see _dogleg)
    links_of = {part.ref: links for part, links in todo}
    pin_of = lambda y: next(q for _, q in links_of[y.ref] if q.net == y.wires[0][0])

    def claims(skip):
        cl = local(skip)
        return cl

    def mates():
        return [(c, k, pin_of(y).id) for y in results if y.wires and y.ref in links_of for c in [b.component(y.ref)]
                for k in c.pads if k.net == y.wires[0][0]]

    def put(x, got):
        cand, w, how = got
        part = b.component(x.ref)
        b.components[b.components.index(part)] = cand
        b.traces.append(B.Trace(w[0], [(px, py, w[5], w[6], -1) for px, py in w[7]]))
        q = next(k for _, k in links_of[x.ref] if k.net == w[0])
        x.moved, x.where, x.wires = True, (cand.x, cand.y, math.degrees(cand.angle) % 360), [w]
        x.note = f"on {chip.ref}.{q.number}" + ("" if how == "straight" and w[1] == chip.id else f", off its line ({how})")

    def try_(x, skip, side=2.0):
        # the part claims nothing where it stands: its old spot's pads and box
        # are its own, and they let a lifted R4 land on R5 (MCP23017)
        return _dogleg(claims(skip | {x.ref}), chip, b.component(x.ref), links_of[x.ref], lay, r, reach, lie, st, mates(),
                       side=side, deadline=t0 + budget)

    again = [x for x in results if not x.wires and x.ref in links_of]
    left = {x.ref for x in again}
    lifted: set[str] = set()                  # a part lifts once: lifting it again repeats a search that failed
    t0 = time.monotonic()
    if again:
        say(f"  second pass: {len(again)} part(s) off their lines: {' '.join(x.ref for x in again)}")

    def _settle(x):
        left.discard(x.ref)
        part = b.component(x.ref)
        if x.moved and claims(left).box_free(lay, *extent(part), {part.ref} | {f"{part.ref}.{k.number}" for k in part.pads}) is not None:
            x.moved = False                           # its first-pass spot went to another part: parked below
            x.note = f"no spot on {chip.ref}.{links_of[x.ref][0][1].number}"

    for x in again:
        if time.monotonic() - t0 > budget:
            x.note += f"; second pass out of time ({budget:g} s)"
            say(f"    {x.ref}: second pass out of time ({budget:g} s), left as the first pass had it")
            _settle(x)
            continue
        t1 = time.monotonic()
        got = try_(x, left)
        if got is not None:
            left.discard(x.ref); put(x, got)
            say(f"    {x.ref}: {x.note} ({time.monotonic() - t1:.1f} s)")
            continue
        axis = _out(chip, links_of[x.ref][0][1])
        lift = [y for y in results if y.wires and y.ref in links_of and y.ref not in lifted and _out(chip, pin_of(y)) == axis]
        lifted |= {y.ref for y in lift}
        if lift:
            say(f"    {x.ref}: no spot; lifting {' '.join(y.ref for y in lift)} and trying first")
            saved = (list(b.components), list(b.traces), {y.ref: (y.moved, y.where, y.wires, y.note) for y in results})
            b.traces = [t for t in b.traces if not any(t.points and [(p[0], p[1]) for p in t.points] == list(y.wires[0][7]) for y in lift)]
            for y in lift:
                y.wires = []
            ok = (got := try_(x, left | {y.ref for y in lift})) is not None
            if ok:
                put(x, got)
                rest = {y.ref for y in lift}
                for y in lift:
                    rest.discard(y.ref)
                    g = try_(y, (left - {x.ref}) | rest)
                    if g is None:
                        say(f"      {y.ref}: no spot coming back; nothing moves")
                        ok = False; break
                    put(y, g)
                    say(f"      {y.ref}: back {y.note}")
            if ok:
                left.discard(x.ref)
                say(f"    {x.ref}: {x.note}; lifted parts back ({time.monotonic() - t1:.1f} s)")
                continue
            b.components, b.traces = saved[0], saved[1]
            for y in results:
                y.moved, y.where, y.wires, y.note = saved[2][y.ref]
        # last: twice as far off its line, the rest staying put (R6 on the
        # MCP23017's pin 17, between R5 and R3 with J2 3 mm out)
        if time.monotonic() - t0 <= budget and (got := try_(x, left, side=4.0)) is not None:
            left.discard(x.ref); put(x, got)
            say(f"    {x.ref}: {x.note}, up to 4 mm aside ({time.monotonic() - t1:.1f} s)")
            continue
        late = time.monotonic() - t0 > budget
        if late:
            x.note += f"; second pass out of time ({budget:g} s)"
        say(f"    {x.ref}: {'out of time' if late else 'no dogleg'} ({time.monotonic() - t1:.1f} s)")
        _settle(x)
    # parts with no spot are parked in a column beside the block, not left where seed put them.
    # The column walks round the block, right side first, and a rung is taken only where the part
    # overlaps nothing on the board: a 220 uF parked onto a header's outline (Micro J C14)
    placed = [chip] + [b.component(x.ref) for x in results if x.moved]
    bx0, by0 = min(extent(c)[0] for c in placed), min(extent(c)[1] for c in placed)
    bx1, by1 = max(extent(c)[2] for c in placed), max(extent(c)[3] for c in placed)
    for x in results:
        if x.moved:
            continue
        part = b.component(x.ref)
        px0, py0, px1, py1 = extent(part)
        w, h = px1 - px0, py1 - py0
        cand = _park(b, part, w, h, (bx0, by0, bx1, by1), clear=1.0)
        i = b.components.index(part)
        b.components[i] = cand
        x.moved = True; x.where = (cand.x, cand.y, 0.0); x.note += "; parked beside the block"
        placed.append(cand)
        bx1 = max(bx1, extent(cand)[2])
    results += [Result(ref, False, None, [], "locked; left") for ref in locked]
    for x in first + results:
        if x.moved and "parked" not in x.note and (said := st.note(b.component(x.ref))):
            x.note += f"; {said}"
    moved = {x.ref for x in first + results if x.moved}
    return _no_landing(b, before, first + results + away, set(unplaced) - moved, seed_at)


def _no_landing(b: B.Board, before: dict, results: list[Result], unplaced: set[str] = frozenset(),
                seed_at: dict | None = None) -> list[Result]:
    """The last word, on the parts where this tuck leaves them: a part it
    moved that ends on another part's extent (courtyard, silk, pads), which it
    was not on before, goes back where it stood and its note says on what.
    Each pass checks its own spots, and still sensor-mcu's R4 ended on U2 and
    power-buck's J1 on Q1. A part this tuck tried and left where it
    stood, whose old spot a placed part now holds, goes back to its seed spot
    instead (not placed yet): at 180 on power-buck-2, C2 was refused for C3's
    old spot, C3 itself placed nowhere."""
    from .route import extent
    def hit(a, c):
        A, C = extent(a), extent(c)
        return A[0] < C[2] - 0.05 and C[0] < A[2] - 0.05 and A[1] < C[3] - 0.05 and C[1] < A[3] - 0.05
    tried = {x.ref: x for x in results if not x.moved and x.ref in before and x.ref in (seed_at or {})
             and not x.note.startswith("locked")}
    for x in results:
        if not x.moved or x.ref not in before:
            continue
        part = b.component(x.ref)
        for o in list(b.components):
            if o.ref in tried and hit(part, o):
                s_ = seed_at[o.ref]
                b.components[b.components.index(o)] = _place(o, s_.x, s_.y, math.degrees(s_.angle))
                y_ = tried.pop(o.ref)               # written back as a move, so the file has it too
                y_.moved, y_.where = True, (s_.x, s_.y, math.degrees(s_.angle) % 360)
                y_.note += f"; back at its seed spot, its old one now {x.ref}'s"
    for x in results:
        if not x.moved or x.ref not in before:
            continue
        part = b.component(x.ref)
        on = sorted(o.ref for o in b.components if o.ref != x.ref and o.ref not in unplaced and hit(part, o)
                    and not hit(before[x.ref], before.get(o.ref, o)))
        if on:
            b.components[b.components.index(part)] = before[x.ref]
            b.traces = [t for t in b.traces if not any(t.points and [(p[0], p[1]) for p in t.points] == list(w[7]) for w in x.wires)]
            x.moved, x.where, x.wires = False, None, []
            x.note += f"; refused: it landed on {', '.join(on)}'s courtyard; left where it stood for `pcb where {x.ref}`"
    return results
