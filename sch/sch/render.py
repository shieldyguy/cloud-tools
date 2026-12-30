# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""SVG from a Scene. Sheet mm -> px at PX per mm, Y flipped."""
from __future__ import annotations

import re
from xml.sax.saxutils import escape

from .pinspace import JUNCTION_DOT
from .scene import Scene

PX_DEFAULT = 5.0
KICAD_STROKE = 0.254    # mm, the width KiCad draws a symbol's lines at


def tile_rasterizer() -> str | None:
    """rsvg-convert for the block tiles' PNGs, or None: not installed, or
    SCH_NO_PNG=1. Each call spends ~0.3 s loading fonts before it draws,
    most of a build's time, and no test looks at a build's PNGs, so the
    test runs set it. `look` and the PDF ignore it: they are the
    picture that was asked for."""
    import os
    import shutil
    if os.environ.get("SCH_NO_PNG") == "1":
        return None
    return shutil.which("rsvg-convert")


def png_zoom(svg: str, px: float = 10.0) -> float:
    """The zoom a tile's PNG is rasterised at: the scale KiCad's tile of
    the same window gets (kicad_cli.fit), as large as one picture the
    model receives allows and no finer than 14 px/mm. `px` is the scale
    the SVG was drawn at (a block tile's 10; a part tile's 12 reads a
    little finer). Squeezed to 600 px wide, a 150 mm USB block came out
    at 4 px/mm and the 0.76 mm hooks of USBLC6's zener were gone, in
    every USB design (zeners missing a line, not in KiCad)."""
    from .kicad_cli import fit
    head = re.search(r"<svg[^>]*>", svg)
    w = re.search(r' width="([\d.]+)"', head.group(0)) if head else None
    h = re.search(r' height="([\d.]+)"', head.group(0)) if head else None
    if not (w and h):
        return 1.0
    return fit(float(w.group(1)) / px, float(h.group(1)) / px) / px


def to_svg(sc: Scene, notes: list[str] | None = None, clip=None, px: float | None = None, claims=None,
           page: dict | None = None) -> str:
    """`claims` (a claims.Claims) draws the engine's map under the
    drawing: what each cell is taken by, so a clear-looking spot that the
    placer refuses shows its owner. Faint, and only what is claimed.
    `page` (kicad_in.page): the whole paper, its frame and title cell and
    the sheet's free text (the blocks' names), as the KiCad export prints
    them; the picture beside the design showed a crop of the ink with no
    names, and not the page the author would print."""
    PX = px or 5.0
    if page is not None and clip is None:
        clip = (0.0, -page["paper"][2], page["paper"][1], 0.0)
    xs, ys = [], []
    for it in sc.items:
        for s in it.segs:
            xs += [s[0], s[2]]; ys += [s[1], s[3]]
        for p in it.pins:
            xs += [p[0], p[2]]; ys += [p[1], p[3]]
        for t in it.texts:
            b = t.bbox(); xs += [b[0], b[2]]; ys += [b[1], b[3]]
    for _, pts in sc.wires:
        for x, y in pts:
            xs.append(x); ys.append(y)
    if not xs:
        xs, ys = [0, 10], [0, 10]
    m = 8.0
    x0, x1, y0, y1 = min(xs) - m, max(xs) + m, min(ys) - m, max(ys) + m
    if clip:
        x0, y0, x1, y1 = clip
    fs = max(11 * PX / 5.0, (x1 - x0) * PX / 110)                  # report text legible at sheet scale
    band = fs * 1.25 * (len(notes) + 1) if notes else 0.0
    W, H = (x1 - x0) * PX, (y1 - y0) * PX + band
    # the distance from the window's edge is rounded to the file's 0.1 um
    # before it is scaled: a tile's window sits where the sheet frame puts
    # the block, and a frame that moved (another block grown) left the same
    # drawing at a float a hair either side of a .x5, so a pin number's x
    # printed 133.4 one build and 133.3 the next. The faders' tile hashed
    # two ways on one picture and beat the board's gate on every build
    X = lambda x: round(x - x0, 4) * PX
    Y = lambda y: round(y1 - y, 4) * PX
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}" font-family="Helvetica, Arial, sans-serif">',
         f'<rect width="100%" height="100%" fill="white"/>',
         f'<text x="6" y="14" font-size="11" fill="#666">{escape(sc.title)}</text>']
    # grid
    g = 2.54
    gx = int(x0 // g) * g
    while gx < x1:
        o.append(f'<line x1="{X(gx):.1f}" y1="0" x2="{X(gx):.1f}" y2="{H:.0f}" stroke="#eef" stroke-width="0.5"/>'); gx += g
    gy = int(y0 // g) * g
    while gy < y1:
        o.append(f'<line x1="0" y1="{Y(gy):.1f}" x2="{W:.0f}" y2="{Y(gy):.1f}" stroke="#eef" stroke-width="0.5"/>'); gy += g
    if claims is not None:
        o += claims_svg(claims, (x0, y0, x1, y1), X, Y, PX)
    if page is not None:
        o += _page_svg(page, X, Y, PX)
    def shown(bx0, by0, bx1, by1) -> bool:
        # a window draws only what it can see, so ink() counts the window
        # and not the sheet (a blank tile counted the whole sheet and passed)
        return not clip or (bx1 >= x0 and bx0 <= x1 and by1 >= y0 and by0 <= y1)
    from .scene import item_bbox
    for net, pts in sc.wires:
        if not shown(min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)):
            continue
        d = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts)
        o.append(f'<polyline points="{d}" fill="none" stroke="#1a5fb4" stroke-width="1.6"><title>{escape(net)}</title></polyline>')
    for jx, jy, net in junctions(sc):
        if shown(jx, jy, jx, jy):
            o.append(f'<circle cx="{X(jx):.1f}" cy="{Y(jy):.1f}" r="{max(2.2, JUNCTION_DOT / 2 * PX):.1f}" fill="#1a5fb4"><title>{escape(net)}</title></circle>')
    for it in sc.items:
        if not shown(*item_bbox(it)):
            continue
        col = "#7a3e00" if it.kind == "port" else "#8b0000"
        for x1_, y1_, x2_, y2_ in it.segs:
            o.append(f'<line x1="{X(x1_):.1f}" y1="{Y(y1_):.1f}" x2="{X(x2_):.1f}" y2="{Y(y2_):.1f}" stroke="{col}" stroke-width="1.4"/>')
        for cx, cy, r in it.circles:
            # a circle no wider than KiCad's 0.254 mm stroke is a dot there,
            # the stroke filling it: PESD5V0S2BT's common node read as a ring
            # here and a solid dot in KiCad (gpio-in-lv)
            fill = col if r <= KICAD_STROKE + 1e-6 else "none"
            o.append(f'<circle cx="{X(cx):.1f}" cy="{Y(cy):.1f}" r="{r * PX:.1f}" fill="{fill}" stroke="{col}" stroke-width="1.4"/>')
        for ax, ay, bx, by, r, large, sweep in it.arcs:
            # the flags are the part record's, which are SVG's in a Y-down frame, and
            # this picture is Y-down too (Y flips the sheet's Y-up back): the
            # sweep goes over as it is. Turned over, every inductor's humps,
            # relay coil and electrolytic's curved plate bent the wrong way
            # against KiCad's own drawing of the same symbol
            o.append(f'<path d="M{X(ax):.1f},{Y(ay):.1f} A{r * PX:.1f},{r * PX:.1f} 0 {int(large)} {int(sweep)} {X(bx):.1f},{Y(by):.1f}" fill="none" stroke="{col}" stroke-width="1.4"/>')
        for bx, by, tx, ty in it.pins:
            o.append(f'<line x1="{X(bx):.1f}" y1="{Y(by):.1f}" x2="{X(tx):.1f}" y2="{Y(ty):.1f}" stroke="{col}" stroke-width="1.2"/>')
            o.append(f'<circle cx="{X(tx):.1f}" cy="{Y(ty):.1f}" r="1.6" fill="{col}"/>')
        for t in it.texts:
            anchor = {"middle": "middle", "start": "start", "end": "end"}[t.anchor]
            rot = f' transform="rotate(-{t.angle:g} {X(t.x):.1f} {Y(t.y):.1f})"' if getattr(t, "angle", 0.0) else ""
            # a flag's direction, which KiCad draws as the label's shape and this picture does not: on its name, for
            # the tile's hash (review.FLAG_SHAPE). A plain box says passive: a hash with none was filed before 12/28
            fsh = getattr(it, "flag_shape", "")
            shape_attr = f' data-shape="{escape(fsh)}"' if it.kind == "port" and fsh else ""
            o.append(f'<text x="{X(t.x):.1f}" y="{Y(t.y) + t.h * PX * 0.35:.1f}" font-size="{t.h * PX:.1f}" text-anchor="{anchor}" fill="#111"{rot}{shape_attr}>{escape(t.s)}</text>')
    if notes:
        y = H - band + fs * 1.2
        o.append(f'<rect x="0" y="{H - band:.0f}" width="100%" height="{band:.0f}" fill="#fff4f4"/>')
        for n in notes:
            o.append(f'<text x="{fs:.0f}" y="{y:.0f}" font-size="{fs:.1f}" fill="#b00">{escape(n)}</text>'); y += fs * 1.25
    o.append("</svg>")
    return "\n".join(o)


def junctions(sc: Scene) -> list[tuple[float, float, str]]:
    """Points where three or more arms of one net meet, a part's pin tip
    counting as one (the writer counts the same, geom.junctions).
    Two wires of different nets that cross meet no arms and get no dot,
    which is the whole point: a crossing and a node look alike on paper
    otherwise."""
    from collections import defaultdict
    per_net = defaultdict(list)
    tips = {(round(tx, 3), round(ty, 3)) for it in sc.items if it.kind != "port" for _bx, _by, tx, ty in it.pins}
    for net, pts in sc.wires:
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            if (ax, ay) != (bx, by):
                per_net[net].append((ax, ay, bx, by))
    def on_span(px, py, ax, ay, bx, by) -> bool:
        # strictly inside an axis-aligned segment
        if abs(ay - by) < 1e-6 and abs(py - ay) < 1e-6:
            return min(ax, bx) + 1e-6 < px < max(ax, bx) - 1e-6
        if abs(ax - bx) < 1e-6 and abs(px - ax) < 1e-6:
            return min(ay, by) + 1e-6 < py < max(ay, by) - 1e-6
        return False
    out = []
    for net, segs in per_net.items():
        seen = set()
        for ax, ay, bx, by in segs:
            for px, py in ((ax, ay), (bx, by)):
                key = (round(px, 3), round(py, 3))
                if key in seen:
                    continue
                seen.add(key)
                # arms by direction: two wires leaving a point along one
                # span are one arm drawn twice (a flag's run laid over the
                # wire to its tee put a dot on lt3092-remote-temp's R1.2)
                ways = set()
                for cx, cy, dx, dy in segs:
                    for (ux, uy), (vx, vy) in (((cx, cy), (dx, dy)), ((dx, dy), (cx, cy))):
                        if abs(px - ux) < 1e-6 and abs(py - uy) < 1e-6:
                            ways.add(((round(vx - ux, 3) > 0) - (round(vx - ux, 3) < 0),
                                      (round(vy - uy, 3) > 0) - (round(vy - uy, 3) < 0)))
                    if on_span(px, py, cx, cy, dx, dy):
                        ways.update(((1, 0), (-1, 0)) if abs(cy - dy) < 1e-6 else ((0, 1), (0, -1)))
                arms = len(ways) + (1 if key in tips else 0)
                if arms >= 3:
                    out.append((px, py, net))
    return out


# what a cell is, by colour: a part's claim grey, a port's amber, a pin's
# lane green, a feedback loop's path blue, a tip a ring. One fill per
# kind, faint enough to read through.
CLAIM_FILL = {"part": "#000000", "port": "#c98a00", "lane": "#00a070", "loop": "#1a5fb4"}
CLAIM_OPACITY = {"part": 0.07, "port": 0.12, "lane": 0.10, "loop": 0.10}


def claims_svg(cl, box, X, Y, PX) -> list[str]:
    """One faint rect per claimed cell inside `box` (sheet mm), the owner
    in a <title> for hover. Lanes are drawn only where nothing owns the
    cell, as the engine reads them."""
    from .claims import CELL, cell_of
    x0, y0, x1, y1 = box
    c0, c1 = cell_of(x0, y0), cell_of(x1, y1)
    out = ['<g class="claims">']
    half = CELL / 2
    def rect(c, kind, title):
        cx, cy = c[0] * CELL, c[1] * CELL
        out.append(f'<rect x="{X(cx - half):.1f}" y="{Y(cy + half):.1f}" width="{CELL * PX:.1f}" height="{CELL * PX:.1f}" '
                   f'fill="{CLAIM_FILL[kind]}" fill-opacity="{CLAIM_OPACITY[kind]}"><title>{escape(title)}</title></rect>')
    for c, owner in cl.owner.items():
        if c0[0] <= c[0] <= c1[0] and c0[1] <= c[1] <= c1[1]:
            rect(c, "port" if owner.startswith("PORT") else "part", owner)
    for c, owner in cl.lanes.items():
        if c0[0] <= c[0] <= c1[0] and c0[1] <= c[1] <= c1[1] and c not in cl.owner:
            rect(c, "lane", f"lane {owner}")
    for c, owner in cl.loops.items():
        if c0[0] <= c[0] <= c1[0] and c0[1] <= c[1] <= c1[1] and c not in cl.owner:
            rect(c, "loop", f"loop {owner}")
    for c, owner in cl.tips.items():
        if c0[0] <= c[0] <= c1[0] and c0[1] <= c[1] <= c1[1]:
            cx, cy = c[0] * CELL, c[1] * CELL
            net = cl.tip_net.get(c)
            out.append(f'<circle cx="{X(cx):.1f}" cy="{Y(cy):.1f}" r="{half * PX:.1f}" fill="none" stroke="#000" stroke-opacity="0.18" '
                       f'stroke-width="1"><title>tip {escape(owner)}{" " + escape(net) if net else ""}</title></circle>')
    out.append("</g>")
    return out


def footprint_svg(comp, px: float = 20.0) -> str:
    """Pads as boxes or circles, outline lines, pin 1 filled. Footprint
    coordinates are part units scaled to mm like the symbol."""
    from .model import S
    fp = comp.footprint
    xs, ys = [], []
    def rect(x, y, w, h):
        xs.extend([x - w / 2, x + w / 2]); ys.extend([y - h / 2, y + h / 2])
    for p in fp.pads:
        rect(p.x * S, -p.y * S, max(p.width * S, 0.3), max(p.height * S, 0.3))
    for ln in getattr(fp, "lines", []) or []:
        xs.extend([ln.x1 * S, ln.x2 * S]); ys.extend([-ln.y1 * S, -ln.y2 * S])
    if not xs:
        xs, ys = [-2, 2], [-2, 2]
    m = 1.5
    x0, x1, y0, y1 = min(xs) - m, max(xs) + m, min(ys) - m, max(ys) + m
    W, H = (x1 - x0) * px, (y1 - y0) * px
    X = lambda x: (x - x0) * px
    Y = lambda y: (y1 - y) * px
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}" font-family="Helvetica, Arial, sans-serif">',
         '<rect width="100%" height="100%" fill="white"/>',
         f'<text x="6" y="14" font-size="11" fill="#666">{escape(comp.mpn or "")} {escape(comp.package or "")}</text>']
    for ln in getattr(fp, "lines", []) or []:
        o.append(f'<line x1="{X(ln.x1 * S):.1f}" y1="{Y(-ln.y1 * S):.1f}" x2="{X(ln.x2 * S):.1f}" y2="{Y(-ln.y2 * S):.1f}" stroke="#c8a200" stroke-width="1.5"/>')
    for i, p in enumerate(fp.pads):
        cx, cy, w, h = X(p.x * S), Y(-p.y * S), max(p.width * S, 0.3) * px, max(p.height * S, 0.3) * px
        fill = "#b03030" if p.number == "1" else "#d9d9d9"
        if getattr(p, "shape", "") == "circle":
            o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{max(w, h) / 2:.1f}" fill="{fill}" stroke="#444"/>')
        else:
            o.append(f'<rect x="{cx - w / 2:.1f}" y="{cy - h / 2:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{fill}" stroke="#444"/>')
        o.append(f'<text x="{cx:.1f}" y="{cy + 4:.1f}" font-size="10" text-anchor="middle" fill="#111">{escape(p.number)}</text>')
    o.append("</svg>")
    return "\n".join(o)


BANNER_ID = "unreviewed"


def stamp(svg: str, text: str) -> str:
    """Burn a banner onto a rendered drawing: the sheet or a tile that
    nobody has looked at says so on its own face, in every copy,
    screenshot and page it ends up in. The banner goes in a band added
    below the drawing, so it covers none of it (svf run 5: across the
    top it hid R6 and its +3V3). `unstamp` takes the band off again,
    byte for byte, and `review.tile_hash` hashes the drawing without it,
    so the banner never changes what the review is bound to."""
    svg = unstamp(svg)
    head = re.search(r"<svg[^>]*>", svg)
    if not head:
        return svg
    tag = head.group(0)
    m = re.search(r' width="(\d+(?:\.\d+)?)"', tag)
    W = int(float(m.group(1))) if m else 600
    m = re.search(r' height="(\d+(?:\.\d+)?)"', tag)
    H = m.group(1) if m else None
    vb = re.search(r' viewBox="([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)"', tag)
    fs = max(14, W // 28)
    band = int(fs * 1.9)
    if H is None or not vb:
        y0, grown = 0.0, tag                                # no size to grow: across the top, as before
    else:
        vy, vh = float(vb.group(2)), float(vb.group(4))
        y0 = vy + vh
        grown = tag.replace(f' height="{H}"', f' height="{float(H) + band:g}"', 1)
        grown = grown.replace(vb.group(0), f' viewBox="{vb.group(1)} {vb.group(2)} {vb.group(3)} {vh + band:g}"', 1)
    g = (f'<g id="{BANNER_ID}" data-svg="{escape(tag, {chr(34): "&quot;"})}">'
         f'<rect x="0" y="{y0:g}" width="100%" height="{band}" fill="#b00" fill-opacity="0.92"/>'
         f'<text x="{fs // 2}" y="{y0 + fs * 1.3:g}" font-size="{fs}" font-weight="bold" fill="#fff">{escape(text)}</text></g>')
    return svg.replace(tag, grown, 1).replace("</svg>", g + "</svg>", 1)


def unstamp(svg: str) -> str:
    m = re.search(rf'<g id="{BANNER_ID}"(?: data-svg="([^"]*)")?>.*?</g>', svg, flags=re.S)
    if not m:
        return svg
    svg = svg[:m.start()] + svg[m.end():]
    if m.group(1) is not None:
        from html import unescape
        svg = re.sub(r"<svg[^>]*>", lambda _: unescape(m.group(1)), svg, count=1)
    return svg


INK = ("#8b0000", "#7a3e00", "#1a5fb4")     # part, port, wire strokes


def ink(svg: str) -> int:
    """How many drawn part, port and wire primitives a tile carries.
    Zero is a window onto nothing: the tile is blank and the build
    fails on it (every tile went white when the sheet offset
    moved the file and the windows did not, and nobody looked)."""
    return sum(svg.count(f'stroke="{c}"') + svg.count(f'fill="{c}"') for c in INK)


PAGE_INK = "#7a1f1f"        # the frame, as KiCad's page border
NAME_INK = "#0b2a7a"        # free text, as KiCad's


def _page_svg(page: dict, X, Y, PX) -> list[str]:
    """The paper's frame ten mm in, its title cell in the corner, and the
    sheet's free text (sheet mm, y down; the scene's y is the sheet's negated)."""
    _, w, h = page["paper"]
    o = [f'<rect x="{X(10):.1f}" y="{Y(-10):.1f}" width="{(w - 20) * PX:.1f}" height="{(h - 20) * PX:.1f}" '
         f'fill="none" stroke="{PAGE_INK}" stroke-width="{0.25 * PX:.1f}"/>']
    cw, ch = 110.0, 32.0
    cx, cy = w - 10 - cw, h - 10 - ch
    o.append(f'<rect x="{X(cx):.1f}" y="{Y(-cy):.1f}" width="{cw * PX:.1f}" height="{ch * PX:.1f}" '
             f'fill="none" stroke="{PAGE_INK}" stroke-width="{0.25 * PX:.1f}"/>')
    o.append(f'<text x="{X(cx + 3):.1f}" y="{Y(-(cy + ch - 12)):.1f}" font-size="{3.0 * PX:.1f}" font-weight="bold" '
             f'font-style="italic" fill="{PAGE_INK}">Title: {escape(page.get("title") or "")}</text>')
    o.append(f'<text x="{X(cx + 3):.1f}" y="{Y(-(cy + ch - 5)):.1f}" font-size="{1.8 * PX:.1f}" fill="{PAGE_INK}">'
             f'Size: {escape(page["paper"][0])}</text>')
    for x, y, t, size, bold in page.get("texts") or []:
        wt = ' font-weight="bold"' if bold else ""
        o.append(f'<text x="{X(x):.1f}" y="{Y(-y):.1f}" font-size="{size * 1.15 * PX:.1f}"{wt} fill="{NAME_INK}">{escape(t)}</text>')
    return o
