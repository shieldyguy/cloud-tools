# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch grade: is this block awesome yet, and which of the four is missing.

    sch grade DESIGN            the four, each pass or fail, with what it found, then the numbers
    sch grade DESIGN --json     the same as one object
    sch grade --all             every block under ~/tools/library/blocks

`docs/awesome.md` says what the four are and why: builds, convention and
collides are computed off the sheet; looked at is read off the review
file, because a look cannot be derived. A fifth, arrangement, has no
number yet: the numbers printed after the four (flags, joins, snakes,
crossings, wire, worst span) are for reading beside a look, never a gate.

The point of gates rather than a score is that each catches a class
the others are blind to. In two days this repo produced one of each: a
netlist right while the drawing was a staircase, a drawing that read
beautifully while two rails were silently one net, every predicate quiet
because every predicate was broken, and a check that passed because it
crashed. A block with three of four is not three quarters ready.
"""
from __future__ import annotations

from pathlib import Path

SPAN_SLACK = 12          # grids a net's pins may spread beyond the tightest box that holds them
CROSSINGS_PER = 10       # parts per allowed crossing


def net_spans(circ, layout) -> list[tuple[str, float, float]]:
    """(net, span, floor) in grids for every net with two or more pins:
    the bounding box of its pins against the smallest box that could hold
    that many parts. A net whose pins are scattered reads as a snake
    however tidily each wire is drawn -- prog-stdc14's NRST spanned 22
    grids across three parts and read as a staircase."""
    from .model import GRID
    out = []
    for n in circ.nets:
        pins = [p for p in n.pins if p[0] in layout.placements]
        if len(pins) < 2:
            continue
        xs, ys = [], []
        for ref, num in pins:
            try:
                x, y = layout.pin_tip(ref, num)
            except Exception:
                continue
            xs.append(x / GRID); ys.append(y / GRID)
        if len(xs) < 2:
            continue
        span = (max(xs) - min(xs)) + (max(ys) - min(ys))
        refs = len({r for r, _ in pins})
        floor = 2.0 * refs                       # two grids a part, laid in a line
        out.append((n.name, round(span, 1), round(floor, 1)))
    return out


def layout_of(pj):
    from . import cli, edit
    try:
        lay, _ = edit.load(pj.layout, cli._fetch)
        return lay
    except Exception:
        return None


def _worst_span(circ, layout):
    """The signal net whose pins spread furthest past the tightest box that
    would hold them, in grids. Reported, never gated: measured across the
    shelf it does not separate a hand-made drawing from one the
    placer made -- a hand run +4 to +102, the placer's -3 to +86."""
    if layout is None:
        return None
    power = {n.name for n in circ.nets if n.power}
    spans = [s for s in net_spans(circ, layout) if s[0] not in power]
    if not spans:
        return None
    net, span, floor = max(spans, key=lambda s: s[1] - s[2])
    return {"net": net, "over": round(span - floor, 1)}


def grade(pj) -> dict:
    """The four, each with what it is and what it found."""
    from . import check, circuit as cf, cli, review, score as sc_mod
    out: dict = {"block": pj.root.resolve().name, "criteria": {}}

    sheet = next(iter(sorted(pj.work.glob("*.kicad_sch"))), None) or \
        next(iter(sorted((pj.root / "kicad").glob("*.kicad_sch"))), None)
    if sheet is None or not pj.circuit.is_file():
        out["awesome"] = False
        out["criteria"]["builds"] = {"pass": False, "detail": "no KiCad sheet to read"}
        return out

    circ = cf.load(pj.circuit, lambda l, u="": cli._fetch(l, u, with_3d=False))
    # with the circuit, or the reader names an unlabelled net N$0 and every
    # comparison against it reads as a missing net
    scene, nets, wire_errs = cli._read(sheet, kinds={r: q.kind for r, q in circ.parts.items()}, circuit=circ)

    hard = [f"nets: {e}" for e in check.compare_nets(nets, circ)] + \
           [f"wires: {e}" for e in wire_errs] + \
           [f"ports: {e}" for e in check.boxed_rails(scene, circ)] + \
           [f"flags: {e}" for e in check.terminals_drawn(scene, circ)] + \
           [f"ports: {e}" for e in check.plain_labels(scene, circ)] + \
           [f"rails: {e}" for e in check.rail_orientation(scene, circ)]
    out["criteria"]["builds"] = {"pass": not hard, "found": hard,
                                 "detail": "the netlist off the sheet is the circuit file's, "
                                           "no rail is drawn wrong, every wire ends where it should"}

    vocab = []
    for name, fn in check.VOCABULARY:
        try:
            vocab += [f"{name}: {m}" for m in fn(scene, circ)]
        except TypeError:
            vocab += [f"{name}: {m}" for m in fn(scene)]
    out["criteria"]["convention"] = {"pass": not vocab, "found": vocab,
                                     "detail": "face, drops, rail, room and clear all silent"}

    overlaps = check.invariant(scene)
    out["criteria"]["collides"] = {"pass": not overlaps, "found": overlaps,
                                   "detail": "nothing sits on anything: parts, ports, text, wires"}

    looked = review.gate(pj)          # fresh is `beautiful: yes` and a closed move (review.answer)
    out["criteria"]["looked at"] = {"pass": not looked, "found": looked,
                                    "detail": "a drafter answer for every tile at its current hash, "
                                              "beautiful: yes"}

    # No fifth gate. Arrangement has no number yet -- see docs/awesome.md.
    # The numbers are still reported, because they are worth reading beside
    # a look even when nothing may be concluded from them alone.
    s = sc_mod.score(scene, {n.name for n in circ.nets if n.power})
    out["numbers"] = {k: s.get(k) for k in ("flags", "joins", "snakes", "crossings", "wire")}
    out["numbers"]["worst signal span"] = _worst_span(circ, layout_of(pj))

    out["awesome"] = all(c["pass"] for c in out["criteria"].values())
    return out


def layout_parts(circ) -> list:
    return list(circ.parts)


def say(g: dict) -> str:
    lines = [f"{g['block'] or '(unnamed)'}: {'AWESOME' if g['awesome'] else 'not yet'}"]
    if g.get("error"):
        # a grade that cannot be computed is not a grade. Saying nothing here
        # is how a broken verb reads as a quiet one (half this week)
        lines.append(f"  NO  it could not be read: {g['error']}")
    for name, c in g["criteria"].items():
        mark = "ok  " if c["pass"] else "NO  "
        lines.append(f"  {mark}{name:12} {c['detail']}")
        for f in (c.get("found") or [])[:4]:
            lines.append(f"         {f[:96]}")
        extra = len(c.get("found") or []) - 4
        if extra > 0:
            lines.append(f"         ... and {extra} more")
    return "\n".join(lines)
