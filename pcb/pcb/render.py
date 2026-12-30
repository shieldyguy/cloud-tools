# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""SVG of a window onto a Board. Board mm -> px at PX per mm, board frame Y up."""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

from .board import Board, Component, Shape

# top copper red, bottom blue, silk yellow-ish
COPPER = {"Top": "#c8321e", "Bottom": "#1e5fc8", "Both": "#8a6d1e"}
# inner layers by Board copper id (In1.Cu 2, In2.Cu 3...), KiCad's own hues darkened for white paper
INNER = {2: "#b09000", 3: "#b000b0", 4: "#00a0a0", 5: "#708000"}


def _cu(lay: int) -> str:
    return COPPER["Top"] if lay == 0 else COPPER["Bottom"] if lay == 1 else INNER.get(lay, "#666")
# silk: a dark teal for the top, a warm grey-brown for the back, apart from every copper's hue
# (In1.Cu's ochre was the silk's own colour until 12/13) and from the courtyard's magenta
SILK = {"TopSilk": "#00695c", "BottomSilk": "#8d6e63"}
GHOST = "#ccc"
LAYER = {"Top Silk": SILK["TopSilk"], "Bottom Silk": SILK["BottomSilk"], "Top Assy": "#888", "Bottom Assy": "#99a",
         "Top Outline": "#d08040", "Bottom Outline": "#4080d0", "Top Courtyard": "#c0c", "Bottom Courtyard": "#80c",
         "Top Paste": "#aaa", "Bottom Paste": "#aaa", "Top Mask": "#ccc", "Bottom Mask": "#ccc",
         "Route Keepout": "#e00", "Placement Keepout": "#e00", "Board Cutout": "#000"}
LAYER.update({k.replace(" ", ""): v for k, v in list(LAYER.items())})     # the KiCad loader's names have no space (TopSilk, TopCourtyard)
HIDDEN = {"Top Paste", "Bottom Paste", "Top Mask", "Bottom Mask", "Top Terminals", "Bottom Terminals", "F.Paste", "B.Paste", "F.Mask", "B.Mask"}


def _arc_points(a, m, b, n=24):
    """Points along the circle through a, m, b from a to b via m."""
    ax, ay = a; mx, my = m; bx, by = b
    d = 2 * (ax * (my - by) + mx * (by - ay) + bx * (ay - my))
    if abs(d) < 1e-9:
        return [a, m, b]
    ux = ((ax * ax + ay * ay) * (my - by) + (mx * mx + my * my) * (by - ay) + (bx * bx + by * by) * (ay - my)) / d
    uy = ((ax * ax + ay * ay) * (bx - mx) + (mx * mx + my * my) * (ax - bx) + (bx * bx + by * by) * (mx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    t0, tm, t1 = (math.atan2(y - uy, x - ux) for x, y in (a, m, b))
    def ccw(t):                       # sweep from t0 to t going one way
        return (t - t0) % (2 * math.pi)
    sweep = ccw(t1)
    if ccw(tm) > sweep:               # m is not on the short way round: go the other way
        sweep = sweep - 2 * math.pi
    return [(ux + r * math.cos(t0 + sweep * i / n), uy + r * math.sin(t0 + sweep * i / n)) for i in range(n + 1)]


def _shape_svg(s: Shape, X, Y, PX, col, default_w=0.15, fill_alpha=0.25) -> str:
    w = max(0.6, (s.width or default_w) * PX)
    P = s.points
    if s.type == "Line" and len(P) >= 2:
        return f'<line x1="{X(P[0][0]):.1f}" y1="{Y(P[0][1]):.1f}" x2="{X(P[1][0]):.1f}" y2="{Y(P[1][1]):.1f}" stroke="{col}" stroke-width="{w:.1f}" stroke-linecap="round"/>'
    if s.type == "Arc" and len(P) >= 3:
        # the KiCad loader gives an arc as its chord points already (9 of them): through every one;
        # three are start, mid, end. Through the first three alone a silk arc came out a quarter long
        d = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in (_arc_points(P[0], P[1], P[2]) if len(P) == 3 else P))
        return f'<polyline points="{d}" fill="none" stroke="{col}" stroke-width="{w:.1f}"/>'
    if s.type in ("Rectangle", "FillRect", "Obround", "FillObround") and len(P) >= 2:
        x0, x1 = sorted((P[0][0], P[1][0])); y0, y1 = sorted((P[0][1], P[1][1]))
        fill = col if s.type.startswith("Fill") else "none"
        rx = min(x1 - x0, y1 - y0) * PX / 2 if "Obround" in s.type else 0
        return (f'<rect x="{X(x0):.1f}" y="{Y(y1):.1f}" width="{(x1 - x0) * PX:.1f}" height="{(y1 - y0) * PX:.1f}" rx="{rx:.1f}" '
                f'fill="{fill}" fill-opacity="{fill_alpha}" stroke="{col}" stroke-width="{w:.1f}"/>')
    if s.type in ("Polyline", "Polygon") and len(P) >= 2:
        d = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in P)
        tag = "polygon" if s.type == "Polygon" else "polyline"
        return f'<{tag} points="{d}" fill="none" stroke="{col}" stroke-width="{w:.1f}"/>'
    if s.type == "Text" and P:
        return f'<text x="{X(P[0][0]):.1f}" y="{Y(P[0][1]):.1f}" font-size="{max(6, s.size * PX):.1f}" fill="{col}" text-anchor="middle">{escape(s.text)}</text>'
    return ""


def _pad_svg(p, X, Y, PX, ghost: bool = False, colour: str | None = None, ring: bool = False, solid: str | None = None) -> str:
    """colour: the pad's net colour (look --nets, --ground) in place of its side's copper, a touch stronger;
    ring: a dark edge, the palette's second lap (net_colours); solid: an opaque fill (the plain picture's)."""
    st = p.style
    col = "#bbb" if ghost else colour or solid or COPPER[p.side]
    cx, cy = X(p.x), Y(p.y)
    rot = f' transform="rotate({-math.degrees(p.angle):.2f} {cx:.1f} {cy:.1f})"'
    w, h = st.width * PX, st.height * PX
    op = 0.35 if ghost else 0.7 if colour else 1 if solid else 0.55
    if ring and not ghost:
        op = f'{op}" stroke="#222" stroke-width="1.5'
    o = []
    if st.shape == "Ellipse" or st.shape == "Fiducial":
        o.append(f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{w / 2:.1f}" ry="{(h or w) / 2:.1f}" fill="{col}" fill-opacity="{op}"{rot}/>')
    elif st.shape == "Polygon" and st.points:
        pts = " ".join(f"{cx + x * PX:.1f},{cy + y * PX:.1f}" for x, y in st.points)
        o.append(f'<polygon points="{pts}" fill="{col}" fill-opacity="{op}"{rot}/>')
    else:
        rx = min(w, h) / 2 if st.shape == "Obround" else st.corner * PX
        o.append(f'<rect x="{cx - w / 2:.1f}" y="{cy - h / 2:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" fill="{col}" fill-opacity="{op}"{rot}/>')
    if st.through and st.hole > 0:
        o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{st.hole * PX / 2:.1f}" fill="white" stroke="#555" stroke-width="0.6"/>')
    return "\n".join(o)


# look --nets: twelve hues at the copper's own weight, far apart round the wheel, dark enough on white
# for a pad number to sit on with a halo; ground is flat mid grey. No red: a pad no net colours keeps
# the top copper's red, and +3V3 in that red read as "U1's unused pins are on +3V3" (ch32-hands)
NET_COLOURS = ["#e07000", "#a08c00", "#5a9a10", "#109a50", "#0a9a9a", "#1e8fc8",
               "#1e3fc8", "#6a2ec8", "#a81ec8", "#d0208f", "#8a5a2a", "#3d5266"]
GROUND = "#8c8c8c"
# look --lit: one strong colour per lit net, in the order asked, each named so the printed line and the
# key agree; past six the colours go round again. Everything not lit is one of the greys of LIT_GHOST:
# the near copper (the top, or the layer drawn alone) a step darker than the far (the bottom under the
# top), tracks a step darker than the pads they cross, so the rest still reads as a board
LIT = [("#d81414", "red"), ("#1450d2", "blue"), ("#0a8f3c", "green"), ("#e07a00", "orange"), ("#8a1ec8", "purple"), ("#00909a", "teal")]
LIT_GHOST = {"pad": "#e2e2e2", "track": "#c8c8c8", "far pad": "#f0f0f0", "far track": "#e0e0e0", "inner": "#d6d6d6",
             "via": "#bcbcbc", "pour": "#b0b0b0", "silk": "#d2d2d2", "ref": "#8c8c8c", "ratline": "#d4d4d4", "label": "#a4a4a4"}
LIT_FAR = 0.5          # a lit net's bottom copper under the top: the same hue, pale; its inner copper between
LIT_INNER = 0.7


def lit_colours(nets: list[int]) -> dict[int, tuple[str, str]]:
    """{net: (colour, its name)} for look --lit, in the order asked."""
    out: dict[int, tuple[str, str]] = {}
    for n in nets:
        if n not in out:
            out[n] = LIT[len(out) % len(LIT)]
    return out


def net_colours(b: Board, mode: str | None) -> tuple[dict[int, str], list[tuple[str, str]]]:
    """({net: colour}, legend [(name, colour)]) for look --nets ("nets") or --ground ("ground").
    Ground nets (tuck.is_ground) grey either way. --nets: every other net with two pads or more takes
    NET_COLOURS in net-name order, so one board's net keeps its colour on every look; past twelve the
    palette goes round again with a mark (LAPS: pads ringed dark, ratlines dashed), so +3V3 and the
    thirteenth net share a hue but not a look. A net of one pad joins nothing and is left as today.
    The legend's colour for a net on a later lap is "COLOUR|LAP"; split it with _lap."""
    if not mode:
        return {}, []
    from .tuck import is_ground
    pads: dict[int, int] = {}
    for c in b.components:
        for p in c.pads:
            if p.net >= 0:
                pads[p.net] = pads.get(p.net, 0) + 1
    names = {n: b.nets.get(n, "") for n in set(pads) | {t.net for t in b.traces}}
    col = {n: GROUND for n, name in names.items() if name and is_ground(name)}
    legend = []
    if mode == "nets":
        live = sorted((name, n) for n, name in names.items() if name and n not in col and pads.get(n, 0) >= 2)
        for k, (name, n) in enumerate(live):
            lap = k // len(NET_COLOURS)
            col[n] = NET_COLOURS[k % len(NET_COLOURS)] + (f"|{lap}" if lap else "")
            legend.append((name, col[n]))
    return col, legend


# a later lap's mark: (ratline dash, pad ring); the third lap and on are dotted
LAPS = {1: ("7 4", True), 2: ("2 3", True)}


def _lap(c: str | None) -> tuple[str | None, int]:
    if not c or "|" not in c:
        return c, 0
    h, n = c.split("|")
    return h, min(int(n), 2)


def _legend_svg(legend: list[tuple[str, str]], x: float, top: float, height: float, fs: float, head: str = "nets",
                op: float = 0.7) -> tuple[list[str], float]:
    """The --nets key in the right margin: a swatch and the name per net, columns as the height allows.
    (svg, width the margin needs)."""
    if not legend:
        return [], 0.0
    row = fs * 1.4
    per = max(1, int((height - top) // row))
    colw = fs * 1.6 + fs * 0.62 * max(len(n) for n, _ in legend) + fs
    o = [f'<g class="legend"><text x="{x:.1f}" y="{top - fs * 0.5:.1f}" font-size="{fs:.1f}" font-weight="bold" fill="#444">{head}</text>']
    for k, (name, col) in enumerate(legend):
        cx, cy = x + (k // per) * colw, top + (k % per) * row
        col, lap = _lap(col)
        ring = ' stroke="#222" stroke-width="1.5"' if lap else ""
        o.append(f'<g data-legend="{escape(name)}"><rect x="{cx:.1f}" y="{cy:.1f}" width="{fs:.1f}" height="{fs:.1f}" fill="{col}" fill-opacity="{op:g}"{ring}/>'
                 f'<text x="{cx + fs * 1.4:.1f}" y="{cy + fs * 0.85:.1f}" font-size="{fs:.1f}" fill="{col}">{escape(name)}</text></g>')
    o.append("</g>")
    return o, colw * ((len(legend) - 1) // per + 1) + fs


_BLOCK_COLOURS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6",
                  "#9a6324", "#469990", "#800000", "#808000", "#000075", "#bfef45", "#fabed4"]


def _block_overlay(b: Board, blocks: dict[str, list[str]], X, Y, PX) -> list[str]:
    """Each block's parts filled in its colour, the box around all of them dashed, its name on the box."""
    by_ref = {c.ref: c for c in b.components}
    o = []
    for k, (name, refs) in enumerate(sorted(blocks.items())):
        col = _BLOCK_COLOURS[k % len(_BLOCK_COLOURS)]
        boxes = [by_ref[r].bbox() for r in refs if r in by_ref]
        if not boxes:
            continue
        for bx0, by0, bx1, by1 in boxes:
            o.append(f'<rect x="{X(bx0):.1f}" y="{Y(by1):.1f}" width="{(bx1 - bx0) * PX:.1f}" height="{(by1 - by0) * PX:.1f}" '
                     f'fill="{col}" fill-opacity="0.35" stroke="{col}" stroke-width="1"/>')
        hx0, hy0 = min(q[0] for q in boxes), min(q[1] for q in boxes)
        hx1, hy1 = max(q[2] for q in boxes), max(q[3] for q in boxes)
        o.append(f'<rect x="{X(hx0):.1f}" y="{Y(hy1):.1f}" width="{(hx1 - hx0) * PX:.1f}" height="{(hy1 - hy0) * PX:.1f}" '
                 f'fill="none" stroke="{col}" stroke-width="2" stroke-dasharray="8,4"/>')
        fs = max(10.0, min(28.0, 1.6 * PX))
        o.append(f'<text x="{X(hx0) + 2:.1f}" y="{Y(hy1) - 4:.1f}" font-size="{fs:.1f}" font-weight="bold" fill="{col}" '
                 f'stroke="white" stroke-width="3" paint-order="stroke">{escape(name)}</text>')
    return o


def _fill_edge_path(f: list, X, Y) -> str:
    """A filled polygon's true edges as an SVG path: its outer boundary and its holes' edges, without
    the slits. KiCad stores a pour with holes as one fractured outline, a zero-width cut running
    out to each hole and back along the same line; stroking the polygon drew every cut as a line
    (dock-h503's +3V3 plane on In2.Cu: 1340 cuts, the whole board ruled in thin purple lines).
    An edge whose reverse is also an edge of the polygon is a cut, and is left out."""
    key = lambda q: (round(q[0], 4), round(q[1], 4))
    n = len(f)
    edges = {(key(f[i - 1]), key(f[i])) for i in range(n)}
    runs, run = [], []
    for i in range(n):
        a, c = f[i - 1], f[i]
        if (key(c), key(a)) in edges or key(a) == key(c):
            if len(run) > 1:
                runs.append(run)
            run = []
            continue
        if not run:
            run = [a]
        run.append(c)
    if len(run) > 1:
        if runs and runs[0][0] == run[-1]:         # the walk began mid-run: join its two halves
            runs[0] = run + runs[0][1:]
        else:
            runs.append(run)
    return " ".join("M" + " L".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in r) for r in runs)


# Helvetica's cap height per em: a KiCad text's size is its glyph height
_CAP = 0.717


def _silk_text_svg(t, X, Y, PX, col: str, halo: bool = True) -> str:
    """One silk text (board.SilkText) at its real anchor, height, width and angle, as the fab prints
    it: the glyphs stretched to KiCad's own width for the text, a back-side text mirrored as seen
    from the top. A white halo keeps it legible over copper, as real silk sits on the mask."""
    cap = t.size * PX
    fs = cap / _CAP
    anchor = {"left": "start", "right": "end"}.get(t.justify, "middle")
    ink = max(0.0, t.width - t.thickness) * PX
    fit = f' textLength="{ink:.1f}" lengthAdjust="spacingAndGlyphs"' if ink > 1 else ""
    bold = ' font-weight="bold"' if t.size and t.thickness / t.size >= 0.2 else ""
    flip = " scale(-1 1)" if t.mirror else ""
    hl = (f' stroke="white" stroke-width="{max(1.2, min(3.0, cap * 0.25)):.1f}" stroke-opacity="0.85" paint-order="stroke"'
          if halo else "")
    return (f'<text class="silk" transform="translate({X(t.x):.1f} {Y(t.y):.1f}) rotate({-t.angle:.1f}){flip}" x="0" y="{cap / 2:.1f}" '
            f'font-size="{fs:.1f}" fill="{col}" text-anchor="{anchor}"{fit}{bold}{hl}>{escape(t.text)}</text>')


def _in(poly, x: float, y: float) -> bool:
    """Even-odd, where._inside's answer, from the polygon's edges kept by height (route.PolyIndex): a
    plane's fill is thousands of points and every pad, track end and via of its net asks it."""
    from .route import poly_index
    return poly_index(poly).inside(x, y)


def _pour_touches(p, fills: list) -> bool:
    """Does a pour's filled copper reach the pad: its centre (a solid connection) or a point just past
    the middle of each edge, where a thermal spoke lands."""
    hw, hh = p.style.width / 2 + 0.05, (p.style.height or p.style.width) / 2 + 0.05
    ca, sa = math.cos(p.angle), math.sin(p.angle)
    pts = [(p.x, p.y)] + [(p.x + u * ca - v * sa, p.y + u * sa + v * ca) for u, v in ((hw, 0), (-hw, 0), (0, hh), (0, -hh))]
    return any(_in(f, x, y) for f in fills if len(f) > 2 for x, y in pts)


def _fills_meet(a: list, c: list) -> bool:
    """Do two pours' fills overlap: a vertex of one inside the other."""
    return any(_in(g, x, y) for f in a if len(f) > 2 for g in c if len(g) > 2 for x, y in f) or \
        any(_in(f, x, y) for f in a if len(f) > 2 for g in c if len(g) > 2 for x, y in g)


def open_ratlines(b: Board, only: set[int] | None = None, box: tuple | None = None) -> list[tuple[int, tuple[float, float], tuple[float, float]]]:
    """(net, pad point, pad point) for each connection still open: a minimum spanning tree per net over
    its pads, with pads already joined by copper (tracks, vias, a filled pour) counted as one. The
    copper groups are pcb wire's (_NetCopper's union-find). io-mcp23017 and summer: a ratline
    drawn over copper that joined the pads read to the copper eye as an open, "R3's pads are swapped".
    `only`: those nets alone, and a picture drawn from this board after draws theirs alone (pcb reroute:
    the nets it laid).
    `box` (x0, y0, x1, y1): the nets with a pad box that meets it, each whole. A net's connections lie
    between its pads, so no connection of any other net has a point in the box: every line a picture of
    that window shows is here, as the whole board's list has it."""
    key = _copper_key(b)
    memo = getattr(b, "_open_ratlines", None)
    if memo is not None and memo[0] == key and (memo[2] is None or memo[2] == box):
        return list(memo[1])                      # a look and its lines ask once (0.75 s on dock-h503)
    out = _open_ratlines(b, only, box)
    try:
        b._open_ratlines = (key, out, box)
    except AttributeError:
        pass
    return list(out)


def _copper_key(b: Board) -> tuple:
    """Everything open_ratlines reads, itself and not a count of it: every track's points, every pour's
    fill, every pad. A track moved in place leaves the counts as they were, and a key of counts gave it
    the ratlines of where it had been (a track 1 mm off a pad read as joined)."""
    return (tuple((t.net, tuple(t.points)) for t in b.traces),
            tuple((q.net, q.layer, tuple(tuple(f) for f in q.fills or ())) for q in b.pours),
            tuple((c.ref, p.number, p.net, p.x, p.y, p.angle, p.side, p.style) for c in b.components for p in c.pads))


def _open_ratlines(b: Board, only: set[int] | None = None, box: tuple | None = None) -> list:
    from .cli import _NetCopper
    by_net: dict[int, list] = {}
    for c in b.components:
        for p in c.pads:
            if p.net >= 0 and (only is None or p.net in only):
                by_net.setdefault(p.net, []).append((f"{c.ref}.{p.number}", p))
    if box is not None:
        meets = lambda pads: (min(p.x for _n, p in pads) <= box[2] and max(p.x for _n, p in pads) >= box[0]
                              and min(p.y for _n, p in pads) <= box[3] and max(p.y for _n, p in pads) >= box[1])
        by_net = {net: pads for net, pads in by_net.items() if meets(pads)}
    copper = {t.net for t in b.traces} | {q.net for q in b.pours if q.fills}
    out = []
    for net, pads in by_net.items():
        if len(pads) < 2:
            continue
        if net in copper:
            nc = _NetCopper(b, net, [])
            find = nc.find
            for k, q in enumerate(b.pours):
                if q.net != net or not q.fills:
                    continue
                for name, p in pads:
                    if (p.side == "Both" or (p.side == "Top") == (q.layer == 0)) and _pour_touches(p, q.fills):
                        find.union(("pour", k), name)
                # two pours of one net on one layer whose fills overlap are one copper, as KiCad joins
                # them (Sessions main board: a small +5V pour at Q1 inside the big one drew a false open)
                for j in range(k):
                    o = b.pours[j]
                    if o.net == net and o.layer == q.layer and o.fills and _fills_meet(q.fills, o.fills):
                        find.union(("pour", k), ("pour", j))
                # a track end or a via inside the fill joins the pour, as KiCad's connectivity does
                # (same board: U3's +5V track and D1's ended in the +5V pour and drew ratlines)
                fl = [f for f in q.fills if len(f) > 2]
                for m, (s0, s1, lay) in enumerate(nc.segs):
                    if lay == q.layer and any(_in(f, x, y) for f in fl for x, y in (s0, s1)):
                        find.union(("pour", k), ("s", m))
                for m, (x, y) in enumerate(nc.vias):
                    if any(_in(f, x, y) for f in fl):
                        find.union(("pour", k), ("v", m))
        else:
            from .cli import _Find
            find = _Find()
        edges = sorted((math.dist((p.x, p.y), (o.x, o.y)), i, j) for i, (_n, p) in enumerate(pads) for j, (_m, o) in enumerate(pads) if j > i)
        for _d, i, j in edges:
            (n1, p1), (n2, p2) = pads[i], pads[j]
            if find(n1) != find(n2):
                find.union(n1, n2)
                out.append((net, (p1.x, p1.y), (p2.x, p2.y)))
    return out


EGRESS = {"clear": "#1f9e3a", "blocked": "#d62020"}    # pcb look --egress

# The plain picture (the author 12/15, of the old default: "pure chaos ... I'm not even gonna look at it"):
# white ground, top pads light red under solid red top tracks, the bottom's copper pale blue beneath,
# vias grey rings with their drill white at true size, the real silk in near black. What a tool knows
# beyond that (a forced part, silk on a pad) it says in words beside the picture, not on it.
PLAIN_PAD = {"Top": "#e9a48f", "Bottom": "#c3d6ee"}
PLAIN_TRACK = {0: "#c8452c", 1: "#c3d6ee"}
BOTTOM_ALONE = ("#9dbbe3", "#2f6db5")          # the bottom's pads and tracks when the top is hidden
SILK_INK, SILK_BACK = "#222", "#7d93ad"         # the back's silk muted under the top, mirrored as seen from the top
VIA = "#5a5a5a"
RATLINE = "#a8a8a8"
EDGE = "#444"
# One vocabulary for what a picture draws (pcb look --show / --hide, put's looks, the reviewers'):
# DEFAULT is on unless hidden, the rest off unless shown. Nothing is remembered between pictures.
VIEW = {"silk": "the silkscreen, outlines and text, as printed",
        "refs": "a small ref for a part its silk does not name readably here",
        "top": "top copper", "bottom": "bottom copper", "in1": "inner layer 1 copper (4 layers)",
        "in2": "inner layer 2 copper (4 layers)", "in3": "inner layer 3 copper (6 layers)",
        "in4": "inner layer 4 copper (6 layers)", "vias": "vias", "ratlines": "connections still open",
        "pours": "pours and planes of the copper drawn, as filled", "courtyards": "courtyards",
        "keepouts": "keepout areas", "numbers": "pad numbers"}
DEFAULT = ("silk", "refs", "top", "bottom", "vias", "ratlines")
CU_NAME = {0: "top", 1: "bottom", 2: "in1", 3: "in2", 4: "in3", 5: "in4"}


def view(show=(), hide=(), layer: int | None = None) -> set[str]:
    """The names a picture draws: DEFAULT (a layer alone: that layer, its pours, vias, ratlines and the
    silk ghosted), plus show, less hide. An unknown name raises, naming every one."""
    bad = [n for n in list(show) + list(hide) if n not in VIEW]
    if bad:
        raise ValueError(f"{', '.join(bad)}: not a view name; the names are " + ", ".join(VIEW))
    on = set(DEFAULT) if layer is None else {CU_NAME.get(layer, "top"), "pours", "vias", "ratlines", "silk", "refs"}
    return (on | set(show)) - set(hide)


def _vias(b: Board) -> list[tuple[float, float, float, float, int]]:
    """(x, y, size, drill, net) per via, once: the KiCad loader gives a via as a zero-length trace per layer,
    as wide as the via; the drill from b.via_holes, else half the size."""
    holes = getattr(b, "via_holes", None) or []
    seen, out = set(), []
    for t in b.traces:
        pts = t.points
        for p, q in zip(pts, pts[1:]):
            if abs(p[0] - q[0]) + abs(p[1] - q[1]) < 1e-6 or p[4] >= 0:
                k = (round(p[0], 3), round(p[1], 3))
                if k in seen:
                    continue
                seen.add(k)
                d = next((h[2] for h in holes if abs(h[0] - p[0]) + abs(h[1] - p[1]) < 1e-3), p[3] / 2)
                out.append((p[0], p[1], max(p[3], q[3]), d, t.net))
    return out


def to_svg(b: Board, clip: tuple[float, float, float, float], px: float, title: str = "",
           notes: list[str] | None = None, marks: list | None = None, layer: int | None = None,
           blocks: dict[str, list[str]] | None = None, ticks: bool | None = None, colour: str | None = None,
           egress: list | None = None, show=(), hide=(), lit: list[int] | None = None) -> str:
    """The plain picture of a window onto the board: top pads light red, top tracks solid red over them,
    the bottom's pads and tracks pale blue beneath, vias grey rings with their drill white, the board
    edge a thin line, the silk as the fab prints it (near black; the back's muted, mirrored as seen from
    the top), the connections still open as thin light grey lines, and a small ref for a part its silk
    does not name readably in the window, set where it covers no copper when it can. No pours, inner
    layers, courtyards, keepouts, grid, pad numbers or title on it: title and notes go into the SVG's
    <title> and <desc>, and the verb prints them.

    show, hide: names of VIEW (view()) on top of DEFAULT. With the top hidden the bottom is drawn in
    full blue and its silk in ink. layer: 0 top, 1 bottom, 2 In1.Cu, 3 In2.Cu draws that copper alone,
    with its pours, every via, net names on long tracks once zoomed in, mm ticks; the other side's pads
    and parts grey ghosts, the silk's outlines ghosted and no text.
    marks: ("line", (x0, y0, x1, y1), label) or ("circle", (x, y, r), label), red on top: for pictures whose
    point is a spot (pcb where's ranked spots, a preview's overhang, a pad copper could not reach).
    blocks: {name: refs} tints each block's parts one colour, boxed and named. ticks: the mm ticks without
    a layer (default: with a layer only). colour: "nets" draws pads, tracks and ratlines in their net's
    colour (net_colours) with the key in a right margin; "ground" greys only the ground nets; either
    draws no ground ratline. egress: pcb egress's pins, each a stroke from its pad tip along its lane,
    green to open space, red to what blocks it. lit: net ids; their tracks, vias, pads, ratlines and
    shown pours take one strong colour each (lit_colours), drawn over the rest, the rest grey
    (LIT_GHOST), silk and refs too; a lit net's bottom copper under the top is its colour pale, so a
    trace is followed through a via; the key names each lit net; colour is not used. Exact questions (what is near, does a via fit) are
    pcb near's, in text."""
    on = view(show, hide, layer)
    side = {0: "Top", 1: "Bottom"}.get(layer, None if layer is None else "Inner")
    plain = layer is None
    drawn = {k for k, n in CU_NAME.items() if n in on}       # the copper layers this picture draws
    here = lambda s_: side is None or s_ in (side, "Both")
    x0, y0, x1, y1 = clip
    PX = px
    W, H = (x1 - x0) * PX, (y1 - y0) * PX
    glow = {n: c for n, (c, _name) in lit_colours(lit).items()} if lit else {}
    G = LIT_GHOST
    netcol, legend = net_colours(b, None if glow else colour)
    if glow:
        legend = [(b.nets.get(n, "?"), c) for n, c in glow.items()]
    elif legend:                                     # only the nets this window shows
        seen = {p.net for c in b.components for p in c.pads if x0 <= p.x <= x1 and y0 <= p.y <= y1}
        seen |= {t.net for t in b.traces if any(x0 <= q[0] <= x1 and y0 <= q[1] <= y1 for q in t.points)}
        legend = [(n, c) for n, c in legend if any(b.nets.get(k) == n for k in seen)]
    lfs = max(12.0, min(28.0, W / 60))             # the key's type: about 1/60 of the picture's width
    key, keyw = _legend_svg(legend, W + lfs, 2 * lfs, H, lfs, *(("lit", 1) if glow else ()))
    BW, W = W, W + keyw
    X = lambda x: (x - x0) * PX
    Y = lambda y: (y1 - y) * PX
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}" font-family="Helvetica, Arial, sans-serif">',
         f'<title>{escape(title)}</title>' if title else "",
         f'<desc>{escape(" | ".join(notes))}</desc>' if notes else "",
         '<rect width="100%" height="100%" fill="white"/>']
    if key:
        # the key's margin is the picture's own: a window's parts past its right edge are cut at the
        # edge, not drawn on under the key (U1 under it, ch32-hands egress window)
        o.append(f'<clipPath id="window"><rect width="{BW:.1f}" height="{H:.1f}"/></clipPath><g clip-path="url(#window)">')
    # pours, under everything, when shown: the copper as KiCad filled it, translucent in its layer's
    # colour, its net named once. Drawn by its outline alone, power-buck-2's ground pours read as "no
    # ground plane" to a cold look; a pour not of ground is hatched and edged, "pour" after its name:
    # in one flat tint a +5V pour inside a ground pour read as "no copper here" (Sessions main board)
    from .tuck import is_ground
    pour_labels = []
    if "pours" in on:
        hatched = set()
        for p in sorted(b.pours, key=lambda q: (q.net in glow, {1: 0, 3: 1, 2: 2, 0: 3}.get(q.layer, 2))):    # bottom up, a lit net's last
            if p.layer not in drawn:
                continue
            col = (glow.get(p.net) or G["pour"]) if glow else _cu(p.layer)
            hid = f"hatch{p.layer}" + (f"-{p.net}" if p.net in glow else "")
            net = escape(b.nets.get(p.net, "?"))
            power = not is_ground(b.nets.get(p.net, ""))
            if power and p.fills and hid not in hatched:
                hatched.add(hid)
                o.append(f'<defs><pattern id="{hid}" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
                         f'<line x1="0" y1="0" x2="0" y2="8" stroke="{col}" stroke-width="2.5" stroke-opacity="0.55"/></pattern></defs>')
            for f in p.fills or []:
                d = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in f)
                o.append(f'<polygon points="{d}" fill="{col}" fill-opacity="0.22" stroke="none"><title>pour {net}</title></polygon>')
                if power:
                    # hatched, and edged along its true boundary alone: not the fill's fracture cuts (_fill_edge_path)
                    o.append(f'<polygon points="{d}" fill="url(#{hid})" stroke="none"><title>pour {net}</title></polygon>')
                    e = _fill_edge_path(f, X, Y)
                    if e:
                        o.append(f'<path d="{e}" fill="none" stroke="{col}" stroke-width="1.2" stroke-opacity="0.8" stroke-linejoin="round"/>')
            d = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in p.points)
            o.append(f'<polygon points="{d}" fill="{col}" fill-opacity="{0 if p.fills else 0.08}" stroke="{col}" stroke-width="0.8" stroke-dasharray="4 3"><title>pour {net}</title></polygon>')
            if p.fills is not None:
                tx, ty = min((q for f in (p.fills or [p.points]) for q in f), key=lambda q: (-q[1], q[0]))
                tx, ty = min(max(tx, x0), x1), min(max(ty, y0), y1)      # in the window, or it names nothing
                dy = 12 + 12 * sorted(drawn).index(p.layer)               # one line per layer, not one on another
                pour_labels.append(f'<text x="{X(tx) + 4:.1f}" y="{Y(ty) + dy:.1f}" font-size="11" font-weight="bold" fill="{col}" '
                                   f'stroke="white" stroke-width="3" paint-order="stroke">'
                                   f'{net}{(" pour" if power else "") if p.fills else ": pour not filled"}</text>')
    # the board edge: a KiCad board's Edge.Cuts chain by chain, even-odd, a thin line; a panel's board
    # no tab reaches shows as its own loop
    loops = getattr(b, "edge_loops", None)
    if loops:
        closed = [pts for pts, c in loops if c]
        if closed:
            d = " ".join("M" + " L".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts) + " Z" for pts in closed)
            o.append(f'<path d="{d}" fill="none" fill-rule="evenodd" stroke="{EDGE}" stroke-width="1"/>')
        for pts, c in loops:
            if not c:
                d = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts)
                o.append(f'<polyline points="{d}" fill="none" stroke="{EDGE}" stroke-width="1"/>')
    elif b.outline:
        pts = []
        n = len(b.outline)
        i = 0
        while i < n:
            x, y, arc = b.outline[i]
            if arc and i + 1 < n:
                prev = pts[-1] if pts else (b.outline[-1][0], b.outline[-1][1])
                nxt = b.outline[i + 1]
                pts += _arc_points(prev, (x, y), (nxt[0], nxt[1]))[1:]
                i += 2
            else:
                pts.append((x, y)); i += 1
        d = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts)
        o.append(f'<polygon points="{d}" fill="none" stroke="{EDGE}" stroke-width="1"/>')
    if "keepouts" in on:
        for k in getattr(b, "keepouts", None) or []:
            if not drawn & set(k.layers):
                continue
            d = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in k.points)
            o.append(f'<polygon points="{d}" fill="#e00" fill-opacity="0.06" stroke="#e00" stroke-width="1" stroke-dasharray="6 3"><title>keepout {escape(k.name)}: no {escape(", ".join(sorted(k.what)))}</title></polygon>')
            kx, ky = min(k.points, key=lambda q: (-q[1], q[0]))
            o.append(f'<text x="{X(kx) + 3:.1f}" y="{Y(ky) + 11:.1f}" font-size="10" fill="#c00">keepout {escape(k.name)}</text>')

    def track(t, a, c, w, col, op=""):
        return (f'<line x1="{X(a[0]):.1f}" y1="{Y(a[1]):.1f}" x2="{X(c[0]):.1f}" y2="{Y(c[1]):.1f}" stroke="{col}"{op} '
                f'stroke-width="{max(1.2, w * PX):.1f}" stroke-linecap="round"><title>{escape(b.nets.get(t.net, "?"))}</title></line>')
    segs = [(t, q[2], p, q, q[3]) for t in b.traces for p, q in zip(t.points, t.points[1:])
            if abs(p[0] - q[0]) + abs(p[1] - q[1]) >= 1e-6 and q[2] in drawn]
    top, bot = 0 in drawn, 1 in drawn
    bpad, btrack = (PLAIN_PAD["Bottom"], PLAIN_TRACK[1]) if top else BOTTOM_ALONE

    def pads(sides, solid=None):
        out = []
        for c in b.components:
            for p in c.pads:
                if p.side not in sides:
                    continue
                ghost = not plain and not here(p.side)
                pc, lap = _lap(netcol.get(p.net))
                out.append(f'<g><title>{escape(c.ref)}.{escape(p.number)} {escape(b.nets.get(p.net, "-"))}</title>'
                           f'{_pad_svg(p, X, Y, PX, ghost, pc, bool(lap), solid)}</g>')
        return out

    labels = []
    over = []                # look --lit: the lit copper, drawn after the grey silk so no ghost crosses it
    silk = "silk" in on
    if glow:
        # the rest first, grey, bottom up; then the lit nets over all of it, bottom up again, each
        # strength of a net one group so its opacity is flat where two segments meet
        near = lambda lay: not plain or not top or lay == 0
        rank = lambda lay: 0 if lay == 1 else 2 if lay == 0 else 1
        if plain:
            shown = [(c, p, p.side != "Bottom" or not top) for c in b.components for p in c.pads
                     if (p.side == "Bottom" and bot) or (p.side == "Top" and top) or p.side == "Both"]
            if bot and silk:
                o += _silk_svg(b, X, Y, PX, "BottomSilk", G["silk"], halo=False)
        else:
            shown = [(c, p, here(p.side)) for c in b.components for p in c.pads] if layer in drawn else []
        padg = lambda c, p, col, ring=False: (f'<g><title>{escape(c.ref)}.{escape(p.number)} {escape(b.nets.get(p.net, "-"))}</title>'
                                              f'{_pad_svg(p, X, Y, PX, solid=col, ring=ring)}</g>')
        for far in (True, False):
            o += [padg(c, p, G["pad"] if nr else G["far pad"]) for c, p, nr in shown if p.net not in glow and nr != far]
            for t, lay, a, c, w in sorted(segs, key=lambda s: rank(s[1])):
                if t.net not in glow and near(lay) != far:
                    o.append(track(t, a, c, w, G["track"] if near(lay) and lay < 2 else G["far track"] if lay == 1 else G["inner"]))
        if "vias" in on:
            for x, y, size, drill, net in _vias(b):
                if net not in glow and x0 - size <= x <= x1 + size and y0 - size <= y <= y1 + size:
                    o.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{size * PX / 2:.1f}" fill="{G["via"]}"/>'
                             f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{drill * PX / 2:.1f}" fill="white"/>')
        for net, col in glow.items():
            name = escape(b.nets.get(net, "?"))
            parts = [(1 if nr else LIT_FAR, padg(c, p, col, True)) for c, p, nr in shown if p.net == net]
            parts += [(1 if near(lay) else LIT_FAR if lay == 1 else LIT_INNER, track(t, a, c, w, col))
                      for t, lay, a, c, w in sorted(segs, key=lambda s: rank(s[1])) if t.net == net]
            for op in sorted({k for k, _ in parts}):
                over += [f'<g class="lit" data-lit="{name}" opacity="{op:g}">'] + [g for k, g in parts if k == op] + ["</g>"]
        if not plain:
            for t, lay, a, c, w in segs:
                if PX >= 20 and math.dist(a[:2], c[:2]) * PX > 90:
                    ang = -math.degrees(math.atan2(c[1] - a[1], c[0] - a[0]))
                    ang = ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang
                    mx, my = X((a[0] + c[0]) / 2), Y((a[1] + c[1]) / 2)
                    col = glow.get(t.net)
                    labels.append(f'<text x="{mx:.1f}" y="{my - max(2.0, w * PX / 2 + 1):.1f}" font-size="9" fill="{col or G["label"]}" '
                                  f'{"font-weight=" + chr(34) + "bold" + chr(34) + " " if col else ""}text-anchor="middle" '
                                  f'transform="rotate({ang:.1f} {mx:.1f} {my:.1f})">{escape(b.nets.get(t.net, "?"))}</text>')
        if "vias" in on:
            for x, y, size, drill, net in _vias(b):
                if net in glow and x0 - size <= x <= x1 + size and y0 - size <= y <= y1 + size:
                    over.append(f'<circle class="lit" data-lit="{escape(b.nets.get(net, "?"))}" cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{size * PX / 2:.1f}" fill="{glow[net]}"/>'
                             f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{drill * PX / 2:.1f}" fill="white"/>')
    elif plain:
        # the bottom first, pale under the top, then the inner layers, then the top over them
        if bot:
            for t, lay, a, c, w in segs:
                if lay == 1:
                    nc = _lap(netcol.get(t.net))[0]
                    o.append(track(t, a, c, w, nc or btrack, ' stroke-opacity="0.45"' if nc and top else ""))
            o += pads({"Bottom"} | (set() if top else {"Both"}), bpad)
            if silk:
                o += _silk_svg(b, X, Y, PX, "BottomSilk", SILK_BACK if top else SILK_INK)
        for t, lay, a, c, w in segs:
            if lay >= 2:
                o.append(track(t, a, c, w, _lap(netcol.get(t.net))[0] or _cu(lay), ' stroke-opacity="0.7"'))
        if top:
            o += pads({"Top", "Both"}, PLAIN_PAD["Top"])
            for t, lay, a, c, w in segs:
                if lay == 0:
                    o.append(track(t, a, c, w, _lap(netcol.get(t.net))[0] or PLAIN_TRACK[0]))
        elif not bot:
            o += pads({"Both"}, PLAIN_PAD["Top"])      # an inner layer alone: only through pads are its copper
    else:
        if layer in drawn:
            o += pads({"Top", "Bottom", "Both"})
        for t, lay, a, c, w in segs:
            col = _lap(netcol.get(t.net))[0] or _cu(lay)
            o.append(track(t, a, c, w, col, ' stroke-opacity="0.9"'))
            if PX >= 20 and math.dist(a[:2], c[:2]) * PX > 90:
                ang = -math.degrees(math.atan2(c[1] - a[1], c[0] - a[0]))
                ang = ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang
                mx, my = X((a[0] + c[0]) / 2), Y((a[1] + c[1]) / 2)
                labels.append(f'<text x="{mx:.1f}" y="{my - max(2.0, w * PX / 2 + 1):.1f}" font-size="9" fill="{col}" text-anchor="middle" transform="rotate({ang:.1f} {mx:.1f} {my:.1f})">{escape(b.nets.get(t.net, "?"))}</text>')
    if "vias" in on and not glow:
        for x, y, size, drill, _net in _vias(b):
            if x0 - size <= x <= x1 + size and y0 - size <= y <= y1 + size:
                o.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{size * PX / 2:.1f}" fill="{VIA}"/>'
                         f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{drill * PX / 2:.1f}" fill="white"/>')
    for c in b.components:
        for x, y, d, hd in c.holes:
            o.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{d * PX / 2:.1f}" fill="none" stroke="#555" stroke-width="0.8"/>')
            o.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{hd * PX / 2:.1f}" fill="white" stroke="#555" stroke-width="0.8"/>')
    if "courtyards" in on:
        for c in b.components:
            for s in c.shapes:
                if "Courtyard" in s.layer and (s.layer.startswith("Top") and (top or not plain) or s.layer.startswith("Bottom") and (bot or not plain)):
                    o.append(_shape_svg(s, X, Y, PX, LAYER.get(s.layer, "#c0c"), default_w=0.05))
    # ratlines: only what is still open, over the copper and under the silk; a pad pair copper already
    # joins draws none. With --nets or --ground a ground net draws none: ground is the pour and vias
    for net, a, c in open_ratlines(b, box=clip) if "ratlines" in on else []:      # (the window's nets: no other net has a line in it)
        if colour and netcol.get(net) == GROUND:
            continue
        rc, lap = (glow.get(net), 0) if glow else _lap(netcol.get(net))
        dash = f' stroke-dasharray="{LAPS[lap][0]}"' if lap else ""
        o.append(f'<line x1="{X(a[0]):.1f}" y1="{Y(a[1]):.1f}" x2="{X(c[0]):.1f}" y2="{Y(c[1]):.1f}" stroke="{rc or (G["ratline"] if glow else RATLINE)}" '
                 f'stroke-width="{1.2 if rc else 0.8}"{dash} class="ratline"><title>{escape(b.nets.get(net, "?"))}</title></line>')
    o += labels
    # the silk as the fab prints it, over the copper as it sits on the mask; a layer alone ghosts its
    # outlines and draws no text. A ref it prints names its part, if it is readable here: under 4.5 px a
    # glyph is a smudge, and a ref whose anchor is outside the window is not seen (dock-h503: J3's silk
    # sits past the board's bottom edge; C24's label just past a window's edge)
    named = set()
    if silk and plain:
        if top or not bot:
            o += _silk_svg(b, X, Y, PX, "TopSilk", G["silk"] if glow else SILK_INK, halo=not glow)
        for t in getattr(b, "silk_text", None) or []:
            if t.is_ref and t.size * PX >= 4.5 and x0 <= t.x <= x1 and y0 <= t.y <= y1 \
                    and (t.layer == "TopSilk" and (top or not bot) or t.layer == "BottomSilk" and bot):
                named.add(t.ref)
    elif silk:
        for c in b.components:
            for s in c.shapes:
                if "Silk" in s.layer:
                    o.append(_shape_svg(s, X, Y, PX, GHOST))
        for s in b.shapes:
            if "Silk" in s.layer:
                o.append(_shape_svg(s, X, Y, PX, GHOST))
    o += over
    o += pour_labels
    if "numbers" in on and PX >= 10:
        for c in b.components:
            for p in c.pads:
                if p.numbered and x0 <= p.x <= x1 and y0 <= p.y <= y1:
                    fs = max(6.0, min(11.0, min(p.style.width, p.style.height or p.style.width) * PX * 0.7))
                    o.append(f'<text x="{X(p.x):.1f}" y="{Y(p.y) + fs * 0.35:.1f}" font-size="{fs:.1f}" fill="#222" text-anchor="middle" '
                             f'stroke="white" stroke-width="2" stroke-opacity="0.8" paint-order="stroke">{escape(p.number)}</text>')
    if "refs" in on:
        o += _refs_svg(b, X, Y, PX, clip, named, segs, here, plain, top, bot, G["ref"] if glow else None)
    for e in egress or []:
        col = EGRESS[e.state]
        L = max(e.length, 9.0 / PX)                  # mm: the lane to open space, or to what blocks it; 9 px at the least
        tx, ty = e.tip
        ex, ey = tx + e.out[0] * L, ty + e.out[1] * L
        o.append(f'<line class="egress-{e.state}" x1="{X(tx):.1f}" y1="{Y(ty):.1f}" x2="{X(ex):.1f}" y2="{Y(ey):.1f}" stroke="{col}" '
                 f'stroke-width="{max(1.6, 0.06 * PX):.1f}" stroke-linecap="round"><title>{escape(e.name)} {e.state}'
                 f'{(" " + escape(e.how)) if e.how else ""}{(" by " + escape(e.by)) if e.state == "blocked" else ""}</title></line>')
    for kind, geo, label in marks or []:
        if kind == "line":
            ax, ay, bx, by = geo
            o.append(f'<line x1="{X(ax):.1f}" y1="{Y(ay):.1f}" x2="{X(bx):.1f}" y2="{Y(by):.1f}" stroke="#e00" stroke-width="3" stroke-opacity="0.8"/>')
            lx, ly = X((ax + bx) / 2), Y((ay + by) / 2)
        else:
            x, y, rad = geo
            o.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{rad * PX:.1f}" fill="none" stroke="#e00" stroke-width="2.5"/>')
            lx, ly = X(x) + rad * PX * 0.72 + 2, Y(y) - rad * PX * 0.72 - 2     # on the ring at 45 degrees: the box corner left a big ring's label on its neighbour
        if label:
            # a white halo under the red: on red top copper a bare 10 px label was lost (12/14)
            o.append(f'<text x="{lx:.1f}" y="{ly:.1f}" font-size="{max(10.0, min(16.0, PX * 0.25)):.0f}" fill="#e00" font-weight="bold" '
                     f'stroke="#fff" stroke-width="3" paint-order="stroke">{escape(label)}</text>')
    if (layer is not None) if ticks is None else ticks:
        step = 1.0 if PX >= 25 else 2.0 if PX >= 12 else 5.0 if PX >= 5 else 10.0
        n = math.ceil(x0 / step)
        while n * step <= x1:
            if X(n * step) > 30:
                o.append(f'<text x="{X(n * step):.1f}" y="12" font-size="9" fill="#557" text-anchor="middle" stroke="white" stroke-width="2" paint-order="stroke">{n * step:g}</text>')
            n += 1
        n = math.ceil(y0 / step)
        while n * step <= y1:
            if Y(n * step) > 22:
                o.append(f'<text x="3" y="{Y(n * step) + 3:.1f}" font-size="9" fill="#557" stroke="white" stroke-width="2" paint-order="stroke">{n * step:g}</text>')
            n += 1
    if blocks:
        o += _block_overlay(b, blocks, X, Y, PX)
    if key:
        o.append("</g>")
    o += key
    o.append("</svg>")
    return "\n".join(s for s in o if s)


def _refs_svg(b: Board, X, Y, PX, clip, named: set, segs: list, here, plain: bool, top: bool, bot: bool, ink: str | None = None) -> list[str]:
    """A small ref for each part with a pad in the window that no readable silk names there: at the
    part's middle when that covers no copper, else just above, below, right or left of the part, else
    the middle; always inside the window, and off the refs already set. Its side's ink: the top's dark,
    the bottom's blue, a ghost's grey; ink: one colour for all (look --lit's grey)."""
    from .board import pad_box
    x0, y0, x1, y1 = clip
    fs = max(8.0, min(22.0, 0.5 * PX))               # half a 1 mm silk ref: small beside the real silk
    hmm = fs / PX                                   # the text's height, mm
    boxes = [pad_box(p) for c in b.components for p in c.pads
             if (p.side in ("Top", "Both") and top) or (p.side in ("Bottom", "Both") and bot) or not plain]
    lines = [(a[0], a[1], c[0], c[1], w / 2) for _t, _l, a, c, w in segs]
    taken: list = []

    def free(bx) -> bool:
        if bx[0] < x0 or bx[2] > x1 or bx[1] < y0 or bx[3] > y1:
            return False
        if any(bx[0] < q[2] and q[0] < bx[2] and bx[1] < q[3] and q[1] < bx[3] for q in boxes + taken):
            return False
        for ax, ay, cx, cy, r in lines:
            if max(ax, cx) + r < bx[0] or min(ax, cx) - r > bx[2] or max(ay, cy) + r < bx[1] or min(ay, cy) - r > bx[3]:
                continue
            n = max(2, int(math.dist((ax, ay), (cx, cy)) / max(0.1, hmm / 3)) + 1)
            for k in range(n + 1):
                px_, py_ = ax + (cx - ax) * k / n, ay + (cy - ay) * k / n
                if bx[0] - r <= px_ <= bx[2] + r and bx[1] - r <= py_ <= bx[3] + r:
                    return False
        return True
    o = []
    for c in b.components:
        if c.pads and not any(p.numbered for p in c.pads):
            continue                              # a mousebite or tooling hole: the hole is the picture
        if c.ref in named or not any(x0 <= p.x <= x1 and y0 <= p.y <= y1 for p in c.pads) and not (x0 <= c.x <= x1 and y0 <= c.y <= y1):
            continue
        if plain and ((c.side == "Bottom" and not bot) or (c.side == "Top" and not top)):
            continue
        wmm = len(c.ref) * fs * 0.6 / PX
        bx0, by0, bx1, by1 = c.bbox()
        g = hmm * 0.3
        spots = [(c.x, c.y), (c.x, by1 + g + hmm / 2), (c.x, by0 - g - hmm / 2),
                 (bx1 + g + wmm / 2, c.y), (bx0 - g - wmm / 2, c.y)]
        box = lambda s: (s[0] - wmm / 2, s[1] - hmm / 2, s[0] + wmm / 2, s[1] + hmm / 2)
        at = next((s for s in spots if free(box(s))), None)
        if at is None:
            at = (min(max(c.x, x0 + wmm / 2), x1 - wmm / 2), min(max(c.y, y0 + hmm / 2), y1 - hmm / 2))
        taken.append(box(at))
        col = ink or ("#aaa" if not here(c.side) else "#4a6c94" if c.side == "Bottom" else "#333")
        o.append(f'<text class="ref" x="{X(at[0]):.1f}" y="{Y(at[1]) + fs * 0.36:.1f}" font-size="{fs:.1f}" fill="{col}" text-anchor="middle" '
                 f'stroke="white" stroke-width="{max(1.5, fs * 0.22):.1f}" stroke-opacity="0.85" paint-order="stroke">{escape(c.ref)}</text>')
    return o


def _silk_svg(b: Board, X, Y, PX, layer: str, col: str, halo: bool = True) -> list[str]:
    """One side's silk as the fab prints it: the parts' and the board's outlines on it, then its text."""
    o = []
    for c in b.components:
        for s in c.shapes:
            if s.layer == layer:
                o.append(_shape_svg(s, X, Y, PX, col, fill_alpha=1 if s.type.startswith("Fill") else 0.25))
    for s in b.shapes:
        if s.layer.replace(" ", "") == layer:
            o.append(_shape_svg(s, X, Y, PX, col, fill_alpha=1 if s.type.startswith("Fill") else 0.25))
    for t in getattr(b, "silk_text", None) or []:
        if t.layer == layer:
            o.append(_silk_text_svg(t, X, Y, PX, col, halo))
    return [s for s in o if s]
