# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb propose: two or three drafts of a block's placement as put lines, an agent's tool, never a gate.

    pcb propose BOARD ROOT                 drafts of every other part about ROOT, which stays where it
                                           stands: build/pcb/BOARD.propose-ROOT-N.txt, each its put lines,
                                           its score's terms and a picture; then draft 1 taken onto the
                                           board by put, egress said and its ground picture
                                           (BOARD.propose-ROOT-taken.png): the first thing to judge
    pcb propose ... --no-take              the drafts only, nothing on the board changes
    pcb back BOARD before-propose-ROOT     the board as staged again, before draft 1 was taken; then
                                           pcb put BOARD --lines build/pcb/BOARD.propose-ROOT-2.txt takes another;
                                           with --block NAME every name carries NAME instead of ROOT, so two
                                           blocks keep both records; before-propose alone is the last run's
    pcb propose BOARD ROOT --hold J1 U3    those parts held where they stand too (anchors placed by hand)
    pcb propose ... --drafts 2 --cap 30    how many drafts; --cap is an experiment's time limit, none by default: the search runs to the end
    pcb propose BOARD --block NAME         only that block's parts, about its root (its `tuck` part, else the
                                           part its lines name most); every other placed part held
    pcb propose BOARD [ROOT] --blocks      every block in turn, each about its root where the hand or the
                                           step before left it: build/pcb/BOARD.propose-block-NAME.txt each,
                                           BOARD.propose-blocks.txt all of them, one picture; ROOT the anchor
    pcb propose ... --gap 180              the row stage's distance, mil: every satellite that far off its
                                           row, the lines carrying `gap 180` (a look at the order loose, or the
                                           hand's own distance); a row's standoff holds below it
    pcb put BOARD --lines build/pcb/BOARD.propose-ROOT-1.txt    a draft taken by hand; edit any line first,
                                           or put its lines one at a time

The row's spots.
A part with rows that
goes down (the root, a part held, or one the search places, as J1 on the ch32) claims the smaller
parts whose lines tie to its pins as its satellites. Each gets one more slot: its spot in its
side's row, in the order of the pins it serves, courtyards touching, each moved least from its
pin, at the row's standoff, one put line (`C8.1 beside U1.22, C8.2 up; move C8 -0.71 0`). The row
spot is offered beside the pad slots, never instead of them, and the search keeps the lines'
order: a satellite that takes a pad slot chose it, said; one with no legal slot is the one that
fell. A part tied to two sides has a spot in each. The order is measured per side (inversions),
printed with each draft and in pcb report, never scored. One more picture a run: the row alone at 500 mil, half an inch
(build/pcb/tiles/BOARD.propose-row.png), a stage to look at, not a stop.

The drafts are found by an exact search (branch and bound) over pad-anchored slots on the
score every verb shares (score.py: legal, record, near, lanes, wire, compared in that order).
A slot is a spot put's own relative forms say about a pad the part links to (its near lines,
else its nets, ground last): `against` out, `along` either way, `beside` either turn, `beside
... end` either turn, at the anchor row's standoff or the part's own when that is wider, as
against.py places them. No free coordinates: every draft line is a line put takes, and a draft
is the lines in the designer's order (the near lines as written, then the parts with none),
the root first. Each slot's spot is where put itself lands the line against its anchor (a 0603
against a 0603 at the 0.5 mm default stands on a courtyard; put slides it out to the courtyards
touching), so a draft replays onto the board as drafted. Legal (put's clash, every row's
standoff) and a block's own put lines (its record, a hot loop's lines among them, their `gap`
words its standoffs) are walls: a slot that breaks one is no slot, and a part the record places
is never moved. A near-line part no slot clears goes where there is room: the same lines, where
put's legaliser lands them among the parts down. The parts with no near line come after, for
each draft, by the same search on lanes and wire alone. The search's lanes are a pairwise model
of egress; the drafts it keeps are re-scored exactly (pcb egress itself, on a trial copy the
draft was replayed onto by put) and come out in that order. Drafts differ in the slot or turn
of a part in the first half of the near-line parts: three drafts that differ only in the boot
switch's turn are one draft to the eye. When the time cap stops the search, it says so and
writes the best found so far. Of a satellite's slots only those of the best class there is are
searched, by the rule pcb report judges it by (sat.py; one rule for propose and
report): its ground pads' room for a via first, then style rule 6's side.

What the lines say, read: `near` lines in
the order written, then `bypass CAP PIN` lines as links of the cap's supply pad to its pins (a
second cap on a pin also against the first; `bulk` no link), ranked after them; `tuck REF MIL`, a
gap of REF's own that every slot about it names, and on a whole board each placed `tuck` part held
as a root in its own right; `block` lines for --block and --blocks; `class` widths as a mild weight
on the wire (score.py). `flag` is not read: a net that wants to end at the block's edge needs the
block's edge, which grows with every part the search puts down, so it is no bound the search can
prune on; egress's open lanes stand in for it. A known outline (not seed's placeholder, the root on
it) is a wall: no slot puts a pad or a courtyard past it. The header says what was placed by slots,
by the record, held, left and why, how the search ended, and why fewer drafts than asked.

A tight board (a node board blind layout: 14 parts on 34.6 x 14.6 mm, where the hand placed
every part by put and the legaliser): when the best draft at the rule's standoffs (100 mil off a
fine row, 60 off any other) leaves a part out, the search runs again at 60 mil, then 40, off
every row, and keeps the first that leaves none (else the one that leaves fewest). Every line of
such a draft names it (`...; move R1 0 0 gap 60`), so put holds the parts to it and the score
reads it as it reads a record's gap; the header says it. A slot past a known outline is no slot,
and the legaliser runs as put's does, with the outline as its wall. Where a draft's parts with
no line find no room, the line search runs again keeping three times the drafts, and one of
those is taken only where it leaves fewer parts out. A draft that leaves a part out ranks below
every one that places it.

The take: the score picks draft 1, and a
placed board anchors the eye, so the take is a default, never a gate: all three drafts' files and
pictures stay, the board as staged is kept as before-propose-ROOT (`pcb back BOARD before-propose-ROOT`),
and a draft whose replay stopped is not taken. --blocks writes its one file and takes nothing.

Why: no published method beats an exact search at a dozen parts, and an
agent's minutes on a block go to working out the geometry of a power chain by hand. A draft it
can look at, edit and put is the lever; nothing refuses because the proposer would have placed
differently, and the route runs without it (every rule added makes things worse).
"""
from __future__ import annotations

import math
import re
import shutil
import sys
import time
import types
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path

from . import board as B
from . import score as S
from . import units as U

DIRV = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}
RUN = 6.0                # mm, egress's longest lane
BEAT_S = 30.0            # s between a long search's stderr lines (never silent)
MANY = 16                # free parts past which the whole-board form asks for --block or --cap


def _dir_word(v) -> str:
    return next(k for k, d in DIRV.items() if d == (round(v[0]), round(v[1])))


@dataclass
class Slot:
    cmd: str
    part: B.Component
    anchor: str
    row: tuple | None = None         # (owner, side axis) when the row stage stood it


@dataclass
class Draft:
    lines: list[str]
    poses: dict                      # ref -> Component
    key: tuple
    sig: tuple
    left: list[str] = field(default_factory=list)
    rows: dict = field(default_factory=dict)        # ref -> (owner, side axis): stood at its row spot
    fell: set = field(default_factory=set)          # satellites with no legal slot nor row spot: put's legaliser placed them


# ---- the parts and their links ---------------------------------------------------------------

def _two_pad(c: B.Component) -> bool:
    return len({p.number for p in c.pads}) == 2


def _ground(nets: dict, p: B.Pad) -> bool:
    return S.is_ground_net(nets.get(p.net, ""))


def _netted(nets: dict, p: B.Pad) -> bool:
    return p.net >= 0 and S._real(nets.get(p.net, ""))


def order_parts(free: list[str], fixed: set[str], links: list[S.Link], comps: dict, nets: dict, stage=None,
                first: list[str] | None = None) -> list[tuple[str, list]]:
    """The free parts in the order they are placed, each with the (own pad, anchor ref, anchor pad)
    pairs its slots are about: the near lines' parts in the designer's order as soon as one of
    their links reaches a part already down; then by nets (ground last), the near-line parts first.
    With `stage` (row.RowStage), a part with rows that goes down claims the parts tied to its pins
    as its satellites (their row spots one more slot each); the order stays the lines' order.
    `first`, the fixed parts in the order they claim (the root first)."""
    designer = []
    for lk in links:
        for r in (lk.a, lk.b):
            if r in free and r not in designer:
                designer.append(r)
    rest = sorted((r for r in free if r not in designer), key=S_natural)
    down = set(fixed)
    out = []
    todo = designer + rest
    if stage is not None:
        for f in (first or sorted(fixed, key=S_natural)):
            stage.claim(f, todo)

    def near_pairs(r):
        pairs = []
        for lk in links:
            for me, mp, other, op in ((lk.a, lk.a_pads, lk.b, lk.b_pads), (lk.b, lk.b_pads, lk.a, lk.a_pads)):
                if me == r and other in down:
                    pairs += [(p, other, q) for p in mp for q in op]
        return pairs

    def net_pairs(r, ground: bool):
        c = comps[r]
        pairs = []
        for p in c.pads:
            if not _netted(nets, p) or _ground(nets, p) != ground:
                continue
            for o in sorted(down, key=S_natural):
                for q in comps[o].pads:
                    if q.net == p.net:
                        pairs.append((p.number, o, q.number))
        return pairs

    while todo:
        pick = None
        for tier in ("near", "net", "ground"):
            for r in todo:
                if tier == "near" and r not in designer:
                    continue
                pairs = near_pairs(r) if tier == "near" else net_pairs(r, tier == "ground")
                if pairs:
                    pick = (r, list(dict.fromkeys(pairs)))
                    break
            if pick:
                break
        if pick is None:
            for r in todo:
                out.append((r, []))
            break
        out.append(pick)
        down.add(pick[0])
        todo.remove(pick[0])
        if stage is not None:
            stage.claim(pick[0], todo)
    return out


def S_natural(ref: str):
    import re
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", ref)]


# ---- slots -----------------------------------------------------------------------------------

def gap_line(cmd: str, ref: str, mil: float | None) -> str:
    """A draft line naming the draft's standoff for its part to every row, as put reads a plain
    command's `gap` (cli._put_gaps): its last `move REF` carries it, else `; move REF 0 0 gap
    MIL` does; the line as it is with no standoff, or when it names one already."""
    if mil is None:
        return cmd
    segs = [x.strip() for x in cmd.split(";")]
    last = segs[-1].split()
    if len(last) >= 4 and last[0] == "move" and last[1] == ref:
        if "gap" not in last:
            segs[-1] = f"{segs[-1]} gap {mil:g}"
        return "; ".join(segs)
    return f"{cmd}; move {ref} 0 0 gap {mil:g}"


class Slots:
    """The spots put's relative forms give a part about a pad, worked out by against.resolve
    itself (legalise off: the spot as the line writes it), cached by the anchor's pose."""

    def __init__(self, clearance: float, tuck: dict | None = None, geo=None, wall: tuple | None = None,
                 standoff: float | None = None, on_board=None):
        """`tuck`: REF -> MIL of the circuit file's `tuck REF MIL` lines (a part's gap of its own);
        `geo`: how a part's walls are worked out (Search.geo, which reads those); `wall`: the
        outline's box, put's own wall for its legaliser; `standoff`: the draft's standoff, mil,
        when the rule's left parts out (every line names it: `gap_line`); `on_board`: whether a
        part stands inside the outline (Search.on_board)."""
        self.cl = clearance
        self.on_board = on_board or (lambda _c: True)
        self.tuck = tuck or {}
        self.geo = geo or Geo
        self.wall = wall
        self.standoff = standoff
        self.cache: dict = {}
        self.placed: dict = {}
        self.room: dict = {}

    def commands(self, m: B.Component, p: str, a: B.Component, q: str) -> list[str]:
        from .against import _out
        from .tuck import default_gap, standoff
        qp = next((k for k in a.pads if k.number == q), None)
        pp = next((k for k in m.pads if k.number == p), None)
        if qp is None or pp is None or len(m.pads) < 2:
            return []
        u = _out(a, qp)
        row = (-u[1], u[0])
        head = f"{m.ref}.{p}"
        anc = f"{a.ref}.{q}"
        forms = []
        if _two_pad(m):
            o = next(k.number for k in m.pads if k.number != p)
            forms.append(f"{head} against {anc}")
            for d in (row, (-row[0], -row[1])):
                forms.append(f"{head} against {anc} along{{g}}, {m.ref}.{o} {_dir_word(d)}")
                forms.append(f"{head} beside {anc}{{g}}, {m.ref}.{o} {_dir_word(d)}")
            for d in (u, (-u[0], -u[1])):
                forms.append(f"{head} beside {anc} end{{g}}, {m.ref}.{o} {_dir_word(d)}")
        else:
            far = max(m.pads, key=lambda k: math.hypot(k.x - pp.x, k.y - pp.y)).number
            forms.append(f"{head} against {anc}")
            for end in ("", " end"):
                forms.append(f"{head} beside {anc}{end}{{g}}")
                for d in DIRV:
                    forms.append(f"{head} beside {anc}{end}{{g}}, {m.ref}.{far} {d}")
        mine = standoff(m, pp)
        ag_mm, _w = default_gap(a, qp)
        gaps = [""]
        cap = self.standoff
        if cap is not None and standoff(a, qp) is not None and ag_mm > cap * U.MIL + 1e-6:
            # the draft's standoff below the anchor row's rule: the slot stands at it, named
            gaps, ag_mm = [f" gap {cap:g}"], cap * U.MIL
        if mine and cap is not None:
            mine = (min(mine[0], cap), mine[1])
        # `tuck U1 120`: U1's gap of its own, wider than its rows' rule: every slot about it names it
        t = self.tuck.get(a.ref) or 0.0
        if t * U.MIL > ag_mm + 1e-6 and standoff(a, qp) is not None:
            gaps, ag_mm = [f" gap {t:g}"], t * U.MIL
        own = max(mine[0], self.tuck.get(m.ref) or 0.0) if mine else 0.0
        if own * U.MIL > ag_mm + 1e-6:
            gaps.append(f" gap {own:g}")
        out = []
        for f in forms:
            for g in gaps:
                if "{g}" in f:
                    out.append(f.replace("{g}", g))
                else:
                    head_, _s, tail = f.partition(",")
                    out.append(head_ + g + ("," + tail if tail else ""))
        return list(dict.fromkeys(gap_line(o, m.ref, self.standoff) for o in out))

    def about(self, m: B.Component, p: str, a: B.Component, q: str, field: list | None = None) -> list[Slot]:
        """The slots about a.q, each where put lands the line: legalised against the anchor alone
        (a 0603 against a 0603 at the 0.5 mm default gap stands on its courtyard, and put slides it
        out to the courtyards touching), or with `field`, against those parts too, as put would on
        that board (a part with no near line, placed last: where there is room)."""
        from .tuck import _place
        # against the anchor alone a slot moves with the anchor: kept as the offset from it, by its turn
        key = (m.ref, p, a.ref, q, round(math.degrees(a.angle)) % 360)
        if field is None and key in self.cache:
            at = key + (round(a.x, 4), round(a.y, 4))
            got = self.placed.get(at)
            if got is None:
                # the same objects for the same anchor spot, so what is worked out about a slot (its Geo) is kept
                got = self.placed[at] = [Slot(cmd, _place(m, a.x + dx, a.y + dy, deg), a.ref) for cmd, dx, dy, deg in self.cache[key]]
            return got
        if field is not None:
            # the legaliser looks 5 mm about the asked spot: the parts within 20 mm of the anchor are the
            # whole field that can bind, and the slots are kept by their spots, so a branch that leaves
            # this neighbourhood as another left it finds the answer worked out
            ax, ay = a.x, a.y
            field = [o for o in field if o.ref != m.ref and abs(o.x - ax) < 20 and abs(o.y - ay) < 20]
            fkey = (m.ref, p, a.ref, q) + tuple(sorted((o.ref, round(o.x, 4), round(o.y, 4), round(o.angle, 5)) for o in field))
            if fkey in self.room:
                return self.room[fkey]
            self.room[fkey] = got = self._about_field(m, p, a, q, field)
            return got
        out, seen = [], set()
        for cmd in self.commands(m, p, a, q):
            view = types.SimpleNamespace(components=[a, m])
            try:
                with redirect_stdout(sys.stderr):
                    got = S.spots(view, cmd, clearance=self.cl, legalise=True, wall=self.wall)[m.ref]
            except SystemExit:
                continue
            pose = (round(got.x, 3), round(got.y, 3), round(math.degrees(got.angle)) % 360)
            if pose in seen:
                continue
            seen.add(pose)
            out.append(Slot(cmd, got, a.ref))
        self.cache[key] = [(sl.cmd, sl.part.x - a.x, sl.part.y - a.y, math.degrees(sl.part.angle)) for sl in out]
        return out

    def _about_field(self, m, p, a, q, field):
        # where the anchor-alone spot is legal on the board as it stands, put lands it there too, and
        # the legaliser need not run; else each line's spot is where put lands it among these parts
        mine = self.about(m, p, a, q)
        gs = [self.geo(o) for o in field if o.pads]
        # on the board too: a spot past the edge is no spot, and the legaliser must run (node board: R1's
        # two `beside J1.A5 end` spots stood clear of every part past the top edge, so the legaliser never
        # ran and R1, which had room above U2, was left)
        ok = [sl for sl in mine if self.on_board(sl.part) and all(legal(self.geo(sl.part), g, self.cl) for g in gs)]
        if ok:
            return ok
        out, seen = [], set()
        # the three forms bare (put's own pose for each): the legaliser is the costly part, and a part
        # that must go where there is room has lost its relation's finer choices already; but a two-pad
        # part keeps its turns, which pad faces the link (node board: D4 stood with its far pad at R5.2)
        forms = (self.commands(m, p, a, q) if _two_pad(m) else
                 [gap_line(c, m.ref, self.standoff) for c in (f"{m.ref}.{p} against {a.ref}.{q}", f"{m.ref}.{p} beside {a.ref}.{q}",
                                                              f"{m.ref}.{p} beside {a.ref}.{q} end")])
        for cmd in forms:
            view = types.SimpleNamespace(components=field + [m])
            try:
                with redirect_stdout(sys.stderr):
                    got = S.spots(view, cmd, clearance=self.cl, legalise=True, wall=self.wall)[m.ref]
            except SystemExit:
                continue
            pose = (round(got.x, 3), round(got.y, 3), round(math.degrees(got.angle)) % 360)
            if pose in seen:
                continue
            seen.add(pose)
            out.append(Slot(cmd, got, a.ref))
        return out


# ---- the fast lanes, the search's model of egress -------------------------------------------

class Lanes:
    """Each pin's own lane (egress's: from the pad tip along its axis, as wide as the pad) to its
    own courtyard's edge and the clearance past it, and whether another part's pad of another
    net stands in it, or another part's courtyard covers its end with such a pad under it within
    egress's 6 mm. A model for the search, pairwise and monotone (a pin walled stays walled as
    parts come down); the drafts it keeps are re-scored by pcb egress itself."""

    def __init__(self, clearance: float, nets: dict):
        self.cl = clearance
        self.nets = nets
        self.pins_cache: dict = {}

    def pins(self, c: B.Component):
        from . import egress as E
        from .against import court
        from .tuck import _half
        key = (c.ref, round(c.x, 4), round(c.y, 4), round(c.angle, 6))
        if key in self.pins_cache:
            return self.pins_cache[key]
        out = []
        if E.checked(c):
            ep = E.exposed(c)
            cy = court(c)
            for p in c.pads:
                if not p.numbered or not p.number or p.id in ep:
                    continue
                u = E.Check.outs(None, c, p, ep)[0]
                h = _half(p, *u)
                tip = (p.x + u[0] * h, p.y + u[1] * h)
                w = _half(p, -u[1], u[0])
                far = max(cy[0] * u[0] + cy[1] * u[1], cy[2] * u[0] + cy[1] * u[1], cy[0] * u[0] + cy[3] * u[1], cy[2] * u[0] + cy[3] * u[1])
                L = max(0.0, far - (tip[0] * u[0] + tip[1] * u[1])) + self.cl
                net = self.nets.get(p.net, "") if p.net >= 0 else ""
                out.append((f"{c.ref}.{p.number}", p.net if S._real(net) else None, tip, u, w, L))
        self.pins_cache[key] = out
        return out

    def _rect(self, tip, u, w, L):
        x1, y1 = tip[0] + u[0] * L, tip[1] + u[1] * L
        rx, ry = abs(u[1]) * w, abs(u[0]) * w
        return (min(tip[0], x1) - rx, min(tip[1], y1) - ry, max(tip[0], x1) + rx, max(tip[1], y1) + ry)

    def blocks(self, pin, o: B.Component, o_court) -> bool:
        _name, net, tip, u, w, L = pin
        g = self.cl

        def hit(L_):
            r = self._rect(tip, u, w, L_)
            for q in o.pads:
                if net is not None and q.net == net:
                    continue
                b = B.pad_box(q)
                if b[0] - g < r[2] and b[2] + g > r[0] and b[1] - g < r[3] and b[3] + g > r[1]:
                    return True
            return False
        r = self._rect(tip, u, w, L + 0.01)
        cx = o_court
        if cx[0] - g > r[2] or cx[2] + g < r[0] or cx[1] - g > r[3] or cx[3] + g < r[1]:
            return False
        if hit(L):
            return True
        end = (tip[0] + u[0] * L, tip[1] + u[1] * L)
        if cx[0] - g < end[0] < cx[2] + g and cx[1] - g < end[1] < cx[3] + g:
            past = max(cx[0] * u[0] + cx[1] * u[1], cx[2] * u[0] + cx[1] * u[1], cx[0] * u[0] + cx[3] * u[1], cx[2] * u[0] + cx[3] * u[1])
            L2 = past - (tip[0] * u[0] + tip[1] * u[1]) + g
            return L2 > RUN or hit(L2)
        return False


# ---- the search --------------------------------------------------------------------------------

class Geo:
    """A part at one pose as the walls read it, worked out once: its courtyard and pads boxes,
    each pad's box, net and layers, each row's axis, tip, span and standoff. `legal` is put's
    clash and tuck.in_standoff on these numbers, the same tests, without the recomputing."""
    __slots__ = ("c", "side", "cy", "pb", "pads", "rows", "reach")

    def __init__(self, c: B.Component, mil: float | None = None, cap: float | None = None):
        """`mil`: the part's `tuck REF MIL` line, its rows' standoff where it is wider than the rule;
        `cap`: the draft's standoff, mil, where it is narrower than the rule (the lines name it)."""
        from .against import court
        from .tuck import _layers, _reach, _row_said, rows
        self.c = c
        self.side = c.side
        self.cy = court(c)
        self.pads = [(*B.pad_box(p), p.net, frozenset(_layers(p))) for p in c.pads]
        bs = self.pads
        self.pb = (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)) if bs else (c.x, c.y, c.x, c.y)
        self.rows = []
        own = mil or 0.0
        for r in rows(c):
            mil, _w = _row_said(c, r)
            if cap is not None:
                mil = min(mil, cap)
            mil = max(mil, own)
            ux, uy = r["axis"]
            rx, ry = -uy, ux
            tip = max(_reach(B.pad_box(p), ux, uy)[1] for p in r["pads"])
            lo = min(_reach(B.pad_box(p), rx, ry)[0] for p in r["pads"])
            hi = max(_reach(B.pad_box(p), rx, ry)[1] for p in r["pads"])
            lays = frozenset().union(*(_layers(p) for p in r["pads"]))
            self.rows.append((ux, uy, tip, lo, hi, mil * U.MIL, lays))
        self.reach = max((rw[5] for rw in self.rows), default=0.0)


def _reach4(b, ux, uy):
    if ux:
        return (b[0], b[2]) if ux > 0 else (-b[2], -b[0])
    return (b[1], b[3]) if uy > 0 else (-b[3], -b[1])


def legal(A: Geo, Bg: Geo, cl: float) -> bool:
    """put's landing test and the standoff (against.clash, tuck.in_standoff) between two parts."""
    from .against import COURT_TOL, PAD_TOL
    if A.side == Bg.side:
        a, b = A.cy, Bg.cy
        if min(a[2], b[2]) - max(a[0], b[0]) > COURT_TOL and min(a[3], b[3]) - max(a[1], b[1]) > COURT_TOL:
            return False
    a, b = A.pb, Bg.pb
    reach = max(100.0 * U.MIL, A.reach, Bg.reach) + 0.1
    if a[0] > b[2] + reach or b[0] > a[2] + reach or a[1] > b[3] + reach or b[1] > a[3] + reach:
        return True
    if not (a[0] > b[2] + cl or b[0] > a[2] + cl or a[1] > b[3] + cl or b[1] > a[3] + cl):
        for p in A.pads:
            for q in Bg.pads:
                if p[4] >= 0 and p[4] == q[4] or not (p[5] & q[5]):
                    continue
                dx = max(0.0, p[0] - q[2], q[0] - p[2])
                dy = max(0.0, p[1] - q[3], q[1] - p[3])
                if cl - math.hypot(dx, dy) > PAD_TOL:
                    return False
    for owner, other in ((A, Bg), (Bg, A)):
        for ux, uy, tip, lo, hi, need, lays in owner.rows:
            for q in other.pads:
                if not (q[5] & lays):
                    continue
                n0, n1 = _reach4(q, ux, uy)
                l0, l1 = _reach4(q, -uy, ux)
                if min(hi, l1) - max(lo, l0) <= 1e-3 or n1 <= tip + 1e-3:
                    continue
                if max(0.0, n0 - tip) < need - 0.005:
                    return False
    return True


class Search:
    """Branch and bound over the parts in order, each part's domain its slots still legal
    against every part down (forward checking: a part whose anchors are all down and whose
    domain is empty is left out, and counted in the bound the moment it empties). The bound
    is (parts left out, near, lanes, wire): the near links both of whose parts are down,
    exactly; a link from a part to come to parts down, the least its domain still offers; a
    link between parts to come, the least gap word any slot takes. Every term only grows as
    parts come down, so a branch whose bound is no better than the drafts kept is cut."""

    def __init__(self, b: B.Board, root: str, fixed: dict, free_order: list, links: list[S.Link], clearance: float,
                 keep: int, cap: float, outline: list | None = None, tuck: dict | None = None, weights: dict | None = None,
                 stage=None, standoff: float | None = None, judge=None):
        """`outline`: the board's outline as a polygon when it is known (a slot with a pad or its
        courtyard past it is no slot; a connector's courtyard may overhang, its pads may not);
        `tuck`: REF -> MIL, a part's gap of its own; `weights`: net id -> its class's wire weight;
        `stage`: the row stage (row.RowStage), whose satellites take their row spots; `standoff`:
        the draft's standoff, mil, narrower than the rule's (run's ladder, when the rule's left
        parts out): every row's wall at most that, and every line naming it (gap_line); `judge`:
        sat.Rule.judge, (ref, part at a slot, parts down) -> its class: of a part's slots only
        those of the best class there is are searched (one rule for propose and report)."""
        from .against import court
        self.b, self.root, self.cl = b, root, clearance
        self.outline = outline
        self.tuck = tuck or {}
        self.weights = weights or {}
        self.standoff = standoff
        self.judge = judge
        wall = None
        if outline:
            wall = (min(q[0] for q in outline), min(q[1] for q in outline), max(q[0] for q in outline), max(q[1] for q in outline))
        self._ob: dict = {}
        self.nets = b.nets
        self.fixed = fixed                       # ref -> Component, where it stands or its record puts it
        self.order = free_order                  # [(ref, pairs)]
        self.index = {r: i for i, (r, _p) in enumerate(free_order)}
        self.links = links
        self.slots = Slots(clearance, self.tuck, self.geo, wall, standoff, self.on_board)
        self.lanes = Lanes(clearance, b.nets)
        self.keep, self.cap = keep, cap
        self.best: list[Draft] = []
        self.nodes = 0
        self.capped = False
        self.t0 = 0.0
        self.court = court
        self._geo: dict = {}
        self.near_parts = {r for lk in links for r in (lk.a, lk.b)}
        # a lower bound on each link's gap: the least gap word any slot about its pads takes
        from .tuck import default_gap
        comps = {c.ref: c for c in b.components}
        self.comps = comps
        self.lb = {}
        for lk in links:
            ca, cb = comps[lk.a], comps[lk.b]
            vals = []
            for pa in lk.a_pads:
                for pb in lk.b_pads:
                    qa = next(k for k in ca.pads if k.number == pa)
                    qb = next(k for k in cb.pads if k.number == pb)
                    vals.append(min(default_gap(ca, qa)[0], default_gap(cb, qb)[0], 9e9 if standoff is None else standoff * U.MIL))
            self.lb[lk] = min(vals)
        self.links_of: dict[str, list[S.Link]] = {}
        for lk in links:
            self.links_of.setdefault(lk.a, []).append(lk)
            self.links_of.setdefault(lk.b, []).append(lk)
        # which later parts take slots about a part: anchor -> [(ref, own pad, anchor pad)]
        self.users: dict[str, list] = {}
        for r, pairs in free_order:
            for p, a, q in pairs:
                self.users.setdefault(a, []).append((r, p, q))
        self.anchors = {r: {a for _p, a, _q in pairs} for r, pairs in free_order}
        self.late = {r for r, _p in free_order if r not in self.near_parts}       # no near line: placed last, where there is room
        # drafts are distinct when a part of the first half of the near-line parts, in the designer's
        # order, stands at another slot or turn: three drafts that differ only in the boot switch's
        # turn are one draft to the eye
        self.stage = stage
        if stage is not None:
            stage.geo, stage.legal = self.geo, legal
        self.sat = {r: stage.owner[r] for r, _p in free_order if stage is not None and r in stage.owner}
        self._tags: list = []
        self._alone_cache: dict = {}
        # a satellite of a part held from the start stands where its row puts it in every draft: no difference
        # to the eye, so the head is the line parts after them
        first = [r for r, _p in free_order if r in self.near_parts and not (r in self.sat and self.sat[r] in fixed)]
        first = first or [r for r, _p in free_order if r in self.near_parts]
        self.head = set(first[:max(1, (len(first) + 1) // 2)])

    def geo(self, c: B.Component) -> Geo:
        g = self._geo.get(id(c))
        if g is None or g.c is not c:
            g = self._geo[id(c)] = Geo(c, self.tuck.get(c.ref), self.standoff)
        return g

    def on_board(self, c: B.Component) -> bool:
        """Every pad and the courtyard inside the outline (a connector's courtyard may overhang the
        edge, its pads may not); True when the outline is not known."""
        if self.outline is None:
            return True
        hit = self._ob.get(id(c))
        if hit is not None and hit[0] is c:
            return hit[1]
        from .where import _inside
        g = self.geo(c)
        boxes = [q[:4] for q in g.pads] + ([] if c.ref.upper().startswith(("J", "CN", "USB")) else [g.cy])
        e = 0.01
        ok = all(_inside(self.outline, x, y) for bx in boxes
                 for x, y in ((bx[0] + e, bx[1] + e), (bx[2] - e, bx[1] + e), (bx[0] + e, bx[3] - e), (bx[2] - e, bx[3] - e)))
        self._ob[id(c)] = (c, ok)
        return ok

    # the key the search compares: (parts left out, near, lanes, wire)
    @staticmethod
    def _key(left, near, lanes, wire):
        return (left, round(near, 2), lanes, round(wire, 1))

    def _kth(self):
        return self.best[self.keep - 1].key if len(self.best) >= self.keep else None

    def _legal(self, c: B.Component, placed: dict) -> bool:
        if not self.on_board(c):
            return False
        g = self.geo(c)
        return all(legal(g, self.geo(o), self.cl) for o in placed.values() if o.ref != c.ref and o.pads)

    def _wire_add(self, boxes: dict, c: B.Component) -> tuple[dict, float]:
        nb = dict(boxes)
        d = 0.0
        for p in c.pads:
            if not _netted(self.nets, p) or _ground(self.nets, p):
                continue
            old = nb.get(p.net)
            if old is None:
                nb[p.net] = (p.x, p.y, p.x, p.y)
                continue
            new = (min(old[0], p.x), min(old[1], p.y), max(old[2], p.x), max(old[3], p.y))
            d += ((new[2] - new[0] + new[3] - new[1]) - (old[2] - old[0] + old[3] - old[1])) * self.weights.get(p.net, 1.0)
            nb[p.net] = new
        return nb, d

    def _lanes_add(self, c: B.Component, placed: dict, walled: frozenset) -> frozenset:
        cc = self.geo(c).cy
        new = set(walled)
        for o in placed.values():
            if o.ref == c.ref:
                continue
            oc = self.geo(o).cy
            for pin in self.lanes.pins(o):
                if pin[0] not in new and self.lanes.blocks(pin, c, cc):
                    new.add(pin[0])
            for pin in self.lanes.pins(c):
                if pin[0] not in new and self.lanes.blocks(pin, o, oc):
                    new.add(pin[0])
        return frozenset(new)

    def _near_of(self, ref: str, c: B.Component, placed: dict) -> float:
        """The weighted gaps of ref's links to parts down, ref at c."""
        t = 0.0
        for lk in self.links_of.get(ref, ()):
            other = lk.b if lk.a == ref else lk.a
            if other in placed:
                placed[ref] = c
                t += lk.weight * lk.gap(placed)
                del placed[ref]
        return t

    def _domain_about(self, ref: str, anchor: str, placed: dict) -> list:
        m = self.comps[ref]
        out = []
        for r, p, q in self.users.get(anchor, ()):
            if r != ref:
                continue
            for sl in self.slots.about(m, p, placed[anchor], q):
                if self._legal(sl.part, placed):
                    out.append(sl)
        return out

    def _bound(self, i, placed, domains, left, near, rowdom):
        """(parts left out, near) at least, for every completion of this node."""
        lb = near
        future = set()
        for j in range(i, len(self.order)):
            r = self.order[j][0]
            dom = rowdom.get(r, []) + domains.get(r, [])
            if r in self.late:
                continue                    # no near link, a domain only at its turn
            future.add(r)
            down = [lk for lk in self.links_of.get(r, ()) if (lk.b if lk.a == r else lk.a) in placed]
            if r in self.sat:
                if self.sat[r] not in placed:
                    dom = []                # its row, not yet solved, may beat every slot it has now
                elif self._may_shift(r, placed):
                    dom = dom + self._alone(r, placed)   # its row re-solves as its siblings land: its spot alone bounds it
            if down and dom:
                lb += min(self._near_of(r, sl.part, placed) for sl in dom)
            else:
                lb += sum(lk.weight * self.lb[lk] for lk in down)
        for lk in self.links:
            if lk.a in future and lk.b in future:
                lb += lk.weight * self.lb[lk]
        return len(left), lb

    def run(self) -> None:
        self.t0 = time.monotonic()
        placed = dict(self.fixed)
        boxes: dict = {}
        wire = 0.0
        for c in placed.values():
            boxes, d = self._wire_add(boxes, c)
            wire += d
        walled = frozenset()
        refs = list(placed)
        for i, r in enumerate(refs):
            walled = self._lanes_add(placed[r], {k: placed[k] for k in refs[:i]}, walled)
        near = 0.0
        for lk in self.links:
            if lk.a in placed and lk.b in placed:
                near += lk.weight * lk.gap(placed)
        domains = {}
        for r, _pairs in self.order:
            if r in self.late:
                continue
            domains[r] = [sl for a in sorted(self.anchors[r] & placed.keys()) for sl in self._domain_about(r, a, placed)]
        rowdom: dict = {}
        if self.stage is not None:
            owners = sorted({o for o in self.sat.values() if o in placed}, key=S_natural)
            for o in owners:
                rowdom.update(self._row_domain(o, placed))
        self._dfs(0, placed, domains, [], [], near, walled, boxes, wire, rowdom)

    def _may_shift(self, r: str, placed: dict) -> bool:
        """True when a part still to come ties to r's owner's rows: its landing re-solves r's row."""
        o = self.sat[r]
        return any(x != r and x not in placed and self.stage.ties(x, o) for x, _p in self.order)

    def _alone(self, r: str, placed: dict) -> list:
        """r's row spot with no sibling in the row, at its owner's pose (where no re-solve moves it
        nearer its pins): the bound's spot, never a draft's."""
        o = self.sat[r]
        oc = placed[o]
        k = (r, o, round(oc.x, 4), round(oc.y, 4), round(oc.angle, 6))
        got = self._alone_cache.get(k)
        if got is None:
            said = dict(self.stage.dropped)
            got = [Slot(sp.cmd, sp.part, o) for sp in self.stage.spots(o, {o: oc}, [r]).get(r, [])]
            self.stage.dropped = said       # the bound's solve says nothing about a draft
            self._alone_cache[k] = got
        return got

    def _resolve(self, ref: str, sl, placed: dict, nr: dict) -> None:
        """ref has landed: every placed owner whose rows it ties to (or ref itself, an owner) has
        its satellites' row spots solved again with ref where it stands (row.py's fixed_sats), so a
        sibling at a pad slot shifts the others' spots instead of killing them. A part that took
        its own row spot leaves the solve as it was: fixed at its optimum, the rest stay optimal."""
        owners = sorted({o for o in self.sat.values() if o in placed}, key=S_natural)
        for o in owners:
            if o != ref and (not self.stage.ties(ref, o) or (sl.row is not None and sl.row[0] == o)):
                continue
            for r in [x for x, oo in self.sat.items() if oo == o]:
                nr.pop(r, None)
            nr.update(self._row_domain(o, placed))

    def _row_domain(self, owner: str, placed: dict) -> dict:
        """The row stage's spots for owner's satellites still to come, each legal on the board as it stands."""
        todo = [r for r, o in self.sat.items() if o == owner and r not in placed]
        if not todo:
            return {}
        out = {}
        for r, sps in self.stage.spots(owner, placed, todo).items():
            ok = [Slot(sp.cmd, sp.part, owner, (owner, sp.side)) for sp in sps if self._legal(sp.part, placed)]
            if ok:
                out[r] = ok
        return out

    def _dfs(self, i, placed, domains, lines, left, near, walled, boxes, wire, rowdom):
        self.nodes += 1
        if self.capped:
            return
        if self.nodes % 64 == 0:
            now = time.monotonic()
            if self.cap is not None and now - self.t0 > self.cap:
                self.capped = True
                return
            if now - getattr(self, "_beat", self.t0) > BEAT_S:
                # never silent: a long search says so on stderr, with --cap as the way to bound it
                self._beat = now
                print(f"propose: still searching about {self.root}, {now - self.t0:.0f} s, {self.nodes} nodes, "
                      f"part {i + 1} of {len(self.order)}, {len(self.best)} drafts kept; "
                      f"--cap SECONDS bounds it", file=sys.stderr, flush=True)
        if i == len(self.order):
            self._offer(placed, lines, left, near, walled, wire)
            return
        kth = self._kth()
        if kth is not None:
            nl, nb_ = self._bound(i, placed, domains, left, near, rowdom)
            if self._key(nl, nb_, len(walled), wire) >= kth:
                return
        ref, pairs = self.order[i]
        dom = rowdom.get(ref, []) + domains.get(ref, [])     # the row spot one more slot, never the only one
        fell = ref in self.sat and not dom   # no legal slot and no row spot: put's legaliser lands it, said
        if ref in self.late or not dom:
            # a part with no near line, or one no slot about its anchors clears as the anchor alone
            # lands it, goes where there is room: each slot where put lands it on the board as it
            # stands now (the legaliser against every part down, the relation dropped if it must be)
            field = list(placed.values())
            dom, seen = [], set()
            for p, a, q in pairs:
                if a not in placed:
                    continue
                for sl in self.slots.about(self.comps[ref], p, placed[a], q, field=field):
                    pose = (round(sl.part.x, 3), round(sl.part.y, 3), round(math.degrees(sl.part.angle)) % 360)
                    if pose not in seen and self._legal(sl.part, placed):
                        seen.add(pose)
                        dom.append(sl)
        if self.judge is not None and len(dom) > 1:
            # sat.Rule: the slots of the best class there is (ground pads' via room, then rule 6's
            # side), the class pcb report judges the part by; the score chooses among those
            ks = [self.judge(ref, sl.part, placed) for sl in dom]
            top = min(ks)
            dom = [sl for sl, k in zip(dom, ks) if k == top]
        cands = []
        for n, sl in enumerate(dom):
            c = sl.part
            dn = self._near_of(ref, c, placed)
            w2 = self._lanes_add(c, placed, walled)
            nb, dw = self._wire_add(boxes, c)
            cands.append(((round(dn, 2), len(w2), round(wire + dw, 1)), n, sl, dn, w2, nb, dw))
        cands.sort(key=lambda t: (t[0], t[1]))
        later = [r for r, _p in self.order[i + 1:] if r not in self.late]
        for _k, _n, sl, dn, w2, nb, dw in cands:
            c = sl.part
            g = self.geo(c)
            placed[ref] = c
            nd = {}
            for r in later:
                dom = [s for s in domains.get(r, []) if legal(self.geo(s.part), g, self.cl)]
                if ref in self.anchors[r]:
                    dom += self._domain_about(r, ref, placed)
                nd[r] = dom
            nr = {}
            for r, sps in rowdom.items():
                if r != ref:
                    ok = [s for s in sps if legal(self.geo(s.part), g, self.cl)]
                    if ok:
                        nr[r] = ok
            if self.stage is not None:
                self._resolve(ref, sl, placed, nr)
            lines.append(gap_line(sl.cmd, ref, self.standoff))
            self._tags.append((ref, sl.row, fell))
            self._dfs(i + 1, placed, nd, lines, left, near + dn, w2, nb, wire + dw, nr)
            self._tags.pop()
            lines.pop()
            del placed[ref]
            if self.capped:
                return
        if not cands:
            # no legal slot about any part it links to: left where it stands, said; a draft with fewer
            # parts left out is always better, and the bound counts it from the moment its domain empties
            self._dfs(i + 1, placed, domains, lines, left + [ref], near, walled, boxes, wire, rowdom)

    def _offer(self, placed, lines, left, near, walled, wire):
        key = self._key(len(left), near, len(walled), wire)
        sig = tuple(sorted((r, round(c.x, 2), round(c.y, 2), round(math.degrees(c.angle)) % 360)
                           for r, c in placed.items() if r in self.head))
        rows = {r: t for r, t, _f in self._tags if t is not None}
        fell = {r for r, _t, f in self._tags if f}
        for k, d in enumerate(self.best):
            if d.sig == sig:
                if key < d.key:
                    self.best[k] = Draft(list(lines), dict(placed), key, sig, list(left), rows, fell)
                    self.best.sort(key=lambda d: d.key)
                return
        self.best.append(Draft(list(lines), dict(placed), key, sig, list(left), rows, fell))
        self.best.sort(key=lambda d: d.key)
        del self.best[self.keep:]


# ---- the verb ----------------------------------------------------------------------------------

def search(b: B.Board, root: str, fixed: dict, order: list, links: list, clr: float, keep: int, cap: float,
           outline: list | None = None, tuck: dict | None = None, weights: dict | None = None, stage=None,
           standoff: float | None = None, judge=None):
    """The drafts: the line parts (near and bypass) by the exact search, then, for each draft kept,
    the parts with no line by the same search over their slots on the draft as it stands (where put
    lands each: there is room), best on lanes then wire. The line search keeps POOL times the
    drafts asked when parts with no line follow, and the completed drafts are ranked again with
    the parts they leave out first: the line parts' best draft can take the room a part with no
    line needed (node board: U2, D1, R3 and R5 took every spot about J1.A5 and B5, and R1 and R2
    were left). Returns the line search, its drafts completed, the late parts in order, and
    whether a late search stopped at its cap."""
    near_parts = {r for lk in links for r in (lk.a, lk.b)}
    first = [(r, pr) for r, pr in order if r in near_parts]
    late = [(r, pr) for r, pr in order if r not in near_parts]
    kw = dict(outline=outline, tuck=tuck, weights=weights, standoff=standoff, judge=judge)
    srch = Search(b, root, fixed, first, links, clr, keep, cap, stage=stage, **kw)
    srch.run()
    late_capped = False
    if late:
        def complete(d):
            nonlocal late_capped
            sub = Search(b, root, d.poses, late, [], clr, 1, None if cap is None else max(5.0, cap / 10), **kw)
            sub.run()
            late_capped |= sub.capped
            if not sub.best:
                return d
            t = sub.best[0]
            left = d.left + t.left
            return Draft(d.lines + t.lines, t.poses, (len(left), d.key[1], t.key[2], t.key[3]), d.sig, left, d.rows, d.fell)
        # the line drafts completed, as they rank; where one leaves a part out, the line search again with
        # POOL times the drafts, its others completed too, taken only where they leave fewer out
        done = [(0, complete(d)) for d in srch.best]
        if any(d.left for _t, d in done):
            wide = Search(b, root, fixed, first, links, clr, keep * POOL, cap, stage=stage, **kw)
            wide.run()
            srch.nodes += wide.nodes
            srch.capped |= wide.capped
            had = {d.sig for d in srch.best}
            done += [(1, complete(d)) for d in wide.best if d.sig not in had]
        done.sort(key=lambda t: (len(t[1].left), t[0], t[1].key))
        srch.best = [d for _t, d in done[:keep]]
        srch.keep = keep
    return srch, late, late_capped


POOL = 3                 # line drafts kept per draft asked, for the parts with no line to choose among
LADDER = (60.0, 40.0)    # mil: the standoffs tried, in turn, when the rule's leave parts out


def search_all(su: "Setup", keep: int, cap: float | None):
    """search() at the rule's standoffs; when its best draft leaves a part out, again at each
    standoff of LADDER in turn (every row's wall at most that, every line naming it as `gap`),
    until one leaves none: the first that leaves fewest is kept. Returns search()'s answer, the
    standoff the drafts stand at (None: the rule's) and a line saying why, or None.
    (a node board blind layout: on 34.6 x 14.6 mm the USB-C's and the QFN's 100 mil left
    U2, R1 and R2 no slot; the hand placed them at gap 59 and 70, and the board routed.)"""
    args = (su.b, su.root, su.fixed, su.order, su.links, su.clr, keep, cap, su.outline, su.tuck, su.weights, su.stage)
    got = search(*args, judge=su.judge)
    n0 = len(got[0].best[0].left) if got[0].best else len(su.free) + 1
    if n0 == 0:
        return got, None, None
    best, at, n = got, None, n0
    tried = []
    for mil in LADDER:
        g = search(*args, standoff=mil, judge=su.judge)
        k = len(g[0].best[0].left) if g[0].best else len(su.free) + 1
        tried.append(f"{mil:g} mil {k}")
        if k < n:
            best, at, n = g, mil, k
        if k == 0:
            break
    if at is None:
        return got, None, (f"standoffs: the rule's leave {n0} out, and so does every narrower one tried ({', '.join(tried)}): "
                           "the board has no room for them as the lines ask")
    return best, at, (f"standoffs: the rule's (100 mil off a fine row, 60 off any other) left {n0} part{'s' if n0 != 1 else ''} out; "
                      f"drafted at {at:g} mil off every row, {n} left: each line names it (`gap {at:g}`), put holds the parts to it, "
                      f"and the score reads it as a record's gap")


# ---- what the circuit file says, and where the board stands ---------------------------------

def _circuit(board: Path):
    from .power import circuit_file
    circ = circuit_file(board)
    if not circ:
        return None
    try:
        from sch.circuit import parse
        return parse(circ)
    except Exception:
        return None


def _on(b: B.Board, ref: str) -> str:
    """A unit's ref (U1A) as the board's one footprint (U1), as cli.board_refs reads them."""
    import re
    if b.component(ref) is not None:
        return ref
    m = re.fullmatch(r"([A-Za-z]+\d+)[A-Za-z]", ref)
    return m.group(1) if m and b.component(m.group(1)) is not None else ref


def outline_of(board: Path, b: B.Board, root_c) -> tuple[list | None, str]:
    """The outline the slots keep inside, as a polygon, and its words: none when the board has
    none, when it is seed's placeholder, or when the root stands off it (a block laid out alone)."""
    from . import cli
    if not b.outline:
        return None, "none (the board has no outline)"
    if cli._placeholder(board, b):
        return None, "none (seed's placeholder: a block laid out alone)"
    poly = [(q[0], q[1]) for q in b.outline]
    if root_c is not None and cli._outside(b, root_c):
        return None, f"none ({root_c.ref} stands off it: a block laid out alone)"
    xs = [q[0] for q in poly]; ys = [q[1] for q in poly]
    return poly, f"known, x {min(xs) + 0.0:g} to {max(xs) + 0.0:g}, y {max(ys) + 0.0:g} to {min(ys) + 0.0:g}: no slot puts a pad or a courtyard past it"


@dataclass
class Setup:
    """What a draft is about: the parts held and their spots, the parts to place in order, the
    lines as links, and every part's account (held, by the record, left and why)."""
    board: Path
    b: B.Board
    root: str
    fixed: dict
    free: list
    order: list
    links: list
    near: list
    bypass: list
    record: list
    rec_parts: set
    clr: float
    outline: list | None
    outline_said: str
    tuck: dict
    weights: dict
    held: list = field(default_factory=list)        # (refs, why)
    left: dict = field(default_factory=dict)        # ref -> why, before the search
    said: list = field(default_factory=list)
    block: str | None = None
    stage: object = None                            # row.RowStage: the satellites and their rows
    standoff: float | None = None                   # mil: the drafts' standoff when the rule's left parts out (search_all)
    judge: object = None                            # sat.Rule.judge: a slot's class, the rule pcb report judges by


def root_of(refs: list[str], tucks: list[str], lines: list[list[str]], b: B.Board) -> str:
    """A block's root: its `tuck` part (the first tuck line naming one of its parts), else the
    part the near and bypass lines name most (multi-pin parts over 2-pin passives), else its
    part with the most nets; ties by pad count then the block line's order."""
    for t in tucks:
        if t in refs:
            return t
    count = {r: 0 for r in refs}
    for ln in lines:
        for name in ln:
            r = name.rpartition(".")[0]
            if r in count:
                count[r] += 1
    pads = lambda r: len(b.component(r).pads) if b.component(r) else 0
    if any(count.values()):
        return max(refs, key=lambda r: (pads(r) > 2, count[r], pads(r), -refs.index(r)))
    nets = lambda r: len({p.net for p in b.component(r).pads if p.net >= 0})
    return max(refs, key=lambda r: (nets(r), -refs.index(r)))


def prepare(board: Path, b: B.Board, root: str | None, hold: list[str], block: str | None = None, draft_root: bool = False,
            down: set | None = None, gap: float | None = None) -> Setup:
    """`down`: parts placed whatever the board's own test says (--blocks: the anchor and every step's parts);
    `gap`: the row stage's distance, mil (--gap), where it is wider than a row's standoff."""
    from . import cli, putlines
    from .report import Board as RB
    clr = cli.board_clearance(board)
    rb = RB(board, b)
    near, byp = rb.near(), rb.bypass_lines()
    st = _circuit(board)
    tuck_rules = [r for r in rb.rules if getattr(r, "verb", "") == "tuck" and r.refs]
    tucks = [_on(b, r.refs[0][0]) for r in tuck_rules]
    tuck_mil = {_on(b, r.refs[0][0]): r.mil for r in tuck_rules if r.mil}
    blocks = [(name, [_on(b, x) for x in refs]) for name, refs in (st.blocks if st else [])]
    comps = {c.ref: c for c in b.components}
    said = []
    inblock = None
    if block is not None:
        got = dict(blocks)
        if block not in got:
            raise SystemExit(f"no block {block} in the circuit file; its blocks: {' '.join(n for n, _r in blocks) or 'none'}")
        inblock = [r for r in got[block] if r in comps]
        if not inblock:
            raise SystemExit(f"block {block}'s parts are not on {board.name}")
        if root is None:
            root = root_of(inblock, tucks, near + byp, b)
        elif root not in inblock:
            said.append(f"{root} is not in block {block}: it stays where it stands, an anchor")
    if root is None or b.component(root) is None:
        raise SystemExit(f"{board.name} has no part {root}" if root else "propose needs ROOT, or --block NAME, or --blocks")
    for r in hold:
        if b.component(r) is None:
            raise SystemExit(f"{board.name} has no part {r} to hold")
    poly, outline_said = outline_of(board, b, comps[root] if not draft_root else None)
    unplaced = cli._unplaced(board, b)
    from .where import _inside

    def placed(c) -> bool:
        # put's own test first: a part still at the seed's spot is not placed, inside the outline or
        # not (seed drops every part inside it; the midi dry run, held R5-R7 and J1
        # where the seed left them and drafted the MCU about U1's seed spot)
        if down and c.ref in down:
            return True
        if c.ref in unplaced:
            return False
        return _inside(poly, c.x, c.y) if poly is not None else True

    if inblock is not None and not draft_root and root in unplaced and not (down and root in down):
        raise SystemExit(unplaced_root(board, block, root))

    # the record: the circuit file's put lines about the root, its parts walls
    record = S.record_lines(board) if not draft_root else []
    rec_root = None
    circ_rules = []
    from .power import circuit_file
    circ = circuit_file(board)
    if circ:
        try:
            circ_rules = putlines.records(circ)
            if circ_rules and putlines.is_root(circ_rules[0]):
                rec_root = circ_rules[0].refs[0][0]
        except Exception:
            circ_rules = []
    if record and rec_root != root:
        said.append(f"the record's root is {rec_root}, not {root}: its put lines are left out of the drafts and held to nothing")
        record = []
    rec_comps = S.spots(b, "; ".join(record), clearance=clr) if record else comps
    rec_parts = {r for r, c in rec_comps.items() if c is not comps[r]}
    held = []
    fixed_refs = set(rec_parts) | set(hold)
    if not draft_root:
        fixed_refs.add(root)
        held.append(([root], "the root"))
    if hold:
        held.append((list(hold), "--hold"))
    left = {}
    if inblock is None:
        # a whole board: each `tuck` part the hand has placed is a root in its own right, held where it stands
        t_held = [t for t in tucks if t in comps and t not in fixed_refs and placed(comps[t])]
        t_free = [t for t in tucks if t in comps and t not in fixed_refs and t not in t_held]
        if t_held:
            fixed_refs |= set(t_held)
            held.append((t_held, "a tuck line's part, placed: a root in its own right"))
        if t_free:
            said.append(f"tuck {' '.join(t_free)}: not placed yet, each drafted as a part like the rest, before the caps its lines give it")
        # a connector of another block the hand has placed stands, as --block holds it: the world fixes it
        # (process.md, the fixed parts first). SHT40 breakout: J1, the I2C block's header on the board
        # edge, was pulled beside the sensor by `propose BOARD U1`. Another block's other placed parts are
        # drafted about the root like the rest (--block NAME holds them all)
        conn = cli._circuit_connectors(board)
        try:
            import json as _json
            bj = cli._work(board) / "blocks.json"
            conn |= set(_json.loads(bj.read_text()).get("connectors", [])) if bj.exists() else set()
        except ValueError:
            pass
        o_held = sorted(r for _n, refs in blocks if root not in refs for r in refs
                        if r in conn and r in comps and r not in fixed_refs and placed(comps[r]))
        if o_held:
            fixed_refs |= set(o_held)
            held.append((o_held, f"another block's connector, placed: held where it stands"))
        cands = [c for c in b.components if c.ref not in fixed_refs]
    else:
        others = [c for c in b.components if c.ref not in inblock and c.ref not in fixed_refs]
        obst = [c.ref for c in others if placed(c)]
        fixed_refs |= set(obst)
        if obst:
            held.append((obst, f"not in block {block}, placed: obstacles and anchors"))
        away = [c.ref for c in others if c.ref not in fixed_refs]
        for r in away:
            left[r] = f"not in block {block}, not placed: neither an anchor nor in the way"
        cands = [comps[r] for r in inblock if r not in fixed_refs]
    free = []
    locked = []
    for c in cands:
        if c.locked:
            locked.append(c.ref)
            fixed_refs.add(c.ref)
            continue
        if c.mounting or not c.pads or not any(_netted(b.nets, p) for p in c.pads):
            why = "a mounting hole, no net" if c.mounting or not c.pads else "no net"
            if placed(c) and c.pads:
                fixed_refs.add(c.ref)
                held.append(([c.ref], f"{why}, placed: held as it stands"))
            else:
                left[c.ref] = why
            continue
        free.append(c.ref)
    if locked:
        held.append((locked, "locked"))
    fixed = {r: rec_comps[r] for r in fixed_refs}
    links = S.links(near, comps, b.nets, byp)
    from .row import RowStage
    stage = RowStage(comps, links, b.nets, clr, tuck_mil, gap)
    first = ([root] if root in fixed_refs else []) + sorted((r for r in fixed_refs if r != root), key=S_natural)
    order = order_parts(free, fixed_refs, links, comps, b.nets, stage, first)
    from . import sat as SAT
    judge = SAT.Rule(rb, poly, tuck=tuck_mil).judge
    return Setup(board, b, root, fixed, free, order, links, near, byp, record, rec_parts, clr, poly, outline_said,
                 tuck_mil, S.class_weights(board, b.nets), held, left, said, block, stage, judge=judge)


def _lines_said(su: Setup) -> str:
    nb = len(su.bypass)
    w = sorted(set(round(v, 2) for v in su.weights.values()))
    out = f"lines read: {len(su.near)} near, then {nb} bypass" + (" (after the near lines, ranked in the file's order)" if su.near and nb else "")
    if su.tuck:
        out += "; tuck gaps " + " ".join(f"{r} {m:g} mil" for r, m in su.tuck.items())
    out += f"; class weights on the wire: {', '.join(f'x{v:g}' for v in w) if w else 'none (no class wider than Default)'}"
    return out


def _stage_spots(b: B.Board, refs: list[str]) -> str:
    """Plain puts that stand `refs` in a column off everything on the board, 15 mm apart."""
    if not refs:
        return ""
    bx = [c.bbox() for c in b.components]
    x0 = max(q[2] for q in bx) + 20
    y0 = max(q[3] for q in bx)
    out = []
    for i, r in enumerate(refs):
        c = b.component(r)
        out.append(f"put {r} {x0 + 15 * (i // 8):.3f} {y0 - 15 * (i % 8):.3f} {math.degrees(c.angle) % 360:g}")
    return "; ".join(out)


def _in_the_way(b: B.Board, su: Setup, poses: dict) -> list[str]:
    """The draft's own parts that stand, before it is taken, where the draft puts parts (and are not
    at the seed's spot, which put does not hold against a line): put's legaliser would land the
    draft round them (the batch's ldo-lp5907-3v3-reset, its draft round tuck's spots)."""
    from . import cli
    mine = [r for r in poses if r not in su.fixed]
    if not mine:
        return []
    bx = [poses[r].bbox() for r in mine]
    X0, Y0 = min(q[0] for q in bx) - 1, min(q[1] for q in bx) - 1
    X1, Y1 = max(q[2] for q in bx) + 1, max(q[3] for q in bx) + 1
    fresh = cli._unplaced(su.board, b)
    out = []
    for r in mine:
        c = b.component(r)
        if c is None or r in fresh:
            continue
        q = c.bbox()
        if q[0] < X1 and q[2] > X0 and q[1] < Y1 and q[3] > Y0 and math.hypot(c.x - poses[r].x, c.y - poses[r].y) > 0.01:
            out.append(r)
    return sorted(out, key=S_natural)


def _replay(src: Path, trial_dir: Path, name: str, lines: list[str], stage: str = "") -> tuple[Path, int]:
    """`lines` replayed by put onto a copy of `src` in trial_dir (its parts in `stage` staged off
    first, written straight, no check: a trial copy, never the board); (the copy, put's code)."""
    from . import cli, edit, kicad, putlines
    if trial_dir.exists():
        shutil.rmtree(trial_dir)
    trial_dir.mkdir(parents=True)
    trial = trial_dir / name
    shutil.copy(src, trial)
    for ext in (".kicad_pro", ".kicad_dru"):
        if src.with_suffix(ext).exists():
            shutil.copy(src.with_suffix(ext), trial.with_suffix(ext))
    if stage:
        kicad.apply_moves(trial, edit.expand(edit.parse(stage), {}), trial, {})
    txt = trial_dir / "draft.txt"
    txt.write_text("".join(f"put {ln}\n" if not ln.startswith("put ") else f"{ln}\n" for ln in lines))
    log = trial_dir / "replay.log"
    with log.open("w", encoding="utf-8") as f, redirect_stdout(f):
        try:
            rc = putlines.replay(trial, putlines.from_file(txt), cli._put, lambda _f: None, no_look=True)
        except SystemExit as e:
            rc = 1
            print(f"replay stopped: {e.code}")
    return trial, rc


def _score(trial: Path, su: Setup, lines: list[str] | None = None):
    """The trial copy's score; `lines`, the draft's, whose `gap` words are standoffs as the record's are."""
    from . import cli, egress as E
    tb = cli._load(trial)
    lines = [ln[4:] if ln.startswith("put ") else ln for ln in (lines or [])]
    return tb, S.score(tb, su.near, su.clr, E.Check(tb, su.clr, cli._class_clearances(trial, list(tb.nets.values()))), su.record,
                       su.bypass, su.weights, lines)


def _left_said(su: Setup, d: Draft) -> list[str]:
    """Each part the draft leaves, with why."""
    pairs = dict(su.order)
    out = []
    for r in d.left:
        if not pairs.get(r):
            out.append(f"{r} (nothing it links to by a line or a net is placed)")
        else:
            out.append(f"{r} (no legal slot{' on the board' if su.outline else ''} about a part it links to)")
    return out


def _rows_said(su: Setup, d: Draft) -> list[str]:
    """The row stage's account of a draft: per owner and side, the parts it stood, in order along
    the row (left to right, top to bottom); the corner parts and the side each took; the
    satellites that took a pad slot (the search chose it), and the ones that fell (no legal slot,
    no row spot) and why."""
    from .row import SIDEW
    st = su.stage
    if st is None or not st.owner:
        return []
    by: dict = {}
    for r, (o, axis) in d.rows.items():
        by.setdefault((o, axis), []).append(r)
    parts = []
    for (o, axis), refs in sorted(by.items(), key=lambda kv: (S_natural(kv[0][0]), SIDEW.get(kv[0][1], ""))):
        c = d.poses
        refs = sorted(refs, key=lambda r: c[r].x if axis[1] else -c[r].y)
        parts.append(f"{o} {SIDEW.get(axis, 'row')} {' '.join(refs)}")
    out = []
    if parts:
        out.append("in the row: " + "; ".join(parts))
    corner = [f"{r} {SIDEW.get(axis, '?')} (ties {o}'s {' and '.join(SIDEW.get(a, '?') for a in st.ties(r, o))})"
              for r, (o, axis) in sorted(d.rows.items(), key=lambda kv: S_natural(kv[0])) if len(st.ties(r, o)) > 1]
    if corner:
        out.append("corner parts, the side each took: " + ", ".join(corner))
    chose = [r for r, o in st.owner.items() if o in d.poses and r in d.poses and r not in d.rows and r not in d.left
             and r not in su.fixed and r not in d.fell]
    if chose:
        out.append("took a pad slot over its row spot: " + " ".join(sorted(chose, key=S_natural)))
    fell = sorted((r for r in d.fell if r in d.poses and r not in d.left), key=S_natural)
    if fell:
        out.append("fell (no legal slot, no row spot; put's legaliser placed it where there is room): "
                   + "; ".join(f"{r} ({st.dropped.get(r, 'its row spot was not legal on the board as the search had it')})" for r in fell))
    return out


def _header(su: Setup, srch, late_capped: bool, took: float, asked: int, wrote: int, cap: float | None) -> list[str]:
    """The account of a run: what was placed by what, what was held, what was left and why, how the
    search ended, and how many drafts (and why fewer than asked)."""
    n_slots = len(su.free)
    head = (f"{wrote} draft{'s' if wrote != 1 else ''} for {su.board.name} about {su.root}"
            + (f", block {su.block}" if su.block else "") + f" ({asked} asked), {n_slots} parts placed by slots"
            + (f", {len(su.rec_parts)} by the record" if su.rec_parts else "")
            + (f": the search stopped at the {cap:g} s cap after {srch.nodes} nodes, the best found so far" if srch.capped
               else f": exact, the search finished in {took:.1f} s ({srch.nodes} nodes)"))
    out = [head, f"outline: {su.outline_said}", _lines_said(su)]
    for refs, why in su.held:
        shown = " ".join(sorted(refs, key=S_natural)[:12]) + (f" and {len(refs) - 12} more" if len(refs) > 12 else "")
        out.append(f"held where they stand: {shown} ({why})")
    if su.rec_parts:
        out.append(f"by the record: {' '.join(sorted(su.rec_parts, key=S_natural))} (the circuit file's put lines, walls)")
    if su.left:
        by: dict = {}
        for r, why in su.left.items():
            by.setdefault(why, []).append(r)
        for why, refs in by.items():
            refs = sorted(refs, key=S_natural)
            shown = " ".join(refs[:12]) + (f" and {len(refs) - 12} more" if len(refs) > 12 else "")
            out.append(f"left where they stand: {shown} ({why})")
    if late_capped:
        out.append(f"the parts with no line: their search stopped at its {max(5.0, (cap or 0) / 10):g} s cap, the best found so far")
    if wrote < asked:
        near_parts = [r for r, _p in su.order if r in srch.near_parts]
        if not near_parts:
            out.append(f"{asked - wrote} draft{'s' if asked - wrote != 1 else ''} fewer than asked: no part to place has a near or bypass line, "
                       "so there is nothing for drafts to differ in (they differ in the slots of the first half of the line parts)")
        else:
            out.append(f"{asked - wrote} fewer than asked: the search found {wrote} that differ in the slot or turn of "
                       f"{' '.join(sorted(srch.head, key=S_natural))} (the first half of the line parts)"
                       + ("; the cap stopped it" if srch.capped else ""))
    out += su.said
    if su.stage is not None and su.stage.lever_said:
        out.append(su.stage.lever_said)
    return out


# ---- the verb ----------------------------------------------------------------------------------

def run(board: Path, root: str | None, hold: list[str] | None = None, drafts: int = 3, cap: float | None = None, look: bool = True,
        block: str | None = None, blocks: bool = False, gap: float | None = None, take: bool = True) -> int:
    from . import cli
    from . import row as R
    hold = hold or []
    if blocks:
        return run_blocks(board, hold, cap, look, root, gap)
    b = cli._load(board)
    su = prepare(board, b, root, hold, block, gap=gap)
    if block is None and cap is None and len(su.free) > MANY:
        # the whole-board form is an exact search over every part not held: on faders it took
        # 30 parts, twelve placed faders among them, and ran 30 min with no word; it says so first now
        st = _circuit(board)
        mine = [n for n, refs in (st.blocks if st else []) if su.root in refs]
        names = " ".join(n for n, _r in (st.blocks if st else []))
        raise SystemExit(
            f"propose {su.root}: the whole-board form would draft {len(su.free)} parts ({' '.join(sorted(su.free, key=S_natural)[:12])}"
            f"{' ...' if len(su.free) > 12 else ''}), placed ones too, by an exact search with no time limit.\n"
            f"  one block: pcb propose {board} --block {mine[0] if mine else 'NAME'}"
            f"{'' if mine else f'  (blocks: {names})'}\n"
            f"  every block in turn: pcb propose {board} --blocks\n"
            f"  the whole board anyway: add --cap SECONDS")
    print(f"propose: drafting {len(su.free)} parts about {su.root}{f' in block {block}' if block else ''}",
          file=sys.stderr, flush=True)
    work = cli._work(board)
    # the files and the kept state carry the block (or root): a second block's run wrote the first's
    # drafts and undo under the same names and they were gone (midi dry run)
    tag = re.sub(r"[^A-Za-z0-9_-]", "_", block or su.root)
    before = f"before-propose-{tag}"
    row_png = _row_picture(board, b, su, work) if look else None
    t_all = time.monotonic()
    (srch, late, late_capped), su.standoff, why = search_all(su, drafts, cap)
    if why:
        su.said.append(why)
    took = time.monotonic() - t_all
    if not srch.best:
        print(f"no draft: the search found no legal spot for the first part in {took:.1f} s ({srch.nodes} nodes)")
        return 1
    comps = {c.ref: c for c in b.components}
    deg = round(math.degrees(comps[su.root].angle), 4) % 360
    head = [f"put {su.root} {deg:g}"] + su.record
    # re-score the few kept exactly: each replayed by put onto a trial copy, pcb egress for the lanes
    scored = []
    for k, d in enumerate(srch.best):
        way = _in_the_way(b, su, d.poses)
        trial, rc = _replay(board, work / f"propose-{k + 1}", board.name, head + d.lines, _stage_spots(b, way))
        tb, sc = _score(trial, su, d.lines)
        off = []
        for r, c in d.poses.items():
            t = tb.component(r)
            if t is not None and r not in su.fixed and math.hypot(t.x - c.x, t.y - c.y) > 0.01:
                off.append(f"{r} {math.hypot(t.x - c.x, t.y - c.y):.2f} mm")
        # a replay that stopped is no draft taken whole: it ranks below every one that replayed whole
        # a draft that leaves a part off the board ranks below every one that places it: the score reads
        # the board, where a part left stands off the outline and breaks no wall (node board: draft 1
        # left SW1 and ranked first on its lanes)
        scored.append(((1 if rc else 0, len(d.left)) + sc.key(), k, d, sc, trial, rc, off, way))
    scored.sort(key=lambda t: (t[0], t[1]))
    scored = scored[:drafts]
    top = _header(su, srch, late_capped, took, drafts, len(scored), cap)
    if row_png:
        top.append(f"the row picture, every satellite of the parts held at {R.LOOSE_MIL:g} mil, the order with nothing else in the way: {row_png}")
    print(top[0])
    for line in top[1:]:
        print(f"  {line}")
    out_paths = []
    for n, (key, _k, d, sc, trial, rc, off, way) in enumerate(scored, 1):
        txt = work / f"{board.stem}.propose-{tag}-{n}.txt"
        png = work / "tiles" / f"{board.stem}.propose-{tag}-{n}.png"
        lines = head + d.lines
        body = [f"# pcb propose {board.name} {su.root}: draft {n} of {len(scored)}, an exact search over pad-anchored slots (pcb/pcb/propose.py)",
                (f"# take it: pcb back {board} {before}, then pcb put {board} --lines {txt}   (the board as staged first; "
                 "edit any line first, or put them one at a time)" if take and not (n == 1 and not rc) else
                 f"# taken by propose onto the board as staged (back to that start: pcb back {board} {before})" if take else
                 f"# take it: pcb put {board} --lines {txt}   (edit any line first, or put them one at a time)")]
        if way:
            body.append(f"# before the first line: {' '.join(way)} stand where this draft puts parts; they were staged off the trial copy "
                        f"before its replay; on the board stage them off first (`pcb put BOARD \"move REF DX DY\"`), or put lands the draft round them")
        body += [f"# {ln}" for ln in top[1:]]
        rsaid = _rows_said(su, d)
        osaid = R.inversions_said(R.inversions(tb, su.links))
        body += [f"# {ln}" for ln in rsaid] + [f"# {osaid} (measured, not scored)"]
        body.append(f"# score {sc.key()} (score.py: legal, record, near, lanes, wire, lower is better, in that order):")
        body += [f"#   {s}" for s in sc.lines()]
        if d.left:
            body.append(f"# left where they stand: {'; '.join(_left_said(su, d))}")
        if off:
            body.append(f"# replayed by put, these landed off the draft (a part not in the draft in the way): {', '.join(off)}")
        if rc:
            body.append(f"# the replay stopped, so this draft ranks below every whole one; its log: {trial.parent / 'replay.log'}")
        body.append(f"# picture: {png}")
        body += [ln if ln.startswith("put ") else f"put {ln}" for ln in lines]
        txt.write_text("\n".join(body) + "\n")
        if look:
            # the window: the parts drafted, the root and the parts held by hand (not a whole board's obstacles)
            _picture(trial, [c.bbox() for r, c in d.poses.items() if r not in su.fixed or r == su.root or r in hold], png)
        out_paths.append(txt)
        print(f"  draft {n}: {txt}")
        print(f"    score {sc.key()}: " + "; ".join(sc.lines()[:1] + [s.split(' (')[0] for s in sc.lines()[2:]]))
        for ln in rsaid:
            print(f"    {ln}")
        print(f"    {osaid}")
        if d.left:
            print(f"    left: {'; '.join(_left_said(su, d))}")
        if look:
            print(f"    picture {png}")
        if way:
            print(f"    before the first line: {' '.join(way)} stand where the draft puts parts (staged off the trial copy; stage them on the board first)")
        if off:
            print(f"    replayed by put, off the draft: {', '.join(off)}")
        if rc:
            print(f"    the replay stopped: {trial.parent / 'replay.log'}")
    if not take:
        print(f"next: look at the pictures; pcb put {board} --lines {out_paths[0]} takes draft 1 (edit its lines first if one is wrong)")
        print("undo: nothing on the board changed")
        return 0
    _k, _i, d1, _sc, _trial, rc1, _off, way1 = scored[0]
    if rc1:
        print(f"  draft 1 not taken: its replay stopped ({_trial.parent / 'replay.log'}); the board is as staged")
        print(f"next: look at the pictures; pcb put {board} --lines {out_paths[0]} takes draft 1 (edit the line that stopped first)")
        print("undo: nothing on the board changed")
        return 0
    boxes = [c.bbox() for r, c in d1.poses.items() if r not in su.fixed or r == su.root or r in hold]
    png = work / "tiles" / f"{board.stem}.propose-{tag}-taken.png"
    ok, said = _take(board, b, out_paths[0], way1, boxes, png if look else None, tag)
    for ln in said:
        print(f"  {ln}")
    if not ok:
        t = out_paths[0].read_text().splitlines()
        t[1] = f"# take it: pcb put {board} --lines {out_paths[0]}   (propose's take stopped; edit the line that stopped first)"
        out_paths[0].write_text("\n".join(t) + "\n")
        print(f"next: look at the pictures; pcb put {board} --lines {out_paths[0]} takes draft 1 by hand")
        print("undo: nothing on the board changed")
        return 0
    print(f"next: judge draft 1 on the board{f' ({png})' if look else ''} beside the other drafts' pictures; "
          f"another draft: pcb back {board} {before}, then pcb put {board} --lines {work / f'{board.stem}.propose-{tag}-2.txt'}; "
          f"the draft kept, its parts' names go beside them before the next block: pcb silk {board} REF ...")
    print(f"undo: pcb back {board} {before} (the board as staged, before draft 1 was taken)")
    return 0


def _take(board: Path, b: B.Board, txt: Path, way: list[str], boxes: list, png: Path | None, tag: str) -> tuple[bool, list[str]]:
    """Draft 1 onto the board the way a hand takes it: the board as staged kept as before-propose,
    the draft's own parts in its way staged off first, then `pcb put BOARD --lines DRAFT`; then
    egress and the ground picture. A put that stops puts the board back as staged, said."""
    import io
    from . import cli
    # before-propose-TAG is this block's undo; before-propose, the last run's, is the mark sch status reads
    kept = cli._keep(board, f"propose-{tag}")
    shutil.copyfile(kept, cli._states(board) / f"{board.stem}.before-propose{board.suffix}")
    buf = io.StringIO()
    rc = 0
    with redirect_stdout(buf):
        try:
            if way:
                # `move`, the word put takes for a part staged off on purpose (a `put REF X Y` past the edge is refused)
                moves = []
                for ln in _stage_spots(b, way).split("; "):
                    _p, r, x, y, _a = ln.split()
                    c = b.component(r)
                    moves.append(f"move {r} {float(x) - c.x:.3f} {float(y) - c.y:.3f}")
                rc = cli.main(["put", str(board), "; ".join(moves)]) or 0
            if not rc:
                rc = cli.main(["put", str(board), "--lines", str(txt)]) or 0
        except SystemExit as e:
            rc = 1
            print(f"put stopped: {e.code}")
    log = cli._work(board) / "propose-take.log"
    log.write_text(buf.getvalue())
    if rc:
        shutil.copyfile(kept, board)
        return False, [f"draft 1 not taken: put stopped ({log}); the board is back as staged"]
    out = [f"draft 1 taken: pcb put {board.name} --lines {txt.name}" + (f", {' '.join(way)} staged off first" if way else "")
           + f" (the board as staged is before-propose-{tag}; put's log {log})"]
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            cli.main(["egress", str(board)])
        except SystemExit:
            pass
    eg = next((ln for ln in buf.getvalue().splitlines() if ln.startswith("board:")), "")
    if eg:
        out.append(f"egress: {eg[len('board:'):].strip()}")
    if png is not None:
        _picture(board, boxes, png)
        out.append(f"the board with draft 1, the ground picture: {png}")
    return True, out


def _row_picture(board: Path, b: B.Board, su: Setup, work: Path) -> Path | None:
    """The row alone, loose (row.LOOSE_MIL, half an inch): every satellite of the parts held
    from the start stood in its row in pin order at that distance, nothing else placed, replayed
    by put onto a trial copy and pictured; ratlines cross where the order is wrong. A stage to
    look at, not a stop. None when no held part has a satellite."""
    from . import row as R
    st = su.stage
    owners = sorted({o for o in st.owner.values() if o in su.fixed}, key=S_natural) if st is not None else []
    if not owners:
        return None
    loose = R.RowStage({c.ref: c for c in b.components}, su.links, b.nets, su.clr, su.tuck, R.LOOSE_MIL,
                       geo=lambda c: Geo(c, su.tuck.get(c.ref)), legal=legal)
    loose.owner = dict(st.owner)
    lines, poses = [], {}
    for o in owners:
        todo = [r for r in st.in_row_order(o, st.sats_of(o)) if r not in su.fixed]
        got = loose.spots(o, dict(su.fixed), todo)
        for r in todo:
            if r in got:
                lines.append(got[r][0].cmd)
                poses[r] = got[r][0].part
    if not lines:
        return None
    comps = {c.ref: c for c in b.components}
    deg = round(math.degrees(comps[su.root].angle), 4) % 360
    way = _in_the_way(b, su, poses)
    trial, _rc = _replay(board, work / "propose-row", board.name, [f"put {su.root} {deg:g}"] + su.record + lines, _stage_spots(b, way))
    png = work / "tiles" / f"{board.stem}.propose-row.png"
    _picture(trial, [su.fixed[o].bbox() for o in owners] + [c.bbox() for c in poses.values()], png)
    return png


def _picture(trial: Path, boxes: list, png: Path) -> None:
    import io
    from . import cli
    png.parent.mkdir(parents=True, exist_ok=True)
    x0, y0 = min(q[0] for q in boxes) - 2, min(q[1] for q in boxes) - 2
    x1, y1 = max(q[2] for q in boxes) + 2, max(q[3] for q in boxes) + 2
    # a leading space: argparse reads "-2.84,..." as an option, not the window (node board)
    win = f" {x0:.2f},{y0:.2f},{x1 - x0:.2f},{y1 - y0:.2f}"
    with redirect_stdout(io.StringIO()):
        cli.main(["look", str(trial), win, "--px", "30", "--ground", "-o", str(png)])


def unplaced_root(board: Path, block: str, root: str) -> str:
    """The one line for a block whose root still stands at the seed's spot: no draft about that spot."""
    return (f"block {block}: not drafted, its root {root} is still at the seed's spot, not placed; "
            f"`pcb put {board} \"put {root} X Y [DEG]\"` places the root, then propose drafts the block about it")


def run_blocks(board: Path, hold: list[str], cap: float, look: bool, given: str | None = None, gap: float | None = None) -> int:
    """Every block of the circuit file, one after another, each about its root where the hand or
    the step before left it, every other placed part held: a draft per block (its best), each
    taken onto a running trial copy so the next block sees it. The blocks whose root the hand has
    placed go first, then the rest in the file's order (a block whose root is not placed has its
    root drafted with it, about the parts down by its nets, never about its seed spot: put's own test,
    inside a known outline or not). `given` (ROOT with --blocks) counts as
    placed wherever it stands: the hand's anchor on a board still at the seed's spots. Nothing on
    the board changes."""
    from . import cli
    b0 = cli._load(board)
    st = _circuit(board)
    if not st or not st.blocks:
        raise SystemExit(f"{board.name}'s circuit file has no block lines: --blocks drafts each `block NAME REF ...` in turn; "
                         f"pcb propose BOARD ROOT drafts the whole board about one part")
    work = cli._work(board)
    run_dir = work / "propose-blocks"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    running = run_dir / board.name
    shutil.copy(board, running)
    for ext in (".kicad_pro", ".kicad_dru"):
        if board.with_suffix(ext).exists():
            shutil.copy(board.with_suffix(ext), running.with_suffix(ext))
    from .report import Board as RB
    rb = RB(board, b0)
    lines_all = rb.near() + rb.bypass_lines()
    tucks = [_on(b0, r.refs[0][0]) for r in rb.rules if getattr(r, "verb", "") == "tuck" and r.refs]
    blocks = [(name, [x for x in (_on(b0, y) for y in refs) if b0.component(x) is not None]) for name, refs in st.blocks]
    blocks = [(n, refs) for n, refs in blocks if refs]
    roots = {n: root_of(refs, tucks, lines_all, b0) for n, refs in blocks}
    poly0, _w = outline_of(board, b0, None)
    from .where import _inside

    seedspot = {}

    def at_seed(bb) -> set:
        if id(bb) not in seedspot:
            seedspot[id(bb)] = (bb, cli._unplaced(board, bb))
        return seedspot[id(bb)][1]

    def placed(bb, ref):
        # put's test: still at the seed's spot is not placed, inside the outline or not
        c = bb.component(ref)
        if c is None:
            return False
        if ref == given:
            return True
        if ref in at_seed(bb):
            return False
        return _inside(poly0, c.x, c.y) if poly0 is not None else True

    first = [(n, r) for n, r in blocks if placed(b0, roots[n])]
    order = first + [(n, r) for n, r in blocks if (n, r) not in first]
    if not first:
        raise SystemExit(f"no block's root is placed ({' '.join(roots[n] for n, _r in blocks)}): put one where the board wants it "
                         f"(a connector at its edge, the chip in the middle), or name it, `pcb propose {board} ROOT --blocks`, "
                         f"to take it where it stands")
    anchor = roots[first[0][0]]
    a_deg = round(math.degrees(b0.component(anchor).angle), 4) % 360
    taken = [f"put {anchor} {a_deg:g}"]
    down = {r for n, _r in first for r in [roots[n]]} | ({given} if given else set())
    t0 = time.monotonic()
    print(f"pcb propose {board.name} --blocks: {len(order)} blocks, the placed roots' first ({' '.join(n for n, _r in first)}), each about its root")
    files = []
    for name, refs in order:
        bb = cli._load(running)
        root = roots[name]
        draft_root = not (root in down or placed(bb, root))
        try:
            su = prepare(running, bb, root, hold, block=name, draft_root=draft_root, down=down, gap=gap)
        except SystemExit as e:
            print(f"  block {name}: not drafted: {e.code}")
            continue
        if draft_root:
            su.said.append(f"{root} was not placed: drafted with its block, about the parts down by its nets")
        if not su.free:
            print(f"  block {name}: nothing to place (every part held or left)")
            continue
        t_all = time.monotonic()
        (srch, _late, late_capped), su.standoff, why = search_all(su, 1, cap)
        if why:
            su.said.append(why)
        took = time.monotonic() - t_all
        if not srch.best:
            print(f"  block {name}: no draft, no legal spot for its first part")
            continue
        d = srch.best[0]
        r_root = anchor if draft_root else root
        rdeg = round(math.degrees(bb.component(r_root).angle), 4) % 360
        lines = [f"put {r_root} {rdeg:g}"] + su.record + d.lines
        trial, rc = _replay(running, run_dir / name, board.name, lines)
        tb, sc = _score(trial, su, d.lines)
        top = _header(su, srch, late_capped, took, 1, 1, cap)
        txt = work / f"{board.stem}.propose-block-{name}.txt"
        body = [f"# pcb propose {board.name} --blocks: block {name} about {su.root}, after the blocks before it were taken (pcb/pcb/propose.py)"]
        body += [f"# {ln}" for ln in top[1:]]
        from . import row as R
        rsaid = _rows_said(su, d)
        osaid = R.inversions_said(R.inversions(tb, su.links))
        body += [f"# {ln}" for ln in rsaid] + [f"# {osaid} (measured, not scored)"]
        body.append(f"# score of the board with it {sc.key()}:")
        body += [f"#   {s}" for s in sc.lines()[:4]]
        if d.left:
            body.append(f"# left where they stand: {'; '.join(_left_said(su, d))}")
        if rc:
            body.append(f"# the replay stopped; its log: {trial.parent / 'replay.log'}")
        body += [ln if ln.startswith("put ") else f"put {ln}" for ln in lines]
        txt.write_text("\n".join(body) + "\n")
        files.append(txt)
        print(f"  block {name} about {su.root}: {len(su.free)} parts by slots, "
              + (f"capped at {cap:g} s" if srch.capped else f"{took:.1f} s") + f", left {len(d.left)}" + (", the replay stopped" if rc else "")
              + f": {txt}")
        for ln in rsaid + [osaid]:
            print(f"    {ln}")
        # what the combined file drops, part by part, and why (buttons r2: "left 4, the replay stopped"
        # and the hand-placed switches and connectors gone from the combined file without a word)
        moved = [r for r in su.free if r not in d.left]
        by_hand = [r for r in moved if placed(bb, r)]
        for ln in _left_said(su, d):
            print(f"    left where it stands: {ln}")
        if rc:
            stop = next((l.split(": ", 1)[1] for l in (trial.parent / "replay.log").read_text(encoding="utf-8", errors="replace").splitlines()
                         if " refused" in l and ": " in l), "")
            print(f"    not taken, the replay stopped" + (f" ({stop[:160]})" if stop else "") + f": {' '.join(moved) or 'nothing'} "
                  f"left where {'they stand' if len(moved) != 1 else 'it stands'}, out of the combined file")
            if by_hand:
                print(f"    {' '.join(by_hand)} placed already, drafted again with the block; a part the world fixes is held by "
                      f"--hold {' '.join(by_hand)} (sections.md step 1)")
        if not rc:
            shutil.copy(trial, running)
            taken += su.record + d.lines
            down |= {r for r in d.poses if r not in d.left}
    out = work / f"{board.stem}.propose-blocks.txt"
    out.write_text("# pcb propose --blocks: every block's draft in the order drafted, one file (pcb/pcb/propose.py)\n"
                   f"# take it: pcb put {board} --lines {out}\n" + "".join(f"put {ln}\n" if not ln.startswith("put ") else f"{ln}\n" for ln in taken))
    print(f"  every block in one file: {out} ({time.monotonic() - t0:.1f} s)")
    if look:
        bb = cli._load(running)
        png = work / "tiles" / f"{board.stem}.propose-blocks.png"
        boxes = [c.bbox() for c in bb.components if placed(bb, c.ref)] or [c.bbox() for c in bb.components]
        _picture(running, boxes, png)
        print(f"  picture {png}")
    print(f"next: look at the picture; pcb put {board} --lines {out} takes every block (or one block's file, in order)")
    print("undo: nothing on the board changed")
    return 0
