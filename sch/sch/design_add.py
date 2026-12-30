# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch add on the pair: a part into the circuit
file and into layout.json, placed by `where` on the map the drawing
already makes, its pins routed, everything else frozen; then the build
replays the sheet with that one change. No CAD in the mix.


    sch add DESIGN.txt R16 0603WAF1002T5E --net AUX_L=1 --net GND=2 [--block HP | --with C15]
                                   [--near C15 | --near U5.1 | --at X Y] [--value 100k] [--kind connector] [--label NAME] [--no-build]

The part line goes after the last part of its block, its pins onto the
net lines named (a net not in the file is a new line), its ref onto the
block line; comments stay. Its block is `--block`, `--with REF`'s, or the
block of the nearest placed part it shares a net with. Its spot is the
best `where` finds around `--near` (a part, a pin, or `--at` in the
layout's frame, mm), the default being the pin it shares its first
signal net with: the ranking is where's (bare pins, flags, facing,
segments, distance). A ref already in the file, a net pin already
taken, or a spot where nothing fits is a refusal, and the circuit file
is put back. `sch add FILE.kicad_sch PART` (kicad_add.py) is the
sheet-level verb for a drawing sch never made; this one is for the pair.
"""
from __future__ import annotations

import math
import re
import shutil
import sys
from pathlib import Path


def _split_comment(raw: str) -> tuple[str, str]:
    from .circuit import split_comment
    return split_comment(raw)


def net_spec(spec: str) -> tuple[str, str] | None:
    """`--net NET=PIN` as (net, pin), read by the circuit file's comment
    rule: RESET=RESET# keeps its #, a ` #` after a space starts a comment."""
    from .circuit import split_comment
    net, eq, pin = split_comment(spec)[0].strip().partition("=")
    return (net, pin) if eq and net and pin else None


def _quoted(label: str) -> str:
    """A label as the part line's reader (shlex) gives it back: "PORT B"
    in quotes, a bare word as it is."""
    if '"' in label:
        raise SystemExit(f"--label {label!r}: a label cannot hold a double quote")
    return f'"{label}"' if (not label or any(c.isspace() for c in label) or "'" in label) else label


def edit_circuit(path: Path, ref: str, ident: str, value: str, kind: str, label: str,
                 nets: list[tuple[str, str]], block: str) -> list[str]:
    """The three line kinds rewritten in place. Returns the notes."""
    from . import circuit as cf
    said = cf.parse(path)
    if any(p[0] == ref for p in said.parts):
        raise SystemExit(f"{ref} is already in {path.name}; sch remove takes it out, or pick another ref")
    have = {(r, n) for _name, pins in said.nets for r, n in (pp.split(".", 1) for pp in pins if "." in pp)}
    for net, pin in nets:
        if (ref, pin) in have:
            raise SystemExit(f"{ref}.{pin} is already on a net in {path.name}")
    seen = set()
    for net, pin in nets:
        if pin in seen:
            raise SystemExit(f"{ref}.{pin} named twice")
        seen.add(pin)
    lines = path.read_text().splitlines()
    notes = []
    members = dict(said.blocks).get(block, []) if block else []

    def is_stmt(line: str, verb: str, name: str | None = None) -> bool:
        w = _split_comment(line)[0].split()
        return bool(w) and w[0].lower() == verb and (name is None or (len(w) > 1 and w[1] == name))

    # the part line: after the last part line of its block, else after the last part line
    part_line = f"part {ref} {ident}" + (f" {value}" if value else "") + (f" label={_quoted(label)}" if label else "") + (f" kind={kind}" if kind else "")
    idx = [i for i, l in enumerate(lines) if is_stmt(l, "part") and _split_comment(l)[0].split()[1] in members]
    if not idx:
        idx = [i for i, l in enumerate(lines) if is_stmt(l, "part")]
    at = (idx[-1] + 1) if idx else len(lines)
    lines.insert(at, part_line)
    notes.append(f"{path.name}: {part_line}" + (f" (after {_split_comment(lines[at - 1])[0].split()[1]})" if idx else ""))
    # the net lines: the pin appended before the comment; a net the file lacks is a new line after the last net line
    for net, pin in nets:
        hit = [i for i, l in enumerate(lines) if is_stmt(l, "net", net)]
        if hit:
            i = hit[-1]
            body, comment = _split_comment(lines[i])
            lines[i] = body + f" {ref}.{pin}" + (("  " + comment) if comment else "")
            notes.append(f"{path.name}: net {net} +{ref}.{pin}")
        else:
            last = [i for i, l in enumerate(lines) if is_stmt(l, "net")]
            at = (last[-1] + 1) if last else len(lines)
            lines.insert(at, f"net {net} {ref}.{pin}")
            notes.append(f"{path.name}: net {net} is new, {ref}.{pin} on it")
    # the block line
    if block:
        hit = [i for i, l in enumerate(lines) if is_stmt(l, "block", block)]
        if hit:
            body, comment = _split_comment(lines[hit[-1]])
            lines[hit[-1]] = body + f" {ref}" + (("  " + comment) if comment else "")
            notes.append(f"{path.name}: block {block} +{ref}")
        else:
            last = [i for i, l in enumerate(lines) if is_stmt(l, "block")]
            at = (last[-1] + 1) if last else len(lines)
            lines.insert(at, f"block {block} {ref}")
            notes.append(f"{path.name}: block {block} is new, {ref} in it")
    path.write_text("\n".join(lines) + "\n")
    return notes


def _default_near(layout, ref: str) -> tuple[str, str] | None:
    """The placed pin this part shares its first signal net with, else any
    placed pin on any of its nets."""
    circuit = layout.circuit
    part = circuit.parts[ref]
    cands = []
    for q in part.comp.symbol.pins:
        n = circuit.net_of(ref, q.number)
        if n is None:
            continue
        for r, num in n.pins:
            if r != ref and r in layout.placements:
                cands.append((0 if not n.power else 1, r, num))
    cands.sort()
    return (cands[0][1], cands[0][2]) if cands else None


def _reach(layout, ref: str) -> int:
    """Grids from the part's anchor to its farthest pin tip, either axis."""
    pl = layout.placements[ref]
    tips = [layout.pin_tip(ref, q.number) for q in layout.circuit.parts[ref].comp.symbol.pins]
    return max((round(max(abs(x - pl.x), abs(y - pl.y)) / 2.54) for x, y in tips), default=0)


def add(pj, ref: str, ident: str, nets: list[tuple[str, str]], value: str = "", kind: str = "", label: str = "",
        block: str = "", with_: str = "", near: str = "", at: tuple[float, float] | None = None,
        radius: int | None = None, limit: int = 60, build: bool = True, fetch=None) -> int:
    from . import circuit as cf, edit, where
    from .model import Placement
    if not pj.layout.exists():
        raise SystemExit(f"no {pj.layout}: nothing is placed yet; sch build draws the whole design")
    circ0 = cf.load(pj.circuit, fetch)
    if with_:
        if with_ not in circ0.parts:
            raise SystemExit(f"--with {with_}: no part {with_} in {pj.circuit.name}")
        block = next((b for b, refs in circ0.blocks.items() if with_ in refs), "")
        if not block:
            raise SystemExit(f"{with_} is in no block; --block NAME names one")
    def block_of(r: str) -> str:
        return next((bb for bb, refs in circ0.blocks.items() if r in refs), "")
    if not block and near:
        block = block_of(near.partition(".")[0])          # the part it is placed by is the block it joins
    if not block:
        # the block of a net-mate on its first signal net: an IC's first, then a
        # passive's, a connector's last, since a signal that leaves through a
        # connector belongs to the block it comes from (R16 on AUX_L is HP's,
        # not the DSP jack's)
        rank = {"ic": 0, "passive": 1, "connector": 2}
        for net, _pin in nets:
            n = next((x for x in circ0.nets if x.name == net and not x.power), None)
            if n is None:
                continue
            mates = sorted(((rank.get(circ0.parts[r].kind, 3), r) for r, _num in n.pins if block_of(r)), key=lambda t: t[0])
            if mates:
                block = block_of(mates[0][1]); break
    backup = pj.work / f"{pj.name}.before-add.txt"
    pj.make_work()
    shutil.copyfile(pj.circuit, backup)
    notes = edit_circuit(pj.circuit, ref, ident, value, kind, label, nets, block)
    for n in notes:
        print(f"add:     {n}", file=sys.stderr)
    try:
        layout, src = edit.load(pj.layout, fetch)
    except Exception as e:
        shutil.copyfile(backup, pj.circuit)
        raise SystemExit(f"{pj.circuit.name} with {ref} does not load ({e}); the file is as it was")
    circuit = layout.circuit
    if ref not in circuit.parts:
        shutil.copyfile(backup, pj.circuit)
        raise SystemExit(f"{ref} did not come back from {pj.circuit.name}; the file is as it was")
    if block:
        # the layout keeps its own block record (a pull's), and the router
        # joins a signal pin only onto its own block's wires
        layout.blocks = dict(getattr(layout, "blocks", {}) or {})
        layout.blocks[block] = [r for r in layout.blocks.get(block, []) if r != ref] + [ref]
    near_pin = None
    if near:
        r, _dot, num = near.partition(".")
        if r not in layout.placements:
            shutil.copyfile(backup, pj.circuit)
            raise SystemExit(f"--near {near}: {r} is not placed")
        if num:
            near_pin = (r, cf._resolve_pin(circuit.parts[r], num) or num)
        else:
            pl = layout.placements[r]
            at = (pl.x, pl.y)
    elif at is None:
        near_pin = _default_near(layout, ref)
        if near_pin is None:
            shutil.copyfile(backup, pj.circuit)
            raise SystemExit(f"{ref} shares no net with a placed part; --near REF or --at X Y says where to look")
    ox, oy = at if at else layout.pin_tip(*near_pin)
    layout.placements[ref] = Placement(ref, ox, oy, 0.0)          # provisional: where moves it
    # the window is grids from the part's anchor, and a header's anchor sits
    # half its length from the pins at either end: around a pin on an IC
    # with a flag column, no anchor 8 grids out lets 20 pins clear the flags
    # (MCP23017's GPA header). Unasked, the window widens once by the
    # part's own reach; --radius is taken as said.
    asked = radius is not None
    radius = 8 if radius is None else radius
    spots, fitting = where.where(layout, ref, near=near_pin, radius=radius, limit=limit, at=at)
    scored = [s for s in spots if s.bare >= 0]
    if not scored and not asked:
        wide = radius + 2 * _reach(layout, ref)
        print(f"add:     {ref}: nothing fits within {radius} grids; widened to {wide} (twice its {_reach(layout, ref)}-grid reach on top)", file=sys.stderr)
        radius = wide
        spots, fitting = where.where(layout, ref, near=near_pin, radius=radius, limit=limit, at=at)
        scored = [s for s in spots if s.bare >= 0]
    if not scored:
        shutil.copyfile(backup, pj.circuit)
        raise SystemExit(f"{ref}: nothing fits within {radius} grids of " + (f"{near_pin[0]}.{near_pin[1]} at ({ox:g}, {oy:g})" if near_pin else f"({ox:g}, {oy:g})")
                         + f" ({fitting} spots fit, none routes); --radius {radius * 2} widens the search, --near or --at moves it, or move what is in the way. {pj.circuit.name} is as it was")
    best = scored[0]
    print(where.report(layout, ref, near_pin, spots, fitting, radius, top=5, at=at), file=sys.stderr)
    layout.placements[ref] = Placement(ref, best.x, best.y, math.radians(best.angle))
    edit.reclaim(layout)
    edit.finish(layout)
    mine = [b for b in layout.bare if b[0] == ref]
    flags = [num for (r, num) in layout.port_for if r == ref and (n := circuit.net_of(r, num)) is not None and not n.power]
    wired = [w for w in layout.wires if any(e[0] == "pin" and e[1] == ref for e in (w.end1, w.end2))]
    print(f"add:     {ref} at ({best.x:g}, {best.y:g}) {best.angle} deg" + (f" in {block}" if block else "")
          + f": {len(wired)} wire(s) on it" + (f", flags on pins {', '.join(flags)}" if flags else "")
          + (f", BARE pins {', '.join(num for _r, num in mine)}" if mine else ""), file=sys.stderr)
    from . import drawn
    layout.drawn = dict(getattr(layout, "drawn", None) or {})
    unit = drawn.unit_of(getattr(layout, "blocks", {}) or {}, [ref])[ref]
    if unit in layout.drawn:
        drawn.bump(layout.drawn, layout.blocks, [ref])        # a part added to a drawn block is a change to it
    else:
        layout.drawn[unit] = drawn.record("add", "add")
    from .cli import _invents_refused
    if _invents_refused(layout, pj.name, "the add", pj.root):
        shutil.copyfile(backup, pj.circuit)
        print(f"add:     {pj.circuit.name} is as it was", file=sys.stderr)
        return 1
    edit.save(layout, src, pj.layout)
    print(f"wrote {pj.layout}", file=sys.stderr)
    if build:
        from .cli import main
        return main(["build", str(pj.circuit), "--for", getattr(layout, "target", "kicad")])
    return 1 if mine else 0
