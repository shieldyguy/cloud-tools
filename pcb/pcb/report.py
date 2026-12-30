# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The placement report: a placed board against the style rules (pcb/docs/style.md).

One line per part per rule it misses, with the measurement and the move
that clears it; nothing for a part that passes. A count per rule and one
total close the report, lower is better, so two placements of one board
compare; it fails nothing. Loops run in reference and pad order, so a
board reads the same each time and two reads compare line for line.

Rule 3 (series parts) is no rule and is not measured.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import board as B
from . import units as U
from .near import _cross, _pad_outline, _poly_item, gap as _gap
from .route import extent
from .tuck import standoff as row_standoff
from .units import MIL
from .tuck import _axis, _half, _place, is_ground

RULES = {1: "egress", 2: "bypass", 4: "connector", 5: "MCU pins", 6: "side", 7: "loop", 8: "near"}
LOOP_MM = 8.0       # a switcher's hot loop, widest pad edge to pad edge: an XL1509, its SMA diode and an 8 mm inductor fit inside
AT_IC = 3.0         # mm, the input cap's nearest pad to the chip's input pin, edge to edge
REACH = 3.0         # mm out from a chip's pad tips where a satellite can block a pin's lane
TIGHT = 0.5         # mm, pad edge to pad edge, where a bypass cap is put when nothing asks for more
SKEW = 20.0         # degrees a bypass cap may lean off its pin's axis
SIDE = {(1, 0): "east", (-1, 0): "west", (0, 1): "north", (0, -1): "south"}
PORT = re.compile(r"^(P[A-K]\d{1,2}|GPIO\d+|IO\d+)\b", re.I)
CHIP = re.compile(r"^(U|IC)\d")
CONN = re.compile(r"^(J|CN|P|H|X|CON|USB)\d")


@dataclass
class Finding:
    rule: int
    ref: str
    what: str                   # the measurement, in words
    do: str                     # the move that clears it, in the verbs' words
    data: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"rule": self.rule, "name": RULES[self.rule], "ref": self.ref, "what": self.what, "do": self.do, **self.data}


def natural(ref: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", ref)]


def _pad_key(p: B.Pad):
    return natural(p.number)


def padgap(p: B.Pad, q: B.Pad) -> float:
    """Copper edge to copper edge, mm."""
    return _gap(_poly_item("pad", "", "", (0,), _pad_outline(p)), _poly_item("pad", "", "", (0,), _pad_outline(q)))


def _unit(dx: float, dy: float) -> tuple[float, float]:
    d = math.hypot(dx, dy)
    return (dx / d, dy / d) if d > 1e-9 else (0.0, 0.0)


def _angle(u, v) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1]))))


def _turned(c: B.Component, deg: float) -> B.Component:
    """The part turned to `deg` (absolute, as put's rot) about its own origin."""
    return _place(c, c.x, c.y, deg)


def _deg(c: B.Component) -> float:
    return round(math.degrees(c.angle)) % 360


class Board:
    """What the rules read, worked out once."""

    def __init__(self, path: Path, b: B.Board | None = None, given: dict | None = None):
        """`given` (tests): rules, fns, width, clear, power, blocks in place of the files'."""
        from . import kicad
        from .cli import _bypass_rules, circuit_file
        self.path = path
        if given is not None:
            self.b = b
            self.rules, self.fns = given.get("rules", []), given.get("fns", {})
            self.width, self.clear = given.get("width", 0.2), given.get("clear", 0.15)
        else:
            self.b = b or kicad.load(path)
            self.fns = kicad.pad_functions(path) if path.suffix == ".kicad_pcb" else {}
            self.rules, fns2, _said = _bypass_rules(path)
            self.fns = self.fns or fns2
            r = kicad.rules(path)
            self.width, self.clear = r.width, r.clearance
        power, blocks = set((given or {}).get("power", ())), list((given or {}).get("blocks", ()))
        circ = circuit_file(path) if given is None else None
        if circ:
            try:
                from sch.circuit import parse
                st = parse(circ)
                power, blocks = set(st.power), list(st.blocks)
            except Exception:
                pass
        self.power = power
        self.block_of = {ref: name for name, refs in blocks for ref in refs}
        self.standoff = {r_.refs[0][0]: r_.mil * 0.0254 for r_ in self.rules if getattr(r_, "verb", "") == "tuck" and r_.mil}
        # where no `tuck REF MIL` line names one, the pin's row's standoff (tuck.standoff)
        self.parts = sorted(self.b.components, key=lambda c: natural(c.ref))
        from .cli import _overlap_pairs, _unplaced
        self.overlaps = _overlap_pairs(self.b)         # put holds no pair that overlapped before against a move
        self.fresh = _unplaced(path, self.b) if given is None else set(given.get("fresh", ()))
        self._ctx = None
        self._runs = None
        self._egress = None
        self.given = given
        self.netpads: dict[int, list[tuple[B.Component, B.Pad]]] = {}
        for c in self.parts:
            for p in sorted(c.pads, key=_pad_key):
                if p.net > 0:
                    self.netpads.setdefault(p.net, []).append((c, p))
        netted = lambda c: len({p.number for p in c.pads if p.net > 0})
        self.chips = [c for c in self.parts if CHIP.match(c.ref) and netted(c) >= 3]
        self.conns = [c for c in self.parts if CONN.match(c.ref) and netted(c) >= 2]
        self.sats = [c for c in self.parts if c not in self.chips and c not in self.conns and 2 <= netted(c) <= 4]
        self.mcus = [c for c in self.chips
                     if sum(1 for p in c.pads if any(PORT.match(f) for f in self.fns.get((c.ref, p.number), "").split("/"))) >= 6]

    def runs(self):
        """Easy's test on this board (easy.Runs): the board's classes and clearances."""
        if self._runs is None:
            from . import easy as E
            if self.given is None:
                from . import kicad
                from .cli import _dru_clearances
                cls = kicad.NetClasses(self.path)
                self._runs = E.Runs(self.b, self.clear, cls.width, _dru_clearances(self.path), cls.via)
            else:
                self._runs = E.Runs(self.b, self.clear, lambda n: self.width)
        return self._runs

    def egress(self):
        """pcb egress's check on this board: its clearance, each class's clearance."""
        if self._egress is None:
            from . import egress as E
            if self.given is None:
                self._egress = E.for_board(self.path, self.b)
            else:
                self._egress = E.Check(self.b, self.clear)
        return self._egress

    def near(self) -> list[list[str]]:
        """The circuit file's near lines as pad names on this board (a unit's pin, a pin by name, resolved)."""
        from .cli import _pad_by_name, board_refs
        on = {c.ref for c in self.b.components}
        rules = board_refs([r_ for r_ in self.rules if getattr(r_, "verb", "") == "near"], on)
        return [[f"{rf}.{pn}" for rf, pn in (_pad_by_name(self.b, self.fns, ref, pin) for ref, pin in r_.refs)] for r_ in rules]

    def bypass_lines(self) -> list[list[str]]:
        """The circuit file's `bypass CAP REF.PIN ...` lines as pad names for the score, in the file's
        order: the chip's pins, then the cap's supply pad (the pad on a pin's net; its ground pad carries
        no intent: ground is the pour and vias). A cap declared for a pin another cap already serves is
        also linked to that cap's supply pad, so the two sit right against each other (style rule 2);
        `bypass CAP bulk` serves no pin and gives no line: it goes where there is room."""
        from .cli import _bypass_pins
        out, first, serve_of = [], {}, {}
        for r_ in self.rules:
            if getattr(r_, "verb", "") != "bypass" or r_.name == "bulk" or len(r_.refs) < 2:
                continue
            cap = self.b.component(r_.refs[0][0])
            if cap is None or len({p.number for p in cap.pads}) != 2:
                continue
            pins = []
            for chip_ref in dict.fromkeys(ref for ref, _p in r_.refs[1:]):
                chip = self.b.component(chip_ref)
                if chip is None:
                    continue
                if chip_ref not in serve_of:
                    serve_of[chip_ref] = _bypass_pins(chip_ref, self.rules, self.fns, {p.number for p in chip.pads})[0]
                pins += [(chip_ref, n) for n in sorted(serve_of[chip_ref].get(cap.ref, ()), key=lambda v: (len(v), v))]
            nets = {p.net for rf, n in pins for p in self.b.component(rf).pads if p.number == n}
            supply = next((k for k in sorted(cap.pads, key=_pad_key) if k.net in nets and k.net >= 0), None)
            if not pins or supply is None:
                continue
            me = f"{cap.ref}.{supply.number}"
            out.append([f"{rf}.{n}" for rf, n in pins] + [me])
            for pin in pins:
                was = first.setdefault(pin, me)
                if was != me and [was, me] not in out:
                    out.append([was, me])
        return out

    def sat_rule(self):
        """sat.Rule on this board: where a satellite stands, the rule pcb propose places by."""
        if getattr(self, "_sat", None) is None:
            from . import sat as SAT
            tuck = {r_.refs[0][0]: r_.mil for r_ in self.rules if getattr(r_, "verb", "") == "tuck" and r_.refs and r_.mil}
            self._sat = SAT.Rule(self, SAT.outline(self), tuck=tuck)
        return self._sat

    def where_ctx(self):
        """where's Context: the file's pours and vias, its connectors' legend bands."""
        if self._ctx is None:
            from . import where as W
            try:
                from lcsc2kicad import sx
                self._ctx = W.context(sx.parse(self.path.read_text(encoding="utf-8"))[0], self.b)
            except Exception:
                self._ctx = W.Context(set(), [])
        return self._ctx

    # nets
    def name(self, net: int) -> str:
        return self.b.nets.get(net, "")

    def ground(self, net: int) -> bool:
        n = self.name(net)
        return is_ground(n) or n.upper().endswith("GND")

    def is_power(self, net: int) -> bool:
        n = self.name(net)
        return not self.ground(net) and (n in self.power or n.startswith("+") or bool(re.match(r"^(VBUS|VCC|VDD|VIN|VBAT)", n, re.I)))

    def live(self, net: int) -> bool:
        """A net that leaves its pad: more than one pad on the board carries it."""
        return net > 0 and len(self.netpads.get(net, ())) > 1

    def signal(self, net: int) -> bool:
        return self.live(net) and not self.ground(net) and not self.is_power(net)

    # chip geometry
    def pins(self, chip: B.Component) -> list[B.Pad]:
        """The chip's pins in number order, its exposed pad left out: a pad
        four times the median pad's area is under the chip, not on a side."""
        areas = sorted(p.style.width * (p.style.height or p.style.width) for p in chip.pads)
        med = areas[len(areas) // 2] if areas else 0
        return sorted((p for p in chip.pads if p.style.width * (p.style.height or p.style.width) <= 4 * med or len(chip.pads) < 5),
                      key=_pad_key)

    def box(self, chip: B.Component) -> tuple[float, float, float, float]:
        ps = self.pins(chip) or chip.pads
        return (min(p.x for p in ps), min(p.y for p in ps), max(p.x for p in ps), max(p.y for p in ps))

    def sides_of(self, chip: B.Component, x: float, y: float) -> set[str]:
        x0, y0, x1, y1 = self.box(chip)
        out = set()
        if x > x1: out.add("east")
        if x < x0: out.add("west")
        if y > y1: out.add("north")
        if y < y0: out.add("south")
        return out

    def side(self, chip: B.Component, pad: B.Pad) -> str:
        return SIDE[_axis(chip, pad)]


def _lane(chip: B.Component, p: B.Pad):
    """(outward unit, along-row unit, the pad's tip point)."""
    u = _axis(chip, p)
    r = (-u[1], u[0])
    h = _half(p, *u)
    return u, r, (p.x + u[0] * h, p.y + u[1] * h)


def _on_axis(bd: Board, part: B.Component, pad: B.Pad, chip: B.Component, pins: list[B.Pad], gap: float, slide: float = 0.0):
    """The pose that puts `pad` on the pins' lane, the part pointing
    straight out, `gap` mm of free board between the pads' copper: (x, y,
    deg, what stands there or ""). `slide` mm along the row from the pins' middle."""
    u, r, _tip = _lane(chip, pins[0])
    other = next((k for k in part.pads if k.number != pad.number), None)
    if other is None or part.side == "Bottom":
        return None
    for deg in (0, 90, 180, 270):
        cand = _place(part, 0.0, 0.0, deg)
        cp = next(k for k in cand.pads if k.number == pad.number)
        co = next(k for k in cand.pads if k.number == other.number)
        v = _unit(co.x - cp.x, co.y - cp.y)
        if v[0] * u[0] + v[1] * u[1] > 0.98:
            break
    else:
        return None
    tmid = sum((q.x - pins[0].x) * r[0] + (q.y - pins[0].y) * r[1] for q in pins) / len(pins) + slide
    reach = max(_half(q, *u) + (q.x - pins[0].x) * u[0] + (q.y - pins[0].y) * u[1] for q in pins)
    d = reach + gap + _half(cp, *u)
    px, py = pins[0].x + r[0] * tmid + u[0] * d, pins[0].y + r[1] * tmid + u[1] * d
    x, y = round(px - cp.x, 2), round(py - cp.y, 2)
    there = _place(part, x, y, deg)
    taken = []
    for c in bd.parts:
        if c is part:
            continue
        if any(padgap(k, q) < bd.clear - 1e-6 for k in there.pads for q in c.pads if abs(k.x - q.x) < 8 and abs(k.y - q.y) < 8):
            taken.append(c.ref)
    return x, y, deg, ", ".join(taken)


def _put(spot, ref: str) -> str:
    x, y, deg, taken = spot
    line = f"put {ref} {x:.2f} {y:.2f} {deg}"
    return line + (f" (that spot holds {taken}'s copper: move {taken} first)" if taken else "")


def _refused(bd: Board, part: B.Component, x: float, y: float, deg: float) -> str:
    """Why `put REF X Y DEG` would not be taken, or "": put's own check
    (cli.put_lands_on) on the board with the part there, and the outline."""
    import copy
    from .cli import put_lands_on
    from .tuck import _in_outline
    there = _place(part, x, y, deg)
    if not _in_outline(bd.b, extent(there)):
        return "past the board edge"
    after = copy.copy(bd.b)
    after.components = [there if c is part else c for c in bd.b.components]
    on = put_lands_on(after, {part.ref}, bd.overlaps, bd.fresh)
    return f"on {', '.join(sorted({b_ if a_ == part.ref else a_ for a_, b_ in on}))}" if on else ""


# rule 1 -------------------------------------------------------------------

def _out_by(bd: Board, part: B.Component, u, short: float, more: float = 3.0) -> str:
    """The move straight out by the shortfall, when put takes it; else the
    nearest further out, a quarter millimetre a step, `more` mm at most;
    else what refuses it. A move line put refuses is no move (thermo run 2's
    put lines; rule 1's moves had the same gap)."""
    step, first = 0.0, ""
    while step <= more + 1e-9:
        dx, dy = round(u[0] * (short + step), 2) + 0.0, round(u[1] * (short + step), 2) + 0.0
        why = _refused(bd, part, part.x + dx, part.y + dy, _deg(part))
        if not why:
            return f"move {part.ref} {dx:g} {dy:g}" + (f" ({short + step:.2f} mm: the shortfall alone, {short:.2f} mm, is {first})" if step else "")
        first = first or why
        step += 0.25
    dx, dy = round(u[0] * short, 2) + 0.0, round(u[1] * short, 2) + 0.0
    return f"move {part.ref} {dx:g} {dy:g} is {first}, and so is every step out to {more:g} mm more: move what is in the way first, or where {part.ref}"

def _fit(width: float, w: float, cl: float) -> int:
    """Tracks that pass through `width` mm of free board, a clearance each side."""
    return max(0, int((width - cl) / (w + cl) + 1e-6))


def egress(bd: Board) -> tuple[list[Finding], dict]:
    """Every pin of every part with a row of pins, used or not, ground or
    not (pcb egress, the same check): is its own straight lane out open, from
    the pad tip along its axis at its width to open space. A blocked pin is
    one miss, named by the first thing in its lane, with the least shift of
    that part, straight out from the pin or along the row, that frees it and
    walls no other pin, in a line put takes. Until this counted only
    the lanes of nets that leave the block and scored 0 with nothing to
    measure; a pin on no net is the block's product for every board that
    stamps it."""
    from . import egress as E
    chk = bd.egress()
    out = []
    for pin in chk.board():
        if pin.state != "blocked":
            continue
        what = f"{pin.name} ({pin.net if E._real(pin.net) else 'no net'}) blocked by {pin.by}" \
               + (f" at {U.mil(pin.at)}" if pin.at is not None else "") + f": its straight lane {E.word(pin.out)} is not open"
        data = {"pin": pin.name, "net": pin.net, "by": pin.by, "at_mm": None if pin.at is None else round(pin.at, 3),
                "out": [round(v, 3) for v in pin.out]}
        part = bd.b.component(pin.by_ref) if pin.by_ref else None
        if part is None:
            if pin.by.startswith(("track ", "via ")):
                net = pin.by.split(" ", 1)[1]
                do = f"the {pin.by} out of {pin.name}'s lane: pcb reroute BOARD {net} lays it again"
            elif pin.by.startswith(f"{pin.ref}."):
                do = f"{pin.name}'s lane runs into its own part's pads: the footprint, or pcb fanout BOARD {pin.ref}"
            else:
                do = f"pcb look BOARD {pin.ref} --egress: open the board past {pin.name} ({pin.by})"
            out.append(Finding(1, pin.name, what, do, data))
            continue
        # the least shift that frees the pin, walls no other and that put takes: straight out from the pin
        # first, then along the row either way (ch32-hands: C1 straight out lands on U3; aside frees pin 1)
        u = pin.out
        now = _walled_with(bd, chk, part, 0.0, 0.0, pin.ref)
        tried = []
        for d in (u, (-u[1], u[0]), (u[1], -u[0])):
            short = _freed_at(bd, chk, pin, part, d)
            if short is None:
                continue
            dx, dy = round(d[0] * short, 2) + 0.0, round(d[1] * short, 2) + 0.0
            why = _refused(bd, part, part.x + dx, part.y + dy, _deg(part))
            if not why:
                more = sorted(_walled_with(bd, chk, part, dx, dy, pin.ref) - now, key=natural)
                why = f"blocks {', '.join(more)}" if more else ""
            tried.append((bool(why), short, d, dx, dy, why))
        tried.sort(key=lambda t: (t[0], t[1]))
        straight = next((t for t in tried if t[2] == u), None)
        if not tried:
            short, do = None, f"where {part.ref} --near {pin.name}: 3 mm out from {pin.name} or along its row does not free it; move what stands beside it too"
        elif not tried[0][0]:
            _w, short, d, dx, dy, _why = tried[0]
            do = f"move {part.ref} {dx:g} {dy:g}"
            if d != u:
                do += " (along the row; straight out " + (("is " + straight[5]) if straight and straight[5] else
                                                          f"takes {straight[1]:.2f} mm" if straight else "frees nothing within 3 mm") + ")"
        else:
            short = tried[0][1]
            do = _out_by(bd, part, tried[0][2], short)
        data["shift_mm"] = None if short is None else round(short, 2)
        out.append(Finding(1, part.ref, what, do, data))
    return out, _room(bd)


def _walled_with(bd: Board, chk, part: B.Component, dx: float, dy: float, ref: str) -> set[str]:
    """The blocked pins of part `ref` with `part` shifted by (dx, dy)."""
    import copy
    from . import egress as E
    b2 = copy.copy(bd.b)
    b2.components = [_place(c, c.x + dx, c.y + dy, _deg(c)) if c is part else c for c in bd.b.components]
    k = E.Check(b2, chk.cl, chk.net_clear)
    return {p.name for p in k.part(b2.component(ref)) if p.state == "blocked"}


def _freed_at(bd: Board, chk, pin, part: B.Component, d=None, most: float = 3.0) -> float | None:
    """The least shift of `part` along `d` (default straight out along the
    pin's lane; 0.05 mm steps, `most` at the farthest) that opens the pin's
    lane, or None."""
    import copy
    from . import egress as E
    d = d or pin.out
    c = bd.b.component(pin.ref)
    p = next(q for q in c.pads if q.number == pin.number and abs(q.x - pin.x) < 1e-6 and abs(q.y - pin.y) < 1e-6)

    def free(k_: float) -> bool:
        moved = _place(part, part.x + d[0] * k_, part.y + d[1] * k_, _deg(part))
        b2 = copy.copy(bd.b)
        b2.components = [moved if x is part else x for x in bd.b.components]
        return E.Check(b2, chk.cl, chk.net_clear).pin(c, p).state != "blocked"

    n = int(most / 0.05 + 1e-9)
    if not free(n * 0.05):
        return None
    lo, hi = 0, n
    while hi - lo > 1:
        m = (lo + hi) // 2
        if free(m * 0.05):
            hi = m
        else:
            lo = m
    return hi * 0.05


def _room(bd: Board) -> dict:
    """Rule 2's room, (satellite, chip) -> mm: per chip side, the channel
    between the pin tips and the parts in front that carries the side's
    lanes (its live pins not ground and not taken by a part in front) along
    the row to its two ends, past what goes straight out between the parts.
    Until a side short of it was rule 1's miss; rule 1 is the egress
    check now, and this is only how far off a bypass cap may stand."""
    out, need_at = [], {}
    w, cl = bd.width, bd.clear
    for chip in bd.chips:
        rows: dict[tuple[int, int], list[B.Pad]] = {}
        for p in bd.pins(chip):
            rows.setdefault(_axis(chip, p), []).append(p)
        for u in sorted(rows, key=lambda v: SIDE[v]):
            row = rows[u]
            r = (-u[1], u[0])
            side = SIDE[u]
            tip = max((p.x * u[0] + p.y * u[1]) + _half(p, *u) for p in row)
            ts = [p.x * r[0] + p.y * r[1] for p in row]
            half = (min(b_ - a_ for a_, b_ in zip(sorted(ts), sorted(ts)[1:])) / 2) if len(ts) > 1 else max(_half(p, *r) for p in row)
            t0, t1 = min(ts) - half, max(ts) + half
            front: list[tuple[B.Component, float, float, float]] = []      # part, depth off the tips, t from, t to
            for c in bd.parts:
                if c is chip:
                    continue
                for k in c.pads:
                    pts = _pad_outline(k)
                    s = [x * u[0] + y * u[1] - tip for x, y in pts]
                    t = [x * r[0] + y * r[1] for x, y in pts]
                    if max(s) <= 0 or min(s) >= REACH or max(t) <= t0 or min(t) >= t1:
                        continue
                    front.append((c, max(0.0, min(s)), min(t), max(t)))
            if not front:
                continue
            taken = {k.net for c, *_r in front for k in c.pads if k.net > 0}
            lanes = [p for p in row if bd.live(p.net) and not bd.ground(p.net) and p.net not in taken]
            if not lanes:
                continue
            # the openings between the parts' copper, across the row's span
            spans = sorted((a_, b_) for _c, _d, a_, b_ in front)
            openings, at = [], t0
            for a_, b_ in spans:
                if a_ > at:
                    openings.append(a_ - at)
                at = max(at, b_)
            if t1 > at:
                openings.append(t1 - at)
            straight = sum(_fit(o, w, cl) for o in openings)
            depth = min(d for _c, d, _a, _b in front)
            along = _fit(depth, w, cl)
            room = straight + 2 * along
            # the channel that carries what the openings do not, to both ends
            k = max(0, -(-(len(lanes) - straight) // 2))
            need = cl + k * (w + cl)
            closest = {}
            for c, d, _a, _b in front:
                closest[c.ref] = min(closest.get(c.ref, d), d)
            for ref in closest:
                need_at[(ref, chip.ref)] = max(need_at.get((ref, chip.ref), 0.0), need)
    return need_at


# rule 2 -------------------------------------------------------------------

def bypass(bd: Board, need_at: dict) -> list[Finding]:
    """Each `bypass CAP REF.PIN` line: the cap's supply pad on the pin's
    lane, the cap pointing straight out (its ground pad away from the
    chip, for a via to the pour; the ground pin is not measured), and
    tight: no farther from the pin than the cap's own length, or the
    chip's standoff (its `tuck REF MIL` line, else the pin's row's: 100
    mil on a fine row, 60 on a coarse one, tuck.standoff), or the room its side needs for its lanes, whichever is most."""
    from .cli import _bypass_pins
    out = []
    for chip in bd.chips:
        serve, _said = _bypass_pins(chip.ref, bd.rules, bd.fns, {p.number for p in chip.pads})
        for cap_ref in sorted(serve, key=natural):
            cap = bd.b.component(cap_ref)
            if cap is None or len(cap.pads) != 2:
                continue
            pins = [p for p in bd.pins(chip) if p.number in serve[cap_ref]]
            nets = {p.net for p in pins}
            supply = next((k for k in sorted(cap.pads, key=_pad_key) if k.net in nets), None)
            if not pins or supply is None:
                continue
            gnd = next(k for k in cap.pads if k is not supply)
            pin = min(pins, key=lambda p: (round(padgap(supply, p), 4), _pad_key(p)))
            same = [p for p in pins if _axis(chip, p) == _axis(chip, pin)]
            u, r, tip = _lane(chip, pin)
            g = padgap(supply, pin)
            lean = _angle(u, _unit(gnd.x - supply.x, gnd.y - supply.y))
            ts = [(p.x - pin.x) * r[0] + (p.y - pin.y) * r[1] for p in same]
            t = (supply.x - pin.x) * r[0] + (supply.y - pin.y) * r[1]
            slack = _half(pin, *r) + _half(supply, *r)
            off = max(0.0, min(ts) - slack - t, t - max(ts) - slack)
            outward = (supply.x - tip[0]) * u[0] + (supply.y - tip[1]) * u[1] > 0
            length = math.dist((supply.x, supply.y), (gnd.x, gnd.y)) + _half(supply, *_unit(gnd.x - supply.x, gnd.y - supply.y)) \
                + _half(gnd, *_unit(supply.x - gnd.x, supply.y - gnd.y))
            st = row_standoff(chip, pin)
            standoff = bd.standoff.get(chip.ref, st[0] * MIL if st else 0.0)
            room = need_at.get((cap_ref, chip.ref), 0.0)
            allowed = max(length, standoff + 0.25, room + 0.25)
            said = []
            if g > allowed + 0.005:
                said.append(f"{U.mil(g)} off the pin, tight is {U.mil(allowed)}")
            if lean > SKEW:
                said.append(f"{lean:.0f} degrees off the pin's axis" + (" (its ground pad toward the chip)" if lean > 135 else
                                                                           " (lying sideways)" if lean > 45 else ""))
            if off > 0.005 or not outward:
                said.append(f"{off:.2f} mm beside the pin's lane" if outward else "not out in front of the pin")
            rule = bd.sat_rule()
            field = [c for c in bd.parts if c is not cap]
            walled = rule.walled(cap, field) if rule.judges(cap.ref) == "walls" else []
            if walled:
                said.append(f"{', '.join(walled)} has no room for its via")
            if not said:
                continue
            gap_to = max(TIGHT, standoff, room)
            do = _on_lane(bd, cap, supply, chip, same, gap_to, allowed, slack)
            if walled and len(said) == 1 and not do.startswith("put "):
                continue                # walled in, and no spot on the axis is not: the best there is (sat.Rule)
            pinname = f"{chip.ref}.{'/'.join(p.number for p in same)} {bd.name(pin.net)}"
            out.append(Finding(2, cap_ref, f"for {pinname}: " + "; ".join(said), do,
                               {"chip": chip.ref, "pins": [p.number for p in same], "gap_mm": round(g, 3), "tight_mm": round(allowed, 3),
                                "lean_deg": round(lean, 1), "off_lane_mm": round(off, 3), "walled": walled}))
    return out


def _on_lane(bd: Board, cap: B.Component, supply: B.Pad, chip: B.Component, same: list[B.Pad],
             gap: float, allowed: float, slack: float) -> str:
    """Rule 2's move: the cap pointing straight out of its pin, its supply pad
    in the lane, no farther off than `allowed`: the nearest such spot put
    takes. With none, the line says so and names what is in the way; an
    off-axis spot from `where` is not offered, since rule 2 counts it again
    (thermo run 2: C3 beside U4.4 offered as its best, still a miss)."""
    first = _on_axis(bd, cap, supply, chip, same, gap)
    if first is None:
        return f"where {cap.ref} --near {chip.ref}.{same[0].number} (it cannot point straight out of the pin)"
    ts = [(p.x - same[0].x) * _lane(chip, same[0])[1][0] + (p.y - same[0].y) * _lane(chip, same[0])[1][1] for p in same]
    lo, hi = min(ts) - slack - sum(ts) / len(ts), max(ts) + slack - sum(ts) / len(ts)
    slides = sorted({round(k * 0.05, 2) for k in range(int(lo / 0.05), int(hi / 0.05) + 1)}, key=lambda s: (abs(s), s))
    tried = []
    g = gap
    while g <= max(allowed, gap) + 1e-6:
        for s in slides:
            spot = _on_axis(bd, cap, supply, chip, same, g, s)
            if spot is None:
                continue
            why = _refused(bd, cap, spot[0], spot[1], spot[2])
            if not why:
                # sat.Rule's walls (one rule for propose and report): a spot that walls in
                # the cap's ground pad is no spot to ask for
                rule = bd.sat_rule()
                there = _place(cap, spot[0], spot[1], spot[2])
                walled = rule.walled(there, [c for c in bd.parts if c is not cap]) if rule.judges(cap.ref) else []
                if not walled:
                    return _put(spot, cap.ref)
                why = f"{', '.join(walled)} walled in from its via"
            tried.append(why)
        g += 0.1
    pin = f"{chip.ref}.{'/'.join(p.number for p in same)}"
    held = ", ".join(dict.fromkeys(tried)) or "taken"
    return (f"no spot on {pin}'s axis within {U.mil(allowed)} that put takes (the nearest, put {cap.ref} {first[0]:.2f} {first[1]:.2f} "
            f"{first[2]}, is {_refused(bd, cap, first[0], first[1], first[2]) or held}; along the lane: {held}): "
            f"move what is in the way, or turn {chip.ref}")


# rule 4 -------------------------------------------------------------------

def _bus(bd: Board, conn: B.Component, chip: B.Component) -> list[tuple[B.Pad, B.Pad, str]]:
    """(connector pad, chip pad, net) per signal net the two share, straight
    or through one two-pad part in series (a 1k into an MCU pin)."""
    chip_by_net: dict[int, list[B.Pad]] = {}
    for p in bd.pins(chip):
        chip_by_net.setdefault(p.net, []).append(p)
    out = []
    seen = set()
    for k in sorted(conn.pads, key=_pad_key):
        if not bd.signal(k.net) or k.net in seen:
            continue
        reach = [k.net]
        for c, q in bd.netpads.get(k.net, ()):
            if c in bd.sats and len(c.pads) == 2 and c is not conn:
                far = next(x for x in c.pads if x is not q)
                if bd.signal(far.net):
                    reach.append(far.net)
        for net in reach:
            if net in chip_by_net:
                ks = [x for x in conn.pads if x.net == k.net]
                a, b_ = min(((x, y) for x in ks for y in chip_by_net[net]), key=lambda xy: (round(math.dist((xy[0].x, xy[0].y), (xy[1].x, xy[1].y)), 4), _pad_key(xy[0]), _pad_key(xy[1])))
                out.append((a, b_, bd.name(k.net)))
                seen.add(k.net)
                break
    return out


def _crossings(pairs, at=None) -> int:
    """Pairs of straight connector-to-pin lines that cross; `at` maps a chip pad to where it would stand."""
    pos = lambda q: at.get(id(q), (q.x, q.y)) if at else (q.x, q.y)
    n = 0
    for i in range(len(pairs)):
        for j in range(i + 1, len(pairs)):
            a1, b1, _ = pairs[i]; a2, b2, _ = pairs[j]
            if _cross((a1.x, a1.y), pos(b1), (a2.x, a2.y), pos(b2)):
                n += 1
    return n


def connectors(bd: Board) -> list[Finding]:
    """Each connector against the chip it shares most signal nets with (two
    at least): the straight lines from its pads to the chip's pins should
    not cross. A crossing counts only when a turn of the chip clears some
    of it: connectors stand where the enclosure puts them, and a crossing
    no turn clears is the pin assignment's (rule 5) or is not possible to
    avoid."""
    out = []
    for conn in bd.conns:
        best = None
        for chip in bd.chips:
            pairs = _bus(bd, conn, chip)
            if len(pairs) >= 2 and (best is None or len(pairs) > len(best[1])):
                best = (chip, pairs)
        if best is None:
            continue
        chip, pairs = best
        now = _crossings(pairs)
        if now == 0 or chip.side == "Bottom":
            continue
        sides = sorted(bd.sides_of(chip, conn.x, conn.y)) or ["over"]
        if chip in bd.mcus:
            # an MCU's turn is rule 5's, chosen with its pins; here the crossing pairs trade pins, where they can
            crossed = [(a, b) for i, a in enumerate(pairs) for b in pairs[i + 1:]
                       if _cross((a[0].x, a[0].y), (a[1].x, a[1].y), (b[0].x, b[0].y), (b[1].x, b[1].y)) and tradeable(a[2], b[2])]
            if not crossed:
                continue
            swaps = "; ".join(f"{a[2]} and {b[2]} trade {chip.ref}.{a[1].number} and {chip.ref}.{b[1].number}" for a, b in crossed)
            out.append(Finding(4, conn.ref,
                               f"{len(crossed)} of its lines to {chip.ref} cross where the pins could trade ({' '.join(nm for _a, _b, nm in pairs)}); "
                               f"it sits {'-'.join(sides)} of {chip.ref}",
                               f"{swaps}: the circuit file's net lines (sch pins checks each pin gives its net's function), then pcb update",
                               {"chip": chip.ref, "nets": [nm for _a, _b, nm in pairs], "crossings": len(crossed),
                                "swaps": [[a[2], b[2]] for a, b in crossed]}))
            continue
        turns = []
        for deg in (0, 90, 180, 270):
            if deg == _deg(chip):
                continue
            t = _turned(chip, deg)
            at = {id(p): (q.x, q.y) for p, q in zip(chip.pads, t.pads)}
            turns.append((_crossings(pairs, at), deg))
        n, deg = min(turns)
        if n >= now:
            continue
        out.append(Finding(4, conn.ref,
                           f"{now} of its lines to {chip.ref} cross ({' '.join(nm for _a, _b, nm in pairs)}); it sits {'-'.join(sides)} of {chip.ref}; "
                           f"{chip.ref} turned to {deg} crosses {n}",
                           f"rot {chip.ref} {deg}",
                           {"chip": chip.ref, "nets": [nm for _a, _b, nm in pairs], "crossings": now, "turn_deg": deg, "crossings_turned": n}))
    return out


# rule 5 -------------------------------------------------------------------

FIXED = re.compile(r"SWDIO|SWCLK|SWD|SWO|NRST|RESET|BOOT|OSC|XTAL|USB|_D[PM]$|_D[PM]_|^D[PM]$", re.I)
PAIRED = (("TX", "RX"), ("SCL", "SDA"), ("SWDIO", "SWCLK"), ("DP", "DM"), ("MOSI", "MISO"), ("SCK", "MOSI"), ("SCK", "MISO"))
SIDES = {"R": "east", "L": "west", "T": "north", "B": "south"}


def tradeable(a: str, b: str) -> bool:
    """Two MCU nets can trade pins: neither is pinned by its function (a
    debug, reset, boot, crystal or USB pin), and they are not the two halves
    of one link (TX and RX, SCL and SDA), which no pin pair serves swapped."""
    if FIXED.search(a) or FIXED.search(b):
        return False
    for x, y in PAIRED:
        for p, q in ((x, y), (y, x)):
            if p in a.upper() and q in b.upper() and a.upper().replace(p, "") == b.upper().replace(q, ""):
                return False
    return True


def _facing(bd: Board, mcu: B.Component, b: B.Board) -> list:
    """sch pins' lines for the MCU on board `b`, those whose target lies 90
    degrees or more round from the pin: the pins that face away."""
    from sch import pins as pn
    skip = {name for net, name in bd.b.nets.items() if bd.ground(net) or bd.is_power(net)}
    return sorted((l for l in pn.measure(b, mcu.ref, skip) if l.off >= 90), key=lambda l: natural(l.pin))


def mcu_pins(bd: Board) -> tuple[list[Finding], list[str]]:
    """Each MCU signal pin as `sch pins` measures it: a straight line to the
    nearest pad its net reaches on another part, and how far round that is
    from the side the pin leaves; 90 degrees or more faces away. The pins and
    the turn are chosen together (style.md rule 5): a turn that faces fewer
    pins away is the one line; otherwise a line per pin that could move (a
    debug, reset, boot, crystal or USB pin cannot)."""
    import dataclasses
    if not bd.mcus:
        return [], ["rule 5: no MCU on this board (no chip's pins are named as ports, PA0 or GPIO2): nothing to measure"]
    out = []
    design = bd.path.parent.parent if bd.path.parent.name == "kicad" else bd.path.parent
    for mcu in bd.mcus:
        now = _facing(bd, mcu, bd.b)
        turns = []
        if mcu.side != "Bottom":
            for deg in (0, 90, 180, 270):
                if deg == _deg(mcu):
                    continue
                t = _turned(mcu, deg)
                b2 = dataclasses.replace(bd.b, components=[t if c is mcu else c for c in bd.b.components])
                turns.append((len(_facing(bd, mcu, b2)), deg))
        if turns and min(turns)[0] < len(now):
            n, deg = min(turns)
            out.append(Finding(5, mcu.ref, f"{len(now)} of its signal pins face away from what they reach ({' '.join(l.net for l in now)}); "
                                           f"turned to {deg}, {n}",
                               f"rot {mcu.ref} {deg}, then pcb propose BOARD {mcu.ref} for its satellites",
                               {"facing_away": [l.net for l in now], "turn_deg": deg, "facing_away_turned": n}))
            continue
        for l in now:
            if FIXED.search(l.net):
                continue
            want = sorted(bd.sides_of(mcu, l.tx, l.ty)) or ["?"]
            out.append(Finding(5, f"{mcu.ref}.{l.pin}",
                               f"{l.net} leaves {mcu.ref}'s {SIDES.get(l.side, l.side)} side; {l.to} lies {l.off:.0f} degrees round, "
                               f"{'-'.join(want)} of {mcu.ref}",
                               f"sch pins {design} --search names {l.net}'s pin on the {' or '.join(want)} side, --apply writes it "
                               f"(a net moves only with a `needs` line), then pcb update",
                               {"mcu": mcu.ref, "pin": l.pin, "net": l.net, "to": l.to, "off_deg": round(l.off, 1), "want": want}))
    return out, []


# rule 6 -------------------------------------------------------------------

def series(bd: Board, c: B.Component) -> bool:
    """A two-pad part between two nets of one kind (signal and signal, or
    rail and rail: a 1k into a pin, a fuse): it bridges two things."""
    if c in bd.chips or c in bd.conns or len(c.pads) != 2:
        return False
    nets = {k.net for k in c.pads if k.net > 0 and not bd.ground(k.net)}
    return len(nets) == 2 and len({bd.signal(n) for n in nets}) == 1


def sides(bd: Board) -> list[Finding]:
    """Each satellite rule 6 reads (a part of two to four pads, not a chip,
    a connector, a bypass cap or a series part) by sat.Rule, the rule pcb
    propose places by (one rule for propose and report): its
    ground pads' via room first, then the side of the chip whose pins it
    serves (a pin on its nets, signal pins before power, never ground; a
    corner is both sides). A miss is a part whose class is worse than the
    best of propose's own slots about those pins, where put lands each; the
    move is that slot. A side with no slot on the board asks nothing."""
    rule = bd.sat_rule()
    wall = _wall(rule.outline)
    out = []
    for sat in bd.sats:
        if rule.judges(sat.ref) != "side":
            continue
        field = [c for c in bd.parts if c is not sat]
        served = rule.served(sat, field)
        if not served:
            continue
        now = rule.klass(sat, field, served)
        if now == (0, 0):
            continue
        best = rule.best(sat, field, served, wall)
        if best is None or best[0] >= now:
            continue
        cls, sl = best
        c = sl.part
        do = (f"put {sat.ref} {c.x:.2f} {c.y:.2f} {round(math.degrees(c.angle)) % 360} "
              f"(propose's slot {sl.cmd!r}, where put lands it)")
        chip, links, want = min(served, key=lambda j: (round(math.dist((sat.x, sat.y), (j[0].x, j[0].y)), 4), natural(j[0].ref)))
        at = sorted(bd.sides_of(chip, sat.x, sat.y))
        out.append(Finding(6, sat.ref, "; ".join(rule.said(sat, field, served)), do,
                           {"chip": chip.ref, "at": at, "want": want, "pins": [p.number for p in links],
                            "walled": rule.walled(sat, field), "class": list(now), "class_there": list(cls)}))
    return out


def _wall(poly):
    if not poly:
        return None
    return (min(q[0] for q in poly), min(q[1] for q in poly), max(q[0] for q in poly), max(q[1] for q in poly))


# rule 7 -------------------------------------------------------------------

def loops(bd: Board) -> list[Finding]:
    """A switcher's hot loop, read off the nets: a switch node is a signal
    net joining a chip pin and an inductor's pad. The loop is the chip's
    switch and input pins, every other part on the node (the catch diode, a
    boot cap) whole, the inductor's node pad, and the input cap nearest the
    input pin; the input is the chip's rail that is not the inductor's far
    end (a boost's is that end). Tight is LOOP_MM, or the longest loop
    part's own length plus 3 mm where that is more; the input cap within
    AT_IC of the input pin. power-buck routed clean and was a bad
    buck: nothing asked for the loop."""
    out = []
    caps = [c for c in bd.parts if c.ref[:1] == "C" and len(c.pads) == 2]
    for chip in bd.chips:
        for net in sorted({p.net for p in chip.pads if bd.signal(p.net)}):
            on = [(c, q) for c, q in bd.netpads.get(net, ()) if c is not chip]
            inds = [c for c, _q in on if c.ref[:1] == "L" and len(c.pads) == 2]
            if not inds:
                continue
            ind = inds[0]
            far = next((k.net for k in ind.pads if k.net != net), None)
            rails = {p.net for p in chip.pads if p.net > 0 and bd.is_power(p.net)}
            inputs = (rails - {far}) or ({far} if far is not None else set())
            vin = [p for p in chip.pads if p.net in inputs]
            sw = [p for p in chip.pads if p.net == net]
            loop = sw + vin + [q for c, q in on if c is ind]
            others = [c for c, _q in on if c is not ind]
            for c in others:
                loop += list(c.pads)
            cin = sorted(((min(padgap(k, p) for k in c.pads for p in vin), c) for c in caps
                          if vin and {k.net for k in c.pads} & inputs and any(bd.ground(k.net) for k in c.pads)),
                         key=lambda t: (round(t[0], 4), natural(t[1].ref)))
            name = f"{chip.ref}'s {bd.name(net) or 'switch node'}"
            if not cin:
                out.append(Finding(7, chip.ref, f"{name}: no input cap from {bd.name(next(iter(inputs))) if inputs else 'its input'} to ground",
                                   f"a cap at {chip.ref}.{vin[0].number if vin else '?'} and ground, then pcb propose BOARD {chip.ref}",
                                   {"chip": chip.ref, "node": bd.name(net)}))
                continue
            at, c_in = cin[0]
            loop += list(c_in.pads)
            def length(c):
                return max(padgap(a, b) for a in c.pads for b in c.pads) + sum(max(k.style.width, k.style.height or 0) for k in c.pads[:2])
            tight = max(LOOP_MM, max((length(c) for c in others + [c_in]), default=0.0) + 3.0)
            span, (pa, pb) = max(((padgap(a, b), (a, b)) for i, a in enumerate(loop) for b in loop[i + 1:]), key=lambda t: t[0])
            who = lambda p: next(f"{c.ref}.{p.number}" for c in bd.parts if p in c.pads)
            refs = sorted({c.ref for c in others} | {ind.ref, c_in.ref}, key=natural)
            said = []
            from . import easy as E
            unmet = (E.line_unmet(bd.runs(), [f"{chip.ref}.{p.number}" for p in sw] + [f"{c.ref}.{q.number}" for c, q in on])
                     + E.line_unmet(bd.runs(), [f"{chip.ref}.{p.number}" for p in vin]
                                    + [f"{c_in.ref}.{k.number}" for k in c_in.pads if k.net in inputs]))
            for pad_, why_, d_ in unmet:
                said.append(f"no run easy lays from {pad_} ({why_}), {d_:.1f} mm")
            if span > tight + 0.005:
                said.append(f"the loop ({chip.ref} {' '.join(refs)}) spans {span:.1f} mm, {who(pa)} to {who(pb)}; tight is {tight:.1f}")
            if at > AT_IC + 0.005:
                said.append(f"the input cap {c_in.ref} is {at:.1f} mm off {chip.ref}.{vin[0].number}, at the chip is {AT_IC:g}")
            if said:
                out.append(Finding(7, chip.ref, f"{name}: " + "; ".join(said),
                                   f"pcb propose BOARD {chip.ref} (the block's near lines put the loop tight), or put {c_in.ref} at {chip.ref}."
                                   f"{vin[0].number} and the node's parts against {chip.ref}.{sw[0].number}",
                                   {"chip": chip.ref, "node": bd.name(net), "span_mm": round(span, 2), "tight_mm": round(tight, 2),
                                    "input_cap": c_in.ref, "input_cap_mm": round(at, 2), "parts": refs,
                                    "unmet": [u[0] for u in unmet]}))
    return out


# rule 8 -------------------------------------------------------------------

def nears(bd: Board) -> list[Finding]:
    """The near runs `pcb astar` will not lay on the board as it stands: its own steps before the route,
    run on a scratch copy (astar.near_runs: the exposed pads' vias, then the near pass, each run laid in
    its order with the runs laid before it on the board). One line per run that does not lie, what stood
    in its way first, the gap second. The router's list and this one are the same list.

    Before 12/18 the rule read each line alone on the bare board (easy.line_unmet), and the router laid
    them in sequence: the interface read 0 here and 12 at the router, each of the 12 a run that lies
    alone and is crossed by a run laid before it. A board that is no file (the tests' `given`) has no
    pass to run and is still read line by line."""
    out = []
    if bd.given is None and bd.path.suffix == ".kicad_pcb":
        from . import astar
        from .route import find_pad
        for e in astar.near_runs(bd.path):
            ref = e["pad"].split(".")[0]
            pa, pz = find_pad(bd.b, e["pad"])[1], find_pad(bd.b, e["mate"])[1]
            d_ = math.dist((pa.x, pa.y), (pz.x, pz.y))
            out.append(Finding(8, ref, f"near {e['pad']} -> {e['mate']} ({e['net']}): the near pass lays no run ({e['why']}); {d_:.1f} mm",
                               f"where {ref} --near {e['mate']}, a spot a straight run reaches; or pcb propose its root",
                               {"pad": e["pad"], "mate": e["mate"], "net": e["net"], "why": e["why"], "mm": round(d_, 2)}))
        return out
    from . import easy as E
    from .cli import rail_links
    rails = rail_links(bd.path, bd.b)
    for line in bd.near():
        for pad_, why_, d_ in E.line_unmet(bd.runs(), line, rails):
            ref = pad_.split(".")[0]
            others = [n for n in line if n != pad_ and n.split(".")[0] != ref]
            out.append(Finding(8, ref, f"near {' '.join(line)}: no run easy lays from {pad_} ({why_}); {d_:.1f} mm",
                               f"where {ref} --near {others[0] if others else pad_}, a spot a straight run reaches; or pcb propose its root",
                               {"line": line, "pad": pad_, "why": why_, "mm": round(d_, 2)}))
    return out


# the report ---------------------------------------------------------------

def report(path: Path, b: B.Board | None = None, given: dict | None = None) -> dict:
    bd = Board(path, b, given)
    f1, need_at = egress(bd)
    f5, notes = mcu_pins(bd)
    found = f1 + bypass(bd, need_at) + connectors(bd) + f5 + sides(bd) + loops(bd) + nears(bd)
    found.sort(key=lambda f: (f.rule, natural(f.ref), f.what))
    counts = {str(k): sum(1 for f in found if f.rule == k) for k in RULES}
    # the score every verb shares (score.py): pcb propose ranks its drafts by it, here one more number
    from . import score as S
    sc = S.score(bd.b, bd.near(), bd.clear, bd.egress(), S.record_lines(path) if given is None else None, bypass=bd.bypass_lines(),
                 weights=S.class_weights(path, bd.b.nets) if given is None else None)
    # the order of each row's satellites against the pins they serve: measured beside the score, never in its key
    from . import row as R
    order = R.inversions(bd.b, S.links(bd.near(), {c.ref: c for c in bd.b.components}, bd.b.nets, bd.bypass_lines()))
    return {"board": str(path), "findings": [f.as_dict() for f in found], "counts": counts, "total": len(found), "notes": notes,
            "mcus": [c.ref for c in bd.mcus], "score": sc.as_dict(), "score_lines": sc.lines(), "order": order,
            "order_line": R.inversions_said(order)}


def lines(rep: dict) -> list[str]:
    board = rep["board"]
    out = []
    w = max((len(f["ref"]) for f in rep["findings"]), default=0)
    for f in rep["findings"]:
        out.append(f"  {f['ref']:<{w}}  rule {f['rule']} {f['name']}: {f['what']}")
        out.append(f"  {'':<{w}}    -> {f['do']}")
    out += [f"  {n}" for n in rep["notes"]]
    out.append("  " + ", ".join(f"rule {k} {RULES[int(k)]} {v}" for k, v in rep["counts"].items()))
    out.append(f"  total {rep['total']} (lower is better)")
    if rep.get("score_lines"):
        out.append(f"  score {tuple(rep['score']['key'])} (score.py, lexicographic, lower is better; pcb propose ranks drafts by it):")
        out += [f"    {s}" for s in rep["score_lines"]]
    if rep.get("order_line"):
        out.append(f"  {rep['order_line']} (row.py: each row's satellites against the pins they serve; measured, not scored)")
    if rep["findings"]:
        out.append(f'  a put, move or rot line goes in pcb put {board} "..."; a where line is pcb where {board} ...')
    return out

HELP = """\
A line per part per rule it misses: the measurement, then -> the move that
clears it, in put's words (put REF X Y DEG, move REF DX DY, rot REF DEG) or
the verb that finds it (where, sch pins). A put or move line is one put
takes: a spot put would refuse (a part landing on one that did not move)
or off the board gives way to the nearest one put takes, the refusal
named -- for rule 1 further out, for rule 2 along the pin's lane within
tight (none there, the line says so), for rule 6 the best of pcb
propose's own slots. A part that passes prints nothing.
The same board prints the same lines and total every run.

  1 egress   every pin of every part with three pads or more, used or not,
             ground or not (pcb egress, the same check): its own straight
             lane out, from the pad tip along its axis at its width, open to
             past every courtyard, the block's edge or its own net's copper.
             A line per blocked pin, named by the first thing in its lane.
             -> move that part straight out from the pin, or along the row,
             by the least that opens the lane and blocks no other pin, in a
             line put takes. No 45 and no via: those are the agent's call.
  2 bypass   each `bypass CAP REF.PIN` line: the cap's supply pad in the
             pin's lane, the cap within 20 degrees of the pin's outward axis
             (ground pad away from the chip; the ground pin is not measured,
             its via goes to the pour), its ground pad with room for its via
             (sat.py, as rule 6), and no farther off than the cap's own
             length, the chip's standoff (`tuck REF MIL`, else 100 mil off a
             fine row, under 1 mm with more than 4 pins, 60 off a coarse one) or the room its side needs for its lanes, whichever is
             most. -> put on the pin's axis, 0.5 mm out, or at that standoff.
  4 connector  a connector against the chip it shares most signal nets with
             (two at least, straight or through one series part): its
             straight lines to the pins should not cross. On an MCU a crossing
             counts where the two nets can trade pins (not debug, reset, boot,
             crystal or USB, not TX against RX) -> the trade; on any other
             chip only when a turn of the chip crosses fewer -> rot. A
             connector is never turned: the enclosure places it.
  5 MCU pins `sch pins`' measure: a pin whose line to the nearest pad its net
             reaches turns 90 degrees or more from the side it leaves. A turn
             of the MCU that faces fewer away is one line (-> rot, then tuck);
             else a line per pin that can move (-> sch pins --search, --apply).
             No MCU (no chip's pins named PA0 or GPIO2): one line says so.
  6 side     the rule pcb propose places by (pcb/pcb/sat.py;
             one rule for propose and report), two terms in order: its
             ground pads with room for a via (a 32 mil via one clearance
             off the pad, away from the chip, within house.STUB, on the
             board, out of every row's standoff band: the pins' way out),
             then on the side of a chip it serves (its signal pins; a
             cap's rail pins when it has no signal one; a corner is both
             sides). A miss is a part worse on them than the best of
             propose's own slots about those pins, where put lands each;
             a side with no slot on the board asks nothing. Bypass caps
             are rule 2's; a series part, and a part on a node a series
             part reaches, sit where the circuit needs them (rule 3, no
             rule). -> put at that slot, the line propose would write.
  7 loop     a switcher's hot loop: a signal net joining a chip pin and an
             inductor is a switch node; the chip's switch and input pins, the
             node's other parts (the catch diode), the inductor's node pad
             and the input cap nearest the input pin span no more than 8 mm
             pad edge to pad edge (or the longest loop part plus 3 mm), and
             the input cap sits within 3 mm of the input pin. No input cap is
             a line too, and so is a loop run easy cannot lay, read alone on
             the bare board (easy.line_unmet).
             -> pcb propose BOARD CHIP by the block's near lines.
  8 near     the near runs pcb astar will not lay on this board: the router's
             own steps before its route (the exposed pads' vias, then every
             near, tap and bypass run in its order, each a straight, an L or
             one 45, or through the board by one via) run on a scratch copy.
             A line per run that does not lie: what stood in its way (pads,
             a run laid before it), then the gap. pcb astar BOARD names the
             same runs, routes them as ordinary connections and measures
             the copper each got. -> where REF --near PAD, or pcb propose
             the root.
  Rule 3 is no rule.

The total compares two placements of one board, lower is better, as the
sheet score does; it fails nothing, and the look decides. Read on a
signed boards, all signed before the rules were written down:
where a line stands on them the rule is right and the board misses it --
bypass caps lying sideways or off their pins (dock-mini C1 C3, buttons C2,
thermo C1 C2 C3, dsp-g474 C4 C5 C6 C8), dsp-g474's reset parts by the
header rather than on NRST's side (the rule's own example: H1 and SW3 by
U11's SWD pins), its SAI and console pins on the side away from the codec and the
header. Where they disagreed the rule moved: a series part and the node it
reaches are rule 3's (dock-mini's sustain RC by its jack), a connector is
never turned, and two halves of one link (TX and RX) never trade pins.
--json prints the same report as one plain JSON object: findings (rule,
name, ref, what, do and the numbers), counts per rule, total, and score:
the key every verb shares (pcb/pcb/score.py: legal, record, near, lanes,
wire, compared in that order), the one pcb propose ranks its drafts by.
"""
