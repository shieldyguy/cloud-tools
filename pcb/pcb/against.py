# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""put's relative forms: a pad set against a pad, or a part beside a part, the pose in words.

    C3.1 against U2.1                     C3's pad 1 faces U2.1, pad edge to pad edge at the
                                          gap, level on the pin's axis, C3 pointing out along
                                          it, its other pad outward
    C3.1 against U2.1 gap 30              the gap in mil
    C3.1 against U2.1 along               C3 lies along the pin row instead, its other pad
                                          toward the anchor part's middle
    C3.1 against U2.1 along, C3.2 toward U2.2    which way the other pad goes: toward a pad,
    C3.1 against U2.1, C3.2 up                   or up, down, left, right (board frame, Y up)
    U2.1 beside J1.B7, U2.3 toward J1.B6  U2 alongside J1: its body parallel to the edge
                                          J1.B7 sits on, outward of it, U2.1 level with J1.B7
                                          (on the pin's axis), pad edge to pad edge at the
                                          gap; the pose words choose the turn, any part of
                                          two pads or more
    R3.1 beside U2.3 end                  past the end of U2.3's row instead: R3 beside U2's
                                          side edge at that end, R3.1 level with U2.3 across
                                          the row (R2 and R3 either side of the USB clamp)

The gap, unless `gap MIL` names it, is the anchor row's standoff (tuck.standoff,
the one definition tuck, put, egress and report all read): 100 mil off a
fine-pitch row, 60 mil off a coarse one, 19.7 mil (0.5 mm) off a part with no row of
pins (a two-pad passive, an SOD-123). The standoff off a fine
row was first 3 mm (style.md rule 1) and a rewrite made it 60 mil by
mistake; it is stated in mil, the way gaps are thought about. Both
forms measure it pad edge to pad edge, the facing pads; a
courtyard it would land on moves it out (the legaliser, legal.py). The placed line says which standoff it
took and why.

Two agents laying out one LDO block by hand, in put X Y DEG,
working out each centre from the pad offsets, and both asked for `against`.
Five agents placing blocks by hand that day found its limit: on a 15-part
block 11 of 26 put calls were refused because `against` only stands a part
end-on from a pad; `beside` is the side pose they asked for. Rotation falls
out of the pose; the caller never gives degrees. Each such command is turned
into a plain `put REF X Y DEG` before put reads the line, from tuck's own
geometry (_axis, _half, _centre_for, _place, pitch), so the rest of put (the
trial copy, the end-state check, the before-copy) is unchanged.

Landing on a part is put's one test, clash(): courtyard on courtyard (same
side), or a pad within the board's clearance of another net's pad on a
shared copper layer. Silk is not in it: silk is `pcb silk`'s job, and put
refused silk overlaps the project's DRC accepts, so agents reached for
--force. A spot that clashes, or stands inside a row's standoff, is
not refused: the legaliser (legal.py) takes the nearest legal spot
that keeps the line's relation, the pose as asked, nothing else moved, and
the sentence names the chain that bound it. --nudge is a no-op kept for old
lines.
"""
from __future__ import annotations

import math

from . import board as B
from .board import pad_box
from . import units as U
from .tuck import (COARSE_MIL, FINE_MIL, FINE_PINS, FINE_PITCH, TIGHT_MIL, _axis, _centre_for, _half, _layers, _out,  # noqa: F401
                   _pads_box, _place, _reach, _row_said, default_gap, in_standoff, is_fine, pitch, rows, standoff)

TIGHT = TIGHT_MIL * 0.0254          # mm: tuck's and report's TIGHT
MIL = U.MIL
DIRS = {"up": (0.0, 1.0), "down": (0.0, -1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}
from .legal import REACH  # noqa: E402,F401  the legaliser's reach, mm from the spot asked
COURT_TOL = 0.01                     # mm two courtyards may share before put refuses: 10 um, under any fab's care (the LDO hands agent's C2 at 0.75 mm sat 5 um into U2's)
VERBS = ("against", "beside")
WORDS = {"against": ("along", "out"), "beside": ("end",)}


def is_against(raw: str) -> bool:
    w = raw.replace(",", " , ").split()
    return len(w) > 2 and w[1].lower() in VERBS


def _pin(word: str, raw: str) -> tuple[str, str]:
    if "." not in word:
        raise SystemExit(f"cannot read {raw.strip()!r}: {word!r} is not REF.PIN; see pcb put --help")
    ref, pin = word.rsplit(".", 1)
    return ref, pin


def parse(raw: str) -> dict:
    """One relative command, as words: {pad, anchor, gap, lie, toward}."""
    head, *rest = raw.split(",")
    w = head.split()
    verb = w[1].lower()
    out = {"raw": raw.strip(), "verb": verb, "pad": _pin(w[0], raw), "anchor": _pin(w[2], raw), "gap": None, "lie": None, "toward": None}
    i = 3
    while i < len(w):
        word = w[i].lower()
        if word in WORDS[verb]:
            out["lie"] = word
        elif word == "gap" and i + 1 < len(w):
            try:
                out["gap"] = U.to_mm(w[i + 1], "gap")
            except ValueError as e:
                raise SystemExit(f"cannot read {raw.strip()!r}: {e}; gap takes mil, `gap 30`")
            i += 1
        else:
            raise SystemExit(f"cannot read {raw.strip()!r}: {w[i]!r}; the words after the anchor are {', '.join(WORDS[verb])}, gap MIL")
        i += 1
    for clause in rest:
        c = clause.split()
        if not c:
            continue
        ref, pin = _pin(c[0], raw)
        if ref != out["pad"][0]:
            raise SystemExit(f"cannot read {raw.strip()!r}: {c[0]} is not a pad of {out['pad'][0]}, the part this command moves")
        what = [x for x in c[1:] if x.lower() != "toward"]
        if len(what) != 1:
            raise SystemExit(f"cannot read {raw.strip()!r}: `{c[0]} toward REF.PIN` or `{c[0]} up|down|left|right`")
        t = what[0]
        out["toward"] = (pin, ("dir", DIRS[t.lower()]) if t.lower() in DIRS else ("pad", _pin(t, raw)))
    return out


def _pad(c: B.Component, pin: str, raw: str) -> B.Pad:
    p = next((p for p in c.pads if p.number == pin), None)
    if p is None:
        raise SystemExit(f"{raw!r}: {c.ref} has no pad {pin} (pads {' '.join(p.number for p in c.pads)})")
    return p


def _box(pts) -> tuple:
    return (min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts))


def court(c: B.Component) -> tuple:
    """The part's courtyard as a box; its pads' box when the footprint has none."""
    pts = [q for s in c.shapes if s.layer.endswith("Courtyard") and s.type != "Text" for q in s.points]
    return _box(pts) if pts else _pads_box(c)


def _body(c: B.Component) -> tuple:
    """The part's body as a box: the largest shape of its assembly drawing (the
    drawing holds the leads too, which made a SOT-23-6 read square), else its courtyard."""
    boxes = [_box(s.points) for s in c.shapes if s.layer.endswith("Assy") and s.type != "Text" and s.points]
    return max(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])) if boxes else court(c)


PAD_TOL = 0.0001                     # mm a pad may stand inside the clearance of another: the 0.1 um a spot is written to. KiCad forgives 0.5 um (its DRCEpsilon); the 1 um this was let PHONES' C20, R9 and R7 stand 0.9 um short and fail its DRC (11/29)


def _into(A, B_, tol: float) -> float:
    """How far two boxes overlap (the smaller of the two overlaps), 0 when they do not by more than tol."""
    dx = min(A[2], B_[2]) - max(A[0], B_[0])
    dy = min(A[3], B_[3]) - max(A[1], B_[1])
    return min(dx, dy) if dx > tol and dy > tol else 0.0


def clash(a: B.Component, b: B.Component, clearance: float) -> tuple[str, float] | None:
    """put's one test of a part landing on another: ("courtyard", mm over)
    when the two courtyards on the same side share more than COURT_TOL, else
    ("pads", mm short) when a pad of one stands closer than the clearance to a
    pad of the other on another net and a shared copper layer, else None.
    Silk plays no part: it is `pcb silk`'s job."""
    if a.side == b.side:
        d = _into(court(a), court(b), COURT_TOL)
        if d > 0:
            return "courtyard", d
    A, Bb = _pads_box(a), _pads_box(b)
    if A[0] > Bb[2] + clearance or Bb[0] > A[2] + clearance or A[1] > Bb[3] + clearance or Bb[1] > A[3] + clearance:
        return None
    worst = 0.0
    for p in a.pads:
        bp = pad_box(p)
        for q in b.pads:
            if p.net >= 0 and p.net == q.net or not (_layers(p) & _layers(q)):
                continue
            bq = pad_box(q)
            dx = max(0.0, bp[0] - bq[2], bq[0] - bp[2])
            dy = max(0.0, bp[1] - bq[3], bq[1] - bp[3])
            worst = max(worst, clearance - math.hypot(dx, dy))
    return ("pads", worst) if worst > PAD_TOL else None


def clash_said(ref: str, other: str, what: str, mm: float, clearance: float) -> str:
    if what == "courtyard":
        return f"{ref}'s courtyard over {other}'s by {mm:.2f} mm"
    return f"{ref}'s pads {U.mil(mm)} inside the {U.mil(clearance)} clearance of {other}'s"


def hits(cand: B.Component, others: list[B.Component], clearance: float = 0.2) -> list[tuple[str, str, float]]:
    """(ref, what, mm) for every part the candidate clashes with (clash: courtyard, then pads)."""
    out = []
    for o in others:
        w = clash(cand, o, clearance)
        if w:
            out.append((o.ref, *w))
    return out


def _poses(part: B.Component, p: B.Pad, q: B.Pad, ux: float, uy: float, cmd: dict, anchor: B.Component, comps: dict,
           gap: float) -> list[tuple[float, str]]:
    """(deg, word) for each pose the words allow, the chosen one first. The
    part's other pads (their middle) go out along the axis, or one way or the
    other along the row; never back into the anchor."""
    ca, sa = math.cos(-part.angle), math.sin(-part.angle)
    rest = [k for k in part.pads if k is not p]
    mx = sum(k.x for k in rest) / len(rest) - p.x
    my = sum(k.y for k in rest) / len(rest) - p.y
    vx, vy = mx * ca - my * sa, mx * sa + my * ca            # p to the other pads, in the footprint frame
    base = math.degrees(math.atan2(vy, vx))
    out = (ux, uy)
    left, right = (-uy, ux), (uy, -ux)
    # a quarter turn always: a part whose other pads' middle is off its pad 1's axis (a four-pad
    # switch) took the odd angle that vector made, SW1 at about 30 deg
    deg = lambda t: (round(((math.degrees(math.atan2(t[1], t[0])) - base) % 360) / 90.0) * 90) % 360
    if cmd["lie"] == "out":
        cands = [out]
    elif cmd["lie"] == "along":
        cands = [left, right]
    else:
        cands = [out, left, right] if cmd["toward"] else [out]
    if cmd["toward"]:
        score = _toward_score(part, p, cmd, comps, lambda t: _at(part, p, q, ux, uy, deg(t), gap)[0])
        cands = sorted(cands, key=score)
    elif len(cands) == 2:
        # along with no word for the other pad: toward the anchor's middle along the row, so the part tucks in
        cx = sum(k.x for k in anchor.pads) / len(anchor.pads) - q.x
        cy = sum(k.y for k in anchor.pads) / len(anchor.pads) - q.y
        cands = sorted(cands, key=lambda t: -(t[0] * cx + t[1] * cy))
    return [(deg(t), "out" if t == out else "along") for t in cands]


def _toward_score(part: B.Component, p: B.Pad, cmd: dict, comps: dict, build):
    """The key that puts first the pose whose named pad lands nearest its pad, or furthest its way."""
    pin, (kind, val) = cmd["toward"]
    named = _pad(part, pin, cmd["raw"])
    tp = None
    if kind == "pad":
        tc = comps.get(val[0])
        if tc is None:
            raise SystemExit(f"{cmd['raw']!r}: no part {val[0]}")
        tp = _pad(tc, val[1], cmd["raw"])

    def score(pose):
        cand = build(pose)
        cp = next(k for k in cand.pads if k.number == p.number)
        cn = next(k for k in cand.pads if k.number == named.number)
        if kind == "dir":
            return -((cn.x - cp.x) * val[0] + (cn.y - cp.y) * val[1])
        return math.hypot(cn.x - tp.x, cn.y - tp.y)
    return score


def _at(part, p, q, ux, uy, deg, gap):
    """The part in pose deg with pad p `gap` off q, edge to edge, level on q's axis."""
    turned = _place(part, part.x, part.y, deg)
    cp = next(k for k in turned.pads if k.number == p.number)
    d = _half(q, ux, uy) + gap + _half(cp, ux, uy)
    x, y = _centre_for(part, p, q, ux, uy, d, deg)
    return _place(part, x, y, deg), d


def _edge(anchor: B.Component, q: B.Pad, end: bool) -> tuple[float, float]:
    """The outward normal of the anchor's edge the part stands beside: q's own axis, or
    with `end` the row's direction toward the end of the row nearer q."""
    ux, uy = _out(anchor, q)
    if not end:
        return float(ux), float(uy)
    rx, ry = -uy, ux
    x0, y0, x1, y1 = court(anchor)
    s = (q.x - (x0 + x1) / 2) * rx + (q.y - (y0 + y1) / 2) * ry
    return (float(rx), float(ry)) if s >= 0 else (float(-rx), float(-ry))


def _beside_at(part: B.Component, p: B.Pad, q: B.Pad, nx: float, ny: float, deg: float, gap: float,
               anchor: B.Component) -> B.Component:
    """The part at deg with pad p on the line through q along n, its pads `gap` past the anchor's
    along n, pad edge to pad edge (the gap is pad edge to pad edge, for
    beside as for against; by courtyard U2 stood 2.0 mm off J1's pins and R3 1.49 by against)."""
    x, y = _centre_for(part, p, q, nx, ny, 0.0, deg)
    m0 = min(_reach(pad_box(k), nx, ny)[0] for k in _place(part, x, y, deg).pads)
    M = max(_reach(pad_box(k), nx, ny)[1] for k in anchor.pads)
    x, y = _centre_for(part, p, q, nx, ny, M + gap - m0, deg)
    return _place(part, x, y, deg)


def _turns(part: B.Component, p: B.Pad, q: B.Pad, nx: float, ny: float, cmd: dict, anchor: B.Component,
           comps: dict, gap: float) -> list[float]:
    """The quarter turns that lay the part's body parallel to the edge (a two-pad part's
    pads along it; a squarish body any way), the chosen first: the pose words' pick,
    else p on the part's face toward the anchor, then the other pads toward the
    anchor's middle along the edge, as `along` tucks."""
    ex, ey = -ny, nx
    ok = []
    for deg in (0.0, 90.0, 180.0, 270.0):
        t = _place(part, part.x, part.y, deg)
        if len(t.pads) == 2:
            vx, vy = t.pads[1].x - t.pads[0].x, t.pads[1].y - t.pads[0].y
        else:
            x0, y0, x1, y1 = _body(t)
            vx, vy = x1 - x0, y1 - y0
        if abs(vx * ex) + abs(vy * ey) >= 0.9 * (abs(vx * nx) + abs(vy * ny)):
            ok.append(deg)
    ok = ok or [0.0, 90.0, 180.0, 270.0]
    build = lambda deg: _beside_at(part, p, q, nx, ny, deg, gap, anchor)
    if cmd["toward"]:
        # the words choose the turn, of all four, for both forms: kept to the turns along the edge,
        # a word across it (`R2.1 beside U2.1 end, R2.2 up` past a row that runs up) chose nothing
        # and the part came out the default way; a tie goes to the body along the edge
        score = _toward_score(part, p, cmd, comps, build)
        return sorted((0.0, 90.0, 180.0, 270.0), key=lambda d: (round(score(d), 3), d not in ok))
    x0, y0, x1, y1 = court(anchor)
    mid = ((x0 + x1) / 2 - q.x) * ex + ((y0 + y1) / 2 - q.y) * ey
    sign = 1.0 if mid >= 0 else -1.0

    def key(deg):
        cand = build(deg)
        cp = next(k for k in cand.pads if k.number == p.number)
        depth = cp.x * nx + cp.y * ny - _reach(court(cand), nx, ny)[0]
        rest = [k for k in cand.pads if k.number != p.number] or [cp]
        mx, my = sum(k.x for k in rest) / len(rest), sum(k.y for k in rest) / len(rest)
        return (round(depth, 2), -sign * ((mx - cp.x) * ex + (my - cp.y) * ey))
    return sorted(ok, key=key)


def _moved_by(raw: str, blocks: dict | None) -> set[str]:
    """The parts a plain put command moves."""
    from . import edit
    return {c[1] for c in edit.expand(edit.parse(raw), blocks) if c[0] in ("put", "move", "rot", "side")}


def _end_tie(anchor: B.Component, q: B.Pad) -> bool:
    """Whether `beside ... end` chose its side by a tie: q stands at the middle of its row
    (a two-pad anchor always: `C1.1 beside R1.1 end` went to +row by s = 0)."""
    ux, uy = _out(anchor, q)
    rx, ry = -uy, ux
    x0, y0, x1, y1 = court(anchor)
    return abs((q.x - (x0 + x1) / 2) * rx + (q.y - (y0 + y1) / 2) * ry) < 1e-6


def _mm(v: float) -> str:
    return f"{v + 0.0:.2f} mm"


def resolve(b: B.Board, commands: str, nudge: bool = False, ignore: set[str] = frozenset(), clearance: float = 0.2,
            blocks: dict | None = None, before: set = frozenset(), named: dict | None = None, wall: tuple | None = None,
            legalise_on: bool = True):
    """The line with each command turned into the spot it takes: a relative command into
    `put REF X Y DEG`, a plain put, move or rot of parts left as typed or, when it lands on
    something, carried to the nearest legal spot (legal.py, the legaliser: put's clash and
    every row's standoff; the pose never changes; nothing else moves). `refused`, a (command,
    why) for a command no spot within legal.REACH clears, with the nearest spot and how far;
    `said`, a line per placed command: where it stands, the gap it took and why, and when
    that is not the spot asked, the binding chain in order. Each command sees every earlier
    command of the line applied, in order; a command whose part a later command of the line
    moves again is not legalised (the line's end state is the test: `L1.1 against U1.5 gap
    23.6, L1.2 down; move L1 0.55 0` was refused on the against spot), and a part the
    line moves later is no obstacle to it. `before`: the pairs that clashed before the line,
    excused while one of the pair stays (put's rule). `named`: REF -> (gap mm, anchor or
    None), the `gap` words. `wall`: the outline's box when it is a real outline. `nudge` is
    kept for old lines and changes nothing: every spot is the legal one. `legalise_on` False
    (--force): every command at the spot asked, for put to write as the designer wants it."""
    from . import edit, legal
    named = named or {}
    comps = {c.ref: c for c in b.components}
    raws = [r.strip() for r in commands.split(";") if r.strip()]
    rel = [parse(r) if is_against(r) else None for r in raws]
    moves = [_moved_by(raw, blocks) if cmd is None else {cmd["pad"][0]} for raw, cmd in zip(raws, rel)]
    last: dict[str, int] = {}
    for i, mv in enumerate(moves):
        for r in mv:
            last[r] = i
    flipped: set[str] = set()
    placed: set[str] = set()                 # parts an earlier command of the line moved: no longer at the seed's spot
    keep, refused, said = [], [], []
    pairs = {frozenset(pr) for pr in before}

    def need_for(m: str, o: str):
        if m in named and named[m][1] in (None, o):
            return named[m][0]
        if o in named and o in placed and named[o][1] in (None, m):
            return named[o][0]
        return None

    orig = dict(comps)

    def same(m: str, o: str) -> bool:
        """The pair stands to each other as it stood: both moved by one displacement, neither turned."""
        a0, b0, a1, b1 = orig[m], orig[o], comps[m], comps[o]
        return (abs(a1.angle - a0.angle) < 1e-9 and abs(b1.angle - b0.angle) < 1e-9
                and abs((a1.x - a0.x) - (b1.x - b0.x)) < 1e-6 and abs((a1.y - a0.y) - (b1.y - b0.y)) < 1e-6)

    def field(unit: set[str], i: int):
        later = set().union(*moves[i + 1:])
        others = [c for r, c in comps.items() if r not in unit and (r not in ignore or r in placed) and r not in flipped and r not in later]
        excused = {(m, o.ref) for m in unit for o in others
                   if frozenset((m, o.ref)) in pairs and (o.ref not in placed or same(m, o.ref))}
        return others, excused

    def legalise(unit: list[B.Component], others, excused, rungs):
        """(rung index, (dx, dy), boxes) of the first rung with a legal spot, else (None, None, boxes)."""
        bxs = legal.boxes(unit, others, clearance, need_for, excused)
        wb = legal.wall_box(unit, wall)

        def check(dx, dy):
            moved = [_place(u, u.x + dx, u.y + dy, math.degrees(u.angle)) for u in unit]
            return not legal.verify(moved, others, clearance, need_for, excused)
        for k, region in enumerate(rungs):
            d = legal.solve(bxs, region, legal.REACH, wb, check)
            if d is not None:
                return k, d, bxs
        return None, None, bxs

    def nearest_beyond(bxs, region, unit):
        d = legal.solve(bxs, region, legal.BEYOND, legal.wall_box(unit, wall))
        return d

    for i, (raw, cmd) in enumerate(zip(raws, rel)):
        if cmd is None:
            # a plain command is applied here, in order, so a relative one after it sees the part where
            # it now stands: `put J1 40 -75 0; U2.1 beside J1.B7` set U2 at J1's old spot (and
            # `move U3 0 -0.4; C2.1 against U3.1` twice that day)
            ex = edit.expand(edit.parse(raw), blocks)
            unit = []
            for c in ex:
                part = comps.get(c[1]) if c[0] in ("put", "move", "rot", "side") else None
                if part is None:
                    continue
                placed.add(c[1])
                deg = math.degrees(part.angle)
                if c[0] == "put":
                    comps[c[1]] = _place(part, c[2], c[3], c[4] if c[4] is not None else deg)
                    if c[5] and c[5] != part.side:
                        flipped.add(c[1])
                elif c[0] == "move":
                    comps[c[1]] = _place(part, part.x + c[2], part.y + c[3], deg)
                elif c[0] == "rot":
                    comps[c[1]] = _place(part, part.x, part.y, c[2])
                elif c[2] != part.side:
                    flipped.add(c[1])
                if c[0] != "side":
                    unit.append(c[1])
            verbs = {c[0] for c in ex}
            unit = list(dict.fromkeys(unit))
            if (not legalise_on or not unit or len(verbs) != 1 or not verbs <= {"put", "move", "rot"} or any(r in flipped for r in unit)
                    or any(last.get(r) != i for r in unit)):
                keep.append(raw)
                continue
            others, excused = field(set(unit), i)
            parts = [comps[r] for r in unit]
            k, d, bxs = legalise(parts, others, excused, [legal.Region()])
            who = " ".join(unit)
            if d is None:
                far = nearest_beyond(bxs, legal.Region(), parts)
                hit = legal.chain(bxs, *(far or (0.0, 0.0)))
                what = ", ".join(dict.fromkeys(bx.said(who) for bx, _at in hit)) or "what stands there"
                refused.append((raw, f"{who} lands on {what}, and no spot within {legal.REACH:g} mm of the one asked clears it"
                                + (f"; the nearest is {_mm(math.hypot(*far))} away, shift ({far[0]:+.3f}, {far[1]:+.3f})" if far
                                   else f"; none within {legal.BEYOND:g} mm either")))
                keep.append(raw)
                continue
            dx, dy = d
            if math.hypot(dx, dy) < 1e-6:
                keep.append(raw)
                continue
            for r in unit:
                u = comps[r]
                comps[r] = _place(u, u.x + dx, u.y + dy, math.degrees(u.angle))
            verb = next(iter(verbs))
            if verb == "move":
                w = raw.split()
                w[-2:] = [f"{float(w[-2]) + dx:.4f}", f"{float(w[-1]) + dy:.4f}"]
                keep.append(" ".join(w))
            else:
                u = comps[unit[0]]
                side = next((c[5] for c in ex if c[0] == "put" and c[5]), None)
                keep.append(f"put {u.ref} {u.x:.4f} {u.y:.4f} {math.degrees(u.angle) % 360:.4f}" + (f" {side.lower()}" if side else ""))
            items = legal.chain(bxs, dx, dy)
            said.append(f"  {who} {_mm(math.hypot(dx, dy))} from the spot asked (`{raw}`), shifted ({dx:+.3f}, {dy:+.3f}): "
                        + ", then ".join(f"{bx.said(who)} let go at {_mm(at)}" for bx, at in items))
            continue
        verb = cmd["verb"]
        (ref, pin), (aref, apin) = cmd["pad"], cmd["anchor"]
        part, anchor = comps.get(ref), comps.get(aref)
        if part is None or anchor is None:
            raise SystemExit(f"{cmd['raw']!r}: no part {ref if part is None else aref}")
        if ref == aref:
            raise SystemExit(f"{cmd['raw']!r}: a pad {verb} a pad of its own part")
        if len(part.pads) < 2:
            raise SystemExit(f"{cmd['raw']!r}: {ref} has one pad; `put {ref} X Y` places it")
        p, q = _pad(part, pin, cmd["raw"]), _pad(anchor, apin, cmd["raw"])
        # a part stands by a pad that is on its own side: a part of that side, or a through-hole pin from
        # the other (a Eurorack board: every jack and pot on the front, the circuit on the back about their pins)
        if q.side not in ("Both", part.side):
            raise SystemExit(f"{cmd['raw']!r}: {ref} is on the {part.side.lower()} and {aref}.{apin} is a surface pad on the "
                             f"{anchor.side.lower()}; `side {ref} {anchor.side.lower()}` first, or `put {ref} X Y DEG` places it")
        asked, why = (cmd["gap"], "") if cmd["gap"] is not None else default_gap(anchor, q)
        gap = asked
        # each pose the words allow: (deg, lie, build(gap), n); `beside ... end` at a row's middle
        # (any two-pad anchor) has two sides, the +row one first by the tie, the other tried too
        # (`C6.1 beside C5.1 end` found nothing clear within 5 mm with a spot on the other side)
        poses = []
        if verb == "against":
            ux, uy = _out(anchor, q)
            deg, lie = _poses(part, p, q, ux, uy, cmd, anchor, comps, gap)[0]
            poses.append((deg, lie, (lambda g, deg=deg: _at(part, p, q, ux, uy, deg, g)[0]), (float(ux), float(uy))))
        else:
            sides = [_edge(anchor, q, cmd["lie"] == "end")]
            if cmd["lie"] == "end" and _end_tie(anchor, q):
                sides.append((-sides[0][0], -sides[0][1]))
            for nx_, ny_ in sides:
                deg = _turns(part, p, q, nx_, ny_, cmd, anchor, comps, gap)[0]
                poses.append((deg, None, (lambda g, deg=deg, nx_=nx_, ny_=ny_: _beside_at(part, p, q, nx_, ny_, deg, g, anchor)),
                              (nx_, ny_)))
        if last.get(ref) != i:
            # a later command of the line moves this part again: its spot is that command's to make legal
            deg, lie, build, (nx, ny) = poses[0]
            cand = build(gap)
            comps[ref] = cand
            placed.add(ref)
            keep.append(f"put {ref} {cand.x:.4f} {cand.y:.4f} {deg:.4f}")
            said.append(f"  {ref}.{pin} {verb} {aref}.{apin}: set where the line moves it from, {deg:.1f} deg")
            continue
        others, excused = field({ref}, i)
        best = None if legalise_on else (0, (0.0, 0.0), [], poses[0][2](gap), 0)
        for rung in ((0, 1) if legalise_on else ()):
            for j, (deg, lie, build, (nx, ny)) in enumerate(poses):
                cand0 = build(gap)
                if verb == "against":
                    region = legal.Region(n=(nx, ny), ray=True) if rung == 0 else legal.Region(n=(nx, ny))
                else:
                    ex_, ey_ = -ny, nx
                    a0, a1 = _reach(court(anchor), ex_, ey_)
                    c0, c1 = _reach(court(cand0), ex_, ey_)
                    region = legal.Region(n=(nx, ny), t=(a0 - c1, a1 - c0)) if rung == 0 else legal.Region(n=(nx, ny))
                k, d, bxs = legalise([cand0], others, excused, [region])
                if d is not None and (best is None or math.hypot(*d) < math.hypot(*best[1]) - 1e-9):
                    best = (j, d, bxs, cand0, rung)
            if best is not None:
                break
        if best is None:
            deg, lie, build, (nx, ny) = poses[0]
            cand0 = build(gap)
            bxs = legal.boxes([cand0], others, clearance, need_for, excused)
            far = nearest_beyond(bxs, legal.Region(n=(nx, ny)), [cand0])
            hit = legal.chain(bxs, *(far or (0.0, 0.0)))
            what = ", ".join(dict.fromkeys(bx.said(ref) for bx, _at in hit)) or "what stands there"
            refused.append((cmd["raw"], f"{ref} {U.mil(gap)} off {aref}.{apin} lands on {what}, and no spot within "
                                        f"{legal.REACH:g} mm clears it" + (f"; the nearest is {_mm(math.hypot(*far))} away" if far else f"; none within {legal.BEYOND:g} mm either")
                                        + f"; `pcb where BOARD {ref}` offers spots"))
            comps[ref] = cand0
            placed.add(ref)
            keep.append(f"put {ref} {cand0.x:.4f} {cand0.y:.4f} {deg:.4f}")
            continue
        j, (dx, dy), bxs, cand0, rung = best
        deg, lie, build, (nx, ny) = poses[j]
        cand = _place(cand0, cand0.x + dx, cand0.y + dy, deg)
        comps[ref] = cand
        placed.add(ref)
        s_out = dx * nx + dy * ny
        t_along = dx * -ny + dy * nx
        gap = asked + s_out
        cp = next(k for k in cand.pads if k.number == p.number)
        level = abs((cp.x - q.x) * -ny + (cp.y - q.y) * nx) < 1e-6
        tw = ""
        if cmd["toward"]:
            tpin, (kind, val) = cmd["toward"]
            tw = f", {ref}.{tpin} " + (f"toward {val[0]}.{val[1]}" if kind == "pad" else next(k for k, v in DIRS.items() if v == val))
        dflt = (f" (the default{f' {U.mil(asked)}' if abs(s_out) > 1e-6 else ''}, {why})") if why else ""
        if verb == "against":
            line = (f"  {ref}.{pin} against {aref}.{apin}: {U.mil(gap)} pad edge to pad edge{dflt}, {'level' if level else 'off level'}, "
                    f"{'pointing out' if lie == 'out' else 'along the row'}{tw}, {deg:.1f} deg")
        else:
            other_side = (f" (the other side of {aref}: {aref}.{apin} stands at its row's middle, a tie, and this side's legal "
                          f"spot is nearer)") if j else ""
            where = f"past the end of {aref}'s row{other_side}" if cmd["lie"] == "end" else f"alongside {aref}'s edge"
            line = (f"  {ref}.{pin} beside {aref}.{apin}{' end' if cmd['lie'] == 'end' else ''}: {U.mil(gap)} pad edge to pad edge{dflt}, "
                    f"{ref}.{pin} {'level with' if level else 'off level from'} {aref}.{apin}, {where}{tw}, {deg:.1f} deg")
        moved = math.hypot(dx, dy) > 1e-6
        if moved:
            items = legal.chain(bxs, dx, dy)
            if abs(t_along) < 1e-6 and items:
                segs = [(asked + at, bx.said(ref)) for bx, at in items]
                line += (f"; {ref} {_mm(segs[0][0])} out instead of {_mm(asked)} ({segs[0][1]})"
                         + "".join(f", then {_mm(v)} ({w})" for v, w in segs[1:]))
            else:
                aside = f"along {aref}'s edge" if verb == "beside" else "aside"
                line += (f"; {ref} {_mm(math.hypot(dx, dy))} from the spot asked, {_mm(abs(t_along))} {aside} and "
                         f"{_mm(s_out)} out: " + ", ".join(f"{bx.said(ref)} let go at {_mm(at)}" for bx, at in items))
            if rung == 1:
                # the relation dropped: the line's relation had no legal spot within REACH
                deg0, lie0, build0, (nx0, ny0) = poses[j]
                c0 = build0(asked)
                b0 = legal.boxes([c0], others, clearance, need_for, excused)
                ray = [bx for bx in b0 if _ray_hits(bx, nx0, ny0, legal.REACH)]
                way = ", ".join(dict.fromkeys(bx.ref for bx in ray)) or "the outline"
                dropped = "not level" if verb == "against" else f"past the end of {aref}'s edge"
                cp0 = next(k for k in cand.pads if k.number == p.number)
                line += (f". {ref}.{pin} is {_mm(math.hypot(cp0.x - q.x, cp0.y - q.y))} off {aref}.{apin}, {dropped}: "
                         f"{way} {'is' if ',' not in way else 'are'} in the way")
        said.append(line)
        keep.append(f"put {ref} {cand.x:.4f} {cand.y:.4f} {deg:.4f}")
    return "; ".join(keep), refused, said


def _ray_hits(bx, nx: float, ny: float, reach: float) -> bool:
    """Whether a box of shifts covers some of the ray from the asked spot out along n."""
    xs = sorted((0.0, nx * reach)); ys = sorted((0.0, ny * reach))
    return bx.x0 < xs[1] and bx.x1 > xs[0] and bx.y0 < ys[1] and bx.y1 > ys[0]
