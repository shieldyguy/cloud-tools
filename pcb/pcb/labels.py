# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Reference labels placed beside their parts. Every label is
40 x 40 mil (1.016 mm) in Helvetica, or it is reported unplaced: no shrink.

The board's geometry comes from KiCad's own Python (pcbnew), so a pad's mask
opening, a via's tenting and a label's ink are KiCad's, not estimates. The
font has no pcbnew binding, so the face is written into the file and each
label's ink is measured from a scratch board KiCad loads; a face KiCad cannot
find refuses the step.

A label's spot is free when its ink stays CLEAR off every hard obstacle on
its side: pads with their mask openings, mask openings drawn as graphics,
every silk line and text (its own part's outline too; text TEXT_CLEAR off,
so two labels never read as one word), holes, and EDGE in from the outline.
Not vias and not courtyards.
It belongs to
its part when its near edge is GAP0 to GAPMAX off the part's courtyard and
no other part's courtyard is as near. Spots, best first: centred above,
below, left, right; then those slid SLIDE at a time toward the corners;
then the four diagonals. Upright first; turned 90 beside a part, and
anywhere for a part taller than wide; turned 90 above or below a wide part
last of all, before the label gives up. Among spots: the earlier spot, then a
larger association margin (counted in MARGIN_STEP steps up to MARGIN_CAP), then the side a
same-footprint neighbour in line already took, then upright, then the
smaller gap. The most constrained label goes first; a label whose every
spot is taken by an earlier one moves that one to its next-best spot, once.
"""
from __future__ import annotations

import json
import math
import subprocess
import tempfile
import uuid
from pathlib import Path

from lcsc2kicad import sx
from lcsc2kicad.sx import Str, dump

def _fp_at(fp):
    """A footprint's (x, y, rot) in either file form (kicad.fp_at): 10.0's
    (at ...) or 10.99's (transform ...). Imported late: kicad imports this module."""
    from .kicad import fp_at
    return fp_at(fp)


FACE = "Helvetica"
SIZE = 1.016            # 40 mil, height and width
THICK = 0.15
CLEAR = 0.1             # ink to any hard obstacle
TEXT_CLEAR = 0.4        # ink to other text: two labels 0.1 apart read as one word (Q1C1)
TEXTY = ("label", "text", "pin", "name")
EDGE = 0.5              # ink to the board edge
GAP0, GAPMAX, GAPSTEP = 0.2, 1.5, 0.1
SLIDE = 0.254
MARGIN_STEP = 0.25
MARGIN_CAP = 1.0        # past 1 mm nearer its own part than any other, a label is unambiguous; more buys nothing
ACROSS = 0.5            # a label with another part across it, on its far side, is its own part's only this much nearer:
                        # RV2's name 0.28 mm nearer RV2 than RV3, in the 1.7 mm gap between the pots, read as RV3's (svf)
MTAG = "6c61626c"       # "labl": the uuid prefix of an unplaced label's User.Comments marker
NAME_TAG = "6e616d65"   # silk.TAG, the board name: re-placed after the labels
PIN_TAG = "70696e73"    # silk.PTAG

STANDARD = ("above", "below", "left", "right")
LAST = 20000            # a turned label above or below a wide part ranks after every other spot (svf run 5, row 30: R11)


# ---------------------------------------------------------------- KiCad's side

def _mask_setup(board: Path) -> tuple[float, str, str]:
    """The board's pad-to-mask clearance (mm) and via tenting front, back (yes/no) from its setup."""
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    setup = sx.get(doc, "setup")
    clr = sx.get(setup, "pad_to_mask_clearance") if setup is not None else None
    tent = sx.get(setup, "tenting") if setup is not None else None
    front = sx.get(tent, "front") if tent is not None else None
    back = sx.get(tent, "back") if tent is not None else None
    return (float(clr[1]) if clr is not None and len(clr) > 1 else 0.0,
            str(front[1]) if front is not None and len(front) > 1 else "yes",
            str(back[1]) if back is not None and len(back) > 1 else "yes")


def kicad_dump(board: Path, texts: set[tuple[str, str]], face: str = FACE, size: float = SIZE, thick: float = THICK) -> dict:
    """The board's geometry as KiCad holds it, and each label text's ink box
    at 0 and 90 degrees relative to its anchor (kicad_py/silkdump.py on the
    pinned KiCad 11's API). SystemExit when kipy is missing or the face is
    not on this machine."""
    from . import kicad
    if kicad.kipy_python() is None:
        raise SystemExit("silk refused: labels are measured by KiCad's own geometry, and " + kicad.NO_KIPY)
    clr, front, back = _mask_setup(board)
    with tempfile.TemporaryDirectory() as td:
        want = Path(td) / "texts.json"
        want.write_text(json.dumps(sorted(texts | {("X", "F")})), encoding="utf-8")
        r = kicad.kipy_run("silkdump.py", board, want, face, size, thick, clr, front, back)
    said = (r.stdout or "") + (r.stderr or "")
    line = next((l for l in r.stdout.splitlines() if l.startswith("JSON:")), None)
    if line is None:
        raise SystemExit("silk: KiCad failed reading the board:\n  " + "\n  ".join(said.strip().splitlines()[-8:]))
    geo = json.loads(line[5:])
    if geo.pop("face_missing", False):
        raise SystemExit(f"silk refused: KiCad cannot find the face {face!r} on this machine and would draw another; "
                         f"install it, or name a face KiCad has with --font")
    return geo


# ---------------------------------------------------------------- geometry (pcb frame, Y up)

def _hit_box(a, b, g: float = 0.0) -> bool:
    return a[0] < b[2] + g and b[0] < a[2] + g and a[1] < b[3] + g and b[1] < a[3] + g


def _inside(x: float, y: float, poly) -> bool:
    c = False
    n = len(poly)
    for i in range(n):
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            c = not c
    return c


def _seg_hits_rect(ax, ay, bx, by, r) -> bool:
    """Liang-Barsky: does the segment cross the rectangle."""
    t0, t1 = 0.0, 1.0
    dx, dy = bx - ax, by - ay
    for p, q in ((-dx, ax - r[0]), (dx, r[2] - ax), (-dy, ay - r[1]), (dy, r[3] - ay)):
        if p == 0:
            if q < 0:
                return False
        else:
            t = q / p
            if p < 0:
                if t > t1:
                    return False
                t0 = max(t0, t)
            else:
                if t < t0:
                    return False
                t1 = min(t1, t)
    return t0 <= t1


def _rect_hits_poly(r, poly) -> bool:
    if not poly:
        return False
    if any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for x, y in poly):
        return True
    n = len(poly)
    if any(_seg_hits_rect(*poly[i], *poly[(i + 1) % n], r) for i in range(n)):
        return True
    return n >= 3 and _inside((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, poly)


def _seg_seg(p1, p2, q1, q2) -> float:
    def pt_seg(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = dx * dx + dy * dy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
        return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)
    return min(pt_seg(p1, q1, q2), pt_seg(p2, q1, q2), pt_seg(q1, p1, p2), pt_seg(q2, p1, p2))


def _rect_poly_dist(r, poly) -> float:
    if _rect_hits_poly(r, poly):
        return 0.0
    edges = [((r[0], r[1]), (r[2], r[1])), ((r[2], r[1]), (r[2], r[3])), ((r[2], r[3]), (r[0], r[3])), ((r[0], r[3]), (r[0], r[1]))]
    n = len(poly)
    return min(_seg_seg(a, b, poly[i], poly[(i + 1) % n]) for a, b in edges for i in range(n)) if n else math.inf


def _grow(r, g: float):
    return (r[0] - g, r[1] - g, r[2] + g, r[3] + g)


def _poly_box(polys):
    xs = [x for p in polys for x, _ in p]
    ys = [y for p in polys for _, y in p]
    return (min(xs), min(ys), max(xs), max(ys))


# ---------------------------------------------------------------- the placer

class Part:
    def __init__(self, d: dict):
        self.ref, self.fpid, self.side, self.rot = d["ref"], d["fpid"], d["side"], d["rot"]
        self.x, self.y = d["x"], d["y"]
        self.guessed = not d["crt"]
        self.crt = d["crt"] or [[(d["bbox"][0], d["bbox"][1]), (d["bbox"][2], d["bbox"][1]),
                                 (d["bbox"][2], d["bbox"][3]), (d["bbox"][0], d["bbox"][3])]]
        self.box = _poly_box(self.crt)
        self.label = d["label"]
        self.pads = d["pads"]
        self.body = d.get("body")

    def dist(self, r) -> float:
        return min(_rect_poly_dist(r, p) for p in self.crt)


def _spots(p: Part, w: float, h: float):
    """(rank, side, f(gap) -> ink rect) for each spot round the courtyard box."""
    x0, y0, x1, y1 = p.box
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    out = [(0, "above", lambda g, s=0.0: (mx + s - w / 2, y1 + g, mx + s + w / 2, y1 + g + h)),
           (1, "below", lambda g, s=0.0: (mx + s - w / 2, y0 - g - h, mx + s + w / 2, y0 - g)),
           (2, "left", lambda g, s=0.0: (x0 - g - w, my + s - h / 2, x0 - g, my + s + h / 2)),
           (3, "right", lambda g, s=0.0: (x1 + g, my + s - h / 2, x1 + g + w, my + s + h / 2))]
    slides = []
    for i, (_r, side, f) in enumerate(out):
        half = (x1 - x0) / 2 if side in ("above", "below") else (y1 - y0) / 2
        for k in range(1, int(half / SLIDE + 1e-9) + 1):
            for d, sgn in enumerate((-1, 1)):
                slides.append((4 + (k - 1) * 8 + i * 2 + d, side, (lambda g, f=f, s=sgn * k * SLIDE: f(g, s))))
    corners = [(10000, "above-left", lambda g: (x0 - g - w, y1 + g, x0 - g, y1 + g + h)),
               (10001, "above-right", lambda g: (x1 + g, y1 + g, x1 + g + w, y1 + g + h)),
               (10002, "below-left", lambda g: (x0 - g - w, y0 - g - h, x0 - g, y0 - g)),
               (10003, "below-right", lambda g: (x1 + g, y0 - g - h, x1 + g + w, y0 - g))]
    return [(r, s, f) for r, s, f in out] + slides + corners


def _gaps(gapmax: float = GAPMAX, gap0: float = GAP0):
    n = int(round((gapmax - gap0) / GAPSTEP))
    return [round(gap0 + i * GAPSTEP, 4) for i in range(n + 1)]


def _describe(o) -> str:
    kind, owner, _bx, _ps, text = o
    if kind == "pad":
        return f"pad {owner}"
    if kind in ("silk", "label"):
        return f"{kind} {owner}" if owner else "silk graphic"
    if kind == "text":
        return f"silk {owner}" if owner else f"text {text!r}"
    if kind == "pin":
        return f"pin name {text!r}"
    if kind == "courtyard":
        return f"courtyard {owner}"
    if kind == "body":
        return f"body {owner}"
    if kind == "mask":
        return f"mask opening {owner}".strip()
    return f"{kind} {owner}".strip()


class Placer:
    def __init__(self, geo: dict, refs: list[str] | None, skip: set | None = None, gapmax: float = GAPMAX,
                 rows: bool = False):
        self.gapmax = gapmax
        # rows: in a row of the same footprint, a label in the gap beside its part is its own when its
        # row-mates' labels take the same side (client 9000UB2: 0805s at 2.54 mm, no other room)
        self.rows = rows
        self.parts = {p["ref"]: Part(p) for p in geo["parts"]}
        self.measure = geo["measure"]
        self.outer = geo["outline"]["outer"]
        self.holes = geo["outline"]["holes"]
        if not self.outer:
            raise SystemExit("silk: the board has no closed outline (Edge.Cuts); labels are held 0.5 mm in from it")
        self.edges = [(p[i], p[(i + 1) % len(p)]) for p in self.outer + self.holes for i in range(len(p))]
        # a label is any Reference on silk; place() has made every one visible (a label is never hidden)
        want = [r for r, p in self.parts.items() if p.label["side"] is not None] if refs is None else list(dict.fromkeys(refs))
        want = [r for r in want if r not in (skip or ())]       # mounting holes: their labels stay hidden
        if missing := [r for r in want if r not in self.parts]:
            raise SystemExit(f"silk: no part {', '.join(missing)} on this board")
        self.offsilk = [r for r in want if self.parts[r].label["side"] is None] if refs is not None else []
        self.todo = [r for r in want if self.parts[r].label["side"] is not None]
        moving = set(self.todo)
        self.obs = {}
        for s in ("F", "B"):
            lst = []
            for o in geo["obs"][s]:
                kind, owner, bx = o[0], o[1], o[2]
                if bx is None or kind == "name" or (kind == "label" and owner in moving):
                    continue
                lst.append((kind, owner, tuple(bx), o[3], o[4]))
            for p in self.parts.values():
                if p.side == s:
                    lst.append(("courtyard", p.ref, p.box, p.crt, ""))
                    # a part's drawn body, its own included: RV2's courtyard is smaller than its
                    # pot body, and its label landed on the body (svf)
                    if p.body:
                        lst.append(("body", p.ref, tuple(p.body), [], ""))
            self.obs[s] = lst

    def ink(self, ref: str, ang: int):
        p = self.parts[ref]
        k = f"{p.label['text']}|{p.label['side']}|{ang}"
        return self.measure[k]

    def _edge_ok(self, r) -> bool:
        g = _grow(r, EDGE)
        if any(_seg_hits_rect(*a, *b, g) for a, b in self.edges):
            return False
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        return any(_inside(cx, cy, p) for p in self.outer) and not any(_inside(cx, cy, p) for p in self.holes)

    def _blockers(self, r, near, p: Part, first: bool = True):
        """What r touches: the edge, then each hard obstacle; stops at the first when `first`."""
        out = []
        if not self._edge_ok(r):
            out.append("edge")
            if first:
                return out
        g0, gt = _grow(r, CLEAR), _grow(r, TEXT_CLEAR)
        for o in near:
            kind, owner = o[0], o[1]
            if kind in ("courtyard", "via"):      # neither blocks a label; courtyards still rank association
                continue
            g = gt if kind in TEXTY else g0
            if not _hit_box(g, o[2]):
                continue
            if o[3] and not any(_rect_hits_poly(g, q) for q in o[3]):
                continue
            out.append(_describe(o))
            if first:
                return out
        return out

    def _assoc(self, r, p: Part, others):
        """(margin, nearest other part): the label's distance to the nearest other courtyard less its own."""
        own = p.dist(r)
        best, who = math.inf, None
        for q in others:
            if q.box[0] - r[2] > best or r[0] - q.box[2] > best or q.box[1] - r[3] > best or r[1] - q.box[3] > best:
                continue
            d = q.dist(r)
            if d < best:
                best, who = d, q.ref
        return min(best, 10.0) - own, who        # 10 mm off every other part is as alone as a label gets

    def _across(self, r, p: Part, others) -> str | None:
        """The part within ACROSS of being as near label r as p is, standing on r's far side from p:
        the label sits between the two and reads as either's. None when there is none."""
        own, (x0, y0, x1, y1), t = p.dist(r), p.box, 0.05
        for q in others:
            b = q.box
            if not ((b[2] <= r[0] + t and x0 >= r[2] - t) or (b[0] >= r[2] - t and x1 <= r[0] + t)
                    or (b[3] <= r[1] + t and y0 >= r[3] - t) or (b[1] >= r[3] - t and y1 <= r[1] + t)):
                continue
            if b[0] - r[2] > own + ACROSS or r[0] - b[2] > own + ACROSS or b[1] - r[3] > own + ACROSS or r[1] - b[3] > own + ACROSS:
                continue
            if q.dist(r) - own < ACROSS:
                return q.ref
        return None

    def candidates(self, ref: str):
        """Every spot, orientation and gap free of the fixed obstacles and
        nearer its own part than any other, grouped by (spot, orientation)."""
        p = self.parts[ref]
        s = p.label["side"]
        tall = (p.box[3] - p.box[1]) > (p.box[2] - p.box[0])
        dims = [self.ink(ref, a) for a in (0, 90)]
        reach = self.gapmax + max(max(d[2] - d[0], d[3] - d[1]) for d in dims) + CLEAR + 1.0
        win = _grow(p.box, reach)
        near = [o for o in self.obs[s] if _hit_box(win, o[2])]
        others = [q for q in self.parts.values() if q.side == s and q.ref != ref and _hit_box(_grow(win, 3.0), q.box)]
        rivals = others
        if self.rows:
            mates = set(self._neighbours(ref))
            rivals = [q for q in others if q.ref not in mates]
        groups = []
        for ang in (0, 90):
            ink = dims[0] if ang == 0 else dims[1]
            w, h = ink[2] - ink[0], ink[3] - ink[1]
            for rank, side, f in _spots(p, w, h):
                if ang == 90 and not (tall or side in ("left", "right")):
                    rank += LAST
                opts = []
                # a row's gap is narrower than two courtyard margins: there the label is held off silk and pads
                # (CLEAR), not off the courtyards
                for g in _gaps(self.gapmax, 0.0 if self.rows else GAP0):
                    r = f(g)
                    if self._blockers(r, near, p):
                        continue
                    margin, who = self._assoc(r, p, rivals)
                    if margin <= 0 or (margin < ACROSS and self._across(r, p, rivals)):
                        continue
                    if self.rows and rivals is not others:
                        own_m, _w = self._assoc(r, p, others)
                        if own_m <= 0 and side not in ("left", "right", "above", "below"):
                            continue        # a corner between two row-mates reads as neither's
                    opts.append({"rank": rank, "side": side, "ang": ang, "gap": g, "rect": r, "margin": margin})
                if opts:
                    groups.append(opts)
        return groups, near, others

    def why_not(self, ref: str, near, others, placed: dict) -> str:
        """One reason per standard spot, upright at the nearest gap."""
        p = self.parts[ref]
        ink = self.ink(ref, 0)
        w, h = ink[2] - ink[0], ink[3] - ink[1]
        out = []
        for rank, side, f in _spots(p, w, h)[:4]:
            r = f(GAP0)
            b = self._blockers(r, near, p)
            if not b:
                hit = [q for q, c in placed.items() if _hit_box(_grow(r, TEXT_CLEAR), c["rect"])]
                if hit:
                    b = [f"label {hit[0]}"]
                else:
                    margin, who = self._assoc(r, p, others)
                    across = self._across(r, p, others) if 0 < margin < ACROSS else None
                    b = [f"nearer {who}"] if margin <= 0 else [f"between it and {across}"] if across else ["taken at every gap"]
            out.append(f"{side} {b[0]}")
        return ", ".join(out)

    def _neighbours(self, ref: str) -> list[str]:
        p = self.parts[ref]
        span = 2.5 * max(p.box[2] - p.box[0], p.box[3] - p.box[1])
        out = []
        for q in self.parts.values():
            if q.ref == ref or q.fpid != p.fpid or q.side != p.side or round(q.rot - p.rot) % 180:
                continue
            dx, dy = abs(q.x - p.x), abs(q.y - p.y)
            if (dx < 0.3 or dy < 0.3) and math.hypot(dx, dy) <= span:
                out.append(q.ref)
        return out

    def solve(self):
        cands, ctx = {}, {}
        for ref in self.todo:
            cands[ref], near, others = self.candidates(ref)
            ctx[ref] = (near, others)
        neigh = {r: self._neighbours(r) for r in self.todo}
        placed: dict[str, dict] = {}

        def free(c, skip=()):
            g = _grow(c["rect"], TEXT_CLEAR)
            return [q for q, pc in placed.items() if q not in skip and _hit_box(g, pc["rect"])]

        def key(ref, c):
            align = sum(1 for n in neigh[ref] if n in placed and (placed[n]["side"], placed[n]["ang"]) == (c["side"], c["ang"]))
            return (c["rank"], -math.floor(min(c["margin"], MARGIN_CAP) / MARGIN_STEP), -align, c["ang"], c["gap"])

        def best(ref, skip=(), extra=None):
            pick = []
            for opts in cands[ref]:
                for c in opts:                       # the smallest gap no placed label takes
                    if not free(c, skip) and not (extra and _hit_box(_grow(c["rect"], TEXT_CLEAR), extra)):
                        pick.append(c)
                        break
            return min(pick, key=lambda c: key(ref, c)) if pick else None

        order = sorted(self.todo, key=lambda r: (len(cands[r]), r))
        unplaced, moved = [], []
        for ref in order:
            c = best(ref)
            if c is None:
                for opts in sorted(cands[ref], key=lambda o: key(ref, o[0])):
                    for c2 in opts:
                        hit = free(c2)
                        if len(hit) != 1:
                            continue
                        alt = best(hit[0], skip=(hit[0],), extra=c2["rect"])
                        if alt is not None:
                            placed[hit[0]] = alt
                            moved.append(hit[0])
                            c = c2
                            break
                    if c is not None:
                        break
            if c is None:
                unplaced.append(ref)
                continue
            placed[ref] = c
        reasons = {r: self.why_not(r, *ctx[r], placed) for r in unplaced}
        return placed, reasons, moved, {r: len(cands[r]) for r in self.todo}


# ---------------------------------------------------------------- the file

def _ref_prop(fp):
    return next((p for p in fp if isinstance(p, list) and p and p[0] == "property" and str(p[1]) == "Reference"), None)


def mounting_hole(fp) -> bool:
    """A mounting hole: KiCad's MountingHole library, or a footprint whose every
    pad is an unplated hole. Its label stays hidden.
    Board-only alone is not the test: some other
    board-only footprint may want its name."""
    if str(fp[1]).startswith("MountingHole:"):
        return True
    pads = [p for p in fp if isinstance(p, list) and p and p[0] == "pad"]
    return bool(pads) and all(len(p) > 2 and str(p[2]) == "np_thru_hole" for p in pads)


def _hide(node) -> bool:
    """A hide flag onto a text node's effects; True when it was showing."""
    eff = sx.get(node, "effects")
    if eff is None:
        return False
    if any(isinstance(e, list) and e and e[0] == "hide" and str(e[1] if len(e) > 1 else "yes") != "no" for e in eff[1:]) \
            or any(isinstance(e, list) and e and e[0] == "hide" and str(e[1] if len(e) > 1 else "yes") != "no" for e in node[1:]):
        return False
    eff[:] = [e for e in eff if not (isinstance(e, list) and e and e[0] == "hide")] + [["hide", "yes"]]
    return True


def _strip_cache(node) -> None:
    node[:] = [e for e in node if not (isinstance(e, list) and e and e[0] == "render_cache")]


def set_face(node, face: str, size: float | None = None, thick: float | None = None) -> None:
    """A text node's font set to the face (and size), its stale outline cache dropped for KiCad to redraw."""
    eff = sx.get(node, "effects")
    if eff is None:
        eff = ["effects"]
        node.append(eff)
    font = sx.get(eff, "font")
    if font is None:
        font = ["font"]
        eff.insert(1, font)
    bold = face.endswith(":bold")                           # "Open Gorton:bold": the face's bold cut (a thin face's regular is under a fab's least silk line at 40 mil)
    face = face.split(":")[0]
    keep = [f for f in font[1:] if not (isinstance(f, list) and f and f[0] in ("face", "size", "thickness") + (("bold",) if bold else ()))]
    if bold:
        keep = [["bold", "yes"]] + keep
    old_size = sx.get(font, "size")
    old_th = sx.get(font, "thickness")
    sz = [size, size] if size is not None else ([float(old_size[1]), float(old_size[2])] if old_size else [1.0, 1.0])
    th = thick if thick is not None else (float(old_th[1]) if old_th else 0.15)
    font[:] = ["font", ["face", Str(face)], ["size", *sz], ["thickness", th]] + keep
    _strip_cache(node)


def write(path: Path, out: Path, pl: Placer, placed: dict, reasons: dict, face: str = FACE,
          size: float = SIZE) -> dict:
    """Each placed label written at its spot in the face at SIZE, shown; each
    unplaced one left where it was (spot, turn, shown) in the same face and size, and marked
    on User.Comments with a circle and its reasons, for a rerun to place once
    room is made (a label is never hidden). Earlier markers (ours, and the hand-written "... label
    ..." notes with the circle on each one's line just left of it) are taken off."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    written = 0
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        t = _ref_prop(fp)
        if t is None:
            continue
        ref = str(t[2])
        c = placed.get(ref)
        if c is None:                        # unplaced or not asked for: spot, turn and show untouched
            if ref in reasons:               # unplaced: still the one face and size (no RANCHERO left behind)
                set_face(t, face, SIZE, THICK)
            continue
        t[:] = [e for e in t if not (isinstance(e, list) and e and e[0] == "hide")]
        if (e0 := sx.get(t, "effects")) is not None:
            e0[:] = [e for e in e0 if not (isinstance(e, list) and e and e[0] == "hide")]
        ink = pl.ink(ref, c["ang"])
        ax, ay = c["rect"][0] - ink[0], c["rect"][1] - ink[1]          # the anchor, pcb frame
        fa = _fp_at(fp)
        fx, fy, rot = fa[0], fa[1], (fa[2] if len(fa) > 2 else 0.0)
        co, si = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        dx, dy = ax - fx, -ay - fy
        at = sx.get(t, "at")
        at[1:] = [round(dx * co - dy * si, 4), round(dx * si + dy * co, 4), c["ang"]]
        set_face(t, face, size, round(THICK * size / SIZE, 4))
        eff = sx.get(t, "effects")
        mirror = pl.parts[ref].label["side"] == "B"
        eff[:] = [e for e in eff if not (isinstance(e, list) and e and e[0] == "justify")] + ([["justify", "mirror"]] if mirror else [])
        written += 1
    # markers: ours from an earlier run, and the notes sessions wrote by hand about labels
    import re
    notes = [g for g in doc if isinstance(g, list) and g and g[0] == "gr_text" and sx.get(g, "layer")
             and str(sx.get(g, "layer")[1]) == "Cmts.User" and re.search(r"\blabels?\b", str(g[1]))
             and not (sx.get(g, "uuid") is not None and str(sx.get(g, "uuid")[1]).startswith(MTAG + "-"))]
    spots = [sx.floats(g, "at", 2) for g in notes]
    gone = set(map(id, notes))
    for g in doc:
        if not (isinstance(g, list) and g and g[0] in ("gr_circle", "gr_text") and sx.get(g, "layer")
                and str(sx.get(g, "layer")[1]) == "Cmts.User"):
            continue
        u = sx.get(g, "uuid")
        if u is not None and str(u[1]).startswith(MTAG + "-"):
            gone.add(id(g))
        elif g[0] == "gr_circle":
            cx, cy = sx.floats(g, "center", 2)
            if any(abs(cy - y) < 0.01 and 0 < x - cx <= 4.0 for x, y in spots):     # the circle on the note's line, just left of it
                gone.add(id(g))
    old = [str(g[1]) for g in doc if id(g) in gone and g[0] == "gr_text"]
    doc[:] = [g for g in doc if id(g) not in gone]
    for ref, why in reasons.items():
        p = pl.parts[ref]
        x0, y0, x1, y1 = p.box
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        rad = round(math.hypot(x1 - x0, y1 - y0) / 2 + 0.5, 3)
        doc.append(["gr_circle", ["center", round(cx, 4), round(-cy, 4)], ["end", round(cx + rad, 4), round(-cy, 4)],
                    ["stroke", ["width", 0.15], ["type", "default"]], ["fill", "no"], ["layer", Str("Cmts.User")],
                    ["uuid", Str(MTAG + str(uuid.uuid4())[8:])]])
        doc.append(["gr_text", Str(f"{ref} label unplaced: {why}"), ["at", round(cx + rad + 0.5, 4), round(-cy, 4), 0],
                    ["layer", Str("Cmts.User")], ["uuid", Str(MTAG + str(uuid.uuid4())[8:])],
                    ["effects", ["font", ["size", 0.8, 0.8], ["thickness", 0.12]], ["justify", "left"]]])
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"written": written, "old_notes": old}


def reface(path: Path, out: Path, face: str = FACE) -> int:
    """Every shown text on F.SilkS and B.SilkS that is not a reference label
    (pin names, the name, free texts, a footprint's other silk texts) set in
    the face at its own size. Returns how many."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    n = 0

    def on_silk(node):
        lay = sx.get(node, "layer")
        return lay is not None and str(lay[1]) in ("F.SilkS", "B.SilkS")
    for g in doc:
        if isinstance(g, list) and g and g[0] == "gr_text" and on_silk(g):
            set_face(g, face)
            n += 1
        elif isinstance(g, list) and g and g[0] == "footprint":
            for t in g:
                if (isinstance(t, list) and t and t[0] in ("fp_text", "property") and on_silk(t)
                        and not (t[0] == "property" and str(t[1]) == "Reference")):
                    set_face(t, face)
                    n += 1
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return n


def retext(path: Path, out: Path, old: str, new: str) -> list[str]:
    """Every free text on the board (gr_text, any layer, either side) reading
    exactly `old` made to read `new`: same spot, turn, size, face and side; an
    empty `new` takes the text off. A footprint's texts are not free texts.
    Returns each changed text's layer; refuses when none reads `old`."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    hit, keep = [], []
    for g in doc:
        if isinstance(g, list) and g and g[0] == "gr_text" and str(g[1]) == old:
            lay = sx.get(g, "layer")
            hit.append(str(lay[1]) if lay is not None else "?")
            if not new:
                continue
            g[1] = Str(new)
            g[:] = [e for e in g if not (isinstance(e, list) and e and e[0] == "render_cache")]   # KiCad redraws it from the text
        keep.append(g)
    if not hit:
        free = sorted({str(g[1]) for g in doc if isinstance(g, list) and g and g[0] == "gr_text"})
        raise SystemExit(f"refused: no free text reads {old!r}. The board's free texts: " + "; ".join(free))
    doc[:] = keep
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return hit


ART = ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_curve")


def redraw(path: Path, out: Path, refs: list[str]) -> dict[str, tuple[int, int]]:
    """Each named part's silk and fab drawing (lines, rects, circles, arcs,
    polygons on F.SilkS and F.Fab) replaced by its library footprint's, the
    design's own copy beside the board first, then the main library. Pads,
    texts, courtyard and 3D model stay as placed: a pin-1 mark added in the
    library reaches a routed board without a swap. Front parts only. Returns
    ref -> (graphics off, graphics on)."""
    from .kicad import _footprint_node
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    fps = {str(_ref_prop(f)[2]): f for f in doc if isinstance(f, list) and f and f[0] == "footprint" and _ref_prop(f) is not None}
    missing = [r for r in refs if r not in fps]
    if missing:
        raise SystemExit(f"refused: no part {' '.join(missing)} on the board")
    lay = lambda n: str((sx.get(n, "layer") or [0, ""])[1])
    back = [r for r in refs if lay(fps[r]) != "F.Cu"]
    if back:
        raise SystemExit(f"refused: {' '.join(back)} on the back; the library draws the front (flip it in KiCad first)")
    rep = {}
    for r in refs:
        fp = fps[r]
        lib = _footprint_node(path, str(fp[1]))
        art = lambda n: isinstance(n, list) and n and n[0] in ART and lay(n) in ("F.SilkS", "F.Fab")
        new = []
        for n in (x for x in lib if art(x)):
            u = sx.get(n, "uuid")
            if u is not None:
                u[1] = Str(str(uuid.uuid4()))
            new.append(n)
        old = [n for n in fp if art(n)]
        at = next((i for i, n in enumerate(fp) if art(n)), None)
        fp[:] = [n for n in fp if not art(n)]
        if at is None:
            at = next((i for i, n in enumerate(fp) if isinstance(n, list) and n and n[0] == "pad"), len(fp))
        fp[at:at] = new
        rep[r] = (len(old), len(new))
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return rep


def _unhide(node) -> bool:
    """The hide flags off a text node (its own and its effects'); True when it had one."""
    had = False
    for n in (node, sx.get(node, "effects")):
        if n is None:
            continue
        keep = [n[0]] + [e for e in n[1:] if not (e == "hide" or (isinstance(e, list) and e and e[0] == "hide"
                                                                and str(e[1] if len(e) > 1 else "yes") != "no"))]
        had |= len(keep) != len(n)
        n[:] = keep
    return had


def place(path: Path, out: Path, refs: list[str] | None, face: str = FACE, keep_hidden: bool = False,
          size: float = SIZE, gapmax: float = GAPMAX, rows: bool = False) -> dict:
    """Every hidden label on silk made visible first (a label is never hidden
    ), except a mounting hole's, which is hidden and never placed;
then the labels (every one for None) placed, written into
    out, and checked against KiCad's own reading of the result. Returns the report."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    texts, unhidden, holes, rehidden = set(), [], [], False
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        t = _ref_prop(fp)
        lay = sx.get(t, "layer") if t is not None else None
        if lay is not None and str(lay[1]) in ("F.SilkS", "B.SilkS"):
            if mounting_hole(fp):
                holes.append(str(t[2]))
                rehidden |= _hide(t)
                continue
            if keep_hidden and _hidden_label(t):
                holes.append(str(t[2]))      # kept hidden and never placed, like a mounting hole's
                continue
            texts.add((str(t[2]), str(lay[1])[0]))
            if _unhide(t):
                unhidden.append(str(t[2]))
    if refs is not None:
        refs = [r for r in refs if r not in holes]
    if unhidden or rehidden:
        out.write_text(dump(doc) + "\n", encoding="utf-8")
        path = out
    thick = round(THICK * size / SIZE, 4)
    geo = kicad_dump(path, texts, face, size, thick)
    pl = Placer(geo, refs, set(holes), gapmax, rows)
    placed, reasons, moved, free = pl.solve()
    rep = write(path, out, pl, placed, reasons, face, size)
    after = kicad_dump(out, set(), face)
    off = []
    for p in after["parts"]:
        c = placed.get(p["ref"])
        if c and p["label"]["ink"] and max(abs(a - b) for a, b in zip(p["label"]["ink"], c["rect"])) > 0.03:
            off.append(f"{p['ref']} at {p['label']['ink']} for {[round(v, 3) for v in c['rect']]}")
    if off:
        raise SystemExit("silk: KiCad reads label(s) somewhere other than where they were written (the transform is wrong): " + "; ".join(off[:5]))
    rep.update({"placed": placed, "unplaced": reasons, "moved": moved, "total": len(pl.todo), "unhidden": sorted(unhidden), "holes": sorted(holes), "size": size, "offsilk": pl.offsilk,
                "guessed": sorted(r for r, p in pl.parts.items() if p.guessed and p.pads and r in pl.todo)})
    return rep


def put_at(path: Path, out: Path, ref: str, x: float, y: float, ang: float, size: float = SIZE,
           face: str = FACE) -> str | None:
    """One reference label centred at (x, y) in pcb's frame (KiCad's Y negated), turned ang,
    shown, in the face at size: the spot a person picked, where the placer found none.
    Returns what the label touches there, by crowded()'s test, or None when clear."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    for fp in (f for f in doc if isinstance(f, list) and f and f[0] == "footprint"):
        t = _ref_prop(fp)
        if t is None or str(t[2]) != ref:
            continue
        t[:] = [e for e in t if not (isinstance(e, list) and e and e[0] == "hide")]
        if (e0 := sx.get(t, "effects")) is not None:
            e0[:] = [e for e in e0 if not (isinstance(e, list) and e and e[0] == "hide")]
        fa = _fp_at(fp)
        fx, fy, rot = fa[0], fa[1], (fa[2] if len(fa) > 2 else 0.0)
        co, si = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        dx, dy = x - fx, -y - fy
        at = sx.get(t, "at")
        at[1:] = [round(dx * co - dy * si, 4), round(dx * si + dy * co, 4), ang]
        set_face(t, face, size, round(THICK * size / SIZE, 4))
        eff = sx.get(t, "effects")
        mirror = str(sx.get(t, "layer")[1]).startswith("B.")
        eff[:] = [e for e in eff if not (isinstance(e, list) and e and e[0] == "justify")] + ([["justify", "mirror"]] if mirror else [])
        break
    else:
        raise SystemExit(f"silk --at: no part {ref} with a label on this board")
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return crowded(out, face).get(ref)


def _hidden_label(node) -> bool:
    """A text node hidden by its own or its effects' hide flag."""
    for n in (node, sx.get(node, "effects")):
        if n is None:
            continue
        if any(e == "hide" or (isinstance(e, list) and e and e[0] == "hide" and str(e[1] if len(e) > 1 else "yes") != "no")
               for e in n[1:]):
            return True
    return False


def crowded(path: Path, face: str = FACE, edge: bool = True) -> dict[str, str]:
    """Every shown reference label on silk whose ink, where it stands now, is not
    clear: on a pad or mask opening, CLEAR of other silk, TEXT_CLEAR of other
    text, or EDGE of the outline, by the placer's own test. ref -> the first
    thing it touches. A mounting hole's label and a hidden one are not counted.
    edge False leaves the outline out: a block staged alone stands off any board."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    skip = set()
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        t = _ref_prop(fp)
        if t is not None and (mounting_hole(fp) or _hidden_label(t)):
            skip.add(str(t[2]))
    geo = kicad_dump(path, set(), face)
    pl = Placer(geo, [], skip)
    out = {}
    for ref, p in pl.parts.items():
        ink, s = p.label.get("ink"), p.label["side"]
        if ref in skip or s is None or not ink or not p.label.get("shown", True):
            continue
        r = tuple(ink)
        near = [o for o in pl.obs[s] if _hit_box(_grow(r, TEXT_CLEAR + 0.5), o[2]) and not (o[0] == "label" and o[1] == ref)]
        b = [x for x in pl._blockers(r, near, p, first=edge) if edge or x != "edge"]
        if b:
            out[ref] = b[0]
    return out
