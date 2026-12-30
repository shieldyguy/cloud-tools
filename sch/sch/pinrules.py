# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Pin-blocks rules, checked on a drawing: `sch rules DESIGN`.


 The rules are docs/pin-blocks.md's
-- Every block, the procedure, the templates and the dated sections -- and
this module holds a built drawing to each one geometry can decide, per tile
and per rule, pass or fail with the evidence (ref, pin, coordinates in
grids), then one score line:

    pin blocks: 27 of 29 rules met on 3 tiles

A rule counts once per tile where it applies; a tile it does not reach
(no bridge, no bypass cap) is not counted against it. The drawing is read
from build/sch/layout.json -- placements through the filed symbols for the
pin tips, the file's `ports` (every symbol and flag by the pin it hangs
off) and `wires` (every run with its ends) -- or straight from a Layout the
placer just made, which is how the tests hold the placer to the rules. The
placer's reading of each passive (templates.survey: its template and the
anchor pin it serves) is the checker's too, so the two never disagree about
what a part is; what they can disagree about is where it stands.

What geometry cannot decide is said, not scored (NOT_CHECKED): the drafter's
look, the op amp rows' derivation (their outcome, one shared top row, is
checked), and the dot on a same-rail crossing, which lives in the KiCad
sheet's junction list and not in the layout.

Nothing here places or writes. `sch rules` exits 0 when every applicable
rule is met and 1 otherwise, the way `sch check` does.
"""
from __future__ import annotations

import os

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from .model import GRID as G, Layout, S
from .pinspace import (GND_OUT, RAIL_ABOVE, DECOUPLE_ABOVE, FB_DECOUPLE, DECOUPLE_PITCH, FORK_PITCH, COLUMN_GAP, COLUMN_GAP_TAPPED,
                       SYM_PAST, BRIDGE_UNDER, HANG_PITCH, SYMBOL_RISER_ROOM)      # the spacing table the placer draws by: one home

EPS = 0.05           # mm: on the grid, or not

# the rules, in the order the report lists them, with the doc section each comes from
RULES = (
    ("power-symbols", "Every block: power nets are rail and ground symbols, never a boxed name"),
    ("flag-terminal", "islands joined by flags: a flag names a terminal of the block or a net leaving it, never a wire given up inside it"),
    ("ground-bus", "Every block: one ground bus in the first column, each ground pin straight over, one symbol on the baseline"),
    ("split-rails", "Templates, Ground the middle: a connector's + and - rails in, the caps stacked between the rows, ground the middle row"),
    ("ground-baseline", "Hang to ground: every ground under the anchor on one baseline"),
    ("rail-height", "every rail symbol on a side at one height, and a top pin's hang's symbol level with the sides' on its net"),
    ("own-symbol", "each hang its own rail or ground symbol; a cap's ground its own"),
    ("row-is-node", "every part on a pin's row stands or lies on that row; a column holds one up and one down"),
    ("order-out", "buses, the bypass caps' columns, then what a flagged row carries, then the flag column, then every other column; no bus, no gap"),
    ("flag-column", "Every block: one flag column a side, never two"),
    ("one-bend", "Every block: a wire that bends more than once to reach its part is the finding; a pin tied round the body to its net's pin on the other side is that tie, not a bend to straighten"),
    ("ugly-far-out", "Every block: a bridge takes the slot past everything on its side; a flying part (its two nets hold one chip's pins and parts across them, nothing else) may lie at its pins instead, past the buses and before every other column of the side, or under the body"),
    ("one-wire", "Every block: chip, one series part, chip is one wire"),
    ("bypass-column", "a declared cap on a side pin stands in its own column, ground on the baseline, its rail symbol on the rail row (a top or bottom pin's cap is end-pin-column's)"),
    ("decoupling-row", "Every block: only a bulk or undeclared cap stands in the row above the chip, its own symbols each way"),
    ("bypass-apart", "Every block: a cap drawn apart stands under its own rail symbol over its own ground, the apart caps in one row on the tile's housekeeping baseline in the order of their lines, the supply pin carrying its rail symbol alone"),
    ("hang-to-ground", "Template: a part standing from the pin's row down to a ground symbol"),
    ("hang-to-rail", "Template: a part standing from the pin's row up to its supply symbol, its body over the top pin row"),
    ("series-then-flag", "Template: a part lying on the pin's row, the flag past it on the row"),
    ("twins", "Template: two chains of the same parts on neighbouring rows of one side stand column for column, each part over its twin, the upper's labels over it and the lower's under it"),
    ("series-then-hang", "Template: a chain to a rail or ground stands in one column; an impure one lies, its hang at the far node"),
    ("series-hang", "Template: the whole chain stands in one column off the pin, one part under the other"),
    ("bridge", "Template: lies flat past everything on the upper row, the lower row with one bend or the U and a grid past the far tip back into it, labels over it; a second across the same pins over the first, each run one bend off the first's; a flying part at its pins is the same drawing there, its labels under it or before its end where a run stands a grid or two over it; under the body, each end one bend from its pin's run a grid past the tip"),
    ("one-above-two-below", "Template: the divider, standing (legs in one column and FORK_PITCH out) or lying (legs in one column past the far tip)"),
    ("rail-to-rail", "Template: lies flat in the row above the block, a symbol standing up at each end"),
    ("connector-fan", "Template: a connector's pins leave on straight horizontal runs"),
    ("end-pin-column", "a top or bottom pin's chain stands on the pin's column, its symbol beyond; two or more hangs the same way share one tee and one row off it; a top pin's hang back to ground stands its ground level with the chip's own; a lone hang off a pin that is no supply never runs past a neighbouring pin's column when the other way is free"),
    ("flag-anchor-hang", "a hang whose pin is a flag stands under the block, the flag lying into its foot"),
    ("output-filter", "diode down at the first column, inductor on the run, caps at the pitch, the rail over the last"),
    ("feedback-rows", "Op amp rows: the feedback and input stacks share one top row"),
    ("junction-clear", "no junction on a pin's tip (but a bridge's tee) or within a grid of one; two junctions on one line stand two grids apart, unless each is a pin's own join and the pins' pitch is what sets them"),
    ("no-overlap", "no part's body or text overlaps another part's"),
    ("text-clear", "a part's text stands a grid clear of the body of the part beside it, and its labels off its own body"),
    ("symbol-clear", "no rail symbol or flag stands on a part, its pin ends or its text"),
    ("path-wire", "a net with every pin on the sheet that links the sections of one signal path, returns along it or feeds a branch off it, is a wire, never a flag; the wire into an op amp's summing node runs in line with its feedback row; a return off a transistor's end pin is as short and straight as its node allows: one straight wire onto the node's column where the part hanging there can lift, else rising on the near side of the node when that column is clear; a return off an amplifier's output never runs past its node and back while the node's own column is clear; a wire coming to an op amp's output node from past its feedback row joins it at the output spine's head"),
    ("wire-clear", "a wire running alongside a two-pin part it does not end on stands two grids from the part's line; no wire runs through a text or a symbol; the signal wires of two inputs of one section never stand in one column (a riser and a quiet net's drop going the other way do: inputs-one-column)"),
    ("whole-segments", "no wire segment shorter than a grid, the half cell a pin off the grid asks for excepted, and no wire doubling back on itself"),
    ("lead-straight", "every wire leaves a pin's tip along the pin, straight, for a grid before it bends; the half cell a pin off the grid asks for stays as whole-segments has it"),
    ("symbol-lead", "a rail or ground symbol or a flag stands at the end of a grid of its own straight wire, never on a run's corner or tee, on a run going on, or on a pin's tip with a wire leaving it; an upright symbol's lead is a riser, not the row it ends, but for one a grid out on its pin's stub with no room under it for a riser"),
    ("rail-end-up", "a three-pin part's end pin that hangs to a supply points up, the hang straight over it"),
    ("ref-under-row", "an amplifier hanging under its feedback row carries its reference over its value under the body, never between the row's text and the body"),
    ("pair", "two transistors joined at their tails, or the two halves of one dual on one supply, stand side by side the same way up, tails level; the tail, and the nets of an amplifier that servoes one of them, are wires"),
    ("amp-entry", "the row runs through an amplifier whose signal enters the input that carries no feedback (a non-inverting stage, a follower): its flag or the next section stands on its output's own row, never at the head of its feedback row"),
    ("inputs-one-column", "Every block: an amplifier's riser off one input and the drop off the other to its quiet net's symbol, going the other way, turn on one column"),
    ("made-rail", "a rail a divider makes on the sheet is one column: the part to its supply over the node, the parts to ground under it side by side, the rail's one symbol on the node"),
)
# the rules are held only on a tile that carries a signal path, until the
# library's other drawings are brought to them (the count is in docs/pin-blocks.md)
# no-overlap, text-clear, symbol-clear and whole-segments are held everywhere --
# the drawings they named are drawn right now, and the half-grid jog whole-segments read
# as a stub is the library's own pins.: junction-clear and wire-clear find nothing
# on any of the 64 validation circuits now, but nine of the curated test
# drawings still fail one or both, so the gate stays until those are drawn right:
# see docs/pin-blocks.md, for the list and the shapes
PATH_ONLY = ("junction-clear", "wire-clear")
RULE_SAYS = dict(RULES)

NOT_CHECKED = {
    "looks": "a drafter's look is a judgement, recorded in review.txt; `sch review --from` files it",
    "no-dot-on-rail-crossing": "the dot is KiCad's junction, written by kicad_out and absent from layout.json; a sheet-side check would read the .kicad_sch's junction list",
    "feedback-rows (derivation)": "the rows' order of placement is the placer's; only the outcome, one shared top row, is geometry",
    "bus-stepped-out-and-said-so": "'the build says so' is a report line of one build; the checker re-derives what holds the first column from the drawing instead",
}


@dataclass
class Finding:
    tile: str
    rule: str
    ok: bool
    what: str          # "R5 (J2.3)", "J2 left"
    say: str           # the evidence, coordinates in grids

    def line(self) -> str:
        return f"  {'ok  ' if self.ok else 'FAIL'}  {self.rule:<20} {self.what}: {self.say}"


@dataclass
class P:
    pin: tuple
    net: str
    kind: str
    x: float
    y: float
    angle: float = 0.0


@dataclass
class W:
    i: int
    net: str
    points: list
    end1: tuple
    end2: tuple


@dataclass
class Report:
    findings: list = field(default_factory=list)
    tiles: list = field(default_factory=list)          # (name, refs, drawn-by)
    notes: list = field(default_factory=list)

    def score(self) -> tuple[int, int, int]:
        """(rules met, rules applicable, tiles): a rule counts once per tile it reaches."""
        pairs: dict = {}
        for f in self.findings:
            pairs[(f.tile, f.rule)] = pairs.get((f.tile, f.rule), True) and f.ok
        return sum(1 for ok in pairs.values() if ok), len(pairs), len(self.tiles)

    def score_line(self) -> str:
        met, n, tiles = self.score()
        failed = sorted({(f.tile, f.rule) for f in self.findings if not f.ok})
        tail = "" if not failed else " (" + ", ".join(f"{r} on {t}" for t, r in failed) + ")"
        return f"pin blocks: {met} of {n} rules met on {tiles} tile{'s' if tiles != 1 else ''}{tail}"

    def lines(self) -> list[str]:
        out = []
        for name, refs, by in self.tiles:
            out.append(f"tile {name}: {' '.join(refs)}" + (f"  [{by}]" if by else ""))
            mine = [f for f in self.findings if f.tile == name]
            for rid, _say in RULES:
                for f in mine:
                    if f.rule == rid:
                        out.append(f.line())
            if not mine:
                out.append("  (no rule reaches this tile)")
        for n in self.notes:
            out.append(n)
        out.append(self.score_line())
        return out

    def json(self) -> dict:
        met, n, tiles = self.score()
        return {"tiles": [{"tile": t, "refs": r, "drawn": by} for t, r, by in self.tiles],
                "findings": [vars(f) for f in self.findings], "met": met, "applicable": n,
                "not_checked": NOT_CHECKED, "score": self.score_line()}

    def ok(self) -> bool:
        return all(f.ok for f in self.findings)


# --- the drawing as one view ----------------------------------------------------

class View:
    """A drawing: placements for the pin tips, ports by pin, wires with their
    ends; from a Layout the placer made (its wires and ports live), or one
    edit.load read off layout.json (kept_wires, saved_ports, pinned)."""

    def __init__(self, layout: Layout):
        self.layout = layout
        self.circuit = layout.circuit
        self.ports: dict = {}
        self.wires: list = []
        live = bool(getattr(layout, "wires", None)) or bool(getattr(layout, "ports", None))
        if live:
            by_id = {po.id: po for po in layout.ports}
            pin_of = {pid: tuple(pin) for pin, pid in layout.port_for.items()}
            for pin, pid in layout.port_for.items():
                po = by_id.get(pid)
                if po is not None:
                    self.ports[tuple(pin)] = P(tuple(pin), po.net, po.kind, po.x, po.y, po.angle)
            for i, w in enumerate(layout.wires):
                ends = []
                for e in (w.end1, w.end2):
                    if e[0] == "port":
                        ends.append(("port", *pin_of.get(e[1], (e[1], ""))))
                    else:
                        ends.append(tuple(e))
                self.wires.append(W(i, w.net, [tuple(p) for p in w.points], ends[0], ends[1]))
        else:
            for p in getattr(layout, "saved_ports", None) or []:
                self.ports[tuple(p["pin"])] = P(tuple(p["pin"]), p["net"], p["kind"], p["x"], p["y"], p.get("angle", 0.0))
            for pin, po in getattr(layout, "pinned", None) or []:
                if tuple(pin) not in self.ports and getattr(po, "x", None) is not None:
                    self.ports[tuple(pin)] = P(tuple(pin), po.net, po.kind, po.x, po.y, po.angle)
            for i, w in enumerate(getattr(layout, "kept_wires", None) or []):
                self.wires.append(W(i, w["net"], [tuple(p) for p in w["points"]], tuple(w["end1"]), tuple(w["end2"])))
        self.blocks = dict(getattr(layout, "blocks", None) or getattr(self.circuit, "blocks", None) or {})
        self.drawn = dict(getattr(layout, "drawn", None) or {})

    # -- geometry --
    def tip(self, ref, num):
        return self.layout.pin_tip(ref, num)

    def dir(self, ref, num):
        return self.layout.pin_dir(ref, num)

    def net(self, ref, num):
        return self.circuit.net_of(ref, num)

    def pins(self, ref):
        """The pins the drawing has: a stack is one drawn pin (sch/pinstack.py),
        so its other pads are not here. A connector's four VBUS pads are one
        tip with one wire on it, and the rules asked each pad for a wire of
        its own (usb-c-input)."""
        part = self.circuit.parts[ref]
        behind = {n for g in part.comp.symbol.stacks() for n in g[1:]}
        return [q.number for q in part.comp.symbol.pins if q.number not in behind]

    def part_rect(self, ref):
        from .place import part_rect
        return part_rect(self.layout, ref)

    def body_box(self, ref):
        """The placed body alone (no text), sheet mm: left, bottom, right, top."""
        from .place import body_extent
        part, pl = self.circuit.parts[ref], self.layout.placements[ref]
        x0, y0, x1, y1 = body_extent(part)
        pts = [self.layout.to_sheet(pl, x, y) for x in (x0, x1) for y in (y0, y1)]
        return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))

    def wires_at(self, pin) -> list:
        """The wires ending on this pin, their points turned to start at it."""
        out = []
        for w in self.wires:
            if w.end1 == ("pin", *pin):
                out.append((w, list(w.points)))
            elif w.end2 == ("pin", *pin):
                out.append((w, list(reversed(w.points))))
        return out

    def wire_to_port(self, pin):
        """The wire ending on this pin's own port, points from the pin side."""
        for w in self.wires:
            if w.end2 == ("port", *pin):
                return w, list(w.points)
            if w.end1 == ("port", *pin):
                return w, list(reversed(w.points))
        return None

    def joins_of(self, i: int) -> list:
        return [w for w in self.wires if ("wire", i) == tuple(w.end1[:2]) or ("wire", i) == tuple(w.end2[:2])]

    def flag_rect(self, po: P):
        """The flag's drawn box, sheet mm (edit.band_rect): a box lying on
        its run reaches its name's length along x, a tee standing off a
        bridged row reaches it along y."""
        from .edit import band_rect
        from .model import Port
        from .ports import BODY_DIR
        d = BODY_DIR["net"]
        c, s = math.cos(po.angle), math.sin(po.angle)
        body = (d[0] * c - d[1] * s, d[0] * s + d[1] * c)
        return band_rect(Port("", po.net, po.kind, po.x, po.y, po.angle), body)


def g(v: float) -> float:
    r = round(v / G, 2)
    return int(r) if r == int(r) else r


def at(x: float, y: float) -> str:
    return f"({g(x)}, {g(y)})"


def bends(pts) -> int:
    dirs = []
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        if abs(x1 - x2) < EPS and abs(y1 - y2) < EPS:
            continue
        dirs.append("h" if abs(y1 - y2) < EPS else "v" if abs(x1 - x2) < EPS else "d")
    return sum(1 for a, b in zip(dirs, dirs[1:]) if a != b) + 10 * dirs.count("d")


def same(a: float, b: float) -> bool:
    return abs(a - b) < EPS


def _on_segment(t, p, q) -> bool:
    """Whether point t lies on the level or upright segment p..q."""
    if same(p[0], q[0]) and same(t[0], p[0]):
        return min(p[1], q[1]) - EPS <= t[1] <= max(p[1], q[1]) + EPS
    if same(p[1], q[1]) and same(t[1], p[1]):
        return min(p[0], q[0]) - EPS <= t[0] <= max(p[0], q[0]) + EPS
    return False


# --- one tile ---------------------------------------------------------------------

class Tile:
    def __init__(self, view: View, name: str, refs: list):
        from . import blocks, templates as T
        self.v = view
        self.name = f"block-{name}"                      # the tile's name, as the pictures are named
        self.refs = [r for r in refs if r in view.layout.placements]
        self.out: list = []
        circuit = view.circuit
        self.sub, _boundary = blocks.sub_circuit(circuit, self.refs, name)
        # the nets a flag may name on this tile: the block's terminals and the nets leaving it
        self.boundary_nets = {n.name for p_ in _boundary for n in [circuit.net_of(*p_)] if n is not None}
        self.anchors = [r for r in self.refs if circuit.parts[r].kind in ("ic", "connector")]
        self.stand_in = None
        self.chain_block = self.chain_block_of()         # passives alone in one run from a rail to ground (pinblocks._chain_block)
        self.split = T.split_rails_block(self.sub, self.refs)     # a connector's + and - rails in, ground the middle
        self.made_block = None if (self.anchors or self.chain_block) else T.made_block(self.sub, self.refs)   # passives alone that are one made rail (pinblocks._made_block)
        # passives alone between two rows, or a divider led out to a flag: drawn by their own shape
        # (pinblocks._ladder_block, _divider_block), no part standing in for a chip
        self.own_shape = not self.anchors and not self.chain_block and not self.made_block and (
            T.ladder_block(self.sub, self.refs) is not None or T.divider_block(self.sub, self.refs) is not None)
        # ... or a network between flags drawn as rows (pinblocks._net_block): its flags end
        # rows, no hang's foot
        self.net_shape = not self.anchors and not self.chain_block and not self.made_block and \
            not self.own_shape and T.net_block(self.sub, self.refs) is not None
        self.own_shape = self.own_shape or self.net_shape
        # ... or a module fed through two rows (pinblocks._feed_block): its choke and module stand in the
        # rows, no anchor's sides
        if self.anchors and T.feed_block(self.sub, self.refs) is not None:
            self.own_shape, self.anchors = True, []
        if not self.anchors and not self.chain_block and not self.made_block and not self.own_shape:
            # passives alone: the part that stood in for the chip (pinblocks._stand_in)
            passives = [circuit.parts[r] for r in self.refs if circuit.parts[r].kind == "passive"]
            if len(passives) > 1:
                import copy
                anchor = copy.copy(T.stand_in(passives, circuit))  # the placer's own choice (templates.stand_in)
                anchor.kind = "ic"
                sub = copy.copy(self.sub)
                sub.parts = {r: (anchor if r == anchor.ref else p) for r, p in self.sub.parts.items()}
                self.sub = sub
                self.stand_in = anchor.ref
                self.anchors = [anchor.ref]
        self.survey = T.survey(self.sub)                 # passive -> (template, anchor pin)
        # a transformer into an amplifier's two inputs (pinblocks._input_transformer) is its own
        # figure left of the amplifier, no template of the amplifier's sides (a `draw T1 bridge`
        # line written while it went loose read it as a bridge across the inputs)
        xf = T.input_transformer(self.sub, self.refs) if self.anchors else None
        if xf is not None:
            self.survey.pop(xf["t"], None)
        self.T = T
        # a rail a divider makes is one column of its own (made-rail), on a tile with a
        # signal path or without one (as the placer draws it): its parts are no
        # anchor's, and no template of theirs is asked of them
        self.made = ({self.made_block[0]: self.made_block[1]} if self.made_block
                     else T.made_rails(self.sub))
        self.made_parts = {m["up"][0] for m in self.made.values()} | {d[0] for m in self.made.values() for d in m["down"]}
        for r in self.made_parts:
            self.survey[r] = (T.LOOSE, None)
        # a cap drawn apart (`bypass apart`) stands in the caps' own row under the
        # tile (pinblocks._stand_apart): no pin's template, read by bypass-apart alone
        from .pinblocks import _apart_caps
        self.apart = [r for r in _apart_caps(self.sub) if r in self.refs]
        for r in self.apart:
            self.survey[r] = (T.LOOSE, None)
        from .templates import clamps as _clamps, is_output_filter as _is_output_filter, out_rails as _out_rails, rail_name as _rail_name
        self.clamps = set(_clamps(self.sub)) if self.anchors else set()
        outs = _out_rails(self.sub)
        # what an output filter or an out rail draws its own way:
        # the rail's caps on the rail row, the inductor on the switch run, a
        # bootstrap cap on that run before it. The side templates leave them
        # alone; output-filter and own-symbol read them
        self.filter: set = set()
        switch_nets = set()
        # ... when the rail has a run of its own to stand them on: an output
        # filter's, or `_side`'s along the rail's pins on the chip. A rail
        # with neither has no run, its caps stand in the row over the block
        # like any bulk cap, and decoupling-row is what reads them
        drawn_out = T.filtered_rails(self.sub, self.survey) | {
            view.net(a, n).name for a in self.anchors for n in view.pins(a)
            if view.net(a, n) is not None and round(view.dir(a, n)[0]) != 0}
        for ref, (t, pin) in self.survey.items():
            if pin is None:
                continue
            if t == T.BYPASS and _rail_name(self.sub, ref) in outs and _rail_name(self.sub, ref) in drawn_out:
                self.filter.add(ref)
            elif t in (T.HANG_RAIL, T.HANG_GND, T.SERIES_HANG, T.SERIES_FLAG) and _is_output_filter(self.sub, ref, t, self.sub.net_of(*pin)):
                self.filter.add(ref)
                switch_nets.add(self.sub.net_of(*pin).name)
        for ref, (t, pin) in self.survey.items():
            if t == T.BRIDGE and T.is_bootstrap(self.sub, ref, switch_nets):
                self.filter.add(ref)             # the bootstrap cap, stood on the switch run (buck-ap63203): the placer's test
            elif t == T.BRIDGE and pin is not None and getattr(circuit.parts[pin[0]], "unit", 0):
                # a unit's feedback part: across its input and output, in the
                # rows over or under the unit (docs/pin-blocks.md, the op amp's
                # feedback row); the loop wire climbs round the rail symbol
                body = view.body_box(pin[0])
                c = view.layout.placements[ref]
                if c.y > body[3] or c.y < body[1]:
                    self.filter.add(ref)
                    self.loops = getattr(self, "loops", set()) | {ref}
        # an op amp unit's feedback and input parts: the rows over the unit
        # (docs/pin-blocks.md, the op amp's feedback row), read off the unit
        # alone the way the placer reads them; the side templates leave them
        # alone and their nets' wires (the spines, the loop) are not held to
        # one bend
        self.network: set = set()
        self.network_nets: set = set()
        from .networks import network_parts as _network_parts
        # any chip the placer gives rows to, split or whole: a gain block's
        # feedback element over the unit (PHA-23LN+) is the same rows
        for a in self.anchors:
            if getattr(circuit.parts[a], "unit", 0) or circuit.parts[a].kind == "ic":
                try:
                    self.network |= _network_parts(self.sub, circuit.parts[a])
                except Exception:
                    pass
        self.filter |= self.network
        for ref in self.network:
            for q in view.pins(ref):
                n = self.sub.net_of(ref, q) if ref in self.sub.parts else None
                if n is not None and not n.power:
                    self.network_nets.add(n.name)
        self.row_caps: set = set()                # the decoupling row: a bulk cap, or one with no bypass line
        said = T.bypass_rules(self.sub)
        # a bulk cap on a rail the chip has a pin on takes a column on that pin's run,
        # beside the declared caps, and shares its symbol: it is no row cap
        self.bulk_columns = {r: (a, n) for a in self.anchors
                             for r, n in T.bulk_on_a_rail_pin(self.sub, a).items()}
        # .. but not on a side pin a declared cap's column already takes, unless its line
        # ends `beside`: the placer keeps that one in the row (pinblocks.bypass_columns), and
        # held to a column here it failed row-is-node and order-out (lmz23605-typical's C5)
        beside = T.bypass_beside(self.sub)
        for r, (a, n) in list(self.bulk_columns.items()):
            if r in beside or round(view.dir(a, n)[0]) == 0:
                continue
            if any(isinstance(p_, list) and (a, n) in p_ for c, p_ in said.items() if c != r):
                del self.bulk_columns[r]
        for ref, (t, pin) in self.survey.items():
            if ref in self.bulk_columns:
                continue
            if t == T.BYPASS and ref not in self.filter and (ref not in said or said[ref] == "bulk"):
                self.row_caps.add(ref)
            elif t == T.BYPASS and ref not in self.filter and pin is not None and pin[0] in self.anchors:
                # declared, but the placer sent it to the row (its pins on two sides, or
                # its column taken, and the build said so): held to the row's shape.
                # Not a cap declared on one top or bottom supply pin: that one tees off
                # the pin's own column and shares the pin's rail symbol, the shape the
                # procedure asks for (docs/pin-blocks.md: "A rail pin on the top
                # or bottom with a `bypass` cap"), which end-pin-column reads and
                # own-symbol passes. It stands over the body like a row cap, and that
                # was all this test looked at (pinblocks.end_bypass is the placer's
                # side of the same question)
                body = view.body_box(pin[0])
                # one drawn pin, however many of its stacked pads the line names (`bypass C1
                # U1.11 U1.12` on a TPS62130's VIN stack is one cap for both pads, one hang on
                # that column: "A cap a pad on a stacked supply pin")
                from . import pinstack
                named = said.get(ref) or ()
                drawn_ = {(r_, pinstack.drawn(self.sub.parts[r_], n_)) if r_ in self.sub.parts else (r_, n_)
                          for r_, n_ in named} if isinstance(named, list) else set(named)
                on_end = (len(drawn_) == 1 and round(view.dir(*pin)[0]) == 0
                          and (lambda n: n is not None and n.power)(self.sub.net_of(*pin))
                          and T.rail_name(self.sub, ref) not in T.out_rails(self.sub))
                if view.layout.placements[ref].y > body[3] and not on_end:
                    self.row_caps.add(ref)
        self.sides: dict = {}                            # (anchor, sgn) -> Side
        for a in self.anchors:
            for sgn in (-1, 1):
                s = Side(self, a, sgn)
                if s.rows:
                    self.sides[(a, sgn)] = s
        self.parts_of_side: dict = {k: [] for k in self.sides}
        self.ends: dict = {}                             # anchor -> {pin num: dy} for top/bottom pins with parts
        for ref, (t, pin) in self.survey.items():
            if pin is None or pin[0] not in self.anchors or ref == self.stand_in:
                continue
            if ref in self.filter or ref in self.row_caps or t == T.RAIL_RAIL:
                continue                         # not a side's column: the row above the block, or the filter's
            d = view.dir(*pin)
            if round(d[0]) != 0:
                key = (pin[0], round(d[0]))
                if key in self.parts_of_side:
                    self.parts_of_side[key].append(ref)
            elif pin[0] not in self.clamps:
                # under the pin that is drawn: a stack is one column with one
                # symbol, and a cap declared on a pad behind it (`bypass C2
                # U1.6` on an ATmega's VCC) is a part on that one column
                self.ends.setdefault(pin[0], {})[self.drawn_pin(*pin)] = 1 if d[1] > 0 else -1

    def chain_block_of(self) -> list:
        """templates.chain_blocks: passives alone, one chain or several side
        by side, each from a rail through its parts to ground -- the
        placer's own test. [chain, ...] or []."""
        from . import templates as T
        self.T = T
        return T.chain_blocks(self.sub, self.refs)

    # -- helpers --
    def say(self, rule: str, ok: bool, what: str, text: str) -> None:
        self.out.append(Finding(self.name, rule, ok, what, text))

    def kind(self, ref, num):
        return self.T.kind(self.sub.net_of(ref, num) if ref in self.sub.parts else self.v.net(ref, num))

    def anchor_of(self, ref: str):
        t, pin = self.survey.get(ref, (None, None))
        return pin

    def via(self, ref: str) -> list:
        return self.T.via_of(self.sub, ref)

    def chain(self, ref: str, pin) -> list:
        """[(part, near, far), ...] from this part on the pin's net out to a rail, or []."""
        from .templates import chain as _chain
        from .place import two_pins
        pnet = self.sub.net_of(*pin)
        a, b = two_pins(self.sub.parts[ref], self.sub)
        near = a if self.sub.net_of(ref, a.number) is pnet else b
        far = b if near is a else a
        return _chain(self.sub, pin[0], ref, near.number, far.number)

    def near_far(self, ref: str, pin):
        """The part's pin on the anchor pin's net (or on the net the part it
        follows leaves), and its other pin."""
        from .place import two_pins
        a, b = two_pins(self.sub.parts[ref], self.sub)
        via = self.via(ref)
        if via:
            prev = self.sub.parts[via[-1]]
            pa, pb = two_pins(prev, self.sub)
            # a Net is not hashable (tps61165-sepic-4-leds crashed here on D1 via C4): by identity
            nets = [self.sub.net_of(prev.ref, pa.number), self.sub.net_of(prev.ref, pb.number)]
            na = self.sub.net_of(ref, a.number)
            near = a if na is not None and any(na is n for n in nets) else b
        else:
            pnet = self.sub.net_of(*pin) if pin else None
            near = a if self.sub.net_of(ref, a.number) is pnet else b
        return near.number, (b if near is a else a).number

    def two_tips(self, ref: str) -> list:
        """The tips of the part's two wired pins (a tact switch has four)."""
        from .place import two_pins
        try:
            a, b = two_pins(self.sub.parts[ref], self.sub)
            return [self.v.tip(ref, a.number), self.v.tip(ref, b.number)]
        except Exception:
            return [self.v.tip(ref, n) for n in self.v.pins(ref)]

    def stands(self, ref: str) -> bool:
        tips = self.two_tips(ref)
        return len(tips) >= 2 and all(same(t[0], tips[0][0]) for t in tips)

    def lies(self, ref: str) -> bool:
        tips = self.two_tips(ref)
        return len(tips) >= 2 and all(same(t[1], tips[0][1]) for t in tips)

    def pot_across(self, ref: str, pin) -> tuple | None:
        """(the wiper's tip, the rail end's tip, the other end's tip, the rail end's number) of a pot
        hung by its wiper from the pin's row and drawn standing across it (Templates: A pot on its
        wiper): its two ends in one column, the wiper's tip on the row between them. None when it
        is no such pot, or drawn otherwise."""
        net = self.sub.net_of(*pin) if pin else None
        pw = self.T.pot_by_wiper(self.sub, self.sub.parts.get(ref), net)
        if pw is None and os.environ.get("SCH_POT_WIPER", "1") != "0":
            # a pot with neither end on a supply, standing across the row the same way: a divider's
            # leg with its wiper into an input (max6250-bipolar's RV2)
            pw = self.T.pot_by_wiper(self.sub, self.sub.parts.get(ref), net, any_ends=True)
        if pw is None:
            return None
        w, far, other = (self.v.tip(ref, q.number) for q in pw)
        if not same(far[0], other[0]) or not min(far[1], other[1]) - EPS < w[1] < max(far[1], other[1]) + EPS:
            return None
        return w, far, other, pw[1].number

    def run_to(self, ref: str, num: str):
        """The wire ending on this part pin, points oriented to end on it; None when bare."""
        for w, pts in self.v.wires_at((ref, num)):
            return w, list(reversed(pts))
        return None

    def drawn_pin(self, ref: str, num: str) -> str:
        """The number of the pin actually drawn where `ref.num` is: its
        stack's (sch/pinstack.py), or `num` when it stands alone."""
        from . import pinstack
        p = self.sub.parts.get(ref)
        return pinstack.drawn(p, num) if p is not None else num

    def own_symbol(self, ref: str, num: str):
        """(ok, text): the pin on a power net ends on a symbol of its own, or on
        a column whose symbol stands on the pin's x (a bypass column)."""
        po = self.v.ports.get((ref, num))
        tip = self.v.tip(ref, num)
        got = self.v.wire_to_port((ref, num))
        if po is not None and po.kind in ("vcc", "gnd") and got is not None:
            return True, f"its own {po.net} symbol at {at(po.x, po.y)}"
        runs = self.v.wires_at((ref, num))
        if not runs:
            return False, f"{ref}.{num} at {at(*tip)} has no wire"
        w, pts = runs[0]
        other = w.end2 if w.end1 == ("pin", ref, num) else w.end1
        if other[0] == "wire":
            j = next((x for x in self.v.wires if x.i == other[1]), None)
            # a `beside` cap's run tees off the cap's before it on the pin, which tees off
            # the first one's column: walk the tees back to the wire that ends on a port
            said_ = self.T.bypass_rules(self.sub).get(ref)
            seen = set()
            while j is not None and (isinstance(said_, list) or ref in getattr(self, "bulk_columns", {})) and j.i not in seen \
                    and not any(e[0] == "port" for e in (j.end1, j.end2)):
                seen.add(j.i)
                up = next((e for e in (j.end1, j.end2) if e[0] == "wire"), None)
                if up is None or not any(e[0] == "pin" and e[1] in self.T.bypass_rules(self.sub) for e in (j.end1, j.end2)):
                    break
                j = next((x for x in self.v.wires if x.i == up[1]), None) or j
            if j is not None:
                col = all(same(x, tip[0]) for x, _y in pts) and all(same(x, tip[0]) for x, _y in j.points)
                end = j.end2 if j.end2[0] == "port" else j.end1 if j.end1[0] == "port" else None
                if col and end is not None:
                    sym = self.v.ports.get(tuple(end[1:]))
                    if sym is not None and same(sym.x, tip[0]):
                        return True, f"the column's {sym.net} symbol at {at(sym.x, sym.y)}"
                # a cap declared on a chip's end pin tees off that pin's column and stands
                # under the pin's one rail symbol (pin-blocks.md): the symbol is the pair's.
                # .. and a line may name a pad behind the drawn pin (`bypass
                # C2 U1.6` on a stacked VCC): the pad is the board's, the
                # column is the drawn pin's
                said = self.T.bypass_rules(self.sub).get(ref)
                on = [] if not isinstance(said, list) else [(r_, self.drawn_pin(r_, n_)) for r_, n_ in said]
                if ref in getattr(self, "bulk_columns", {}):
                    a_, n_ = self.bulk_columns[ref]
                    on = on + [(a_, self.drawn_pin(a_, n_))]
                if end is not None and (end[1], self.drawn_pin(end[1], end[2])) in on:
                    sym = self.v.ports.get(tuple(end[1:]))
                    if sym is not None:
                        return True, f"tees onto {end[1]}.{end[2]}'s {sym.net} symbol at {at(sym.x, sym.y)}, the pin it is declared on"
                # a part between two rails lies beside the top of the column the anchor runs one
                # of them up, joined under that rail's one symbol (`beside_column`)
                got_ = self.beside_column(ref, num)
                if got_ is not None:
                    return True, got_
                # a part across an anchor's end pins (templates.across: a flyback diode) joins the supply's
                # node over the part on the top pin, under that part's one symbol (pinblocks._across)
                ac = self.T.across(self.sub, ref)
                if ac is not None and ac[6] == num and end is not None and tuple(end[1:]) == (ac[3], ac[4]):
                    sym = self.v.ports.get(tuple(end[1:]))
                    if sym is not None:
                        return True, f"stands across {ac[0]}.{ac[2]} and {ac[0]}.{ac[1]}, under {ac[3]}'s {sym.net} symbol at {at(sym.x, sym.y)}"
                # a cap under the end of a filter between two rails shares that end's one
                # symbol: the end is one node, as a made rail's is 
                # (pinblocks._rail_filter_block). Its own symbol over every cap was the
                # three islands rail-ferrite drew
                rf = self.T.rail_filter(self.sub, self.refs)
                if rf is not None and end is not None and end[1] == rf[0]:
                    for e_num, _name, caps in rf[1]:
                        if end[2] == e_num and any(c == ref and t == num for c, t, _g in caps):
                            sym = self.v.ports.get(tuple(end[1:]))
                            if sym is not None:
                                return True, f"under {rf[0]}.{e_num}'s {sym.net} symbol at {at(sym.x, sym.y)}, the filter's end it stands on"
                # a pot wired as a rheostat: its wiper strapped to its own end, which stands on
                # the symbol (pinblocks._pot_ground_tie): one two-terminal part, one symbol
                if end is not None and end[1] == ref and any(e == ("pin", ref, end[2]) for e in (j.end1, j.end2)):
                    sym = self.v.ports.get(tuple(end[1:]))
                    if sym is not None and sym.kind in ("vcc", "gnd"):
                        return True, f"strapped to {ref}.{end[2]}, its own end on the {sym.net} symbol at {at(sym.x, sym.y)}"
                whose = next((f"{e[1]}.{e[2]}" for e in (j.end1, j.end2) if e[0] == "pin"), f"wire {j.i}")
                return False, f"no {w.net} symbol of its own: its wire joins {whose}'s at {at(*pts[-1])}"
        if other[0] == "pin":
            # a bulk cap on its rail pin's own column shares that pin's symbol:
            # off a top or bottom pin its wire ends on the pin itself, not on the column
            if ref in getattr(self, "bulk_columns", {}):
                a_, n_ = self.bulk_columns[ref]
                if (other[1], self.drawn_pin(other[1], other[2])) == (a_, self.drawn_pin(a_, n_)):
                    sym = self.v.ports.get((a_, n_))
                    return True, (f"on {a_}.{n_}'s column, the rail pin it stands on"
                                  + (f", under its {sym.net} symbol at {at(sym.x, sym.y)}" if sym else ""))
            return False, f"no {w.net} symbol of its own: its wire ends on {other[1]}.{other[2]}"
        if other[0] == "port":
            # a bypass column: the column wire runs from the rail symbol pinned
            # on the chip's pin down through the rows to the cap's head
            sym = self.v.ports.get(tuple(other[1:]))
            if sym is not None and same(sym.x, tip[0]) and all(same(x, tip[0]) for x, _y in pts):
                return True, f"the column's {sym.net} symbol at {at(sym.x, sym.y)}"
            return False, f"no {w.net} symbol of its own: its wire ends on {other[1]}.{other[2]}'s symbol"
        return False, f"no {w.net} symbol of its own"

    def beside_column(self, ref: str, num: str):
        """A part between two rails, or the end part of a chain from rail to rail, whose
        end on `num` joins the column an anchor runs that rail up to its symbol: a top
        pin's column, or a side's run of the rail turned up (its bus), the join under the
        rail's one symbol, the part's end one straight level lead onto the column
        (pinblocks._rail_to_rail_on_column). The words for it, or None. A side's bus is a
        chain's reading too: usb-3v3's F1, on J1's VBUS_C run under its symbol, is the
        connector's supply going on through the fuse, not a hang that wants a symbol of
        its own."""
        if os.environ.get("SCH_R2R_COLUMN", "1") == "0" or self.survey.get(ref, (None, None))[0] != self.T.RAIL_RAIL:
            return None
        runs = self.v.wires_at((ref, num))
        if not runs:
            return None
        w, pts = runs[0]
        other = w.end2 if w.end1 == ("pin", ref, num) else w.end1
        if other[0] != "wire" or len(pts) != 2 or not same(pts[0][1], pts[1][1]):
            return None
        j = next((x for x in self.v.wires if x.i == other[1]), None)
        end = None if j is None else j.end2 if j.end2[0] == "port" else j.end1 if j.end1[0] == "port" else None
        if end is None or end[1] not in self.anchors:
            return None
        sym = self.v.ports.get(tuple(end[1:]))
        if sym is None or sym.kind != "vcc" or sym.net != w.net:
            return None
        jp = list(j.points) if j.end2[0] == "port" else list(reversed(j.points))
        x, y = pts[-1] if same(pts[-1][0], sym.x) else pts[0]
        if not same(x, sym.x) or sym.y <= y + EPS or len(jp) < 2 or not same(jp[-1][0], sym.x) or not same(jp[-2][0], sym.x):
            return None
        d_ = self.v.dir(end[1], end[2])
        at_ = self.v.tip(end[1], end[2])
        if round(d_[0]) == 0:
            # a top pin's column: straight up from the pin to its symbol
            if d_[1] <= 0 or not same(sym.x, at_[0]) or not all(same(x_, at_[0]) for x_, _y in jp):
                return None
            return f"beside the top of {end[1]}.{end[2]}'s column, under its {sym.net} symbol at {at(sym.x, sym.y)}"
        # a side's run: the join on the last leg, the one standing up to the symbol
        lo = min(q[1] for q in jp[-3:] if same(q[0], sym.x)) if len(jp) >= 3 else jp[-2][1]
        if y < lo - EPS:
            return None
        return f"beside the top of {end[1]}'s {sym.net} run, under its symbol at {at(sym.x, sym.y)}"

    def from_row(self, pts, row: float) -> bool:
        """A run reaches its part from the pin's row: one L whose level
        leg lies on the row, or a straight drop joined to the row by
        vertex (_one_run leaves one run per row), or a column passing
        through the row (a bypass cap's)."""
        pts = self.trim_lead(pts)
        return bends(pts) <= 1 and any(same(p[1], row) for p in pts)

    def trim_lead(self, pts) -> list:
        """The run without its lead into a sideways tip: a part standing in a column whose pin leaves
        its side (a tact switch) stands a grid or more in from the column, and the run turns off the
        column into the tip along the pin (lead-straight). That last leg is the pin's lead, not a
        bend of the run's reach."""
        pts = list(pts)
        for end in (-1, 0):
            if len(pts) < 3:
                break
            t, q, r = (pts[-1], pts[-2], pts[-3]) if end == -1 else (pts[0], pts[1], pts[2])
            k = abs(t[0] - q[0]) / G                     # a grid or more
            if not (same(t[1], q[1]) and k >= 1 - EPS and abs(k - round(k)) < EPS and same(q[0], r[0])):
                continue
            for (ref, num), _x in self._tip_at(t):
                if self.sub.parts[ref].kind in ("ic", "connector") or ref not in self.sub.parts:
                    continue
                d = self.v.dir(ref, num)
                if abs(d[1]) < EPS and (q[0] - t[0]) * d[0] > 0 and self.stands_sideways(ref):
                    pts = pts[:-1] if end == -1 else pts[1:]
                    break
        return pts

    def _tip_at(self, p) -> list:
        out = []
        for ref in self.refs:
            if ref not in self.sub.parts:
                continue
            for num in self.v.pins(ref):
                t = self.v.tip(ref, num)
                if same(t[0], p[0]) and same(t[1], p[1]):
                    out.append(((ref, num), t))
        return out

    def column_x(self, ref, num) -> float:
        """The column a pin's part stands in: its tip's x, or for a tact switch, whose tips stand in
        from the column along their pins (lead-straight), where the pin's lead ends: a grid or more
        out from the tip."""
        t, d = self.v.tip(ref, num), self.v.dir(ref, num)
        if not (abs(d[1]) < EPS and self.stands_sideways(ref)):
            return t[0]
        # the lead of a pin wired to another part says where the column is; a far pin's dogleg to
        # its own symbol does not (the symbol may stand out past the column to clear a label)
        for n in self.v.pins(ref):
            if self.v.net(ref, n) is None:
                continue
            tn = self.v.tip(ref, n)
            for _w, pts in self.v.wires_at((ref, n)):
                if len(pts) > 1 and same(pts[0][0], tn[0]) and same(pts[0][1], tn[1]) and same(pts[1][1], tn[1]):
                    k = (pts[1][0] - tn[0]) * d[0] / G
                    if k >= 1 - EPS and abs(k - round(k)) < EPS:
                        return pts[1][0]
        return t[0] + d[0] * G

    def stands_sideways(self, ref) -> bool:
        """A part whose wired pins point one way along its side (a tact switch's 1 and 3)."""
        dirs = {(round(self.v.dir(ref, n)[0]), round(self.v.dir(ref, n)[1])) for n in self.v.pins(ref)
                if self.v.net(ref, n) is not None}
        xs = {round(self.v.tip(ref, n)[0], 2) for n in self.v.pins(ref) if self.v.net(ref, n) is not None}
        return len(xs) == 1 and all(d[1] == 0 for d in dirs)

    # -- the rules --
    def run(self) -> list:
        self.link_nets = set(self.signal_path()[1])      # the path's links and its returns: a lane is two bends by rule
        self.power_symbols()
        self.flag_terminal()
        if self.chain_block:
            self.chain_column()
            self.own_symbols()
            self.lead_straight()
            self.symbol_lead()
            return self.out
        if self.made_block:
            self.made_rail()
            self.own_symbols()
            self.lead_straight()
            self.symbol_lead()
            return self.out
        if self.split:
            self.split_rails()
            for side in self.sides.values():
                self.connector_fan(side)
                self.one_bend(side)
            self.sheet_rules(force=True, shapes=False)     # the clear rules, held to this tile whole
            self._split_exception()
            return self.out
        for side in self.sides.values():
            self.ground_bus(side)
            self.rail_height(side)
            self.row_is_node(side)
            self.order_out(side)
            self.flag_column(side)
            self.one_bend(side)
            self.ugly_far_out(side)
            self.connector_fan(side)
        for a in self.anchors:
            self.ground_baseline(a)
            self.end_pin_columns(a)
            self.rail_row(a)
        self.own_symbols()
        self.column_bends()
        self.one_wire()
        self.bypass_columns()
        self.decoupling_row()
        self.bypass_apart()
        self.templates()
        self.twins()
        if not getattr(self, "net_shape", False):
            self.flag_anchor_hangs()
        elif os.environ.get("SCH_GROUND_HANGS", "1") != "0":
            self.net_grounds()
        self.feedback_rows()
        self.sheet_rules()
        return self.out

    # -- the rules: read off the whole tile, not a side --
    def signal_path(self):
        """(path, the nets that link or return along it), or ([], set())."""
        T = self.T
        owner = {r: (p[0] if p else None) for r, (_t, p) in self.survey.items()}
        paths = T.signal_paths(self.sub, self.survey, owner)
        if not paths:
            return [], set()
        from .networks import network_parts
        skip = {r for a in self.anchors if self.sub.parts[a].kind == "ic" for r in network_parts(self.sub, self.sub.parts[a])}
        nets = set()
        for path in paths:
            nets |= {l[6] for l in path}
            for c in T.return_chains(self.sub, path, skip=skip, more=T.beyond(self.sub, path)):
                nets |= {self.sub.net_of(*c["pin"]).name, c["net"]} | {nd["net"] for nd in c["nodes"]}
            nets |= {b["net"] for b in T.branches(self.sub, path)}
        return [l for p in paths for l in p], nets

    def near_riser(self) -> None:
        """A return off a transistor's end pin (the servo's feedback from an emitter) whose riser stands
        beyond the node, away from the return's far end, while the column two grids on the near side
        is clear of parts (WIRE_BESIDE from a standing one), text, symbols and other wires: round the
        outside of a part hanging from the node and its rail is a longer wire for no gain. A step and
        riser where the part hanging on the node's column could lift for one straight wire fails too.
        Read under path-wire, the returns' rule."""
        from .pinspace import WIRE_BESIDE
        v, T = self.v, self.T
        owner = {r: (p[0] if p else None) for r, (_t, p) in self.survey.items()}
        paths = T.signal_paths(self.sub, self.survey, owner)
        if not paths:
            return
        from .networks import network_parts
        skip = {r for a in self.anchors if self.sub.parts[a].kind == "ic" for r in network_parts(self.sub, self.sub.parts[a])}
        for path in paths:
            for c in T.return_chains(self.sub, path, skip=skip, more=T.beyond(self.sub, path)):
                src = tuple(c["src"])
                if not c["parts"] or src[0] not in self.refs or round(v.dir(*src)[0]) != 0:
                    continue
                last, _n, lfar = c["parts"][-1]
                got = v.wires_at((last, lfar))
                what = f"{', '.join(p[0] for p in c['parts'])} ({src[0]}.{src[1]} to {c['pin'][0]}.{c['pin'][1]})"
                straight = next((pts for w_, pts in got if w_.net == c["net"] and len(pts) == 2
                                 and same(pts[0][1], pts[1][1]) and same(pts[1][0], v.tip(*src)[0])), None)
                if straight is not None:
                    self.say("path-wire", True, what, f"one straight wire onto the node's column at {at(*straight[1])}")
                    continue
                w = next(((w_, pts) for w_, pts in got if w_.net == c["net"] and len(pts) >= 3), None)
                if w is None:
                    continue
                w_, pts = w
                node, corner = pts[-1], pts[-2]
                if abs(node[1] - corner[1]) > 1e-6 or abs(node[0] - v.tip(*src)[0]) > 1e-6:
                    continue                     # not a riser stepping onto the node's own column
                dest_x = v.tip(*c["pin"])[0]
                sgn = 1 if dest_x > node[0] else -1
                if (corner[0] - node[0]) * sgn > 0:
                    lift = self.could_lift(src, pts[0][1], w_)
                    if lift:
                        self.say("path-wire", False, what, f"steps and rises onto the node at {at(*node)} where {lift} could lift "
                                 f"for one straight wire at y={g(pts[0][1])}")
                    else:
                        self.say("path-wire", True, what, f"rises at x={g(corner[0])}, on the near side of the node at x={g(node[0])}")
                    continue
                xn, yt = node[0] + sgn * 2 * G, node[1]
                lane = pts[1][1] if len(pts) >= 4 else pts[0][1]
                lo, hi = min(yt, lane), max(yt, lane)
                held = None
                for ref in v.layout.placements:
                    part = self.sub.parts.get(ref) or v.circuit.parts[ref]
                    if len(part.comp.symbol.pins) == 2:
                        a_, b_ = (v.tip(ref, q) for q in v.pins(ref))
                        if same(a_[0], b_[0]) and abs(a_[0] - xn) < WIRE_BESIDE * G - EPS and min(a_[1], b_[1]) < hi and max(a_[1], b_[1]) > lo:
                            held = ref; break
                    r = v.part_rect(ref)
                    if r[0] - G / 2 < xn < r[2] + G / 2 and r[1] < hi and r[3] > lo:
                        held = ref; break
                if held is None:
                    for pin, po in v.ports.items():
                        if abs(po.x - xn) < G and lo - G < po.y < hi + G:
                            held = f"{pin[0]}.{pin[1]}'s {po.net}"; break
                if held is None:
                    for o in v.wires:
                        if o is w_:
                            continue
                        for a, b in zip(o.points, o.points[1:]):
                            if same(a[0], b[0]) and abs(a[0] - xn) < G - EPS and min(a[1], b[1]) < hi and max(a[1], b[1]) > lo \
                                    and not (o.net == w_.net and same(a[0], node[0])):
                                held = f"a {o.net} wire"; break
                            if same(a[1], b[1]) and min(a[0], b[0]) < xn < max(a[0], b[0]) and lo < a[1] < hi:
                                held = f"a {o.net} wire"; break
                        if held:
                            break
                if held is None:
                    self.say("path-wire", False, what, f"rises at x={g(corner[0])}, beyond the node at x={g(node[0])}, "
                             f"while the near column x={g(xn)} is clear")
                else:
                    self.say("path-wire", True, what, f"rises beyond the node: the near column x={g(xn)} is held by {held}")

    def return_overshoot(self) -> None:
        """A return off an amplifier's output whose wire runs past the node it comes back to and turns
        back to it, a U, while the node's own column from the lane is clear: it rises from that
        column instead (expo-rail's R13 ran past C2's node at U1B's output and came back left). Read
        under path-wire, the returns' rule."""
        v, T = self.v, self.T
        owner = {r: (p[0] if p else None) for r, (_t, p) in self.survey.items()}
        paths = T.signal_paths(self.sub, self.survey, owner)
        if not paths:
            return
        from .networks import network_parts
        skip = {r for a in self.anchors if self.sub.parts[a].kind == "ic" for r in network_parts(self.sub, self.sub.parts[a])}
        for path in paths:
            for c in T.return_chains(self.sub, path, skip=skip, more=T.beyond(self.sub, path)):
                src = tuple(c["src"])
                if not c["parts"] or src[0] not in self.refs or T.amp_shape(self.sub.parts[src[0]]) is None:
                    continue
                last, _n, lfar = c["parts"][-1]
                w = next(((w_, pts) for w_, pts in v.wires_at((last, lfar)) if w_.net == c["net"]), None)
                if w is None:
                    continue
                w_, pts = w
                what = f"{', '.join(p[0] for p in c['parts'])} ({src[0]}.{src[1]} to {c['pin'][0]}.{c['pin'][1]})"
                segs = [(a, b) for a, b in zip(pts, pts[1:]) if not (same(a[0], b[0]) and same(a[1], b[1]))]
                turn = None
                for i, (a, b) in enumerate(segs):
                    if not same(a[1], b[1]):
                        continue
                    for a2, b2 in segs[i + 1:]:
                        if same(a2[1], b2[1]):
                            # into the output pin along its own direction is the pin's stub, not a U
                            stub = same(b2[0], v.tip(*src)[0]) and same(b2[1], v.tip(*src)[1]) \
                                and (a2[0] - b2[0]) * v.dir(*src)[0] > 0
                            if (b[0] - a[0]) * (b2[0] - a2[0]) < 0 and not stub:
                                turn = (a, b, a2, b2)
                            break
                    if turn:
                        break
                if turn is None:
                    self.say("path-wire", True, what, "comes back to its node without running past it")
                    continue
                a, b, a2, b2 = turn
                xb, lo, hi = b2[0], min(b[1], b2[1]), max(b[1], b2[1])
                # where it turns back it tees onto a row of its net that runs on past the turn (the
                # path's link on to the next section: lm13700-state-variable's R4 lands on the
                # BANDPASS row, which carries on to R7): the run back is that row, drawn anyway
                runs_on = os.environ.get("SCH_RETURN_ON_ROW", "1") != "0" and any(
                    o is not w_ and o.net == w_.net and any(same(p_[0], a2[0]) and same(p_[1], a2[1]) for p_ in o.points)
                    and any(same(p_[1], a2[1]) and (p_[0] - a2[0]) * (a2[0] - b2[0]) > EPS for p_ in o.points)
                    for o in v.wires)
                if runs_on:
                    self.say("path-wire", True, what, f"tees onto its row at x={g(a2[0])}, which runs on past it")
                    continue
                held = None
                for ref in v.layout.placements:
                    r = v.part_rect(ref)
                    if r[0] - G / 2 < xb < r[2] + G / 2 and r[1] < hi - EPS and r[3] > lo + EPS:
                        held = ref; break
                if held is None:
                    for pin, po in v.ports.items():
                        if abs(po.x - xb) < G and lo - EPS < po.y < hi + EPS:
                            held = f"{pin[0]}.{pin[1]}'s {po.net}"; break
                if held is None:
                    for o in v.wires:
                        if o is w_ or o.net == w_.net:
                            continue
                        for p0, p1 in zip(o.points, o.points[1:]):
                            if same(p0[1], p1[1]) and min(p0[0], p1[0]) - EPS < xb < max(p0[0], p1[0]) + EPS and lo + EPS < p0[1] < hi - EPS:
                                held = f"a {o.net} wire"; break
                        if held:
                            break
                if held is None:
                    self.say("path-wire", False, what, f"runs past its node at x={g(xb)} to x={g(b[0])} and back, "
                             f"while the node's own column is clear")
                else:
                    self.say("path-wire", True, what, f"runs past its node: the column x={g(xb)} is held by {held}")

    def node_off_spine(self) -> None:
        """An amplifier's output under a feedback part: a wire coming to the node from past the row
        joins it at the output spine's head, over the pin. Joined short of the head, between the part
        and the spine, the output ran out past that junction and turned back to it (expo-ss-3v3's R11
        onto SERVO beside C2). Read under path-wire, the returns' rule."""
        v, T = self.v, self.T
        by_i = {w.i: w for w in v.wires}
        for a in self.anchors:
            shape = T.amp_shape(self.sub.parts[a])
            if shape is None or a not in v.layout.placements:
                continue
            src = (a, shape[1])
            tip = v.tip(*src)
            for w, pts in v.wires_at(src):
                if len(pts) < 3 or not same(pts[0][1], pts[1][1]) or not same(pts[1][0], pts[2][0]):
                    continue                     # not out from the pin and up (or down) a spine
                xs, yh = pts[1][0], pts[2][1]
                up = yh > tip[1]
                for o in v.wires:
                    for e in (o.end1, o.end2):
                        if e[0] != "wire" or e[1] != w.i or o.net != w.net:
                            continue
                        jp = by_i[w.i].points[e[2] - 1]
                        if not same(jp[1], yh) or (jp[0] - xs) * v.dir(*src)[0] > -EPS:
                            continue             # on the head, or out past it where the line goes on
                        far = [q for q in o.points if not same(q[1], yh)]
                        if far and all((q[1] > yh) == up for q in far):
                            self.say("path-wire", False, f"{a}.{shape[1]}",
                                     f"{o.net} joins the output's node at x={g(jp[0])}, short of its spine's head at x={g(xs)}: "
                                     "the output runs past the junction and back")

    def could_lift(self, src, row: float, ret) -> str | None:
        """The part hanging on a transistor end pin's column, with its rail symbol, when lifting it until
        `row` crosses the column two grids short of its foot puts it on nothing: its name, else None
        (pinblocks._lift_hang, re-read off the drawing)."""
        v = self.v
        from .model import Port
        from .scene import item_bbox, port_item
        runs = [(w, pts) for w, pts in v.wires_at(src) if len(pts) >= 2 and same(pts[0][0], pts[-1][0])]
        if not runs:
            return None
        run, pts = runs[0]
        far = run.end2 if run.end1 == ("pin", *src) else run.end1
        if far[0] != "pin" or far[1] not in v.layout.placements:
            return None
        h, hn = far[1], far[2]
        part = self.sub.parts.get(h)
        if part is None or part.kind != "passive" or len(part.comp.symbol.pins) != 2:
            return None
        ho = next(q for q in v.pins(h) if q != hn)
        po = v.ports.get((h, ho))
        if po is None or po.kind not in ("vcc", "gnd"):
            return None
        tip, foot = v.tip(*src), v.tip(h, hn)
        up = foot[1] > tip[1]
        d = (row + 2 * G - foot[1]) if up else (row - 2 * G - foot[1])
        if (d <= EPS) if up else (d >= -EPS):
            return None
        box = [v.part_rect(h), tuple(item_bbox(port_item(Port("", po.net, po.kind, po.x, po.y, po.angle)), pad=0.0))]
        x0, x1 = min(b[0] for b in box), max(b[2] for b in box)
        y0, y1 = min(b[1] for b in box), max(b[3] for b in box)
        y0, y1 = (y0, y1 + d) if up else (y0 + d, y1)
        clash = lambda r: r[0] < x1 + G / 2 and r[2] > x0 - G / 2 and r[1] < y1 + G / 2 and r[3] > y0 - G / 2
        if any(r_ not in (h, src[0]) and clash(v.part_rect(r_)) for r_ in v.layout.placements):
            return None
        if any(p_ != (h, ho) and clash(tuple(item_bbox(port_item(Port("", q.net, q.kind, q.x, q.y, q.angle)), pad=0.0)))
               for p_, q in v.ports.items()):
            return None
        for w in v.wires:
            if w is run or w is ret or any(e[0] in ("pin", "port") and e[1] == h for e in (w.end1, w.end2)):
                continue
            for a, b in zip(w.points, w.points[1:]):
                if clash((min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))):
                    return None
        return h

    def rail_end_up(self) -> None:
        v = self.v
        for a in self.anchors:
            part = self.sub.parts[a]
            live = [q.number for q in self.T.live_terminals(self.sub, part)]
            if part.kind != "ic" or len(live) != 3:
                continue
            ends = {round(v.dir(a, n)[1]): n for n in live if round(v.dir(a, n)[0]) == 0}
            if set(ends) != {1, -1}:
                continue
            up, dn = ends[1], ends[-1]
            def h(n, k):
                # hangs to the rail, or sits on it
                net = v.net(a, n)
                return self.T.hangs_to(self.sub, a, n, k) or (net.power and self.T.kind_at(self.sub, a, n, net) == k)
            if h(up, "vcc") and not h(dn, "vcc"):
                self.say("rail-end-up", True, a, f"{a}.{up} goes to its supply and points up")
            elif h(dn, "vcc") and not h(up, "vcc") and not self.T.hangs_to(self.sub, a, dn, "gnd"):
                self.say("rail-end-up", False, a, f"{a}.{dn} goes to its supply and points down: the hang turns back up in a U")
            def gnd(n):
                # ground itself, not a reference drawn downward
                net = v.net(a, n)
                return self.T.hangs_to(self.sub, a, n, "gnd", real=True) or \
                    (net.power and self.T.kind_at(self.sub, a, n, net) == "gnd" and not getattr(net, "reference", ""))
            if h(up, "vcc") or h(dn, "vcc"):
                pass
            elif gnd(dn) and not gnd(up):
                self.say("rail-end-up", True, a, f"{a}.{dn} goes to ground and points down")
            elif gnd(up) and not gnd(dn):
                self.say("rail-end-up", False, a, f"{a}.{up} goes to ground and points up: the hang turns back down in a U")

    def pair(self) -> None:
        """Two transistors joined at their tails, or the two halves of a dual on one supply
        (`templates.pairs`), and the amplifier that servoes one at its tail or its base
        (`templates.servo`): drawn as one figure, never as islands behind flags."""
        v, T = self.v, self.T
        terms = getattr(self.sub, "terminals", None) or {}
        mine = set(self.refs)
        def flags(name):
            return [po for pin, po in v.ports.items() if pin[0] in mine and po.net == name and po.kind not in ("vcc", "gnd")]
        def wire(name, bad):
            net = next((n for n in self.sub.nets if n.name == name), None)
            if net is None or name in terms or any(r not in mine for r, _n in net.pins):
                return
            f = flags(name)
            if f:
                bad.append(f"{name} carries {len(f)} flag{'s' if len(f) > 1 else ''}")
        for a, a_tail, b, b_tail, name in T.pairs(self.sub):
            if a not in v.layout.placements or b not in v.layout.placements:
                continue
            bad = []
            if round(v.dir(a, a_tail)[1]) != round(v.dir(b, b_tail)[1]):
                bad.append(f"{a}.{a_tail} and {b}.{b_tail} point opposite ways")
            elif not same(v.tip(a, a_tail)[1], v.tip(b, b_tail)[1]):
                bad.append(f"the tails stand at y={g(v.tip(a, a_tail)[1])} and y={g(v.tip(b, b_tail)[1])}")
            wire(name, bad)
            for t in (a, b):
                sv = T.servo(self.sub, t)
                if sv is not None and sv[0] in v.layout.placements:
                    wire(sv[2], bad)
                    wire(sv[5], bad)
            on = f"{name} a wire" if not self.sub.net_of(a, a_tail).power else f"tails level on {name}"
            self.say("pair", not bad, f"{a}, {b}", f"{a} and {b} stand as a pair, {on}" if not bad else "; ".join(bad))

    def ref_under_row(self) -> None:
        """An amplifier with a feedback part lying over its body: the part's
        value stands between them, and a reference there read as its third line."""
        from .scene import marking_positions
        v = self.v
        for a in self.anchors:
            part = self.sub.parts[a]
            shape = self.T.amp_shape(part)
            if shape is None or a not in v.layout.placements:
                continue
            ins, out = shape
            on = v.net(a, out)
            in_nets = {v.net(a, n).name for n in ins if v.net(a, n) is not None and not v.net(a, n).power}
            if on is None or on.power:
                continue
            pl = v.layout.placements[a]
            over = []
            for r in self.refs:
                p = self.sub.parts[r]
                if p.kind != "passive" or len(p.comp.symbol.pins) != 2 or r not in v.layout.placements:
                    continue
                nets = {v.net(r, q.number).name for q in p.comp.symbol.pins if v.net(r, q.number) is not None}
                if on.name in nets and nets & in_nets and len(nets) == 2 and v.layout.placements[r].y > pl.y + G:
                    over.append(r)
            if not over:
                continue
            (_rx, ry, _rh), _val = marking_positions(part.comp, pl.angle, pl.hflip, pl.text_side)
            self.say("ref-under-row", ry < 0, a, f"{a} hangs under {', '.join(sorted(over))} and its reference stands "
                     + ("under the body with its value" if ry < 0 else f"over the body, under {sorted(over)[0]}'s text"))

    def amp_entry(self) -> None:
        """A unit the signal runs through (`templates.amp_entry`: "through",
        "follower"): what its output goes on to, its flag or the entry of
        the next section of the path, stands on the output pin's own row."""
        v, T = self.v, self.T
        path, _nets = self.signal_path()
        for a in self.anchors:
            how = T.amp_entry(self.sub, a)
            if how not in ("through", "follower") or a not in v.layout.placements:
                continue
            out = T.amp_shape(self.sub.parts[a])[1]
            ty = v.tip(a, out)[1]
            onward = []
            po = v.ports.get((a, out))
            if po is not None:
                onward.append((f"its flag {po.net}", po.y))
            for la, _lp, lb, lb_pin, ls, ls_far, _name in path:
                if la != a:
                    continue
                if ls and ls in v.layout.placements:
                    near = next(q.number for q in self.sub.parts[ls].comp.symbol.pins if q.number != ls_far)
                    onward.append((f"{ls}.{near}", v.tip(ls, near)[1]))
                elif not ls and lb in v.layout.placements:
                    onward.append((f"{lb_pin[0]}.{lb_pin[1]}", v.tip(*lb_pin)[1]))
            if not onward:
                continue
            off = [f"{what} at y={g(y)}" for what, y in onward if not same(y, ty)]
            kind = "the signal enters its other input" if how == "through" else "a follower"
            self.say("amp-entry", not off, a, f"{a} ({kind}): the line leaves on {a}.{out}'s row, y={g(ty)}" if not off
                     else f"{a} ({kind}): {'; '.join(off)} stands off its output's row, y={g(ty)}")

    def input_turns(self, a: str, num: str) -> dict:
        """{the way off the row: the columns}, for the wires of this input pin's own net that
        leave its row -- up (+1) to a feedback row, a summing spine or a return's lane, down
        (-1) to a quiet net's symbol, or the other way about on a unit turned over. The column
        is the x the wire turns on, out from the tip; the run along the row is not a turn."""
        v = self.v
        net = v.net(a, num)
        sgn = round(v.dir(a, num)[0])
        if net is None or not sgn:
            return {}                            # a top or bottom pin has no column
        tx, ty = v.tip(a, num)
        ways: dict = {}
        for w in v.wires:
            if w.net != net.name:
                continue
            for p, q in zip(w.points, w.points[1:]):
                if not same(p[0], q[0]) or sgn * (p[0] - tx) <= EPS:
                    continue
                lo, hi = min(p[1], q[1]), max(p[1], q[1])
                if same(lo, ty) and not same(hi, ty):
                    ways.setdefault(1, set()).add(round(p[0], 2))
                elif same(hi, ty) and not same(lo, ty):
                    ways.setdefault(-1, set()).add(round(p[0], 2))
        return ways

    def inputs_one_column(self) -> None:
        """Every block: an amplifier's two inputs turn on one column. Where one input's wire
        leaves its row one way -- the riser to a feedback row, a summing spine or a return's
        lane -- and the other input's leaves the other way, down (or up) to its quiet net's own
        symbol, the two stand on one column and read as one vertical line. Two wires that go
        the same way cannot share a column and are not read here."""
        if os.environ.get("SCH_INPUTS_ONE_COLUMN", "1") == "0":
            return
        v, bad, seen = self.v, [], []
        for a_ in self.anchors:
            part = self.sub.parts.get(a_)
            shape = self.T.amp_shape(part) if part is not None else None
            if shape is None or a_ not in v.layout.placements:
                continue
            ins, out_pin = sorted(shape[0]), shape[1]
            out_net = v.net(a_, out_pin)
            turns = {n_: self.input_turns(a_, n_) for n_ in ins}
            for i_, n_ in enumerate(ins):
                for m_ in ins[i_ + 1:]:
                    # A unity-gain follower whose output is a quiet reference (e.g. `reference VREF down`)
                    # ties its inverting input directly to its own output loop, not down to a quiet symbol.
                    quiet = [k for k in (n_, m_)
                             if v.net(a_, k) is not None and v.net(a_, k).power and v.net(a_, k) is not out_net]
                    if len(quiet) != 1:
                        continue                 # both quiet, or neither: no riser and drop to line up
                    q_, s_ = quiet[0], n_ if quiet[0] == m_ else m_
                    for way in (1, -1):
                        drop, rise = turns[q_].get(way), turns[s_].get(-way)
                        if not drop or not rise:
                            continue
                        # the drop has to go away from the signal input, not back over it
                        if way * (v.tip(a_, q_)[1] - v.tip(a_, s_)[1]) < -EPS:
                            continue
                        what = f"{a_}.{s_} and {a_}.{q_}"
                        if drop & rise:
                            seen.append(f"{what} on x={g(min(drop & rise))}")
                        else:
                            bad.append(f"{what}: {v.net(a_, s_).name} turns at x=" + ", ".join(str(g(x)) for x in sorted(rise))
                                       + f" and the {v.net(a_, q_).name} drop at x=" + ", ".join(str(g(x)) for x in sorted(drop)))
        if not seen and not bad:
            return
        self.say("inputs-one-column", not bad, "an amplifier's inputs", "; ".join(bad) if bad else
                 "the riser and the drop turn on one column: " + ", ".join(seen))

    def bypass_apart(self) -> None:
        """The caps drawn apart (`bypass apart`, a line ending `apart`;
        pinblocks._stand_apart): each upright, its rail pin up into its own
        rail symbol and its ground pin down into its own ground, wired to
        nothing else (the supply pin keeps its rail symbol alone); all of the
        tile's in one row, grounds on one baseline, left to right in the
        order of their lines, under every other part of the tile."""
        v = self.v
        caps = [c for c in self.apart if c in v.layout.placements]
        if not caps:
            return
        # under every part but the housekeeping cells (a chip with every pin on a rail
        # or on no net, a supply unit), whose row the caps run on in
        house = self.T.housekeeping_cells(self.sub, [r for r in self.refs if r not in caps])
        others = [r for r in self.refs if r not in caps and r not in house]
        floor = min((v.body_box(r)[1] for r in others), default=None)
        grounds = {}
        for c in caps:
            bad = []
            pins = v.pins(c)
            ups = [n for n in pins if self.kind(c, n) == "vcc"]
            dns = [n for n in pins if self.kind(c, n) == "gnd"]
            if len(ups) != 1 or len(dns) != 1:
                continue
            up, dn = ups[0], dns[0]
            tu, td = v.tip(c, up), v.tip(c, dn)
            if not same(tu[0], td[0]) or not tu[1] > td[1]:
                bad.append(f"{c} does not stand with its rail pin up")
            for num, sgn, what in ((up, 1, "rail"), (dn, -1, "ground")):
                po = v.ports.get((c, num))
                t = v.tip(c, num)
                if po is None or po.net != self.sub.net_of(c, num).name:
                    bad.append(f"{c}.{num} has no {what} symbol of its own")
                elif sgn > 0 and _neg_jog(self.sub, c, num, po, t):
                    pass                         # a negative rail on its jog beside the head, turned down (pinblocks._neg_head)
                elif not same(po.x, t[0]) or not (po.y - t[1]) * sgn > 0:
                    bad.append(f"{c}.{num}'s {what} symbol at {at(po.x, po.y)} is not straight {'over' if sgn > 0 else 'under'} it")
                if any(tuple(w.end1) != ("port", c, num) and tuple(w.end2) != ("port", c, num) for w, _p in v.wires_at((c, num))):
                    bad.append(f"{c}.{num} is wired to another pin: an apart cap's supply pin carries its rail symbol alone")
                if what == "ground" and po is not None:
                    grounds[c] = po.y
            if floor is not None and not tu[1] < floor:
                bad.append(f"{c} stands at y={g(tu[1])}, not under the tile's other parts, its housekeeping cells aside (their foot at y={g(floor)})")
            self.say("bypass-apart", not bad, c, "; ".join(bad) if bad else
                     f"{c} apart: its own rail symbol over it, its own ground under it, under the tile")
        if len(grounds) > 1:
            xs = [v.tip(c, v.pins(c)[0])[0] for c in caps if c in grounds]
            bad = []
            if len({round(y, 2) for y in grounds.values()}) > 1:
                bad.append("their grounds are not on one baseline: " + ", ".join(f"{c} y={g(y)}" for c, y in grounds.items()))
            if xs != sorted(xs):
                bad.append("they do not stand left to right in the order of their lines: " + ", ".join(c for c in caps if c in grounds))
            self.say("bypass-apart", not bad, "row", "; ".join(bad) if bad else
                     f"{', '.join(c for c in caps if c in grounds)} in one row, grounds level, in the order of their lines")

    def split_rails(self) -> None:
        """A connector's positive and negative rails in through a series part each, one cap a
        rail (Templates, Ground the middle; pinblocks._split_rails_block), as the author marked it up
        11/27: each part lies on its pin's row, the row ending on its cap's rail tip with the
        rail's one symbol there, +12V up and -12V straight down; the caps stacked in that one
        column between the rows, each standing from its node toward the other; the ground row
        between them, out from the connector's bus to where the caps meet; the bus running on
        down past the header to the one ground symbol under the negative row."""
        v = self.v
        import math as _m
        J = next(r for r in self.refs if self.sub.parts[r].kind == "connector")
        bad = []
        pos, neg = self.split
        xs = set()
        for r in (pos, neg):
            ref, row_y = r["part"], v.tip(J, r["pin"])[1]
            nt, ft = v.tip(ref, r["near"]), v.tip(ref, r["far"])
            if not (same(nt[1], row_y) and same(ft[1], row_y)):
                bad.append(f"{ref} does not lie on {J}.{r['pin']}'s row")
            c, c_rail, c_gnd = r["caps"][0]
            rt, gt = v.tip(c, c_rail), v.tip(c, c_gnd)
            xs |= {round(rt[0], 2), round(gt[0], 2)}
            if not same(rt[1], row_y):
                bad.append(f"{c}.{c_rail} is not on {r['rail']}'s node at the end of {ref}'s row")
            if (gt[1] > rt[1]) != r["neg"]:
                bad.append(f"{c} does not stand from {r['rail']}'s node toward ground")
            syms = [po for po in v.ports.values() if po.net == r["rail"]]
            if len(syms) != 1:
                bad.append(f"{len(syms)} {r['rail']} symbols, not one")
            else:
                po = syms[0]
                turned = abs(abs(getattr(po, "angle", 0.0)) - _m.pi) < 1e-3
                if not same(po.x, rt[0]):
                    bad.append(f"{r['rail']} at {at(po.x, po.y)} is not on its node's column")
                if r["neg"] and not (turned and po.y < row_y):
                    bad.append(f"{r['rail']} at {at(po.x, po.y)} does not point straight down under its node")
                if not r["neg"] and (turned or po.y < row_y):
                    bad.append(f"{r['rail']} at {at(po.x, po.y)} does not point up over its node")
        if len(xs) != 1:
            bad.append("the caps do not stand in one column")
        gsyms = [po for po in v.ports.values() if po.kind == "gnd"]
        yn = v.tip(J, neg["pin"])[1]
        if len(gsyms) != 1:
            bad.append(f"{len(gsyms)} ground symbols, not one")
        elif not gsyms[0].y < yn:
            bad.append(f"the ground symbol at {at(gsyms[0].x, gsyms[0].y)} does not stand under the header, on its bus")
        self.say("split-rails", not bad, J, "; ".join(bad) if bad else
                 f"{pos['part']} and {neg['part']} on their rows, the caps stacked between them in one column, "
                 f"ground the middle row, one symbol a rail and one ground under the header")

    def _split_exception(self) -> None:
        """the author's exception (11/27, Ground the middle): the stacked caps' tips stand on their
        nodes and on the ground row with less than the usual grid of lead. lead-straight and
        junction-clear leave those tips alone and hold everything else."""
        tips = set()
        for r in self.split:
            c, c_rail, c_gnd = r["caps"][0]
            tips |= {f"{c}.{c_rail} ", f"{c}.{c_gnd} "}
        for f in self.out:
            if f.ok or f.rule not in ("lead-straight", "junction-clear"):
                continue
            rest = [x for x in f.say.split("; ") if not any(x.startswith(t) for t in tips)]
            if not rest:
                f.ok = True
                f.say = "the stacked caps' tips on their nodes and the ground row, the author's exception (Ground the middle); the rest clear"
            else:
                f.say = "; ".join(rest)

    def made_rail(self) -> None:
        v = self.v
        for name, m in sorted(self.made.items()):
            up, _u_rail, u_node = m["up"]
            if up not in v.layout.placements or any(d[0] not in v.layout.placements for d in m["down"]):
                continue
            ut = v.tip(up, u_node)
            dts = [(d[0], v.tip(d[0], d[1])) for d in m["down"]]
            bad = []
            if self.made_block:
                # the whole tile is the made rail: a column when a tied shunt hangs under the feed
                # (pinblocks._draw_made_col), a row otherwise (pinblocks._draw_made_row)
                lt = v.tip(up, m["up"][1])
                shunt = bool(m.get("ties"))
                if shunt:
                    if not same(lt[0], ut[0]) or not lt[1] > ut[1] or not same(dts[0][1][0], ut[0]):
                        bad.append(f"{up} does not stand over the node with {dts[0][0]} under it in one column")
                    if len({round(t[1], 2) for _r, t in dts}) > 1 or not all(t[0] > ut[0] for _r, t in dts[1:]):
                        bad.append("the parts to ground do not hang from the node's row, the rest past the shunt")
                else:
                    if not same(lt[1], ut[1]) or not lt[0] < ut[0]:
                        bad.append(f"{up} does not lie on the row with its supply end on the left")
                    if len({round(t[1], 2) for _r, t in dts}) > 1 or not all(t[1] < ut[1] and t[0] > ut[0] for _r, t in dts):
                        bad.append("the parts to ground do not hang from the row past the part: " + ", ".join(f"{r} at {at(*t)}" for r, t in dts))
                pins = {(up, u_node)} | {(d[0], d[1]) for d in m["down"]}
                syms = [po for pin, po in v.ports.items() if pin in pins and po.net == name]
                sup = v.ports.get((up, m["up"][1]))
                if len(syms) != 1:
                    bad.append(f"{len(syms)} {name} symbols on its node, not one")
                else:
                    if len(dts) > 1 and not same(syms[0].x, dts[-1][1][0]) or len(dts) == 1 and shunt and not syms[0].x > ut[0]:
                        bad.append(f"the {name} symbol at x={g(syms[0].x)} does not stand over {dts[-1][0]} at x={g(dts[-1][1][0])}")
                    if sup is not None and not same(sup.y, syms[0].y):
                        bad.append(f"the supply's symbol and the {name} symbol are not on one row")
                grounds = [v.ports.get((d[0], d[2])) for d in m["down"]]
                if None not in grounds and len({round(po.y, 2) for po in grounds}) > 1:
                    bad.append("the grounds are not on one baseline")
                self.say("made-rail", not bad, name, "; ".join(bad) if bad else
                         (f"{up} over {dts[0][0]} in one column, " if shunt else f"{up} on the row, {', '.join(r for r, _t in dts)} under it, ")
                         + f"the {name} symbol over {dts[-1][0]}, grounds level")
                continue
            if not same(dts[0][1][0], ut[0]):
                bad.append(f"not one column: {up} at x={g(ut[0])}, {dts[0][0]} at x={g(dts[0][1][0])}")
            if not (v.tip(up, m["up"][1])[1] > ut[1] > dts[0][1][1]):
                bad.append(f"{up} does not stand over the node with {dts[0][0]} under it")
            if len({round(t[1], 2) for _r, t in dts}) > 1:
                bad.append("the parts to ground do not hang from one row: " + ", ".join(f"{r} y={g(t[1])}" for r, t in dts))
            pins = {(up, u_node)} | {(d[0], d[1]) for d in m["down"]}
            syms = [po for pin, po in v.ports.items() if pin in pins and po.net == name]
            if len(syms) != 1:
                bad.append(f"{len(syms)} {name} symbols on its node, not one")
            self.say("made-rail", not bad, name, "; ".join(bad) if bad else
                     f"{up} over {', '.join(r for r, _t in dts)} in one column at x={g(ut[0])}, one {name} symbol at {at(syms[0].x, syms[0].y)}")

    def tile_wires(self) -> list:
        """The wires ending on this tile's pins or ports, and the wires that join them."""
        v, mine = self.v, set(self.refs)
        wires = [w for w in v.wires if any(e[0] in ("pin", "port") and e[1] in mine for e in (w.end1, w.end2))]
        seen_i = {w.i for w in wires}
        grew = True
        while grew:
            grew = False
            for w in v.wires:
                if w.i not in seen_i and any(e[0] == "wire" and e[1] in seen_i for e in (w.end1, w.end2)):
                    wires.append(w); seen_i.add(w.i); grew = True
        return wires

    def lead_straight(self, wires=None) -> None:
        v, mine = self.v, set(self.refs)
        wires = self.tile_wires() if wires is None else wires
        # lead-straight: a wire leaves a pin's tip along the pin for a grid before it
        # bends -- a corner standing on the tip is neither a junction (junction-clear)
        # nor a short segment (whole-segments), and the drafters signed 105 of them.
        # The half cell a pin off the grid asks for stays as whole-segments has it
        bad, n_e = [], 0
        # a run passing straight through a tip, split there into two wires each ending on the
        # pin, is the tee the datasheet draws (Templates: Bridge between the rows, and across
        # two end pins), not a corner: its two first legs leave the tip opposite ways
        through = set()
        if os.environ.get("SCH_LEAD_THROUGH", "1") != "0":
            legs: dict = {}
            for w in v.wires:
                for end, pts in ((w.end1, w.points), (w.end2, w.points[::-1])):
                    if end[0] == "pin" and len(pts) >= 2:
                        legs.setdefault((end[1], end[2]), []).append((pts[0], pts[1]))
            for key, ls in legs.items():
                if len(ls) == 2:
                    (a1, b1), (a2, b2) = ls
                    d1 = (b1[0] - a1[0], b1[1] - a1[1])
                    d2 = (b2[0] - a2[0], b2[1] - a2[1])
                    if abs(a1[0] - a2[0]) + abs(a1[1] - a2[1]) < EPS and abs(d1[0] * d2[1] - d1[1] * d2[0]) < EPS \
                            and d1[0] * d2[0] + d1[1] * d2[1] < 0:
                        through.add(key)
        for w in wires:
            for end, pts in ((w.end1, w.points), (w.end2, w.points[::-1])):
                if end[0] != "pin" or end[1] not in mine or len(pts) < 2:
                    continue
                ref, num = end[1], end[2]
                if (ref, num) in through:
                    continue
                try:
                    t, d = v.tip(ref, num), v.dir(ref, num)
                except Exception:
                    continue
                a = pts[0]
                if abs(a[0] - t[0]) + abs(a[1] - t[1]) > EPS:
                    continue
                k = 1
                while k < len(pts) and abs(pts[k][0] - a[0]) + abs(pts[k][1] - a[1]) < EPS:
                    k += 1
                if k >= len(pts):
                    continue
                b = pts[k]
                n_e += 1
                L = abs(b[0] - a[0]) + abs(b[1] - a[1])
                along = ((b[0] - a[0]) * d[0] + (b[1] - a[1]) * d[1]) / L
                if along < 1 - 1e-3:
                    bad.append(f"{ref}.{num} ({w.net}) turns on its tip at {at(*t)}" if abs(along) < 1e-3
                               else f"{ref}.{num} ({w.net}) runs back over its pin at {at(*t)}")
                    continue
                if k < len(pts) - 1 and L < G / 2 - EPS:
                    bad.append(f"{ref}.{num} ({w.net}) bends {g(L)} from its tip at {at(*t)}")
        self.say("lead-straight", not bad, "pin leads", "; ".join(bad[:8]) + (f"; and {len(bad) - 8} more" if len(bad) > 8 else "")
                 if bad else f"{n_e} wire ends on pins, each leaving along its pin a grid before it bends")

    def symbol_lead(self) -> None:
        """symbol-lead: a rail or ground symbol, or a flag, stands on the end of a lead
        of its own, a grid or more of straight wire from the corner, tee or pin tip
        before it -- never on a row's corner, a tee or a run going on past it (the
        SYS and 5V symbols on U2's VIN and VOUT row ends, battery-5v-bq2407x).
        A symbol with no wire on it at all is another rule's."""
        v, mine = self.v, set(self.refs)
        rnd = lambda q: (round(q[0], 2), round(q[1], 2))
        segs_of: dict = {}
        for w in v.wires:
            for a, b in zip(w.points, w.points[1:]):
                if abs(a[0] - b[0]) + abs(a[1] - b[1]) > EPS:
                    segs_of.setdefault(w.net, []).append((rnd(a), rnd(b)))
        tips_of: dict = {}
        for ref in v.circuit.parts:
            try:
                nums = v.pins(ref)
            except Exception:
                continue
            for num in nums:
                n = v.net(ref, num)
                if n is None or ref not in v.layout.placements:
                    continue
                try:
                    tips_of.setdefault(n.name, set()).add(rnd(v.tip(ref, num)))
                except Exception:
                    continue

        def arms(p, segs):
            """The ways out of p along the net's wire: an end is one, a segment passing through two."""
            out = []
            for a, b in segs:
                if a == p:
                    out.append(b)
                elif b == p:
                    out.append(a)
                elif _on_segment(p, a, b):
                    out += [a, b]
            return out

        bad, n_s = [], 0
        for pin, po in sorted(v.ports.items()):
            if pin[0] not in mine:
                continue
            segs, tips = segs_of.get(po.net, []), tips_of.get(po.net, set())
            p = rnd((po.x, po.y))
            ways = arms(p, segs)
            if not ways:
                continue
            n_s += 1
            word = f"the {po.net} {'symbol' if po.kind in ('vcc', 'gnd') else 'flag'} at {at(po.x, po.y)} ({pin[0]}.{pin[1]})"
            if p in tips:
                bad.append(f"{word} stands on a pin's tip, its wire leaving the tip")
                continue
            if len(ways) > 1:
                straight = len(ways) == 2 and (same(ways[0][0], ways[1][0]) or same(ways[0][1], ways[1][1]))
                bad.append(f"{word} stands on {'its run going on' if straight else 'a corner' if len(ways) == 2 else 'a tee'}")
                continue
            # the lead: straight from p through every point that is only a joint in a line
            q, prev, L = ways[0], p, 0.0
            d = (q[0] - p[0], q[1] - p[1])
            # a rail or ground symbol stands along its own lead: one standing up or down off the
            # end of a row is on the row, however long the row (dock-h503's 5V on U4's IN row;
            # the author, 9 December 2026: "the 5V rail is directly off its horizontal line").
            # The placer stands a made or out rail up its own riser (pinblocks._out_rail,
            # _draw_made_rails); SCH_SYMBOL_LEAD_ALONG=0 turns the check off
            if po.kind in ("vcc", "gnd") and os.environ.get("SCH_SYMBOL_LEAD_ALONG", "1") != "0":
                import math
                ang = float(getattr(po, "angle", 0.0) or 0.0)
                lying = abs(math.sin(ang)) > 0.5
                # ... but a symbol a grid out on a pin's own stub, another net's wire nearer under
                # it (over a rail) than a riser and the symbol take, has no room for the riser
                # and stands on the stub's end: a transformer's centre tap between its
                # secondary's rows (pinblocks._input_transformer)
                way = -1 if (po.kind == "gnd") != (math.cos(ang) < -0.5) else 1
                tight = (not lying and q in tips and same(abs(q[0] - p[0]), G) and any(
                    net != po.net and min(a[0], b[0]) <= p[0] + G / 2 and max(a[0], b[0]) >= p[0] - G / 2
                    and min(way * a[1], way * b[1]) < way * p[1] + SYMBOL_RISER_ROOM * G + EPS
                    and max(way * a[1], way * b[1]) > way * p[1] + EPS
                    for net, ss in segs_of.items() for a, b in ss))
                if (abs(d[1]) > EPS) == lying and not tight:
                    bad.append(f"{word} stands {'across' if not lying else 'along'} the row it ends: "
                               f"no lead of its own {'up or down' if not lying else 'sideways'} to it")
                    continue
            while True:
                L += abs(q[0] - prev[0]) + abs(q[1] - prev[1])
                if q in tips:
                    break
                nxt = [r for r in arms(q, segs) if r != prev]
                if len(nxt) != 1:
                    break
                r = nxt[0]
                e = (r[0] - q[0], r[1] - q[1])
                if abs(d[0] * e[1] - d[1] * e[0]) > EPS or d[0] * e[0] + d[1] * e[1] <= 0:
                    break
                prev, q = q, r
            # a lead straight onto a pin's tip is lead-straight's: the half cell a pin off the
            # grid asks for stays as whole-segments has it
            if L < G - EPS and not (q in tips and L > G / 2 - EPS):
                bad.append(f"{word} has {g(L)} of lead before {'the pin tip' if q in tips else 'the run'} at {at(*q)}")
        if n_s:
            self.say("symbol-lead", not bad, "symbols and flags",
                     "; ".join(bad[:8]) + (f"; and {len(bad) - 8} more" if len(bad) > 8 else "") if bad
                     else f"{n_s} symbols and flags, each a grid or more of its own lead off the run it ends")

    def sheet_rules(self, force: bool = False, shapes: bool = True) -> None:
        v = self.v
        if shapes:
            self.made_rail()
            self.rail_end_up()
            self.pair()
            self.ref_under_row()
            self.amp_entry()
            self.inputs_one_column()
            self.near_riser()
            self.return_overshoot()
            self.node_off_spine()
        path, path_nets = self.signal_path()
        # junction-clear and wire-clear are still held to a tile that carries a signal
        # path (PATH_ONLY, above); the other four of the set are held everywhere,
        #the drawings they named having been brought to them
        gated = bool(path) or force or os.environ.get("SCH_RULES_ALL") == "1"
        strict = True
        mine = set(self.refs)
        wires = [w for w in v.wires if any(e[0] in ("pin", "port") and e[1] in mine for e in (w.end1, w.end2))]
        seen_i = {w.i for w in wires}
        grew = True
        while grew:                              # and the wires that join them
            grew = False
            for w in v.wires:
                if w.i not in seen_i and any(e[0] == "wire" and e[1] in seen_i for e in (w.end1, w.end2)):
                    wires.append(w); seen_i.add(w.i); grew = True
        if strict:
            # junction-clear
            tips = {}
            for ref in self.refs:
                for num in v.pins(ref):
                    n = v.net(ref, num)
                    if n is not None:
                        t = v.tip(ref, num)
                        tips[(round(t[0], 2), round(t[1], 2))] = (ref, num, n.name)
            by_net: dict = {}
            for w in wires:
                by_net.setdefault(w.net, []).extend(zip(w.points, w.points[1:]))

            def bridge_tee(p, net, segs):
                # the tee a bridge's tip carries (Templates: Bridge between the rows, and
                # across two end pins, the same turned a quarter): a two-pin part, this tip
                # on its net's run going on both ways along one line, the other tip level
                # with it across that line, one straight lead from it to a join on its own
                # net. `clear` (check._across_runs) reads the same; SCH_CLEAR_END_BRIDGE=0
                # holds every tee on a tip as a junction, as before
                if os.environ.get("SCH_CLEAR_END_BRIDGE", "1") == "0":
                    return False
                ref, num, _n = tips[p]
                nums = list(v.pins(ref))
                if len(nums) != 2:
                    return False
                other = next(q for q in nums if q != num)
                n2 = v.net(ref, other)
                if n2 is None or n2.name == net:
                    return False
                t2 = v.tip(ref, other)
                t2 = (round(t2[0], 2), round(t2[1], 2))
                rnd = lambda q: (round(q[0], 2), round(q[1], 2))
                legs = []
                for a, b in segs:
                    a, b = rnd(a), rnd(b)
                    if a == p:
                        legs.append(b)
                    elif b == p:
                        legs.append(a)
                if len(legs) != 2:
                    return False
                # the run's axis: both legs along it, opposite ways, the other tip across it
                ax = 0 if same(legs[0][1], p[1]) and same(legs[1][1], p[1]) else \
                    1 if same(legs[0][0], p[0]) and same(legs[1][0], p[0]) else None
                if ax is None or (legs[0][ax] - p[ax]) * (legs[1][ax] - p[ax]) >= 0:
                    return False
                if not same(t2[ax], p[ax]):
                    return False
                segs2 = by_net.get(n2.name, ())
                ends = lambda q: sum(1 for a, b in segs2 for e in (rnd(a), rnd(b)) if e == q)
                for a, b in segs2:
                    a, b = rnd(a), rnd(b)
                    for e, far in ((a, b), (b, a)):
                        if e == t2 and same(far[ax], t2[ax]) and far != t2 and ends(far) >= 3:
                            return True
                return False
            bad, n_j, loop_bad = [], 0, []
            loop_nets = set() if os.environ.get("SCH_LOOP_JUNCTIONS", "1") == "0" else \
                {n.name for a in self.anchors for n in self.sub.nets if not n.power and self._follower_loop(a, n)}
            for net, segs in sorted(by_net.items()):
                pts = {(round(p[0], 2), round(p[1], 2)) for a, b in segs for p in (a, b)}
                def arms(p):
                    k = 0
                    for a, b in segs:
                        a, b = (round(a[0], 2), round(a[1], 2)), (round(b[0], 2), round(b[1], 2))
                        if p in (a, b):
                            k += 1
                        elif (same(a[0], b[0]) and same(p[0], a[0]) and min(a[1], b[1]) < p[1] < max(a[1], b[1])) or \
                                (same(a[1], b[1]) and same(p[1], a[1]) and min(a[0], b[0]) < p[0] < max(a[0], b[0])):
                            k += 2
                    return k
                js = []
                for p in sorted(pts):
                    k = arms(p)
                    if p in tips and tips[p][2] == net:
                        if k >= 2 and not bridge_tee(p, net, segs):
                            bad.append(f"{tips[p][0]}.{tips[p][1]} {at(*p)} carries a junction on its tip")
                    elif k >= 3:
                        js.append(p)
                n_j += len(js)
                for p in js:
                    for t, (ref, num, tn) in tips.items():
                        d = abs(t[0] - p[0]) + abs(t[1] - p[1])
                        if tn == net and (same(t[0], p[0]) or same(t[1], p[1])) and d < G - EPS:
                            bad.append(f"the {net} junction at {at(*p)} is {g(d)} from {ref}.{num}'s tip")
                # two junctions on one line closer than two grids are the drawing's when
                # each is a pin's own join -- the line meets that pin's row (a bus) or its
                # column (a row). A ground bus whose pins stand a grid apart can put them
                # nowhere else, and the pins' pitch is not the placer's to change
                xs_ = {t[0] for t, (_r, _n, tn) in tips.items() if tn == net}
                ys_ = {t[1] for t, (_r, _n, tn) in tips.items() if tn == net}
                near_ = lambda v, vs: any(same(v, w_) for w_ in vs)
                for i, p in enumerate(js):
                    for q in js[i + 1:]:
                        d = abs(q[0] - p[0]) + abs(q[1] - p[1])
                        if net in loop_nets and not (same(q[0], p[0]) or same(q[1], p[1])) and d < 2 * G - EPS:
                            # off one line, a grid and a half across: the loop's tee and a flag's
                            # joined half a grid down the hang (tlv9152-thermal-protection) read as
                            # the same two dots
                            loop_bad.append(f"two {net} junctions {g(d)} apart at {at(*p)} and {at(*q)}: a follower's loop lands on the hang's own tee or two grids from it")
                            continue
                        if not ((same(q[0], p[0]) or same(q[1], p[1])) and d < 2 * G - EPS):
                            continue
                        if same(q[0], p[0]) and near_(p[1], ys_) and near_(q[1], ys_):
                            continue
                        if same(q[1], p[1]) and near_(p[0], xs_) and near_(q[0], xs_):
                            continue
                        bad.append(f"two {net} junctions {g(d)} apart at {at(*p)} and {at(*q)}")
                        if net in loop_nets:
                            loop_bad.append(f"two {net} junctions {g(d)} apart at {at(*p)} and {at(*q)}: a follower's loop lands on the hang's own tee or two grids from it")
            if gated:
                self.say("junction-clear", not bad, "junctions", "; ".join(bad) if bad else f"{n_j} junctions, each clear of pin ends and of the next")
            elif loop_nets:
                # a follower's tile carries no signal path, and its output's row is where the loop's
                # riser and a hang's drop stood a grid apart, two dots (lm324-unity-gain-test): held
                # there alone. SCH_LOOP_JUNCTIONS=0 off
                self.say("junction-clear", not loop_bad, f"loop {' '.join(sorted(loop_nets))}",
                         "; ".join(loop_bad) if loop_bad else "the follower's loop lands on its output's row clear of every other junction")
            # no-overlap, symbol-clear
            from .scene import item_rects
            from .place import part_item
            rects = {ref: item_rects(part_item(v.layout, ref)) for ref in self.refs}
            def hit(a, b, e=0.02):
                return a[0] < b[2] - e and b[0] < a[2] - e and a[1] < b[3] - e and b[1] < a[3] - e
            refs = sorted(rects)
            bad = [f"{ra} overlaps {rb}" for i, ra in enumerate(refs) for rb in refs[i + 1:]
                   if any(hit(a, b) for a in rects[ra] for b in rects[rb])]
            self.say("no-overlap", not bad, "parts", "; ".join(bad) if bad else f"{len(refs)} parts, none on another")
            # text-clear: beside is at one height; a row's text over the part under it is the rows' pitch
            from .scene import body_groups, item_text_rects
            bodies = {ref: [tuple(b) for b in body_groups(part_item(v.layout, ref))] for ref in self.refs}
            # on the measure the house's rows were spaced by: on KiCad's own (scene.text_w) a
            # decoupling row's '100nF' stands 0.9 mm from the next cap's body, under this
            # grid, and every row in the library would fail; the pitch is an open question
            texts = {ref: item_text_rects(part_item(v.layout, ref), legacy=True) for ref in self.refs}
            bad, n_t = [], 0
            for ra in refs:
                n_t += len(texts[ra])
                for rb in refs:
                    if ra == rb:
                        continue
                    gaps = [max(b[0] - t[2], t[0] - b[2]) for t in texts[ra] for b in bodies[rb]
                            if t[1] < b[3] - 0.25 * G and b[1] < t[3] - 0.25 * G]
                    if gaps and min(gaps) < G - 0.4 - EPS:       # a grid, less the text box's own margin and a hair
                        bad.append(f"{ra}'s text stands {g(max(min(gaps), 0.0))} from {rb}'s body")
            # and a part's own reference, value and rating off its own body: a lying inductor's
            # reference set on its bumps passed, read only against the parts beside it
            from .scene import MARK_H
            for ra in refs:
                it = part_item(v.layout, ra)
                pt = v.layout.circuit.parts[ra]
                marks = {s for s in (pt.base_ref or pt.ref, pt.text, pt.line2) if s}
                for t in it.texts:
                    if t.h < MARK_H - EPS or t.s not in marks:
                        continue                 # a pin's name or number, or the symbol's own words (an op amp's V+, a MOSFET's PMOS)
                    b = t.bbox()
                    tb = (b[0] - 0.2, b[1] - 0.2, b[2] + 0.2, b[3] + 0.2)
                    if any(hit(tb, bb) for bb in bodies[ra]):
                        bad.append(f"{ra}'s {t.s!r} stands on its own body")
            self.say("text-clear", not bad, "texts", "; ".join(bad[:8]) if bad else f"{n_t} texts, each a grid clear of the next part's body and off its own")
            bad = []
            from .scene import port_item
            from .model import Port
            stood = []
            for pin, po in sorted(v.ports.items()):
                if pin[0] not in mine:
                    continue
                # the symbol or box as the build's own invariant reads it (scene.port_item)
                frs = item_rects(port_item(Port("tmp", po.net, po.kind, po.x, po.y, po.angle)))
                word = f"the {po.net} {'symbol' if po.kind in ('vcc', 'gnd') else 'flag'} at {at(po.x, po.y)}"
                for ref in refs:
                    if any(hit(fr, b) for fr in frs for b in rects[ref]):
                        bad.append(f"{word} stands on {ref}")
                for word2, frs2 in stood:
                    if any(hit(a, b) for a in frs for b in frs2):
                        bad.append(f"{word} stands on {word2}")
                stood.append((word, frs))
            self.say("symbol-clear", not bad, "symbols and flags", "; ".join(bad) if bad else "none on a part")
            # wire-clear
            from .scene import item_text_rects
            from .pinspace import WIRE_BESIDE
            bad = []
            segs = [(w, a, b) for w in wires for a, b in zip(w.points, w.points[1:])
                    if abs(a[0] - b[0]) + abs(a[1] - b[1]) > EPS]
            def through(a, b, r, e=0.05):
                """The segment a-b, horizontal or vertical, passes inside the box r."""
                x0, x1, y0, y1 = min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])
                return x0 < r[2] - e and r[0] < x1 - e and y0 < r[3] - e and r[1] < y1 - e if (x1 - x0 > EPS and y1 - y0 > EPS) else \
                    (r[0] + e < x0 < r[2] - e and y0 < r[3] - e and r[1] + e < y1) if x1 - x0 <= EPS else \
                    (r[1] + e < y0 < r[3] - e and x0 < r[2] - e and r[0] + e < x1)
            said = set()
            through_bad = []
            for ref in refs:
                nums = list(v.pins(ref))
                tp = [v.tip(ref, n) for n in nums]
                for w, a, b in segs:
                    for r in item_text_rects(part_item(v.layout, ref)):
                        if through(a, b, r) and (ref, w.net, "t") not in said:
                            said.add((ref, w.net, "t"))
                            bad.append(f"{w.net} runs through {ref}'s text at {at((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)}")
                            # on the glyphs themselves, not the 0.2 mm margin item_text_rects pads them by
                            if through(a, b, (r[0] + 0.2, r[1] + 0.2, r[2] - 0.2, r[3] - 0.2), 0.0):
                                through_bad.append(bad[-1])
                if len(tp) != 2:
                    continue
                (px, py), (qx, qy) = tp
                vert = same(px, qx)
                if not vert and not same(py, qy):
                    continue
                lo, hi = (min(py, qy), max(py, qy)) if vert else (min(px, qx), max(px, qx))
                line = px if vert else py
                # a part lying on one amplifier pin's row beside the run of the next pin on that
                # side, the symbol's own pitch apart: an OTA's bias part under its output's run
                # (LM13700's pin 1 a grid under pin 5); the pins set the spacing, not the drawing
                pitch_rows: set = set()
                own_ = self.survey.get(ref, (None, None))[1]
                if not vert and own_ is not None and own_[0] in self.sub.parts and os.environ.get("SCH_PITCH_BESIDE", "1") != "0" \
                        and self.T.amp_shape(self.sub.parts[own_[0]]) is not None and same(v.tip(*own_)[1], line):
                    sd_ = round(v.dir(*own_)[0])
                    for n_ in v.pins(own_[0]):
                        net_ = v.net(own_[0], n_)
                        if n_ != own_[1] and net_ is not None and round(v.dir(own_[0], n_)[0]) == sd_ and sd_ != 0:
                            pitch_rows.add((round(v.tip(own_[0], n_)[1], 2), net_.name))
                for w, a, b in segs:
                    if (same(a[0], b[0]) != vert) or not (same(a[0], b[0]) or same(a[1], b[1])):
                        continue
                    s_at = a[0] if vert else a[1]
                    if (round(s_at, 2), w.net) in pitch_rows:
                        continue
                    s0, s1 = sorted((a[1], b[1]) if vert else (a[0], b[0]))
                    d = abs(s_at - line)
                    if EPS < d < WIRE_BESIDE * G - EPS and min(s1, hi) - max(s0, lo) > EPS and (ref, w.net) not in said:
                        said.add((ref, w.net))
                        bad.append(f"{w.net} runs {g(d)} beside {ref} at {at(s_at if vert else max(s0, lo), max(s0, lo) if vert else s_at)}")
            for pin, po in sorted(v.ports.items()):
                if pin[0] not in mine:
                    continue
                frs = item_rects(port_item(Port("tmp", po.net, po.kind, po.x, po.y, po.angle)))
                word = f"the {po.net} {'symbol' if po.kind in ('vcc', 'gnd') else 'flag'} at {at(po.x, po.y)}"
                for w, a, b in segs:
                    if w.net == po.net and any(abs(p[0] - po.x) + abs(p[1] - po.y) < EPS for p in (a, b)):
                        continue                 # its own wire, ending on it
                    if any(through(a, b, r) for r in frs) and (word, w.net) not in said:
                        said.add((word, w.net))
                        bad.append(f"{w.net} runs through {word}")
                        through_bad.append(bad[-1])
            # two inputs of one section, each with a wire standing off its row: never one column
            # (the filter's R13 return going up from pin 13 and R4/R5's going down from pin 14, a pin
            # pitch apart on one x, read as one wire: a drafter's look)
            for a_ in self.anchors:
                shape = self.T.amp_shape(self.sub.parts[a_])
                if shape is None:
                    continue
                cols_: dict = {}
                for n_ in sorted(shape[0]):
                    net_ = v.net(a_, n_)
                    if net_ is None or net_.power:
                        continue
                    ty = v.tip(a_, n_)[1]
                    for w, p, q in segs:
                        if w.net == net_.name and same(p[0], q[0]) and min(p[1], q[1]) - EPS <= ty <= max(p[1], q[1]) + EPS:
                            cols_.setdefault(round(p[0], 2), {})[net_.name] = n_
                for x_, nets_ in sorted(cols_.items()):
                    if len(nets_) > 1:
                        (na, pa), (nb, pb) = sorted(nets_.items())[:2]
                        bad.append(f"{na} off {a_}.{pa} and {nb} off {a_}.{pb} stand in one column at x={g(x_)}")
            if gated:
                self.say("wire-clear", not bad, "wires beside parts", "; ".join(bad[:8]) + (f"; and {len(bad) - 8} more" if len(bad) > 8 else "")
                         if bad else f"{len(segs)} segments, each two grids from a part beside it and off every text")
            elif os.environ.get("SCH_THROUGH_EVERYWHERE", "1") != "0":
                # a wire through a part's text or through a rail symbol or flag is held on every tile, a
                # path or none: the build's overlap line and the grade's collides read it on a supervisor's
                # value text (every LM3880 and TPS3702 block), and the drafter caught what the rules passed
                self.say("wire-clear", not through_bad, "wires through text or symbols",
                         "; ".join(through_bad[:8]) + (f"; and {len(through_bad) - 8} more" if len(through_bad) > 8 else "")
                         if through_bad else f"{len(segs)} segments, none through a text or a symbol")
            # whole-segments
            bad = []
            for w in wires:
                segs = list(zip(w.points, w.points[1:]))
                for a, b in segs:
                    d = abs(a[0] - b[0]) + abs(a[1] - b[1])
                    # the half cell is KiCad's own 50 mil and 762 symbols of the public
                    # library carry a pin an odd number of half cells from their origin
                    # (Every block): the jog onto such a pin's row is half a grid and is
                    # whole. Shorter than that is the finding
                    if EPS < d < G / 2 - EPS or (G / 2 + EPS < d < G - EPS):
                        bad.append(f"{w.net}: a segment {g(d)} long at {at(*a)}")
                for (a, b), (_b, c) in zip(segs, segs[1:]):
                    if (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]) < -1e-9:
                        bad.append(f"{w.net}: doubles back at {at(*b)}")
            self.say("whole-segments", not bad, "wires", "; ".join(bad[:8]) + (f"; and {len(bad) - 8} more" if len(bad) > 8 else "")
                     if bad else f"{len(wires)} wires, every segment a grid or more")
            self.lead_straight(wires)
            self.symbol_lead()
        if not path:
            return
        # path-wire
        terms = getattr(self.sub, "terminals", None) or {}
        full = {n.name: n for n in v.circuit.nets}
        bad, n_w = [], 0
        for name in sorted(path_nets):
            net = full.get(name)
            if net is None or name in terms or any(r not in mine for r, _n in net.pins):
                continue
            n_w += 1
            flags = [po for pin, po in v.ports.items() if pin[0] in mine and po.net == name and po.kind not in ("vcc", "gnd")]
            if flags:
                bad.append(f"{name} carries {len(flags)} flag{'s' if len(flags) > 1 else ''}, at " + ", ".join(at(po.x, po.y) for po in flags))
        # the wire into an op amp's summing node is in line with its feedback part: the
        # link leaves its source (a bare output pin, or the head of an op amp's output spine) on the
        # feedback row of the section it feeds, and a wire of the net lies along that row to the spine
        from .networks import unit_networks
        tops = {}
        for pa, pb, box, above, rows, _parts in unit_networks(v.layout):
            y_top = box[3] + max(rows) * G if above else box[1] - max(rows) * G
            tops[tuple(pa)] = tops[tuple(pb)] = y_top
        n_l = 0
        for a_, a_pin, b_, b_pin, s_, s_far, name in path:
            if s_ or tuple(b_pin) not in tops:
                continue
            n_l += 1
            y_row = tops[tuple(b_pin)]
            y_src = tops.get(tuple(a_pin), v.tip(*a_pin)[1])
            bx = v.tip(*b_pin)[0]
            along = any(w.net == name and same(p[1], y_row) and same(q[1], y_row) and min(p[0], q[0]) < bx - G
                        for w in v.wires for p, q in zip(w.points, w.points[1:]))
            if not same(y_src, y_row) or not along:
                bad.append(f"{name} leaves {a_}.{a_pin[1]} at y={g(y_src)} and reaches {b_}.{b_pin[1]} off its feedback row y={g(y_row)}")
        if n_w or n_l:
            self.say("path-wire", not bad, "the signal path", "; ".join(bad) if bad else
                     f"{n_w} nets on the path, all wires" + (f"; {n_l} in line with a feedback row" if n_l else ""))

    def chain_column(self) -> None:
        """led-kt0603r-3v3's shape: the parts in one column, rail above,
        ground below, straight wires between neighbours, a flag tapped off
        the column on a run (keys' BOOT)."""
        for chain in self.chain_block:
            self.one_chain_column(chain)
        if len(self.chain_block) > 1:
            self.chain_rows()

    def chain_rows(self) -> None:
        """Chains side by side: a column each, every top on one row and
        every ground on one baseline (KT-0603R's three strings)."""
        v = self.v
        tops = {round(v.tip(ch[0][0], ch[0][1])[1], 2) for ch in self.chain_block}
        cols = [round(v.tip(ch[0][0], ch[0][1])[0], 2) for ch in self.chain_block]
        grounds = {round(po.y, 2) for ch in self.chain_block
                   for po in [v.ports.get((ch[-1][0], ch[-1][2]))] if po is not None}
        bad = []
        if len(set(cols)) != len(cols):
            bad.append("two chains share a column")
        if len(tops) != 1:
            bad.append("the tops stand on " + ", ".join(str(g(y)) for y in sorted(tops)))
        if len(grounds) > 1:
            bad.append("the grounds stand on " + ", ".join(str(g(y)) for y in sorted(grounds)))
        names = ", ".join(" ".join(r for r, _n, _f in ch) for ch in self.chain_block)
        self.say("ground-baseline", not bad, f"{names} (chains side by side)",
                 "; ".join(bad) if bad else "a column each, tops on one row, grounds on one baseline")

    def one_chain_column(self, chain) -> None:
        v = self.v
        names = " ".join(r for r, _n, _f in chain)
        xs = {round(self.column_x(r, q), 2) for r, n, f in chain for q in (n, f)}
        if len(xs) != 1:                          # a switch drawn with its tips on the column, before the lead
            xs = {round(v.tip(r, q)[0], 2) for r, n, f in chain for q in (n, f)}
        bad = []
        # ... or one column stepping inside a part only: a switch through its
        # common and a throw a grid apart, the column going on from its lower pin
        stepped = len(xs) != 1 and all(abs(self.column_x(a[0], a[2]) - self.column_x(b[0], b[1])) < EPS
                                       for a, b in zip(chain, chain[1:]))
        if len(xs) != 1 and not stepped:
            bad.append("not one column: x=" + ", ".join(str(g(x)) for x in sorted(xs)))
        prev = None
        for r, n, f in chain:
            a, b = v.tip(r, n), v.tip(r, f)
            if b[1] >= a[1]:
                bad.append(f"{r} does not run downward from {r}.{n} to {r}.{f}")
            if prev is not None:
                between = next((w for w, _p in v.wires_at((r, n)) if ("pin", prev[0], prev[1]) in (w.end1, w.end2)), None)
                if between is None or bends(self.trim_lead(between.points)) > 0:
                    bad.append(f"the wire {prev[0]}.{prev[1]} to {r}.{n} is missing or bent")
            prev = (r, f)
        for (r, q), want in (((chain[0][0], chain[0][1]), "vcc"), ((chain[-1][0], chain[-1][2]), "gnd")):
            ok_sym, text = self.own_symbol(r, q)
            po = v.ports.get((r, q))
            if not ok_sym or po is None or po.kind != want:
                bad.append(f"{r}.{q}: " + (text if not ok_sym else f"a {po.kind} symbol where the chain's end wants {want}"))
        self.say("series-hang", not bad, f"{names} (chain block)", "; ".join(bad) if bad else (f"one column at x={g(next(iter(xs)))}, rail above, ground below" if len(xs) == 1
                     else "one column, stepping a grid inside "
                     + ", ".join(r for r, n, f in chain if abs(self.column_x(r, n) - self.column_x(r, f)) > EPS)
                     + ", rail above, ground below"))

    def power_symbols(self) -> None:
        bad, n = [], 0
        for pin, po in self.v.ports.items():
            if pin[0] not in self.refs:
                continue
            net = self.v.net(*pin)
            if net is None or not net.power:
                continue
            n += 1
            if po.kind not in ("vcc", "gnd"):
                bad.append(f"{pin[0]}.{pin[1]} {net.name} as a {po.kind} at {at(po.x, po.y)}")
        if not n:
            return
        if bad:
            self.say("power-symbols", False, "boxed power", "; ".join(bad))
        else:
            self.say("power-symbols", True, "power nets", f"{n} symbol{'s' if n != 1 else ''}, no box on a power net")

    def flag_terminal(self) -> None:
        """A flag inside a block names one of its terminals (a `flag` line) or a
        net that leaves it for another block. A box on any other net is a wire
        the drawing gave up on, two pieces of one net joined by name (pin-blocks.md,
        islands joined by flags: "never an end state")."""
        if os.environ.get("SCH_RULE_FLAG_TERMINAL", "1") == "0":
            return
        bad, n = [], 0
        for pin, po in self.v.ports.items():
            if pin[0] not in self.refs or po.kind != "net":
                continue
            net = self.v.net(*pin)
            if net is None or net.power:
                continue
            n += 1
            # a net between two anchors of the block keeps its boxes where the doc lets it
            # (a clamp beside its receptacle is a satellite; two inputs on one net stay their
            # flags on each chip): that is islands joined by flags' own exception, not this rule
            on_anchors = {r for r, _n in net.pins if r in self.refs and r in self.anchors}
            # and a box on a net with one piece in the tile joins nothing: it names the net
            if net.name not in self.boundary_nets and len(on_anchors) < 2 \
                    and len(self.pieces(next((m for m in self.sub.nets if m.name == net.name), net))) >= 2:
                bad.append(f"{po.net} at {at(po.x, po.y)} ({pin[0]}.{pin[1]}) is no terminal of the block and no net leaving it")
        # a net in two pieces inside the block, a piece of passives alone reaching the
        # anchors only by a box of its name (powerin-protected-rail's D2 and C2 behind
        # SRC and GATE boxes): a wire given up, whether or not the net leaves the block
        anchors = set(self.anchors)
        for name in sorted({po.net for pin, po in self.v.ports.items() if pin[0] in self.refs and po.kind == "net"}):
            net = next((m for m in self.sub.nets if m.name == name), None)
            if net is None or net.power or name in (getattr(self.sub, "terminals", None) or {}):
                continue                         # a `flag` line's terminal may wear its box where a part ends on it
            ps = self.pieces(net)
            held = [p_ for p_, _b in ps if any(r in anchors for r, _n in p_)]
            for pins, boxes in ps:
                if held and not any(r in anchors for r, _n in pins) and boxes:
                    bad.append(f"{name} joins {' '.join(f'{r}.{n_}' for r, n_ in sorted(pins))} to the anchors by a box, not a wire")
        if not n:
            return
        if bad:
            self.say("flag-terminal", False, "flags", "; ".join(bad) + ": inside one block a net is a wire")
        else:
            self.say("flag-terminal", True, "flags", f"{n} flag{'s' if n != 1 else ''}, each a terminal or a net leaving the block, no piece of a net joined by one")

    def ground_bus(self, side: "Side") -> None:
        from .place import kind_of_name
        v = self.v
        downs: dict = {}
        for num in side.rows:
            net = v.net(side.anchor, num)
            if self.T.kind(net) == "gnd":
                # a follower's own input on the rail its output makes is looped to that output, not
                # stood on the bus (pinblocks._follower_loop)
                if self.T.follower_out(self.sub, side.anchor, num):
                    continue
                # ... and the output itself carries the rail on along its row to its symbol: no bus
                if any(self.T.follower_out(self.sub, side.anchor, q) == num for q in v.pins(side.anchor)):
                    continue
                downs.setdefault(net.name, []).append(num)
        if not downs:
            return
        first = sorted(downs, key=lambda nm: (kind_of_name(nm) != "gnd", nm))[0]
        nums = sorted(downs[first], key=lambda n: side.rows[n])
        what = f"{side.anchor} {side.word}"
        xs, straight, missing = [], [], []
        for num in nums:
            runs = v.wires_at((side.anchor, num))
            if not runs:
                missing.append(num); continue
            w, pts = runs[0]
            if len(pts) < 2 or not same(pts[0][1], pts[1][1]):
                straight.append(f"{side.anchor}.{num} leaves its row at {at(*pts[0])}")
                continue
            xs.append(pts[1][0])
        if missing:
            self.say("ground-bus", False, what, f"no wire on {side.anchor}.{', '.join(missing)}")
            return
        if straight:
            self.say("ground-bus", False, what, "; ".join(straight))
            return
        if len({round(x, 2) for x in xs}) != 1:
            self.say("ground-bus", False, what, "the ground pins do not join one bus: runs end at x=" + ", ".join(str(g(x)) for x in sorted(set(xs))))
            return
        bus_x = xs[0]
        syms = [v.ports[(side.anchor, n)] for n in nums if (side.anchor, n) in v.ports and v.ports[(side.anchor, n)].kind == "gnd"]
        if not syms:
            # one bus two anchors share (two connectors facing, pinblocks._conn_pair_block): its one
            # symbol stands on the other's pin, under this side's rows on the bus's column
            low = min(side.rows[n] for n in nums)
            syms = [po for pin, po in v.ports.items() if pin[0] != side.anchor and po.kind == "gnd"
                    and po.net == first and same(po.x, bus_x) and po.y < low - EPS]
        if len(syms) != 1:
            self.say("ground-bus", False, what, f"{len(syms)} ground symbols on the bus's pins, not one: "
                     + ", ".join(at(s.x, s.y) for s in syms))
            return
        sym = syms[0]
        side.baseline = sym.y
        side.bus_x = bus_x
        if not same(sym.x, bus_x):
            self.say("ground-bus", False, what, f"the symbol at {at(sym.x, sym.y)} is off the bus at x={g(bus_x)}")
            return
        k = side.out(bus_x)
        note = ""
        if abs(k - GND_OUT) > 0.01:
            held = self.held(side, side.tip_x + side.sgn * GND_OUT * G, sym.y, max(side.rows[n] for n in nums), first)
            if held is None or k < GND_OUT:      # nearer than the first column is never a step out
                self.say("ground-bus", False, what, f"the bus stands {g(k * G)} past the tips at x={g(bus_x)} and nothing holds the first column, {GND_OUT:g} out")
                return
            note = f"; stepped out from {GND_OUT:g}: that column is held by {held}"
        self.say("ground-bus", True, what, f"bus {g(k * G)} past the tips at x={g(bus_x)}, pins {' '.join(nums)} straight over, "
                 f"one {first} symbol at {at(sym.x, sym.y)}{note}")

    def held(self, side: "Side", x: float, lo: float, hi: float, net: str):
        """What already holds column x between lo and hi (a wire of another net,
        a part, a flag), or None: pinblocks._ground_column's test, re-derived."""
        v = self.v
        for w in v.wires:
            if w.net == net:
                continue
            for (x1, y1), (x2, y2) in zip(w.points, w.points[1:]):
                if same(x1, x2) and same(x1, x) and min(y1, y2) <= hi + EPS and max(y1, y2) >= lo - EPS:
                    return f"a {w.net} wire"
        for ref in v.layout.placements:
            if ref == side.anchor:
                continue
            r = v.part_rect(ref)
            if r[0] - EPS <= x <= r[2] + EPS and r[1] <= hi and r[3] >= lo:
                return ref
        for pin, po in v.ports.items():
            if same(po.x, x) and lo - EPS <= po.y <= hi + EPS and pin[0] != side.anchor:
                return f"{pin[0]}.{pin[1]}'s {po.net} flag"
        return None

    def ground_baseline(self, anchor: str) -> None:
        v = self.v
        from .place import kind_of_name
        if anchor in self.clamps:
            return                               # a clamp hangs under its lines, its common to its own symbol
        body = v.body_box(anchor)
        mine = {r for r, (_t, p) in self.survey.items() if p is not None and p[0] == anchor and r not in self.filter and r not in self.row_caps
                and round(v.dir(*p)[0]) != 0}
        grounds = sorted({v.net(anchor, n).name for n in v.pins(anchor) if self.T.kind(v.net(anchor, n)) == "gnd"},
                         key=lambda nm: (kind_of_name(nm) != "gnd", nm))
        primary = grounds[0] if grounds else None
        side_pins = {n for n in v.pins(anchor) if round(v.dir(anchor, n)[0]) != 0}
        # an amplifier's own input on a reference (not ground itself) keeps its symbol by the pin: it is
        # the unit's reference, not a hang's ground, and dropped to a hang's baseline it trailed nine
        # grids of bare wire under the unit (voice-backend's VCA output stage)
        shape = self.T.amp_shape(self.sub.parts[anchor])
        if shape is not None and primary is not None and kind_of_name(primary) != "gnd":
            side_pins -= set(shape[0])
        syms = [(pin, po) for pin, po in v.ports.items() if po.kind == "gnd" and po.y < body[1] - EPS
                and (pin[0] in mine or (pin[0] == anchor and po.net == primary and pin[1] in side_pins))]
        if len(syms) < 2:
            return
        ys = sorted({round(po.y, 2) for _p, po in syms})
        if len(ys) == 1:
            self.say("ground-baseline", True, anchor, f"{len(syms)} ground symbols on y={g(ys[0])}: "
                     + ", ".join(f"{p[0]}.{p[1]}" for p, _po in syms))
        else:
            self.say("ground-baseline", False, anchor, "ground symbols on more than one line: "
                     + ", ".join(f"{p[0]}.{p[1]} at {at(po.x, po.y)}" for p, po in syms))

    def rail_height(self, side: "Side") -> None:
        v = self.v
        top = max(side.rows.values())
        syms = []
        # a pin a `rail NET on REF.PIN` line gives the symbol of a rail the block makes wears it
        # a grid over its own row: that rail is not bussed and its symbol makes no height
        from .templates import out_rails as _out_rails
        said = {p for p, nm in self.T.rails_said(self.sub).items() if nm in _out_rails(self.sub)}
        for num in side.rows:
            po = v.ports.get((side.anchor, num))
            if po is not None and po.kind == "vcc" and po.y > top + RAIL_ABOVE * G / 2 and (side.anchor, num) not in said:
                syms.append(((side.anchor, num), po))
        for ref in self.parts_of_side[(side.anchor, side.sgn)]:
            for num in v.pins(ref):
                po = v.ports.get((ref, num))
                if po is not None and po.kind == "vcc" and po.y > top + RAIL_ABOVE * G / 2 and side.out(po.x) > 0:
                    syms.append(((ref, num), po))
        if len(syms) < 2:
            return
        ys = sorted({round(po.y, 2) for _p, po in syms})
        what = f"{side.anchor} {side.word}"
        if len(ys) == 1:
            body = v.body_box(side.anchor)
            self.say("rail-height", True, what, f"{len(syms)} rail symbols at y={g(ys[0])} ({g(ys[0] - body[3])} over the body top): "
                     + ", ".join(f"{p[0]}.{p[1]}" for p, _po in syms))
        else:
            self.say("rail-height", False, what, "rail symbols at more than one height: "
                     + ", ".join(f"{p[0]}.{p[1]} {po.net} at {at(po.x, po.y)}" for p, po in syms))

    def rail_row(self, anchor: str) -> None:
        """A top pin's hang up to a rail stands its symbol on the row the sides' rail symbols of that
        net make over the chip (vco-fig33's R1 off U1B's bias pin beside R2 off its output)."""
        v = self.v
        side_syms: dict = {}
        for side in self.sides.values():
            if side.anchor != anchor:
                continue
            top = max(side.rows.values())
            for ref in self.parts_of_side[(side.anchor, side.sgn)]:
                for num in v.pins(ref):
                    po = v.ports.get((ref, num))
                    if po is not None and po.kind == "vcc" and po.y > top + RAIL_ABOVE * G / 2 and side.out(po.x) > 0:
                        side_syms.setdefault(po.net, []).append(((ref, num), po))
        for num, dy in self.ends.get(anchor, {}).items():
            if dy < 0:
                continue
            for r, (_t, p) in self.survey.items():
                if p is None or p[0] != anchor or self.drawn_pin(*p) != num or r not in self.refs:
                    continue
                if _t == self.T.RAIL_RAIL or r in self.filter or r in self.row_caps:
                    # a part lying between two rails stands its symbols by its
                    # own template (rail-to-rail), in the row over the block;
                    # it is not a hang off the top pin, and `ends` leaves it
                    # out for the same reason (an ATmega's ferrite)
                    continue
                for n in v.pins(r):
                    po = v.ports.get((r, n))
                    if po is None or po.kind != "vcc" or po.net not in side_syms:
                        continue
                    if self.T.foot_rail(self.sub, r) and po.y < v.tip(r, n)[1] - EPS:
                        continue                 # a declared cap's foot on another rail: turned down where a ground stands
                    what = f"{anchor}.{num} (top) {r}.{n}"
                    off = [(q, so) for q, so in side_syms[po.net] if not same(so.y, po.y)]
                    if off:
                        self.say("rail-height", False, what, f"its {po.net} symbol at {at(po.x, po.y)} is off the sides' rail row: "
                                 + ", ".join(f"{q[0]}.{q[1]} at {at(so.x, so.y)}" for q, so in off))
                    else:
                        self.say("rail-height", True, what, f"its {po.net} symbol at {at(po.x, po.y)} on the sides' rail row")
        # a bottom pin's hang standing back up beside the body to a rail the anchor's own top pin
        # sits on stands its symbol on that pin's row (g2rl-pwm-drive's D1 across the coil)
        body = v.body_box(anchor)
        tops = {}
        for num in v.pins(anchor):
            po = v.ports.get((anchor, num))
            if po is not None and po.kind == "vcc" and po.y > body[3] - 1e-6 and body[0] - 1e-6 <= po.x <= body[2] + 1e-6:
                tops.setdefault(po.net, []).append((num, po))
        for num, dy in self.ends.get(anchor, {}).items():
            if dy > 0 or not tops:
                continue
            for r, (_t, p) in self.survey.items():
                if p is None or p[0] != anchor or self.drawn_pin(*p) != num or r not in self.refs or r in self.filter:
                    continue
                for n in v.pins(r):
                    po = v.ports.get((r, n))
                    if po is None or po.kind != "vcc" or po.net not in tops or body[0] - 1e-6 <= po.x <= body[2] + 1e-6:
                        continue
                    what = f"{anchor}.{num} (bottom) {r}.{n}"
                    top_q, top_po = max(tops[po.net], key=lambda t: t[1].y)
                    if same(po.y, top_po.y):
                        self.say("rail-height", True, what, f"its {po.net} symbol at {at(po.x, po.y)} on {anchor}.{top_q}'s rail row")
                    else:
                        self.say("rail-height", False, what, f"its {po.net} symbol at {at(po.x, po.y)} is off the row of "
                                 f"{anchor}.{top_q}'s own {po.net} at {at(top_po.x, top_po.y)}")

    def own_symbols(self) -> None:
        v = self.v
        from .templates import out_rails as _out_rails
        outs = _out_rails(self.sub)
        for ref in self.refs:
            if self.sub.parts[ref].kind != "passive" or ref == self.stand_in:
                continue
            for num in v.pins(ref):
                net = v.net(ref, num)
                if net is None or not net.power or net.name in outs:
                    continue                     # a rail the block makes: one symbol over its row's last cap (output-filter)
                if ref in self.made_parts and net.name in self.made:
                    continue                     # a made rail's node: its one symbol is the column's (made-rail)
                ok, text = self.own_symbol(ref, num)
                self.say("own-symbol", ok, f"{ref}.{num}", text)

    def net_grounds(self) -> None:
        """A network between flags drawn as rows (pinblocks._net_block): every
        part to ground stands down off its row, its ground pin pointing down at
        its own symbol, and every ground symbol on one baseline. Drawn off a
        stand-in, a push-button lay on the row with its ground hooked out
        sideways and a cap stood in line under the other part, ground up
        (stm32l151-reset, stm32g0b1-dac-load): grade's face named it and these
        rules met it."""
        v = self.v
        ys = {}
        for ref in self.refs:
            if self.sub.parts[ref].kind != "passive":
                continue
            for num in v.pins(ref):
                net = v.net(ref, num)
                if net is None or not net.power or self.T.kind(net) != "gnd":
                    continue
                d, t, po = v.dir(ref, num), v.tip(ref, num), v.ports.get((ref, num))
                bad = []
                if round(d[1]) != -1:
                    way = {(1, 0): "right", (-1, 0): "left", (0, 1): "up"}.get((round(d[0]), round(d[1])), "aside")
                    bad.append(f"its {net.name} pin points {way}, not down at its symbol")
                if po is not None:
                    ys[(ref, num)] = po
                    if po.y > t[1] - EPS:
                        bad.append(f"its {net.name} symbol at {at(po.x, po.y)} is not under its tip")
                self.say("hang-to-ground", not bad, f"{ref}.{num}", "; ".join(bad) if bad else
                         f"stands down off its row to its {net.name} symbol" + (f" at {at(po.x, po.y)}" if po else ""))
        if len(ys) > 1:
            lines = sorted({round(po.y, 2) for po in ys.values()})
            self.say("ground-baseline", len(lines) == 1, "rows", f"{len(ys)} ground symbols on y={g(lines[0])}"
                     if len(lines) == 1 else "ground symbols on more than one line: "
                     + ", ".join(f"{p[0]}.{p[1]} at {at(po.x, po.y)}" for p, po in ys.items()))

    def teed(self, ref: str, near: str, y: float, row: float):
        """The x of a column of the near pin's net that runs from this
        part's row to the pin's row: the wires' vertical runs at one x,
        joined end to end, cover the whole way (half a grid of slack, for a
        chip pin off the grid). None when no column does."""
        net = self.v.net(ref, near)
        if net is None or abs(y - row) <= G + 1e-6:
            return None                          # within a grid of the row it is a part off its row, not a stack
        cols: dict = {}
        for w in self.v.wires:
            if w.net != net.name:
                continue
            for a, b in zip(w.points, w.points[1:]):
                if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) > 1e-6:
                    cols.setdefault(round(a[0], 2), []).append((min(a[1], b[1]), max(a[1], b[1])))
        lo, hi, slack = min(y, row), max(y, row), 0.51 * G      # the slack: the first of a stack may sit on a snapped row
        # a return's far part comes back by its riser to the line its source leaves on, which for an
        # op amp is the feedback row, not the pin's: the column from its own row toward the pin's is enough
        part_col = lambda a0, b0: (a0 <= y + slack and b0 >= y + 2 * G - slack) if row > y else (b0 >= y - slack and a0 <= y - 2 * G + slack)
        for x, spans in sorted(cols.items()):
            spans.sort()
            a0, b0 = spans[0]
            for a1, b1 in spans[1:]:
                if a1 <= b0 + 1e-6:
                    b0 = max(b0, b1)
                    continue
                if (a0 <= lo + slack and b0 >= hi - slack) or part_col(a0, b0):
                    return x
                a0, b0 = a1, b1
            if (a0 <= lo + slack and b0 >= hi - slack) or part_col(a0, b0):
                return x
        return None

    def row_is_node(self, side: "Side") -> None:
        v = self.v
        cols: dict = {}
        legs: list = []                          # (row, column x, way, part) of each part standing off a row
        for ref in self.parts_of_side[(side.anchor, side.sgn)]:
            t, pin = self.survey[ref]
            if self.via(ref) or t in (self.T.BRIDGE, self.T.RAIL_RAIL, self.T.LOOSE):
                continue
            row = side.rows[pin[1]]
            near, far = self.near_far(ref, pin)
            nt, ft = v.tip(ref, near), v.tip(ref, far)
            what = f"{ref} ({pin[0]}.{pin[1]})"
            pot = self.pot_across(ref, pin)
            if pot is not None:
                got = self.run_to(ref, near)
                if not same(pot[0][1], row) or got is None or not self.from_row(got[1], row):
                    self.say("row-is-node", False, what, f"stands across the row at x={g(pot[1][0])}, but its wiper's tip "
                             f"{at(*pot[0])} is not the end of the pin's row y={g(row)}")
                else:
                    self.say("row-is-node", True, what, f"stands across row y={g(row)} at x={g(pot[1][0])}, its wiper on the row")
                continue
            if self.stands(ref):
                got = self.run_to(ref, near)
                if got is None:
                    self.say("row-is-node", False, what, f"stands at x={g(nt[0])} with no run to {ref}.{near}")
                    continue
                w, pts = got
                if not self.from_row(pts, row):
                    self.say("row-is-node", False, what, f"stands at x={g(nt[0])}, but its run is off the pin's row y={g(row)}: "
                             + " ".join(at(*p) for p in pts))
                    continue
                up = ft[1] > row
                cols.setdefault(round(nt[0], 2), {"up": [], "down": []})["up" if up else "down"].append(ref)
                legs.append((row, round(self.column_x(ref, near), 2), "up" if up else "down", ref))
                self.say("row-is-node", True, what, f"{'up' if up else 'down'} off row y={g(row)} at x={g(nt[0])}, {g(side.out(nt[0]) * G)} out")
            elif self.lies(ref):
                if same(nt[1], row):
                    self.say("row-is-node", True, what, f"lies on row y={g(row)} from x={g(nt[0])} to {g(ft[0])}")
                else:
                    # an input stack or a return's lane (signal-loops): the part lies on a
                    # row of its own and its near end comes back to the pin's row by one column
                    tx = self.teed(ref, near, nt[1], row)
                    if tx is not None:
                        self.say("row-is-node", True, what, f"lies at y={g(nt[1])}, off the row, teed onto row y={g(row)} "
                                 f"by the column at x={g(tx)}: a stack or a return's lane")
                    else:
                        self.say("row-is-node", False, what, f"lies at y={g(nt[1])}, off the pin's row y={g(row)}")
            else:
                self.say("row-is-node", False, what, f"neither stands nor lies: tips {at(*nt)} {at(*ft)}")
        for x, d in cols.items():
            for way in ("up", "down"):
                if len(d[way]) > 1:
                    self.say("row-is-node", False, f"{side.anchor} {side.word} x={g(x)}",
                             f"two parts {way} in one column: {', '.join(d[way])}")
        # up, down, out: a column holds one part up and one down, so a part up off a
        # row and a part down off the same row, each alone in its column, share one
        # (powerin-protected-rail's R6 up to VPROT and R1 down to ground off Q1's gate
        # stood in two columns)
        if os.environ.get("SCH_RULE_UP_DOWN", "1") != "0":
            for row in sorted({l_[0] for l_ in legs}):
                lone = {"up": [], "down": []}
                for r_, x, way, ref in legs:
                    other = "down" if way == "up" else "up"
                    if same(r_, row) and not any(l2[1] == x and l2[2] == other for l2 in legs):
                        lone[way].append((x, ref))
                if lone["up"] and lone["down"]:
                    u, d_ = lone["up"][0], lone["down"][0]
                    self.say("row-is-node", False, f"{side.anchor} {side.word} y={g(row)}",
                             f"{u[1]} up at x={g(u[0])} and {d_[1]} down at x={g(d_[0])} off one row, each alone in "
                             "its column: a column holds one part up and one down (up, down, out)")

    def order_out(self, side: "Side") -> None:
        v = self.v
        a, sgn = side.anchor, side.sgn
        bus, inside, outside, bridge = [], [], [], []
        flown: list = []                         # (ref, at_pins) of each flying part that lies neither at its pins nor under the body
        rail_lines: list = []                    # (net, x) of each rail bus, for a part sharing its column
        sharing: set = set()                     # parts standing in a bus's column, clear of its line
        bypass: set = set()                      # declared bypass caps' columns: inside the flags (bypass-column)
        said = self.T.bypass_rules(self.sub)
        declared = {r for r, p_ in said.items() if p_ != "bulk" and r not in self.row_caps}
        power: list = []                         # (ref, x) of each declared cap's column: next to the buses
        hanging: list = []                       # (ref, x) of every other standing part
        spans: dict = {}                         # ref -> (lo, hi): an unflagged row's standing hang's column
        flags = side.on_row_flags()
        bus, rail_lines = self.buses(side)
        # a row whose flag is a tee off it (a bridged row, the tapped shape)
        # runs on past the column: its hang is placed like an unflagged
        # row's, past the flags (the PMOS's SRC row out to D1)
        flagged = {p[1] for p in flags}
        # a row that runs out through its series parts to a flag lying on it is a flagged row too, its
        # flag only further out: the divider's foot at an amplifier's input stands by the pin, inside,
        # as the other input's does (voice-backend's R11 beside R12, the audio row over the resonance row)
        through: set = set()
        for ref in self.parts_of_side[(a, sgn)]:
            t_, pin_ = self.survey[ref]
            if pin_ is None or pin_[0] != a or pin_[1] not in side.rows or not self.lies(ref):
                continue
            row_ = side.rows[pin_[1]]
            if any(po.kind == "net" and p_[0] == ref and same(po.y, row_) and side.out(po.x) > 0 for p_, po in v.ports.items()):
                flagged.add(pin_[1]); through.add(pin_[1])
        for ref in self.parts_of_side[(a, sgn)]:
            t, pin = self.survey[ref]
            if self.via(ref):
                continue
            if pin[1] in through and self.lies(ref):
                continue                         # the run itself: its flag is its own, past the side's column
            near, far = self.near_far(ref, pin)
            nt, ft = v.tip(ref, near), v.tip(ref, far)
            if t == self.T.BRIDGE:
                # one standing between its rows is in no count of columns, nor one from a side pin
                # to the anchor's own end pin (Side pin to end pin): it stands in a column of the count
                tie = self.side_to_end(ref)
                fly = self.at_pins(ref, side)
                if fly is not None and not fly[2]:
                    continue                     # a flying part at its pins: before the side's columns, in no count of them
                if self.lies(ref) and self.under_body(ref, a) is not None:
                    continue                     # under the body: on neither side
                if fly is not None:
                    flown.append((ref, fly))
                if self.upright(ref, side) is None and tie is None:
                    bridge.append((ref, min((nt[0], ft[0]), key=lambda x: side.out(x))))
                elif tie is not None and self.stands(ref):
                    hanging.append((ref, nt[0]))
                continue
            if self.lies(ref) and self.teed(ref, near, nt[1], side.rows[pin[1]]) is not None:
                continue                         # a stack or a return's lane: off the rows, not in the side's count of columns
            if t == self.T.RAIL_RAIL or t == self.T.LOOSE:
                continue
            fnet = self.sub.net_of(ref, far)
            # a lying part whose far net's box lies on the row past it: inside, whoever owns the box
            # (series-then-flag; a lying fork's node flag past its legs)
            row = side.rows[pin[1]]
            ends_in_flag = self.lies(ref) and fnet is not None and not fnet.power and any(
                po.kind == "net" and po.net == fnet.name and side.out(po.x) > side.out(ft[0])
                for p_, po in v.ports.items() if p_[0] in self.refs)
            if self.stands(ref) and self.shares_bus(rail_lines, nt, ft, row):
                sharing.add(ref)
            # a declared bypass cap's column stands inside the flags 
            # (settled), on a flagged row or not; a side
            # with no flags keeps its one count
            if (t == self.T.BYPASS or self.T.pin_to_rail(self.sub, ref)) and self.stands(ref) and flags:
                bypass.add(ref)
            # a standing part is counted at its column: a tact switch's tips stand in from theirs
            nx = self.column_x(ref, near) if self.stands(ref) else nt[0]
            if self.stands(ref) and ref not in sharing:
                (power if ref in declared else hanging).append((ref, nx))
            # a part lying on a flagged row with that row's own box past it is what the row
            # carries too, whatever its far end is on: the Sallen-Key's feedback cap lies on
            # the output's row and OUT leaves past it (`amp-entry`; the far net's box is the
            # series-then-flag case `ends_in_flag` already takes)
            on_row = next((x_ for _n, num_, x_ in flags if num_ == pin[1]), None)
            lies_inside = self.lies(ref) and on_row is not None and side.out(on_row) > side.out(ft[0])
            if (pin[1] in flagged and (self.stands(ref) or lies_inside)) or ref in bypass or ends_in_flag:
                inside.append((ref, ft[0] if self.lies(ref) else nx))
            else:
                outside.append((ref, nx))
                pot = self.pot_across(ref, pin) if os.environ.get("SCH_POT_WIPER", "1") != "0" else None
                if pot is not None:
                    # a pot on its wiper stands across its row: its column is its two ends', a grid
                    # past its rail end for the symbol (max6250-bipolar's RV1 inside +REF's flag)
                    ys_ = (pot[1][1], pot[2][1])
                    spans[ref] = (min(ys_) - (G if pot[1][1] < pot[2][1] else 0), max(ys_) + (G if pot[1][1] > pot[2][1] else 0))
                elif self.stands(ref):
                    # its column off the row (the row itself excluded), a grid past its far tip for its symbol
                    spans[ref] = (ft[1] - G, row - EPS * 4) if ft[1] < row else (row + EPS * 4, ft[1] + G)
        # no column is kept empty for a bus that is not there: on a side with
        # no bus the first column is the first part's or flag's
        # 
        # Counted: the standing parts and the anchor's own boxes. A lying
        # part's near end is its row's (a tapped run keeps room for its flag
        # before the part: expo-rail's R13 past VB2's tee). Every box that
        # ends one of the anchor's rows counts, `on_row_flags` or not: what
        # holds a column is what stands in it, and whether a box is the
        # side's flag column is a different question from whether the column
        # in front of the pins is empty (the window comparator's IN, carried
        # on to the other half, left both halves reading as a bare side)
        gap = None
        if not bus:
            own_flags = [x for _n, num, x in side.own_row_boxes() if (a, num) in v.ports and same(v.ports[(a, num)].x, x)]
            near_ = sorted([(side.out(x), r) for r, x in hanging + power]
                           + [(side.out(x), "the flags") for x in own_flags])
            if near_ and near_[0][0] > GND_OUT + 0.01:
                lo, hi = min(side.rows.values()), max(side.rows.values())
                # a return's riser holds it: a wire standing off one of the side's rows, a grid or two
                # off the tips, with the hangs WIRE_BESIDE past it
                riser = any(same(p[0], q[0]) and abs(p[1] - q[1]) > 2 * G - EPS and 0 < side.out(p[0]) <= GND_OUT + 0.01
                            and any(same(y_, r_) for y_ in (p[1], q[1]) for r_ in side.rows.values())
                            for w in v.wires for p, q in zip(w.points, w.points[1:]))
                # ... and the part named could take it only when no other row's run crosses its
                # column there: an OTA's output hang (lm13700-state-variable's C1) stands past the
                # bias pin's run a grid under the output, which its body would stand on
                x1st = side.tip_x + side.sgn * GND_OUT * G
                ref1 = near_[0][1]
                blocked = False
                if ref1 in v.layout.placements and os.environ.get("SCH_FIRST_COLUMN_CROSSED", "1") != "0":
                    r1 = v.part_rect(ref1)
                    pin1 = self.survey.get(ref1, (None, None))[1]
                    row1 = side.rows.get(pin1[1]) if pin1 is not None and pin1[0] == a else None
                    y0_, y1_ = (min(r1[1], row1), max(r1[3], row1)) if row1 is not None else (r1[1], r1[3])
                    own = self.sub.net_of(*pin1).name if pin1 is not None and self.sub.net_of(*pin1) is not None else None
                    # only an amplifier's bias row: a pin of the anchor that is neither input nor output
                    sh_ = self.T.amp_shape(self.sub.parts[a]) if a in self.sub.parts else None
                    bias_nets = {self.sub.net_of(a, n_).name for n_ in side.rows
                                 if sh_ is not None and n_ not in sh_[0] and n_ != sh_[1] and self.sub.net_of(a, n_) is not None}
                    blocked = any(w.net != own and w.net in bias_nets and same(p[1], q[1]) and y0_ + EPS < p[1] < y1_ - EPS
                                  and min(p[0], q[0]) < x1st - EPS and max(p[0], q[0]) > x1st + EPS
                                  for w in v.wires for p, q in zip(w.points, w.points[1:]))
                # ... or a pin's own rail symbol does, standing a grid over its row inside the first
                # column (`rail NET on REF.PIN` on a filter's rail: pinblocks._wears_rail)
                worn = any(p_[0] == a and p_[1] in side.rows and po.kind == "vcc" and 0 < side.out(po.x) <= GND_OUT + 0.01
                           for p_, po in v.ports.items())
                if not riser and not worn and not blocked and self.held(side, x1st, lo, hi, None) is None:
                    gap = (f"nothing holds the first column, {GND_OUT:g} out, on a side with no bus: "
                           f"{near_[0][1]} at {g(near_[0][0] * G)} out could take it")
        if not (inside or outside or bridge) or not bus and not flags and gap is None:
            return
        def far(items):
            return max((side.out(x) for _r, x in items), default=None)
        def near(items):
            return min((side.out(x) for _r, x in items), default=None)
        flag_x = side.out(flags[0][2]) if flags else None
        bad = [gap] if gap else []
        # power next to ground:
        # every declared bypass cap's column stands nearer than
        # any other standing part's, past the buses
        if power and hanging and near(hanging) < far(power) - 1e-6:
            r = min(hanging, key=lambda it: side.out(it[1]))
            c = max(power, key=lambda it: side.out(it[1]))
            bad.append(f"{r[0]} at {g(side.out(r[1]) * G)} out stands nearer than the bypass column {c[0]} at "
                       f"{g(side.out(c[1]) * G)}: power next to ground")
        # a part sharing a bus's column is with the bus, not inside it: its
        # vertical never meets the bus's line
        # 
        in_ = [it for it in inside if it[0] not in sharing]
        out_ = [it for it in outside if it[0] not in sharing]
        if bus and in_ and far(bus) >= near(in_):
            bad.append(f"a bus at {g(far(bus) * G)} out is not inside what the flagged rows carry (nearest at {g(near(in_) * G)})")
        if bus and flag_x is not None and far(bus) > flag_x + 1e-6:
            bad.append(f"a bus at {g(far(bus) * G)} out stands past the flag column at {g(flag_x * G)}")
        elif bus and flag_x is not None and far(bus) > flag_x - 1e-6:
            # the same x: only a bus whose line reaches a flag's row stands in its way
            # (the ESP32's 3V3 bus climbs from pin 2 while the IO flags lie below it)
            rows_ = [side.rows[num] for _n, num, _x in flags]
            for n, bx in bus:
                if abs(side.out(bx) - flag_x) > 1e-6:
                    continue                     # only the bus at the flags' own x
                for w in v.wires:
                    for (x1, y1), (x2, y2) in zip(w.points, w.points[1:]):
                        if same(x1, x2) and same(x1, bx) and any(min(y1, y2) - EPS <= yy <= max(y1, y2) + EPS for yy in rows_):
                            bad.append(f"the {n} at {g(far(bus) * G)} out runs through the flag column's rows at the same x")
                            break
                    else:
                        continue
                    break
        if inside and flag_x is not None and far(inside) >= flag_x:
            r = max(inside, key=lambda it: side.out(it[1]))
            bad.append(f"{r[0]} at {g(side.out(r[1]) * G)} out stands past the flag column at {g(flag_x * G)}")
        # a hang on an unflagged row whose column meets no flagged row's run may stand
        # inside the flags too (an optocoupler's cathode resistor down under the
        # anode's IF flag): nothing it stands in is crossed (pin-blocks.md, flags
        # after the ground bus)
        flag_rows = [side.rows[num] for num in flagged if num in side.rows]
        clear_in = set()
        if os.environ.get("SCH_HANG_IN_FLAGS", "1") != "0":
            clear_in = {r for r, (lo_, hi_) in spans.items()
                        if not any(lo_ - EPS <= y_ <= hi_ + EPS for y_ in flag_rows)}
        held_out = [it for it in outside if it[0] not in clear_in]
        if held_out and flag_x is not None and near(held_out) <= flag_x:
            r = min(held_out, key=lambda it: side.out(it[1]))
            bad.append(f"{r[0]} at {g(side.out(r[1]) * G)} out stands inside the flag column at {g(flag_x * G)}, on an unflagged row")
        if out_ and bus and near(out_) <= far(bus):
            r = min(out_, key=lambda it: side.out(it[1]))
            bad.append(f"{r[0]} at {g(side.out(r[1]) * G)} out stands inside a bus at {g(far(bus) * G)}")
        if bridge and (inside or outside) and near(bridge) <= far(inside + outside):
            bad.append(f"the bridge at {g(near(bridge) * G)} out is not past every column (furthest at {g(far(inside + outside) * G)})"
                       + "".join(f"; {r} flies across {a}'s pins and may lie at them instead, but {self.before(f)}" for r, f in flown))
        what = f"{a} {side.word}"
        order = sorted([(side.out(x), n) for n, x in bus] + [(side.out(x), f"{r} ({'bypass' if r in bypass else 'flagged row'})") for r, x in inside]
                       + ([(flag_x, "flags")] if flag_x is not None else [])
                       + [(side.out(x), r) for r, x in outside] + [(side.out(x), f"{r} (bridge)") for r, x in bridge])
        listing = " < ".join(f"{n}@{g(k * G)}" for k, n in order)
        if sharing:
            listing += f"; {', '.join(sorted(sharing))} sharing a bus's column"
        self.say("order-out", not bad, what, "; ".join(bad) if bad else listing)

    def buses(self, side: "Side") -> tuple:
        """([(what, x)] of the side's buses, the ground bus first; [(net, x)] of its rail buses)."""
        v = self.v
        a, sgn = side.anchor, side.sgn
        bus, rail_lines = [], []
        if side.bus_x is not None:
            bus.append(("ground bus", side.bus_x))
        # a bypass column's rail symbol is pinned on the chip's pin: the column's, not a bus
        cap_xs = {round(v.tip(r, v.pins(r)[0])[0], 2) for r in self.parts_of_side[(a, sgn)]
                  if self.survey[r][0] == self.T.BYPASS and self.stands(r)}
        from .templates import out_rails as _out_rails
        outs = _out_rails(self.sub)
        top = max(side.rows.values())
        for num in side.rows:
            po = v.ports.get((a, num))
            # a bus stands its symbol over the top pin row; a rail the block makes
            # (an out rail) stands its symbol on its own row at the column past
            # everything (sensor-supply-out's VSENS over D1) and is no bus
            if po is not None and po.kind == "vcc" and round(po.x, 2) not in cap_xs and po.net not in outs \
                    and po.y > top + RAIL_ABOVE * G / 2:
                bus.append((f"{po.net} bus", po.x))
                rail_lines.append((po.net, po.x))
        return bus, rail_lines

    def at_pins(self, ref: str, side: "Side"):
        """A flying part lying at its pins (pin-blocks.md, Templates: Flying cap). None when the
        part does not fly across two rows of this side (templates.flying: its two nets hold the
        chip's pins and parts across them, nothing else), does not lie flat out from the tips, or
        has no other column or flag of the side to stand before (alone, it is past everything);
        else (near, far, before): its near and far tips in grids out, and [(what, grids out)] of
        what stands before it: a bus its near tip is not past, and every other column or flag of
        the side that starts no further out than its far tip. `before` empty: it is at its pins."""
        v, a = self.v, side.anchor
        if self.T.flying(self.sub, ref) != a or not self.lies(ref):
            return None
        nums = [n for n in side.rows if any(v.net(a, n) is v.net(ref, q) and v.net(a, n) is not None for q in v.pins(ref))]
        if len(nums) != 2:
            return None
        near, far = sorted(side.out(t[0]) for t in self.two_tips(ref))
        if near <= 0:
            return None
        before = [(what, side.out(x)) for what, x in self.buses(side)[0] if side.out(x) >= near - 1e-6]
        mine = self.parts_of_side.get((a, side.sgn), [])
        past = 0
        for other in mine:
            if other == ref or self.T.flying(self.sub, other) == a:
                continue                         # another flying part is at its own pins, or under the body
            k = min(side.out(t[0]) for t in self.two_tips(other))
            if k <= far + 1e-6:
                before.append((other, k))
            else:
                past += 1
        for pin, po in v.ports.items():
            if po.kind != "net" or not ((pin[0] == a and pin[1] in side.rows) or pin[0] in mine) or side.out(po.x) <= 0:
                continue
            if side.out(po.x) <= far + 1e-6:
                before.append((f"{po.net} flag", side.out(po.x)))
            else:
                past += 1
        if not past and not [b for b in before if "bus" not in b[0]]:
            return None                          # alone on its side: it is past everything, and Bridge reads it
        return near, far, sorted(before, key=lambda it: it[1])

    def before(self, fly) -> str:
        """What stands before a flying part, said for a failure line."""
        return (", ".join(f"{w} at {g(k * G)} out" for w, k in fly[2][:3])
                + f" stand{'s' if len(fly[2]) == 1 else ''} before its far end at {g(fly[1] * G)} out")

    def run_over(self, ref: str) -> bool:
        """A wire runs level a grid or two over the lying part's body."""
        tips = self.two_tips(ref)
        y, x0, x1 = tips[0][1], min(t[0] for t in tips), max(t[0] for t in tips)
        return any(same(p[1], q[1]) and y + EPS < p[1] <= y + 2 * G + EPS
                   and min(p[0], q[0]) < x1 - EPS and max(p[0], q[0]) > x0 + EPS
                   for w in self.v.wires for p, q in zip(w.points, w.points[1:]))

    def shares_bus(self, rail_lines, nt, ft, row) -> bool:
        """A part standing at a rail bus's x whose span, its row to a grid
        past its far tip, never meets the bus's line."""
        lo, hi = (row, ft[1] + G) if ft[1] > row else (ft[1] - G, row)     # its symbol past the far tip
        for net, bx in rail_lines:
            if not same(nt[0], bx):
                continue
            ys = [y for w in self.v.wires if w.net == net
                  for (x1, y1), (x2, y2) in zip(w.points, w.points[1:]) if same(x1, x2) and same(x1, bx) for y in (y1, y2)]
            if ys and (max(ys) < lo - EPS or min(ys) > hi + EPS):
                return True
        return False

    def flag_column(self, side: "Side") -> None:
        v = self.v
        flags = side.on_row_flags()
        off = side.off_row_flags()
        if not flags and not off:
            return
        what = f"{side.anchor} {side.word}"
        notes = []
        # a lead-in whose far node, at its flag, has a part hanging off it (a source's
        # termination to ground past its series resistor) is a chain with a node of its
        # own: its flag stands at the chain's end, and the side's other flags keep their
        # column inside it (pin-blocks.md, A lead-in's flag). Brought out to its end, the
        # pin flags ran across that leg, a grid off the lead-in's line (ths4521-single-
        # supply-dc: R1 down off IN past R2, PD's and VOCM's rows between the input rows).
        # SCH_LEAD_IN_HANG_OWN_X=0 holds it to the column
        long_ = []
        if os.environ.get("SCH_LEAD_IN_HANG_OWN_X", "1") != "0" and os.environ.get("SCH_LEAD_IN_OWN_X", "1") != "0":
            def hung(n, x):
                for pin, po in v.ports.items():
                    if po.kind != "net" or po.net != n or pin[0] == side.anchor or not same(po.x, x) \
                            or pin[0] not in self.refs or self.sub.parts[pin[0]].kind != "passive":
                        continue
                    own = self.sub.net_of(*pin)
                    if own is not None and any(r_ != pin[0] and r_ in self.refs and r_ != side.anchor for r_, _q in own.pins):
                        return True
                return False
            long_ = [f for f in flags if hung(f[0], f[2])]
            if long_ and len(long_) < len(flags):
                notes.append("a lead-in's node at its end: " + ", ".join(f"{n} at x={g(x)}" for n, _num, x in long_))
                flags = [f for f in flags if f not in long_]
        xs = sorted({round(x, 2) for _n, _num, x in flags})
        if off:
            notes.append("off the row (a tap or a bridged row's tee): " + ", ".join(f"{n} at {at(x, y)}" for n, _num, x, y in off))
        nodes = [(pin, po) for pin, po in v.ports.items() if po.kind == "net" and pin[0] in self.refs and pin[0] != side.anchor
                 and self.sub.parts[pin[0]].kind == "passive" and side.out(po.x) > 0]
        if nodes:
            notes.append("node flags on their own rows: " + ", ".join(f"{po.net} at {at(po.x, po.y)}" for _p, po in nodes))
            # a lead-in's flag (a part lying on one of this side's pin rows, its flag past it) stands in
            # the side's one column too: a pin's flag on a short stub and a lead-in's further out read as two
            if flags:
                # ... a lead-in of one part: a longer one, a chain with a node of its own past the
                # first part (an enable divider past its series resistor, its legs standing down past
                # the side's columns), stands its flag at the chain's end (lmz23605-typical's ENABLE)
                def one_part(p_):
                    pin = self.survey[p_[0]][1]
                    near = [self.sub.net_of(p_[0], q) for q in v.pins(p_[0]) if q != p_[1]]
                    return os.environ.get("SCH_LEAD_IN_OWN_X", "1") == "0" or (
                        pin is not None and bool(near) and near[0] is not None and v.net(pin[0], pin[1]) is not None
                        and near[0].name == v.net(pin[0], pin[1]).name)
                lying = [(po.net, None, po.x) for p_, po in nodes if abs(math.sin(po.angle)) < 1e-6
                         and self.survey.get(p_[0], (None, None))[0] == self.T.SERIES_FLAG
                         and (self.survey[p_[0]][1] or ("",))[0] == side.anchor and one_part(p_)]
                # a lead-in's flag in the column of a lead-in excused to its chain's end stands
                # there with it: the chains' ends are one outer column and the pin flags keep theirs
                # inside it (ths4521-single-supply-dc: OUT_N and OUT_P, past the cross feedback's
                # R3 and R7, in IN's column; held to PD's and VOCM's they read as a second x)
                outer = {round(x, 2) for _n, _num, x in long_}
                with_it = [f for f in lying if round(f[2], 2) in outer]
                if with_it:
                    notes.append("in that lead-in's column: " + ", ".join(f"{n} at x={g(x)}" for n, _num, x in with_it))
                    lying = [f for f in lying if f not in with_it]
                flags = flags + lying
                xs = sorted({round(x, 2) for _n, _num, x in flags})
        if len(xs) <= 1:
            self.say("flag-column", True, what, (f"{len(flags)} flag{'s' if len(flags) != 1 else ''} at x={g(xs[0])}" if xs else "no flag on a row")
                     + ("; " + "; ".join(notes) if notes else ""))
        else:
            self.say("flag-column", False, what, "flags at more than one x: " + ", ".join(f"{n} at x={g(x)}" for n, _num, x in flags))

    def column_bends(self) -> None:
        """A `column NAME after ...` line makes a net between parts a wire;
        that wire is held to one bend like a pin's run. Counted only at the
        anchors' pins, a five-bend loop round C3 and down past L1 passed
        (pha-23ln's N_C3R1) while the drafter refused it for the bends."""
        v = self.v
        names = {r.name for r in (getattr(self.sub, "rules", None) or []) if getattr(r, "verb", "") == "column"}
        for name in sorted(names):
            ws = [w for w in v.wires if w.net == name and any(e[0] == "pin" and e[1] in self.refs for e in (w.end1, w.end2))]
            if not ws:
                continue
            bad = [f"{w.end1[1]}.{w.end1[2] if len(w.end1) > 2 else ''} to "
                   f"{w.end2[1]}.{w.end2[2] if len(w.end2) > 2 else ''} bends {bends(w.points)} times: "
                   + " ".join(at(*p) for p in w.points) for w in ws if bends(getattr(self, "trim_lead", list)(w.points)) > 1]
            self.say("one-bend", not bad, f"column {name}",
                     "; ".join(bad) if bad else f"{len(ws)} wires, none bends more than once")

    def _follower_loop(self, anchor: str, net) -> bool:
        """The net ties an amplifier's output to one of its own inputs: a follower's loop, on a
        one-unit op amp (an MCP6001) as on a section of a dual. The unit test alone missed the
        single op amp, and its loop round to the lower input failed one-bend (mcp41010 offset-trim)."""
        shape = self.T.amp_shape(self.sub.parts[anchor])
        if shape is None:
            return False
        mine = {n for r, n in net.pins if r == anchor}
        return shape[1] in mine and bool(mine & set(shape[0]))

    def tied_round(self, anchor: str, num: str, pts, other) -> bool:
        """The run is the tie round the body (pin-blocks.md, Every block: a net on a pin of each
        side): this pin's net holds a pin of the anchor's other side, and the run leaves along
        the row, turns once to pass over the body or under it, and joins the net past that pin's
        tip -- down onto its row, a tee on its run or on into the tip, or onto a run of the net
        already rising there. Two or three bends, and no drawing has fewer; any other way round
        is still the finding."""
        v = self.v
        net, d = v.net(anchor, num), v.dir(anchor, num)
        if net is None or net.power or round(d[0]) == 0 or os.environ.get("SCH_TIE_ROUND", "1") == "0":
            return False
        sgn = round(d[0])
        mates = [n for r, n in net.pins if r == anchor and n != num and n in v.pins(anchor) and round(v.dir(anchor, n)[0]) == -sgn]
        c = [pts[0]]                                 # the corners: a point on a straight run is no bend
        for p, q in zip(pts[1:], pts[2:] + [None]):
            if q is None or not ((same(c[-1][0], p[0]) and same(p[0], q[0])) or (same(c[-1][1], p[1]) and same(p[1], q[1]))):
                c.append(p)
        if not mates or len(c) not in (4, 5, 6):
            return False
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = c[:4]
        _left, bottom, _right, top = v.body_box(anchor)
        if not (same(y1, y0) and sgn * (x1 - x0) > EPS and same(x2, x1) and same(y3, y2)
                and (y2 > top + EPS or y2 < bottom - EPS)):
            return False
        for m in mates:
            mx, my = v.tip(anchor, m)
            if -sgn * (x3 - mx) < EPS:
                continue                             # not past that pin's tip
            if len(c) == 4 and other[0] == "wire":
                return True                          # onto the net's run rising there
            if len(c) >= 5 and same(c[4][0], x3) and same(c[4][1], my) \
                    and (len(c) == 5 or (same(c[5][0], mx) and same(c[5][1], my))):
                return True
        return False

    def one_bend(self, side: "Side") -> None:
        v = self.v
        from .templates import out_rails as _out_rails
        outs = _out_rails(self.sub)
        bridged = {num for ref in self.parts_of_side[(side.anchor, side.sgn)] if self.survey[ref][0] == self.T.BRIDGE
                   for num in side.rows if any(v.net(side.anchor, num) is v.net(ref, q) for q in v.pins(ref))}
        bad, n = [], 0
        for num, row in side.rows.items():
            for w, pts in v.wires_at((side.anchor, num)):
                other = w.end2 if w.end1 == ("pin", side.anchor, num) else w.end1
                b = bends(self.trim_lead(pts))
                if b > 1 and other[0] == "pin" and other[1] in self.sub.parts and self.hooked(pts, other[1]):
                    b -= 1                       # a hook back into a lying part's far tip is its lead (lead-straight)
                n += 1
                if b <= 1:
                    continue
                if other[0] == "port" and tuple(other[1:]) in v.ports and not same(v.ports[tuple(other[1:])].y, row):
                    continue                     # a flag on a stub off the run: the tapped shape
                if num in bridged and other[0] == "pin":
                    continue                     # the bridge's lower row: the U, ugly by rule
                if other[0] == "pin" and self.survey.get(other[1], (None,))[0] == self.T.BRIDGE and self.lies(other[1]):
                    ub = self.under_body(other[1], side.anchor)
                    if ub is not None and not ub[1]:
                        continue                 # a part under the body: the pin's run a grid out, then one bend down to it (bridge reads it)
                if w.net in outs:
                    continue                     # an out rail's feedback goes over the top of the chip
                if self.tied_round(side.anchor, num, pts, other):
                    continue                     # a net on a pin of each side: the tie round the body
                if w.net in self.link_nets:
                    continue                     # a signal path's link or return: a tee to a lane, a lane, a riser
                if other[0] == "pin" and other[1] in self.filter:
                    continue                     # a bootstrap cap's hook, a feedback part's loop (the op amp rows)
                if other[0] == "pin" and other[1] in self.sub.parts and self.sub.parts[other[1]].kind in ("ic", "connector"):
                    continue                     # chip to chip: a satellite's run joins two rows (the rule is about reaching a part)
                net = v.net(side.anchor, num)
                if net is not None and ((getattr(self.sub.parts[side.anchor], "unit", 0)
                                         and sum(1 for r, _n in net.pins if r == side.anchor) >= 2)
                                        or self._follower_loop(side.anchor, net)
                                        or net.name in self.network_nets):
                    continue                     # a follower's loop, a summing spine and its teeth (the op amp's feedback row)
                bad.append(f"{side.anchor}.{num} {w.net} bends {b} times: " + " ".join(at(*p) for p in pts))
        if not n:
            return
        self.say("one-bend", not bad, f"{side.anchor} {side.word}", "; ".join(bad) if bad else f"{n} runs, none bends more than once")

    def ugly_far_out(self, side: "Side") -> None:
        v = self.v
        from .ports import flag_box_grids
        for ref in self.parts_of_side[(side.anchor, side.sgn)]:
            t, pin = self.survey[ref]
            if t != self.T.BRIDGE or ref in self.filter:
                continue
            tips = [v.tip(ref, n) for n in v.pins(ref)]
            near_k = min(side.out(t_[0]) for t_ in tips)
            # what stands beside it: within a grid of the rows its body and
            # its loop take. A box rows away is no obstacle to a long part
            # (the hub's six-grid crystal over the DN2 boxes' reach, two
            # rows down, as _bridge.keep_air means it). The body's rows, not
            # its labels': the crystal's part number under its value takes none
            body = v.body_box(ref)
            lo, hi = min(body[1], min(t_[1] for t_ in tips)) - (BRIDGE_UNDER + 0.5) * G, max(body[3], max(t_[1] for t_ in tips)) + G
            reach = []
            for other in self.parts_of_side[(side.anchor, side.sgn)]:
                if other == ref or self.survey[other][0] == self.T.BRIDGE:
                    continue
                r = v.part_rect(other)
                if r[3] < lo or r[1] > hi:
                    continue
                reach.append((other, max(side.out(r[0]), side.out(r[2]))))
            for num in side.rows:
                po = v.ports.get((side.anchor, num))
                if po is not None and po.kind == "net":
                    r = v.flag_rect(po)
                    if r[3] < lo or r[1] > hi:
                        continue
                    reach.append((f"{po.net} flag", max(side.out(r[0]), side.out(r[2]))))
            what = f"{ref} ({pin[0]}.{pin[1]})"
            two = self.two_tips(ref)
            fly = self.at_pins(ref, side)
            if fly is not None and not fly[2]:
                # a flying part at its pins, the side's columns past it (Templates: Flying cap)
                self.say("ugly-far-out", True, what, f"flies across {side.anchor}'s pins and lies at them, {g(fly[0] * G)} to "
                         f"{g(fly[1] * G)} out, every other column of the side past it; not past everything")
                continue
            if self.lies(ref) and self.under_body(ref, side.anchor) is not None:
                self.say("ugly-far-out", True, what, "lies under the body, not past everything")
                continue
            up = self.upright(ref, side)
            if up is not None:
                # it stands between its rows, inside the side's parts (Templates: Bridge between the rows)
                self.say("ugly-far-out", True, what, up[0] + ", not past everything")
                continue
            tie = self.side_to_end(ref)
            if tie is not None and not tie[1]:
                # it draws between its two nets, not across the side's rows
                self.say("ugly-far-out", True, what, tie[0] + ", not past everything")
                continue
            if not self.lies(ref) and (same(two[0][0], two[1][0]) or same(two[0][1], two[1][1])):
                self.say("ugly-far-out", False, what, "the bridge does not lie flat")
                continue
            worst = max(reach, key=lambda it: it[1], default=None)
            if worst is not None and worst[1] >= near_k:
                self.say("ugly-far-out", False, what, f"its near end at {g(near_k * G)} out is not past {worst[0]} (reaching {g(worst[1] * G)})"
                         + (f"; it flies across {side.anchor}'s pins and may lie at them instead, but {self.before(fly)}" if fly is not None else ""))
            else:
                self.say("ugly-far-out", True, what, f"near end {g(near_k * G)} out, past everything on the side"
                         + (f" ({worst[0]} reaches {g(worst[1] * G)})" if worst else ""))

    def connector_fan(self, side: "Side") -> None:
        v = self.v
        if self.sub.parts[side.anchor].kind != "connector":
            return
        bad, n = [], 0
        for num in side.rows:
            if v.net(side.anchor, num) is None:
                continue
            runs = v.wires_at((side.anchor, num))
            if not runs:
                bad.append(f"{side.anchor}.{num} has no wire"); continue
            n += 1
            w, pts = runs[0]
            if len(pts) < 2 or not same(pts[0][1], pts[1][1]) or same(pts[0][0], pts[1][0]):
                bad.append(f"{side.anchor}.{num} does not leave on a horizontal run: {' '.join(at(*p) for p in pts[:2])}")
        if n:
            self.say("connector-fan", not bad, f"{side.anchor} {side.word}", "; ".join(bad) if bad else f"{n} pins leave on straight horizontal runs")

    def one_wire(self) -> None:
        """The nets the placer's own ruling (pinblocks._one_wire)
        draws as one wire: anchor, one series part, anchor, nothing else on
        the net but the far anchor's hangs. Every other anchor-to-anchor net
        is a label pair by that ruling (expo-rail's VB1, on four anchors),
        and is not this rule's."""
        v = self.v
        from .templates import one_wire as _one_wire
        from .networks import network_parts as _network_parts
        owner = {r: (p[0] if p is not None else None) for r, (t, p) in self.survey.items()}
        for a in self.anchors:
            if self.sub.parts[a].kind == "ic":
                for r in _network_parts(self.sub, self.sub.parts[a]):
                    owner[r] = a
        one = {k: val for k, val in _one_wire(self.sub, self.survey, owner).items() if owner.get(val[2]) == val[4]}
        # the path over the tie, as the placer has it (pinblocks: the tie is let go where its series
        # part is a link of a path or its two anchors are sections of one path): a return from a
        # buffer's output to its amplifier's input is the loop's, not a wire between two chips
        # (lm13700-vc-low-pass's R4 from U1D.8 back to U1C.4)
        if os.environ.get("SCH_ONE_WIRE_PATH", "1") != "0":
            paths = self.T.signal_paths(self.sub, self.survey, owner)
            link_parts = {l[4] for p_ in paths for l in p_ if l[4]}
            chain_of = {x: k for k, p_ in enumerate(paths) for l in p_ for x in (l[0], l[2])}
            one = {k: val for k, val in one.items() if not (val[2] in link_parts or (
                val[0] in chain_of and chain_of.get(val[0]) == chain_of.get(val[4])))}
        for _name, (fa, other, ref, s_far, _sb, pin) in sorted(one.items()):
            if ref not in self.refs or other[0] not in self.refs or other[0] not in v.layout.placements or ref not in v.layout.placements:
                continue
            near, far = self.near_far(ref, pin)
            if pin[0] in self.clamps or other[0] in self.clamps:
                continue                         # a clamp hangs under its lines (test_clamp_from_its_rail); the line is one row to its label
            if ref in self.network:
                continue                         # an op amp's input from another unit's output: the rows' part
            if round(v.dir(*pin)[0]) == 0 or round(v.dir(*other)[0]) == 0:
                continue                         # an end pin has no row for the part to lie on (a transistor's collector)
            ra, rb = v.tip(*pin)[1], v.tip(*other)[1]
            nt, ft = v.tip(ref, near), v.tip(ref, far)
            what = f"{ref} ({pin[0]}.{pin[1]} to {other[0]}.{other[1]})"
            if same(ra, rb) and same(nt[1], ra) and same(ft[1], ra):
                self.say("one-wire", True, what, f"one row y={g(ra)}: chip, {ref}, chip")
            else:
                self.say("one-wire", False, what, f"not one wire: rows y={g(ra)} and {g(rb)}, {ref} at y={g(nt[1])}")

    def bypass_columns(self) -> None:
        v = self.v
        said = self.T.bypass_rules(self.sub)
        for cap, pins in said.items():
            if cap not in self.refs or pins == "bulk" or cap not in self.survey or cap in self.row_caps:
                continue                         # a declared cap the placer sent to the row: decoupling-row
            t, pin = self.survey[cap]
            if pin is None:
                continue
            d = v.dir(*pin)
            if round(d[0]) == 0:
                continue                         # an end pin's cap: end-pin-column
            side = self.sides.get((pin[0], round(d[0])))
            if side is None:
                continue
            nums = [n for r, n in pins if r == pin[0] and n in side.rows]
            from .place import two_pins
            a, b = two_pins(self.sub.parts[cap], self.sub)
            head = self.T.cap_head(self.sub, cap, a, b)
            foot = b if head is a else a
            ht, ft = v.tip(cap, head.number), v.tip(cap, foot.number)
            what = f"{cap} ({pin[0]}.{' '.join(nums)})"
            bad = []
            if not self.stands(cap):
                bad.append("does not stand")
            x = ht[0]
            if self.T.pin_to_rail(self.sub, cap):
                # a VREG pin's cap up to a rail: the pin's row runs out to the column and up
                # into the cap, one bend, the rail's symbol over its far tip
                top_ = v.ports.get((cap, foot.number))
                if top_ is None or top_.kind != "vcc" or not same(top_.x, ft[0]) or top_.y < ft[1] - EPS:
                    bad.append(f"no {self.sub.net_of(cap, foot.number).name} symbol of its own over its far end")
                if ht[1] < side.rows[nums[0]] - EPS:
                    bad.append("does not stand over its pin's row")
                runs = v.wires_at((pin[0], nums[0]))
                pts = runs[0][1] if runs else []
                if not pts or bends(pts) > 1 or not same(pts[0][1], side.rows[nums[0]]) \
                        or not any(same(q[0], x) and same(q[1], ht[1]) for q in (pts[0], pts[-1])):
                    bad.append(f"{pin[0]}.{nums[0]} does not run out along its row and up into its head at {at(*ht)}")
                self.say("bypass-column", not bad, what, "; ".join(bad) if bad else
                         f"stands up off its pin's row at x={g(x)} ({g(side.out(x) * G)} out), "
                         f"its rail symbol at {at(top_.x, top_.y)}")
                continue
            gnd = v.ports.get((cap, foot.number))
            # a foot on another rail (T.foot_rail) takes that rail's symbol turned down, where a ground stands
            foot_kind = "vcc" if self.T.foot_rail(self.sub, cap) else "gnd"
            if gnd is None or gnd.kind != foot_kind or not same(gnd.x, x) or (foot_kind == "vcc" and gnd.y > ft[1] + EPS):
                bad.append("no ground symbol of its own under its foot" if foot_kind == "gnd" else
                           f"no {self.sub.net_of(cap, foot.number).name} symbol of its own turned down under its foot")
            elif side.baseline is not None and not same(gnd.y, side.baseline):
                bad.append(f"its ground at y={g(gnd.y)} is off the baseline y={g(side.baseline)}")
            lead = self._bypass_lead(said, cap, nums, pin[0])
            if lead is not None:
                # a second cap on one side pin: the pin's row runs on from the cap before
                # it to this one's column and drops to its head, one bend; the pin's one
                # rail symbol stands over the first column (pin-blocks.md Every block)
                y = side.rows[nums[0]]
                lx = v.tip(lead, self._head(lead).number)[0]
                net = self.sub.net_of(pin[0], nums[0]).name
                run = next((w for w in v.wires if w.net == net and len(w.points) >= 2
                            and any(same(a[1], y) and same(b[1], y) and {round(a[0], 3), round(b[0], 3)} == {round(lx, 3), round(x, 3)}
                                    for a, b in zip(w.points, w.points[1:]))
                            and any(same(q[0], ht[0]) and same(q[1], ht[1]) for q in (w.points[0], w.points[-1]))), None)
                if side.out(x) <= side.out(lx) + EPS:
                    bad.append(f"stands at x={g(x)}, not past {lead}'s column x={g(lx)} (its line comes first)")
                if run is None:
                    bad.append(f"its head is not on {pin[0]}.{nums[0]}'s row run on from {lead}'s column x={g(lx)}")
                elif bends(run.points) > 1:
                    bad.append(f"its run from {lead}'s column bends {bends(run.points)} times")
                if bad:
                    self.say("bypass-column", False, what, "; ".join(bad))
                else:
                    self.say("bypass-column", True, what, f"stands at x={g(x)} ({g(side.out(x) * G)} out), past {lead}, "
                             f"teed off the row run on from its column, ground at {at(gnd.x, gnd.y)}")
                continue
            top = max(side.rows.values())
            rail = next((po for p, po in v.ports.items() if po.kind == "vcc" and same(po.x, x) and po.y > top + RAIL_ABOVE * G / 2), None)
            if rail is None:
                bad.append("no rail symbol over its column")
            for n in nums:
                runs = v.wires_at((pin[0], n))
                if not runs:
                    bad.append(f"{pin[0]}.{n} has no wire"); continue
                w, pts = runs[0]
                if len(pts) != 2 or not same(pts[0][1], pts[1][1]) or not same(pts[1][0], x):
                    bad.append(f"{pin[0]}.{n} does not run straight to the column at x={g(x)}: " + " ".join(at(*p) for p in pts))
            others = [r for r in self.parts_of_side[(side.anchor, side.sgn)] if r != cap and self.stands(r) and same(v.tip(r, v.pins(r)[0])[0], x)]
            if others:
                bad.append(f"shares its column with {', '.join(others)}")
            if bad:
                self.say("bypass-column", False, what, "; ".join(bad))
            else:
                self.say("bypass-column", True, what, f"stands at x={g(x)} ({g(side.out(x) * G)} out), ground at {at(gnd.x, gnd.y)}, "
                         f"rail symbol at {at(rail.x, rail.y)}, pins straight to the column")

    def _head(self, cap: str):
        from .place import two_pins
        a, b = two_pins(self.sub.parts[cap], self.sub)
        return self.T.cap_head(self.sub, cap, a, b)

    def _bypass_lead(self, said: dict, cap: str, nums: list, chip: str = None):
        """The cap whose line comes before this one's on the same one side
        pin of the same chip and stands in a column of its own
        (pinblocks._follows), or None. Pin 8 of two chips is two pins
        (lm2665-parallel's `bypass C4 U1.V+` and `bypass C5 U2.V+`)."""
        if len(nums) != 1:
            return None
        before = None
        for c, pins in said.items():
            if c == cap:
                return before
            if c in self.refs and c not in self.row_caps and isinstance(pins, list) \
                    and [n for _r, n in pins] == nums and (chip is None or all(r == chip for r, _n in pins)) \
                    and c in self.v.layout.placements:
                before = c
        return None

    def decoupling_row(self) -> None:
        v = self.v
        said = self.T.bypass_rules(self.sub)
        for ref, (t, pin) in self.survey.items():
            if t != self.T.BYPASS or ref not in self.refs or pin is None or pin[0] not in self.anchors:
                continue
            if ref not in self.row_caps:
                continue                         # a declared cap: bypass-column (or end-pin-column); an out rail's: output-filter
            body = v.body_box(pin[0])
            c = v.layout.placements[ref]
            what = f"{ref} ({'bulk' if ref in said else 'no bypass line'})"
            bad = []
            rf = self.T.rail_filter(self.sub, self.refs)
            if rf is not None and any(ref == cap for _n, _name, caps in rf[1] for cap, _t, _g in caps):
                # a filter's end cap hangs under that end, not in a row over a chip: the
                # tile is the filter and there is no chip (pinblocks._rail_filter_block)
                self.say("decoupling-row", True, what, f"under {rf[0]}'s end, the filter's own cap")
                continue
            pb = self.T.pass_block(self.sub, self.refs)
            hung = next((h for h in (pb or {}).get("hung", ()) if h[0] == ref), None)
            if hung:
                # a pass element's bulk hangs from the element's row, past its output, under the rail's
                # symbol (pinblocks._pass_block): the row is the rail, so there is no row over a chip to stand in
                ot, ct = v.tip(pb["pass"], pb["out"]), v.tip(ref, hung[1])
                if not self.stands(ref):
                    bad.append("does not stand")
                net = v.net(ref, hung[1]).name
                if not any(w.net == net and any(same(q[0], ct[0]) and same(q[1], ot[1]) for q in w.points) for w in v.wires):
                    bad.append(f"its column x={g(ct[0])} does not meet the pass element's row y={g(ot[1])}")
                if not any(po.net == net and po.kind == "vcc" and same(po.x, ct[0]) and po.y > ot[1] - EPS for po in v.ports.values()):
                    bad.append(f"no {net} symbol stands over its column")
                gp = v.ports.get((ref, hung[2]))
                if gp is None or gp.kind != "gnd" or not same(gp.x, ct[0]):
                    bad.append("no ground symbol under it")
                self.say("decoupling-row", not bad, what, "; ".join(bad) if bad else
                         f"hangs from {pb['pass']}'s row at {at(c.x, c.y)}, the rail's symbol over it and ground under")
                continue
            if not self.stands(ref):
                bad.append("does not stand")
            if c.y < body[3] + (min(DECOUPLE_ABOVE, FB_DECOUPLE) - 1) * G - EPS:
                bad.append(f"its centre y={g(c.y)} is not in the row over the chip (body top {g(body[3])})")
            kinds = sorted(v.ports[(ref, n)].kind for n in v.pins(ref) if (ref, n) in v.ports)
            if kinds != ["gnd", "vcc"]:
                bad.append(f"its symbols are {kinds or 'missing'}, not one rail up and one ground down")
            self.say("decoupling-row", not bad, what, "; ".join(bad) if bad else f"in the row at {at(c.x, c.y)} with its own rail and ground")

    def templates(self) -> None:
        for ref, (t, pin) in sorted(self.survey.items()):
            if ref not in self.refs or ref == self.stand_in or pin is None or pin[0] not in self.anchors:
                continue
            if self.via(ref) or ref in self.filter:
                continue                         # drawn with the part it follows, or by the output filter
            d = self.v.dir(*pin)
            if round(d[0]) == 0:
                continue                         # end pins: end-pin-column
            side = self.sides.get((pin[0], round(d[0])))
            if side is None:
                continue
            if t == self.T.HANG_GND:
                self.hang(ref, pin, side, "hang-to-ground", up=False)
            elif t == self.T.HANG_RAIL:
                self.hang(ref, pin, side, "hang-to-rail", up=True)
            elif t == self.T.SERIES_FLAG:
                self.series_then_flag(ref, pin, side)
            elif t == self.T.SERIES_HANG:
                self.series_then_hang(ref, pin, side, "series-then-hang")
            elif t == self.T.SERIES_COL:
                self.series_then_hang(ref, pin, side, "series-hang")
            elif t == self.T.BRIDGE:
                self.bridge(ref, pin, side)
            elif t == self.T.RAIL_RAIL:
                self.rail_to_rail(ref, pin)
            elif t == self.T.BYPASS:
                pass                             # bypass-column / decoupling-row
        self.forks()
        self.output_filters()

    def hang(self, ref, pin, side, rule, up: bool) -> None:
        """One part from the pin's row to its symbol. A fork's legs and a
        chain's later parts are not here (via); a chain's first part is
        checked whole by series-then-hang when its far net carries on."""
        v = self.v
        near, far = self.near_far(ref, pin)
        fnet = self.sub.net_of(ref, far)
        if fnet is None or not fnet.power:
            return                               # a chain's first part (the survey calls that series-then-hang)
        chain = self.chain(ref, pin)
        if len(chain) > 1:
            return
        row = side.rows[pin[1]]
        nt, ft = v.tip(ref, near), v.tip(ref, far)
        what = f"{ref} ({pin[0]}.{pin[1]})"
        bad = []
        pot = self.pot_across(ref, pin)
        if pot is not None:
            # it stands across the row, its rail end's symbol on the first whole grid a grid past that
            # end's tip (the ends stand a half grid off the rows: the wiper is on one)
            wt, rt, _ot, rnum = pot
            sgn_ = 1 if rt[1] > wt[1] else -1
            po = v.ports.get((ref, rnum))
            want = (math.ceil((rt[1] + G) / G - EPS) if sgn_ > 0 else math.floor((rt[1] - G) / G + EPS)) * G
            if (sgn_ > 0) != up:
                bad.append(("rises" if sgn_ > 0 else "drops") + " to its rail end where the template stands " + ("up" if up else "down"))
            if po is None or po.kind not in ("vcc", "gnd"):
                bad.append(f"no symbol on {ref}.{rnum}")
            elif not (same(po.x, rt[0]) and (same(po.y, want) or (
                    # `ground level`: its ground drops on down its column to the side's baseline, as
                    # every hang's does (max6350-trim's R1)
                    not up and po.y < want + EPS and (
                        (side.baseline is not None and same(po.y, side.baseline))
                        or any(q is not po and q.kind == "gnd" and same(q.y, po.y) for q in v.ports.values()))))):
                bad.append(f"its symbol at {at(po.x, po.y)} is not on the first grid row past a grid over its end {at(*rt)}")
            got = self.run_to(ref, near)
            if got is None or not same(wt[1], row) or not self.from_row(got[1], row):
                bad.append(f"its wiper's tip {at(*wt)} is not the end of the row y={g(row)}")
            self.say(rule, not bad, what, "; ".join(bad) if bad else
                     f"stands across row y={g(row)} at x={g(rt[0])}, its wiper on the row, symbol at {at(po.x, po.y)}")
            return
        if not self.stands(ref):
            bad.append(f"does not stand: tips {at(*nt)} {at(*ft)}")
        way = ft[1] > nt[1]
        if way != up:
            from .templates import faces_said as _faces_said
            if not any(k[0] == ref for k in _faces_said(self.sub)):
                bad.append("stands " + ("up" if way else "down") + " where the template stands " + ("up" if up else "down"))
        po = v.ports.get((ref, far))
        d = v.dir(ref, far)
        if po is None or po.kind not in ("vcc", "gnd"):
            bad.append(f"no symbol on {ref}.{far}")
        elif abs(d[1]) < EPS:
            # a far pin leaving sideways (a tact switch): a one-grid dogleg to a symbol on the row
            # (stack); a grid further for each spot nearer in where the symbol stands on the part's
            # own lines under its body (a part number under its label)
            from .place import part_item
            from .scene import item_rects, item_text_rects, port_item
            from .model import Port
            own = item_text_rects(part_item(v.layout, ref))

            def on_text(k):
                sym = item_rects(port_item(Port("tmp", po.net, po.kind, ft[0] + d[0] * k * G, po.y, po.angle)))
                return any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for a in sym for b in own)
            k = SYM_PAST
            while k < SYM_PAST + 3 and on_text(k):
                k += 1
            if not (same(po.x, ft[0] + d[0] * k * G) and abs(po.y - ft[1]) <= G + EPS):
                bad.append(f"its symbol at {at(po.x, po.y)} is not the dogleg's grid past the sideways far tip {at(*ft)}"
                           + (f", {k} grids out past its own text" if k != SYM_PAST else ""))
        elif not (same(po.x, ft[0] + d[0] * SYM_PAST * G) and same(po.y, ft[1] + d[1] * SYM_PAST * G)) \
                and not (up and same(po.x, ft[0]) and po.y > ft[1] + d[1] * SYM_PAST * G
                         and any(q.net == po.net and q.kind == "vcc" and same(q.y, po.y) and not same(q.x, po.x)
                                 for q in v.ports.values())):
            # a rail symbol may stand further up its own column, on the rail row another symbol of
            # its net makes (R2 beside R1's top-pin hang on vco-fig33)
            bad.append(f"its symbol at {at(po.x, po.y)} is not a grid past the far tip {at(*ft)}")
        got = self.run_to(ref, near)
        if got is None:
            bad.append("no run to its near pin")
        else:
            w, pts = got
            if not self.from_row(pts, row):
                bad.append(f"its run is not one L from the row y={g(row)}: " + " ".join(at(*p) for p in pts))
        if up and not bad:
            top = max(side.rows.values())
            if min(nt[1], ft[1]) < top + G - EPS:
                bad.append(f"its body is not over the top pin row: near tip at y={g(nt[1])}, top row {g(top)}")
        if not up and not bad and side.baseline is not None and po is not None and not same(po.y, side.baseline):
            bad.append(f"its ground at y={g(po.y)} is off the baseline y={g(side.baseline)}")
        if bad:
            self.say(rule, False, what, "; ".join(bad))
        else:
            self.say(rule, True, what, f"stands {'up' if up else 'down'} at x={g(nt[0])} off row y={g(row)}, symbol at {at(po.x, po.y)}")

    def twins(self) -> None:
        """Templates, Twins: on each side, the parts lying out from two neighbouring rows
        (one or two grids apart, no row between) pair off from the pins out while they are
        one part and value; each pair stands at one x, the upper's labels over its body
        and the lower's under it. SCH_RULES_TWINS=0 off."""
        if os.environ.get("SCH_RULES_TWINS", "1") == "0" or os.environ.get("SCH_TWINS", "1") == "0":
            return
        from .scene import body_groups, item_text_rects
        from .place import part_item
        v = self.v
        twins_ = self.T.twins

        def row_chain(anchor, num, row):
            """The parts lying on the row out from the pin, in order: the first off the pin's
            net, then each one following the last."""
            out, last = [], None
            for _i in range(8):
                nxt = [r for r, (_t, p) in self.survey.items() if r in self.refs and p == (anchor, num)
                       and r not in out and self.lies(r) and all(same(t[1], row) for t in self.two_tips(r))
                       and ((self.via(r) or [None])[-1] == last if last else not self.via(r))]
                if len(nxt) != 1:
                    break
                out.append(nxt[0])
                last = nxt[0]
            return out

        def outward(ref, up) -> bool:
            body = [tuple(b) for b in body_groups(part_item(v.layout, ref))]
            texts = item_text_rects(part_item(v.layout, ref), legacy=True)
            if not body or not texts:
                return True
            if up:
                return min(t[1] for t in texts) >= max(b[3] for b in body) - EPS
            return max(t[3] for t in texts) <= min(b[1] for b in body) + EPS

        for side in self.sides.values():
            ys = sorted(side.rows.items(), key=lambda kv: -kv[1])
            for (na, ya), (nb, yb) in zip(ys, ys[1:]):
                if ya - yb > 2 * G + EPS:
                    continue
                ca, cb = row_chain(side.anchor, na, ya), row_chain(side.anchor, nb, yb)
                for ra, rb in zip(ca, cb):
                    pa, pb = self.sub.parts.get(ra), self.sub.parts.get(rb)
                    if pa is None or pb is None or not twins_(pa, pb):
                        break
                    what = f"{ra} and {rb} ({side.anchor}.{na}, {side.anchor}.{nb})"
                    xa = sorted(t[0] for t in self.two_tips(ra))
                    xb = sorted(t[0] for t in self.two_tips(rb))
                    bad = []
                    bs = [tuple(b) for b in body_groups(part_item(v.layout, ra))]
                    h_ = max(b[3] for b in bs) - min(b[1] for b in bs) if bs else 0.0
                    if ya - yb < h_ + 0.1 * G - EPS:
                        self.say("twins", True, what, f"rows {g(ya - yb)} grids apart, nearer than their bodies are tall: they lie apart")
                        break
                    if not (same(xa[0], xb[0]) and same(xa[1], xb[1])):
                        # no room for a label outward: a row a grid over the upper (under the lower)
                        # runs on past both, so the two may not stand one over the other
                        lo_x, hi_x = min(xa[0], xb[0]), max(xa[1], xb[1])
                        def run_past(y_):
                            return any(abs(p1[1] - y_) < EPS and abs(p2[1] - y_) < EPS
                                       and min(p1[0], p2[0]) <= lo_x + EPS and max(p1[0], p2[0]) >= hi_x - EPS
                                       for w in v.wires for p1, p2 in zip(w.points, w.points[1:]))
                        walled = [y_ for _n, y_ in side.rows.items()
                                  if (ya < y_ <= ya + G + EPS or yb - G - EPS <= y_ < yb) and run_past(y_)]
                        # a part standing off either one's far node (a pull-down past the series
                        # resistor): its column stands across the other row, and the two lie apart
                        def hangs_off(r_):
                            _nr, fr_ = self.near_far(r_, (side.anchor, na if r_ == ra else nb))
                            fn_ = self.sub.net_of(r_, fr_)
                            return [q for q, _n in (fn_.pins if fn_ else ()) if q not in (ra, rb) and q in self.refs
                                    and q in self.sub.parts and self.sub.parts[q].kind == "passive" and self.stands(q)]
                        held = hangs_off(ra) + hangs_off(rb)
                        if held and not walled:
                            self.say("twins", True, what, f"{held[0]} stands off a far node: they lie apart")
                            break
                        if walled:
                            self.say("twins", True, what, f"a row at y={g(walled[0])} runs past them a grid outside: "
                                     "no room for a label outward, they lie apart")
                            break
                        bad.append(f"{ra} lies at x={g(xa[0])}..{g(xa[1])}, {rb} at x={g(xb[0])}..{g(xb[1])}: not one over the other")
                    else:
                        if not outward(ra, True):
                            bad.append(f"{ra}'s labels are not over it")
                        if not outward(rb, False):
                            bad.append(f"{rb}'s labels are not under it")
                    self.say("twins", not bad, what, "; ".join(bad) if bad else
                             f"twins column for column at x={g(xa[0])}..{g(xa[1])}, labels outward")

    def series_then_flag(self, ref, pin, side) -> None:
        v = self.v
        near, far = self.near_far(ref, pin)
        row = side.rows[pin[1]]
        nt, ft = v.tip(ref, near), v.tip(ref, far)
        what = f"{ref} ({pin[0]}.{pin[1]})"
        fnet = self.sub.net_of(ref, far)
        legs = [r for r, _n in (fnet.pins if fnet else ()) if r != ref and r in self.sub.parts and self.sub.parts[r].kind == "passive"]
        if legs:
            return                               # its far net is a node other parts reach: a fork's (one-above-two-below), or a
                                                 # join of two rows (midi-in's LED_A); the flag stands where the node ends
        flag = v.ports.get((ref, far))
        if flag is None:
            flag = next((po for p, po in v.ports.items() if po.kind == "net" and fnet is not None and po.net == fnet.name and p[0] in self.refs), None)
        bad = []
        if self.lies(ref) and self.teed(ref, near, nt[1], row) is not None:
            row = nt[1]                          # an input stack: the part's own row, teed onto the pin's; its flag ends that row
        via = self.via(ref)
        if via and self.lies(ref) and self.lies(via[-1]) and os.environ.get("SCH_RULES_VIA_ROW", "1") != "0":
            # a part past another lies on that part's row, wherever that row stands: a
            # network row under an amplifier (opa2134-lowpass-30k's R1 past R3, on the
            # multiple-feedback node's row), not the pin's own
            vr = [v.tip(via[-1], q)[1] for q in v.pins(via[-1])]
            if len(vr) == 2 and same(vr[0], vr[1]) and same(vr[0], nt[1]):
                row = nt[1]
        if not self.lies(ref) or not same(nt[1], row):
            bad.append(f"does not lie on the row y={g(row)}: tips {at(*nt)} {at(*ft)}")
        if flag is None:
            if fnet is not None and any(p[0] in self.refs and p[0] != ref for p in fnet.pins):
                return                           # the far net carries on inside the block: not this template's shape
            bad.append(f"no flag on {fnet.name if fnet else 'its far net'}")
        else:
            if not same(flag.y, row):
                bad.append(f"the {flag.net} flag at {at(flag.x, flag.y)} is off the row y={g(row)}")
            if side.out(flag.x) <= side.out(ft[0]):
                bad.append(f"the {flag.net} flag at x={g(flag.x)} is not past the far tip x={g(ft[0])}")
        if bad:
            self.say("series-then-flag", False, what, "; ".join(bad))
        else:
            self.say("series-then-flag", True, what, f"lies on row y={g(row)}, {flag.net} flag past it at {at(flag.x, flag.y)}")

    def series_then_hang(self, ref, pin, side, rule) -> None:
        v = self.v
        chain = self.chain(ref, pin)
        row = side.rows[pin[1]]
        what = f"{ref} ({pin[0]}.{pin[1]})"
        if not chain:
            near, far = self.near_far(ref, pin)
            fnet = self.sub.net_of(ref, far)
            legs = [r for r, _n in (fnet.pins if fnet else ()) if r != ref and self.sub.parts[r].kind == "passive"]
            if legs:
                return                           # its far net is a node other parts reach: a fork's, or the old path's
            self.say(rule, False, what, "no chain from the pin to a rail or ground through it")
            return
        names = " ".join(r for r, _n, _f in chain)
        first, fnear, ffar = chain[0]
        nt = v.tip(first, fnear)
        if self.stands(first):
            # form (a): the whole chain in one column (the signed series-then-hang sheet)
            bad = []
            on_col = lambda x_: all(same(self.column_x(r, q), x_) or same(v.tip(r, q)[0], x_) for r, n, f in chain for q in (n, f))
            x = self.column_x(first, fnear) if on_col(self.column_x(first, fnear)) else nt[0]
            prev = None
            for r, n, f in chain:
                a, b = v.tip(r, n), v.tip(r, f)
                if not all(same(self.column_x(r, q), x) or same(v.tip(r, q)[0], x) for q in (n, f)):
                    bad.append(f"{r} is off the column x={g(x)}: tips {at(*a)} {at(*b)}")
                if prev is not None:
                    gap = abs(a[1] - prev[1][1])
                    if gap < COLUMN_GAP * G - EPS or gap > COLUMN_GAP_TAPPED * G + EPS:
                        bad.append(f"{g(gap)} grids between {prev[2]} and {r}, not one or two")
                    between = next((w for w, _p in v.wires_at((r, n)) if ("pin", prev[2], prev[3]) in (w.end1, w.end2)), None)
                    if between is None or bends(self.trim_lead(between.points)) > 0:
                        bad.append(f"the wire {prev[2]}.{prev[3]} to {r}.{n} is missing or bent")
                prev = (a, b, r, f)
            last_r, _ln, last_f = chain[-1]
            ok_sym, text = self.own_symbol(last_r, last_f)
            if not ok_sym:
                bad.append(text)
            got = self.run_to(first, fnear)
            if got is None or not self.from_row(got[1], row):
                bad.append(f"the run from the pin is not one L from row y={g(row)}" + (": " + " ".join(at(*p) for p in got[1]) if got else ""))
            if bad:
                self.say(rule, False, what, "; ".join(bad))
            else:
                self.say(rule, True, what, f"{names} stand in one column at x={g(x)} off row y={g(row)}, {text}")
            return
        if rule == "series-hang":
            self.say(rule, False, what, f"{first} lies at y={g(nt[1])}; a series-hang chain stands")
            return
        # form (b): the series part lies on the row, the rest stand at the far node
        bad = []
        ft = v.tip(first, ffar)
        if not same(nt[1], row) or not same(ft[1], row):
            bad.append(f"{first} does not lie on the row y={g(row)}: tips {at(*nt)} {at(*ft)}")
        rest = chain[1:]
        if rest:
            xs = {round(v.tip(r, n)[0], 2) for r, n, f in rest} | {round(v.tip(r, f)[0], 2) for r, n, f in rest}
            if len(xs) != 1:
                bad.append("the hang past it is not in one column: x=" + ", ".join(str(g(x)) for x in sorted(xs)))
            else:
                hx = xs.pop()
                if abs(abs(hx - ft[0]) - 0) > EPS and abs(abs(hx - ft[0]) - G) > EPS:
                    bad.append(f"the hang stands at x={g(hx)}, not on the far tip x={g(ft[0])} or a grid past it")
            last_r, _ln, last_f = chain[-1]
            ok_sym, text = self.own_symbol(last_r, last_f)
            if not ok_sym:
                bad.append(text)
        if bad:
            self.say(rule, False, what, "; ".join(bad))
        else:
            self.say(rule, True, what, f"{first} lies on row y={g(row)}, {' '.join(r for r, _n, _f in rest)} stand off its far node at x={g(ft[0])}")

    def under_body(self, ref, a):
        """A part across one left pin and one right pin of the anchor, lying
        under the body (pin-blocks.md, Templates: Under the body): None when it
        is not under the body, else (what it is, what is wrong). Each end comes
        up to its own pin's row in one bend."""
        from .place import part_rect
        v = self.v
        two = self.two_tips(ref)
        if not same(two[0][1], two[1][1]):
            return None
        y = two[0][1]
        body = part_rect(v.layout, a)
        if not y < body[1] - 1e-6:
            return None
        bad = []
        for q in v.pins(ref):
            net = v.net(ref, q)
            mine = [num for num in v.pins(a) if net is not None and v.net(a, num) is net]
            if len(mine) != 1:
                return None
            row = v.tip(a, mine[0])[1]
            ws = [w for w in v.wires if net is not None and w.net == net.name
                  and any(e and e[0] == "pin" and e[1] == ref and e[2] == q for e in (w.end1, w.end2))]
            if not ws:
                bad.append(f"{ref}.{q} has no wire up to {a}.{mine[0]}'s row")
                continue
            pts = list(ws[0].points)
            # a wire from the pin itself (a net with nothing else on it: no flag, no run to tee onto)
            # leaves along the pin first, and that leg is the pin's run, not a bend of the part's wire
            for at_pin in (ws[0].end1, ws[0].end2):
                if tuple(at_pin[:3]) == ("pin", a, mine[0]) and len(pts) >= 3:
                    if not (same(pts[0][0], v.tip(a, mine[0])[0]) and same(pts[0][1], row)):
                        pts.reverse()
                    if same(pts[0][1], row) and same(pts[1][1], row):
                        pts = pts[1:]
                    break
            ends_y = [p[1] for p in (pts[0], pts[-1])]
            if bends(pts) > 1 or not any(same(e, row) for e in ends_y):
                bad.append(f"{ref}.{q}'s wire does not come up to {a}.{mine[0]}'s row y={g(row)} in one bend: "
                           + " ".join(at(*p) for p in pts))
        return (f"lies flat under the body at y={g(y)}, each end up to its pin's run in one bend", bad)

    def side_end_of(self, ref):
        """(anchor, side pin, end pin) when this two-pin part runs from one of an anchor's side
        pins to the same anchor's top or bottom pin, alone or as a link of a chain whose nodes
        between join only the chain's own parts and flags (an LM317 charger's R3 from VO to the
        battery's node and R1 on to ADJ); None otherwise."""
        if os.environ.get("SCH_SIDE_TO_END", "1") == "0":
            return None
        v = self.v
        pins = v.pins(ref)
        if len(pins) != 2:
            return None
        nets = [v.net(ref, q) for q in pins]
        if any(n is None for n in nets) or nets[0] is nets[1]:
            return None

        def walk(net, came: str, depth: int = 0):
            """From a part's far net on through lone two-pin links: [the nets reached], ending at an anchor's net."""
            out = [net]
            while depth < 4 and net is not None and not net.power \
                    and not any(r in self.anchors for r, _n in net.pins):
                more = [(r, n) for r, n in net.pins if r != came]
                if len(more) != 1 or more[0][0] not in self.sub.parts or len(v.pins(more[0][0])) != 2 \
                        or self.sub.parts[more[0][0]].kind != "passive":
                    return out
                r, n = more[0]
                q = next(x for x in v.pins(r) if x != n)
                net, came, depth = v.net(r, q), r, depth + 1
                out.append(net)
            return out
        ends_a, ends_b = walk(nets[0], ref)[-1], walk(nets[1], ref)[-1]
        for a in self.anchors:
            if a == ref:
                continue
            for s_net, e_net in ((ends_a, ends_b), (ends_b, ends_a)):
                if s_net is None or e_net is None or e_net.power:
                    continue
                side = [n for n in v.pins(a) if v.net(a, n) is s_net and round(v.dir(a, n)[0]) != 0]
                end = [n for n in v.pins(a) if v.net(a, n) is e_net and round(v.dir(a, n)[0]) == 0]
                if side and end:
                    return (a, side[0], end[0])
        return None

    def side_to_end(self, ref):
        """A part across one anchor's side pin and the same anchor's top or
        bottom pin (pin-blocks.md, Templates: Side pin to end pin): a triac's
        or an SCR's gate resistor to its own cathode. None when it is not
        one, else (what it is, what is wrong). It stands off the side pin's
        row to the end pin's net, or lies on that net's run; each tip meets
        its net straight or in one bend."""
        found = self.side_end_of(ref)
        if found is None:
            return None
        v = self.v
        pins = v.pins(ref)
        nets = [v.net(ref, q) for q in pins]
        bad = []
        for q, net in zip(pins, nets):
            t = v.tip(ref, q)
            best = None
            for w in v.wires:
                if w.net != net.name:
                    continue
                pts = w.points
                if same(pts[0][0], t[0]) and same(pts[0][1], t[1]) or same(pts[-1][0], t[0]) and same(pts[-1][1], t[1]):
                    b = bends(pts)
                elif any(_on_segment(t, p, r) for p, r in zip(pts, pts[1:])):
                    b = 0                          # a tee onto the run
                else:
                    continue
                best = b if best is None else min(best, b)
            if best is None:
                bad.append(f"{ref}.{q} has no wire on {net.name}")
            elif best > 1:
                bad.append(f"{ref}.{q}'s wire to {net.name} bends {best} times")
        a, s, e = found
        how = "stands" if self.stands(ref) else "lies"
        return (f"{how} from {a}.{s}'s net to {a}.{e}'s (side pin to end pin), each tip straight or one bend", bad)

    def parallel(self, ref, side, nums):
        """A bridge across the same two pins as another bridge, lying over it
        (pin-blocks.md, Templates: Bridges across one pin pair): None when it
        is not one, else (what it is, what is wrong). Its tips stand over the
        other's, and each of its runs leaves the other's run (a tee, no pin
        tip) with one bend into its tip."""
        v = self.v
        if len(nums) != 2 or not self.lies(ref):
            return None
        mine = sorted(self.two_tips(ref))
        nets = {v.net(side.anchor, n).name for n in nums}
        under = None
        for other in self.parts_of_side[(side.anchor, side.sgn)]:
            if other == ref or self.survey.get(other, (None,))[0] != self.T.BRIDGE or not self.lies(other):
                continue
            if {v.net(other, q).name for q in v.pins(other) if v.net(other, q) is not None} != nets:
                continue
            theirs = sorted(self.two_tips(other))
            if all(same(m[0], t[0]) for m, t in zip(mine, theirs)) and mine[0][1] > theirs[0][1] + EPS:
                under = other
                break
        if under is None:
            return None
        bad = []
        for q in v.pins(ref):
            n = v.net(ref, q)
            runs = [w for w in v.wires if w.net == n.name and any(e[0] == "pin" and e[1] == ref and e[2] == q for e in (w.end1, w.end2))]
            if not runs:
                bad.append(f"{ref}.{q} has no run")
            elif any(e[0] == "pin" and e[1] == side.anchor for e in (runs[0].end1, runs[0].end2)):
                bad.append(f"{ref}.{q}'s run leaves the pin, not the run of {under}")
            elif bends(runs[0].points) > 1:
                bad.append(f"{ref}.{q}'s run bends {bends(runs[0].points)} times: " + " ".join(at(*p) for p in runs[0].points))
        if v.layout.placements[ref].text_side != 2:
            bad.append("its labels do not both stand over the body (text_side 2)")
        return (f"lies over {under} across the same pins, its tips over {under}'s, each run one bend off {under}'s", bad)

    def upright(self, ref, side):
        """A bridge standing between its two rows (pin-blocks.md, Templates:
        Bridge between the rows): None when it is not one, else (what it is,
        what is wrong). Its tips stand in one column between the two rows, no
        other row of the side between them, and each row runs straight from
        its pin past the column."""
        v = self.v
        a = side.anchor
        nums = [num for num in side.rows if any(v.net(a, num) is v.net(ref, q) and v.net(a, num) is not None for q in v.pins(ref))]
        if len(nums) < 2 or not self.stands(ref) or self.lies(ref):
            return None
        tips = self.two_tips(ref)
        x = tips[0][0]

        def straight(num) -> bool:
            """The pin's row runs straight from its tip (a jogged row: from its jog) past x."""
            y = side.rows[num]
            tx = side.jogs[num][0] if num in side.jogs else v.tip(a, num)[0]
            net = v.net(a, num)
            lo, hi = min(tx, x), max(tx, x)
            for w in v.wires:
                if w.net != net.name:
                    continue
                # the wire's points on the row, in one unbroken horizontal stretch
                run = []
                for q in w.points:
                    if same(q[1], y):
                        run.append(q[0])
                    elif run:
                        break
                if run and min(run) - EPS <= lo and max(run) + EPS >= hi:
                    return True
            return False
        # a net on several pins of the side (a FET's sources) is the row its run leaves
        # along, the one running straight past the column, else its nearest to the other
        by_net: dict = {}
        for num in nums:
            by_net.setdefault(v.net(a, num).name, []).append(num)
        if len(by_net) != 2 or (len(nums) != 2 and not side.jogs):
            return None
        picked = []
        for _n, ns in by_net.items():
            ok = [n_ for n_ in ns if straight(n_)]
            picked.append((ok or ns)[0] if len(ns) == 1 or ok else None)
        if None in picked:
            return None
        upper, lower = sorted(picked, key=lambda n: -side.rows[n])
        yu, yl = side.rows[upper], side.rows[lower]
        if not all(yl - EPS <= t[1] <= yu + EPS for t in tips):
            return None
        bad = []
        own = {n_ for ns in by_net.values() for n_ in ns}
        if any(yl + EPS < y < yu - EPS for n_, y in side.rows.items() if n_ not in own):
            bad.append("another row of the side runs between its rows")
        for num in (upper, lower):
            if not straight(num):
                bad.append(f"{a}.{num}'s row does not run straight from its tip past x={g(x)}")
        jog = [f"{a}.{n_}'s jogged" for n_ in (upper, lower) if n_ in side.jogs]
        return (f"stands between the rows y={g(yl)}..{g(yu)} at x={g(x)}, each row straight"
                + (f" ({', '.join(jog)} a grid or two off its pin)" if jog else ""), bad)

    def pieces(self, net) -> list:
        """The tile's pins of a net, grouped by wire alone (a flag is no
        connection): [(set of (ref, num), set of the flag nets its wires end on)]."""
        v = self.v
        ws = [w for w in v.wires if w.net == net.name]

        def on(t, w) -> bool:
            return any(_on_segment(t, p, q) for p, q in zip(w.points, w.points[1:])) or \
                (len(w.points) == 1 and same(t[0], w.points[0][0]) and same(t[1], w.points[0][1]))
        n_w = len(ws)
        parent = list(range(n_w))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def join(i, j):
            parent[find(i)] = find(j)
        for i, w in enumerate(ws):
            for j, w2 in enumerate(ws):
                if i < j and (any(on(e, w2) for e in (w.points[0], w.points[-1]))
                              or any(on(e, w) for e in (w2.points[0], w2.points[-1]))):
                    join(i, j)
        pins_on: dict = {}
        for r in self.refs:
            for n in v.pins(r):
                m = v.net(r, n)
                if m is None or m.name != net.name:
                    continue
                t = v.tip(r, n)
                hit = [i for i, w in enumerate(ws) if on(t, w) or ("pin", r, n) in (w.end1, w.end2)]
                for i in hit[1:]:
                    join(hit[0], i)              # one pin on two wires joins them
                pins_on[(r, n)] = hit
        groups: dict = {}
        for pin_, hit in pins_on.items():
            key = find(hit[0]) if hit else ("bare",) + pin_
            groups.setdefault(key, set()).add(pin_)
        out = []
        for k, pins in groups.items():
            boxes = set()
            if not isinstance(k, tuple):
                for i, w in enumerate(ws):
                    if find(i) == k:
                        for e in (w.end1, w.end2):
                            po = v.ports.get(tuple(e[1:3])) if e[0] == "port" else None
                            if po is not None and po.kind == "net":
                                boxes.add(po.net)
            out.append((pins, boxes))
        return out

    def wired_to(self, ref: str, num: str, anchor: str):
        """Whether part pin ref.num reaches a pin of `anchor` on its net by wire
        alone (a flag is no connection): None when it does, else what it reaches."""
        v = self.v
        net = v.net(ref, num)
        if net is None or net.power:
            return None                          # a power net is its symbols, never a wire
        if not any(v.net(anchor, n) is net for n in v.pins(anchor)):
            return None
        for pins, boxes in self.pieces(net):
            if (ref, num) in pins:
                if any(r == anchor for r, _n in pins):
                    return None
                return f"{ref}.{num} reaches {anchor} on {net.name} only through " + \
                    (f"a {', '.join(sorted(boxes))} flag" if boxes else "no wire")
        return None

    def comb_tooth(self, ref, side):
        """pin-blocks.md Templates, Bridges sharing a pin: one of two or more
        bridges from one shared pin, each to a pin of its own, lies on its own
        pin's row, that row straight into its near end, the shared row running
        on with one bend down (or up) into its far end. (what, bad) or None
        when the part is no tooth of a comb."""
        from .pinblocks import _bridge_combs
        v, a = self.v, side.anchor
        ugly = [(r, t, p) for r, (t, p) in self.survey.items()
                if t == self.T.BRIDGE and p is not None and p[0] == a and p[1] in side.rows and r in self.refs]
        combs = _bridge_combs(self.sub, self.sub.parts[a], ugly, side.rows)
        if ref not in combs:
            return None
        shared = combs[ref]
        own = next((num for num in side.rows if num != shared and v.net(a, num) is not None
                    and any(v.net(a, num) is v.net(ref, q) for q in v.pins(ref))), None)
        if own is None:
            return None
        bad = []
        if not self.lies(ref):
            bad.append("does not lie flat")
        y = self.two_tips(ref)[0][1]
        if not same(y, side.rows[own]):
            bad.append(f"lies at y={g(y)}, not on its own pin's row y={g(side.rows[own])}")
        for num, limit, word in ((own, 0, "its own row runs straight in"), (shared, 1, "the shared row drops into it with one bend")):
            net = v.net(a, num)
            runs = [w.points for w in v.wires if w.net == net.name and any(e[0] == "pin" and e[1] == ref for e in (w.end1, w.end2))]
            if not runs:
                bad.append(f"{a}.{num} has no run to the tooth")
            elif bends(runs[0]) > limit + (1 if limit and self.hooked(runs[0], ref) else 0):
                # the shared row may run a grid past the far tip and come back into it (lead-straight)
                bad.append(f"{a}.{num}'s run bends {bends(runs[0])} times ({word}): " + " ".join(at(*p) for p in runs[0]))
        if v.layout.placements[ref].text_side != 2:
            bad.append("its labels do not both stand over the body (text_side 2)")
        po = v.ports.get((a, own))
        if po is not None and po.kind == "net" and same(po.y, side.rows[own]):
            bad.append(f"{a}.{own}'s {po.net} flag sits on the row at {at(po.x, po.y)}, mid-wire; a bridged row's flag tees off it")
        return (f"a tooth of the comb on {a}.{shared}: lies on {a}.{own}'s row y={g(y)}, the shared row dropping into its far end", bad)

    def bridge(self, ref, pin, side) -> None:
        v = self.v
        a, sgn = side.anchor, side.sgn
        nums = [num for num in side.rows if any(v.net(a, num) is v.net(ref, q) and v.net(a, num) is not None for q in v.pins(ref))]
        what = f"{ref} ({a}.{' '.join(sorted(nums, key=lambda n: -side.rows[n]))})"
        # a bridge's two ends are wires to the anchor's pins: a pair of flags inside
        # the block where a wire should run is not a wire (powerin-protected-rail's D2
        # and C2 across Q1's gate and source, laid far out behind GATE and SRC boxes)
        from .place import two_pins
        try:
            ends_ = [q.number for q in two_pins(self.sub.parts[ref], self.sub)]
        except Exception:
            ends_ = list(v.pins(ref))
        unwired = [u for u in (self.wired_to(ref, q, a) for q in ends_) if u is not None]
        if unwired:
            self.say("bridge", False, what, "; ".join(unwired) + ": a bridge's ends are wires inside the block")
            return
        up = self.upright(ref, side)
        if up is not None:
            self.say("bridge", not up[1], what, "; ".join(up[1]) if up[1] else up[0])
            return
        tie = self.side_to_end(ref) if len(nums) != 2 else None
        if tie is not None:
            self.say("bridge", not tie[1], what, "; ".join(tie[1]) if tie[1] else tie[0])
            return
        if len(nums) != 2:
            tips = self.two_tips(ref)
            row = side.rows[pin[1]]
            under = self.under_body(ref, a) if self.lies(ref) else None
            if under is not None and not under[1]:
                self.say("bridge", True, f"{ref} ({a}.{pin[1]})", f"across pins on two sides: {under[0]}")
            elif under is not None:
                self.say("bridge", False, f"{ref} ({a}.{pin[1]})", f"across pins on two sides, under the body: " + "; ".join(under[1]))
            elif self.lies(ref) and same(tips[0][1], row):
                self.say("bridge", True, f"{ref} ({a}.{pin[1]})", f"across pins on two sides: lies flat on the row y={g(row)} past everything; the other pin's wire is the router's")
            else:
                self.say("bridge", False, f"{ref} ({a}.{pin[1]})", f"across pins on two sides, but not flat on the pin's row y={g(row)}: tips {at(*tips[0])} {at(*tips[1])}")
            return
        par = self.parallel(ref, side, nums)
        if par is not None:
            self.say("bridge", not par[1], what, "; ".join(par[1]) if par[1] else par[0])
            return
        comb = self.comb_tooth(ref, side)
        if comb is not None:
            self.say("bridge", not comb[1], what, "; ".join(comb[1]) if comb[1] else comb[0])
            return
        upper, lower = sorted(nums, key=lambda n: -side.rows[n])
        bad = []
        tips = {q: v.tip(ref, q) for q in v.pins(ref)}
        two = self.two_tips(ref)
        offset = not same(two[0][0], two[1][0]) and not same(two[0][1], two[1][1])
        if offset:
            # its two wired pins leave at two heights (hub-ch334p's crystal module, its
            # load caps inside): no turn lays them on one row; it stands past everything
            # (ugly-far-out) and each row's run reaches its pin
            self.say("bridge", True, what, f"a part whose pins sit at two heights, past everything at x={g(min(t[0] for t in two))}..{g(max(t[0] for t in two))}; its rows' runs reach its pins")
            return
        # a flying part at its pins (Templates: Flying cap) is this drawing there, before the side's columns
        fly = self.at_pins(ref, side)
        here = fly is not None and not fly[2]
        if not self.lies(ref):
            bad.append("does not lie flat")
        y = list(tips.values())[0][1]
        if not same(y, side.rows[upper]):
            bad.append(f"lies at y={g(y)}, not on the upper pin's row y={g(side.rows[upper])}")
        for num, limit, word in ((upper, 0, "the upper row runs straight in"), (lower, 4, "the lower row has one bend, or the U's three, and a hook back into the far tip")):
            runs = [(w, pts) for w, pts in v.wires_at((a, num)) if (w.end1[0] == "pin" and w.end1[1] == ref) or (w.end2[0] == "pin" and w.end2[1] == ref)]
            if not runs:
                # the run may be joined by vertex (one run per row): any wire of the net ending on the bridge
                net = v.net(a, num)
                runs = [(w, w.points) for w in v.wires if w.net == net.name and any(e[0] == "pin" and e[1] == ref for e in (w.end1, w.end2))]
            if not runs:
                bad.append(f"{a}.{num} has no run to the bridge"); continue
            b = bends(runs[0][1])
            # the lower row may run a grid past the far tip and come back along the pin into it
            # (lead-straight): the one bend, or the U's three, and the hook's one more
            rp = runs[0][1]
            hooked = len(rp) >= 3 and same(rp[-1][1], rp[-2][1]) and same(abs(rp[-1][0] - rp[-2][0]), G)
            if here and limit == 4 and b > (2 if hooked else 1):
                # at the pins nothing stands in the lower row's way: no U under the part
                bad.append(f"{a}.{num}'s run bends {b} times (at its pins the lower row runs straight on past the far tip "
                           f"and turns once into it, a hook back along the pin its second bend): " + " ".join(at(*p) for p in runs[0][1]))
            elif (limit == 0 and b > 0) or (limit == 4 and b not in ((0, 1, 2, 3, 4) if hooked else (0, 1, 3))):
                bad.append(f"{a}.{num}'s run bends {b} times ({word}): " + " ".join(at(*p) for p in runs[0][1]))
        # labels over it; before its near end (-2) where a row of the side runs a grid or two over
        # it and leaves them no room there (a gain resistor between an amplifier's two input rows)
        crowded = any(y + EPS < ry <= y + 2 * G + EPS for ry in side.rows.values())
        ts = v.layout.placements[ref].text_side
        # a flying part at its pins stands among the side's rows: with a run over it, its labels under it or before its end
        if here and (crowded or self.run_over(ref)):
            if ts not in (2, 3, -2):
                bad.append("its labels do not stand together: over the body (text_side 2), or with a run a grid or two "
                           "over it, under it (text_side 3) or before its end (text_side -2)")
        elif ts != 2 and not (crowded and ts == -2):
            bad.append("its labels do not both stand over the body (text_side 2)"
                       + ("; with a row a grid or two over it, before its near end (text_side -2)" if crowded else ""))
        for num in (upper, lower):
            po = v.ports.get((a, num))
            if here:
                continue                         # at the pins a row runs on past the part to its flag in the side's column (at_pins holds it past the far tip)
            if po is not None and po.kind == "net" and same(po.y, side.rows[num]):
                bad.append(f"{a}.{num}'s {po.net} flag sits on the row at {at(po.x, po.y)}, mid-wire; a bridged row's flag tees off it")
        if bad:
            self.say("bridge", False, what, "; ".join(bad))
        else:
            self.say("bridge", True, what, (f"flies across the two pins and lies at them, on the upper row y={g(y)} at "
                                            f"x={g(min(t[0] for t in tips.values()))}..{g(max(t[0] for t in tips.values()))}, "
                                            f"labels {({2: 'over it', 3: 'under it', -2: 'before its end'}).get(ts, 'over it')}") if here else
                     f"lies on the upper row y={g(y)} at x={g(min(t[0] for t in tips.values()))}..{g(max(t[0] for t in tips.values()))}, labels over it")

    def hooked(self, pts, ref) -> bool:
        """The run ends in a hook into one of `ref`'s tips: its last leg a grid along the pin's line,
        arriving from past the tip (lead-straight)."""
        for t, q in ((pts[-1], pts[-2]), (pts[0], pts[1])) if len(pts) >= 3 else ():
            for num in self.v.pins(ref):
                tt, d = self.v.tip(ref, num), self.v.dir(ref, num)
                if same(tt[0], t[0]) and same(tt[1], t[1]) and same(q[0], t[0] + d[0] * G) and same(q[1], t[1] + d[1] * G):
                    return True
        return False

    def rail_to_rail(self, ref, pin) -> None:
        v = self.v
        what = ref
        bad = []
        if not self.lies(ref):
            bad.append("does not lie flat")
        body = v.body_box(pin[0])
        # a chain from rail to rail (T.rail_chain): a joint between two of its parts is a
        # straight run along the row to the next part's tip, not a symbol
        joints = {}
        chain = self.T.rail_chain(self.sub, ref) or []
        for (r1, _f1, t1), (r2, f2, _t2) in zip(chain, chain[1:]):
            joints[(r1, t1)] = (r2, f2)
            joints[(r2, f2)] = (r1, t1)
        for num in v.pins(ref):
            t = v.tip(ref, num)
            po = v.ports.get((ref, num))
            if (ref, num) in joints:
                other = joints[(ref, num)]
                if other[0] not in v.layout.placements:
                    bad.append(f"{other[0]}, next in its chain from rail to rail, is not drawn")
                elif not same(v.tip(*other)[1], t[1]):
                    bad.append(f"{ref}.{num} at {at(*t)} and {other[0]}.{other[1]} at {at(*v.tip(*other))}, "
                               f"a joint of its chain from rail to rail, are not on one row")
                continue
            if po is None and self.beside_column(ref, num) is not None:
                continue                         # joined to the anchor's own column of that rail, under its one symbol
            if po is None or po.kind not in ("vcc", "gnd"):
                bad.append(f"no symbol on {ref}.{num}")
            elif not (same(po.x, t[0]) or same(po.x, t[0] + v.dir(ref, num)[0] * G)) or po.y <= t[1]:
                # on the tip's column, or a grid out along the pin (lead-straight)
                bad.append(f"{ref}.{num}'s symbol at {at(po.x, po.y)} does not stand up from the tip {at(*t)}")
        if v.layout.placements[ref].y < body[3]:
            bad.append(f"at y={g(v.layout.placements[ref].y)}, under the body top {g(body[3])}: not in the row above the block")
        self.say("rail-to-rail", not bad, what, "; ".join(bad) if bad else
                 f"lies at y={g(v.layout.placements[ref].y)} with a symbol standing at each end"
                 + (" of its chain" if chain else ""))

    def forks(self) -> None:
        """One above, two below: a series part from a side pin to a node, two
        or three passives from the node each to ground or a rail."""
        v = self.v
        from .place import two_pins
        for ref, (t, pin) in sorted(self.survey.items()):
            if ref not in self.refs or pin is None or pin[0] not in self.anchors or self.via(ref):
                continue
            if t not in (self.T.SERIES_FLAG, self.T.SERIES_HANG):
                continue
            d = v.dir(*pin)
            if round(d[0]) == 0:
                continue
            side = self.sides.get((pin[0], round(d[0])))
            if side is None:
                continue
            near, far = self.near_far(ref, pin)
            node = self.sub.net_of(ref, far)
            if node is None or node.power or self.T.anchors_on(self.sub, node, ref):
                continue
            legs = []
            for r, n in node.pins:
                if r == ref or self.sub.parts[r].kind != "passive":
                    continue
                la, lb = two_pins(self.sub.parts[r], self.sub)
                lnear = la if la.number == n else lb
                lfar = lb if lnear is la else la
                end = self.sub.net_of(r, lfar.number)
                if end is None or self.T.kind(end) not in ("gnd", "vcc"):
                    legs = None; break
                legs.append((r, lnear.number, lfar.number, self.T.kind(end) == "vcc"))
            if not legs or not 2 <= len(legs) <= 3:
                continue
            row = side.rows[pin[1]]
            nt, ft = v.tip(ref, near), v.tip(ref, far)
            what = f"{ref} + {' '.join(r for r, _n, _f, _u in legs)} ({pin[0]}.{pin[1]})"
            bad = []
            downs = [l for l in legs if not l[3]]
            ups = [l for l in legs if l[3]]
            if self.stands(ref):
                # the signed sheet: R1 stands, its near tip a grid under the run; the node a grid under its foot
                if not same(nt[1], row - G):
                    bad.append(f"{ref}'s near tip at y={g(nt[1])} is not a grid under the row y={g(row)}")
                y_node = ft[1] - G
                xs = sorted((v.tip(r, n)[0] for r, n, _f, _u in downs), key=lambda x: side.out(x))
                if downs and not same(xs[0], ft[0]):
                    bad.append(f"the first ground leg stands at x={g(xs[0])}, not in {ref}'s column x={g(ft[0])}")
                for (r, n, f, up) in legs:
                    lt = v.tip(r, n)
                    if not up and lt[1] > y_node - G + EPS:
                        bad.append(f"{r}'s near tip at y={g(lt[1])} is not under the node y={g(y_node)}")
                    po = v.ports.get((r, f))
                    if po is None or po.kind != ("vcc" if up else "gnd"):
                        bad.append(f"no symbol on {r}.{f}")
                    elif not up and not same(po.y, v.tip(r, f)[1] - G):
                        bad.append(f"{r}'s ground at {at(po.x, po.y)} is not a grid under its foot")
                gys = {round(v.ports[(r, f)].y, 2) for r, _n, f, up in downs if (r, f) in v.ports}
                if len(gys) > 1:
                    bad.append("the ground legs' symbols are not level: y=" + ", ".join(str(g(y)) for y in sorted(gys)))
                if side.baseline is not None and gys and not same(gys.copy().pop(), side.baseline):
                    bad.append(f"the legs' grounds at y={g(gys.copy().pop())} are off the baseline y={g(side.baseline)}")
                for i, (r, n, _f, _u) in enumerate(sorted(downs, key=lambda l: side.out(v.tip(l[0], l[1])[0]))[1:], 1):
                    want = ft[0] + side.sgn * FORK_PITCH * G * i
                    if not same(v.tip(r, n)[0], want):
                        bad.append(f"{r} stands at x={g(v.tip(r, n)[0])}, not {g(FORK_PITCH)} grids out from the column (x={g(want)})")
                form = "standing"
            else:
                # one leg up and one down at most lie the series part on the row, the legs in one column a grid past its far tip
                if len(ups) > 1 or len(downs) > 1:
                    bad.append(f"{ref} lies, but two legs go one way: the divider stands")
                if not same(nt[1], row) or not same(ft[1], row):
                    bad.append(f"{ref} does not lie on the row y={g(row)}")
                lxs = {round(v.tip(r, n)[0], 2) for r, n, _f, _u in legs}
                if len(lxs) != 1:
                    bad.append("the legs are not in one column: x=" + ", ".join(str(g(x)) for x in sorted(lxs)))
                elif not same(lxs.copy().pop(), ft[0] + side.sgn * G):
                    bad.append(f"the legs stand at x={g(lxs.copy().pop())}, not a grid past the far tip x={g(ft[0])}")
                for (r, n, f, up) in legs:
                    po = v.ports.get((r, f))
                    if po is None or po.kind != ("vcc" if up else "gnd"):
                        bad.append(f"no symbol on {r}.{f}")
                form = "lying"
            flag = next((po for p, po in v.ports.items() if po.kind == "net" and po.net == node.name), None)
            if flag is not None:
                y_node = row if form == "lying" else ft[1] - G
                if not same(flag.y, y_node):
                    bad.append(f"the node's {flag.net} flag at {at(flag.x, flag.y)} is off the node row y={g(y_node)}")
            self.say("one-above-two-below", not bad, what, "; ".join(bad) if bad else f"the {form} form: legs {' '.join(r for r, _n, _f, _u in legs)}"
                     + (f", {flag.net} on the node row" if flag else ""))

    def output_filters(self) -> None:
        v = self.v
        from .templates import is_output_filter as _is_output_filter, rail_name as _rail_name
        for ref, (t, pin) in sorted(self.survey.items()):
            if ref not in self.refs or pin is None or pin[0] not in self.anchors:
                continue
            pnet = self.sub.net_of(*pin)
            if not _is_output_filter(self.sub, ref, t, pnet):
                continue
            d = v.dir(*pin)
            if round(d[0]) == 0:
                continue
            side = self.sides.get((pin[0], round(d[0])))
            near, far = self.near_far(ref, pin)
            rail = self.sub.net_of(ref, far)
            row = side.rows[pin[1]]
            nt, ft = v.tip(ref, near), v.tip(ref, far)
            what = f"{ref} -> {rail.name} ({pin[0]}.{pin[1]})"
            bad = []
            if not (self.lies(ref) and same(nt[1], row)):
                bad.append(f"the inductor does not lie on the switch row y={g(row)}")
            # the caps, and a resistor with its cap in series, from the rail to ground: one
            # column each (`T.filter_columns`, the placer's own list)
            columns = [c for c in self.T.filter_columns(self.sub, rail, self.refs)
                       if (len(c) > 1 or self.survey.get(c[0][0], (None,))[0] == self.T.BYPASS)
                       and all(r_ not in self.made_parts and r_ not in self.apart for r_, _a, _b in c)]
            caps = [c[0][0] for c in columns]
            xs = []
            # the decoupling pitch per cap, a step grown by whole grids where the cap
            # before's text needs it (pinblocks._filter_pitches, the placer's own measure)
            from .pinblocks import _filter_pitches
            from .model import Layout as _Layout
            pitches = _filter_pitches(_Layout(circuit=self.sub, placements={}), self.sub, columns, side.sgn)
            for i, c in enumerate(caps, 1):
                cx = v.tip(c, v.pins(c)[0])[0]
                xs.append(cx)
                if not self.stands(c):
                    bad.append(f"{c} does not stand")
                want = ft[0] + side.sgn * pitches[i - 1] * G
                if not same(cx, want):
                    bad.append(f"{c} at x={g(cx)}, not {g(pitches[i - 1])} grids past the node per cap at the pitch "
                               f"(x={g(want)}; more than {g(DECOUPLE_PITCH)} where the cap before's text needs it)")
            x_sym = xs[-1] if xs else ft[0] + side.sgn * G
            # a post filter lying on past the caps (T.post_filter): the row runs on through
            # it, and the rail's symbol stands two grids past the last cap, where it goes on
            post = self.T.post_filter(self.sub, rail)
            if post is not None and xs and post[0] in self.refs and self.lies(post[0]) \
                    and same(v.tip(post[0], post[1])[1], row):
                x_sym = xs[-1] + side.sgn * 2 * G
            # a negative rail's row goes on past the last cap to its symbol turned down
            # (pinblocks.NEG_PAST, place.negative_rail)
            from .place import negative_rail
            from .pinblocks import neg_past
            neg = negative_rail(rail) and post is None
            y_sym = row - G if neg else row + G
            if neg and xs:
                x_sym = xs[-1] + side.sgn * neg_past(v.layout, caps[-1], xs[-1], side.sgn) * G
            rails_ = [po for p, po in v.ports.items() if po.kind == "vcc" and po.net == rail.name and p[0] in self.refs]
            sym = next((po for po in rails_ if same(po.x, x_sym) and same(po.y, y_sym)), None)
            if sym is None:
                bad.append(f"no {rail.name} symbol {'at the row' + chr(39) + 's end' if neg else 'over the last cap'} at {at(x_sym, y_sym)}"
                           + (": " + ", ".join(at(po.x, po.y) for po in rails_) if rails_ else ""))
            diode = [r for r, (dt, dp) in self.survey.items() if dt == self.T.HANG_GND and dp == pin and r in self.refs and r != ref]
            for dref in diode:
                dx = v.tip(dref, v.pins(dref)[0])[0]
                if not self.stands(dref) or side.out(dx) >= side.out(nt[0]):
                    bad.append(f"{dref} is not standing down from the run before the inductor (x={g(dx)}, inductor from {g(nt[0])})")
            # a bootstrap cap bridging the switch pin to its neighbour stands on
            # the run before the inductor, as the datasheet draws it (AP63203
            # fig. 21); past the flags its loop shorted SW and BST onto the rail
            for bref in sorted(r for r in self.filter if r in self.refs and self.survey.get(r, (None,))[0] == self.T.BRIDGE
                               and self.T.is_bootstrap(self.sub, r, {pnet.name})):
                # a cap to a pin on the far side (LMR16030's BOOT) lies over the body
                over = self.boot_over(bref, side, side.out(nt[0]))
                if over is not None:
                    bad += over
                    continue
                # else only a cap to a neighbour on the switch pin's side (AP63203's BST beside SW)
                other = next((self.sub.net_of(bref, q) for q in v.pins(bref)
                              if self.sub.net_of(bref, q) is not None and self.sub.net_of(bref, q).name != pnet.name), None)
                if other is None or not any(r_ == pin[0] and num in side.rows for r_, num in other.pins):
                    continue
                bx = v.tip(bref, v.pins(bref)[0])[0]
                if not self.stands(bref) or not (0 < side.out(bx) < side.out(nt[0])):
                    bad.append(f"the bootstrap cap {bref} does not stand on the switch run between the chip and {ref} (x={g(bx)}, inductor from {g(nt[0])})")
            self.say("output-filter", not bad, what, "; ".join(bad) if bad else f"inductor on row y={g(row)}, caps {' '.join(caps)} at the pitch, symbol at {at(sym.x, sym.y)}")

    def boot_over(self, ref: str, side: "Side", k_part: float):
        """What is wrong with a bootstrap cap across the body (pin-blocks.md, Bootstrap cap across
        the body), its switch pin on `side`, the inductor's near tip `k_part` grids out: None when
        the cap is not that case (the placer's own test), an empty list when it is drawn right."""
        from .pinblocks import boots_across
        from .place import part_item
        from .scene import item_text_rects
        v, a = self.v, side.anchor
        case = boots_across(v.layout, self.sub.parts[a], self.survey, self.sub).get(ref)
        if case is None:
            return None
        boot, switch = case
        name = f"the bootstrap cap {ref}"
        unwired = [u for u in (self.wired_to(ref, q, a) for q in v.pins(ref)) if u is not None]
        if unwired:
            return [f"{name}: " + "; ".join(unwired)]
        bad = []
        left, _bottom, right, top = v.body_box(a)
        tips = self.two_tips(ref)
        if not self.lies(ref) or tips[0][1] < top + EPS:
            return [f"{name} does not lie level over {a}'s body"]
        if abs((tips[0][0] + tips[1][0]) / 2 - (left + right) / 2) > G / 2 + EPS:
            bad.append(f"{name} is not centred over {a}'s body (x={g((tips[0][0] + tips[1][0]) / 2)}, body {g((left + right) / 2)})")
        words = max((r[3] for r in item_text_rects(part_item(v.layout, a)) if r[1] > top - EPS), default=top)
        if tips[0][1] < words + G - EPS:
            bad.append(f"{name}'s row y={g(tips[0][1])} stands within a grid of {a}'s own text")
        if v.layout.placements[ref].text_side != 2:
            bad.append(f"{name}'s labels do not both stand over it (text_side 2)")
        ends = {q: v.net(ref, q) for q in v.pins(ref)}
        for num, pin_net in ((q, n) for q, n in ends.items() if n is not None):
            runs = [w.points if w.end1 == ("pin", ref, num) else list(reversed(w.points))
                    for w in v.wires if ("pin", ref, num) in (w.end1, w.end2)]
            # level off the tip, once down: BOOT's into its pin's row, the other onto the switch row
            limit = 2 if pin_net is v.net(a, boot) else 1
            if len(runs) != 1 or bends(runs[0]) != limit:
                bad.append(f"{name}'s run from {ref}.{num} is not one level lead and one leg down"
                           + (": " + " ".join(at(*p) for p in runs[0]) if runs else ""))
                continue
            if limit == 1:
                x, y = runs[0][-1]
                k = side.out(x)
                bus = max((side.out(bx) for _w, bx in self.buses(side)[0]), default=0.0)
                if not any(same(y, side.rows[n]) for n in switch) or not bus + EPS < k < k_part - EPS:
                    bad.append(f"{name}'s run lands at {at(x, y)}, not on the switch row past "
                               + (f"the bus {g(bus)} out" if bus else "the tip") + " and before the inductor")
        return bad

    def end_pin_columns(self, anchor: str) -> None:
        v = self.v
        for num, dy in self.ends.get(anchor, {}).items():
            tip = v.tip(anchor, num)
            net = v.net(anchor, num)
            # a part on any pad of this pin's stack is a part on this column
            mine = [r for r, (t, p) in self.survey.items()
                    if p is not None and p[0] == anchor and self.drawn_pin(*p) == num and not self.via(r) and r in self.refs
                    and t in (self.T.HANG_GND, self.T.HANG_RAIL, self.T.SERIES_HANG, self.T.SERIES_COL, self.T.BYPASS)
                    and r not in self.filter and r not in self.row_caps]
            # a part from a side pin to this pin (Side pin to end pin: an LM317's R1 from VO to
            # ADJ, read as ADJ's hang to the VOUT rail) draws between its two nets, not on the column
            ties = {r: tie for r in self.refs if r in self.sub.parts for f_ in [self.side_end_of(r)]
                    if f_ is not None and f_[0] == anchor and self.drawn_pin(anchor, f_[2]) == num
                    for tie in [self.side_to_end(r)] if tie is not None}
            mine = [r for r in mine if r not in ties]
            what = f"{anchor}.{num} ({'top' if dy > 0 else 'bottom'})"
            own = "vcc" if dy > 0 else "gnd"
            if dy < 0 and net is not None and net.power and self.T.kind(net) == "vcc" \
                    and os.environ.get("SCH_RAIL_DOWN", "1") != "0" and os.environ.get("SCH_BOTTOM_TEE", "1") != "0":
                own = None       # a supply on a bottom pin: its column ends in its own symbol, its cap to ground tees off
            # a bottom supply pin of a unit standing over its own feedback rows: its declared
            # cap stands beside the unit past the output spine, wholly under the body, its
            # ground down and its own rail symbol up (pinblocks._bypass_beside, below=True);
            # the pin keeps its own symbol on its column
            if dy < 0 and net is not None and net.power:
                from .networks import unit_networks
                under = [box for pa, _pb, box, above, rows, _p in unit_networks(v.layout)
                         if pa[0] == anchor and not above and rows]
                if under:
                    body_ = v.body_box(anchor)
                    beside = [r for r in mine if self.survey[r][0] == self.T.BYPASS
                              and all(not same(v.tip(r, q)[0], tip[0]) and v.tip(r, q)[1] < body_[1] - EPS
                                      for q in v.pins(r))]
                    mine = [r for r in mine if r not in beside]
            col, tees = [], []
            # the column a side-to-end part's far end stands in: the pin's run comes out to
            # its node row there, and the pin's own chain may go on down that column instead
            tie_xs = {round(v.tip(r, q)[0], 2) for r in ties for q in v.pins(r)}
            for r in mine:
                chain = self.chain(r, (anchor, num))
                end = self.T.far_kind(self.sub, chain[-1][0], chain[-1][2]) if chain else None
                if chain and self.T.foot_rail(self.sub, chain[-1][0]):
                    end = "gnd"          # a declared cap's foot on another rail stands where a ground would
                in_tie_col = bool(chain) and all(round(v.tip(cr, q)[0], 2) in tie_xs for cr, cn, cf in chain for q in (cn, cf))
                (col if chain and end == own and not in_tie_col else tees).append((r, chain))
            # one chain stands on the column; a second to the same rail (a cap across the resistor)
            # cannot, and tees off it (expo-rail's C3 beside R1 under Q1A's collector)
            on = [c for c in col if all(same(v.tip(cr, q)[0], tip[0]) for cr, cn, cf in c[1] for q in (cn, cf))]
            if on and len(col) > 1:
                tees += [c for c in col if c is not on[0]]
                col = [on[0]]
            # a pair's tail: its hangs stand off the tail wire between the two halves, each a
            # column of its own (pinblocks._center_tails), and are read as tees
            mate = self.T.pair_tail(self.sub, self.sub.parts[anchor]) if anchor in self.sub.parts else None
            if mate is not None and mate[0] == num and net is not None and not net.power and mate[1] in self.sub.parts:
                span = sorted((tip[0], v.tip(mate[1], mate[2])[0]))
                between = lambda c: all(span[0] + EPS < v.tip(cr, q)[0] < span[1] - EPS for cr, cn, cf in c[1] for q in (cn, cf))
                tees += [c for c in col if between(c)]
                col = [c for c in col if not between(c)]
            # another anchor standing on down this column (a sink under a JFET's source,
            # pinblocks._place_many's "under"): the column is its wire, and the hangs tee off it
            if net is not None and not net.power and any(
                    r != anchor and self.sub.parts[r].kind == "ic" and same(v.tip(r, n)[0], tip[0])
                    and dy * (v.tip(r, n)[1] - tip[1]) > 0 and round(v.dir(r, n)[1]) == -dy
                    for r, n in net.pins if r in self.sub.parts and r in self.refs):
                tees += col
                col = []
            bad = []
            if net is not None and net.power:
                po = v.ports.get((anchor, num))
                # ... or, beside a neighbour end pin a grid or two off carrying its own rail symbol,
                # stepped aside two grids along its column's last branch, up a grid of its own lead
                # off the branch (DS3231M's VBAT beside VCC: on its column it stood a name's width
                # from the other's)
                aside = False
                if po is not None and not same(po.x, tip[0]) and os.environ.get("SCH_RAIL_ASIDE", "1") != "0":
                    got = self.run_to(anchor, num)
                    pts = got[1] if got is not None else []
                    top = max((dy * y_ for x_, y_ in pts if same(x_, tip[0])), default=None)
                    near = [n for n in v.pins(anchor) if n != num and round(v.dir(anchor, n)[1]) == dy
                            and round(v.dir(anchor, n)[0]) == 0 and v.net(anchor, n) is not None
                            and v.net(anchor, n).power and v.net(anchor, n).name != net.name
                            and abs(v.tip(anchor, n)[0] - tip[0]) < 2.5 * G and (anchor, n) in v.ports
                            and same(v.ports[(anchor, n)].x, v.tip(anchor, n)[0])]
                    aside = (bool(near) and top is not None and same(dy * po.y, top + G)
                             and abs(abs(po.x - tip[0]) - 2 * G) < EPS
                             and any(same(x_, po.x) and same(y_, po.y) for x_, y_ in pts))
                if po is None or not (same(po.x, tip[0]) or aside):
                    bad.append(f"its own symbol is not on the pin's column")
            # one chain takes the pin's column; a second in parallel with it (a capacitor across the
            # resistor, on a PNP's collector now that it points down) tees off the pin's run into a
            # column of its own, and is read as any tee is
            on_col = [r for r, chain in col if all(same(v.tip(cr, q)[0], tip[0]) for cr, cn, cf in chain for q in (cn, cf))]
            if on_col and len(col) > 1:
                tees += [(r, chain) for r, chain in col if r not in on_col]
                col = [(r, chain) for r, chain in col if r in on_col]
            for r, chain in col:
                for cr, cn, cf in chain:
                    for q in (cn, cf):
                        if not same(v.tip(cr, q)[0], tip[0]):
                            bad.append(f"{cr}.{q} at x={g(v.tip(cr, q)[0])} is off the pin's column x={g(tip[0])}")
                lr, _ln, lf = chain[-1]
                ok_sym, text = self.own_symbol(lr, lf)
                if not ok_sym:
                    bad.append(text)
            rows: dict = {}                      # the way a hang stands from its row -> {row y: [hang]}
            for r, chain in tees:
                first = chain[0] if chain else None
                if first is None:
                    continue
                got = self.run_to(first[0], first[1])
                if got is not None and len(got[1]) >= 2:
                    end_net = self.sub.net_of(chain[-1][0], chain[-1][2])
                    ry, ny = got[1][-2][1], got[1][-1][1]
                    if end_net is not None and end_net.power and same(got[1][-2][0], got[1][-1][0]) and not same(ry, ny):
                        rows.setdefault(1 if ny > ry else -1, {}).setdefault(round(ry, 3), []).append(r)
                if got is not None:
                    # from where it leaves the column: the last tee ends the
                    # column's own wire, which turned up the pin first
                    # (expo-rail's C3 on Q1A's collector)
                    pts = got[1]
                    k = max((i for i, (x_, _y) in enumerate(pts) if same(x_, tip[0])), default=0)
                    got = (got[0], pts[k:])
                if got is None or bends(got[1]) > 1:
                    bad.append(f"{r}'s run from the column bends more than once" if got else f"{r} has no run")
                passed = self.end_hang_passes(anchor, num, dy, tees, got) if got is not None and not col else None
                if passed:
                    bad.append(passed)
                # a top pin's hang back down to ground (a supply unit's bypass cap) stands its ground on
                # one row with the chip's own ground pins on its bottom edge, when it stands beside
                # the body; one lifted over a tall chip (gpio-in-lv's C1) keeps its short stub
                lr, _ln, lf = chain[-1]
                gnet = self.sub.net_of(lr, lf)
                gp = v.ports.get((lr, lf))
                if dy > 0 and gnet is not None and gnet.power and self.T.kind(gnet) == "gnd" and gp is not None \
                        and gp.y < v.body_box(anchor)[3] - EPS:
                    mine_g = [v.ports[(anchor, n)] for n in v.pins(anchor) if v.net(anchor, n) is not None and v.net(anchor, n).name == gnet.name
                              and round(v.dir(anchor, n)[1]) < 0 and round(v.dir(anchor, n)[0]) == 0 and (anchor, n) in v.ports]
                    off = [po for po in mine_g if not same(po.y, gp.y)]
                    # two own grounds a grid apart stand their symbols on two rows (TLV3501's V-
                    # and SHDN): the cap's ground on either row is level with one, and held to
                    # both it failed on whichever it was not on (tlv3501-hysteresis's C1, C2)
                    if off and len(off) < len(mine_g) and os.environ.get("SCH_OWN_GROUND_ANY", "1") != "0":
                        off = []
                    if off:
                        bad.append(f"{lr}'s ground at y={g(gp.y)} is off the row of {anchor}'s own ground at y={g(off[0].y)}")
            # two or more hanging the same way share one tee and one row off the column, side by
            # side like a bus (pinblocks._end_row); SCH_END_ROW=0 asks the staircase again
            if os.environ.get("SCH_END_ROW", "1") != "0":
                for _way, by in rows.items():
                    if len(by) > 1:
                        hangs = [h for y in sorted(by) for h in by[y]]
                        bad.append(f"{' '.join(hangs)} tee off on {len(by)} rows: two or more hangs the same way "
                                   f"share one row off the column")
            for r, tie in sorted(ties.items()):
                bad += [f"{r}: {b}" for b in tie[1]]
            if not (col or tees or ties or (net is not None and net.power)):
                continue
            self.say("end-pin-column", not bad, what, "; ".join(bad) if bad else
                     (f"{' '.join(r for r, _c in col)} on the column x={g(tip[0])}" if col else f"column x={g(tip[0])}")
                     + (f", {' '.join(r for r, _c in tees)} tee off it" if tees else "")
                     + "".join(f"; {r} {tie[0]}" for r, tie in sorted(ties.items())))

    def end_hang_passes(self, anchor: str, num: str, dy: int, tees: list, got) -> str | None:
        """A lone hang off a top or bottom pin that is no supply (a 555's CONT
        cap to ground) whose run from the column passes a neighbouring wired
        pin's column of the same edge, while the pin's other side has no such
        pin within a hang's reach: it should stand the other way, close to its
        column (pin-blocks.md, The procedure: a lone hang turns from its
        neighbour). Teed past VCC's column it climbed beside it and over its
        symbol, and read as a supply rail (tlc555-monostable's C2). None when
        it holds. SCH_END_AWAY=0 does not ask it."""
        v = self.v
        net = v.net(anchor, num)
        if os.environ.get("SCH_END_AWAY", "1") == "0" or net is None or net.power or len(tees) != 1:
            return None
        if (anchor, num) in v.ports:
            return None                      # a flagged pin's tees go the way its tap sets
        tip = v.tip(anchor, num)
        xs = [x_ for x_, _y in got[1]]
        far = max(xs, key=lambda x_: abs(x_ - tip[0]))
        if same(far, tip[0]):
            return None
        sx = 1 if far > tip[0] else -1
        body = v.body_box(anchor)
        others = [n for n in v.pins(anchor) if n != num and round(v.dir(anchor, n)[0]) == 0
                  and round(v.dir(anchor, n)[1]) == dy and v.net(anchor, n) is not None
                  and v.net(anchor, n).name != net.name]

        def within(s: int) -> list:
            k = max(0.0, math.ceil(s * ((body[2] if s > 0 else body[0]) - tip[0]) / G - 1e-6))
            return [n for n in others if 0 < s * (v.tip(anchor, n)[0] - tip[0]) <= (k + HANG_PITCH) * G + EPS]
        passed = [n for n in others if 0 < sx * (v.tip(anchor, n)[0] - tip[0]) < sx * (far - tip[0]) - EPS]
        if not passed or within(-sx):
            return None
        n = passed[0]
        return (f"{tees[0][0]}'s run from the column passes {anchor}.{n}'s column at x={g(v.tip(anchor, n)[0])}: "
                f"a lone hang off a pin that is no supply stands the other way, where no pin of the edge stands")

    def flag_anchor_hangs(self) -> None:
        v = self.v
        # a part another part's `draw` line hangs from is that line's anchor, not a lone hang:
        # a divider's top resistor in series from its rail, the tap's legs named on its pin
        # (dock-h503's R11 from VBAT, `draw R12 C11 hang-to-ground R11.2`, read "does not stand")
        named_on = {pin[0] for _n, pin, _via in self.T.draw_rules(v.circuit).values() if pin}
        for ref, (t, pin) in sorted(self.survey.items()):
            if ref not in self.refs or pin is not None or t not in (self.T.HANG_RAIL, self.T.HANG_GND):
                continue
            if ref in named_on:
                continue
            from .place import two_pins
            try:
                qa, qb = two_pins(self.sub.parts[ref], self.sub)      # the two wired pins: a tact switch has four
            except Exception:
                continue
            sig = next((q.number for q in (qa, qb) if self.T.kind(self.sub.net_of(ref, q.number)) == "sig"), None)
            if sig is None:
                continue
            flag = v.ports.get((ref, sig))
            if flag is None or flag.kind != "net":
                continue
            other = next(q.number for q in (qa, qb) if q.number != sig)
            what = f"{ref} (flag {flag.net})"
            bad = []
            if not self.stands(ref):
                bad.append("does not stand")
            ok_sym, text = self.own_symbol(ref, other)
            if not ok_sym:
                bad.append(text)
            got = v.wire_to_port((ref, sig))
            if got is None or bends(got[1]) > 1 or not same(got[1][-1][1], flag.y):
                bad.append("the flag does not lie on a run into the foot")
            elif abs(math.sin(flag.angle)) > 1e-3:
                # a vertical run with the box standing on its end met the run test (its last
                # point on the flag's row), its name read sideways: lying is the rule's word
                bad.append("the flag stands on its run; it lies, the run turning a grid off the tip")
            self.say("flag-anchor-hang", not bad, what, "; ".join(bad) if bad else f"stands at x={g(v.tip(ref, sig)[0])}, {text}, the flag at {at(flag.x, flag.y)} on a run into its foot")

    def feedback_rows(self) -> None:
        """The op amp rows' one outcome rule: a unit's feedback stack and
        its input stack share one top row. networks.unit_networks names the
        units and their parts (shared with the placer); the rows are read
        off the placements here, whatever order the placer laid them in."""
        from .networks import unit_network, unit_networks
        lay = self.v.layout
        try:
            nets = [n for n in unit_networks(lay) if n[0][0] in self.refs]
        except Exception:
            return
        if not nets:
            return
        from . import templates as T
        bad, seen = [], []
        # a part a `draw` line draws from another unit's pin is that unit's drawing, not
        # this one's rows (opa2277-load-cell's `draw R1 series-between U1B.7`)
        drawn_from = {ref: pin[0] for ref, (_n, pin, _v) in T.draw_rules(lay.circuit).items() if pin is not None}
        for pa, pb, box, above, _rows, _parts in nets:
            fbs, ins = unit_network(lay.circuit, lay, pa, pb)
            fbs = [r for r in fbs if r in lay.placements and drawn_from.get(r, pa[0]) == pa[0]]
            ins = [r for r in ins if r in lay.placements and drawn_from.get(r, pa[0]) == pa[0]]
            if not fbs or not ins:
                continue
            def row(ref):
                y = lay.placements[ref].y
                return round((y - box[3]) / G) if above else round((box[1] - y) / G)
            if any(row(r) < 1 for r in fbs):
                continue                         # a feedback part beside the unit, not in the rows over it: the
                                                 # side templates drew it (hall-switch-12v's hysteresis); not this rule's
            hf, hi = max(row(r) for r in fbs), max(row(r) for r in ins)
            seen.append(f"{pa[0]}.{pa[1]} row {hf}")
            if hf != hi:
                bad.append(f"{pa[0]}.{pa[1]}: the feedback stack tops out on row {hf}, the inputs on row {hi}")
        if not seen:
            return
        self.say("feedback-rows", not bad, "op amp rows", "; ".join(bad) if bad else "the stacks share one top row: " + ", ".join(seen))


class Side:
    """One side of an anchor: its pins by row, its tips' x, the direction out."""

    def __init__(self, tile: Tile, anchor: str, sgn: int):
        v = tile.v
        self.tile, self.anchor, self.sgn = tile, anchor, sgn
        self.rows: dict = {}
        for num in v.pins(anchor):
            if v.net(anchor, num) is None:
                continue
            d = v.dir(anchor, num)
            if round(d[0]) == sgn:
                self.rows[num] = v.tip(anchor, num)[1]
        self.tip_x = v.tip(anchor, next(iter(self.rows)))[0] if self.rows else 0.0
        # a row jogged off its pin (pin-blocks.md, Templates: Bridge between the rows, by
        # a jog): the pin's row is the height its run turns to, a grid or two out
        self.jogs: dict = {}                     # pin -> (the jog's column x, the pin's own height)
        if os.environ.get("SCH_RULE_JOG", "1") != "0":
            for num in list(self.rows):
                j = self.jogged(tile, anchor, num)
                if j is not None:
                    self.jogs[num] = (j[0], self.rows[num])
                    self.rows[num] = j[1]
        self.word = "left" if sgn < 0 else "right"
        self.baseline = None
        self.bus_x = None

    def jogged(self, tile, anchor: str, num: str):
        """(the jog's column x, the row's height) when the pin's run leaves along its pin,
        turns within two grids, and runs on out at another height, and a bridge on the
        pin's net stands upright (the reason for the jog); else None."""
        v = tile.v
        net = v.net(anchor, num)
        if net is None or net.power:
            return None
        bridges = [r for r, (t, _p) in tile.survey.items()
                   if t == tile.T.BRIDGE and r in tile.refs and any(v.net(r, q) is net for q in v.pins(r))]
        if not any(tile.stands(r) and not tile.lies(r) for r in bridges):
            return None
        for _w, pts in v.wires_at((anchor, num)):
            if len(pts) < 4:
                continue
            (x0, y0), (x1, y1), (x2, y2), (x3, y3) = pts[:4]
            if same(y1, y0) and same(x2, x1) and same(y3, y2) and not same(y2, y0) \
                    and 0 < self.sgn * (x1 - x0) <= 2 * G + EPS and self.sgn * (x3 - x2) > EPS \
                    and not any(same(y2, y) for n_, y in self.rows.items() if n_ != num):
                return x1, y2
        return None

    def out(self, x: float) -> float:
        """Grids out from the tips, signed the side's way."""
        return self.sgn * (x - self.tip_x) / G

    def on_row_flags(self) -> list:
        """[(net, pin, x)] of the boxes lying on this side's rows: the anchor's
        pins' own, and a far net's box the row runs on to (series-then-flag:
        the EN flag past R4 is pinned on R4.2, and it stands in the column)."""
        v = self.tile.v
        out = []
        for num, row in self.rows.items():
            po = v.ports.get((self.anchor, num))
            if po is not None and po.kind == "net" and same(po.y, row) and not self.mid_run(po, row) \
                    and not self.runs_on_to_an_anchor(po.net):
                out.append((po.net, num, po.x))
        mine = self.tile.parts_of_side.get((self.anchor, self.sgn), [])
        for pin, po in v.ports.items():
            if po.kind != "net" or pin[0] not in mine or self.out(po.x) <= 0 or not self.tile.lies(pin[0]) \
                    or self.tile.via(pin[0]) or self.tile.survey[pin[0]][0] == self.tile.T.BRIDGE:
                continue                         # a lying part's far net, boxed on its row (series-then-flag); past a
                                                 # second series part it is a node flag at the row's end (open)
            hit = next((num for num, row in self.rows.items() if same(po.y, row)), None)
            if hit is not None and not any(n == po.net for n, _num, _x in out) and not self.mid_run(po, po.y):
                out.append((po.net, hit, po.x))
        return out

    def own_row_boxes(self) -> list:
        """[(net, pin, x)] of the anchor's own boxes that end one of its rows.
        `on_row_flags` is this less the names of a run carried on to another
        anchor, which are not the side's flag column; for what holds a column
        the box stands there either way."""
        v = self.tile.v
        return [(po.net, num, po.x) for num, row in self.rows.items()
                for po in [v.ports.get((self.anchor, num))]
                if po is not None and po.kind == "net" and same(po.y, row) and not self.mid_run(po, row)]

    def mid_run(self, po, row: float) -> bool:
        """A name label standing on a run that goes on past it (a satellite's
        run to its host, named for the far pins of its net): not the flag
        column, which ends its rows."""
        v = self.tile.v
        for w in v.wires:
            if w.net != po.net:
                continue
            for (x1, y1), (x2, y2) in zip(w.points, w.points[1:]):
                # the run the label stands on: one reaching the label from the pins' side. Another
                # anchor's own run of a net named twice, on the same row across the tile (two
                # MAX7219s' LOAD, each to its own box) is no run past this box
                if same(y1, row) and same(y2, row) and max(self.out(x1), self.out(x2)) > self.out(po.x) + 0.5 \
                        and min(self.out(x1), self.out(x2)) <= self.out(po.x) + 0.5:
                    return True
        return False

    def runs_on_to_an_anchor(self, net: str) -> bool:
        """The net is wired on to another anchor of the tile (a satellite's
        run to its host): its box is a name tapped off the run for the far
        side's pins, not the column the row ends in."""
        v = self.tile.v
        for w in v.wires:
            if w.net != net:
                continue
            for e in (w.end1, w.end2):
                if e[0] == "pin" and e[1] != self.anchor and e[1] in self.tile.anchors:
                    return True
        return False

    def off_row_flags(self) -> list:
        v = self.tile.v
        out = []
        for num, row in self.rows.items():
            po = v.ports.get((self.anchor, num))
            if po is not None and po.kind == "net" and not same(po.y, row):
                out.append((po.net, num, po.x, po.y))
        return out


# --- the report ---------------------------------------------------------------------

def tiles_of(view: View) -> list:
    """(name, refs) per tile: the circuit's named blocks; then a tile per
    anchor nobody named, with the loose passives the survey hangs off it
    (a circuit with no block lines -- docs/opamp -- is one drawing, and
    its parts belong to the anchor they serve, as _place_many owns them)."""
    from . import templates as T
    circ = view.circuit
    placed = set(view.layout.placements)
    named = {n: [r for r in refs if r in placed] for n, refs in (getattr(circ, "blocks", None) or {}).items()}
    taken = {r for refs in named.values() for r in refs}
    loose = [r for r in circ.parts if r not in taken and r in placed]
    if loose:
        anchors = [r for r in loose if circ.parts[r].kind in ("ic", "connector")]
        for a in anchors:
            named[a] = [a]
        survey = T.survey(circ)
        orphans = []
        for r in loose:
            if r in anchors:
                continue
            t, pin = survey.get(r, (None, None))
            home = next((n for n, refs in named.items() if pin is not None and pin[0] in refs), None)
            if home is not None:
                named[home].append(r)
            else:
                orphans.append(r)
        if len(orphans) > 1 and not anchors and not named:
            named["parts"] = orphans                    # passives alone: a chain block or a stand-in
    return [(n, refs) for n, refs in named.items() if refs]

def check(layout: Layout, only: str | None = None) -> Report:
    """Every tile of the drawing against every rule geometry decides."""
    return report(View(layout), only)


def report(view: View, only: str | None = None) -> Report:
    """The report for a view (check builds one; a test may bend one first)."""
    rep = Report()
    for name, refs in tiles_of(view):
        tile = f"block-{name}"
        if only and only not in (name, tile):
            continue
        by = (view.drawn.get(name) or {}).get("by", "")
        rep.tiles.append((tile, refs, by))
        rep.findings += Tile(view, name, refs).run()
    rep.notes.append("not checked by geometry: " + "; ".join(f"{k}: {v_}" for k, v_ in NOT_CHECKED.items()))
    return rep


def check_design(design, only: str | None = None) -> Report:
    """A design folder's built drawing (build/sch/layout.json)."""
    from . import cli, edit
    from .project import project
    pj = project(design)
    if not pj.layout.exists():
        raise SystemExit(f"{pj.root}: no build/sch/layout.json; `sch build` first")
    try:
        layout, _src = edit.load(pj.layout, lambda l, u="": cli._fetch(l, u, with_3d=False))
    except ValueError as e:
        # a line the circuit file refuses is the file's mistake, said in one
        # line as `sch build` says it, not a traceback out of
        # circuit.check_rules (l6563-brownout-divider's `draw ... R3.2`)
        raise SystemExit(f"sch rules: {e}")
    return check(layout, only)


def main(a) -> int:
    rep = check_design(a.design, getattr(a, "tile", None))
    if getattr(a, "json", False):
        print(json.dumps(rep.json(), indent=1))
    else:
        print("\n".join(rep.lines()))
    return 0 if rep.ok() else 1


def _neg_jog(circuit, ref: str, num: str, po, tip) -> bool:
    """A negative rail's symbol over a standing cap's head, on its jog: a grid
    over the tip, two or three grids aside, turned down (pinblocks._neg_head,
    place.negative_rail)."""
    import math as _m
    from .place import negative_rail
    if not negative_rail(circuit.net_of(ref, num)) or getattr(po, "kind", "") != "vcc":
        return False
    aside = abs(po.x - tip[0]) / G
    return (abs(abs(getattr(po, "angle", 0.0)) - _m.pi) < 1e-3 and abs(po.y - tip[1] - G) < 1e-3
            and 2 - 1e-6 <= aside <= 3 + 1e-6)
