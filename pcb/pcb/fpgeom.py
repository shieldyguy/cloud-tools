# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A footprint's geometry, as a board carries it and as the library draws
it: the comparison `pcb repoint` and `pcb update` judge a footprint by, and
the re-origin repoint applies to a footprint whose library copy moved its
origin (the parts-library split
R2, R4a, R5).

Frames. A board footprint's children are written in its own frame: pads,
graphics and texts at local coordinates, unturned, already mirrored when
the part is on the back (local y negated, layers swapped). A child's place
on the page is anchor + R(rot) . local, R taking (x, y) to
(x cos + y sin, -x sin + y cos) (KiCad: Y down, a turn counter-clockwise on
screen). A pad's and a text's own angle carries the footprint's turn. The
anchor is (at x y rot) in 10.0, (transform (translate x y) (rotate rot)
(scale 1 1)) in 10.99. A zone inside a footprint is written on the page in
10.0 and in the footprint's frame in 10.99 (measured with pcbnew 10.0.6 and
`kicad-cli pcb upgrade` 10.99). A pad's primitives are the pad's own,
and a text's render_cache is on the page in both. A model's offset is in
the library frame with Y up.

Works on any nested list of strings (lcsc2kicad.sx's, or parse() here,
which also keeps every atom's place in the text so an edit touches only the
numbers it changes)."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

TOL = 0.0051            # mm: two pads, two points the same (KiCad writes 4-6 decimals)
SHIFT_MIN = 0.0051      # mm: a fit by translation smaller than this is no shift
CHECK = 0.001           # mm: re-origin's hard check, every absolute position within 1 um

GFX = ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_curve", "fp_text_box")
PAD_SETTINGS = ("solder_mask_margin", "solder_paste_margin", "solder_paste_margin_ratio", "clearance",
                "zone_connect", "thermal_width", "thermal_gap", "thermal_bridge_width", "thermal_bridge_angle",
                "die_length")
FP_SETTINGS = ("solder_mask_margin", "solder_paste_margin", "solder_paste_ratio", "solder_paste_margin_ratio",
               "clearance", "zone_connect", "thermal_width", "thermal_gap")
PHYSICAL = ("COPPER", "MASK", "PASTE", "EDGE")


# ---------------------------------------------------------------- reading, with places

_TOK = re.compile(r'"((?:\\.|[^"\\])*)"|(\()|(\))|([^\s()"]+)')


class N(list):
    """A list node; .s/.e its span in the text, .sp[i] the span of atom i (None for a child list)."""
    __slots__ = ("s", "e", "sp")


def parse(text: str, start: int = 0) -> N:
    """The list opening at or after text[start], with spans."""
    stack, cur = [], None
    for m in _TOK.finditer(text, start):
        q, o, c, a = m.groups()
        if o:
            n = N()
            n.s, n.sp = m.start(), []
            if cur is not None:
                cur.append(n)
                cur.sp.append(None)
                stack.append(cur)
            cur = n
        elif c:
            cur.e = m.end()
            if not stack:
                return cur
            cur = stack.pop()
        elif q is not None:
            cur.append(q.replace('\\"', '"'))
            cur.sp.append((m.start(1), m.end(1)))
        else:
            cur.append(a)
            cur.sp.append((m.start(), m.end()))
    raise ValueError("unbalanced s-expression")


def head(n):
    return str(n[0]) if isinstance(n, list) and n else None


def kids(n, h=None):
    return [k for k in n[1:] if isinstance(k, list) and k and (h is None or str(k[0]) == h)]


def kid(n, h):
    for k in n[1:]:
        if isinstance(k, list) and k and str(k[0]) == h:
            return k
    return None


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def nums(n):
    return [v for v in (_f(x) for x in (n[1:] if n else []) if not isinstance(x, list)) if v is not None]


def fmt(v: float) -> str:
    """A number as KiCad writes one: at most 6 decimals, no trailing zeros, never -0."""
    s = f"{round(v, 6):.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def swap_side(layer: str) -> str:
    if layer.startswith("F."):
        return "B." + layer[2:]
    if layer.startswith("B."):
        return "F." + layer[2:]
    return layer


def lclass(layer: str) -> str:
    l = layer.split(".", 1)[-1] if "." in layer else layer
    return {"SilkS": "silk", "Silkscreen": "silk", "Fab": "fab", "CrtYd": "courtyard", "Courtyard": "courtyard",
            "Cu": "COPPER", "Mask": "MASK", "Paste": "PASTE", "Cuts": "EDGE"}.get(l, "user:" + layer)


# ---------------------------------------------------------------- the footprint's frame

def anchor(fp) -> tuple[float, float, float, str]:
    """(x, y, rot, form) of a board footprint, form 'at' (10.0) or 'transform' (10.99); a library footprint (0, 0, 0, 'lib')."""
    a = kid(fp, "at")
    if a is not None:
        v = nums(a) + [0.0, 0.0, 0.0]
        return v[0], v[1], v[2], "at"
    tr = kid(fp, "transform")
    if tr is not None:
        t = nums(kid(tr, "translate")) + [0.0, 0.0]
        r = (nums(kid(tr, "rotate")) or [0.0])[0]
        sc = kid(tr, "scale")
        if sc is not None and any(abs(v - 1) > 1e-9 for v in nums(sc)):
            raise ValueError(f"a scaled footprint ({' '.join(map(fmt, nums(sc)))}): this reader knows only scale 1 1")
        return t[0], t[1], r, "transform"
    return 0.0, 0.0, 0.0, "lib"


def on_back(fp) -> bool:
    ly = kid(fp, "layer")
    return bool(ly) and len(ly) > 1 and str(ly[1]) == "B.Cu"


def turn(x: float, y: float, rot: float) -> tuple[float, float]:
    a = math.radians(rot)
    c, s = math.cos(a), math.sin(a)
    return x * c + y * s, -x * s + y * c


def page(fp, x: float, y: float) -> tuple[float, float]:
    ax, ay, r, _ = anchor(fp)
    dx, dy = turn(x, y, r)
    return ax + dx, ay + dy


# ---------------------------------------------------------------- what a footprint is

def _strip(n):
    if isinstance(n, list):
        return [_strip(k) for k in n if not (isinstance(k, list) and k and str(k[0]) in ("uuid", "tstamp", "net", "pinfunction", "pintype"))]
    return str(n)


def pads(fp, board: bool) -> list[dict]:
    """Every pad: number, type, shape, place in the footprint's frame, angle less the footprint's turn,
    size, drill, layers (front-side names on a back footprint), corner and custom shapes, overrides."""
    theta = anchor(fp)[2] if board else 0.0
    back = board and on_back(fp)
    out = []
    for p in kids(fp, "pad"):
        a = nums(kid(p, "at")) + [0.0, 0.0, 0.0]
        d = {"num": str(p[1]) if len(p) > 1 else "", "type": str(p[2]) if len(p) > 2 else "",
             "shape": str(p[3]) if len(p) > 3 else "", "x": a[0], "y": a[1],
             "a": (a[2] - theta) % 360, "a_raw": a[2] % 360}
        sz = nums(kid(p, "size")) + [0.0, 0.0]
        d["w"], d["h"] = sz[0], sz[1]
        dr = kid(p, "drill")
        if dr is not None:
            off = kid(dr, "offset")
            d["drill"] = ("oval" if "oval" in [str(x) for x in dr[1:] if not isinstance(x, list)] else "round",
                          tuple(nums(dr)), tuple(nums(off)) if off else (0.0, 0.0))
        else:
            d["drill"] = None
        ly = kid(p, "layers")
        L = [str(s) for s in (ly[1:] if ly else []) if not isinstance(s, list)]
        d["layers"] = tuple(sorted(swap_side(s) for s in L) if back else sorted(L))
        rr = kid(p, "roundrect_rratio")
        d["rratio"] = nums(rr)[0] if rr is not None and nums(rr) else None
        ch = kid(p, "chamfer_ratio")
        d["chamfer"] = (nums(ch)[0] if ch is not None and nums(ch) else None,
                        tuple(str(x) for x in ((kid(p, "chamfer") or [None])[1:])))
        rd = kid(p, "rect_delta")
        d["rect_delta"] = tuple(nums(rd)) if rd is not None else None
        prim = kid(p, "primitives")
        d["prim"] = repr(_strip(prim)) if prim is not None and len(prim) > 1 else None
        if d["shape"] == "custom":
            op = kid(p, "options")
            anc = kid(op, "anchor") if op is not None else None
            d["anchor"] = str(anc[1]) if anc is not None else "circle"
        d["settings"] = {k: repr(_strip(n)) for k in PAD_SETTINGS for n in kids(p, k)}
        d["node"] = p
        out.append(d)
    return out


def _gfx_points(n) -> list[tuple[float, float]]:
    """Every point a graphic is drawn through, in its footprint's frame, in file order."""
    pts = []
    for k in ("start", "mid", "end", "center"):
        q = kid(n, k)
        if q is not None and len(nums(q)) >= 2:
            pts.append(tuple(nums(q)[:2]))
    pl = kid(n, "pts")
    if pl is not None:
        for xy in kids(pl):
            if head(xy) == "xy":
                pts.append(tuple(nums(xy)[:2]))
            elif head(xy) == "arc":
                for k in ("start", "mid", "end"):
                    q = kid(xy, k)
                    if q is not None:
                        pts.append(tuple(nums(q)[:2]))
    return pts


def graphics(fp, board: bool) -> list[dict]:
    back = board and on_back(fp)
    out = []
    for n in kids(fp):
        k = head(n)
        if k not in GFX:
            continue
        ly = kid(n, "layer")
        L = str(ly[1]) if ly is not None else "?"
        if back:
            L = swap_side(L)
        st = kid(n, "stroke")
        w = (nums(kid(st, "width")) or [0.0])[0] if st is not None and kid(st, "width") is not None else \
            ((nums(kid(n, "width")) or [0.0])[0] if kid(n, "width") is not None else 0.0)
        fill = kid(n, "fill")
        fl = str(fill[1]) if fill is not None and len(fill) > 1 else "none"
        fl = {"no": "none", "yes": "solid"}.get(fl, fl)
        named = {}
        for key in ("start", "mid", "end", "center"):
            q = kid(n, key)
            if q is not None and len(nums(q)) >= 2:
                named[key] = tuple(nums(q)[:2])
        out.append({"kind": k, "layer": L, "w": w, "fill": fl, "named": named,
                    "pts": [p for p in _gfx_points(n)] if kid(n, "pts") is not None else []})
    return out


def model_lines(fp) -> list[dict]:
    out = []
    for m in kids(fp, "model"):
        def xyz(key):
            q = kid(m, key)
            x = kid(q, "xyz") if q is not None else None
            return tuple(nums(x)) if x is not None else None
        out.append({"node": m, "path": str(m[1]) if len(m) > 1 else "", "offset": xyz("offset") or xyz("at") or (0.0, 0.0, 0.0),
                    "scale": xyz("scale") or (1.0, 1.0, 1.0), "rotate": xyz("rotate") or (0.0, 0.0, 0.0)})
    return out


def jumpers(fp) -> tuple[str, str]:
    dj = kid(fp, "duplicate_pad_numbers_are_jumpers")
    jp = kid(fp, "jumper_pad_groups")
    return (str(dj[1]) if dj is not None and len(dj) > 1 else "no", repr(_strip(jp)) if jp is not None else "")


def fp_settings(fp) -> dict:
    return {k: repr(_strip(n)) for k in FP_SETTINGS for n in kids(fp, k)}


# ---------------------------------------------------------------- pads, compared

class T:
    """library frame -> board footprint frame: mirror y on the back, then a shift (dx, dy)."""

    def __init__(self, back=False, dx=0.0, dy=0.0):
        self.back, self.dx, self.dy = back, dx, dy

    def pt(self, x, y):
        return (x + self.dx, (-y if self.back else y) + self.dy)

    def ang(self, a):
        return (-a if self.back else a) % 360


def _orth(a):
    a = a % 180
    if abs(a) < 0.01 or abs(a - 180) < 0.01:
        return 0
    if abs(a - 90) < 0.01:
        return 90
    return None


def pad_geo(p, t: T, ang=None) -> dict:
    """A pad as copper sees it after t: centre, size along the frame's axes, drill likewise."""
    x, y = t.pt(p["x"], p["y"])
    a = t.ang(p["a"]) if ang is None else ang
    o = _orth(a)
    w, h = p["w"], p["h"]
    if p["shape"] == "circle":
        size, resid = (w, w), None
    elif p["shape"] in ("rect", "oval", "roundrect", "trapezoid", "chamfered_rect") and o is not None:
        size, resid = ((w, h) if o == 0 else (h, w)), None
        if p["shape"] == "trapezoid" and p["rect_delta"] and any(abs(v) > 1e-9 for v in p["rect_delta"]):
            resid = round(a % 360, 2)
    else:
        size, resid = (w, h), round(a % (180 if p["shape"] in ("rect", "oval", "roundrect") else 360), 2)
    dr = p["drill"]
    if dr:
        kind, dv, off = dr
        if kind == "oval" and len(dv) >= 2 and o == 90:
            dv = (dv[1], dv[0])
        dr = (kind, tuple(round(v, 3) for v in dv), tuple(round(v, 3) for v in off))
    return {"x": x, "y": y, "size": size, "resid": resid, "shape": p["shape"], "type": p["type"], "drill": dr,
            "layers": p["layers"], "rratio": p["rratio"], "chamfer": p["chamfer"], "rect_delta": p["rect_delta"],
            "prim": p["prim"], "prim_ang": round(a % 360, 2) if p["prim"] else None}


def board_geos(bp, back: bool) -> list[dict]:
    """A board pad's geometry; on the back, under each angle convention a flipped pad may carry."""
    ident = T()
    c = [pad_geo(bp, ident, ang=bp["a"])]
    if back:
        c += [pad_geo(bp, ident, ang=a) for a in ((-bp["a"]) % 360, bp["a_raw"], (-bp["a_raw"]) % 360)]
    return c


def geo_eq(g1, g2, pos=True, tol=TOL) -> bool:
    if pos and (abs(g1["x"] - g2["x"]) > tol or abs(g1["y"] - g2["y"]) > tol):
        return False
    if any(abs(a - b) > tol for a, b in zip(g1["size"], g2["size"])):
        return False
    if g1["resid"] != g2["resid"] and not (g1["resid"] is not None and g2["resid"] is not None and abs(g1["resid"] - g2["resid"]) < 0.05):
        return False
    for k in ("shape", "type", "drill", "layers", "rect_delta", "prim", "chamfer"):
        if g1[k] != g2[k]:
            return False
    if g1["prim"] and g1["prim_ang"] is not None and g2["prim_ang"] is not None and abs(g1["prim_ang"] - g2["prim_ang"]) > 0.05:
        return False
    if abs((g1["rratio"] or 0) - (g2["rratio"] or 0)) > 0.002 and (g1["rratio"] or g2["rratio"]):
        return False
    return True


def _pairs(lib_pads, brd_pads):
    """(lib pad, board pad) by number; a repeated number paired in order of place."""
    L, B = defaultdict(list), defaultdict(list)
    for p in lib_pads:
        L[p["num"]].append(p)
    for q in brd_pads:
        B[q["num"]].append(q)
    pairs, lone = [], []
    for num in sorted(set(L) | set(B), key=lambda s: (len(s), s)):
        lp, bp = L.get(num, []), B.get(num, [])
        if len(lp) != len(bp):
            lone.append(f"pad {num or '(unnumbered)'}: library has {len(lp)}, board {len(bp)}")
        pairs += list(zip(lp, bp))
    return pairs, lone


def shift_fit(lib_pads, brd_pads, back: bool) -> tuple[float, float] | None:
    """The translation taking every library pad centre onto the board pad of its number (the board's
    frame, mirrored on the back), within TOL; None when no translation alone does it."""
    if not lib_pads or len(lib_pads) != len(brd_pads):
        return None
    t0 = T(back)
    L, B = defaultdict(list), defaultdict(list)
    for p in lib_pads:
        L[p["num"]].append(t0.pt(p["x"], p["y"]))
    for q in brd_pads:
        B[q["num"]].append((q["x"], q["y"]))
    if sorted(L) != sorted(B) or any(len(L[k]) != len(B[k]) for k in L):
        return None
    first = next(iter(L))
    cands = {(round(b[0] - L[first][0][0], 4), round(b[1] - L[first][0][1], 4)) for b in B[first]}
    for dx, dy in sorted(cands):
        ok = True
        for k in L:
            left = list(B[k])
            for x, y in L[k]:
                hit = next((i for i, (bx, by) in enumerate(left) if abs(bx - x - dx) <= TOL and abs(by - y - dy) <= TOL), None)
                if hit is None:
                    ok = False
                    break
                left.pop(hit)
            if not ok:
                break
        if ok:
            # the mean of the residuals, so the shift is the fit and not one pad's rounding
            res = []
            for k in L:
                for x, y in L[k]:
                    bx, by = min(B[k], key=lambda b: abs(b[0] - x - dx) + abs(b[1] - y - dy))
                    res.append((bx - x, by - y))
            mx = sum(r[0] for r in res) / len(res)
            my = sum(r[1] for r in res) / len(res)
            return (round(mx, 4), round(my, 4))
    return None


def pad_diffs(lib_pads, brd_pads, t: T, back: bool) -> list[str]:
    """What differs pad by pad between the library (after t) and the board, in words; [] when nothing."""
    pairs, out = _pairs(lib_pads, brd_pads)
    by = defaultdict(lambda: ([], []))
    for p, q in pairs:
        by[p["num"]][0].append(p)
        by[p["num"]][1].append(q)
    for num, (lp, bp) in by.items():
        left = list(bp)
        for p in lp:
            g = pad_geo(p, t)
            hit = next((q for q in left if any(geo_eq(g, c) for c in board_geos(q, back))), None)
            if hit is not None:
                left.remove(hit)
                continue
            q = min(left, key=lambda q: math.hypot(q["x"] - g["x"], q["y"] - g["y"]))
            left.remove(q)
            cs = board_geos(q, back)
            c = next((c for c in cs if geo_eq(g, c, pos=False)), cs[0])
            bits = []
            dx, dy = c["x"] - g["x"], c["y"] - g["y"]
            if abs(dx) > TOL or abs(dy) > TOL:
                bits.append(f"moved ({dx:+.4f},{dy:+.4f})")
            if any(abs(a - b) > TOL for a, b in zip(g["size"], c["size"])):
                bits.append(f"size {g['size'][0]:g}x{g['size'][1]:g} -> {c['size'][0]:g}x{c['size'][1]:g}")
            for k in ("shape", "type", "layers", "rect_delta", "chamfer"):
                if g[k] != c[k]:
                    bits.append(f"{k} {g[k]} -> {c[k]}")
            if g["drill"] != c["drill"]:
                gd, cd = g["drill"], c["drill"]
                if gd and cd and gd[0] == cd[0] == "oval" and tuple(sorted(gd[1])) == tuple(sorted(cd[1])) and gd[1] != cd[1]:
                    bits.append(f"slot turned 90: library {'x'.join(f'{v:g}' for v in gd[1])}, board {'x'.join(f'{v:g}' for v in cd[1])}")
                else:
                    bits.append(f"drill {gd} -> {cd}")
            if g["resid"] != c["resid"]:
                bits.append(f"angle {g['resid']} -> {c['resid']}")
            if abs((g["rratio"] or 0) - (c["rratio"] or 0)) > 0.002:
                bits.append(f"corner ratio {g['rratio']} -> {c['rratio']}")
            if g["prim"] != c["prim"] or g["prim_ang"] != c["prim_ang"]:
                bits.append("custom shape differs")
            out.append(f"pad {num or '(unnumbered)'}: library -> board " + (", ".join(bits) or "differs"))
    return out


def same_pads(brd_fp, lib_fp, tol: float = 0.01) -> bool:
    """The same land, pad by pad in the footprint's own frame: number, type, shape, place, size, angle,
    drill and slot orientation, layers, corner and custom shapes (R4a)."""
    bp, lp = pads(brd_fp, board=True), pads(lib_fp, board=False)
    if not bp or len(bp) != len(lp):
        return False
    back = on_back(brd_fp)
    pairs, lone = _pairs(lp, bp)
    if lone:
        return False
    t = T(back)
    by = defaultdict(lambda: ([], []))
    for p, q in pairs:
        by[p["num"]][0].append(p)
        by[p["num"]][1].append(q)
    for lps, bps in by.values():
        left = list(bps)
        for p in lps:
            g = pad_geo(p, t)
            hit = next((q for q in left if any(geo_eq(g, c, tol=tol) for c in board_geos(q, back))), None)
            if hit is None:
                return False
            left.remove(hit)
    return True


# ---------------------------------------------------------------- graphics, compared

def _gkey(g, t: T):
    def P(p):
        x, y = t.pt(*p[:2])
        return (round(x, 2), round(y, 2))
    k = g["kind"]
    d = {key: P(v) for key, v in g["named"].items()}
    if g["pts"]:
        pts = tuple(sorted(set(P(p) for p in g["pts"])))
    elif k == "fp_line":
        pts = tuple(sorted([d.get("start"), d.get("end")], key=str))
    elif k == "fp_rect" and "start" in d and "end" in d:
        (x1, y1), (x2, y2) = d["start"], d["end"]
        pts = tuple(sorted([(x1, y1), (x2, y2), (x1, y2), (x2, y1)]))
    elif k == "fp_circle" and "center" in d and "end" in d:
        c, e = d["center"], d["end"]
        pts = (c, round(math.hypot(e[0] - c[0], e[1] - c[1]), 2))
    elif k == "fp_arc":
        pts = (tuple(sorted([d.get("start"), d.get("end")], key=str)), d.get("mid"))
    else:
        pts = tuple(sorted(d.items()))
    return (lclass(g["layer"]), g["layer"], k, round(g["w"], 3), g["fill"], pts)


def _close(p, q, tol=0.0151):
    if isinstance(p, float) and isinstance(q, float):
        return abs(p - q) <= tol
    if isinstance(p, tuple) and isinstance(q, tuple) and len(p) == len(q):
        return all(_close(x, y, tol) for x, y in zip(p, q))
    return p == q


def gfx_diffs(lib_g, brd_g, t: T) -> dict[str, tuple[int, int]]:
    """{layer class: (library-only, board-only)} graphics after t; {} when they agree."""
    a = Counter(_gkey(g, t) for g in lib_g)
    b = Counter(_gkey(g, T()) for g in brd_g)
    ol, ob = list((a - b).elements()), list((b - a).elements())
    i = 0
    while i < len(ol):
        hit = next((j for j, k in enumerate(ob) if ol[i][:5] == k[:5] and _close(ol[i][5], k[5])), None)
        if hit is not None:
            ob.pop(hit)
            ol.pop(i)
        else:
            i += 1
    out: dict[str, list[int]] = {}
    for k in ol:
        out.setdefault(k[0], [0, 0])[0] += 1
    for k in ob:
        out.setdefault(k[0], [0, 0])[1] += 1
    return {k: (v[0], v[1]) for k, v in sorted(out.items())}


# ---------------------------------------------------------------- one instance against its library footprint

def compare(brd_fp, lib_fp) -> dict:
    """How a board footprint differs from its part's own library footprint.
    shift: the (dx, dy) the board's frame sits from the library's when the pads fit by translation
    alone (re-origin's case), else None. copper: what changes copper, mask, paste or the outline, in
    words, after that shift ([] when nothing). other: silk/fab/courtyard differences."""
    back = on_back(brd_fp)
    bp, lp = pads(brd_fp, board=True), pads(lib_fp, board=False)
    s = shift_fit(lp, bp, back)
    if s is not None and math.hypot(*s) < SHIFT_MIN:
        s = None
    t = T(back, *(s or (0.0, 0.0)))
    _pairs_, lone = _pairs(lp, bp)
    copper = lone + pad_diffs(lp, bp, t, back)
    g = gfx_diffs(graphics(lib_fp, False), graphics(brd_fp, True), t)
    other = []
    for cls, (nl, nb) in g.items():
        (copper if cls in PHYSICAL else other).append(f"{cls} graphics: {nl} library-only, {nb} board-only")
    zl, zb = len(kids(lib_fp, "zone")), len(kids(brd_fp, "zone"))
    if zl != zb:
        copper.append(f"zones: library {zl}, board {zb}")
    la = {str(a) for a in (kid(lib_fp, "attr") or [None])[1:]} - {"dnp", "exclude_from_bom", "exclude_from_pos_files"}
    ba = {str(a) for a in (kid(brd_fp, "attr") or [None])[1:]} - {"dnp", "exclude_from_bom", "exclude_from_pos_files"}
    if la != ba:
        copper.append(f"attr: library {' '.join(sorted(la)) or '-'}, board {' '.join(sorted(ba)) or '-'}")
    if jumpers(lib_fp) != jumpers(brd_fp):
        other.append(f"duplicate_pad_numbers_are_jumpers: library {jumpers(lib_fp)[0]}, board {jumpers(brd_fp)[0]}")
    cls = ("shift" if s else "") + ("+copper" if copper else "+silk/fab" if other else "")
    cls = cls.lstrip("+") or "same"
    return {"shift": s, "copper": copper, "other": other, "class": cls, "back": back}


def model_offset_after(off: tuple, d: tuple[float, float], back: bool) -> tuple:
    """A model's offset once its footprint's local coordinates move by -d (d in the board's frame):
    the library frame's shift is d, mirrored on the back; the model's Y is up."""
    lx, ly = d[0], (-d[1] if back else d[1])
    o = list(off) + [0.0] * (3 - len(off))
    return (o[0] - lx, o[1] + ly, o[2])


# ---------------------------------------------------------------- re-origin (R2)

def _num_edit(n: N, i: int, v: float, edits: list):
    s, e = n.sp[i]
    edits.append((s, e, fmt(v)))


def _shift_xy(n: N, dx: float, dy: float, edits: list):
    """n is (KEY x y ...): x y minus (dx, dy)."""
    v = nums(n)
    if len(v) >= 2:
        _num_edit(n, 1, v[0] - dx, edits)
        _num_edit(n, 2, v[1] - dy, edits)


def _local_nodes(fp: N, form: str):
    """Every (KEY x y) whose x y is in the footprint's frame: (node, kind) for the check and the edit."""
    for c in kids(fp):
        h = head(c)
        if h in ("pad", "property", "fp_text", "image"):
            a = kid(c, "at")
            if a is not None:
                yield a, h
        elif h in GFX:
            for k in ("start", "mid", "end", "center"):
                q = kid(c, k)
                if q is not None:
                    yield q, h
            pl = kid(c, "pts")
            if pl is not None:
                for xy in kids(pl):
                    if head(xy) == "xy":
                        yield xy, h
                    elif head(xy) == "arc":
                        for k in ("start", "mid", "end"):
                            q = kid(xy, k)
                            if q is not None:
                                yield q, h
        elif h == "zone" and form == "transform":
            for key in ("polygon", "filled_polygon"):
                for poly in kids(c, key):
                    pl = kid(poly, "pts")
                    for xy in (kids(pl, "xy") if pl is not None else []):
                        yield xy, "zone"


def _page_points(fp) -> list[tuple[str, float, float]]:
    """Every pad, graphic, text and zone point of a footprint on the page, in file order."""
    ax, ay, r, form = anchor(fp)
    out = []
    for n, kind in _local_nodes(fp, form):
        v = nums(n)
        if len(v) >= 2:
            dx, dy = turn(v[0], v[1], r)
            out.append((kind, ax + dx, ay + dy))
    if form == "at":                                   # 10.0: a footprint's zones are on the page already
        for z in kids(fp, "zone"):
            for key in ("polygon", "filled_polygon"):
                for poly in kids(z, key):
                    pl = kid(poly, "pts")
                    for xy in (kids(pl, "xy") if pl is not None else []):
                        v = nums(xy)
                        out.append(("zone", v[0], v[1]))
    for m in model_lines(fp):                          # the model's origin on the page
        ox, oy = m["offset"][0], m["offset"][1]
        lx, ly = (ox, oy) if on_back(fp) else (ox, -oy)
        dx, dy = turn(lx, ly, r)
        out.append(("model", ax + dx, ay + dy))
    return out


def reorigin(text: str, fp: N, d: tuple[float, float]) -> tuple[list, float, str]:
    """The edits (start, end, new) that move a board footprint's origin by d (its own frame) and every
    local coordinate by -d, so nothing moves on the page: (edits, worst miss in mm, why refused or '').
    Refused, with no edits, unless every pad, graphic, text, zone and model origin stands within
    CHECK of where it stood."""
    if kids(fp, "dimension") or kids(fp, "group"):
        return [], 0.0, "the footprint holds a dimension or group this re-origin does not know"
    ax, ay, r, form = anchor(fp)
    if form == "lib":
        return [], 0.0, "not a board footprint"
    dx, dy = d
    edits: list = []
    pdx, pdy = turn(dx, dy, r)
    if form == "at":
        a = kid(fp, "at")
        _num_edit(a, 1, ax + pdx, edits)
        _num_edit(a, 2, ay + pdy, edits)
    else:
        tr = kid(fp, "translate") or kid(kid(fp, "transform"), "translate")
        _num_edit(tr, 1, ax + pdx, edits)
        _num_edit(tr, 2, ay + pdy, edits)
    for n, _kind in _local_nodes(fp, form):
        _shift_xy(n, dx, dy, edits)
    back = on_back(fp)
    for m in model_lines(fp):
        q = kid(m["node"], "offset") or kid(m["node"], "at")
        x = kid(q, "xyz") if q is not None else None
        if x is None:
            if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                return [], 0.0, "a model with no offset line; the re-origin would have to add one"
            continue
        no = model_offset_after(m["offset"], d, back)
        _num_edit(x, 1, no[0], edits)
        _num_edit(x, 2, no[1], edits)
    before = _page_points(fp)
    new_text = _apply(text[fp.s:fp.e], [(s - fp.s, e - fp.s, v) for s, e, v in edits])
    after = _page_points(parse(new_text))
    if len(before) != len(after):
        return [], math.inf, "the edit changed the footprint's shape"
    worst = max((math.hypot(b[1] - a[1], b[2] - a[2]) for b, a in zip(before, after)), default=0.0)
    if worst > CHECK:
        k = max(zip(before, after), key=lambda ba: math.hypot(ba[0][1] - ba[1][1], ba[0][2] - ba[1][2]))[0][0]
        return [], worst, f"a {k} would move {worst * 1000:.1f} um on the page"
    return edits, worst, ""


def _apply(text: str, edits: list) -> str:
    out, last = [], 0
    for s, e, new in sorted(edits):
        out += [text[last:s], new]
        last = e
    return "".join(out) + text[last:]
