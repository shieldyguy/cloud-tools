# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The board's name on its front silk (every dev board carries
its name). The text goes where the board has the most room, horizontal, in
the refs' face and size: off pads, part courtyards, other silk text and
holes, 0.5 mm in from the edge, the spot nearest the board's centre or its
bottom edge winning among the roomiest. Its uuid starts with TAG, which is
how a rerun finds and replaces it; nothing else on the board moves.

Text extents come from fontmetrics: KiCad's own text boxes, measured per
glyph and pair, since the venv the tools run in has no pcbnew. The old
per-glyph guess ran 7.6% short on RAW_RIGHT_OUT in Helvetica and put a pin
name 0.5 mm off the board edge (client control board)."""
from __future__ import annotations

import math
import uuid
from pathlib import Path

from lcsc2kicad import sx
from lcsc2kicad.sx import Str, dump

def _fp_at(fp):
    """A footprint's (x, y, rot) in either file form (kicad.fp_at): 10.0's
    (at ...) or 10.99's (transform ...). Imported late: kicad imports this module."""
    from .kicad import fp_at
    return fp_at(fp)


TAG = "6e616d65"            # "name" in hex: the uuid prefix of the text `pcb silk --name` wrote


_MEASURED: dict = {}


def _metrics(face: str | None):
    """The face's table: a measured one (fontmetrics, or faces/FACE.json from
    tools/measure_face.py), or for a face nobody measured the wider of
    Helvetica and RANCHERO glyph by glyph, unkerned."""
    from . import fontmetrics as fm
    if face in fm.FACES:
        return fm.FACES[face], fm.HEIGHT[face]
    if face not in _MEASURED:
        # a face measured on its own by tools/measure_face.py: pcb/pcb/faces/FACE.json
        f = Path(__file__).with_name("faces") / f"{face}.json"
        _MEASURED[face] = None
        if face and f.exists():
            import json
            t = json.loads(f.read_text(encoding="utf-8"))
            _MEASURED[face] = ({"adv": t["adv"], "l": {}, "r": {}, "kern": t["kern"]}, t["height"])
    if _MEASURED[face] is not None:
        return _MEASURED[face]
    h, r = fm.FACES["Helvetica"], fm.FACES["RANCHERO"]
    adv = {c: max(h["adv"][c], r["adv"][c]) for c in h["adv"]}
    return {"adv": adv, "l": {c: 0.0 for c in adv}, "r": {c: 0.0 for c in adv}, "kern": {}}, max(fm.HEIGHT.values())


def text_width(text: str, size: float, thickness: float, face: str | None = None) -> float:
    """mm across KiCad's box round `text` at `size`, within 0.5% of what
    pcbnew reports for the faces fontmetrics measured (Helvetica, RANCHERO,
    the stroke font); a glyph outside the table counts as the face's widest."""
    from . import fontmetrics as fm
    if not text:
        return 0.0
    if face is None:
        wide = max(fm.STROKE_ADV.values())
        return size * sum(fm.STROKE_ADV.get(c, wide) for c in text) + 3 * min(thickness, size / 4) - 0.2 * size
    m, _h = _metrics(face)
    adv, wide = m["adv"], max(m["adv"].values())
    w = sum(adv.get(c, wide) for c in text) - m["l"].get(text[0], 0.0) - m["r"].get(text[-1], 0.0)
    w += sum(m["kern"].get(text[i:i + 2], 0.0) for i in range(len(text) - 1))
    return size * w


def text_height(size: float, thickness: float, face: str | None = None) -> float:
    """mm tall, KiCad's box: a TrueType face's is its line height, the stroke font's grows with the stroke."""
    if face is None:
        return 1.17 * size + 3.51 * min(thickness, size / 4)
    return size * _metrics(face)[1]


def _tagged(g, tag: str = TAG) -> bool:
    u = sx.get(g, "uuid")
    return u is not None and str(u[1]).startswith(tag + "-")


def _justify(node) -> str:
    """left, right or centre: which way the text runs from its anchor as
    seen from the top. A mirrored (back-side) text runs the other way: its
    `left` extends to -x at 0 and to -y at 90 (pcbnew's own boxes)."""
    eff = sx.get(node, "effects")
    j = sx.get(eff, "justify") if eff else None
    words = [str(v) for v in j[1:]] if j else []
    just = "left" if "left" in words else "right" if "right" in words else "centre"
    if "mirror" in words:
        just = {"left": "right", "right": "left"}.get(just, just)
    return just


def text_extent(x: float, y: float, w: float, h: float, ang: float = 0.0, justify: str = "centre"):
    """(x0, y0, x1, y1) in pcb's frame (Y up) of a text anchored at (x, y),
    w along its reading direction, turned `ang` degrees (KiCad's sense,
    counter-clockwise as seen), justified left (it runs from the anchor),
    right (it ends at the anchor) or centre."""
    t = round(ang / 90) % 4
    dx, dy = ((1, 0), (0, 1), (-1, 0), (0, -1))[t]
    a0 = {"left": 0.0, "right": -w}.get(justify, -w / 2)
    xs = [x + dx * a0, x + dx * (a0 + w)]
    ys = [y + dy * a0, y + dy * (a0 + w)]
    if t % 2:
        xs = [x - h / 2, x + h / 2]
    else:
        ys = [y - h / 2, y + h / 2]
    return min(xs), min(ys), max(xs), max(ys)


def current_name(path: Path) -> str | None:
    """The name text a `pcb silk --name` put on the board, or None."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    for g in (x for x in doc if isinstance(x, list) and x and x[0] == "gr_text"):
        if _tagged(g) and len(g) > 1:
            return str(g[1])
    return None


def current_name_size(path: Path) -> float | None:
    """The height of the name a `pcb silk --name` put on the board, or None."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    for g in (x for x in doc if isinstance(x, list) and x and x[0] == "gr_text"):
        if _tagged(g) and len(g) > 1:
            return _font(g)[0]
    return None


def _hidden(node) -> bool:
    eff = sx.get(node, "effects")
    h = sx.get(node, "hide") or (sx.get(eff, "hide") if eff else None)
    return h is not None and str(h[1] if len(h) > 1 else "yes") != "no"


def _font(node) -> tuple[float, float, str | None]:
    eff = sx.get(node, "effects")
    font = sx.get(eff, "font") if eff else None
    sz = sx.get(font, "size") if font else None
    th = sx.get(font, "thickness") if font else None
    fc = sx.get(font, "face") if font else None
    return (float(sz[1]) if sz else 1.0), (float(th[1]) if th else 0.15), (str(fc[1]) if fc else None)


def _ref(fp) -> str:
    return next((str(p[2]) for p in fp if isinstance(p, list) and p and p[0] == "property" and str(p[1]) == "Reference"), "?")


def default_name(path: Path) -> str:
    """The chip's MPN: the U part with the most pads; the design's name when no U part has one."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    best = None
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        props = {str(p[1]): str(p[2]) for p in fp if isinstance(p, list) and p and p[0] == "property" and len(p) > 2}
        mpn = props.get("MPN") or props.get("Manufacturer Part Number") or ""
        if not (props.get("Reference", "").startswith("U") and mpn):
            continue
        pads = sum(1 for p in fp if isinstance(p, list) and p and p[0] == "pad")
        if best is None or pads > best[0]:
            best = (pads, mpn)
    return best[1] if best else path.stem


def obstacles(path: Path, b, doc=None, skip: str | None = TAG, labels: bool = True, bodies: bool = False,
              side: str = "top") -> list[tuple[float, float, float, float, str]]:
    """What the name may not touch, as (x0, y0, x1, y1, what) in pcb's frame
    (Y up): front and through pads, and shown front silk text other than the
    texts tagged `skip` (the name, by default; the pin names count). Not
    courtyards and not vias.
    bodies=True adds each top part's drawn body (its
    fab and silk outlines' box) for the board name, which must not sit under
    a part; pin names and labels do without, since a connector's own outline
    surrounds the pads they stand beside. labels=False leaves the parts' own
    silk text out (the pin names go first and the labels move round them).
    `doc` is the board already parsed, else read from path. side="bottom"
    is the back's view for back-side text: through and bottom pads, the
    bottom parts' courtyards and silk outlines, and B.SilkS text; nothing
    of the top's parts."""
    out = []
    silk_layer = "B.SilkS" if side == "bottom" else "F.SilkS"
    for c in b.components:
        if side == "bottom":
            for s_ in c.shapes:
                if s_.layer == "BottomCourtyard" and s_.points:
                    xs, ys = [q[0] for q in s_.points], [q[1] for q in s_.points]
                    out.append((min(xs), min(ys), max(xs), max(ys), f"{c.ref} courtyard"))
                elif s_.layer == "BottomSilk" and s_.type != "Text":
                    hw = s_.width / 2
                    for (ax, ay), (bx_, by_) in zip(s_.points, s_.points[1:]):
                        out.append((min(ax, bx_) - hw, min(ay, by_) - hw, max(ax, bx_) + hw, max(ay, by_) + hw, f"{c.ref} silk"))
        for p in c.pads:
            if p.side == ("Top" if side == "bottom" else "Bottom"):
                continue
            ca, sa = abs(math.cos(p.angle)), abs(math.sin(p.angle))
            w, h = p.style.width, p.style.height
            ex, ey = (w * ca + h * sa) / 2, (w * sa + h * ca) / 2
            out.append((p.x - ex, p.y - ey, p.x + ex, p.y + ey, f"{c.ref}.{p.number}"))
        if bodies and c.side == "Top":
            pts = [q for s_ in c.shapes if s_.layer in ("TopAssy", "TopSilk") for q in s_.points]
            if pts:
                xs, ys = [q[0] for q in pts], [q[1] for q in pts]
                out.append((min(xs), min(ys), max(xs), max(ys), f"{c.ref} body"))
    if doc is None:
        doc = sx.parse(path.read_text(encoding="utf-8"))[0]

    def text_box(node, x, y, what):
        size, th, fc = _font(node)
        a = sx.floats(node, "at", 3)
        ang = a[2] if len(a) > 2 else 0.0
        w = text_width(str(node[2] if node[0] == "property" else node[1]), size, th, fc)
        out.append(text_extent(x, y, w, text_height(size, th, fc), ang, _justify(node)) + (what,))
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        fa = _fp_at(fp)
        fx, fy, rot = fa[0], fa[1], (fa[2] if len(fa) > 2 else 0.0)
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        for t in fp if labels else ():
            if not (isinstance(t, list) and t and t[0] in ("property", "fp_text")):
                continue
            lay = sx.get(t, "layer")
            if lay is None or str(lay[1]) != silk_layer or _hidden(t) or sx.get(t, "at") is None:
                continue
            tx, ty = sx.floats(t, "at", 2)[:2]            # the footprint's frame, turned with it
            text_box(t, fx + tx * c + ty * s, -(fy - tx * s + ty * c), f"{_ref(fp)} label")
    for g in (x for x in doc if isinstance(x, list) and x and x[0] == "gr_text"):
        lay = sx.get(g, "layer")
        if lay is None or str(lay[1]) != silk_layer or (skip and _tagged(g, skip)) or _hidden(g):
            continue
        gx, gy = sx.floats(g, "at", 2)[:2]
        text_box(g, gx, -gy, f"text {str(g[1])!r}")
    return out


_SILK = {"F.SilkS": "TopSilk", "B.SilkS": "BottomSilk"}


def silk_texts(doc: list) -> list:
    """Every text the silkscreen carries, as board.SilkText: each footprint's shown fields and fp_text
    on F.SilkS or B.SilkS, and each board gr_text there; what the look draws as the fab prints it.
    A footprint's text is turned upright as KiCad shows it (an angle past 90 reads the other way)."""
    from .board import SilkText
    out = []

    def one(node, text, x, y, ref, is_ref, upright):
        lay = sx.get(node, "layer")
        if lay is None or str(lay[1]) not in _SILK or _hidden(node) or "hide" in [str(v) for v in node[1:] if not isinstance(v, list)]:
            return
        if sx.get(node, "at") is None or not text.strip():
            return
        size, th, face = _font(node)
        a = sx.floats(node, "at", 3)
        ang = (a[2] if len(a) > 2 else 0.0) % 360
        eff = sx.get(node, "effects")
        j = sx.get(eff, "justify") if eff else None
        words = [str(v) for v in j[1:]] if j else []
        just = "left" if "left" in words else "right" if "right" in words else "centre"
        if upright and 90 < ang <= 270:
            ang -= 180
            just = {"left": "right", "right": "left"}.get(just, just)
        layer = _SILK[str(lay[1])]
        out.append(SilkText(text, x, y, size, th, ang, just, layer, layer == "BottomSilk" or "mirror" in words,
                            ref, is_ref, text_width(text, size, th, face)))
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        fa = _fp_at(fp)
        if fa is None:
            continue
        fx, fy, rot = fa[0], fa[1], (fa[2] if len(fa) > 2 else 0.0)
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        ref = _ref(fp)
        val = next((str(p[2]) for p in fp if isinstance(p, list) and p and p[0] == "property" and str(p[1]) == "Value"), "")
        for t in fp:
            if not (isinstance(t, list) and t and t[0] in ("property", "fp_text")) or len(t) < 3:
                continue
            text = str(t[2])
            is_ref = (t[0] == "property" and str(t[1]) == "Reference") or (t[0] == "fp_text" and str(t[1]) == "reference")
            text = text.replace("${REFERENCE}", ref).replace("${VALUE}", val)
            is_ref = is_ref or text == ref
            at = sx.floats(t, "at", 2)
            if at is None:
                continue
            tx, ty = at[:2]                                # the footprint's frame, turned with it
            one(t, text, fx + tx * c + ty * s, -(fy - tx * s + ty * c), ref, is_ref, True)
    for g in (x for x in doc if isinstance(x, list) and x and x[0] == "gr_text" and len(x) > 1):
        at = sx.floats(g, "at", 2)
        if at is not None:
            one(g, str(g[1]), at[0], -at[1], "", False, False)
    return out


def _outline(b):
    loops = [pts for pts, closed in (b.edge_loops or []) if closed and len(pts) >= 3]
    if not loops:
        raise SystemExit("silk --name wants a closed board outline (Edge.Cuts)")
    area = lambda pts: (max(p[0] for p in pts) - min(p[0] for p in pts)) * (max(p[1] for p in pts) - min(p[1] for p in pts))
    return max(loops, key=area)


def _cut_holes(b, outer) -> list:
    """Every closed Edge.Cuts loop but the outline: the holes cut in the board."""
    return [list(pts) for pts, closed in (b.edge_loops or []) if closed and len(pts) >= 3 and list(pts) != list(outer)]


def free_grid(b, obs, edge: float, gap: float, step: float):
    """Cell centres on a `step` grid over the outline's box; True where the
    cell is inside the outline and outside every hole cut in it, `edge` from
    both, and `gap` from every obstacle.
    Row i is y (up), column j is x."""
    import numpy as np
    poly = list(_outline(b))
    x0, x1 = min(p[0] for p in poly), max(p[0] for p in poly)
    y0, y1 = min(p[1] for p in poly), max(p[1] for p in poly)
    xs = np.arange(x0 + step / 2, x1, step)
    ys = np.arange(y0 + step / 2, y1, step)
    X, Y = np.meshgrid(xs, ys)
    inside = np.zeros(X.shape, bool)
    near = np.full(X.shape, np.inf)
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if by != ay:
            inside ^= ((ay > Y) != (by > Y)) & (X < (bx - ax) * (Y - ay) / (by - ay) + ax)
        dx, dy = bx - ax, by - ay
        t = np.clip(((X - ax) * dx + (Y - ay) * dy) / (dx * dx + dy * dy or 1e-12), 0, 1)
        near = np.minimum(near, np.hypot(X - (ax + t * dx), Y - (ay + t * dy)))
    # every other closed loop is a hole cut in the board (a screw hole, a wire's strain relief drawn on
    # Edge.Cuts): no ink inside one or within `edge` of its rim (pos-charging input board: VIN across a hole)
    for hole in _cut_holes(b, poly):
        inh = np.zeros(X.shape, bool)
        for (ax, ay), (bx, by) in zip(hole, hole[1:] + hole[:1]):
            if by != ay:
                inh ^= ((ay > Y) != (by > Y)) & (X < (bx - ax) * (Y - ay) / (by - ay) + ax)
            dx, dy = bx - ax, by - ay
            t = np.clip(((X - ax) * dx + (Y - ay) * dy) / (dx * dx + dy * dy or 1e-12), 0, 1)
            near = np.minimum(near, np.hypot(X - (ax + t * dx), Y - (ay + t * dy)))
        inside &= ~inh
    free = inside & (near >= edge + step / 2)
    pad = gap + step / 2
    for ox0, oy0, ox1, oy1, _ in obs:
        j0, j1 = np.searchsorted(xs, ox0 - pad), np.searchsorted(xs, ox1 + pad, "right")
        i0, i1 = np.searchsorted(ys, oy0 - pad), np.searchsorted(ys, oy1 + pad, "right")
        free[i0:i1, j0:j1] = False
    return free, xs, ys, (x0, y0, x1, y1)


def _fits(S, th: int, tw: int):
    """From the summed-area table S of blocked cells: [i, j] true when the
    th x tw box with its first cell at (i, j) is all clear."""
    return (S[th:, tw:] - S[:-th, tw:] - S[th:, :-tw] + S[:-th, :-tw]) == 0


def place(path: Path, out: Path, text: str, b=None, size: float = 1.27, thickness: float = 0.2,
          face: str = "Helvetica", edge: float = 0.5, gap: float = 0.25, step: float = 0.1) -> dict:
    """The name written at its spot, replacing an earlier one; returns where,
    how big, and the clear room around it. SystemExit naming the widest clear
    run when nothing fits."""
    import numpy as np
    if b is None:
        from . import kicad
        b = kicad.load(path)
    free, xs, ys, (bx0, by0, bx1, by1) = free_grid(b, obstacles(path, b, bodies=True), edge, gap, step)
    M = math.ceil(2.0 / step)                          # room is counted out to 2 mm on every side
    blocked = np.pad(~free, M, constant_values=True).astype(np.int32)
    S = np.zeros((blocked.shape[0] + 1, blocked.shape[1] + 1), np.int32)
    S[1:, 1:] = blocked.cumsum(0).cumsum(1)
    ny, nx = free.shape
    # the size asked first, upright then turned; then smaller, down to 0.9 mm:
    # a 25 x 21 mm board with its labels placed had no 7.8 mm run left for
    # "ADS1115" and the old name stayed under R3's label
    tried = []
    hit = None
    for sz in [size] + [v for v in (1.1, 1.0, 0.9) if v < size]:
        for rot in (0, 90):
            w, h = text_width(text, sz, thickness, face), text_height(sz, thickness, face)
            bw, bh = (h, w) if rot else (w, h)
            tw, th = math.ceil(bw / step - 1e-6), math.ceil(bh / step - 1e-6)
            valid = (_fits(S, th, tw)[M:M + ny - th + 1, M:M + nx - tw + 1]
                     if th <= ny and tw <= nx else np.zeros((0, 0), bool))
            tried.append((sz, rot, bw, bh))
            if valid.any():
                hit = (sz, rot, w, h, tw, th, valid)
                break
        if hit:
            break
    if hit is None:
        sz, rot, w, h = tried[0][0], 0, tried[0][2], tried[0][3]
        th = math.ceil(h / step - 1e-6)
        run, at = 0, None
        if th <= ny:
            for i, row in enumerate(_fits(S, th, 1)[M:M + ny - th + 1, M:M + nx]):
                n = 0
                for j, ok in enumerate(row):
                    n = n + 1 if ok else 0
                    if n > run:
                        run, at = n, (xs[j] - (n - 1) * step / 2, ys[i] + (th - 1) * step / 2)
        found = f"{run * step:.1f} mm wide, centred ({at[0]:.1f}, {at[1]:.1f})" if run else "nothing: no row the text's height is clear"
        doc = sx.parse(path.read_text(encoding="utf-8"))[0]
        n0 = len(doc)
        doc[:] = [g for g in doc if not (isinstance(g, list) and g and g[0] == "gr_text" and _tagged(g))]
        if len(doc) != n0:
            out.write_text(dump(doc) + "\n", encoding="utf-8")       # never leave the old name under a label
        raise SystemExit(f"silk --name refused: {text!r} wants {w:.1f} x {h:.1f} mm clear, upright or turned, down to 0.9 mm; the widest clear run is {found}. "
                         "A shorter --name, or make room" + ("; the earlier name taken off" if len(doc) != n0 else ""))
    size, rot, w, h, tw, th, valid = hit
    # room: how far the box grows on every side and stays clear, in cells
    room = np.zeros(valid.shape, np.int32)
    for k in range(1, M + 1):
        ok = _fits(S, th + 2 * k, tw + 2 * k)[M - k:M - k + valid.shape[0], M - k:M - k + valid.shape[1]]
        room += (ok & (room == k - 1)).astype(np.int32)
    tx = xs[0] + (np.arange(valid.shape[1])[None, :] + (tw - 1) / 2) * step
    ty = ys[0] + (np.arange(valid.shape[0])[:, None] + (th - 1) / 2) * step
    mx, my = (bx0 + bx1) / 2, (by0 + by1) / 2
    d_centre = np.hypot(tx - mx, ty - my)
    d_bottom = (ty - (by0 + edge + (th * step) / 2)) + 0.5 * np.abs(tx - mx)
    score = np.where(valid, 2.0 * room * step - 0.15 * np.minimum(d_centre, d_bottom), -np.inf)
    i, j = np.unravel_index(int(np.argmax(score)), score.shape)
    cx, cy = float(tx[0, j]), float(ty[i, 0])
    # the clear rectangle around it, grown a row or column at a time while it stays clear
    r0, r1, c0, c1 = i, i + th, j, j + tw
    grown = True
    while grown:
        grown = False
        for d0, d1, e0, e1 in ((-1, 0, 0, 0), (0, 1, 0, 0), (0, 0, -1, 0), (0, 0, 0, 1)):
            a0, a1, b0, b1 = r0 + d0, r1 + d1, c0 + e0, c1 + e1
            if a0 >= 0 and b0 >= 0 and a1 <= ny and b1 <= nx and free[a0:a1, b0:b1].all():
                r0, r1, c0, c1, grown = a0, a1, b0, b1, True
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    n0 = len(doc)
    doc[:] = [g for g in doc if not (isinstance(g, list) and g and g[0] == "gr_text" and _tagged(g))]
    replaced = n0 - len(doc)
    font = ["font"] + ([["face", Str(face)]] if face else []) + [["size", size, size], ["thickness", thickness]]
    doc.append(["gr_text", Str(text), ["at", round(cx, 3), round(-cy, 3), rot], ["layer", Str("F.SilkS")],
                ["uuid", Str(TAG + str(uuid.uuid4())[8:])], ["effects", font]])
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"text": text, "x": cx, "y": cy, "w": w, "h": h, "size": size, "rot": rot, "room": ((c1 - c0) * step, (r1 - r0) * step),
            "margin": float(room[i, j] * step), "replaced": replaced}


# ---- pin names (a dev board reads without the schematic) ----
#
# "Pin names must be the first silk ... every pin needs a label and that can
# drive module width even". They go before the labels and the
# name, which move round them. Each header pin's net name on the front silk
# beside its pad, 1.0 mm: at the 2.54 pitch a 1.27 label and its gap do not
# fit between rows. A column's names are upright beside the pins; a row's are
# turned 90, each in its pin's column, so a name reads along the row. They go
# on the header's inner side, toward the parts, and on the outer side only
# when the inner one runs off the board, or when parts stand in the inner band
# and the outer side is clear for every pin; a double row's lines each take their
# own outer side. The near ends line up, justified against the pins. A pin
# with no clear spot is a failure the caller reports, never a skip. Each
# text's uuid is PTAG plus a hash of ref and pin, so a rerun finds and
# replaces exactly those.

PTAG = "70696e73"           # "pins" in hex
PIN_SIZE = 1.0
ABBREV = {"+3V3": "3V3", "+3.3V": "3V3", "+5V": "5V", "+12V": "12V", "+24V": "24V", "ALERT": "ALR",
          "ALERT/RDY": "ALR", "RESET": "RST", "VBUS": "VBS",
          "USB_DP": "D+", "USB_DM": "D-", "USB_DN": "D-", "USB_D+": "D+", "USB_D-": "D-", "USB_ID": "ID",
          "TURN_LEFT": "LEFT", "TURN_RIGHT": "RIGHT",
          # the client lamp wires (client board): a wire's word, the way the harness reads
          "RUNNING_LIGHT": "RUN", "BRAKE_SIGNAL": "BRAKE", "LAMP": "TAIL", "BACKUP": "BACK",
          "WIRED_TURN_SIGNAL": "TURN", "MODE_A": "MODE"}


def pin_uuid(ref: str, num: str, side: str = "top") -> str:
    key = f"pcb-silk-pins/{ref}/{num}" if side == "top" else f"pcb-silk-pins/{side}/{ref}/{num}"
    return PTAG + str(uuid.uuid5(uuid.NAMESPACE_URL, key))[8:]


def _pads_sx(doc) -> dict:
    """(ref, pad number) -> (net name, pin function), from the file: the
    board model carries no pin functions."""
    out = {}
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        ref = _ref(fp)
        for p in (q for q in fp if isinstance(q, list) and q and q[0] == "pad"):
            n, pf = sx.get(p, "net"), sx.get(p, "pinfunction")
            out[(ref, str(p[1]))] = (str(n[-1]) if n else "", str(pf[1]) if pf and len(pf) > 1 else "")
    return out


def pin_label(ref: str, num: str, pads: dict) -> tuple[str, str]:
    """The name a pin carries on the silk, and why when it is blank. A net
    KiCad named for a pad (Net-(J2-Pad1)) takes the pin name at its other
    end; where that end is a series R, L or FB, the named net past it (the
    ADS1115 board's AIN pins run through 1k each). Unconnected and
    nameless nets are blank."""
    import re
    anon = lambda n: bool(re.match(r"^Net-\(.*\)$", n, re.I))
    net = pads.get((ref, num), ("", ""))[0]
    if not net:
        return "", "no net"
    if net.lower().startswith("unconnected-"):
        return "", "unconnected"
    if anon(net):
        ends = [(r, n, pf) for (r, n), (nt, pf) in pads.items() if nt == net and (r, n) != (ref, num)]
        named = sorted({pf for _, _, pf in ends if pf and pf != "~"})
        if named:
            return named[0], ""
        past = sorted({nt for r, n, _ in ends if re.match(r"^(R|L|FB)\d", r)
                       for (r2, n2), (nt, _pf) in pads.items() if r2 == r and n2 != n and nt and not anon(nt)
                       and not nt.lower().startswith("unconnected-")
                       and sum(1 for k in pads if k[0] == r) == 2})
        if len(past) == 1:
            return past[0].lstrip("/"), ""
        return "", f"{net}, no pin name at the other end"
    return net.lstrip("/"), ""


def _lines(c, side: str = "top"):
    """The header's pads in straight lines, [(axis, perp, pads)]: axis 'v'
    for a column (the pads share x, perp is that x), 'h' for a row; the
    pads `side` can see."""
    pads = [p for p in c.pads if p.numbered and p.side != ("Top" if side == "bottom" else "Bottom")]
    if not pads:
        return []
    spread = lambda k: max(k(p) for p in pads) - min(k(p) for p in pads)
    axis = "v" if spread(lambda p: p.y) >= spread(lambda p: p.x) else "h"
    across = (lambda p: p.x) if axis == "v" else (lambda p: p.y)
    groups: dict[int, list] = {}
    for p in pads:
        groups.setdefault(round(across(p) / 0.2), []).append(p)
    # a line whose pads are not the main row's size is a connector's solder tabs (a ZH's 5
    # and 6, a USB-C's shell): no name on the silk (cleat, Micro J, thwart); a 2-row
    # header's rows share a pad size and both stay
    size = lambda p: (round(p.style.width, 2), round(p.style.height, 2))
    main = max(groups.values(), key=len)
    pin = {size(q) for q in main}
    lines = [g for g in groups.values() if any(size(q) in pin for q in g)]
    return [(axis, sum(map(across, g)) / len(g), g) for g in sorted(lines, key=lambda g: across(g[0]))]


def _reach(p, axis: str) -> float:
    """Half the pad's extent across its line."""
    ca, sa = abs(math.cos(p.angle)), abs(math.sin(p.angle))
    w, h = p.style.width, p.style.height
    return (w * ca + h * sa) / 2 if axis == "v" else (w * sa + h * ca) / 2


def _inner(b, ref: str, axis: str, perp: float, box) -> int:
    """+1 or -1: the side of a line of pins that faces the board's parts
    (every pad but the connectors' and mounting holes'), the outline's
    centre when there are none."""
    pts = [(p.x, p.y) for o in b.components if o.ref != ref and not o.ref.startswith(("J", "H")) for p in o.pads]
    if pts:
        mid = sum(q[0 if axis == "v" else 1] for q in pts) / len(pts)
    else:
        mid = (box[0] + box[2]) / 2 if axis == "v" else (box[1] + box[3]) / 2
    return 1 if mid >= perp else -1


BAND_GAP = 0.3            # the band a header asks for: its widest name and this gap
SIDE = {("v", 1): "right", ("v", -1): "left", ("h", 1): "top", ("h", -1): "bottom"}


def place_pins(path: Path, out: Path, refs: list[str] | None, b=None, size: float = PIN_SIZE, thickness: float = 0.15,
               face: str = "Helvetica", edge: float = 0.3, gap: float = 0.25, step: float = 0.05,
               clear: bool = False, side: str = "top") -> tuple[list[dict], int]:
    """Every pin name of the named headers (None: every J part) written
    beside its pad, earlier ones replaced; the pin names go before the
    labels and the board's name, which move round them, so neither counts
    as an obstacle here. Returns one dict per header (its side, the band
    the names need there, the names placed with the full name where
    abbreviated, the pins blocked and what blocks each, the pins left blank
    and why) and how many earlier texts were taken off. A blocked pin is
    the caller's failure: the names that fit are written either way.
    side="bottom" writes on B.SilkS, mirrored as KiCad shows back text, the
    spots judged against the back alone (`obstacles(side=...)`): a
    through-hole header's bottom is open where top parts crowd it (the client
    control board's harness connectors). Each side's names are its own: a
    rerun or --clear touches only that side's."""
    import numpy as np
    if b is None:
        from . import kicad
        b = kicad.load(path)
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    by_ref = {c.ref: c for c in b.components}
    if refs is None:
        heads = sorted((r for r in by_ref if r.startswith("J")), key=lambda r: (len(r), r))
        if not heads:
            raise SystemExit("silk --pins all: no connector (J part) on this board")
    else:
        if missing := [r for r in refs if r not in by_ref]:
            raise SystemExit(f"silk --pins: no part {', '.join(missing)} on this board")
        heads = list(dict.fromkeys(refs))
    layer = "B.SilkS" if side == "bottom" else "F.SilkS"
    # a front name flipped to the back in KiCad keeps its front uuid: on that layer it is this side's to replace
    mine = None if refs is None else {pin_uuid(r, p.number, sd) for r in heads for p in by_ref[r].pads for sd in ("top", side)}
    n0 = len(doc)
    on = lambda g: (lay := sx.get(g, "layer")) is not None and str(lay[1]) == layer
    doc[:] = [g for g in doc if not (isinstance(g, list) and g and g[0] == "gr_text" and _tagged(g, PTAG) and on(g)
                                     and (mine is None or str(sx.get(g, "uuid")[1]) in mine))]
    replaced = n0 - len(doc)
    if clear:
        # `--clear`: those headers' names taken off and nothing written (Micro J:
        # a refused `--pins all` had written six of J3's twenty and GND on a vertical
        # USB-C's corners; a header half named is worse than one unnamed)
        out.write_text(dump(doc) + "\n", encoding="utf-8")
        return [], replaced
    pads = _pads_sx(doc)
    obs = obstacles(path, b, doc=doc, skip=TAG, labels=False, side=side)
    poly = _outline(b)
    box = (min(p[0] for p in poly), min(p[1] for p in poly), max(p[0] for p in poly), max(p[1] for p in poly))
    cuts = _cut_holes(b, poly)
    h = text_height(size, thickness, face)
    font = ["font"] + ([["face", Str(face)]] if face else []) + [["size", size, size], ["thickness", thickness]]
    report = []
    for ref in heads:
        c = by_ref[ref]
        others = [o for o in obs if not (o[4].startswith(ref + ".") or o[4] in (f"{ref} courtyard", f"{ref} silk"))]
        free, xs, ys, _ = free_grid(b, others, edge, gap, step)

        def clear(bx):
            x0, y0, x1, y1 = bx
            if x0 < xs[0] or y0 < ys[0] or x1 > xs[-1] or y1 > ys[-1]:
                return False
            j0, j1 = np.searchsorted(xs, x0), np.searchsorted(xs, x1, "right")
            i0, i1 = np.searchsorted(ys, y0), np.searchsorted(ys, y1, "right")
            return j1 > j0 and i1 > i0 and bool(free[i0:i1, j0:j1].all())

        def blocker(bx):
            x0, y0, x1, y1 = bx
            g = gap + step
            hit = sorted({o[4].replace(".", " pad ") for o in others if o[0] < x1 + g and o[2] > x0 - g and o[1] < y1 + g and o[3] > y0 - g})
            if x0 < box[0] + edge or y0 < box[1] + edge or x1 > box[2] - edge or y1 > box[3] - edge:
                hit = ["the board edge"] + hit
            if any(min(q[0] for q in hp) - edge < x1 and max(q[0] for q in hp) + edge > x0
                   and min(q[1] for q in hp) - edge < y1 and max(q[1] for q in hp) + edge > y0 for hp in cuts):
                hit = ["a hole in the board"] + hit
            return hit

        outline = [s for s in c.shapes if s.layer == ("BottomSilk" if side == "bottom" else "TopSilk") and s.type != "Text"]
        silk = [q for s in outline for q in s.points]
        swidth = max((s.width for s in outline), default=0.0)
        rep = {"ref": ref, "placed": [], "blocked": [], "blank": [], "axis": None, "side": None, "band": 0.0, "widen": 0.0}
        lines = _lines(c, side)
        for axis, perp, lpads in lines:
            rep["axis"] = axis
            # the inner side, toward the parts; a double row's lines each take their own outer side
            outer = [s for s in (1, -1) if not any((q[1] - perp) * s > 0.5 for q in lines)]
            inner = _inner(b, ref, axis, perp, box)
            names = []
            for p in sorted(lpads, key=lambda p: (len(p.number), p.number)):
                name, why = pin_label(ref, p.number, pads)
                if not name:
                    rep["blank"].append((p.number, why))
                    continue
                names.append((p, name, [name] + ([ABBREV[name]] if name in ABBREV else [])))
            band = max((min(text_width(t, size, thickness, face) for t in cands) for _p, _n, cands in names), default=0.0) + BAND_GAP

            def start(s):          # the names start past the pads and past the header's own silk outline on side s
                return max([_reach(p, axis) for p in lpads]
                           + [((q[0] if axis == "v" else q[1]) - perp) * s + swidth / 2 for q in silk])

            def room(s):           # board left on side s past the start of the names, inside the edge clearance
                lim = (box[2] if s > 0 else box[0]) if axis == "v" else (box[3] if s > 0 else box[1])
                return abs(lim - perp) - edge - start(s) - gap

            if len(outer) == 1:
                s = outer[0]
            elif room(inner) >= band - BAND_GAP or room(-inner) < band - BAND_GAP:
                s = inner                       # outer only when the inner side is the board edge
            else:
                s = -inner
            def lay(s):            # every name on side s: (justify, the ones with a clear spot, the ones without)
                off = start(s) + gap
                just = "left" if s > 0 else "right"      # as seen from the top; a mirrored text writes the other word
                got, stuck = [], []
                for p, name, cands in names:
                    ax, ay, ang = (perp + s * off, p.y, 0) if axis == "v" else (p.x, perp + s * off, 90)
                    hit = None
                    for t in cands:
                        bx = text_extent(ax, ay, text_width(t, size, thickness, face), h, ang, just)
                        if clear(bx):
                            hit = (t, bx)
                            break
                    if hit is None:
                        stuck.append((p, name, blocker(bx)))
                    else:
                        got.append((p, name, ax, ay, ang, hit))
                return just, got, stuck

            just, got, stuck = lay(s)
            if stuck and len(outer) != 1 and room(-s) >= band - BAND_GAP:
                # parts stand in the band on this side and the other side has it clear for every pin:
                # a header named whole on its outer side, not half named on its inner one (pos-charging J3)
                just2, got2, stuck2 = lay(-s)
                if not stuck2:
                    s, just, got, stuck = -s, just2, got2, stuck2
            wrote = ["justify", {"left": "right", "right": "left"}[just], "mirror"] if side == "bottom" else ["justify", just]
            rep["side"], rep["band"] = s, max(rep["band"], band)
            rep["widen"] = max(rep["widen"], math.ceil(max(0.0, band - BAND_GAP - room(s)) * 10 - 1e-6) / 10)
            for p, name, why in stuck:
                rep["blocked"].append((p.number, name, why))
            for p, name, ax, ay, ang, hit in got:
                rep["placed"].append((p.number, hit[0], name if hit[0] != name else ""))
                doc.append(["gr_text", Str(hit[0]), ["at", round(ax, 3), round(-ay, 3), ang], ["layer", Str(layer)],
                            ["uuid", Str(pin_uuid(ref, p.number, side))], ["effects", font, wrote]])
                obs.append(hit[1] + (f"{ref} pin {p.number} name",))
        rep["where"] = SIDE.get((rep["axis"], rep["side"]), "no side")
        report.append(rep)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return report, replaced


def _box_of(node, x: float, y: float):
    size, th, fc = _font(node)
    a = sx.floats(node, "at", 3)
    w = text_width(str(node[2] if node[0] == "property" else node[1]), size, th, fc)
    return text_extent(x, y, w, text_height(size, th, fc), a[2] if len(a) > 2 else 0.0, _justify(node)), (w, text_height(size, th, fc))


TEXT_GAP = 0.4      # silk text to other silk text, labels.TEXT_CLEAR: 0.1 apart two read as one word


def _grown(o, g: float):
    return (o[0] - g, o[1] - g, o[2] + g, o[3] + g, o[4])


def _box_gap(a, b) -> float:
    """Edge to edge between two boxes, 0 when they touch."""
    return math.hypot(max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3]))


ACROSS = 0.5        # labels.ACROSS: a spot with another part across it is its own part's only this much nearer


def _across(r, own, q) -> bool:
    """Box q on the far side of label box r from box own: the label sits between the two."""
    t = 0.05
    return ((q[2] <= r[0] + t and own[0] >= r[2] - t) or (q[0] >= r[2] - t and own[2] <= r[0] + t)
            or (q[3] <= r[1] + t and own[1] >= r[3] - t) or (q[1] >= r[3] - t and own[3] <= r[1] + t))


def _overlaps(a, b, gap: float = 0.0) -> bool:
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def clear_markers(path: Path, out: Path, refs) -> int:
    """The User.Comments circle and note `labels.place` left on each of
    `refs` (an unplaced label's marker) taken off; the count removed."""
    from .labels import MTAG
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    refs = set(refs)
    gone = 0
    keep = []
    i = 0
    while i < len(doc):
        n = doc[i]
        tagged = isinstance(n, list) and n and n[0] in ("gr_text", "gr_circle") and (u := sx.get(n, "uuid")) is not None and str(u[1]).startswith(MTAG)
        if tagged and n[0] == "gr_circle" and i + 1 < len(doc):
            m = doc[i + 1]
            if (isinstance(m, list) and m and m[0] == "gr_text" and (mu := sx.get(m, "uuid")) is not None and str(mu[1]).startswith(MTAG)
                    and str(m[1]).split(" label unplaced", 1)[0] in refs):
                gone += 2
                i += 2
                continue
        if tagged and n[0] == "gr_text" and str(n[1]).split(" label unplaced", 1)[0] in refs:
            gone += 1
            i += 1
            continue
        keep.append(n)
        i += 1
    if gone:
        doc[:] = keep
        out.write_text(dump(doc) + "\n", encoding="utf-8")
    return gone


def seat_labels(path: Path, out: Path, b=None, edge: float = 0.3, gap: float = 0.15, step: float = 0.1,
                reach: float = 6.0, rescue: set | None = None, notes: dict | None = None) -> tuple[list[tuple[str, float, float]], list[str]]:
    """Every front reference label that lands on a pin name moved to the
    nearest clear spot to its part: off pads and every other silk text
    (not vias, not courtyards), upright first and then turned
    90 when that is more than a millimetre closer. The pin names never
    move. `rescue` names labels to move the same way whether or not they
    sit on a pin name: the ones the label placer could not seat beside
    their part (boxed in by pads), which must not stay on copper or under
    a neighbour (JLC's preview showed them clipped). Returns
    (ref, x, y) for each label moved and the refs no spot was found for;
    `notes` gets, by ref, what a label moved to a spot not its own stands
    by, for the caller's one line about it."""
    import numpy as np
    rescue = set(rescue or ())
    if b is None:
        from . import kicad
        b = kicad.load(path)
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    pins = []
    for g in (x for x in doc if isinstance(x, list) and x and x[0] == "gr_text"):
        lay = sx.get(g, "layer")
        if lay is not None and str(lay[1]) == "F.SilkS" and _tagged(g, PTAG):
            gx, gy = sx.floats(g, "at", 2)[:2]
            pins.append(_box_of(g, gx, -gy)[0])
    moved, stuck = [], []
    if not pins and not rescue:
        return moved, stuck
    from .route import extent
    boxes = {c.ref: extent(c) for c in b.components if c.side == "Top" and not c.mounting}
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        lay = sx.get(fp, "layer")
        if lay is None or str(lay[1]) != "F.Cu":
            continue
        t = next((q for q in fp if isinstance(q, list) and q and q[0] == "property" and str(q[1]) == "Reference"), None)
        if t is None or _hidden(t) or sx.get(t, "layer") is None or str(sx.get(t, "layer")[1]) != "F.SilkS":
            continue
        fa = _fp_at(fp)
        fx, fy, rot = fa[0], fa[1], (fa[2] if len(fa) > 2 else 0.0)
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        tx, ty = sx.floats(t, "at", 2)[:2]
        lx, ly = fx + tx * c + ty * s, -(fy - tx * s + ty * c)
        (bx, (w, h)) = _box_of(t, lx, ly)
        ref = _ref(fp)
        if ref not in rescue and not any(_overlaps(bx, p, gap) for p in pins):
            continue
        # pads, other silk text (a pin name or label held TEXT_CLEAR off, so two never read as one
        # word) and every part's drawn body, its own included (svf: RV2's label inside RV2)
        obs = [_grown(o, TEXT_GAP - gap) if o[4].endswith(" label") or o[4].startswith("text ") else o
               for o in obstacles(path, b, doc=doc, skip=TAG, bodies=True) if o[4] != f"{ref} label"]
        own = boxes.get(ref)
        best = borrowed = None
        for soft in (False, True):
            use = [o for o in obs if not (soft and o[4].endswith(" courtyard") and o[4] != f"{ref} courtyard")]
            free, xs, ys, _ = free_grid(b, use, edge, gap, step)
            blocked = (~free).astype(np.int32)
            S = np.zeros((blocked.shape[0] + 1, blocked.shape[1] + 1), np.int32)
            S[1:, 1:] = blocked.cumsum(0).cumsum(1)
            for ang, (bw, bh), pen in ((0.0, (w, h), 0.0), (90.0, (h, w), 1.0)):
                tw, th_ = math.ceil(bw / step - 1e-6), math.ceil(bh / step - 1e-6)
                if th_ > free.shape[0] or tw > free.shape[1]:
                    continue
                ok = _fits(S, th_, tw)
                cx = xs[0] + (np.arange(ok.shape[1])[None, :] + (tw - 1) / 2) * step
                cy = ys[0] + (np.arange(ok.shape[0])[:, None] + (th_ - 1) / 2) * step
                d = np.where(ok, np.hypot(cx - fx, cy + fy) + pen, np.inf)
                # nearest first, a spot nearer its own part than any other before any spot at all: the
                # nearest clear spot to R3's centre stood beside C9 (svf), where it reads as
                # C9's. A label boxed in with no spot of its own still leaves the copper
                for flat in np.argsort(d, axis=None)[:20000]:
                    i, j = np.unravel_index(int(flat), d.shape)
                    if not np.isfinite(d[i, j]) or d[i, j] - pen > reach:
                        break
                    lx_, ly_ = float(cx[0, j]), float(cy[i, 0])
                    if best is not None and d[i, j] >= best[0]:
                        break
                    box = (lx_ - bw / 2, ly_ - bh / 2, lx_ + bw / 2, ly_ + bh / 2)
                    near_ = min(((_box_gap(box, q), r_) for r_, q in boxes.items() if r_ != ref), default=(math.inf, None))
                    lead = near_[0] - (_box_gap(box, own) if own is not None else 0.0)
                    # the placer's measure: within ACROSS of a part across the label, the spot is that part's too
                    mine_ = _box_gap(box, own) if own is not None else 0.0
                    if lead <= 0 or (lead < ACROSS and own is not None
                                     and any(_box_gap(box, q) - mine_ < ACROSS and _across(box, own, q) for r_, q in boxes.items() if r_ != ref)):
                        # not its own; of these, the one its part comes nearest to owning, then the nearest
                        if borrowed is None or (round(-lead, 1), d[i, j]) < (round(-borrowed[4], 1), borrowed[0]):
                            borrowed = (float(d[i, j]), lx_, ly_, ang, lead, near_[1])
                        continue
                    best = (float(d[i, j]), lx_, ly_, ang)
                    break
            if best:
                break
        if best is None and borrowed is not None:
            best = borrowed[:4]
            short = -borrowed[4]
            if notes is not None:
                notes[ref] = (f"no clear spot within {reach:g} mm reads as {ref}'s; the nearest one off copper stands by {borrowed[5]}"
                              + (f", {short:.1f} mm nearer it than {ref}" if short >= 0.05 else "")
                              + ": a hand nudge, or a part moved makes room")
        if best is None:
            stuck.append(ref)
            continue
        _, wx, wy, ang = best
        dx, dy = wx - fx, -wy - fy
        at = sx.get(t, "at")
        at[1:] = [round(dx * c - dy * s, 4), round(dx * s + dy * c, 4), ang]
        eff = sx.get(t, "effects")
        if eff is not None:
            eff[:] = [e for e in eff if not (isinstance(e, list) and e and e[0] == "justify")]
        moved.append((ref, wx, wy))
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return moved, stuck
