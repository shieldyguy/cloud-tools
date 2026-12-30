# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The Default class against the design's finest pitch: "size
the board minimums for the narrowest pitch on a given design."

faders board A carried process.md's breakout class, 8 / 7 mil, onto a
0.4 mm-pitch QFN; its inner pins could not escape, and six routing runs and
a diagnosis were spent before anyone read the class line. No placement fixes
a class that is too wide, so `pcb seed` sets a Default that fits and
`pcb update` refuses one that does not.

A class leaves a pin of a row when three things hold, each true of the part
alone: the pitch p and the pad's width along the row w read off the board,
the class's track t and clearance c:

    the pads clear each other       p - w >= c
    a trace leaves straight         p - w/2 - t/2 >= c       (beside its neighbour's pad)
    and so does its neighbour       p - t >= c               (two traces out side by side)

How the row fans out after that is the router's, not this check's. Until
11/26 a fourth test stood here, the whole fine row turned 45 degrees at once
(t + c <= p / sqrt(2)), and it refused 8 / 5 mil on the CH32X035's 0.4 mm
QFN, whose 0.2 mm pads a 0.2 mm track leaves straight with 0.2 mm of air
(the author 11/26: "0.2mm absolutely should be able to fan out ... there are
multiple ways to fan out this IC at 0.2mm width and spacing"). A row need
not turn together: its traces turn one after another, or neck through the
turn, as pcb wire has since 10/22 and astar does. The turn is kept as a
note, never a refusal (`turn`), and as the choice a seed makes when the
circuit file names no Default (`fit`: the widest rung that also turns
whole, so a router that cannot stagger a row is not boxed in as faders A
was in 10/2026). A fine row is tuck's: under 1 mm pitch, more than four
pins. A pin with no net and a peg (an unnumbered pad, a shield hole) is no
pin to leave; the exposed pad is out of the row (tuck.rows).
"""
from __future__ import annotations

import dataclasses
import math

from . import tuck
from . import units as U

# mm, (track, clearance), widest first: house default 7 / 7 mil, 6 / 6, local escape floor 5 / 5
LADDER = ((0.1778, 0.1778), (0.1524, 0.1524), (0.127, 0.127))


def pin_rows(board) -> list[dict]:
    """Every pair of neighbouring pins in a row on the board (a loaded Board),
    narrowest pitch first, one per part and pitch: {ref, pattern, pitch, pad,
    gap, fine}, mm, fine the row's (tuck.rows). pad is the wider pad of the two along the row, gap their edges
    apart (a USB-C's 0.55 mm power pad beside a 0.3 mm signal pad stands
    0.225 off it, not the 0.1 the wider pad twice would say)."""
    seen = {}
    for c in board.components:
        pins = [p for p in c.pads if p.numbered and str(p.number) and p.net >= 0]
        for r in tuck.rows(dataclasses.replace(c, pads=pins)):
            ux, uy = r["axis"]
            for line in _lines(r["pads"], ux, uy):
                ps = sorted((p.x * -uy + p.y * ux, 2 * tuck._half(p, -uy, ux)) for p in line)
                for (ta, wa), (tb, wb) in zip(ps, ps[1:]):
                    if tb - ta <= 0.05:
                        continue
                    row = {"ref": c.ref, "pattern": c.pattern, "pitch": tb - ta, "pad": max(wa, wb),
                           "gap": tb - ta - (wa + wb) / 2, "fine": r["fine"]}
                    seen.setdefault((c.ref, r["fine"], round(row["pitch"], 3), round(row["pad"], 3), round(row["gap"], 3)), row)
    return sorted(seen.values(), key=lambda r: (r["pitch"], r["gap"]))


LINE_MM = 0.1    # pads of one side whose outward reach differs by more stand on different lines


def _lines(pads, ux: float, uy: float) -> list[list]:
    """The pads of one side split into the lines they stand on, by how far
    out each sits: a slide pot's legs leave one side from two lines 10 mm
    apart (faders RV4), and neighbours along the side are neighbours
    only on one line."""
    ps = sorted(pads, key=lambda p: p.x * ux + p.y * uy)
    out: list[list] = []
    for p in ps:
        o = p.x * ux + p.y * uy
        if out and o - (out[-1][-1].x * ux + out[-1][-1].y * uy) <= LINE_MM:
            out[-1].append(p)
        else:
            out.append([p])
    return out


def finest(board) -> dict | None:
    """The pair with the narrowest pitch on the board; None for a board with no row of pins."""
    rs = pin_rows(board)
    return rs[0] if rs else None


def misses(track: float, clr: float, row: dict) -> list[str]:
    """What a class of this track and clearance fails at this pair of pins, one phrase each."""
    out = []
    p = row["pitch"]
    if row["gap"] < clr - 1e-6:
        out.append(f"its pads stand {U.mil(row['gap'])} apart, under the {U.mil(clr)} clearance")
    passes = p - row["pad"] / 2 - track / 2
    if passes < clr - 1e-6:
        out.append(f"a {U.mil(track)} trace leaving a pad passes {U.mil(passes)} from the next one")
    if p - track < clr - 1e-6:
        out.append(f"two {U.mil(track)} traces leaving neighbouring pads stand {U.mil(p - track)} apart")
    return out


def turn(track: float, clr: float, row: dict) -> str | None:
    """What a fine row's traces have to do past the pads at this class, a note and no refusal:
    None where the whole row can turn 45 degrees at once, else the room a trace has there."""
    fan = row["pitch"] / math.sqrt(2)
    if row.get("fine", True) and track + clr > fan + 1e-6:
        return (f"the row cannot turn 45 degrees all at once ({U.mil(fan)} a trace, track + clearance is {U.mil(track + clr)}); "
                f"its traces turn one after another or neck through the turn, the router's work")
    return None


def fit(row: dict) -> tuple[float, float] | None:
    """The class a seed takes for this pair when the circuit file names none: the widest
    (track, clearance) on the ladder that leaves the pins without violating pad clearances
    (astar staggers turns and uses local stubs where needed rather than dragging the whole
    board down to 5 / 5 mil); None when even the floor does not leave."""
    return next(((t, c) for t, c in LADDER if not misses(t, c, row)), None)


def nearest(track: float, rows: list[dict]) -> tuple[float, float] | None:
    """The class to offer in place of one that does not leave: the said track kept, with the
    clearance the closest pads on the board allow (to a tenth of a mil, never over the widest
    rung's) and then each rung's; else the widest rung that leaves every row. The CH32X035's
    footprint stands its pads 0.1988 mm apart, not 0.2: 8 / 8 mil is offered 8 / 7.7."""
    room = min(min(r["gap"], r["pitch"] - r["pad"] / 2 - track / 2, r["pitch"] - track) for r in rows)
    by_pads = min(math.floor(room / 0.0254 * 10 + 1e-6) / 10 * 0.0254, 0.2032)
    tries = [(track, by_pads)] + [(track, c) for _, c in LADDER] + list(LADDER)
    return next(((t, c) for t, c in tries if c >= LADDER[-1][1] - 1e-9 and not any(misses(t, c, r) for r in rows)), None)


def line(track: float, clr: float) -> str:
    """The circuit file's class line for a Default of this track and clearance."""
    return f"class Default {U.exact(track)} clearance={U.exact(clr)}"


def part(row: dict) -> str:
    return f"{row['ref']} ({row['pattern'].split(':')[-1]}), {round(row['pitch'], 2):g} mm pitch, {round(row['pad'], 3):g} mm pads"


def check(board, track: float, clr: float) -> tuple[dict | None, list[str], tuple[float, float] | None]:
    """(the row that decides, what this class misses there, the class a silent seed takes).
    The row that decides is the narrowest this class fails, else the narrowest on the board;
    the third is the widest rung that fits every row (`fit`), None when the floor leaves some row stuck."""
    rs = pin_rows(board)
    if not rs:
        return None, [], None
    fits = [fit(r) for r in rs]
    good = None if None in fits else min(fits)
    for r in rs:
        m = misses(track, clr, r)
        if m:
            return r, m, good
    return rs[0], [], good
