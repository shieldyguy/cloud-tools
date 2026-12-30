# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The placement score: one key every verb shares, the order drafts come in, never a rule.

    legal    walls: pairs of parts that clash (put's clash: courtyard on courtyard, a pad inside
             the clearance of another net's pad) or stand inside a row's standoff (tuck.in_standoff:
             100 mil off a fine row, 60 off a coarse one). First because a spot that is not legal
             is no spot: put's legaliser moves it, so a draft that leans on it is not the draft.
    record   walls: parts a block's put lines place (its record, the hot loop's lines among them)
             standing somewhere else than the line writes them. Second because a hot loop's
             lines are the designer's own geometry, carried out as written, not traded for
             anything below (the AP63203's loop).
    near     the near lines met in the order written:
             each link's pad gap, pad edge to pad edge, in mm,
             weighted by its line's rank, the first of n lines n, the last 1. Ground pads carry no
             intent (ground is the pour and vias) and are no link. Third because it is the plan.
             The `bypass CAP REF.PIN` lines are near lines too, after the near lines, in the file's
             order: the cap's supply pad to the pins it serves (never its ground pad), and a second
             cap on a pin to the first one's supply pad. After, because a designer writes near for
             what matters most and bypass for every chip's every rail; ranked like near lines so
             the order written still decides a trade (the slab: 11 bypass lines unread put
             ten +3V3 caps in one bus row, the codec's and the LDO's 10 to 20 mm from their pins).
    lanes    egress's blocked pins (pcb egress, the same check): each a cost, not a refusal. After
             the near lines because the line says where a part goes and egress how close;
a pin walled is a cost on every board that stamps the block.
    wire     the rest: half-perimeter wirelength of every net but ground, mm, a net in a class wider
             than Default weighted by the square root of the width ratio, at most 2 (a 20 mil rail
             beside the 8 mil Default counts 1.58 per mm): a power part wants a short run, mildly,
             never against a line. Last, and the whole of what a part with no line is scored on:
             it goes where there is room.

Lexicographic, in that order: a draft better on an earlier term is better whatever the later
ones say. The near term is compared to 0.01 mm and the wire to 0.1 mm, so a draft is not
preferred for a difference no one could see. `pcb report --json` prints it as one more number;
`pcb propose` ranks its drafts by it. Nothing refuses on it: it is the order the drafts come in.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import board as B


def is_ground_net(name: str) -> bool:
    from .tuck import is_ground
    return bool(name) and (is_ground(name) or name.upper().endswith("GND"))


def _real(name: str) -> bool:
    return bool(name) and name not in ("-", "?") and not name.startswith("unconnected-")


def box_gap(p: B.Pad, q: B.Pad) -> float:
    """Pad edge to pad edge, mm, by the pads' boxes (exact at quarter turns)."""
    a, b = B.pad_box(p), B.pad_box(q)
    dx = max(0.0, a[0] - b[2], b[0] - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return math.hypot(dx, dy)


@dataclass(frozen=True)
class Link:
    """One near-line link: the pads of part `a` and of part `b` the line names, its rank's weight."""
    line: int                       # the line's index, 0 first
    weight: int
    a: str
    a_pads: tuple[str, ...]
    b: str
    b_pads: tuple[str, ...]
    text: str

    def gap(self, comps: dict) -> float:
        ca, cb = comps[self.a], comps[self.b]
        pa = [p for p in ca.pads if p.number in self.a_pads]
        pb = [p for p in cb.pads if p.number in self.b_pads]
        return min(box_gap(p, q) for p in pa for q in pb)


def links(near: list[list[str]], comps: dict, nets: dict, bypass: list[list[str]] | None = None) -> list[Link]:
    """The near lines as links, in the designer's order: a line's pads grouped by part, ground
    pads left out, each part linked to the part before it in the line (a chain, as the
    vocabulary reads `near`); then the bypass lines (report.Board.bypass_lines: the chip's pins,
    the cap's supply pad), ranked after them."""
    out = []
    lines = [("near", ln) for ln in near] + [("bypass", ln) for ln in (bypass or [])]
    n = len(lines)
    for i, (verb, line) in enumerate(lines):
        groups: dict[str, list[str]] = {}
        for name in line:
            ref, _d, pin = name.rpartition(".")
            c = comps.get(ref)
            if c is None:
                continue
            pads = [p for p in c.pads if p.number == pin]
            if not pads or all(is_ground_net(nets.get(p.net, "")) for p in pads):
                continue
            groups.setdefault(ref, [])
            if pin not in groups[ref]:
                groups[ref].append(pin)
        refs = list(groups)
        for a, b in zip(refs, refs[1:]):
            out.append(Link(i, n - i, a, tuple(groups[a]), b, tuple(groups[b]), f"{verb} " + " ".join(line)))
    return out


def named(lines: list[str]) -> dict:
    """The gaps put lines name: (REF, ANCHOR) -> mm for a relative command's `gap` (its anchor's
    row), (REF, None) -> mm for a plain command's (every row): a hot loop's `L1.1 against U1.6
    gap 23.6` stands L1 under U1's 60 mil on purpose, and the score holds it to 23.6."""
    from . import against, units as U_
    import re
    out = {}
    for line in lines:
        for raw in line.split(";"):
            raw = raw.strip()
            if not raw:
                continue
            if against.is_against(raw):
                c = against.parse(raw)
                if c["gap"] is not None:
                    out[(c["pad"][0], c["anchor"][0])] = c["gap"]
                continue
            m = re.search(r"\s+gap\s+(\S+)", raw)
            if m:
                w = raw.split()
                if len(w) > 1:
                    out[(w[1], None)] = U_.to_mm(m.group(1), "gap")
    return out


def _named_for(gaps: dict, a: str, b: str):
    for k in ((a, b), (b, a), (a, None), (b, None)):
        if k in gaps:
            return gaps[k]
    return None


def illegal(comps: list[B.Component], clearance: float, gaps: dict | None = None) -> list[str]:
    """Each pair of parts that clashes or stands inside a row's standoff, in words; `gaps` the
    gaps the record's put lines name (named()), each the standoff for its pair."""
    from .against import clash
    from .tuck import in_standoff
    gaps = gaps or {}
    out = []
    cs = [c for c in comps if c.pads and not c.mounting]
    for i, a in enumerate(cs):
        for b in cs[i + 1:]:
            w = clash(a, b, clearance)
            if w:
                out.append(f"{a.ref} and {b.ref}: {w[0]} {w[1]:.2f} mm")
                continue
            s = in_standoff(a, b, _named_for(gaps, a.ref, b.ref))
            if s:
                out.append(f"{s[1]} inside {s[0]}'s standoff, {s[2] / 0.0254:.1f} of {s[3] / 0.0254:.0f} mil")
    return out


def class_weights(path, nets: dict) -> dict[int, float]:
    """Net id -> its wire weight, for each net the board's netclass patterns (the circuit file's
    `class` lines, as pcb seed and update wrote them into the .kicad_pro) put in a class wider than
    Default: sqrt(width / Default's width), at most 2. A net not named weighs 1."""
    import fnmatch
    from .cli import _pro_json
    ns = _pro_json(path).get("net_settings") or {}
    widths = {c.get("name"): float(c.get("track_width") or 0) for c in ns.get("classes") or []}
    base = widths.get("Default") or 0.0
    pats = ns.get("netclass_patterns") or []
    out = {}
    if not base or not pats:
        return out
    for nid, name in nets.items():
        cls = next((q.get("netclass") for q in pats if fnmatch.fnmatchcase(name, q.get("pattern", ""))), None)
        w = widths.get(cls) or 0.0
        if cls and cls != "Default" and w > base:
            out[nid] = min(2.0, math.sqrt(w / base))
    return out


def wire(comps: list[B.Component], nets: dict, weights: dict | None = None) -> float:
    """Half-perimeter wirelength of every net but ground, mm, each net times its class weight."""
    by: dict[int, list[tuple[float, float]]] = {}
    for c in comps:
        for p in c.pads:
            if p.net >= 0 and _real(nets.get(p.net, "")) and not is_ground_net(nets.get(p.net, "")):
                by.setdefault(p.net, []).append((p.x, p.y))
    total = 0.0
    for net, pts in by.items():
        if len(pts) > 1:
            xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
            total += ((max(xs) - min(xs)) + (max(ys) - min(ys))) * (weights.get(net, 1.0) if weights else 1.0)
    return total


def spots(b: B.Board, commands: str, blocks: dict | None = None, clearance: float = 0.2, legalise: bool = False,
          wall: tuple | None = None) -> dict:
    """REF -> the part where a put line leaves it, worked out in memory (against.resolve, then
    each plain command applied as put applies it); nothing is written. A `gap MIL` word names
    the standoff as put reads it (cli._put_gaps): a relative command's to its anchor, a plain
    command's to every row. `wall`: the outline's box, as put passes it to its legaliser. With
    `legalise`, `commands` is one put line, resolved whole as put resolves it: a part a later
    command moves again is legalised at its last command (`R1.1 beside J1.A5; move R1 0 0 gap
    60` lands where put lands it)."""
    from . import against, edit
    from .cli import _put_gaps
    from .tuck import _place
    import types
    comps = {c.ref: c for c in b.components}
    for raw in ([commands.strip()] if legalise else [r.strip() for r in commands.split(";") if r.strip()]):
        view = types.SimpleNamespace(components=list(comps.values()))
        raw, named = _put_gaps(raw, blocks or {})
        line, _refused, _said = against.resolve(view, raw, clearance=clearance, blocks=blocks, named=named, wall=wall,
                                                legalise_on=legalise)
        for c in edit.expand(edit.parse(line), blocks):
            part = comps.get(c[1]) if c[0] in ("put", "move", "rot") else None
            if part is None:
                continue
            deg = math.degrees(part.angle)
            if c[0] == "put":
                comps[c[1]] = _place(part, c[2], c[3], c[4] if c[4] is not None else deg)
            elif c[0] == "move":
                comps[c[1]] = _place(part, part.x + c[2], part.y + c[3], deg)
            else:
                comps[c[1]] = _place(part, part.x, part.y, c[2])
    return comps


def record_off(b: B.Board, lines: list[str], clearance: float = 0.2) -> list[str]:
    """The parts the record's put lines place (read in the board's frame, the root where it
    stands) that stand off the spot the lines write, in words; [] when every one is kept."""
    now = {c.ref: c for c in b.components}
    want = spots(b, "; ".join(lines), clearance=clearance) if lines else now
    out = []
    for ref, c in want.items():
        h = now[ref]
        if c is h:
            continue
        d = math.hypot(c.x - h.x, c.y - h.y)
        t = abs((math.degrees(c.angle - h.angle) + 180) % 360 - 180)
        if d > 0.01 or t > 0.5:
            out.append(f"{ref} {d:.2f} mm and {t:.0f} deg off its put line")
    return out


def record_lines(path) -> list[str]:
    """The circuit file's put lines as pcb put lines in the board's frame (putlines.command about
    the root as the board turned it), the root lines left out; [] with no record."""
    from . import putlines
    from .power import circuit_file
    circ = circuit_file(path)
    if not circ:
        return []
    try:
        rules = putlines.records(circ)
    except Exception:
        return []
    if not rules or not putlines.is_root(rules[0]):
        return []
    from . import kicad
    b = kicad.load(path)
    out, turn = [], 0.0
    for r in rules:
        if putlines.is_root(r):
            c = b.component(r.refs[0][0])
            if c is None:
                return []
            turn = (math.degrees(c.angle) - putlines.root_turn(r)) % 360
            continue
        out.append(putlines.command(r, turn))
    return out


@dataclass
class Score:
    legal: list[str] = field(default_factory=list)
    record: list[str] = field(default_factory=list)
    near: float = 0.0
    near_each: list[tuple[str, float, int]] = field(default_factory=list)     # (link said, gap mm, weight)
    lanes: list[str] = field(default_factory=list)
    wire: float = 0.0
    has_record: bool = False

    def key(self) -> tuple:
        return (len(self.legal), len(self.record), round(self.near, 2), len(self.lanes), round(self.wire, 1))

    def lines(self) -> list[str]:
        out = [f"legal: {'yes' if not self.legal else f'no, {len(self.legal)}: ' + '; '.join(self.legal)}",
               f"record: {('kept, every part its put line places where it writes it' if not self.record else f'{len(self.record)} off: ' + '; '.join(self.record)) if self.has_record else 'none (no put lines past the root)'}",
               f"near: {self.near:.2f} (each link's pad gap x its line's weight: "
               + (", ".join(f"{s} {g:.2f} mm x{w}" for s, g, w in self.near_each) or "no near or bypass lines") + ")",
               f"lanes: {len(self.lanes)} closed" + (f" ({' '.join(self.lanes)})" if self.lanes else ""),
               f"wire: {self.wire:.1f} mm, every net but ground, half perimeter"]
        return out

    def as_dict(self) -> dict:
        return {"key": list(self.key()), "legal": self.legal, "record": self.record if self.has_record else None,
                "near": round(self.near, 3), "near_links": [{"link": s, "gap_mm": round(g, 3), "weight": w} for s, g, w in self.near_each],
                "lanes_closed": self.lanes, "wire_mm": round(self.wire, 2)}


def score(b: B.Board, near: list[list[str]], clearance: float, egress_check=None, record: list[str] | None = None,
          bypass: list[list[str]] | None = None, weights: dict | None = None, lines: list[str] | None = None) -> Score:
    """The board's score: `near` the near lines as pad names, `egress_check` pcb egress's check
    on this board (egress.Check), `record` the record's put lines in the board's frame, `bypass`
    the bypass lines as pad names (report.Board.bypass_lines), `weights` the nets' class weights,
    `lines` the put lines that placed the parts (a draft's), whose `gap` words name standoffs as
    the record's do."""
    comps = {c.ref: c for c in b.components}
    s = Score()
    s.legal = illegal(b.components, clearance, named((record or []) + (lines or [])))
    s.has_record = bool(record)
    s.record = record_off(b, record, clearance) if record else []
    for lk in links(near, comps, b.nets, bypass):
        g = lk.gap(comps)
        s.near += lk.weight * g
        s.near_each.append((f"{lk.a}.{'/'.join(lk.a_pads)}-{lk.b}.{'/'.join(lk.b_pads)}", g, lk.weight))
    if egress_check is None:
        from . import egress as E
        egress_check = E.Check(b, clearance)
    s.lanes = [p.name for p in egress_check.board() if p.state == "blocked"]
    s.wire = wire(b.components, b.nets, weights)
    return s


def for_board(path, b: B.Board | None = None, near: list[list[str]] | None = None) -> Score:
    """The score of a board file with its own numbers: its circuit file's near lines and record,
    KiCad's clearance, pcb egress's check."""
    from . import egress as E
    from . import kicad
    from .cli import _load
    from .report import Board as RB
    b = b or _load(path)
    rb = RB(path, b)
    if near is None:
        near = rb.near()
    return score(b, near, kicad.rules(path).clearance, E.for_board(path, b), record_lines(path), rb.bypass_lines(),
                 class_weights(path, b.nets))
