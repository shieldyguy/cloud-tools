# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Verbs on a KiCad sheet sch never built: the imports of the
client boards were edited for a night with one-off scripts because `sch edit`,
`sch look` and `sch review` all read the layout a build writes. These are
those scripts as verbs. Each keeps the sheet as it was in
<design>/build/sch/NAME.before-VERB.kicad_sch and names the undo.

    sch edit FILE.kicad_sch "move R1 2 0; move J2 0 -3"
        a part moves by grids (+y up) and what hangs off its pins comes
        along when it leads nowhere else: rails, labels, corners, junctions
        and two-pin parts whose every other way out is such a leaf. A wire
        into anything else stretches, with a bend added if it went diagonal.
    sch connector FILE.kicad_sch J2 [--down|--right|--left] [--at X Y] [--from OLD,..] [--bus N] SPEC...
        a connector's pin wiring redrawn, one SPEC per pin in pin-number order: a
        rail name (VBAT, +12V; an end pin only), GND, NAME (global label),
        NAME/ (local label), open. What hung off the pins goes; a wire into
        another part is cut to a two-grid stub carrying the label, so the
        net survives as a pair. --from gives the old pin order's nets when
        the pins are being renumbered. Pins pointing down drop GND two grids
        to its own symbol; pins sideways share one ground bus (--bus grids
        out, default 10) with one symbol at its foot.
    sch fix FILE.kicad_sch --rails [--text REF,..]
        every rail upright whichever way its library drew it (an imported
        import draws +12V below its pin, KiCad's own above), its value text
        beside it, its #PWR reference unique; --text seats REF's reference
        and value beside the body, level, in the frame KiCad reads fields in.
    sch look FILE.kicad_sch REF|X,Y,W,H [--px N] [-o PNG]
        a window onto the sheet through kicad-cli's SVG, at N px/mm.
    sch review FILE.kicad_sch NAME=X,Y,W,H|REF ... [--from FILE]
        the drafter packet for those windows: `tile NAME HASH`, its round,
        the PNG; --from files the report into build/sch/review.txt, an entry
        whose hash is not the window's now refused.

What the night taught, kept here so the verbs hold it: KiCad turns a symbol
first and mirrors on screen after; a field's angle and justification are
stored in the symbol's own frame, so centred text with a compensating
angle is the placement that survives a turn; a label sitting mid-wire is
lost with the wire unless looked for; a rail placed from a template needs
its rotation judged from the library drawing, never assumed.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import re
import subprocess
import sys
import time
from pathlib import Path

from .pinspace import JUNCTION_DOT
from . import sexpr
from .sexpr import Str, dump
from .kicad_out import _Ids
from .kicad_paste import (_top, _ref, _props, _rail_template, _place_rail, _next, _project_refs,
                          _instance_home)
from .kicad_remove import _wire_pts, _same, _on_segment

G = 2.54
LABELS = ("label", "global_label", "hierarchical_label")


# ---------------------------------------------------------------- geometry

def _transform(n, px: float, py: float) -> tuple[float, float]:
    """A library point of a placed symbol on the sheet: turned first, then
    mirrored on screen, which is the order KiCad applies."""
    x, y, rot = sexpr.floats(n, "at", 3)
    mir = sexpr.get(n, "mirror"); mir = str(mir[1]) if mir else None
    X, Y = px, -py
    a = math.radians(rot)
    X, Y = X * math.cos(a) + Y * math.sin(a), -X * math.sin(a) + Y * math.cos(a)
    if mir == "x":
        Y = -Y
    if mir == "y":
        X = -X
    return round(x + X, 4), round(y + Y, 4)


def _lib_of(n, libs):
    """The lib_symbols entry KiCad draws the instance with: its lib_name
    variant when an import gave it one, else its lib_id."""
    variant = sexpr.get(n, "lib_name")
    names = [str(variant[1])] if variant is not None else []
    names.append(str(sexpr.get(n, "lib_id")[1]))
    for lid in names:
        ln = next((x for x in libs if isinstance(x, list) and x and x[0] == "symbol" and str(x[1]) == lid), None)
        if ln is not None:
            return ln
    return None


def _units(n, ln):
    unit = sexpr.get(n, "unit"); unit = int(unit[1]) if unit else 1
    for u in ln:
        if not (isinstance(u, list) and u and u[0] == "symbol"):
            continue
        parts = str(u[1]).rsplit("_", 2)
        if len(parts) == 3 and parts[1].isdigit() and int(parts[1]) not in (0, unit):
            continue
        yield u


def pin_tips(n, libs) -> list[tuple[float, float]]:
    ln = _lib_of(n, libs)
    if ln is None:
        return []
    out = []
    for u in _units(n, ln):
        for pn in u:
            if isinstance(pn, list) and pn and pn[0] == "pin":
                px, py = sexpr.floats(pn, "at")[:2]
                out.append(_transform(n, px, py))
    return out


def pin_numbers(n, libs) -> list[str]:
    """Pin numbers in the order pin_tips and outward list them."""
    ln = _lib_of(n, libs)
    return [str(sexpr.get(pn, "number")[1]) for u in _units(n, ln) for pn in u
            if isinstance(pn, list) and pn and pn[0] == "pin"]


def outward(n, libs) -> list[tuple[tuple[float, float], tuple[int, int]]]:
    """Per pin: its tip and the unit vector pointing away from the body."""
    ln = _lib_of(n, libs)
    out = []
    for u in _units(n, ln):
        for pn in u:
            if isinstance(pn, list) and pn and pn[0] == "pin":
                px, py, ang = sexpr.floats(pn, "at", 3); L = float(sexpr.get(pn, "length")[1])
                tip = _transform(n, px, py)
                body = _transform(n, px + L * math.cos(math.radians(ang)), py + L * math.sin(math.radians(ang)))
                dx, dy = tip[0] - body[0], tip[1] - body[1]; m = math.hypot(dx, dy) or 1.0
                out.append((tip, (round(dx / m), round(dy / m))))
    return out


def bbox(n, libs) -> tuple[float, float, float, float]:
    """The drawn body of a placed symbol on the sheet, pins excluded."""
    ln = _lib_of(n, libs)
    pts = []
    for u in _units(n, ln):
        for g in u:
            if not (isinstance(g, list) and g):
                continue
            if g[0] == "polyline":
                pts += [(float(xy[1]), float(xy[2])) for xy in sexpr.get(g, "pts")[1:]]
            elif g[0] == "rectangle":
                s = sexpr.floats(g, "start"); e = sexpr.floats(g, "end"); pts += [(s[0], s[1]), (e[0], e[1])]
            elif g[0] == "circle":
                c = sexpr.floats(g, "center"); r = float(sexpr.get(g, "radius")[1])
                pts += [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
            elif g[0] == "arc":
                pts += [tuple(sexpr.floats(g, k)[:2]) for k in ("start", "mid", "end")]
    if not pts:
        x, y = sexpr.floats(n, "at", 2)
        return x, y, x, y
    out = [_transform(n, px, py) for px, py in pts]
    xs = [q[0] for q in out]; ys = [q[1] for q in out]
    return min(xs), min(ys), max(xs), max(ys)


def _stub_of(top, sh: "Sheet", t, r):
    """A leaf run from tip t that is one chain of wires ending in exactly
    one label or one rail, with nothing else on it: (wire ids, the label
    or rail node, its point). None for anything richer."""
    wires = [w for w in sh.wires if id(w) in r[0]]
    if not wires:
        return None
    rails = [n for n in sh.syms if id(n) in r[1]]
    if any(not _ref(n).startswith("#") for n in rails) or len(rails) > 1:
        return None
    pts: dict = {}
    for w in wires:
        for q in _wire_pts(w):
            k = next((k for k in pts if _same(k, q)), q); pts[k] = pts.get(k, 0) + 1
    ends = [k for k, c in pts.items() if c == 1]
    if len(ends) != 2 or any(c > 2 for c in pts.values()) or not any(_same(e, t) for e in ends):
        return None
    far = next(e for e in ends if not _same(e, t))
    if any(w for w in sh.wires if id(w) not in r[0] and any(_same(q, far) for q in _wire_pts(w))):
        return None
    labels = [n for n in top if isinstance(n, list) and n and n[0] in LABELS
              and any(_on(tuple(sexpr.floats(n, "at", 2)), *_wire_pts(w)) for w in wires)]
    marks = [n for n in top if isinstance(n, list) and n and n[0] in ("junction", "no_connect")
             and any(_on(tuple(sexpr.floats(n, "at", 2)), *_wire_pts(w)) for w in wires)]
    if marks or len(labels) + len(rails) != 1:
        return None
    if labels and not _same(tuple(sexpr.floats(labels[0], "at", 2)), far):
        return None                                    # a label mid-wire on a run that ends in the air
    if rails and not any(_same(q, far) for q in sh.tips[id(rails[0])]):
        return None
    return r[0], (labels or rails)[0], far


def _on(p, a, b) -> bool:
    """p lies on the straight segment a-b."""
    if _same(p, a) or _same(p, b):
        return True
    ax, ay = a; bx, by = b; px, py = p
    if abs((bx - ax) * (py - ay) - (by - ay) * (px - ax)) > 0.02:
        return False
    return min(ax, bx) - 0.01 <= px <= max(ax, bx) + 0.01 and min(ay, by) - 0.01 <= py <= max(ay, by) + 0.01


def _shift(node, dx: float, dy: float) -> None:
    at = sexpr.get(node, "at")
    if at is not None:
        at[1] = round(float(at[1]) + dx, 4); at[2] = round(float(at[2]) + dy, 4)
    for pr in sexpr.find(node, "property"):
        a = sexpr.get(pr, "at")
        if a is not None:
            a[1] = round(float(a[1]) + dx, 4); a[2] = round(float(a[2]) + dy, 4)


def _wire(ids, a, b) -> list:
    return ["wire", ["pts", ["xy", round(a[0], 4), round(a[1], 4)], ["xy", round(b[0], 4), round(b[1], 4)]],
            ["stroke", ["width", 0], ["type", "default"]], ["uuid", ids()]]


def _label(ids, name: str, p, rot: int, kind: str = "global_label", shape: str = "bidirectional") -> list:
    just = "left" if rot in (0, 90) else "right"
    node = [kind, Str(name)]
    if kind in ("global_label", "hierarchical_label"):
        node.append(["shape", shape])
    node += [["at", round(p[0], 4), round(p[1], 4), rot],
             ["effects", ["font", ["size", 1.27, 1.27]], ["justify", just]], ["uuid", ids()]]
    return node


def _last(top) -> int:
    return max(i for i, n in enumerate(top) if isinstance(n, list) and n and n[0] in ("wire", "symbol"))


def _ids(sheet: Path, verb: str):
    """uuids seeded by the sheet as it is now: a verb run twice on one sheet
    must not hand out the uuids its first run's survivors already carry."""
    return _Ids(f"{verb}-{hashlib.sha1(sheet.read_bytes()).hexdigest()[:12]}")


def foreign(sheet: Path) -> bool:
    """True for a sheet sch never built: no layout.json beside the design,
    or one holding only a sync record (sch fix writes that) and no placements.
    The staged sheet in build/sch has its layout.json beside it: read as one
    sch never built, `sch fix --text` and `--swap` edited it raw (svf)."""
    here = Path(sheet).resolve().parent
    lay = here / "layout.json" if (here.name == "sch" and here.parent.name == "build") else here.parent / "build" / "sch" / "layout.json"
    if not lay.exists():
        return True
    try:
        data = json.loads(lay.read_text())
    except Exception:
        return True
    return not data.get("placements") and not data.get("kicad_frame")


def _home(sheet) -> Path:
    """The design folder a sheet's build/ belongs in: the sheet's own folder
    when docs/ sits beside it (an adopted design's pages are at its root),
    else the one above (a sheet sch built lives in kicad/). Before-copies of
    the control board's root pages landed one folder up, outside the design."""
    d = Path(sheet).resolve().parent
    return d if (d / "docs").is_dir() else d.parent


def _keep(sheet: Path, verb: str) -> Path:
    """The sheet as it was, beside the design: build/sch/NAME.before-VERB.kicad_sch."""
    keep = _home(sheet) / "build" / "sch"
    keep.mkdir(parents=True, exist_ok=True)
    from .project import keep_scratch_out
    keep_scratch_out(keep.parent)
    dst = keep / f"{sheet.stem}.before-{verb}.kicad_sch"
    shutil.copy(sheet, dst)
    return dst


class Sheet:
    """One read of a sheet's parts, pin tips and wires, for the questions
    the verbs ask: what is at a point, where does a wire go."""

    def __init__(self, top):
        self.top = top
        self.libs = sexpr.get(top, "lib_symbols")
        self.syms = [n for n in top if isinstance(n, list) and n and n[0] == "symbol"]
        self.wires = [n for n in top if isinstance(n, list) and n and n[0] == "wire" and len(_wire_pts(n)) == 2]
        self.tips = {id(n): pin_tips(n, self.libs) for n in self.syms}

    def part(self, ref: str):
        n = next((n for n in self.syms if _ref(n) == ref), None)
        if n is None:
            raise SystemExit(f"{ref}: no such part on the sheet")
        return n

    def parts_at(self, p):
        return [n for n in self.syms if any(_same(p, t) for t in self.tips[id(n)])]

    def wires_at(self, p):
        return [w for w in self.wires if any(_same(p, e) for e in _wire_pts(w))]

    @staticmethod
    def other(w, p):
        a, b = _wire_pts(w)
        return b if _same(p, a) else a

    def leafy(self, p, came, seen):
        """The wires and parts reachable from p (not back through `came`)
        when all of it is leaves: rails, labels, corners, junctions and
        two-pin parts whose other pin is leafy. None when something fixed
        is reached."""
        wires, parts = set(), set()
        for n in self.parts_at(p):
            if id(n) in seen:
                continue
            if _ref(n).startswith("#"):
                parts.add(id(n)); continue
            if len(self.tips[id(n)]) != 2:
                return None
            parts.add(id(n)); seen = seen | {id(n)}
            for t in self.tips[id(n)]:
                if _same(t, p):
                    continue
                r = self.leafy(t, None, seen)
                if r is None:
                    return None
                wires |= r[0]; parts |= r[1]
        for w in self.wires_at(p):
            if w is came or id(w) in wires:
                continue
            wires.add(id(w))
            r = self.leafy(self.other(w, p), w, seen)
            if r is None:
                return None
            wires |= r[0]; parts |= r[1]
        return wires, parts


# ---------------------------------------------------------------- edit: move

def _move(top, ref: str, dx: float, dy: float, ids) -> tuple[list[str], int, int, int, int]:
    sh = Sheet(top)
    start = sh.part(ref)
    return carry(top, sh, start, [(t, dx, dy) for t in sh.tips[id(start)]], ids, with_start=True)


def carry(top, sh: "Sheet", start, deltas, ids, with_start: bool = False) -> tuple[list[str], int, int, int, int]:
    """What hangs on START's pin tips follows each tip's own move, given
    as (tip, dx, dy): a leaf run (to a rail, a label, nothing) shifts
    whole, a run into another part stretches, bending once when it must,
    and a wire pulled to nothing goes. with_start moves START itself by
    the first delta (`move`); without it START stays and only its pins
    have moved -- a symbol swapped for one drawn differently.
    Returns (parts moved, rails moved, wires along, stretched, bends)."""
    seen = {id(start)}
    claimed: set = set()
    plan = []
    restub = []                                            # (wire, old tip, new tip, outward): a stub re-laid from the new pin
    for d in deltas:
        t, dx, dy = d[:3]; out = d[3] if len(d) > 3 else None
        wires, syms, stretch = set(), set(), []
        for n in sh.parts_at(t):                       # a rail sitting on the pin itself
            if n is not start and _ref(n).startswith("#"):
                syms.add(id(n))
        for w in sh.wires_at(t):
            if id(w) in claimed:
                continue
            r = sh.leafy(sh.other(w, t), w, seen | syms)
            if r is not None and not with_start and any(not _ref(n).startswith("#") for n in sh.syms if id(n) in r[1]):
                r = None                                   # a swap moves no neighbour: the run to it stretches
            if r is not None and out is not None:
                chain = _stub_of(top, sh, t, (r[0] | {id(w)}, r[1]))       # leafy leaves out the wire it was asked from
                if chain is not None:
                    # a chain of wires to one label or one rail, nothing else on it: laid again as a stub
                    # straight out of the new pin -- its own length when it was one wire, two grids otherwise
                    restub.append((chain, t, (t[0] + dx, t[1] + dy), out)); claimed |= chain[0]; continue
            if r is None:
                stretch.append((w, t))
            else:
                wires.add(id(w)); wires |= r[0]; syms |= r[1]
        claimed |= wires
        plan.append((t, dx, dy, wires, syms, stretch))
    moved_syms: set = set()
    # each mark moves once: shifted onto a tip not yet visited (a row of pins
    # at one pitch, moved a whole number of pitches) it would ride again --
    # U1's no-connect crosses on PB0-PB2 slid onto GND pins 55 and 56
    marked: set = set()
    n_along = n_stretch = 0
    new = []
    if with_start and deltas:
        _, dx, dy = deltas[0]
        _shift(start, dx, dy)
        moved_syms.add(id(start))
    for t, dx, dy, wires, syms, stretch in plan:
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            continue
        pts = [t]
        for w in sh.wires:
            if id(w) in wires:
                pts += [tuple(q) for q in _wire_pts(w)]
        for n in sh.syms:
            if id(n) in syms:
                pts += sh.tips[id(n)]
                _shift(n, dx, dy)
        moved_syms |= syms
        segs = [_wire_pts(w) for w in sh.wires if id(w) in wires]
        for n in top:
            if isinstance(n, list) and n and n[0] in LABELS + ("junction", "no_connect") and id(n) not in marked:
                p = tuple(sexpr.floats(n, "at", 2))
                if any(_same(p, q) for q in pts) or any(_on(p, a, b) for a, b in segs):   # a label mid-wire rides along
                    _shift(n, dx, dy); marked.add(id(n))
        for w in sh.wires:
            if id(w) in wires:
                for xy in sexpr.get(w, "pts")[1:]:
                    xy[1] = round(float(xy[1]) + dx, 4); xy[2] = round(float(xy[2]) + dy, 4)
        n_along += len(wires)
        for w, tip in stretch:
            pts_ = sexpr.get(w, "pts")
            k = 0 if _same(tip, (float(pts_[1][1]), float(pts_[1][2]))) else 1
            xy = pts_[1 + k]; fixed = pts_[2 - k]
            mx, my = float(xy[1]) + dx, float(xy[2]) + dy
            fx, fy = float(fixed[1]), float(fixed[2])
            was_vertical = abs(float(xy[1]) - fx) < 0.01
            old_seg = ((float(xy[1]), float(xy[2])), (fx, fy))
            if abs(mx - fx) > 0.01 and abs(my - fy) > 0.01:
                corner = (fx, my) if was_vertical else (mx, fy)
                xy[1] = round(corner[0], 4); xy[2] = round(corner[1], 4)
                new.append(_wire(ids, corner, (mx, my)))
            else:
                xy[1] = round(mx, 4); xy[2] = round(my, 4)
            # a label that sat mid-wire and is off the shortened run moves with the pin's end
            for n in top:
                if isinstance(n, list) and n and n[0] in LABELS + ("junction", "no_connect") and id(n) not in marked:
                    q = tuple(sexpr.floats(n, "at", 2))
                    if _on(q, *old_seg) and not _same(q, old_seg[1]) and not _on(q, (float(xy[1]), float(xy[2])), (fx, fy)):
                        _shift(n, dx, dy); marked.add(id(n))
            n_stretch += 1
            # a stretched wire pulled to nothing goes
            a, b = _wire_pts(w)
            if _same(a, b) and w in top:
                top.remove(w)
    for (wires_, mark, far), t, nt, (ox, oy) in restub:
        first = next(w for w in sh.wires if id(w) in wires_)
        if len(wires_) == 1:
            a, b = _wire_pts(first)
            L = math.hypot(b[0] - a[0], b[1] - a[1])
        else:
            L = 2 * G
        end = (round(nt[0] + ox * L, 4), round(nt[1] + oy * L, 4))
        if mark[0] in LABELS:
            at = sexpr.get(mark, "at"); at[1], at[2] = end
            at[3] = {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}.get((ox, oy), 0)
            eff = sexpr.get(mark, "effects")
            if eff is not None:
                j = sexpr.get(eff, "justify")
                if j is not None:
                    j[1:] = ["left" if at[3] in (0, 90) else "right"]
        else:
            _shift(mark, end[0] - far[0], end[1] - far[1]); moved_syms.add(id(mark))
        for w in list(top):
            if isinstance(w, list) and w and w[0] == "wire" and id(w) in wires_ and w is not first:
                top.remove(w)
        pts_ = sexpr.get(first, "pts")
        pts_[1][1:] = [round(nt[0], 4), round(nt[1], 4)]; pts_[2][1:] = list(end)
        n_stretch += 1
    last = _last(top)
    for w in new:
        top.insert(last + 1, w); last += 1
    names = sorted(_ref(n) for n in sh.syms if id(n) in moved_syms and not _ref(n).startswith("#"))
    rails = sum(1 for n in sh.syms if id(n) in moved_syms and _ref(n).startswith("#"))
    return names, rails, n_along, n_stretch, len(new)


def _label_move(top, name: str, dx: float, dy: float, angle: float | None = None) -> str:
    """`label NAME DX DY [ANGLE]`: the label of that name slides by grids
    along the wire it sits on and turns to ANGLE (0 reads rightward from
    its anchor, 180 leftward); off the wire the netlist guard refuses it.
    Two labels of one name: the one nearest another label is taken (a
    name dropped on top of another, HS_ISENSE on PA5)."""
    labels = [n for n in top if isinstance(n, list) and n and n[0] in LABELS and str(n[1]) == name]
    if not labels:
        raise SystemExit(f"no label {name} on the sheet")
    others = [tuple(sexpr.floats(n, "at", 2)) for n in top if isinstance(n, list) and n and n[0] in LABELS and str(n[1]) != name]
    lab = min(labels, key=lambda n: min([math.dist(tuple(sexpr.floats(n, "at", 2)), o) for o in others] or [0]))
    _shift(lab, dx, dy)
    if angle is not None:
        at = sexpr.get(lab, "at")
        if len(at) > 3:
            at[3] = angle
        else:
            at.append(angle)
        eff = sexpr.get(lab, "effects"); j = sexpr.get(eff, "justify") if eff is not None else None
        if j is not None:
            j[1:] = ["left" if angle in (0, 90) else "right"] + [w for w in j[2:] if str(w) in ("top", "bottom")]
    at = sexpr.floats(lab, "at", 3)
    return f"{name} moved {dx / G:g} {-dy / G:g} to ({at[0]:g}, {at[1]:g}){f', turned {angle:g}' if angle is not None else ''}"


def _partition(sheet: Path) -> dict:
    """The page's nets by sch's own reader: each set of (ref, pin) to its name."""
    from .kicad_in import read
    _, nets, _ = read(sheet)
    return {frozenset(v): name for name, v in nets.items() if len(v) > 1}


def _nets(sheet: Path) -> tuple[set[frozenset], str]:
    """The nets an edit is judged on, and their scope: the whole project's,
    from kicad-cli's netlist of the root sheet, when kicad-cli is here;
    else this page's. A page's wire can carry a net out through a
    hierarchical label, and only the project's netlist shows that net
    split (the client MCU page)."""
    from . import kicad_cli
    nets, _why = kicad_cli.project_nets(sheet)
    if nets is not None:
        return nets, "project"
    return set(_partition(sheet)), "page"


def _rail(top, ref: str, pin: str, net: str, grids: float, ids, sheet: Path, project, root) -> str:
    """The wire run from REF's pin PIN (its number, as the circuit file
    names it; a number the part lacks is read as a 1-based lib-order
    index, the old form) to its rail goes; a stub of GRIDS straight out
    of the pin ends in a NET rail pointing up. A run that reaches another
    part is left alone."""
    libs = sexpr.get(top, "lib_symbols")
    have = {str(n[1]) for n in libs if isinstance(n, list) and n and n[0] == "symbol"}
    sh = Sheet(top); j = sh.part(ref)
    nums = pin_numbers(j, libs)
    k = nums.index(str(pin)) if str(pin) in nums else int(pin) - 1
    tip, (ox, oy) = outward(j, libs)[k]
    dead_w, dead_n = set(), set(); frontier = [(tip, None)]
    while frontier:
        p, came = frontier.pop()
        for n in sh.parts_at(p):
            if n is not j and _ref(n).startswith("#"):
                dead_n.add(id(n))
        for n in top:
            if isinstance(n, list) and n and n[0] == "junction" and _same(tuple(sexpr.floats(n, "at", 2)), p):
                dead_n.add(id(n))
        for w in sh.wires_at(p):
            if id(w) in dead_w or w is came:
                continue
            o = sh.other(w, p)
            if any(n is not j and not _ref(n).startswith("#") for n in sh.parts_at(o)):
                continue
            dead_w.add(id(w)); frontier.append((o, w))
    top[:] = [n for n in top if not (isinstance(n, list) and n and ((n[0] == "wire" and id(n) in dead_w) or id(n) in dead_n))]
    e = (tip[0] + ox * grids * G, tip[1] + oy * grids * G)
    found = _rail_template(sheet.parent, top, net, libs, have)
    if found is None:
        raise SystemExit(f"no {net} rail symbol anywhere in the project to copy")
    tmpl = found[0] if isinstance(found, tuple) else found
    last = _last(top)
    top.insert(last + 1, _wire(ids, tip, e))
    top.insert(last + 2, _place_rail(tmpl, e[0], e[1], 0.0, _next(_project_refs(sheet.parent), "#PWR"), ids, project, root))
    return f"{ref}.{pin}: {len(dead_w)} wire(s) and {len(dead_n)} symbol(s) of its old run gone; {net} on a {grids:g}-grid stub"


def _cut(top, ref: str, pin: str) -> str:
    """The wire from REF's pin PIN back to the first place its run branches
    (a junction dot, a third wire, another pin) goes, and a dot left
    joining only two wires with it. The pin is bare after; the rest of
    the net is untouched."""
    libs = sexpr.get(top, "lib_symbols")
    sh = Sheet(top); j = sh.part(ref)
    nums = pin_numbers(j, libs)
    if str(pin) not in nums:
        raise SystemExit(f"{ref} has no pin {pin} (pins {', '.join(nums)})")
    tip, _o = outward(j, libs)[nums.index(str(pin))]
    dots = [n for n in top if isinstance(n, list) and n and n[0] == "junction"]

    def dot_at(p):
        return next((n for n in dots if _same(tuple(sexpr.floats(n, "at", 2)), p)), None)

    dead, p, came = [], tip, None
    while True:
        ws = [w for w in sh.wires_at(p) if w is not came]
        if len(ws) != 1:
            break
        w = ws[0]; dead.append(w); o = sh.other(w, p)
        if dot_at(o) is not None or len(sh.wires_at(o)) != 2 or sh.parts_at(o):
            p = o
            break
        p, came = o, w
    ids_ = {id(w) for w in dead}
    top[:] = [n for n in top if not (isinstance(n, list) and n and n[0] == "wire" and id(n) in ids_)]
    d = dot_at(p)
    gone_dot = 0
    if d is not None and len(Sheet(top).wires_at(p)) + len(Sheet(top).parts_at(p)) < 3:
        top.remove(d); gone_dot = 1
    return f"{ref}.{pin}: {len(dead)} wire(s) cut back to {p[0]:g} {p[1]:g}{', its dot gone' if gone_dot else ''}; the pin is bare"


def _rot(top, ref: str, angle: float) -> str:
    """An unwired part turned to ANGLE (0, 90, 180, 270), its reference and
    value set to its right. A wired part keeps its turn: its wires would
    have to follow, and that is a redraw, not a rotation."""
    sh = Sheet(top); j = sh.part(ref)
    if any(sh.wires_at(t) for t in sh.tips[id(j)]):
        raise SystemExit(f"{ref} has wires on its pins; rot turns only an unwired part (sch add puts one down unwired)")
    if round(angle) % 90:
        raise SystemExit(f"rot {ref} {angle:g}: a quarter turn, 0 90 180 or 270")
    at = sexpr.get(j, "at")
    x, y = float(at[1]), float(at[2])
    if len(at) > 3:
        at[3] = round(angle) % 360
    else:
        at.append(round(angle) % 360)
    def hidden(pr):
        eff = sexpr.get(pr, "effects")
        return eff is not None and any(isinstance(c, list) and c and c[0] == "hide" and str(c[-1]) != "no" for c in eff) \
            or any(isinstance(c, list) and c and c[0] == "hide" and str(c[-1]) != "no" for c in pr)
    shown = [pr for pr in sexpr.find(j, "property") if str(pr[1]) in ("Reference", "Value") or not hidden(pr)]
    # Reference, Value, then any other shown field (a rating), a line each
    shown.sort(key=lambda pr: {"Reference": 0, "Value": 1}.get(str(pr[1]), 2))
    for k, pr in enumerate(shown):
        name = str(pr[1])
        # KiCad keeps a field in the part's own frame: an upright part's
        # text reads level at the part's angle; field and part turns add to
        # a half turn, which KiCad levels by mirroring the justify
        a = sexpr.get(pr, "at")
        up = round(angle) % 180 == 90
        a[1] = round(x + 0.75 * G if up else x, 4)
        a[2] = round(y - G / 2 + k * G if up else (y - 2 * G if k == 0 else y + 2 * G + (k - 1) * G), 4)
        if len(a) > 3:
            a[3] = round(angle) % 360 if up else 0
        else:
            a.append(round(angle) % 360 if up else 0)
        eff = sexpr.get(pr, "effects")
        if eff is not None:
            eff[:] = [c for c in eff if not (isinstance(c, list) and c and c[0] == "justify")]
            if up:
                eff.append(["justify", "right"])
    return f"{ref} turned to {round(angle) % 360}"


def _flip(top, ref: str, axis: str) -> str:
    """An unwired part mirrored where it stands: `lr` left-right (KiCad's
    mirror y), `ud` top-bottom (mirror x), the pins trading sides about
    the part's own origin. A wired part refuses as rot does. Both mirrors
    together are a half turn, so a second axis becomes the turn instead."""
    sh = Sheet(top); j = sh.part(ref)
    if any(sh.wires_at(t) for t in sh.tips[id(j)]):
        raise SystemExit(f"{ref} has wires on its pins; flip mirrors only an unwired part (`cut {ref} PIN` each pin first)")
    want = {"lr": "y", "ud": "x"}.get(axis)
    if want is None:
        raise SystemExit(f"flip {ref} {axis}: lr (left-right) or ud (top-bottom)")
    at = sexpr.get(j, "at")
    had = sexpr.get(j, "mirror"); had = str(had[1]) if had else None
    j[:] = [c for c in j if not (isinstance(c, list) and c and c[0] == "mirror")]
    if had is None:
        j.insert(j.index(at) + 1, ["mirror", want])
    elif had != want:                                   # x and y together: a half turn, no mirror
        if len(at) > 3:
            at[3] = (round(float(at[3])) + 180) % 360
        else:
            at.append(180)
    return f"{ref} flipped {'left-right' if axis == 'lr' else 'top-bottom'}"


def _wire_pins(top, a: str, b: str, ids) -> str:
    """A wire from pin tip to pin tip (REF.PIN each): straight when they
    line up, else across from the first and then up or down to the second.
    A dot where it lands on a tip that already carries a wire."""
    libs = sexpr.get(top, "lib_symbols")
    sh = Sheet(top)

    def tip(rp):
        ref, _, pin = rp.rpartition(".")
        j = sh.part(ref); nums = pin_numbers(j, libs)
        if pin not in nums:
            raise SystemExit(f"{ref} has no pin {pin} (pins {', '.join(nums)})")
        return outward(j, libs)[nums.index(pin)][0]

    ta, tb = tip(a), tip(b)
    # the wires already on B's net, by their ends from B's tip
    run, frontier = [], [tb]
    while frontier:
        q = frontier.pop()
        for w_ in sh.wires_at(q):
            if any(w_ is r for r in run):
                continue
            run.append(w_); frontier.append(sh.other(w_, q))
    ends = [tb]
    if _same((ta[0], 0), (tb[0], 0)) or _same((0, ta[1]), (0, tb[1])):
        pts = [ta, tb]
    else:
        pts = None
        for c in ((ta[0], tb[1]), (tb[0], ta[1])):
            # a corner that lands on B's own wire stops there with a dot:
            # the rest of the way is already drawn
            if any(_on(c, *_wire_pts(w_)) for w_ in run):
                pts = [ta, c]; ends = [c]
                break
        pts = pts or [ta, (tb[0], ta[1]), tb]
    last = _last(top)
    for k in range(len(pts) - 1):
        top.insert(last + 1 + k, _wire(ids, pts[k], pts[k + 1]))
    dots = 0
    for t in [ta] + ends:
        if len(sh.wires_at(t)) >= 1 or any(_on(t, *_wire_pts(w_)) for w_ in sh.wires):
            top.insert(_last(top) + 1, ["junction", ["at", round(t[0], 4), round(t[1], 4)], ["diameter", JUNCTION_DOT], ["color", 0, 0, 0, 0], ["uuid", ids()]])
            dots += 1
    return f"{a} to {b}: {len(pts) - 1} wire(s){f', {dots} dot(s)' if dots else ''}"


KINDS = {"local": "label", "global": "global_label", "hier": "hierarchical_label"}


def _kind_label(top, ids, name: str, p, angle: int, just: str, kind: str) -> list:
    """The label `tag` and `name` put down: local as before; global or hier
    through _label, taking the shape a label of that name already has on
    the sheet (a hierarchical label's direction is its sheet pin's)."""
    if kind == "label":
        return ["label", Str(name), ["at", p[0], p[1], angle], ["fields_autoplaced", "yes"],
                ["effects", ["font", ["size", 1.27, 1.27]], ["justify", just, "bottom"]], ["uuid", ids()]]
    same = [n for n in top if isinstance(n, list) and n and n[0] == kind and str(n[1]) == name]
    shp = sexpr.get(same[0], "shape") if same else None
    return _label(ids, name, p, angle, kind, str(shp[1]) if shp else _SHAPES.get((kind, name), "bidirectional"))


# each label's shape as the sheet was loaded: `unlabel X; ... tag ... X hier`
# re-lays a label the same edit removed, and it keeps its direction
_SHAPES: dict = {}


WAYS = {"right": (1, 0), "left": (-1, 0), "up": (0, -1), "down": (0, 1)}


def _tag(top, ref: str, pin: str, name: str, grids: int, ids, kind: str = "label", way: str | None = None) -> str:
    """A stub of GRIDS straight out of a bare pin and a label NAME on its
    end, reading away from the part: local, or global / hier by the kind
    word (`tag U1 11 MODE_SIGNAL 3 global`). A way word (right, left, up,
    down) turns the stub at the tip: an output at the foot of a column
    reads out sideways where a label straight down would run off the page."""
    libs = sexpr.get(top, "lib_symbols")
    sh = Sheet(top); j = sh.part(ref)
    nums = pin_numbers(j, libs)
    if str(pin) not in nums:
        raise SystemExit(f"{ref} has no pin {pin} (pins {', '.join(nums)})")
    tip, (ox, oy) = outward(j, libs)[nums.index(str(pin))]
    if sh.wires_at(tip):
        raise SystemExit(f"{ref}.{pin} has a wire on it: `cut {ref} {pin}` first")
    if way is not None:
        ox, oy = WAYS[way]
    e = (round(tip[0] + ox * grids * G, 4), round(tip[1] + oy * grids * G, 4))
    # the stub must end in clear air: on a wire, a pin or a label it would join that net
    hit = [w for w in sh.wires if _on(e, *_wire_pts(w)) or any(_on(q, tip, e) for q in _wire_pts(w))]
    hit += [n for n in sh.parts_at(e)]
    hit += [n for n in top if isinstance(n, list) and n and n[0] in LABELS and _on(tuple(sexpr.floats(n, "at", 2)), tip, e)]
    if hit:
        raise SystemExit(f"tag {ref} {pin}: a {grids:g}-grid stub runs into the drawing at {e[0]:g} {e[1]:g}; "
                         f"give another length (tag {ref} {pin} {name} GRIDS) or move {ref} first")
    angle, just = {(1, 0): (0, "left"), (-1, 0): (180, "right"), (0, -1): (90, "left"), (0, 1): (270, "right")}[(round(ox), round(oy))]
    last = _last(top)
    top.insert(last + 1, _wire(ids, tip, e))
    top.insert(last + 2, _kind_label(top, ids, name, e, angle, just, kind))
    return f"{ref}.{pin}: {name} on a {grids}-grid stub"


def _name(top, ref: str, pin: str, name: str, ids, kind: str = "label") -> str:
    """A local label NAME on the wire at REF's pin PIN, at the pin's tip,
    reading away from the part: an unnamed net given its name where it is
    already drawn (a client board's COM1-NC2 jumper, TAIL_FEED). The
    pin must carry a wire; a bare pin takes `tag`."""
    libs = sexpr.get(top, "lib_symbols")
    sh = Sheet(top); j = sh.part(ref)
    nums = pin_numbers(j, libs)
    if str(pin) not in nums:
        raise SystemExit(f"{ref} has no pin {pin} (pins {', '.join(nums)})")
    tip, (ox, oy) = outward(j, libs)[nums.index(str(pin))]
    if not sh.wires_at(tip):
        raise SystemExit(f"{ref}.{pin} carries no wire: `tag {ref} {pin} {name}` draws a stub with the label")
    angle, just = {(1, 0): (0, "left"), (-1, 0): (180, "right"), (0, -1): (90, "left"), (0, 1): (270, "right")}[(round(ox), round(oy))]
    top.insert(_last(top) + 1, _kind_label(top, ids, name, (round(tip[0], 4), round(tip[1], 4)), angle, just, kind))
    return f"{ref}.{pin}: {name} on its wire"


def _kind(words: list[str], cmd: str) -> str:
    if not words:
        return "label"
    if len(words) > 1 or words[0] not in KINDS:
        raise SystemExit(f"{cmd!r}: the label kind is local, global or hier")
    return KINDS[words[0]]


def edit(sheet: Path, commands: list[str], force: bool = False) -> int:
    """`move REF DX DY`, `rail REF PIN NET [GRIDS]`, `label`, `unlabel NAME`, `relabel OLD NEW`,
    `cut REF PIN`, `tag REF PIN NAME [GRIDS] [global|hier]`, `name REF PIN NAME [global|hier]`, `rot REF ANGLE`, `flip REF [lr|ud]`, `wire A.P B.P`,
    `block NAME REF...` and `prune` commands, ; separated,
    in grids with +y up. A move whose stretched wire lands on another pin
    joins two nets; the netlist is compared before and after and the sheet
    put back unless --force."""
    sheet = Path(sheet).resolve()
    cmds = [c.strip() for c in ";".join(commands).split(";") if c.strip()]
    if not cmds:
        print("nothing to do: give `move REF DX DY` or `rail REF PIN NET` commands", file=sys.stderr)
        return 2
    for c in cmds:
        w = c.split()
        ok = (w[0] == "move" and len(w) == 4) or (w[0] == "rail" and len(w) in (4, 5)) or (w[0] == "label" and len(w) in (4, 5)) or (w[0] == "unlabel" and len(w) == 2) or (w[0] == "relabel" and len(w) == 3) or (w[0] == "cut" and len(w) == 3) or (w[0] == "tag" and len(w) in (4, 5, 6, 7)) or (w[0] == "name" and len(w) in (4, 5)) or (w[0] == "rot" and len(w) == 3) or (w[0] == "flip" and len(w) in (2, 3)) or (w[0] == "wire" and len(w) == 3) or (w[0] == "block" and len(w) >= 3) or w == ["prune"]
        if not ok:
            print(f"{c!r}: on a sheet sch never built the commands are `move REF DX DY`, `rail REF PIN NET [GRIDS]`, `label NAME DX DY [ANGLE]`, `unlabel NAME`, `relabel OLD NEW`, `cut REF PIN`, `tag REF PIN NAME [GRIDS] [global|hier] [right|left|up|down]`, `name REF PIN NAME [global|hier]` (a label on a drawn wire), `rot REF ANGLE` (unwired), `flip REF [lr|ud]` (unwired), `wire REF.PIN REF.PIN`, `block NAME REF [REF...]` and `prune`; "
                  f"for rot, map and the rest the design needs a layout (sch pull)", file=sys.stderr)
            return 2
    kept = _keep(sheet, "edit")
    before, scope = _nets(sheet)
    doc, top = _top(sheet); ids = _ids(sheet, "edit")
    _SHAPES.clear()
    _SHAPES.update({(str(n[0]), str(n[1])): str(sexpr.get(n, "shape")[1]) for n in top
                    if isinstance(n, list) and n and n[0] in LABELS and sexpr.get(n, "shape") is not None})
    notes = {str(n[1]): str(pr[2]) for n in top if isinstance(n, list) and n and n[0] in LABELS
             for pr in sexpr.find(n, "property") if len(pr) > 2 and str(pr[1]) == "Note"}
    project, root = _instance_home(sheet, top)
    try:
        for c in cmds:
            w = c.split()
            if w[0] == "rail":
                print(_rail(top, w[1], w[2], w[3], float(w[4]) if len(w) > 4 else 2, ids, sheet, project, root))
                continue
            if w[0] == "label":
                print(_label_move(top, w[1], float(w[2]) * G, -float(w[3]) * G, float(w[4]) if len(w) > 4 else None))
                continue
            if w[0] == "cut":
                print(_cut(top, w[1], w[2]))
                continue
            if w[0] == "block":
                # the Block property the pull reads; the circuit file's block
                # lines follow on the next sch pull
                sh_ = Sheet(top)
                for r in w[2:]:
                    j = sh_.part(r)
                    props = {str(pr[1]): pr for pr in sexpr.find(j, "property") if len(pr) > 2}
                    if "Block" in props:
                        props["Block"][2] = Str(w[1])
                    else:
                        at = sexpr.floats(j, "at", 2)
                        last = max(k for k, c in enumerate(j) if isinstance(c, list) and c and c[0] == "property")
                        j.insert(last + 1, ["property", Str("Block"), Str(w[1]), ["at", at[0], at[1], 0],
                                            ["effects", ["font", ["size", 1.27, 1.27]], ["hide", "yes"]]])
                print(f"block {w[1]}: {' '.join(w[2:])}")
                continue
            if w[0] == "rot":
                print(_rot(top, w[1], float(w[2])))
                continue
            if w[0] == "flip":
                print(_flip(top, w[1], w[2] if len(w) > 2 else "lr"))
                continue
            if w[0] == "wire":
                print(_wire_pins(top, w[1], w[2], ids))
                continue
            if w[0] == "name":
                print(_name(top, w[1], w[2], w[3], ids, _kind(w[4:], c)))
                continue
            if w[0] == "tag":
                grids = next((int(x) for x in w[4:] if x.isdigit()), 2)
                way = next((x for x in w[4:] if x in WAYS), None)
                print(_tag(top, w[1], w[2], w[3], grids, ids, _kind([x for x in w[4:] if not x.isdigit() and x not in WAYS], c), way))
                continue
            if w[0] == "unlabel":
                # a net's labels on this sheet, gone; prune after it takes the
                # stub wire they stood on. The netlist guard refuses one that
                # joined pins, so only a label that led nowhere goes quietly
                dead = [n for n in top if isinstance(n, list) and n and n[0] in LABELS and str(n[1]) == w[1]]
                for n in dead:
                    top.remove(n)
                print(f"unlabel {w[1]}: {len(dead)} label(s) gone" if dead else f"unlabel {w[1]}: no such label on this sheet")
                continue
            if w[0] == "relabel":
                # every label named OLD on this page takes NEW where it stands: a pin moved
                # to another net with its drawing kept. Three of them swap two nets through a
                # spare name (the control board's U2 channels); sch rename is the project-wide one
                hit = [n for n in top if isinstance(n, list) and n and n[0] in LABELS and str(n[1]) == w[1]]
                for n in hit:
                    n[1] = Str(w[2])
                    # a Note says where the net goes, so it stays with the name: the label takes
                    # the note NEW had when the edit began (a swap through a spare name keeps both)
                    pr = next((q for q in sexpr.find(n, "property") if len(q) > 2 and str(q[1]) == "Note"), None)
                    if pr is not None and w[2] in notes:
                        pr[2] = Str(notes[w[2]])
                print(f"relabel {w[1]} -> {w[2]}: {len(hit)} label(s)" if hit else f"relabel {w[1]}: no such label on this sheet")
                continue
            if w[0] == "prune":
                from .kicad_remove import _prune               # wire runs with an end in the air, rails and dots touching nothing
                before_n = len(top)
                _prune(sheet, doc, top, set(), False)
                sh_ = Sheet(top)                                # and a local label on no wire and no pin (left where a part was removed);
                dead = [n for n in top if isinstance(n, list) and n and n[0] == "label"       # a hierarchical or global label is a pin of the page and stays
                        and not sh_.wires_at(tuple(sexpr.floats(n, "at", 2))) and not sh_.parts_at(tuple(sexpr.floats(n, "at", 2)))
                        and not any(_on(tuple(sexpr.floats(n, "at", 2)), *_wire_pts(w_)) for w_ in sh_.wires)]
                for n in dead:
                    top.remove(n)
                print(f"pruned: {before_n - len(top) - len(dead)} thing(s) that reached nothing, {len(dead)} label(s) on nothing")
                continue
            _, ref, dx, dy = w
            names, nrails, nw, ns, nb = _move(top, ref, float(dx) * G, -float(dy) * G, ids)
            print(f"{ref} moved {dx} {dy} with {', '.join(n for n in names if n != ref) or 'nothing'}"
                  f"{f' and {nrails} rail(s)' if nrails else ''}; {nw} wire(s) along, {ns} stretched, {nb} bend(s)")
    except SystemExit:
        # a command refused partway: `prune` writes the sheet as it goes, so what ran before the refusal
        # would stand unguarded by the netlist check (the OUT labels unlabelled, then the tag refused)
        shutil.copy(kept, sheet)
        raise
    sheet.write_text(dump(doc[0]) + "\n", encoding="utf-8")
    _parts_lock(sheet)
    rails(sheet, quiet=True)
    after, _ = _nets(sheet)
    if after != before:
        from .kicad_cli import nets_text
        what = f"the netlist of the {scope} (now {nets_text(after - before)}; was {nets_text(before - after)})"
        if not force:
            shutil.copy(kept, sheet)
            print(f"refused: the edit changes {what}; nothing was written. Move it elsewhere, or --force", file=sys.stderr)
            return 1
        print(f"forced: {what}", file=sys.stderr)
    from .kicad_cli import root_sheet
    if scope == "page" and root_sheet(sheet) != sheet:
        print("netlist compared on this page only (no kicad-cli): a net leaving through a hierarchical label is not checked", file=sys.stderr)
    w = cmds[0].split()
    print(f"next: sch look {sheet} {w[1].split('.')[0] if len(w) > 1 and w[0] != 'label' else 'sheet'}")
    print(f"undo: cp {kept} {sheet}")
    return 0


# ---------------------------------------------------------------- connector

def _strip(top, sh: Sheet, j, old: list[str]) -> list:
    """What hangs off j's pins goes; a chain into another part is cut to a
    two-grid stub carrying the old pin's net name (the chain is the old
    pin's). Labels sitting mid-wire go with their wire."""
    dead_w, dead_n = set(), set()
    cuts = []
    for k, t in enumerate(sh.tips[id(j)]):
        for n in sh.parts_at(t):
            if n is not j and _ref(n).startswith("#"):
                dead_n.add(id(n))
        frontier = [(t, None)]
        while frontier:
            p, came = frontier.pop()
            for n in top:
                if isinstance(n, list) and n and n[0] in LABELS + ("junction", "no_connect") \
                        and _same(tuple(sexpr.floats(n, "at", 2)), p):
                    dead_n.add(id(n))
            for w in sh.wires_at(p):
                if id(w) in dead_w or w is came:
                    continue
                o = sh.other(w, p)
                hits = [n for n in sh.parts_at(o) if n is not j]
                rails = [n for n in hits if _ref(n).startswith("#")]
                parts = [n for n in hits if not _ref(n).startswith("#")]
                if parts:
                    dead_w.add(id(w))
                    dx, dy = p[0] - o[0], p[1] - o[1]; m = math.hypot(dx, dy)
                    # a two-grid stub, one where two grids would land on a neighbour's wire or pin
                    for grids in (2, 1):
                        e = (o[0] + grids * G * dx / m, o[1] + grids * G * dy / m)
                        busy = any(any(_same(e, q) for q in _wire_pts(x)) or _on_segment(e, *_wire_pts(x))
                                   for x in sh.wires if x is not w) or bool(sh.parts_at(e))
                        if not busy:
                            break
                    cuts.append((o, e, old[k]))
                    continue
                dead_w.add(id(w))
                for n in rails:
                    dead_n.add(id(n))
                frontier.append((o, w))
    segs = [_wire_pts(w) for w in sh.wires if id(w) in dead_w]
    for n in top:
        if isinstance(n, list) and n and n[0] in LABELS:
            p = tuple(sexpr.floats(n, "at", 2))
            if any(_on_segment(p, s[0], s[1]) for s in segs):
                dead_n.add(id(n))
    top[:] = [n for n in top if not (isinstance(n, list) and n and ((n[0] == "wire" and id(n) in dead_w) or id(n) in dead_n))]
    return cuts


def _turn(j, want: str, libs) -> None:
    """j turned in place so its pins point `want`, pin 1 topmost (sideways)
    or leftmost (vertical)."""
    target = {"down": (0, 1), "right": (1, 0), "left": (-1, 0), "up": (0, -1)}[want]
    at = sexpr.get(j, "at")
    if len(at) < 4:
        at.append(0.0)
    best = None
    for mir in (None, "x", "y"):
        for rot in (0.0, 90.0, 180.0, 270.0):
            at[3] = rot
            m = sexpr.get(j, "mirror")
            if m is not None:
                j.remove(m)
            if mir:
                j.insert(j.index(at) + 1, ["mirror", mir])
            pins = outward(j, libs)
            if {v for _, v in pins} != {target}:
                continue
            first = pins[0][0]
            key = first[1] - min(t[1] for t, _ in pins) if target[1] == 0 else first[0] - min(t[0] for t, _ in pins)
            if best is None or key < best[0]:
                best = (key, rot, mir)
    if best is None:
        raise SystemExit(f"cannot turn {_ref(j)} to point {want}")
    _, rot, mir = best
    at[3] = rot
    m = sexpr.get(j, "mirror")
    if m is not None:
        j.remove(m)
    if mir:
        j.insert(j.index(at) + 1, ["mirror", mir])


RAILS = ("VBAT", "+12V", "+5V", "+3.3V", "+3V3", "VCC", "VDD", "VIN")


def _partition_without(sheet: Path, ref: str) -> set:
    """The nets with REF's own pins taken out: what a connector redraw must leave alone."""
    return {k for k in (frozenset(p for p in v if p[0] != ref) for v in _partition(sheet)) if len(k) > 1}


def connector(sheet: Path, ref: str, specs: list[str], orient: str | None = None, at=None,
              old: list[str] | None = None, bus: int = 10, force: bool = False) -> int:
    sheet = Path(sheet).resolve()
    doc, top = _top(sheet); libs = sexpr.get(top, "lib_symbols")
    have = {str(n[1]) for n in libs if isinstance(n, list) and n and n[0] == "symbol"}
    ids = _ids(sheet, "connector-" + ref)
    project, root = _instance_home(sheet, top)
    sh = Sheet(top); j = sh.part(ref)
    npins = len(sh.tips[id(j)])
    old = old or specs
    if len(specs) != npins or len(old) != npins:
        print(f"{ref} has {npins} pins; {len(specs)} SPEC(s) given" + (f", --from lists {len(old)}" if old is not specs else ""), file=sys.stderr)
        return 2
    for k, s in enumerate(specs):
        if s in RAILS and k not in (0, npins - 1):
            print(f"{s} on pin {k + 1}: a rail goes on an end pin (1 or {npins}), where it has clear air", file=sys.stderr)
            return 2
    # SPECs come in pin-number order; the library lists pins in its own order
    # (BZX84: 1, 3, 2), and every walk below goes in the library's
    nums = pin_numbers(j, libs)
    rank = sorted(range(npins), key=lambda i: (not nums[i].isdigit(), int(nums[i]) if nums[i].isdigit() else 0, nums[i]))
    lib_specs, lib_old = [None] * npins, [None] * npins
    for k, i in enumerate(rank):
        lib_specs[i], lib_old[i] = specs[k], old[k]
    specs, old = lib_specs, lib_old
    kept = _keep(sheet, f"connector-{ref}")
    before = _partition_without(sheet, ref)
    cuts = _strip(top, sh, j, old)
    if at:
        a = sexpr.get(j, "at"); dx, dy = at[0] - float(a[1]), at[1] - float(a[2])
        _shift(j, dx, dy)
    if orient:
        _turn(j, orient, libs)
    sh = Sheet(top)
    pins = outward(j, libs)
    new = []; ground = []
    for k, ((tip, (ox, oy)), spec) in enumerate(zip(pins, specs)):
        down = (ox, oy) == (0, 1)
        if spec == "open":
            continue
        if spec.upper() == "GND":
            if down:
                e = (tip[0], tip[1] + 2 * G); new += [_wire(ids, tip, e), ("rail", "GND", e)]
            else:
                e = (tip[0] + ox * bus * G, tip[1]); new.append(_wire(ids, tip, e)); ground.append(e)
        elif spec in RAILS:
            if down:
                sgn = -1 if tip[0] <= min(t[0] for t, _ in pins) + 0.01 else 1   # the leftmost pin bends left
                a = (tip[0], tip[1] + G); b = (tip[0] + sgn * 3 * G, a[1])
                new += [_wire(ids, tip, a), _wire(ids, a, b), ("rail", spec, b)]
            else:
                e = (tip[0] + ox * 3 * G, tip[1]); new += [_wire(ids, tip, e), ("rail", spec, e)]
        else:
            kind = "label" if spec.endswith("/") else "global_label"; name = spec.rstrip("/")
            if down:
                e = (tip[0], tip[1] + G); new += [_wire(ids, tip, e), _label(ids, name, e, 270, kind)]
            else:
                e = (tip[0] + ox * 2 * G, tip[1]); new += [_wire(ids, tip, e), _label(ids, name, e, 0 if ox > 0 else 180, kind)]
    if ground:
        x = ground[0][0]; ys = sorted(b[1] for b in ground); foot = (x, ys[-1] + 2 * G)
        new += [_wire(ids, (x, ys[0]), foot), ("rail", "GND", foot)]
        for b in ground:
            if abs(b[1] - ys[0]) > 0.01:
                new.append(["junction", ["at", round(b[0], 4), round(b[1], 4)], ["diameter", JUNCTION_DOT], ["color", 0, 0, 0, 0], ["uuid", ids()]])
    for o, stub, spec in cuts:
        kind = "label" if spec.endswith("/") else "global_label"; name = spec.rstrip("/")
        rot = 0 if stub[0] > o[0] + 0.01 else 180 if stub[0] < o[0] - 0.01 else 90 if stub[1] < o[1] else 270
        new += [_wire(ids, o, stub), _label(ids, name, stub, rot, kind)]
    last = _last(top)
    for item in new:
        if isinstance(item, tuple):
            _, net, p = item
            found = _rail_template(sheet.parent, top, net, libs, have)
            if found is None:
                print(f"no {net} rail symbol anywhere in the project to copy; draw one on any sheet first", file=sys.stderr)
                shutil.copy(kept, sheet)
                return 1
            tmpl = found[0] if isinstance(found, tuple) else found
            item = _place_rail(tmpl, p[0], p[1], 0.0, _next(_project_refs(sheet.parent), "#PWR"), ids, project, root)
        top.insert(last + 1, item); last += 1
    sheet.write_text(dump(doc[0]) + "\n", encoding="utf-8")
    _parts_lock(sheet)
    rails(sheet, quiet=True)
    after = _partition_without(sheet, ref)
    if after != before:
        changed = [sorted(f"{r}.{p}" for r, p in k) for k in after ^ before]
        if not force:
            shutil.copy(kept, sheet)
            print(f"refused: the redraw changes nets beyond {ref}'s pins ({'; '.join(', '.join(c) for c in changed[:3])}); "
                  f"nothing was written. Give it room (--at), or --force", file=sys.stderr)
            return 1
        print(f"forced: nets beyond {ref} changed ({'; '.join(', '.join(c) for c in changed[:3])})", file=sys.stderr)
    print(f"{ref}: {npins} pin(s) drawn; {len(cuts)} wire(s) into other parts cut to a label"
          + (f" ({', '.join(c[2].rstrip('/') for c in cuts)})" if cuts else ""))
    print(f"next: sch look {sheet} {ref}")
    print(f"undo: cp {kept} {sheet}")
    return 0


# ---------------------------------------------------------------- fix: rails, text

def _rail_side(ln) -> tuple[str, float] | None:
    ys = []
    for u in ln:
        if isinstance(u, list) and u and u[0] == "symbol":
            for g in u:
                if isinstance(g, list) and g and g[0] == "polyline":
                    ys += [float(xy[2]) for xy in sexpr.get(g, "pts")[1:]]
                elif isinstance(g, list) and g and g[0] == "rectangle":
                    ys += [sexpr.floats(g, "start")[1], sexpr.floats(g, "end")[1]]
    if not ys:
        return None
    return ("above" if max(ys) > 0.01 else "below"), max(abs(y) for y in ys)


def rails(sheet: Path, quiet: bool = False) -> int:
    """Every rail symbol upright (a supply's bar above its pin, a ground's
    bars below, whichever way the library drew it), its value text level on
    the far side, its lib symbol carried in from a sibling sheet when
    missing, its #PWR reference unique across the project."""
    import copy, re
    sheet = Path(sheet).resolve()
    doc, top = _top(sheet); libs = sexpr.get(top, "lib_symbols")
    have = {str(n[1]) for n in libs if isinstance(n, list) and n and n[0] == "symbol"}
    sibs = [f for f in sorted(sheet.parent.glob("*.kicad_sch")) if f.resolve() != sheet]
    used = set()
    for f in sibs:
        used |= set(re.findall(r'\(property "Reference" "(#PWR\d+)"', f.read_text(encoding="utf-8")))
    seen = set(); upright = 0; carried = []; renamed = 0
    for n in top:
        if not (isinstance(n, list) and n and n[0] == "symbol" and _ref(n).startswith("#")):
            continue
        lid = str(sexpr.get(n, "lib_id")[1])
        if lid not in have:
            for f in sibs:
                _d, st = _top(f)
                ln = next((x for x in sexpr.get(st, "lib_symbols") or [] if isinstance(x, list) and x and x[0] == "symbol" and str(x[1]) == lid), None)
                if ln is not None:
                    libs.append(copy.deepcopy(ln)); have.add(lid); carried.append(lid.split(":", 1)[-1]); break
        ln = _lib_of(n, libs)
        side = _rail_side(ln) if ln is not None else None
        val = str(_props(n)["Value"][2])
        if side:
            drawn, ext = side
            want = "below" if ("GND" in val.upper() or "GROUND" in val.upper()) else "above"
            at = sexpr.get(n, "at"); x, y, rot = sexpr.floats(n, "at", 3)
            want_rot = 0.0 if drawn == want else 180.0
            v = _props(n)["Value"]; va = sexpr.get(v, "at")
            ty = round((y - (ext + 1.27) if want == "above" else y + ext + 1.27) * 100) / 100
            if rot != want_rot or abs(float(va[1]) - x) > 0.01 or abs(float(va[2]) - ty) > 0.01:
                if len(at) > 3:
                    at[3] = want_rot
                else:
                    at.append(want_rot)
                va[1] = x; va[2] = ty
                if len(va) > 3:
                    va[3] = 0
                eff = sexpr.get(v, "effects"); jt = sexpr.get(eff, "justify") if eff else None
                if jt is not None:
                    eff.remove(jt)
                upright += 1
        r = _ref(n)
        if r in seen or r in used or r.endswith("?"):
            k = 1
            while f"#PWR{k}" in seen | used:
                k += 1
            new = f"#PWR{k}"; _props(n)["Reference"][2] = Str(new)
            for inst in sexpr.find(n, "instances"):
                for pj in sexpr.find(inst, "project"):
                    for pth in sexpr.find(pj, "path"):
                        rr = sexpr.get(pth, "reference")
                        if rr is not None:
                            rr[1] = Str(new)
            renamed += 1; r = new
        seen.add(r)
    sheet.write_text(dump(doc[0]) + "\n", encoding="utf-8")
    _parts_lock(sheet)
    if not quiet:
        print(f"{sheet.name}: {upright} rail(s) set upright, {renamed} reference(s) made unique"
              + (f", lib symbol(s) carried in: {', '.join(carried)}" if carried else ""))
    return 0


def rename(sheet: Path, pairs: list[tuple[str, str]], circuit_path: Path | None = None) -> int:
    """`sch rename SHEET OLD NEW [OLD NEW ...]`: a net's name changed
    everywhere it is written -- every label of that name on every page of
    the project and the root's sheet pins, a rail symbol's value, and the
    circuit file's net, flag and power lines -- so the diagram's words can
    be the design's (the diagram is the source of truth).
    The renames are one step: OLD names are read before any NEW is written,
    so a swap of two names is a pair of pairs. A NEW that is already a net
    other than one being renamed is refused; the pin sets of every net are
    compared before and after, and any change puts every file back."""
    import shutil
    from .kicad_in import ProjectView, read
    sheet = Path(sheet).resolve()
    root = _root_sheet(sheet)
    from .kicad_in import sheets_of
    pages = [f.resolve() for _n, f, _p in sheets_of(root)]
    files = [root] + [f for f in pages if f != root] if pages else [sheet]
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise SystemExit("a name renamed twice: give each OLD once")

    def nets_now():
        if pages:
            return {frozenset(p): n for n, p, _pw in ProjectView(root).nets() if len(p) > 1}
        _, nets, _ = read(sheet)
        return {frozenset(v): n for n, v in nets.items() if len(v) > 1}

    before = nets_now()
    have = set(before.values())
    taken = [n for o, n in pairs if n in have and n not in mapping]
    if taken:
        raise SystemExit(f"{', '.join(taken)}: already a net here; name it something else, or rename it first")
    missing = [o for o in mapping if o not in have and not any(o == n for n in have)]
    kept = {f: _keep(f, "rename") for f in files}
    counts = {o: 0 for o in mapping}
    for f in files:
        doc, top = _top(f); changed = False
        for n in top:
            if not (isinstance(n, list) and n):
                continue
            if n[0] in LABELS and str(n[1]) in mapping:
                counts[str(n[1])] += 1; n[1] = Str(mapping[str(n[1])]); changed = True
            elif n[0] == "sheet":
                for pn in sexpr.find(n, "pin"):
                    if str(pn[1]) in mapping:
                        counts[str(pn[1])] += 1; pn[1] = Str(mapping[str(pn[1])]); changed = True
            elif n[0] == "symbol" and _ref(n).startswith("#"):
                pr = _props(n)
                if "Value" in pr and str(pr["Value"][2]) in mapping:
                    old = str(pr["Value"][2]); counts[old] += 1; pr["Value"][2] = Str(mapping[old]); changed = True
        if changed:
            f.write_text(dump(doc[0]) + "\n", encoding="utf-8")
            _parts_lock(f)
    after = nets_now()
    if set(before) != set(after):
        gone = [f"{before[k]}: {', '.join(sorted(f'{r}.{q}' for r, q in k)[:5])}" for k in before if k not in after]
        new = [f"{after[k]}: {', '.join(sorted(f'{r}.{q}' for r, q in k)[:5])}" for k in after if k not in before]
        for f, k in kept.items():
            shutil.copy(k, f)
        print("refused: the rename changed which pins share a net; every sheet put back\n  was: " + "\n  was: ".join(gone)
              + "\n  now: " + "\n  now: ".join(new), file=sys.stderr)
        return 1
    if circuit_path is not None and Path(circuit_path).exists():
        rename_circuit(Path(circuit_path), mapping)
    elif circuit_path is not None:
        print(f"{circuit_path}: no circuit file there; the sheets are renamed, the circuit file is not", file=sys.stderr)
    for o, n in pairs:
        print(f"{o} -> {n}: {counts[o]} label(s), pin(s) and rail(s)" + (" -- nothing wore that name" if counts[o] == 0 else ""))
    print("undo: " + "; ".join(f"cp {k} {f}" for f, k in kept.items() if k.exists()))
    return 0


def rename_circuit(circuit_path: Path, mapping: dict) -> int:
    """The circuit file's net, flag, power and reference lines, OLD -> NEW,
    all at once. Returns how many lines changed."""
    import re
    text = circuit_path.read_text(encoding="utf-8")
    out, n = [], 0
    for line in text.splitlines(keepends=True):
        m = re.match(r"^(net|flag|reference)\s+(\S+)(.*)$", line, re.S)
        if m and m.group(2) in mapping:
            line = f"{m.group(1)} {mapping[m.group(2)]}{m.group(3)}"; n += 1
        elif line.startswith("power ") and any(t in mapping for t in line.split()):
            body, _, comment = line.partition("#")           # every rail on the line, the comment kept
            line = " ".join(mapping.get(t, t) for t in body.split()) + (" #" + comment if comment else "\n"); n += 1
        out.append(line)
    circuit_path.write_text("".join(out), encoding="utf-8")
    return n


def no_connects(sheet: Path, circuit_path: Path | None) -> int:
    """The writer's rule on a raw sheet: a pin the circuit puts on no net
    wears KiCad's no-connect mark, so ERC's 'pin not connected' is left for
    a pin that should have been. Without a circuit file the sheet's own
    read says which pins are on a net. A pin with a wire on it, or a mark
    already, is left alone."""
    from .kicad_in import read
    sheet = Path(sheet).resolve()
    doc, top = _top(sheet); libs = sexpr.get(top, "lib_symbols")
    sh = Sheet(top); ids = _ids(sheet, "nc")
    if circuit_path is not None and Path(circuit_path).exists():
        from . import circuit as cf
        said = cf.parse(Path(circuit_path))
        on_net = {tuple(tok.rsplit(".", 1)) for _name, pins in said.nets for tok in pins}
    else:
        _, nets, _ = read(sheet)
        on_net = {(r, p) for pins in nets.values() if len(pins) > 1 for r, p in pins}
    marks = [tuple(sexpr.floats(n, "at", 2)) for n in top if isinstance(n, list) and n and n[0] == "no_connect"]
    added = []
    for n in sh.syms:
        ref = _ref(n)
        if ref.startswith("#"):
            continue
        for num, tip in zip(pin_numbers(n, libs), sh.tips[id(n)]):
            if (ref, num) in on_net or sh.wires_at(tip) or any(_same(tip, m) for m in marks):
                continue
            if any(q is not n for q in sh.parts_at(tip)):
                continue                                   # a pin sitting on another pin: wired, no wire
            top.insert(_last(top) + 1, ["no_connect", ["at", round(tip[0], 4), round(tip[1], 4)], ["uuid", ids()]])
            marks.append(tip); added.append(f"{ref}.{num}")
    if added:
        sheet.write_text(dump(doc[0]) + "\n", encoding="utf-8")
        _parts_lock(sheet)
    print(f"{sheet.name}: no-connect on {', '.join(added) if added else 'nothing; every pin is on a net or marked'}")
    return 0


def texts(sheet: Path, refs: list[str]) -> int:
    """REF's reference and value beside its body, level and centred: to the
    right of a small part (the left when a pin leaves rightward), above and
    below a wide or tall one. Centred because KiCad reads a field's
    justification in the symbol's own frame; the stored angle compensates a
    turned symbol."""
    sheet = Path(sheet).resolve()
    doc, top = _top(sheet); libs = sexpr.get(top, "lib_symbols")
    sh = Sheet(top)

    def put(prop, x, y, side, sym):
        text = str(prop[2]); half = 0.6 * 1.27 * len(text)
        at = sexpr.get(prop, "at"); at[1] = round(x + side * half, 4); at[2] = round(y, 4)
        rot = sexpr.floats(sym, "at", 3)[2]
        ang = 90 if rot in (90.0, 270.0) else 0
        if len(at) > 3:
            at[3] = ang
        else:
            at.append(ang)
        eff = sexpr.get(prop, "effects"); jt = sexpr.get(eff, "justify")
        if jt is not None:
            eff.remove(jt)
        for holder in (prop, eff):                       # seated is shown: an import hides Value behind its own copy
            h = sexpr.get(holder, "hide") if holder is not None else None
            if h is not None:
                holder.remove(h)

    from .model import RATING_FIELDS
    ratings = {name for _k, name in RATING_FIELDS}

    def shown(pr) -> list:
        """The visible fields after Reference and Value: the ratings sch shows, in
        their order. Anything else visible (an import's own value field) is hidden."""
        out = []
        for name, prop in pr.items():
            if name in ("Reference", "Value"):
                continue
            eff = sexpr.get(prop, "effects")
            hidden = (eff is not None and sexpr.get(eff, "hide") is not None) or sexpr.get(prop, "hide") is not None
            if hidden:
                continue
            if name in ratings:
                out.append(prop)
            else:
                prop.append(["hide", "yes"])
        return out

    for ref in refs:
        n = sh.part(ref)
        x0, y0, x1, y1 = bbox(n, libs); pr = _props(n)
        extra = shown(pr)
        if x1 - x0 > 10 or y1 - y0 > 10:
            put(pr["Reference"], x0, y0 - 1.27, 1, n); put(pr["Value"], x0, y1 + 1.27, 1, n)
            for k, prop in enumerate(extra):
                put(prop, x0, y1 + 1.27 * (2 + k), 1, n)
        else:
            cy = (y0 + y1) / 2
            right_busy = any(t[0] > x1 + 0.01 and abs(t[1] - cy) < (y1 - y0) for t in sh.tips[id(n)])
            side = -1 if right_busy else 1
            x = x0 - 0.635 if right_busy else x1 + 0.635
            top_y = cy - 1.27 * (1 + len(extra)) / 2 * 1.0 - 0.635 * len(extra)
            put(pr["Reference"], x, cy - 1.27, side, n); put(pr["Value"], x, cy + 1.27, side, n)
            for k, prop in enumerate(extra):
                put(prop, x, cy + 1.27 * (2 + k) + 0.635, side, n)
    sheet.write_text(dump(doc[0]) + "\n", encoding="utf-8")
    _parts_lock(sheet)
    print(f"{sheet.name}: text seated on {', '.join(refs)}")
    return 0


# ---------------------------------------------------------------- look, review

def _kicad_cli() -> str | None:
    from . import kicad_cli
    return kicad_cli.available()          # a look is asked for by a person; the suite's SCH_NO_KICAD_CLI is for builds


def _root_sheet(sheet: Path) -> Path:
    """The project's root sheet: the one beside a .kicad_pro, else the sheet."""
    from .kicad_cli import root_sheet
    return root_sheet(sheet)


def _sheet_svg(sheet: Path) -> Path:
    """kicad-cli's SVG of the sheet, refreshed when any sheet of the
    project is newer than it. Sub-sheets are named by their sheet name
    in the root, so the file is found by its own name's stem when the
    root is the sheet, else by looking for the sheet's file name."""
    cli = _kicad_cli()
    if cli is None:
        raise SystemExit("kicad-cli not found (env KICAD_CLI, or on PATH)")
    out = _home(sheet) / "build" / "render"; out.mkdir(parents=True, exist_ok=True)
    root = _root_sheet(sheet)
    newest = max(f.stat().st_mtime for f in sheet.parent.glob("*.kicad_sch"))
    svgs = list(out.glob("*.svg"))
    if not svgs or max(f.stat().st_mtime for f in svgs) < newest:
        subprocess.run([cli, "sch", "export", "svg", "--no-background-color", "-o", str(out), str(root)],
                       capture_output=True, check=True)
    if root == sheet:
        cand = out / f"{root.stem}.svg"
        if cand.exists():
            return cand
    cand = out / f"{root.stem}-{sheet.stem}.svg"       # a sheet named like its file
    if cand.exists():
        return cand
    # a sub-sheet's SVG carries the sheet name the root gives it; match by the sheet file's name inside the root
    text = root.read_text(encoding="utf-8")
    import re
    for m in re.finditer(r'\(property "Sheetname" "([^"]+)"[\s\S]*?\(property "Sheetfile" "([^"]+)"', text):
        if Path(m.group(2)).name == sheet.name:
            cand = out / f"{root.stem}-{m.group(1)}.svg"
            if cand.exists():
                return cand
    raise SystemExit(f"no SVG for {sheet.name} under {out}")


def _sheet_size(sheet: Path) -> tuple[float, float]:
    text = sheet.read_text(encoding="utf-8")
    import re
    m = re.search(r'\(paper "([^"]+)"', text)
    size = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A": (279.4, 215.9), "B": (431.8, 279.4),
            "USLetter": (279.4, 215.9), "USLegal": (355.6, 215.9)}.get(m.group(1) if m else "A4", (297.0, 210.0))
    return size


def look(sheet: Path, what: str, px: float = 10.0, out: Path | None = None) -> Path:
    """One PNG of a window: REF (the part's body with two grids around it)
    or X,Y,W,H in mm."""
    sheet = Path(sheet).resolve()
    conv = shutil.which("rsvg-convert")
    if conv is None:
        raise SystemExit("rsvg-convert is not installed; no PNG")
    doc, top = _top(sheet); libs = sexpr.get(top, "lib_symbols")
    sh = Sheet(top)
    if what == "sheet":                                   # the whole page: what an import's drafter pass looks at
        x, y = 0.0, 0.0; w, h = _sheet_size(sheet)
    elif "," in what:
        x, y, w, h = (float(v) for v in what.split(","))
    else:
        n = sh.part(what)
        x0, y0, x1, y1 = bbox(n, libs)
        for t in sh.tips[id(n)]:
            x0, y0, x1, y1 = min(x0, t[0]), min(y0, t[1]), max(x1, t[0]), max(y1, t[1])
        x, y, w, h = x0 - 8 * G, y0 - 8 * G, (x1 - x0) + 16 * G, (y1 - y0) + 16 * G
    svg = _sheet_svg(sheet)
    # the window is the SVG's viewBox: kicad-cli's viewBox is in mm, so the crop is a header edit
    import re
    text = svg.read_text(encoding="utf-8")
    header = re.compile(r'width="[^"]*"\s+height="[^"]*"\s+viewBox="[^"]*"')
    if not header.search(text):
        raise SystemExit(f"{svg.name}: no width/height/viewBox header to crop by")
    win = header.sub(f'width="{w * px:.0f}" height="{h * px:.0f}" viewBox="{x:.4f} {y:.4f} {w:.4f} {h:.4f}"', text, count=1)
    out = Path(out) if out else _home(sheet) / "build" / "render" / f"{sheet.stem}-{what.replace(',', '_')}.png"
    tmp = out.with_suffix(".window.svg")
    tmp.write_text(win, encoding="utf-8")
    subprocess.run([conv, "--background-color", "white", str(tmp), "-o", str(out)], check=True)   # a phone in dark mode shows a transparent PNG as nothing
    tmp.unlink()
    return out


def review(sheet: Path, windows: list[str], from_file: str | None = None, drafter: bool = False) -> int:
    """`tile NAME HASH` per window with its round and PNG; --from files
    the drafter's report into build/sch/review.txt by hash, `looked by`
    stamped when --drafter says the drafter is filing it. A `move first:
    nothing` without --drafter is refused: the builder does not close
    its own window (the gate a pulled page answers to)."""
    sheet = Path(sheet).resolve()
    work = _home(sheet) / "build" / "sch"; work.mkdir(parents=True, exist_ok=True)
    from .project import keep_scratch_out
    keep_scratch_out(work.parent)
    rounds_f = work / "windows.json"
    rounds = json.loads(rounds_f.read_text()) if rounds_f.exists() else {}
    if from_file:
        text = sys.stdin.read() if from_file == "-" else Path(from_file).read_text()
        entries = [e for e in text.split("\ntile ") if e.strip()]
        filed = 0
        with (work / "review.txt").open("a") as fh:
            for e in entries:
                e = e if e.startswith("tile ") else "tile " + e
                name, h = e.split()[1:3]
                cur = rounds.get(name, {}).get("hash")
                if cur != h:
                    print(f"{name}: report is for {h}, the window is {cur} now; refused", file=sys.stderr)
                    continue
                from .review import CLOSED
                mv = re.search(r"^\s+move first:\s*(.*)$", e, re.M)
                if mv and CLOSED.match(mv.group(1).strip()) and not drafter:
                    print(f"{name}: a closed `move first` is a look's to file; refused", file=sys.stderr)
                    continue
                body = e.rstrip()
                if drafter and not re.search(r"^\s+looked by:", body, re.M):
                    body += f"\n  looked by: the drafter's look, round {rounds.get(name, {}).get('round', 1)}"
                fh.write(body + "\n\n"); filed += 1
        print(f"{filed} of {len(entries)} answer(s) filed in {work / 'review.txt'}")
        return 0 if filed == len(entries) else 1
    for w in windows:
        name, _, spec = w.partition("=")
        spec = spec or name
        png = look(sheet, spec, out=_home(sheet) / "build" / "render" / f"win-{name}.png")
        h = hashlib.sha1(png.read_bytes()).hexdigest()[:10]
        r = rounds.get(name, {})
        rnd = r.get("round", 0) + (1 if r.get("hash") != h else 0)
        rounds[name] = {"hash": h, "round": max(rnd, 1), "sheet": sheet.name, "what": spec, "at": time.time()}
        print(f"tile {name} {h}\n  round {rounds[name]['round']}\n  {png}")
    rounds_f.write_text(json.dumps(rounds, indent=1))
    return 0


def _parts_lock(sheet) -> None:
    """kicad/parts.lock beside a design's sheet: the parts repo commit, a record."""
    from .parts_repo import stamp
    stamp(sheet.parent)
