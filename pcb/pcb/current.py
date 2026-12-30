# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Current through the board's copper from one pad to another: at DC the drop and loop area, at
--freq the loop's inductance, copper and whole loop, and a map of where the current runs.

The question it answers: is this loop's layout bad, good or great? A switcher's hot loop is the
main case: the input cap, the chip's VIN pin, through the chip, its GND pin, back to the cap.

  pcb current BOARD --refill --in C15.1 --out C15.2 --through U3.3:U3.4 \
      --freq 1e6 --freq 1e7 --freq 1e8 --crop 6

  --in/--out   the source cap's two pads; --through each part the loop crosses, pin to pin, in
               path order (the chip VIN:GND; for a whole buck path add the inductor and out cap)
  --refill     KiCad fills the pours first; without it the fill is used as saved
  --crop 6     solve only the copper within 6 mm of the named pads: seconds instead of a minute,
               and the same answer on a 4-layer board above 1 MHz (not on a 2-layer one)

The whole design at once (a laid-out board, one command):

  pcb current BOARD --refill --all

  --all        every loop on the board, scored on the whole board: the ports come from the
               netlist and the parts' pins.md (each power pin with the caps of its shortest
               pin -> cap -> ground-pad runs, a buck's hot loop and output loop, each gate a chip
               pin drives), and the circuit file's `bypass`/`near` lines win for the pins they
               name. `python -m pcb.loops BOARD` lists the ports without a solve. One network, no
               crop; every loop a port, driven one at a time with the others open: the N x N port
               matrix (self L on the diagonal with every other loop's copper present, coupling M
               off it), every rail cap a short with its ESL. Then the design driven at once, each
               pin at --pin-amps (0.1 A) and a hot loop at --amps, all assumed and in phase: the
               summed current and the millivolts each loop puts on every other's pins.
  Out: the table (L_copper, L_loop, x the board's median, 50 % hug width pin->cap/cap->gnd, the
  dominant part, the pins' mV, the worst neighbour), the worst couplings, the superposition check,
  the time; loops-BOARD.png (the summed current, each loop coloured by its copper L against the
  median: the bad one red) and loops-BOARD.json (rows, L and R matrices). The intent lines say what
  the netlist and the lines leave open: rail caps no loop takes, power pins no cap serves. 10 MHz by default
  (--freq to add others); about 1.6 s a port on a 60 x 50 mm 2-layer board at 0.1 mm; --jobs 2
  (the default) is 1.4x one at a time.

  The proof that the solver is right: `pcb current --proof` (a trace over a plane against the
  microstrip formula, 2- and 4-layer); it also runs, cached, beside every board solve.

Reading it (10 MHz is the row to read):
  L_copper  what the layout controls: the board's copper plus thin strips standing in for the
            cap and the chip (0.4 mm wide; their width moves this about 10 %).
  L_loop    L_copper plus the parts' own inductance, cap ESL and chip package, from PARTS_L by
            footprint (--esl, --lpkg override). The parts set a good loop: on a client board's
            AP63203 the copper is 0.67 of 4.77 nH; the datasheet's own layout 0.34 of 4.44.
  overshoot, ring  from L_loop, with an assumed edge (--trise 4 ns) and C_oss (--coss 200 pF):
            estimates for comparing layouts, not bench numbers.
  bad from good: a bad layout's copper is several nH and moves L_loop by a large fraction; good
  from great is the copper ratio (0.67 vs 0.34) at a few percent of L_loop. Compare two layouts
  on the same loop, grid and crop; ratios are firmer than absolutes. R above ~3 MHz is a floor
  (no skin effect). The map shows where the return runs under the forward path, layer by layer.

The model: each copper layer rasterised onto a square grid (0.1 mm default, each cell counting
the copper it holds as an area fraction) from its pads, tracks, arcs and the zones' filled
polygons, layers at their heights from the stackup (a 4-layer file without one gets JLC's
JLC04161H-7628). Neighbouring cells of one net on one layer are joined by the sheet conductance
t / rho, rho 1.72e-8 ohm m, t from the stackup or 35 um; cells of two nets never join. A via joins
its layers by its barrel, plating 25 um; a plated pad at every cell. At --freq every bar carries
its partial inductance (Neumann kernels, FFT products in single precision, GMRES to a true residual
of 1e-4 taken in double: L and M move under 1e-4 of themselves against a 1e-5 solve, R under 1e-3;
above 1e-3 refused). The AC solve meshes plain pour coarse: away from every feature (a pour's edge, a
track, a pad, a via, a part's strip; on another layer at its distance through the board) the cells
grow to 0.2, 0.4 and 0.8 mm, each one node, its bars' field the grid's own (the same FFT product);
where a coarse cell meets smaller ones its potential is read at each bar's line, linear in the cells
around. Against the 0.1 mm grid everywhere: L about 5e-4 of itself on dsp-g474, R 5e-4, a third of
the bars (leaves()).
A pad named on the command line is a node joined to its cells; `--through A:B` joins two pads;
the source closes the loop between --in and --out. DC answers: the drop V(in) - V(out) and the
loop area |m| / I from the loop's magnetic moment, beside a KCL check and a plain trace against
R = rho L / (w t).

Reads the board with its own small reader (no pcbnew); writes an SVG (+ PNG) and a JSON of the
numbers, default beside the board. Writes nothing to the board."""
from __future__ import annotations

import base64
import json
import math
import re
import struct
import subprocess
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path

RHO = 1.72e-5          # ohm mm, copper
T_GUESS = 0.035        # mm
PLATE = 0.025          # mm, via barrel plating
G_PAD = 1e4            # S, each pad cell to its pad node
G_LINK = 1e6           # S, a --through link (1 uOhm)
LEAD = 0.4             # mm, a --through part's body as a strip this wide in the AC solve

# The parts' own inductance in the loop, which the copper solve does not see: the capacitor's ESL (its
# terminations and body, above the 2-D strip the solve draws for it) and an IC's package (leads and bond
# wires from one --through pin to the other). Matched on the footprint name, first hit wins; nH, (low,
# high), where the number comes from. --esl and --lpkg override. At 3 to 4 nH together these are most of
# a good hot loop: the copper of a client board's AP63203 loop is about 0.7 nH.
PARTS_L = [
    # pattern on the footprint name, role, nH, (low, high), source
    (r"(?<!\d)1206(?!\d)", "esl", 1.1, (0.9, 1.5), "1206 MLCC: about 0.9-1.2 nH from the makers' ESL curves, 1.2-1.5 mounted (review-fable-2026-10-27)"),
    (r"(?<!\d)1210(?!\d)", "esl", 1.1, (0.9, 1.5), "1210 MLCC: taken as the 1206 (review-fable-2026-10-27's 1206 figure); no curve read for it"),
    (r"(?<!\d)0805(?!\d)", "esl", 0.8, (0.6, 1.0), "0805 MLCC: typical makers' ESL figure, not checked against a datasheet here"),
    (r"(?<!\d)0603(?!\d)", "esl", 0.6, (0.5, 0.8), "0603 MLCC: typical makers' ESL figure, not checked against a datasheet here"),
    (r"(?<!\d)0402(?!\d)", "esl", 0.45, (0.3, 0.6), "0402 MLCC: typical makers' ESL figure, not checked against a datasheet here"),
    # an MCU or codec's supply pin and its neighbouring ground pin, the loop through both leads and bond wires:
    # 2 (L_self - M) of one pin and its neighbour, from the package house's own simulated parasitics
    (r"LQFP-?64", "package", 3.4, (2.0, 5.0), "LQFP-64 10 x 10, a VDD pin and its neighbouring VSS: 2 (L_self - M) from JCET's LQFP sheet "
     "(wire + lead at 100 MHz: 7x7 32L self 2.29-2.64, mutual 0.76-1.34 nH; 14x14 128L 3.61-4.57, 1.53-2.46), interpolated to 10 x 10; not this chip's IBIS"),
    (r"QFN-?32(?!\d)", "package", 1.3, (0.9, 2.0), "QFN-32 5 x 5, a supply pin and its neighbouring ground pin: 2 (L_self - M) from JCET's QFN sheet "
     "(7x7 48L UQFN self 0.88-0.98, mutual 0.20-0.27 nH; 8x8 76L 1.33-1.68, 0.45-0.53), scaled down to 5 x 5; not this chip's IBIS"),
    (r"SOT-?223", "package", 4.0, (3.0, 6.0), "SOT-223, an outer pin to the other outer pin (VIN to GND on an AMS1117): leads about 1.6 mm and bond wires "
     "4.6 mm apart, sized from the SOT-23-6 row; not checked against a datasheet"),
    (r"T?SOT-?23-6|T?SOT-?26(?!\d)", "package", 3.0, (2.0, 4.0), "SOT-23-6 / TSOT-26, VIN pin to GND pin: two leads and bond wires on opposite sides, about 1-2 nH each, 2-4 nH the path (review-fable-2026-10-27)"),
]


# ---------------------------------------------------------------- reading

_TOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+')


def parse(text: str) -> list:
    stack, cur = [], []
    for t in _TOK.findall(text):
        if t == "(":
            stack.append(cur); cur = []
        elif t == ")":
            done, cur = cur, stack.pop(); cur.append(done)
        else:
            cur.append(t[1:-1] if t[0] == '"' else t)
    return cur[0]


def get(node, key):
    for c in node:
        if isinstance(c, list) and c and c[0] == key:
            return c
    return None


def find(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def nums(node, key, n=2):
    g = get(node, key)
    if g is None:
        return None
    v = [float(x) for x in g[1:] if not isinstance(x, list)][:n]
    return v + [0.0] * (n - len(v))


def fp_at(fp, n=3):
    """A footprint's position as (x, y, rot): 10.0 writes `(at x y [rot])`,
    10.99 (what KiCad saves after a refill or a move) writes `(transform
    (translate x y) (rotate rot) (scale 1 1))`. Both are read; (0, 0, 0)
    when neither is there, so a reading never dies on the form of the file
    (kicad.fp_at is the same rule for the other reader)."""
    at = nums(fp, "at", n)
    if at is not None:
        return at
    tr = get(fp, "transform")
    if tr is None:
        return [0.0] * n
    xy = nums(tr, "translate") or [0.0, 0.0]
    rot = (nums(tr, "rotate", 1) or [0.0])[0]
    return ([float(xy[0]), float(xy[1]), float(rot)] + [0.0] * n)[:n]


@dataclass
class Pad:
    ref: str
    num: str
    x: float
    y: float
    rot: float           # degrees, absolute, file convention
    shape: str
    w: float
    h: float
    layers: list
    net: str
    plated: bool


@dataclass
class Board:
    pads: list = field(default_factory=list)
    segs: list = field(default_factory=list)     # (x0, y0, x1, y1, w, layer, net)
    vias: list = field(default_factory=list)     # (x, y, size, drill, net)
    polys: list = field(default_factory=list)    # (layer, pts, net)
    edge: list = field(default_factory=list)     # points
    court: dict = field(default_factory=dict)    # ref -> [(x0, y0, x1, y1)] courtyard lines, board frame
    thick: dict = field(default_factory=dict)
    board_t: float = 1.6
    guessed: list = field(default_factory=list)
    z: dict = field(default_factory=dict)       # copper layer -> height above B.Cu, mm, from the stackup
    fpname: dict = field(default_factory=dict)  # ref -> footprint name, as the file has it
    value: dict = field(default_factory=dict)   # ref -> the footprint's Value, as the file has it


def _net(node) -> str:
    n = get(node, "net")
    if n is None or len(n) < 2:
        return ""
    return str(n[-1]) if len(n) > 2 else str(n[1])


def read(path: Path) -> Board:
    doc = parse(Path(path).read_text(encoding="utf-8"))
    b = Board()
    table = {}
    for n in find(doc, "net"):
        if len(n) > 2:
            table[n[1]] = n[2]
    def net(node):
        v = _net(node)
        return table.get(v, v)
    cu = [str(l[1]) for l in (get(doc, "layers") or [])[1:] if isinstance(l, list) and str(l[1]).endswith(".Cu")]
    st = get(get(doc, "setup") or [], "stackup")
    if st is not None:
        bt = 0.0
        depth = {}
        for l in find(st, "layer"):
            t, ty = get(l, "thickness"), get(l, "type")
            if ty and ty[1] == "copper":
                depth[str(l[1])] = bt
            if t is None:
                continue
            if ty and ty[1] == "copper":
                b.thick[str(l[1])] = float(t[1])
            elif ty and ty[1] in ("core", "prepreg"):
                bt += float(t[1])
        b.board_t = bt or b.board_t
        if bt and len(depth) > 1:
            b.z = {l: bt - dp for l, dp in depth.items()}      # height above B.Cu, the dielectrics summed
    for l in cu:
        if l not in b.thick:
            b.thick[l] = T_GUESS
            b.guessed.append(f"{l} {T_GUESS * 1000:g} um")
    for fp in find(doc, "footprint"):
        fx, fy, fr = fp_at(fp)
        ref = next((p[2] for p in find(fp, "property") if p[1] == "Reference"), None)
        if ref is None:
            ref = next((t[2] for t in find(fp, "fp_text") if t[1] == "reference"), "?")
        b.fpname[ref] = str(fp[1]) if len(fp) > 1 and not isinstance(fp[1], list) else ""
        b.value[ref] = next((str(p[2]) for p in find(fp, "property") if p[1] == "Value"), "")
        a = math.radians(fr); c, s = math.cos(a), math.sin(a)
        T = lambda px, py: (fx + px * c + py * s, fy - px * s + py * c)
        for gl in find(fp, "fp_line") + find(fp, "fp_rect"):
            if not (get(gl, "layer") and get(gl, "layer")[1].endswith("CrtYd")):
                continue
            (x0, y0), (x1, y1) = nums(gl, "start"), nums(gl, "end")
            ls = [((x0, y0), (x1, y1))] if gl[0] == "fp_line" else [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]
            for q0, q1 in ls:
                b.court.setdefault(ref, []).append(T(*q0) + T(*q1))
        for p in find(fp, "pad"):
            px, py, pr = nums(p, "at", 3)
            w, h = nums(p, "size")
            lays = [str(v) for v in (get(p, "layers") or [])[1:]]
            if any(v in ("*.Cu", "F&B.Cu") for v in lays):
                lays = cu
            lays = [v for v in lays if v in cu]
            bx, by = fx + px * c + py * s, fy - px * s + py * c
            # a pad's angle in a board file is its angle on the board (the footprint's turn already in it), left out when 0
            b.pads.append(Pad(ref, str(p[1]), bx, by, pr, str(p[3]), w, h, lays, net(p), str(p[2]) == "thru_hole"))
    for sg in find(doc, "segment"):
        (x0, y0), (x1, y1) = nums(sg, "start"), nums(sg, "end")
        b.segs.append((x0, y0, x1, y1, nums(sg, "width", 1)[0], get(sg, "layer")[1], net(sg)))
    for ar in find(doc, "arc"):
        p0, pm, p1 = nums(ar, "start"), nums(ar, "mid"), nums(ar, "end")
        pts = _arc(p0, pm, p1)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            b.segs.append((x0, y0, x1, y1, nums(ar, "width", 1)[0], get(ar, "layer")[1], net(ar)))
    for v in find(doc, "via"):
        x, y = nums(v, "at")
        vl = [str(q) for q in (get(v, "layers") or [])[1:]]
        b.vias.append((x, y, nums(v, "size", 1)[0], nums(v, "drill", 1)[0], net(v), tuple(vl[:2]) if len(vl) >= 2 else ()))
    for z in find(doc, "zone"):
        if get(z, "keepout") is not None:
            continue
        for f in find(z, "filled_polygon"):
            pts = [(float(q[1]), float(q[2])) for q in find(get(f, "pts"), "xy")]
            lay = get(f, "layer")
            if lay and len(pts) >= 3:
                b.polys.append((lay[1], pts, net(z)))
    for g in doc:
        if isinstance(g, list) and g and g[0] in ("gr_line", "gr_rect") and get(g, "layer") and get(g, "layer")[1] == "Edge.Cuts":
            b.edge += [tuple(nums(g, "start")), tuple(nums(g, "end"))]
    return b


def _arc(a, m, b, n=12):
    ax, ay = a; mx, my = m; bx, by = b
    d = 2 * (ax * (my - by) + mx * (by - ay) + bx * (ay - my))
    if abs(d) < 1e-12:
        return [a, b]
    ux = ((ax * ax + ay * ay) * (my - by) + (mx * mx + my * my) * (by - ay) + (bx * bx + by * by) * (ay - my)) / d
    uy = ((ax * ax + ay * ay) * (bx - mx) + (mx * mx + my * my) * (ax - bx) + (bx * bx + by * by) * (mx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    t0, tm, t1 = (math.atan2(p[1] - uy, p[0] - ux) for p in (a, m, b))
    def between(t0, tm, t1):
        f = lambda t: (t - t0) % (2 * math.pi)
        return f(tm) < f(t1)
    sweep = (t1 - t0) % (2 * math.pi)
    if not between(t0, tm, t1):
        sweep -= 2 * math.pi
    return [(ux + r * math.cos(t0 + sweep * i / n), uy + r * math.sin(t0 + sweep * i / n)) for i in range(n + 1)]


# ---------------------------------------------------------------- the grid

class Grid:
    def __init__(self, box, d, n=None):
        import numpy as np
        x0, y0, x1, y1 = box
        self.d, self.x0, self.y0 = d, x0, y0
        self.nx, self.ny = n or (int(math.ceil((x1 - x0) / d - 1e-9)), int(math.ceil((y1 - y0) / d - 1e-9)))
        self.X = x0 + (np.arange(self.nx) + 0.5) * d
        self.Y = y0 + (np.arange(self.ny) + 0.5) * d

    def window(self, x0, y0, x1, y1):
        """The cells around a box: (slices, X as a row, Y as a column), the two broadcasting to the window."""
        i0 = max(0, int((x0 - self.x0) / self.d) - 1); i1 = min(self.nx, int((x1 - self.x0) / self.d) + 2)
        j0 = max(0, int((y0 - self.y0) / self.d) - 1); j1 = min(self.ny, int((y1 - self.y0) / self.d) + 2)
        return (slice(j0, j1), slice(i0, i1)), self.X[i0:i1][None, :], self.Y[j0:j1][:, None]


def _seg_mask(XX, YY, x0, y0, x1, y1, r):
    import numpy as np
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    t = np.clip(((XX - x0) * dx + (YY - y0) * dy) / L2, 0, 1) if L2 > 0 else 0.0
    return (XX - x0 - t * dx) ** 2 + (YY - y0 - t * dy) ** 2 <= r * r + 1e-12


def _poly_mask(XX, YY, pts):
    """Even-odd fill on the cell centres XX (a row) and YY (a column): a row crosses an edge where its Y
    is in [ya, yb), and a cell is left of the crossing where X < x_c. Counted per row as a parity, the
    work is the edges' rows plus the cells, not the edges times the cells."""
    import numpy as np
    X, Y = XX.ravel(), YY.ravel()
    ny, nx = len(Y), len(X)
    P = np.asarray(pts, float)
    xa, ya = P[:, 0], P[:, 1]
    xb, yb = np.roll(xa, -1), np.roll(ya, -1)
    j0 = np.searchsorted(Y, np.minimum(ya, yb), "left")
    j1 = np.searchsorted(Y, np.maximum(ya, yb), "left")
    cnt = np.where(ya != yb, j1 - j0, 0)
    m = cnt > 0
    if not m.any():
        return np.zeros((ny, nx), bool)
    xa, ya, xb, yb, j0, cnt = xa[m], ya[m], xb[m], yb[m], j0[m], cnt[m]
    e = np.repeat(np.arange(len(xa)), cnt)
    j = np.repeat(j0, cnt) + np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    xc = xa[e] + (Y[j] - ya[e]) * (xb[e] - xa[e]) / (yb[e] - ya[e])
    k = np.searchsorted(X, xc, "left")                  # cells 0 .. k-1 are left of the crossing
    w = nx + 1
    c = np.bincount(j * w, minlength=ny * w) - np.bincount(j * w + k, minlength=ny * w)
    return (np.cumsum(c.reshape(ny, w), axis=1)[:, :nx] & 1).astype(bool)


def pad_mask(g: Grid, p: Pad):
    import numpy as np
    r = max(p.w, p.h) / 2 + g.d
    sl, XX, YY = g.window(p.x - r, p.y - r, p.x + r, p.y + r)
    a = math.radians(p.rot); c, s = math.cos(a), math.sin(a)
    # file Y down, KiCad angle counter-clockwise on screen: local = R(+a) applied back
    lx = (XX - p.x) * c - (YY - p.y) * s
    ly = (XX - p.x) * s + (YY - p.y) * c
    if p.shape == "circle":
        m = lx * lx + ly * ly <= (p.w / 2) ** 2
    elif p.shape == "oval":
        h = abs(p.w - p.h) / 2
        rr = min(p.w, p.h) / 2
        m = _seg_mask(lx, ly, -h, 0, h, 0, rr) if p.w >= p.h else _seg_mask(lx, ly, 0, -h, 0, h, rr)
    else:                 # rect, roundrect, trapezoid, custom: the rectangle
        m = (np.abs(lx) <= p.w / 2) & (np.abs(ly) <= p.h / 2)
    return sl, m


SS = 8                 # sub-cells per cell side: each cell's copper is counted on an SS x SS lattice


def _paint(b: Board, g: Grid, idx: dict, layers) -> dict:
    """{layer: net-index array on g (-1 none)}: zones, then tracks, vias, pads, each over the last, by cell centre."""
    import numpy as np
    L = {l: np.full((g.ny, g.nx), -1, np.int32) for l in layers}
    for lay, pts, net in b.polys:
        if lay not in L:
            continue
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        sl, XX, YY = g.window(min(xs), min(ys), max(xs), max(ys))
        L[lay][sl][_poly_mask(XX, YY, pts)] = idx[net]
    for x0, y0, x1, y1, w, lay, net in b.segs:
        if lay not in L:
            continue
        r = w / 2
        sl, XX, YY = g.window(min(x0, x1) - r, min(y0, y1) - r, max(x0, x1) + r, max(y0, y1) + r)
        L[lay][sl][_seg_mask(XX, YY, x0, y0, x1, y1, r)] = idx[net]
    for x, y, size, drill, net, *span in b.vias:
        sl, XX, YY = g.window(x - size, y - size, x + size, y + size)
        r2 = (XX - x) ** 2 + (YY - y) ** 2
        m = r2 <= (size / 2) ** 2
        # real drilled via: open air inside the barrel wall (finished drill/2 + plating thickness)
        r_cut = min(drill / 2 + PLATE, size / 2 - 1e-3) if drill > 0 and size > 2e-3 else 0.0
        hole = r2 < r_cut ** 2 if r_cut > 0 else None
        for lay in spanned(b, span[0] if span else ()):
            if lay in L:
                L[lay][sl][m] = idx[net]
                if hole is not None:
                    L[lay][sl][hole] = -1
    for p in b.pads:
        sl, m = pad_mask(g, p)
        for lay in p.layers:
            if lay in L and m.size:
                L[lay][sl][m] = idx[p.net]
    return L


def raster(b: Board, d: float, box=None, ss: int = SS):
    """{layer: net-index array (-1 none)}, the net names, the grid, each pad's cells.

    Area fractions, not cell centres: the copper is painted on a lattice ss times finer and each cell
    counted, so a track's edge falling mid-cell gives that cell part of its width rather than all or
    none (a 0.5 mm track was 5 or 6 cells at 0.1 mm by where the grid's origin fell: +-10 % on a hot
    loop). A cell takes the net covering most of it. On the grid, for that net: g.F[layer] the covered
    fraction, g.ox / g.oy[layer] the copper's centroid off the cell centre, in cells; g.plink[pad]
    each pad cell's link conductance to its pad node (stiff where the cell's centre is on the pad,
    else the sheet between the centre and the pad's edge)."""
    import numpy as np
    if box is None:
        xs = [p.x for p in b.pads] + [s[0] for s in b.segs] + [s[2] for s in b.segs] + [q[0] for l, pts, n in b.polys for q in pts] + [e[0] for e in b.edge]
        ys = [p.y for p in b.pads] + [s[1] for s in b.segs] + [s[3] for s in b.segs] + [q[1] for l, pts, n in b.polys for q in pts] + [e[1] for e in b.edge]
        box = (min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3)
    g = Grid(box, d)
    fg = Grid(box, d / ss, n=(g.nx * ss, g.ny * ss))
    names = sorted({p.net for p in b.pads} | {s[6] for s in b.segs} | {v[4] for v in b.vias} | {q[2] for q in b.polys})
    idx = {n: i for i, n in enumerate(names)}
    Lf = _paint(b, fg, idx, list(b.thick))
    u = (np.arange(ss) + 0.5) / ss - 0.5
    L, g.F, g.ox, g.oy = {}, {}, {}, {}
    big = np.int32(1 << 30)
    for l, a in Lf.items():
        blk = a.reshape(g.ny, ss, g.nx, ss)
        hi = blk.max(axis=(1, 3))
        lo = np.where(blk < 0, big, blk).min(axis=(1, 3))
        ch = (blk == hi[:, None, :, None]).sum(axis=(1, 3))
        cl = (blk == lo[:, None, :, None]).sum(axis=(1, 3))
        net = np.where((lo != big) & (cl > ch), lo, hi).astype(np.int32)
        own = blk == net[:, None, :, None]
        cnt = own.sum(axis=(1, 3))
        cnt = np.where(net >= 0, cnt, 0)
        L[l] = net
        g.F[l] = cnt / (ss * ss)
        den = np.maximum(cnt, 1)
        g.ox[l] = np.where(net >= 0, (own * u[None, None, None, :]).sum(axis=(1, 3)) / den, 0.0)
        g.oy[l] = np.where(net >= 0, (own * u[None, :, None, None]).sum(axis=(1, 3)) / den, 0.0)
    cells = {}
    g.pcov = {}
    for p in b.pads:
        sl, m = pad_mask(fg, p)
        if m.size == 0:                       # off a cropped box
            continue
        jf, if_ = np.nonzero(m)
        jf, if_ = jf + sl[0].start, if_ + sl[1].start
        if len(jf):
            flat = (jf // ss) * g.nx + if_ // ss
            un, cnt = np.unique(flat, return_counts=True)
            jj, ii, fp = un // g.nx, un % g.nx, cnt / (ss * ss)
        else:                                 # a pad smaller than a sub-cell: its centre cell
            jj = np.array([min(max(int((p.y - g.y0) / d), 0), g.ny - 1)])
            ii = np.array([min(max(int((p.x - g.x0) / d), 0), g.nx - 1)])
            fp = np.array([1.0])
        own = np.ones(len(jj), bool)
        for lay in p.layers:
            own &= L[lay][jj, ii] == idx[p.net]
        if not own.any():                     # every cell it touches is mostly another net's: its best one
            own = fp == fp.max()
            for lay in p.layers:
                L[lay][jj[own], ii[own]] = idx[p.net]
                g.F[lay][jj[own], ii[own]] = np.maximum(g.F[lay][jj[own], ii[own]], fp[own])
        jj, ii, fp = jj[own], ii[own], fp[own]
        # a cell is the pad's when its centre is on the pad (along a straight edge, when the pad covers half
        # of it or more; at a corner both ways, not by area); a pad smaller than that takes its best cells
        csl, cm = pad_mask(g, p)
        cen = np.zeros((g.ny, g.nx), bool)
        if cm.size:
            cen[csl][cm] = True
        on = cen[jj, ii]
        if not on.any():
            on = fp == fp.max()
        g.pcov[f"{p.ref}.{p.num}"] = (jj, ii, fp)
        cells[f"{p.ref}.{p.num}"] = (p, jj[on], ii[on])
    return L, names, g, cells


def pad_shorten(g: Grid, cells: dict, named, l: str, j, i, dj: int, di: int):
    """The bars leaving a named pad's cells: the pad is a perfect conductor up to its edge, and its edge
    falls inside the bar, so only the part past it is copper. The pad covers fa of the cell on it and fb
    of the one off it, the edge lies (fa - 0.5) of a cell past the first centre and fb short of the
    second's facing side: the bar's copper is (1.5 - fa - fb) of its length. A bar inside a pad or off
    every pad keeps all of it. Per bar, the fraction (1 = whole)."""
    import numpy as np
    lam = np.ones(len(j))
    for k in named:
        if k not in g.pcov or l not in cells[k][0].layers or not len(j):
            continue
        pj, pi, pf = g.pcov[k]
        _, lj, li = cells[k]
        cov = np.zeros((g.ny, g.nx)); cov[pj, pi] = pf
        lk = np.zeros((g.ny, g.nx), bool); lk[lj, li] = True
        ina, inb = lk[j, i], lk[j + dj, i + di]
        x = ina != inb
        lam[x] = np.minimum(lam[x], np.clip(1.5 - cov[j[x], i[x]] - cov[j[x] + dj, i[x] + di], 1e-3, 1.0))
    return lam


def via_cells(g: Grid, L: dict, names: list, x: float, y: float, net: str, la: str, lb: str) -> list:
    """Where a via meets the grid between layers la and lb: the four cell centres around (x, y) by
    bilinear weights, those that are the via's net on both layers, the weights summing to 1 (a via
    joined at the one cell holding its centre jumped a cell as the grid's origin moved). [(j, i, w)]."""
    k = names.index(net) if net in names else -2
    u, v = (x - g.x0) / g.d - 0.5, (y - g.y0) / g.d - 0.5
    i0, j0 = int(math.floor(u)), int(math.floor(v))
    tx, ty = u - i0, v - j0
    out = []
    for j, wy in ((j0, 1 - ty), (j0 + 1, ty)):
        for i, wx in ((i0, 1 - tx), (i0 + 1, tx)):
            if wx * wy > 1e-9 and 0 <= i < g.nx and 0 <= j < g.ny and L[la][j, i] == k and L[lb][j, i] == k:
                out.append((j, i, wx * wy))
    if not out:
        i, j = int((x - g.x0) / g.d), int((y - g.y0) / g.d)
        return [(j, i, 1.0)] if 0 <= i < g.nx and 0 <= j < g.ny else []
    t = sum(w for _, _, w in out)
    return [(j, i, w / t) for j, i, w in out]


def via_barrel_R(drill: float, h: float, plate: float = PLATE) -> float:
    """DC resistance of a plated cylindrical via barrel of height h (mm) and finished hole `drill` (mm),
    plated radially outward by `plate`: exact annular cross-section pi * ((drill/2 + plate)^2 - (drill/2)^2)
    = pi * (drill + plate) * plate."""
    area = math.pi * (drill + plate) * plate
    return RHO * max(h, 1e-3) / max(area, 1e-9)


def via_ring_cells(g: Grid, L: dict, names: list, x: float, y: float, drill: float, size: float,
                   net: str, la: str, thick: float) -> list:
    """Where a plated via barrel meets layer `la`: [(j, i, conductance_S)] around the outer barrel
    perimeter r_bar = drill/2 + PLATE. Each perimeter arc dtheta couples to its grid cell's sub-cell
    copper centroid at r_cen by exact 2-D cylindrical spreading conductance (t/rho) * dtheta / ln(r_cen / r_bar),
    eliminating the point-via logarithmic singularity (converging to ~1% of boundary-fitted 3-D FEM).
    Falls back to bilinear via_cells() if drill <= 0 or no ring cell carries the net."""
    if drill <= 0:
        return [(j, i, G_PAD * w) for j, i, w in via_cells(g, L, names, x, y, net, la, la)]
    k = names.index(net) if net in names else -2
    r_bar = min(drill / 2 + PLATE, size / 2 - 1e-3) if size > 2e-3 else (drill / 2 + PLATE)
    M = 128
    dth_step = 2.0 * math.pi / M
    r_probe = r_bar + 1e-4
    a = L[la]
    ox, oy = g.ox[la], g.oy[la]
    arc_cnt: dict[tuple[int, int], int] = {}
    for m in range(M):
        th = (m + 0.5) * dth_step
        px = x + r_probe * math.cos(th)
        py = y + r_probe * math.sin(th)
        i = int(math.floor((px - g.x0) / g.d))
        j = int(math.floor((py - g.y0) / g.d))
        if 0 <= i < g.nx and 0 <= j < g.ny and a[j, i] == k:
            arc_cnt[(j, i)] = arc_cnt.get((j, i), 0) + 1
    if not arc_cnt:
        return [(j, i, G_PAD * w) for j, i, w in via_cells(g, L, names, x, y, net, la, la)]
    gs = thick / RHO
    out = []
    for (j, i), cnt in arc_cnt.items():
        dth = cnt * dth_step
        cx = g.X[i] + float(ox[j, i]) * g.d
        cy = g.Y[j] + float(oy[j, i]) * g.d
        rc = math.hypot(cx - x, cy - y)
        if rc > r_bar + 1e-4:
            geom = dth / math.log(rc / r_bar)
        else:
            geom = dth / (0.25 * g.d / max(r_bar, 1e-3))
        out.append((j, i, gs * geom))
    return out


def edge_frac(g: Grid, l: str, j, i, dj: int, di: int):
    """A bar between cell (j, i) and (j + dj, i + di): its copper as a fraction of a full cell's width
    (the halves in series: the harmonic mean of the two cells' fractions), and its centroid off the
    line of cell centres across the bar, in cells (y for an x bar, x for a y bar)."""
    import numpy as np
    fa, fb = g.F[l][j, i], g.F[l][j + dj, i + di]
    f = 2 * fa * fb / np.maximum(fa + fb, 1e-12)
    o = g.oy[l] if di else g.ox[l]
    off = (fa * o[j, i] + fb * o[j + dj, i + di]) / np.maximum(fa + fb, 1e-12)
    return f, off


# ---------------------------------------------------------------- the solve

@dataclass
class Result:
    drop: float
    area: float
    stretches: list
    kcl: float
    amps: float
    K: dict                  # layer -> sheet current density |K| A/mm per cell
    L: dict
    g: Grid
    cells: dict
    path: list
    V: dict = None           # layer -> potential per cell (nan off the solved copper)
    board: Board = None


def solve(b: Board, d: float, src: str, sink: str, through: list, amps: float, box=None) -> Result:
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.sparse.linalg import splu
    L, names, g, cells = raster(b, d, box)
    for p in [src, sink] + [q for ab in through for q in ab]:
        if p not in cells:
            raise SystemExit(f"pcb current: no pad {p} on the board")
    named = list(dict.fromkeys([src, sink] + [q for ab in through for q in ab]))
    lays = list(L)
    base = {}
    nid = 0
    for l in lays:
        base[l] = nid; nid += g.nx * g.ny
    def cid(l, j, i):
        return base[l] + j * g.nx + i
    rows, cols, vals = [], [], []
    xy = np.zeros((nid, 2))
    for l in lays:
        jj, ii = np.meshgrid(np.arange(g.ny), np.arange(g.nx), indexing="ij")
        xy[base[l]:base[l] + g.nx * g.ny, 0] = g.X[ii].ravel()
        xy[base[l]:base[l] + g.nx * g.ny, 1] = g.Y[jj].ravel()
        a = L[l]; gs = b.thick[l] / RHO
        for dj, di in ((0, 1), (1, 0)):
            A, B = a[: g.ny - dj, : g.nx - di], a[dj:, di:]
            m = (A >= 0) & (A == B)
            j, i = np.nonzero(m)
            rows.append(cid(l, j, i)); cols.append(cid(l, j + dj, i + di))
            vals.append(gs * edge_frac(g, l, j, i, dj, di)[0] / pad_shorten(g, cells, named, l, j, i, dj, di))
    # vias: per-layer barrel nodes coupled around the excised drill perimeter, joined across spanned layers
    order = stack(b)
    z = zs(b)
    extra = []
    for x, y, size, drill, net, *span in b.vias:
        sp = spanned(b, span[0] if span else ())
        vn = {}
        for la in sp:
            vc = via_ring_cells(g, L, names, x, y, drill, size, net, la, b.thick[la])
            if not vc:
                continue
            vn[la] = nid; extra.append((x, y)); nid += 1
            for j, i, gl in vc:
                rows.append(np.array([cid(la, j, i)])); cols.append(np.array([vn[la]])); vals.append(np.array([gl]))
        for la, lb in zip(sp, sp[1:]):
            if la not in vn or lb not in vn:
                continue
            gv = 1.0 / via_barrel_R(drill, abs(z[la] - z[lb]))
            rows.append(np.array([vn[la]])); cols.append(np.array([vn[lb]])); vals.append(np.array([gv]))
    for key, (p, jj, ii) in cells.items():
        if p.plated and len(p.layers) > 1:
            for la, lb in zip(order, order[1:]):
                rows.append(cid(la, jj, ii)); cols.append(cid(lb, jj, ii)); vals.append(np.full(len(jj), 1e3))
    # pad nodes for the named pads
    named = list(dict.fromkeys([src, sink] + [q for ab in through for q in ab]))
    pnode = {}
    for k in named:
        p, jj, ii = cells[k]
        pnode[k] = nid; extra.append((p.x, p.y)); nid += 1
        for l in p.layers:
            rows.append(cid(l, jj, ii)); cols.append(np.full(len(jj), pnode[k])); vals.append(np.full(len(jj), G_PAD))
    for a_, b_ in through:
        rows.append(np.array([pnode[a_]])); cols.append(np.array([pnode[b_]])); vals.append(np.array([G_LINK]))
    xy = np.vstack([xy, np.array(extra)])
    r = np.concatenate(rows).astype(np.int64); c = np.concatenate(cols).astype(np.int64); v = np.concatenate(vals)
    n = nid
    G = coo_matrix((v, (r, c)), shape=(n, n)).tocsr()
    G = G + G.T
    _, comp = connected_components(G, directed=False)
    keep = np.nonzero(comp == comp[pnode[src]])[0]
    if comp[pnode[sink]] != comp[pnode[src]]:
        raise SystemExit(f"pcb current: {src} and {sink} are not joined by copper and the --through links; nothing flows")
    Gk = G[keep][:, keep].tocsr()
    lap = -Gk
    deg = np.asarray(Gk.sum(axis=1)).ravel()
    lap.setdiag(deg)
    pos = {int(k): i for i, k in enumerate(keep)}
    s_i, t_i = pos[pnode[src]], pos[pnode[sink]]
    rhs = np.zeros(len(keep)); rhs[s_i] = amps
    free = np.ones(len(keep), bool); free[t_i] = False
    A = lap[free][:, free].tocsc()
    V = np.zeros(len(keep))
    V[free] = splu(A, permc_spec="MMD_AT_PLUS_A", options={"SymmetricMode": True}).solve(rhs[free])
    res = lap @ V
    res[t_i] += amps                     # the sink takes I out
    kcl = float(np.max(np.abs(res - rhs * (np.arange(len(keep)) == s_i))))
    Vall = np.full(n, np.nan); Vall[keep] = V
    # edge currents and the moment
    coo = Gk.tocoo()
    up = coo.row < coo.col
    ea, eb, eg = coo.row[up], coo.col[up], coo.data[up]
    I = eg * (V[ea] - V[eb])
    P = xy[keep]
    m = 0.5 * np.sum(I * (P[ea, 0] * P[eb, 1] - P[ea, 1] * P[eb, 0]))
    ps, pt = P[s_i], P[t_i]
    m += 0.5 * amps * (pt[0] * ps[1] - pt[1] * ps[0])      # the source, sink to src
    area = abs(m) / amps
    Vg = {l: Vall[base[l]:base[l] + g.nx * g.ny].reshape(g.ny, g.nx) for l in lays}
    # sheet current per cell
    K = {}
    for l in lays:
        acc_x = np.zeros(g.nx * g.ny); acc_y = np.zeros(g.nx * g.ny)
        lo, hi = base[l], base[l] + g.nx * g.ny
        ga, gb = keep[ea], keep[eb]
        sel = (ga >= lo) & (ga < hi) & (gb >= lo) & (gb < hi)
        a0, b0, ii_ = ga[sel] - lo, gb[sel] - lo, I[sel]
        horiz = (b0 - a0) == 1
        for arr, msk in ((acc_x, horiz), (acc_y, ~horiz)):
            np.add.at(arr, a0[msk], ii_[msk] / 2)
            np.add.at(arr, b0[msk], ii_[msk] / 2)
        K[l] = (np.hypot(acc_x, acc_y) / d).reshape(g.ny, g.nx)
    # stretches: the copper between consecutive pads of the path
    path = [src] + [q for ab in through for q in ab] + [sink]
    st = []
    for a_, b_ in zip(path[::2], path[1::2]):
        st.append((a_, b_, float(Vall[pnode[a_]] - Vall[pnode[b_]])))
    drop = float(Vall[pnode[src]] - Vall[pnode[sink]])
    return Result(drop, area, st, kcl, amps, K, L, g, cells, path, Vg, b)


def trace_check(d: float) -> tuple[float, float]:
    """A plain 10 x 0.5 mm trace on 35 um, end pads 0.5 x 0.5: solved, and rho L / (w t) between the pad centres."""
    b = Board(thick={"F.Cu": T_GUESS})
    b.pads = [Pad("P", "1", 0.0, 0.0, 0, "rect", 0.5, 0.5, ["F.Cu"], "N", False),
              Pad("P", "2", 10.0, 0.0, 0, "rect", 0.5, 0.5, ["F.Cu"], "N", False)]
    b.segs = [(0.0, 0.0, 10.0, 0.0, 0.5, "F.Cu", "N")]
    r = solve(b, d, "P.1", "P.2", [], 1.0, box=(-1, -1.05, 11, 1.05))
    want = RHO * (10.0 - 0.5) / (0.5 * T_GUESS)        # the pads are perfect, so pad edge to pad edge
    return r.drop, want


# ---------------------------------------------------------------- AC: partial inductance on the raster

MU = 1e-10             # mu0 / 4 pi, H/mm
TOL = 1e-4             # the true residual an AC solve stops at: against 1e-5, L and M move under 1e-4 of themselves, R 4e-4 (dsp-g474 --all)
RESID_FAIL = 1e-3      # a solve whose true residual is above this is refused, not reported
LU_PROBE = 1e-15       # the nodes' factor is good when a test solve's normwise backward error is under this (factor(): 300 times the largest measured, 3e-18)


def zs(b: Board) -> dict:
    """Each copper layer's height above the bottom copper, mm: the stackup's when the file has one,
    else spread evenly over the board's thickness (F.Cu on top, B.Cu at 0)."""
    if b.z:
        return b.z
    def key(n):
        if n == "F.Cu":
            return -1
        if n == "B.Cu":
            return 10 ** 6
        m = re.match(r"In(\d+)\.Cu", n)
        return int(m.group(1)) if m else 10 ** 5
    order = sorted(b.thick, key=key)
    if len(order) == 4:                       # no stackup: JLC's 4-layer 1.6 mm (JLC04161H-7628), 0.2104 / 1.065 / 0.2104
        t = [0.2104, 1.065, 0.2104]
        scale = b.board_t / sum(t) if b.board_t and abs(b.board_t - 1.6) > 0.05 else 1.0
        h = [sum(t[k:]) * scale for k in range(3)] + [0.0]
        return dict(zip(order, h))
    n = max(1, len(order) - 1)
    return {l: b.board_t * (1 - k / n) for k, l in enumerate(order)}


def stack(b: Board) -> list:
    """The copper layers top to bottom, by height."""
    z = zs(b)
    return sorted(b.thick, key=lambda l: -z.get(l, 0.0))


def spanned(b: Board, span=()) -> list:
    """The copper layers a via crosses, top to bottom: every one between its two named layers (a through
    via names F.Cu and B.Cu; a blind or buried one its own pair)."""
    st = stack(b)
    if not span or any(l not in st for l in span):
        return st
    a, c = sorted(st.index(l) for l in span)
    return st[a:c + 1]


def _gf(z, rho):
    import numpy as np
    return z * np.arcsinh(z / rho) - np.sqrt(z * z + rho * rho)


def m_par(a1, a2, b1, b2, rho):
    """Mutual inductance, H, of two parallel filaments along one axis spanning [a1, a2] and [b1, b2] mm,
    rho mm apart (Neumann's integral in closed form; Grover)."""
    return MU * (_gf(a2 - b1, rho) - _gf(a2 - b2, rho) - _gf(a1 - b1, rho) + _gf(a1 - b2, rho))


def kernel(na: int, nperp: int, d: float, dz: float, t: float, near: int = 4, m: int = 8):
    """Partial mutual inductance between two cell bars carrying current along one axis: a bar is d long,
    d wide, t thick, centred on a cell boundary. Indexed [perp + nperp - 1, along + na - 1]. Far bars are
    filaments at their centres; within `near` cells each bar is m filaments across its width, and a
    filament with itself takes the geometric mean distance of its strip, 0.2235 (w + t)."""
    import numpy as np
    # even in both offsets, so one quadrant is computed and mirrored
    pa = np.arange(na)[None, :] * d
    pq = np.arange(nperp)[:, None] * d
    rho = np.sqrt(pq * pq + dz * dz)
    rho = np.where(rho == 0, 0.2235 * (d + t), rho)
    K = m_par(-d / 2, d / 2, pa - d / 2, pa + d / 2, rho)
    a1, q1 = min(na, near + 1), min(nperp, near + 1)
    sa, sq = pa[:, :a1], pq[:q1, :]
    u = (np.arange(m) + 0.5) / m * d - d / 2
    gm = 0.2235 * (d / m + t)
    acc = np.zeros((q1, a1))
    for uk in u:
        for vk in u:
            r = np.sqrt((sq + vk - uk) ** 2 + dz * dz)
            r = np.where(r < 1e-9, gm, r)
            acc += m_par(-d / 2, d / 2, sa - d / 2, sa + d / 2, r)
    K[:q1, :a1] = acc / (m * m)
    K = np.concatenate([K[:, :0:-1], K], axis=1)
    return np.concatenate([K[:0:-1, :], K], axis=0)


@dataclass
class AC:
    f: float
    Z: complex               # V / I at the source, ohm
    Z_energy: complex        # I^T Z I / I^2, the same number by reciprocity: the check
    iters: int
    resid: float
    Kx: dict                 # layer -> complex sheet current along x per cell, A/mm
    Ky: dict
    stretches: list          # (a, b, complex V(a) - V(b))
    V: dict = None           # layer -> complex potential per cell
    I: object = None         # complex current per edge (the network's own order, see Net)
    emf: complex = 0j        # the source filament's own induced drop, V / I
    links: list = None       # (a, b, complex V(a) - V(b)) across each --through part
    skipped: list = None     # (a, b, why): --through pairs that got no strip; the loop is open there

    @property
    def R(self):
        return self.Z.real

    @property
    def Lh(self):
        return self.Z.imag / (2 * math.pi * self.f)


def solve_ac(b: Board, d: float, src: str, sink: str, through: list, amps: float, freqs: list, box=None, tol=None, log=None):
    """The same network as solve(), every copper edge a bar with resistance and partial inductance:
    V_a - V_b = R_e I_e + j w sum_k M_ek I_k over every bar parallel to it (sheet bars along x couple
    with x, along y with y, on every layer pair; vias with vias), the M I product a 2-D FFT convolution
    per layer pair because the grid is uniform. The source closes the loop from --out back to --in as
    a filament (horizontal on the --in pad's layer, vertical between layers) carrying I, so the loop
    and its inductance are whole. GMRES on [Z -A; A^T 0], preconditioned by the same system with Z
    cut to its diagonal (a sparse LU per frequency), run on the bar currents alone (the potentials
    follow), stopped by the whole system's true residual. A --through part is a strip of bars LEAD wide
    from its pad centre to its other pad's (x then y, on the pad's layer) carrying its own current,
    so the loop has no gap at the chip; C1's body (the source) is a strip as wide as its pad. Pads'
    stiff links and plated pads' layer joins are resistors only. One port of system() (ports())."""
    import time
    S = system(b, d, [(src, sink)], through, box=box, log=log)
    out = []
    x0 = None
    for f in freqs:
        t1 = time.time()
        fs = S.at(f, tol)
        s = fs.solve([amps], x0)
        x0 = s["x"]
        Z = s["Vport"][0] / amps
        Ze = s["energy"] / amps ** 2
        Kx, Ky = S.sheet(s["x"])
        Vall = S.potentials(s["Vk"])
        Vg = {l: Vall[S.base[l]:S.base[l] + S.N].reshape(S.g.ny, S.g.nx) for l in S.lays}
        path = [src] + [q for ab in through for q in ab] + [sink]
        st = [(a_, b_, complex(Vall[S.pnode[a_]] - Vall[S.pnode[b_]])) for a_, b_ in zip(path[::2], path[1::2])]
        lk = [(a_, b_, complex(Vall[S.pnode[a_]] - Vall[S.pnode[b_]])) for a_, b_ in through]
        w = 2 * math.pi * f
        out.append(AC(f, complex(Z), complex(Ze), s["it"], s["resid"], Kx, Ky, st, Vg, s["x"], complex(1j * w * s["emf"][0] / amps), lk, list(S.skipped)))
        if log:
            log(f"  {f:>12,.0f} Hz  R {Z.real * 1e3:8.3f} mOhm  L {Z.imag / w * 1e9:7.3f} nH  ({s['it']} iterations, residual {s['resid']:.1e}, {time.time() - t1:.1f} s)")
    net = S.net(through, src, sink, amps)
    for r in out:
        r.net = net
    S.close()
    return out, (S.L, S.names, S.g, S.cells)


def lines_out() -> None:
    """Each line out as it is printed, into a pipe or a file too: a solve that takes minutes is then
    never silent to whoever started it (an agent reads a pipe, and a pipe is block-buffered)."""
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(line_buffering=True)
        except (AttributeError, ValueError):
            pass


class _Sys:
    pass


class _Lazy:
    """A list whose items are made when asked for: fn(k), kept when keep. What a source needs only when
    it is driven (its field on every bar) is then not made for the sources that are only read."""
    def __init__(self, n, fn, keep=True):
        self.n, self.fn, self.keep, self.got = n, fn, keep, {}
    def __len__(self):
        return self.n
    def __getitem__(self, k):
        if not self.keep:
            return self.fn(k)
        if k not in self.got:
            self.got[k] = self.fn(k)
        return self.got[k]
    def __iter__(self):
        return (self[k] for k in range(self.n))


COARSE_ON = True       # mesh plain pour coarse in the AC solve (system(coarse=))
COARSE = 0.8           # mm, the largest coarse cell: 2, 4, 8 grid cells while that wide or less (0.2-0.8 mm at 0.1)
C_ALPHA = 3.0          # a coarse cell is at most 1 / C_ALPHA of its distance to the nearest feature
C_MARGIN = 0.5         # mm: and at least this far from a feature on its own layer


def leaves(b: Board, g: Grid, L: dict, lines=(), largest=COARSE, alpha=C_ALPHA, margin=C_MARGIN) -> dict:
    """Where the grid may be coarse: {layer: (size, origin)}, size per cell (0 no copper, 1 a grid cell,
    s a coarse cell s x s, aligned to multiples of s), origin per cell the flat index of its coarse cell's
    first (top-left) cell (its own index when fine). A coarse cell is plain pour: every cell in it full
    copper of one net, at least `margin` mm from a feature on its layer and at least alpha x its size from
    every feature, a feature on another layer counted at sqrt(lateral^2 + dz^2). Features: a copper cell
    that is not full or that touches another net or bare board (a pour's edge, a track, a gap), every
    pad's cells, every via's, and the cells along `lines` ((x0, y0, x1, y1, w, layer), the strips a
    part or a source draws). There the current turns or crowds; over a pour's interior it is smooth."""
    import numpy as np
    from scipy import ndimage
    d = g.d
    sizes = [s_ for s_ in (8, 4, 2) if s_ * d <= largest + 1e-9]
    z = zs(b)
    lays = list(L)
    feat = {}
    for l in lays:
        a = L[l]
        cu = a >= 0
        e = cu & (g.F[l] < 0.999)
        for dj, di in ((0, 1), (1, 0)):
            ne_ = np.zeros_like(cu)
            ne_[: g.ny - dj, : g.nx - di] = a[: g.ny - dj, : g.nx - di] != a[dj:, di:]
            e |= cu & ne_
            sh = np.zeros_like(cu); sh[dj:, di:] = ne_[: g.ny - dj, : g.nx - di]
            e |= cu & sh
        e[0, :] |= cu[0, :]; e[-1, :] |= cu[-1, :]; e[:, 0] |= cu[:, 0]; e[:, -1] |= cu[:, -1]
        feat[l] = e
    for p in b.pads:                                     # the pad's square, any rotation, and a cell more
        r = max(p.w, p.h) / 2 + 2 * d
        sl, XX, YY = g.window(p.x - r, p.y - r, p.x + r, p.y + r)
        for l in p.layers:
            if l in feat:
                feat[l][sl] |= (np.abs(XX - p.x) <= r) & (np.abs(YY - p.y) <= r)
    for x, y, size, drill, net, *span in b.vias:
        r = size / 2 + d
        sl, XX, YY = g.window(x - r, y - r, x + r, y + r)
        for l in spanned(b, span[0] if span else ()):
            if l in feat:
                feat[l][sl] |= (XX - x) ** 2 + (YY - y) ** 2 <= r * r
    for x0, y0, x1, y1, w, l in lines:
        if l in feat:
            r = w / 2 + d
            sl, XX, YY = g.window(min(x0, x1) - r, min(y0, y1) - r, max(x0, x1) + r, max(y0, y1) + r)
            feat[l][sl] |= _seg_mask(XX, YY, x0, y0, x1, y1, r)
    dist = {l: ndimage.distance_transform_edt(~feat[l]) * d for l in lays}
    out = {}
    for l in lays:
        a = L[l]
        D = dist[l].copy()
        for l2 in lays:
            if l2 != l:
                D = np.minimum(D, np.sqrt(dist[l2] ** 2 + (z[l] - z[l2]) ** 2))
        full = (a >= 0) & (g.F[l] > 0.999) & (dist[l] >= margin)
        size = np.where(a >= 0, 1, 0).astype(np.int32)
        origin = np.arange(g.nx * g.ny).reshape(g.ny, g.nx)
        free = np.ones((g.ny, g.nx), bool)
        for s_ in sizes:
            ny_, nx_ = g.ny // s_ * s_, g.nx // s_ * s_
            if not ny_ or not nx_:
                continue
            ok = full & (D >= alpha * s_ * d) & free
            blk = ok[:ny_, :nx_].reshape(ny_ // s_, s_, nx_ // s_, s_)
            an = a[:ny_, :nx_].reshape(ny_ // s_, s_, nx_ // s_, s_)
            good = blk.all(axis=(1, 3)) & (an == an[:, :1, :, :1]).all(axis=(1, 3))
            m = np.zeros((g.ny, g.nx), bool)
            m[:ny_, :nx_] = np.repeat(np.repeat(good, s_, 0), s_, 1)
            size[m] = s_
            jj, ii = np.nonzero(m)
            origin[jj, ii] = (jj // s_ * s_) * g.nx + ii // s_ * s_
            free &= ~m
        out[l] = (size, origin)
    return out


def system(b: Board, d: float, sources: list, through: list, box=None, log=None, link_L=None, link_w=None, keep_all=False, coarse=None):
    """The board's copper as one network, built once for any number of sources: each source (IN, OUT)
    a filament from OUT's pad centre to IN's (x then y on IN's layer, vertical between layers) carrying
    the current it is driven with, injected at IN and drawn at OUT; each --through pair (A, B) a strip
    of bars from A to B (link_w[(A, B)] wide, default LEAD) joined by a 1 uOhm link, its part's own
    inductance link_L[(A, B)] (H) in series on that link. Every source's own pads and the links stay
    in the network whichever source is driven, so N sources driven one at a time give the N x N port
    impedance matrix of one board (ports()), and the operator, its kernels and its preconditioner are
    the same for every right-hand side. Each connected piece of copper the sources touch keeps one node
    at 0 V: the OUT pad of its first source. Returns the system; .at(f) gives the solver at f.

    coarse (default COARSE_ON): plain pour is meshed in cells of COARSE sizes (leaves()), each one node;
    a bar between two cells of which one is coarse is a strip as wide as their shared face from centre to
    centre, R = rho len / (w t), and its field and the field it reads are those of the grid cells it
    covers carrying its current evenly (the same FFT product on the same grid: M between coarse bars is
    the grid's own, a Galerkin coarsening, symmetric)."""
    import numpy as np
    from scipy import fft as sfft
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from concurrent.futures import ThreadPoolExecutor
    import time
    link_L = link_L or {}
    link_w = link_w or {}
    L, names, g, cells = raster(b, d, box)
    for p in [q for s_ in sources for q in s_] + [q for ab in through for q in ab]:
        if p not in cells:
            raise SystemExit(f"pcb current: no pad {p} on the board")
    named = list(dict.fromkeys([q for s_ in sources for q in s_] + [q for ab in through for q in ab]))
    lays = list(L)
    z = zs(b)
    order = stack(b)
    N = g.nx * g.ny
    base = {l: k * N for k, l in enumerate(lays)}
    nid = len(lays) * N
    def cid(l, j, i):
        return base[l] + j * g.nx + i
    E = []      # (a, b, R, kind, layer, j, i[, fraction, offset, length, coarse]) arrays per group; kind 0 x, 1 y, 2 via, 3 lumped
    if coarse is None:
        coarse = COARSE_ON
    lv = None
    if coarse:
        lines = []
        for s_in, s_out in sources:
            pin, pout = cells[s_in][0], cells[s_out][0]
            w_ = min(pin.w, pin.h)
            lines += [(pout.x, pout.y, pin.x, pout.y, w_, pin.layers[0]), (pin.x, pout.y, pin.x, pin.y, w_, pin.layers[0])]
        for a_, b_ in through:
            pa, pb = cells[a_][0], cells[b_][0]
            w_ = link_w.get((a_, b_), LEAD)
            lines += [(pa.x, pa.y, pb.x, pa.y, w_, pa.layers[0]), (pb.x, pa.y, pb.x, pb.y, w_, pa.layers[0])]
        lv = leaves(b, g, L, lines, COARSE, C_ALPHA, C_MARGIN)
    c_flat, c_w, c_ptr, c_L = [], [], [0], []          # coarse bars: their grid slots (flat index, weight) and self
    c_aux, c_auxw, c_side = [], [], []                 # and the larger cell's potential read at the bar's line: the
                                                       # neighbouring cell across it, its weight, the end (0 a, 1 b)
    kq = {}
    def cself(l, k, cols):
        """A coarse bar's own M from the grid's kernel: its slots k rows by cols (along offset, covered
        fraction), each row 1 / k of the current."""
        key = (l, k, cols)
        if key not in kq:
            if l not in kq:
                kq[l] = kernel(17, 17, d, 0.0, b.thick[lays[l]])       # [perp + 16, along + 16]
            K_ = kq[l]
            r_ = np.repeat(np.arange(k), len(cols)); c_ = np.tile([c for c, _ in cols], k)
            w_ = np.tile([f for _, f in cols], k) / k
            kq[key] = float(w_ @ K_[(r_[:, None] - r_[None, :]) + 16, (c_[:, None] - c_[None, :]) + 16] @ w_)
        return kq[key]
    def ghost(l, kind, gL, sL, line):
        """A coarse cell's potential read at a point off its centre on a bar's line (lateral coordinate
        `line`, cells, along at the cell's centre): linear in the cells around, exact for a uniform field
        (barycentric on the centre, the cell across and that one's neighbour along, so the three do not
        sit on one line). ([neighbour node], [weight]); the cell's own weight is 1 less their sum."""
        a, (size, origin) = L[l], lv[l]
        def at(lat_, al_):
            jj_, ii_ = (lat_, al_) if kind == 0 else (al_, lat_)
            if not (0 <= jj_ < g.ny and 0 <= ii_ < g.nx) or a[jj_, ii_] != a.ravel()[gL]:
                return None
            o_ = int(origin[jj_, ii_]); s_ = int(size[jj_, ii_])
            lj, li = o_ // g.nx, o_ % g.nx
            return (o_, (lj if kind == 0 else li) + s_ / 2, (li if kind == 0 else lj) + s_ / 2, s_)
        lj, li = gL // g.nx, gL % g.nx
        latL, alL = (lj if kind == 0 else li), (li if kind == 0 else lj)
        cl, ca_ = latL + sL / 2, alL + sL / 2
        dl = line - cl
        if abs(dl) < 1e-9:
            return [], []
        nb = at(latL + sL if dl > 0 else latL - 1, alL + sL // 2)
        if nb is None:
            return [], []
        o1, l1, a1, s1 = nb
        if abs(a1 - ca_) < 1e-9:                        # across and in line: two points
            return [base[l] + o1], [dl / (l1 - cl)]
        lat_n = latL + sL if dl > 0 else latL - 1
        nb2 = at(lat_n, int(math.floor(a1 - s1 / 2)) - 1 if a1 > ca_ else int(math.floor(a1 + s1 / 2)))
        if nb2 is None:
            return [base[l] + o1], [dl / (l1 - cl)]
        o2, l2, a2, _ = nb2
        det = (a1 - ca_) * (l2 - cl) - (a2 - ca_) * (l1 - cl)
        if abs(det) < 1e-9:
            return [base[l] + o1], [dl / (l1 - cl)]
        w1 = (0.0 * (l2 - cl) - (a2 - ca_) * dl) / det            # q - centre = (0 along, dl lateral)
        w2 = ((a1 - ca_) * dl - 0.0 * (l1 - cl)) / det
        return [base[l] + o1, base[l] + o2], [w1, w2]
    for l in lays:
        a = L[l]; rs = RHO / b.thick[l]; kl = lays.index(l)
        for kind, (dj, di) in enumerate(((0, 1), (1, 0))):
            A_, B_ = a[: g.ny - dj, : g.nx - di], a[dj:, di:]
            j, i = np.nonzero((A_ >= 0) & (A_ == B_))
            if lv is not None:
                size, origin = lv[l]
                oa, ob = origin[j, i], origin[j + dj, i + di]
                fine = (size[j, i] == 1) & (size[j + dj, i + di] == 1)
                cross = ~fine & (oa != ob)
                # the bars between two cells, one of them coarse: one per pair of cells, as wide as their face
                key = oa[cross] * N + ob[cross]
                uk, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
                lat = (j if kind == 0 else i)[cross]
                lo = np.full(len(uk), 1 << 30); np.minimum.at(lo, inv, lat)
                ga, gb = uk // N, uk % N
                sa, sb = size.ravel()[ga], size.ravel()[gb]
                if kind == 0:
                    ca = g.x0 + ((ga % g.nx) + sa / 2) * d; cb = g.x0 + ((gb % g.nx) + sb / 2) * d; org, nn = g.x0, g.nx
                else:
                    ca = g.y0 + ((ga // g.nx) + sa / 2) * d; cb = g.y0 + ((gb // g.nx) + sb / 2) * d; org, nn = g.y0, g.ny
                cj, ci = [], []
                for q in range(len(uk)):
                    k = int(cnt[q]); x0_, x1_ = ca[q], cb[q]
                    k0 = int(math.floor((x0_ - org) / d - 0.5)); k1 = int(math.ceil((x1_ - org) / d - 0.5))
                    cols = []
                    for kb in range(max(0, k0), min(nn - 1, k1 + 1)):
                        c0 = org + (kb + 0.5) * d
                        ov = min(x1_, c0 + d) - max(x0_, c0)
                        if ov > 1e-9:
                            cols.append((kb, round(ov / d, 9)))
                    rows = np.arange(int(lo[q]), int(lo[q]) + k)
                    kk = np.array([c for c, _ in cols]); ff = np.array([f for _, f in cols])
                    if kind == 0:
                        fl = (rows[:, None] * g.nx + kk[None, :]).ravel()
                    else:
                        fl = (kk[None, :] * g.nx + rows[:, None]).ravel()
                    c_flat.append(fl); c_w.append(np.tile(ff, k) / k); c_ptr.append(c_ptr[-1] + len(fl))
                    c_L.append(cself(kl, k, tuple((c - cols[0][0], f) for c, f in cols)))
                    cj.append(int(lo[q]) if kind == 0 else int(ga[q] // g.nx)); ci.append(int(ga[q] % g.nx) if kind == 0 else int(lo[q]))
                    # the larger cell's node is at its centre, off the bar's line: its potential at the line is
                    # read between it and the cell across (linear), so a field along the face drives nothing
                    # through the bar (one node for a whole face would short the face's cells together)
                    aux, auxw, side = [], [], 0
                    if sa[q] != sb[q]:
                        side = 0 if sa[q] > sb[q] else 1
                        gL, sL = (ga[q], sa[q]) if side == 0 else (gb[q], sb[q])
                        aux, auxw = ghost(l, kind, int(gL), int(sL), lo[q] + k / 2)
                    c_aux.append(aux); c_auxw.append(auxw); c_side.append(side)
                nq = len(uk)
                if nq:
                    E.append((base[l] + ga, base[l] + gb, rs * (cb - ca) / (cnt * d), np.full(nq, kind), np.full(nq, kl),
                              np.array(cj), np.array(ci), np.ones(nq), np.zeros(nq), np.ones(nq), np.arange(len(c_L) - nq, len(c_L))))
                j, i = j[fine], i[fine]
            fr_, of_ = edge_frac(g, l, j, i, dj, di)
            ln_ = pad_shorten(g, cells, named, l, j, i, dj, di)
            rk_ = getattr(g, "rk", None)                 # a caller's own factor on each cell's sheet resistance (pcb coupling: a track as its width and length say)
            rk_ = 1.0 if rk_ is None else 0.5 * (rk_[l][j, i] + rk_[l][j + dj, i + di])
            E.append((cid(l, j, i), cid(l, j + dj, i + di), rs * ln_ / fr_ * rk_, np.full(len(j), kind), np.full(len(j), kl), j, i, fr_, of_, ln_))
    vias = []   # (x, y, z0, z1, r) per via edge, lower to upper
    vxy = {}    # a via's node on a layer -> (x, y, layer index)
    for x, y, size, drill, net, *span in b.vias:
        # one barrel bar per layer pair between the via's own node on each layer, at its centre; each node
        # joined to the cells around the excised barrel perimeter by cylindrical spreading conductance
        sp = spanned(b, span[0] if span else ())
        vn = {}
        for la in sp:
            vc = via_ring_cells(g, L, names, x, y, drill, size, net, la, b.thick[la])
            if not vc:
                continue
            vn[la] = nid; vxy[nid] = (x, y, lays.index(la)); nid += 1
            for j, i, gl in vc:
                E.append((np.array([cid(la, j, i)]), np.array([vn[la]]), np.array([1.0 / gl]), np.array([3]), np.array([0]), np.array([j]), np.array([i])))
        for la, lb in zip(sp, sp[1:]):
            if la not in vn or lb not in vn:
                continue
            h = max(abs(z[la] - z[lb]), 1e-3)
            rv = via_barrel_R(drill, h)
            E.append((np.array([vn[lb]]), np.array([vn[la]]), np.array([rv]), np.array([2]), np.array([len(vias)]), np.array([0]), np.array([0])))
            vias.append((x, y, z[lb], z[la], (drill + PLATE) / 2))
    for key, (p, jj, ii) in cells.items():
        if p.plated and len(p.layers) > 1:
            for la, lb in zip(order, order[1:]):
                E.append((cid(lb, jj, ii), cid(la, jj, ii), np.full(len(jj), 1e-3), np.full(len(jj), 3), np.zeros(len(jj), int), jj, ii))
    pnode = {}
    for k in named:
        p, jj, ii = cells[k]
        pnode[k] = nid; nid += 1
        for l in p.layers:
            E.append((cid(l, jj, ii), np.full(len(jj), pnode[k]), np.full(len(jj), 1 / G_PAD), np.full(len(jj), 3), np.zeros(len(jj), int), jj, ii))
    for a_, b_ in through:
        E.append((np.array([pnode[a_]]), np.array([pnode[b_]]), np.array([1 / G_LINK]), np.array([3]), np.array([0]), np.array([0]), np.array([0])))
    E = [e if len(e) == 10 else e + (np.ones(len(e[0])), np.zeros(len(e[0])), np.ones(len(e[0]))) for e in E]
    E = [e if len(e) == 11 else e + (np.full(len(e[0]), -1),) for e in E]
    ea, eb, R, kind, lay_, ej, ei, fr, of, ln, cx = (np.concatenate([e[k] for e in E]) for k in range(11))
    cx = cx.astype(np.int64)
    ea = ea.astype(np.int64); eb = eb.astype(np.int64)
    G = coo_matrix((1 / R, (ea, eb)), shape=(nid, nid)).tocsr()
    _, comp = connected_components(G + G.T, directed=False)
    for s_in, s_out in sources:
        if comp[pnode[s_out]] != comp[pnode[s_in]]:
            raise SystemExit(f"pcb current: {s_in} and {s_out} are not joined by copper and the --through links; nothing flows")
    used = list(dict.fromkeys(int(comp[pnode[s_in]]) for s_in, _ in sources))
    on = np.isin(comp[ea], used)
    ea, eb, R, kind, lay_, ej, ei, fr, of, ln, cx = ea[on], eb[on], R[on], kind[on], lay_[on], ej[on], ei[on], fr[on], of[on], ln[on], cx[on]
    keep = np.nonzero(np.isin(comp, used))[0]
    pos = np.full(nid, -1); pos[keep] = np.arange(len(keep))
    free = np.ones(len(keep), bool)
    refs = {}
    for s_in, s_out in sources:                     # one node at 0 V per piece: its first source's OUT pad
        refs.setdefault(int(comp[pnode[s_in]]), s_out)
    for r_ in refs.values():
        free[pos[pnode[r_]]] = False
    fidx = np.full(len(keep), -1); fidx[free] = np.arange(free.sum())
    ne, nf = len(ea), int(free.sum())
    ra, rb = fidx[pos[ea]], fidx[pos[eb]]
    va, vb = np.ones(ne), -np.ones(ne)
    xr, xc, xv = [], [], []
    for q_ in np.nonzero(cx >= 0)[0]:                 # a coarse bar's larger end read on its line (ghost())
        k_ = cx[q_]
        if not c_aux[k_]:
            continue
        sg_ = 1.0 if c_side[k_] == 0 else -1.0
        ws_ = float(sum(c_auxw[k_]))
        if c_side[k_] == 0:
            va[q_] = 1 - ws_
        else:
            vb[q_] = -(1 - ws_)
        for nd_, wt_ in zip(c_aux[k_], c_auxw[k_]):
            if fidx[pos[nd_]] >= 0:
                xr.append(q_); xc.append(fidx[pos[nd_]]); xv.append(sg_ * wt_)
    xr, xc, xv = np.array(xr, np.int64), np.array(xc, np.int64), np.array(xv)
    rows = np.concatenate([np.nonzero(ra >= 0)[0], np.nonzero(rb >= 0)[0], xr])
    colsA = np.concatenate([ra[ra >= 0], rb[rb >= 0], xc])
    valsA = np.concatenate([va[ra >= 0], vb[rb >= 0], xv])
    A = coo_matrix((valsA, (rows, colsA)), shape=(ne, nf)).tocsr()
    At = A.T.tocsr()
    # the kernels, one per direction and distinct (height, thickness) pair, transformed once. Each is real
    # and even in both axes, so its spectrum is real: half the work in every product.
    sh = (sfft.next_fast_len(2 * g.ny), sfft.next_fast_len(2 * g.nx))
    t0 = time.time()
    KF = {}
    spec = {}
    kreal = {}                                      # a layer's own kernels in space, x bars then y bars: [dj + ny - 1, di + nx - 1]
    for ka, la in enumerate(lays):
        for kb, lb in enumerate(lays):
            if kb < ka:
                KF[(ka, kb)] = KF[(kb, ka)]
                continue
            dz = abs(z[la] - z[lb]); t = (b.thick[la] + b.thick[lb]) / 2
            key = (round(dz, 9), round(t, 9))
            if key not in spec:
                out = []
                for k_ in (kernel(g.nx, g.ny, d, dz, t), kernel(g.ny, g.nx, d, dz, t).T):      # [q + ny-1, p + nx-1]
                    c = np.zeros(sh)
                    c[np.ix_(np.arange(-(g.ny - 1), g.ny) % sh[0], np.arange(-(g.nx - 1), g.nx) % sh[1])] = k_
                    k1 = float(k_[g.ny, g.nx - 1] if len(out) == 0 and g.ny > 1 else k_[g.ny - 1, g.nx] if g.nx > 1 else k_[g.ny - 1, g.nx - 1])
                    out.append((sfft.fft2(c, workers=-1).real, float(k_[g.ny - 1, g.nx - 1]), k1))      # spectrum, self, one cell across
                    if dz == 0:
                        kreal.setdefault(key, []).append(k_)
                spec[key] = out
            KF[(ka, kb)] = spec[key]
    if log:
        log(f"  kernels {len(lays)} layers, {len(spec)} distinct, FFT {sh[0]} x {sh[1]}, {time.time() - t0:.1f} s")
    # the same spectra in single precision, for the Krylov steps (_at): the product's error is about 2e-7 of
    # it, and every true residual is taken in double
    spec32 = {k: [s_[0].astype(np.float32) for s_ in v] for k, v in spec.items()}
    KF32 = {}
    for ka, la in enumerate(lays):
        for kb, lb in enumerate(lays):
            dz = abs(z[la] - z[lb]); t = (b.thick[la] + b.thick[lb]) / 2
            KF32[(ka, kb)] = spec32[(round(dz, 9), round(t, 9))]
    nl = len(lays)
    sel = [[np.nonzero((kind == k) & (lay_ == l))[0] for l in range(nl)] for k in (0, 1)]
    vsel = np.nonzero(kind == 2)[0]
    vi = lay_[vsel]                          # each via bar's row in Mv
    def spread(c, width, origin, n):
        """A strip [c - width/2, c + width/2] across a line of cell centres, as each centre's share of
        it (tent weights: a strip between two centres splits by distance), so its place is not rounded."""
        ks = 33
        q = c + (np.arange(ks) + 0.5) / ks * width - width / 2 if width > 0 else np.array([c])
        uu = (q - origin) / d - 0.5
        k0 = np.floor(uu).astype(int); t_ = uu - k0
        w_ = np.zeros(n + 1)
        ok = (k0 >= 0) & (k0 < n); np.add.at(w_, k0[ok], 1 - t_[ok])
        ok = (k0 + 1 >= 0) & (k0 + 1 < n); np.add.at(w_, k0[ok] + 1, t_[ok])
        w_ = w_[:n] / len(q)
        return [(k, float(w_[k])) for k in np.nonzero(w_ > 1e-12)[0]]
    def along(a0, a1, origin, n):
        """The bars between consecutive cell centres along a line from a0 to a1: each bar's share of its
        own length the run covers (a run ending mid-bar fills that bar in part)."""
        lo, hi = min(a0, a1), max(a0, a1)
        out_ = []
        for k in range(max(0, int(math.floor((lo - origin) / d - 0.5))), min(n - 1, int(math.ceil((hi - origin) / d - 0.5)) + 1)):
            c0 = origin + (k + 0.5) * d
            ov = min(hi, c0 + d) - max(lo, c0)
            if ov > 1e-12:
                out_.append((k, ov / d))
        return out_
    def stair(pa, pb, layer, width):
        """A part's body as bars: from pad a's centre to pad b's along x then y on `layer`, `width` mm
        wide, at the pads' own coordinates (spread over the cells by tent weights across and by covered
        length along, so the strip does not jump a cell with the grid's origin). [(grid, j, i, share)]
        for a unit current a to b."""
        kl_ = lays.index(layer)
        out_ = []
        sg = 1 if pb.x > pa.x else -1
        rows_ = spread(pa.y, width, g.y0, g.ny)
        for i, li in along(pa.x, pb.x, g.x0, g.nx):
            for j, wj in rows_:
                out_.append((kl_, j, i, sg * li * wj))
        sg = 1 if pb.y > pa.y else -1
        cols_ = spread(pb.x, width, g.x0, g.nx)
        for j, lj in along(pa.y, pb.y, g.y0, g.ny):
            for i, wi in cols_:
                out_.append((nl + kl_, j, i, sg * lj * wi))
        return out_
    # each source a filament out pad to in pad, for a unit current: its horizontal bars per grid, its
    # vertical one (between the two pads' layers) a bar beside the vias
    # (kept as its few grid entries: a row of Hs, sources x the 2 nl grids' cells; a board has hundreds of
    # sources and millions of cells, and a dense grid per source was 13 GB on a 547-part board)
    from scipy.sparse import csr_matrix as _csr
    hr, hc, hv, src_v = [], [], [], []
    for ks_, (s_in, s_out) in enumerate(sources):
        pin, pout = cells[s_in][0], cells[s_out][0]
        lin, lout = pin.layers[0], pout.layers[0]
        for k_, j, i, w_ in stair(pout, pin, lin, min(pin.w, pin.h)):      # x then y per layer, signed amps
            hr.append(ks_); hc.append(k_ * N + j * g.nx + i); hv.append(w_)
        src_v.append((pout.x, pout.y, min(z[lin], z[lout]), max(z[lin], z[lout]), 0.25, 1.0 if z[lin] > z[lout] else -1.0)
                     if abs(z[lin] - z[lout]) > 1e-9 else None)
    # each --through part as bars too, carrying its own (unknown) current: lead-wide, 0.4 mm
    Hs = _csr((np.array(hv, float), (np.array(hr, np.int64), np.array(hc, np.int64))), shape=(len(sources), 2 * nl * N))
    Hs.sum_duplicates()
    def src_grids(k):
        """Source k's filament on the 2 nl grids, dense (x per layer, then y)."""
        row = Hs.getrow(k)
        flat = np.zeros(2 * nl * N)
        flat[row.indices] = row.data
        return [flat[q * N: (q + 1) * N].reshape(g.ny, g.nx) for q in range(2 * nl)]
    src_on = np.zeros(2 * nl, bool)
    src_on[np.unique(Hs.indices // N)] = True
    fe, fk, fj, fi, fw = [], [], [], [], []
    skipped = []
    link_e = {}
    for a_, b_ in through:
        pa, pb = cells[a_][0], cells[b_][0]
        e_ = np.nonzero((ea == pnode[a_]) & (eb == pnode[b_]))[0]
        if len(e_):
            link_e[(a_, b_)] = int(e_[0])
        if not len(e_) or pa.layers[0] != pb.layers[0]:
            why = (f"its pads are on {pa.layers[0]} and {pb.layers[0]}" if len(e_) else "it is off the solved copper")
            msg = (f"pcb current: WARNING: --through {a_}:{b_} has no strip: {why}. The part is a 1 uOhm link with no inductance "
                   f"and the loop is open there; L below is not a whole loop's")
            if len(e_) or len(sources) == 1:
                print("\n" + "!" * len(msg[:110]) + "\n" + msg + "\n" + "!" * len(msg[:110]), file=sys.stderr)
                if log:
                    log("  " + msg)
            skipped.append((a_, b_, why))
            continue
        for k_, j, i, w_ in stair(pa, pb, pa.layers[0], link_w.get((a_, b_), LEAD)):
            fe.append(int(e_[0])); fk.append(k_); fj.append(j); fi.append(i); fw.append(w_)
    fe, fk, fj, fi, fw = (np.array(v, dtype=float if n_ == 4 else np.int64) for n_, v in enumerate((fe, fk, fj, fi, fw)))
    fgrid = [np.nonzero(fk == k_)[0] for k_ in range(2 * nl)]
    sv_idx = []
    allv = list(vias)
    for v in src_v:
        sv_idx.append(len(allv) if v else None)
        if v:
            allv.append(v[:5])
    nv = len(allv)
    if nv:
        AV = np.array(allv, float).reshape(nv, 5)
        rr = np.hypot(AV[:, 0][:, None] - AV[:, 0][None, :], AV[:, 1][:, None] - AV[:, 1][None, :])
        rmax = np.maximum(AV[:, 4][:, None], AV[:, 4][None, :])
        Mv = m_par(AV[:, 2][:, None], AV[:, 3][:, None], AV[:, 2][None, :], AV[:, 3][None, :], np.where(rr > rmax, rr, rmax))
    else:
        Mv = np.zeros((0, 0))
    Iv_unit = np.zeros((len(sources), nv))            # each source's vertical bar, when its pads are on two layers
    for k, v in enumerate(src_v):
        if v:
            Iv_unit[k, sv_idx[k]] = v[5]
    # a layer with no bars in a direction carries no current there and nothing asks for its field: skipped
    act = [[l for l in range(nl) if len(sel[dk][l]) or len(fgrid[dk * nl + l]) or src_on[dk * nl + l]] for dk in (0, 1)]
    zero = np.zeros((g.ny, g.nx), complex)
    zero32 = np.zeros((g.ny, g.nx), np.complex64)
    acts = [(dk, l) for dk in (0, 1) for l in act[dk]]                 # the active (direction, layer) grids
    slot = {a: i for i, a in enumerate(acts)}
    pool = ThreadPoolExecutor(min(8, len(acts))) if len(acts) > 1 and sh[0] * sh[1] >= 1 << 18 else None
    def Lmul_grid(arrs, single=False):
        """arrs: 2 nl complex (ny, nx) current grids (x per layer, then y); returns the 2 nl M I grids.
        single: the FFTs and the spectra in single precision (complex64 grids in and out).
        The active grids go through one batched zero-padded FFT (the x pass over the ny real rows only,
        the y pass over the padded columns); per output grid the layer pairs' real spectra multiply and
        sum in place (a thread per output on a big grid: numpy lets go of the lock, the sum is bound by
        memory); one batched inverse comes back (the y pass whole, the x pass on the first ny rows)."""
        out = [zero32 if single else zero] * (2 * nl)
        if not acts:
            return out
        ct = np.complex64 if single else complex
        X = np.stack([arrs[dk * nl + l] for dk, l in acts]).astype(ct, copy=False)
        F = sfft.fft(sfft.fft(X, n=sh[1], axis=2, workers=-1), n=sh[0], axis=1, workers=-1)
        acc = np.empty_like(F)
        tmp = np.empty_like(F) if pool else np.empty((1,) + sh, ct)
        if single:
            kf = lambda la, lb, dk: KF32[(la, lb)][dk]
        else:
            kf = lambda la, lb, dk: KF[(la, lb)][dk][0]
        def row(ia):
            dk, la = acts[ia]
            al = act[dk]
            t_ = tmp[ia if pool else 0]
            np.multiply(F[slot[(dk, al[0])]], kf(la, al[0], dk), out=acc[ia])
            for lb in al[1:]:
                np.multiply(F[slot[(dk, lb)]], kf(la, lb, dk), out=t_)
                acc[ia] += t_
        if pool:
            list(pool.map(row, range(len(acts))))
        else:
            for ia in range(len(acts)):
                row(ia)
        G = sfft.ifft(sfft.ifft(acc, axis=1, workers=-1)[:, : g.ny, :], axis=2, workers=-1)[:, :, : g.nx]
        for ia, (dk, la) in enumerate(acts):
            out[dk * nl + la] = G[ia]
        return out
    def scatter_f(arrs, I):
        for k_, m_ in enumerate(fgrid):
            if len(m_):
                if arrs[k_] is zero or arrs[k_] is zero32:
                    arrs[k_] = np.zeros((g.ny, g.nx), I.dtype)
                np.add.at(arrs[k_], (fj[m_], fi[m_]), (fw[m_] * I[fe[m_]]).astype(arrs[k_].dtype, copy=False))
    def gather_f(out, res):
        for k_, m_ in enumerate(fgrid):
            if len(m_):
                np.add.at(out, fe[m_], (fw[m_] * res[k_][fj[m_], fi[m_]]).astype(out.dtype, copy=False))
    # a sheet bar whose copper sits off its cell line (a track's edge mid-cell) is a filament at its
    # centroid, carried onto the grid by linear weights to its own line and the next one across: the
    # field it makes and the field it reads are the same projection, so Z stays symmetric
    # as sparse matrices, one per grid and precision: P (N x ne) puts bar currents on the grid, its rows
    # for the grid's own bars (Pt, len(s_) x N) read a grid back
    from scipy.sparse import csr_matrix
    proj = {}
    c_flat = np.concatenate(c_flat) if c_flat else np.zeros(0, np.int64)
    c_w = np.concatenate(c_w) if c_w else np.zeros(0)
    c_ptr = np.array(c_ptr); c_L = np.array(c_L)
    def cslots(bars):
        """The coarse bars' grid slots: (column of each slot's bar in `bars`, flat cell index, weight)."""
        q = cx[bars]
        n_ = c_ptr[q + 1] - c_ptr[q]
        st = np.repeat(c_ptr[q], n_) + np.arange(n_.sum()) - np.repeat(np.cumsum(n_) - n_, n_)
        return np.repeat(np.arange(len(bars)), n_), c_flat[st], c_w[st]
    pbar = {}
    for dk in (0, 1):
        for l in range(nl):
            s_ = sel[dk][l]
            s_ = s_[cx[s_] < 0]
            o_ = of[s_]
            sg = np.sign(o_).astype(int)
            j2, i2 = (ej[s_] + sg, ei[s_]) if dk == 0 else (ej[s_], ei[s_] + sg)
            k2 = np.nonzero((np.abs(o_) > 1e-6) & (j2 >= 0) & (j2 < g.ny) & (i2 >= 0) & (i2 < g.nx))[0]
            w2 = np.abs(o_[k2]); w1 = np.ones(len(s_)); w1[k2] -= w2
            w1 = w1 * ln[s_]; w2 = w2 * ln[s_][k2]            # a bar cut short by a pad's edge: its share of the length
            proj[(dk, l)] = (s_, ej[s_] * g.nx + ei[s_], w1, k2, j2[k2] * g.nx + i2[k2], w2)
    pm = {}
    for key_, (s_, f1, w1, k2, f2, w2) in proj.items():
        sc = sel[key_[0]][key_[1]]
        sc = sc[cx[sc] >= 0]
        cc_, cf_, cw_ = cslots(sc)
        pbar[key_] = np.concatenate([s_, sc])
        rr = np.concatenate([f1, f2, cf_]); cc = np.concatenate([np.arange(len(s_)), k2, len(s_) + cc_]); vv = np.concatenate([w1, w2, cw_])
        Pt = csr_matrix((vv, (cc, rr)), shape=(len(pbar[key_]), N))
        P = Pt.T.tocsr()
        pm[key_] = {complex: (P, Pt), np.complex64: (P.astype(np.float32), Pt.astype(np.float32))}
    def put(dk, l, I):
        """Bar currents (all of them, the network's order) onto layer l's direction-dk grid."""
        s_ = pbar[(dk, l)]
        ct = np.complex64 if I.dtype == np.complex64 else complex
        return (pm[(dk, l)][ct][0] @ I[s_].astype(ct, copy=False)).reshape(g.ny, g.nx)
    def take(dk, l, Gd):
        """A grid's values read back on layer l's direction-dk bars, by the same weights."""
        ct = np.complex64 if Gd.dtype == np.complex64 else complex
        return pbar[(dk, l)], pm[(dk, l)][ct][1] @ Gd.ravel()
    Mv32 = Mv.astype(np.float32)
    def Lmul(I):
        """M I on every bar: complex128 in, double throughout; complex64 in, single throughout."""
        single = I.dtype == np.complex64
        arrs = [zero32 if single else zero] * (2 * nl)
        for dk in (0, 1):
            for l in act[dk]:
                arrs[dk * nl + l] = put(dk, l, I)
        scatter_f(arrs, I)
        out = np.zeros(ne, np.complex64 if single else complex)
        res = Lmul_grid(arrs, single)
        for dk in (0, 1):
            for l in range(nl):
                s_, v = take(dk, l, res[dk * nl + l])
                out[s_] = v
        gather_f(out, res)
        if len(vsel):
            out[vsel] = (Mv32 if single else Mv)[np.ix_(vi, vi)] @ I[vsel]
        return out
    # each source's field on every bar, per unit current
    # (made when a source is first driven and kept: a source that is only read never needs it. The same
    # product read on every source's filament is E0's column: source j's filament in the field of k's.)
    import threading
    bs_made, e0_made, bs_lock = {}, {}, threading.Lock()
    def read_src(res):
        """Every source's filament in a field given on the 2 nl grids: Hs . res, one number a source."""
        return Hs @ np.concatenate([np.asarray(r_).ravel() for r_ in res])
    def b_src_of(k):
        k = int(k)
        with bs_lock:
            if k in bs_made:
                return bs_made[k]
        res_src = Lmul_grid([a_.astype(complex) for a_ in src_grids(k)])
        bs = np.zeros(ne, complex)
        for dk in (0, 1):
            for l in range(nl):
                s_, v = take(dk, l, res_src[dk * nl + l])
                bs[s_] = v
        gather_f(bs, res_src)
        if len(vsel):
            bs[vsel] = Mv[vi, :] @ Iv_unit[k]
        e0 = read_src(res_src) + Iv_unit @ (Mv @ Iv_unit[k])
        with bs_lock:
            bs_made.setdefault(k, bs); e0_made.setdefault(k, e0)
            return bs_made[k]
    def e0_of(k):
        """E0[:, k]: every source's filament in the field of source k's, per amp (H)."""
        b_src_of(k)
        return e0_made[int(k)]
    def flux(I):
        """Every source's filament in the field of the bar currents I (Wb per the currents' amps): what a
        port that is read, driven or not, sees of them. One product on the grids, in double."""
        arrs = [zero] * (2 * nl)
        for dk in (0, 1):
            for l in act[dk]:
                arrs[dk * nl + l] = put(dk, l, I)
        scatter_f(arrs, I)
        out_ = read_src(Lmul_grid(arrs))
        if len(vsel):
            out_ = out_ + Iv_unit @ (Mv[:, vi] @ I[vsel])
        return out_
    b_src = _Lazy(len(sources), b_src_of)
    # Lcen: what the grid product gives each bar from its own current (the projection's self); Lself:
    # the bar's true self, a strip as wide as its copper (the kernel's self, less a full cell's GMD
    # self, plus the narrower strip's). Z = R + j w (P' K P + diag(Lself - Lcen)).
    Lcen = np.zeros(ne); Lself = np.zeros(ne)
    def ms(wd, t_):
        return m_par(-d / 2, d / 2, -d / 2, d / 2, 0.2235 * (wd + t_))
    for dk in (0, 1):
        for l in range(nl):
            s_, f1, w1, k2, f2, w2 = proj[(dk, l)]
            K0, K1 = KF[(l, l)][dk][1], KF[(l, l)][dk][2]
            ww = np.zeros(len(s_)); ww[k2] = w2
            Lcen[s_] = (w1 ** 2 + ww ** 2) * K0 + 2 * w1 * ww * K1
            t_ = b.thick[lays[l]]
            Lself[s_] = (K0 + ms(fr[s_] * d, t_) - ms(d, t_)) * ln[s_]
    cb_ = np.nonzero(cx >= 0)[0]
    Lself[cb_] = Lcen[cb_] = c_L[cx[cb_]]            # a coarse bar: the grid's product is its whole self
    if len(vsel):
        Lself[vsel] = Lcen[vsel] = np.diag(Mv)[vi]
    # a part's bars: its whole self inductance, w' K w over its own cells from the layer's kernel in space
    # (what the grid product gives the strip from its own current, without a product over the whole board
    # for each part: 431 of them on a 547-part board)
    for e_ in np.unique(fe):
        m_ = np.nonzero(fe == e_)[0]
        tot_ = 0.0
        for q in np.unique(fk[m_]):
            mq = m_[fk[m_] == q]
            dk, l = int(q) // nl, int(q) % nl
            Kq = kreal[(0.0, round(b.thick[lays[l]], 9))][dk]
            jj_, ii_, ww_ = fj[mq], fi[mq], fw[mq]
            for c0 in range(0, len(mq), 2048):
                sl_ = slice(c0, c0 + 2048)
                tot_ += float(ww_[sl_] @ Kq[(jj_[sl_, None] - jj_[None, :]) + g.ny - 1, (ii_[sl_, None] - ii_[None, :]) + g.nx - 1] @ ww_)
        Lself[e_] = Lcen[e_] = tot_
    for ab, h in link_L.items():           # a part's own inductance in series on its link (not coupled)
        if ab in link_e and h:
            Lself[link_e[ab]] += h
    Ladd = Lself - Lcen
    def rhs2_of(k):
        s_in, s_out = sources[int(k)]
        r2 = np.zeros(nf, complex)
        k_in, k_out = fidx[pos[pnode[s_in]]], fidx[pos[pnode[s_out]]]
        if k_in >= 0:
            r2[k_in] += 1.0
        if k_out >= 0:
            r2[k_out] -= 1.0
        return r2
    rhs2_unit = _Lazy(len(sources), rhs2_of, keep=False)
    S = _Sys()
    S.__dict__.update(dict(b=b, d=d, L=L, names=names, g=g, cells=cells, lays=lays, N=N, base=base, nid=nid, keep=keep, pos=pos,
                           free=free, fidx=fidx, pnode=pnode, sources=list(sources), through=list(through), skipped=skipped, link_e=link_e,
                           ne=ne, nf=nf, A=A, At=At, R=R, Lself=Lself, Lcen=Lcen, Ladd=Ladd, sel=sel, ea=ea, eb=eb, kind=kind, lay_=lay_,
                           ej=ej, ei=ei, vxy=vxy, nl=nl, nv=nv, Mv=Mv, vsel=vsel, vi=vi, Hs=Hs, src_grids=src_grids, src_h=_Lazy(len(sources), src_grids, keep=False), read_src=read_src, flux=flux, e0_of=e0_of,
                           Iv_unit=Iv_unit, b_src=b_src,
                           rhs2_unit=rhs2_unit, Lmul=Lmul, Lmul_grid=Lmul_grid, put=put, scatter_f=scatter_f, act=act, pool=pool, refs=refs))
    def sheet(I):
        """Sheet current per cell along x and y per layer, A/mm, from the bar currents."""
        Kx, Ky = {}, {}
        for l in range(nl):
            for dk, dst in ((0, Kx), (1, Ky)):
                s = sel[dk][l]
                s = s[cx[s] < 0]
                acc = np.zeros((g.ny, g.nx), complex)
                np.add.at(acc, (ej[s], ei[s]), I[s] / 2)
                if dk == 0:
                    np.add.at(acc, (ej[s], ei[s] + 1), I[s] / 2)
                else:
                    np.add.at(acc, (ej[s] + 1, ei[s]), I[s] / 2)
                sc = sel[dk][l]
                sc = sc[cx[sc] >= 0]
                if len(sc):                          # a coarse bar's current spread on the grid bars it covers
                    q_, f_, w_ = cslots(sc)
                    gb_ = np.zeros(N, complex)
                    np.add.at(gb_, f_, w_ * I[sc][q_])
                    gb_ = gb_.reshape(g.ny, g.nx) / 2
                    acc += gb_
                    if dk == 0:
                        acc[:, 1:] += gb_[:, :-1]
                    else:
                        acc[1:, :] += gb_[:-1, :]
                    acc = smooth(l, acc)
                dst[lays[l]] = acc / d
        return Kx, Ky
    def smooth(l, acc):
        """The sheet over a coarse cell as the line between cell centres, not a step: each coarse size's
        cells take the map through a trapezoid box s wide ([1/2, 1, ..., 1, 1/2] / s each way), which on
        cells of that size is the linear interpolation between their centres; grid cells keep their own."""
        from scipy.ndimage import convolve1d
        size = lv[lays[l]][0]
        out = acc.copy()
        for s_ in np.unique(size[size > 1]):
            k_ = np.ones(s_ + 1); k_[0] = k_[-1] = 0.5; k_ /= s_
            sm = convolve1d(convolve1d(acc.real, k_, axis=0, mode="nearest"), k_, axis=1, mode="nearest") + \
                1j * convolve1d(convolve1d(acc.imag, k_, axis=0, mode="nearest"), k_, axis=1, mode="nearest")
            m = size == s_
            out[m] = sm[m]
        return out
    def potentials(Vk):
        Vall = np.full(nid, np.nan + 0j); Vall[keep] = Vk
        if lv is not None:
            for l in lays:
                size, origin = lv[l]
                m = size.ravel() > 1
                Vall[base[l] + np.nonzero(m)[0]] = Vall[base[l] + origin.ravel()[m]]
        return Vall
    def net_(through_, src_, sink_, amps_):
        xy = np.zeros((len(keep), 2)); lay_n = np.full(len(keep), -1)
        cellk = keep < len(lays) * N
        kc = keep[cellk]
        lay_n[cellk] = kc // N
        xy[cellk, 0] = g.X[(kc % N) % g.nx]; xy[cellk, 1] = g.Y[(kc % N) // g.nx]
        if lv is not None:                           # a coarse cell's node at its centre
            sz = np.concatenate([lv[l][0].ravel() for l in lays])[kc]
            big = sz > 1
            xy[np.nonzero(cellk)[0][big], 0] += (sz[big] - 1) / 2 * d
            xy[np.nonzero(cellk)[0][big], 1] += (sz[big] - 1) / 2 * d
        for k, nd in pnode.items():
            xy[pos[nd]] = (cells[k][0].x, cells[k][0].y)
        for nd, (x_, y_, li_) in vxy.items():
            if pos[nd] >= 0:
                xy[pos[nd]] = (x_, y_); lay_n[pos[nd]] = li_
        cbar = virt = None
        if lv is not None:
            # every grid cell of a coarse cell a node of its own for ridge(), and the grid's bars between them
            # (and to the grid cells around) carrying the coarse bars' current as put() lays it on the grid
            nr = len(keep)
            vx, vy, vl, vbars = [], [], [], []
            for kl, l in enumerate(lays):
                size, origin = lv[l]
                big = size.ravel() > 1
                nd = np.full(N, -1, np.int64)
                fk = pos[base[l] + np.arange(N)]
                nd[~big] = fk[~big]
                nb_ = int(big.sum())
                nd[big] = nr + len(vx) + np.arange(nb_)
                fl = np.nonzero(big)[0]
                vx += list(g.X[fl % g.nx]); vy += list(g.Y[fl // g.nx]); vl += [kl] * nb_
                a_ = L[l]
                for dk, (dj, di) in enumerate(((0, 1), (1, 0))):
                    A_, B_ = a_[: g.ny - dj, : g.nx - di], a_[dj:, di:]
                    j, i = np.nonzero((A_ >= 0) & (A_ == B_))
                    f0, f1 = j * g.nx + i, (j + dj) * g.nx + i + di
                    m = (big[f0] | big[f1]) & (nd[f0] >= 0) & (nd[f1] >= 0)
                    vbars.append((dk, kl, f0[m], nd[f0[m]], nd[f1[m]]))
            xy = np.vstack([xy, np.column_stack([vx, vy])]) if vx else xy
            lay_n = np.concatenate([lay_n, np.array(vl, int)])
            cbar = cx >= 0
            def virt(I):
                out = [], [], []
                for dk, kl, f0, na, nb in vbars:
                    Gd = smooth(kl, put(dk, kl, I))
                    out[0].append(na); out[1].append(nb); out[2].append(Gd.ravel()[f0])
                return tuple(np.concatenate(o) for o in out)
        return Net(lays, g, d, pos[ea], pos[eb], kind, lay_, ej, ei, xy, lay_n, {k: int(pos[v]) for k, v in pnode.items()}, through_, src_, sink_, amps_, L, cells, b,
                   cbar=cbar, virt=virt)
    def close():
        if pool:
            pool.shutdown(wait=False)
    S.sheet, S.potentials, S.net, S.close = sheet, potentials, net_, close
    S.at = lambda f, tol=None: _at(S, f, TOL if tol is None else tol, log)
    return S


def factor(M):
    """The nodes' matrix factored: (the SuperLU factor, "" or what is to be said of it).

    The factor takes its pivots on the diagonal unless one is under a thousandth of its column's largest
    entry (diag_pivot_thresh 1e-3, the figure SuperLU's manual gives for its symmetric mode). The matrix
    is complex symmetric, A^T Y A with every bar's Y = 1 / Dd in the right half plane, and the ordering
    was made for that pattern. scipy leaves the threshold at 1, partial pivoting, whatever SymmetricMode
    says: with it one to four thousand rows are exchanged, the fill grows past what the ordering planned,
    and more so once w L passes R. Four-layer 108 x 118 mm board at 0.15 mm, 1.78 million nodes: with
    exchanges 104 million nonzeros and 41 to 44 s at 20 Hz and 1 kHz, 129 million and 86 s at 3.072 MHz
    (126 s at 9.2 MHz), a solve 0.32 to 0.41 s; without, 74 million and 21 to 27 s at each frequency tried
    (20 Hz to 3.072 MHz), a solve 0.25 s, and no row is exchanged at any threshold from 0 to 0.1.

    Each factor is put to one test solve, M x = b for a fixed b, and its normwise backward error is read:
    ||M x - b||_2 / (||M||_1 ||x||_2 + ||b||_2). On that board both factors give 5e-19 to 3e-18 at 20 Hz,
    1 kHz and 3.072 MHz (the plain residual ||M x - b|| / ||b|| is 3e-5 at 20 Hz with either: the matrix's
    condition, a net held only through a capacitor, and no measure of the factor). LU_PROBE is 1e-15,
    three hundred times the largest of those. A factor on the diagonal that is over it, or that stops on a
    zero pivot, is made again with partial pivoting, and that one is put to the same test; what was done
    and what either left is said. The factor is a preconditioner: every answer is held to its true residual
    in double whichever factor steered it, so a poor factor costs steps or a solve that says it stopped
    short, never a figure."""
    import numpy as np
    from scipy.sparse.linalg import splu
    n = M.shape[0]
    probe = np.cos(np.arange(n) * 0.7548776662466927).astype(M.dtype)
    m1 = float(abs(M).sum(axis=0).max())
    def off(lu_):
        x_ = lu_.solve(probe)
        return float(np.linalg.norm(M @ x_ - probe) / (m1 * np.linalg.norm(x_) + np.linalg.norm(probe)))
    try:
        lu = splu(M, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=1e-3, options={"SymmetricMode": True})
        miss = off(lu)
        if miss <= LU_PROBE:
            return lu, ""
        why = f"left a backward error of {miss:.1e} on a test solve, over {LU_PROBE:.0e}"
    except RuntimeError as e:                    # a zero pivot
        why = f"stopped ({e})"
    lu = splu(M, permc_spec="MMD_AT_PLUS_A", options={"SymmetricMode": True})
    miss = off(lu)
    return lu, f"with partial pivoting: the factor on the diagonal {why}" + (
        "" if miss <= LU_PROBE else f"; the one with partial pivoting left {miss:.1e}, over it too: a poor factor, which the solve's true residual answers for")


def _at(S, f: float, tol: float, log=None):
    """The solver at one frequency: the diagonal preconditioner factored once; .solve(drive, x0) for any
    drive (a current per source, A), as many times as wanted, from any number of threads."""
    import numpy as np
    import time
    from scipy.sparse import diags
    from scipy.sparse.linalg import splu
    w = 2 * math.pi * f
    Dd = S.R + 1j * w * S.Lself
    if getattr(S, "zadd", None) is not None:     # a lumped part's own impedance at this frequency, on its link (pcb coupling: capacitors)
        Dd = Dd + S.zadd(w)
    M = (S.At @ diags(1 / Dd) @ S.A).tocsc()
    lu, how = factor(M)
    if how and log:
        log(f"    {_fl(f)}: the nodes' matrix factored {how}")
    A, At, Lmul, Lcen = S.A, S.At, S.Lmul, S.Lcen
    nl = S.nl
    # the Krylov steps' M I product in single precision (T32): half the memory traffic of its FFTs, which
    # with the LU solve and the Gram-Schmidt bound a step. The LU stays double (in single its solve is
    # wrong in the first digit on a board: the pads' stiff links against the sheet), and so does the basis.
    # Every true residual (the stop, a restart) is double, so the single product only steers: should its
    # error ever stall the true residual, GMRES goes on from the double residual (iterative refinement).
    c64 = np.complex64
    def solve(drive, x0=None):
        drive = list(drive)
        on = [(k, c) for k, c in enumerate(drive) if c]
        b1 = np.zeros(S.ne, complex)
        rhs2 = np.zeros(S.nf, complex)
        for k, c in on:
            b1 += -1j * w * c * S.b_src[k]
            rhs2 += c * S.rhs2_unit[k]
        def emf(I):
            """j w (M - Lself) I: every bar's drop from the others' currents."""
            return 1j * w * (Lmul(I) - Lcen * I)
        def pre(r1, r2):
            """The block solve with Z cut to its diagonal: (I, V) with Dd I - A V = r1, A^T I = r2."""
            y = lu.solve(r2 - At @ (r1 / Dd))
            return (r1 + A @ y) / Dd, y
        c1, c2 = pre(b1, rhs2)
        def T(I):
            """The preconditioned system on the bar currents alone, less the identity: (1 + T) I = c1, and
            the potentials follow from I, so the Krylov vectors are ne long, not ne + nf."""
            return pre(emf(I), 0.0)[0]
        def T32(I):
            """T with the M I product in single precision: its FFTs, spectra and projections complex64, about
            2e-7 of the product. Everything else double: the preconditioner's output is a difference of two
            terms some 20 times larger (e / Dd less the potentials' A y / Dd, y differenced across the pads'
            stiff links), and a single basis or a single preconditioner each left a floor on the true
            residual of 1e-5 to 4e-4 (dsp-g474, the proof)."""
            e = 1j * w * (Lmul(I.astype(c64)).astype(complex) - Lcen * I)
            return pre(e, 0.0)[0]
        ptol = tol * math.hypot(np.linalg.norm(c1), np.linalg.norm(c2))
        bn = math.hypot(np.linalg.norm(b1), np.linalg.norm(rhs2))
        last = {}
        def check(xc):
            """The true residual of the whole system at a candidate, relative to the tolerance; keeps the
            potentials and the mutual drop it computed for the one that passes."""
            e = emf(xc)
            V = c2 - pre(e, 0.0)[1]
            r1 = b1 - (Dd * xc + e - A @ V); r2 = rhs2 - At @ xc
            resid = float(math.hypot(np.linalg.norm(r1), np.linalg.norm(r2)) / bn)
            last.update(x=xc, e=e, V=V, resid=resid)
            return resid / tol
        x, it, fac = x0, 0, 8.0                  # the estimate's target starts loose: the true residual decides
        t_solve, t_said = time.time(), [time.time()]
        def say(k, over):
            """A line a minute while a solve runs: a long one is never silent."""
            if log and time.time() - t_said[0] > 60:
                t_said[0] = time.time()
                log(f"    {_fl(f)}: GMRES at step {it + k}, {time.time() - t_solve:.0f} s in, the residual estimate {over:.1f} times its target")
        for _ in range(20):
            x, k_, presid = _gmres(T32, c1, x, ptol * fac, check=check, restart=300, op0=T, say=say)
            it += k_
            if (last.get("x") is x and last["resid"] <= tol) or k_ == 0:
                break
            fac = max(np.finfo(float).eps, 0.25 * fac)
        if last.get("x") is not x:
            check(x)
        V, resid = last["V"], last["resid"]
        if not np.isfinite(resid) or resid > RESID_FAIL:
            raise SystemExit(f"pcb current: GMRES did not converge at {_fl(f)}: the true residual is {resid:.1e} after {it} "
                             f"iterations (wanted {tol:.0e}, refused above {RESID_FAIL:.0e}); no number is given for an unsolved system")
        if resid > tol:
            msg = f"pcb current: WARNING: GMRES stopped short at {_fl(f)}: true residual {resid:.1e} after {it} iterations, wanted {tol:.0e}"
            print(msg, file=sys.stderr)
            if log:
                log("  " + msg)
        I = x
        Vk = np.zeros(len(S.keep), complex); Vk[S.free] = V
        # each source's drop: its node potentials plus its filament in the field of every bar and every source
        tot = [np.zeros((S.g.ny, S.g.nx), complex) for _ in range(2 * nl)]
        for k, c in on:
            for q, h_ in enumerate(S.src_grids(k)):
                tot[q] += c * h_
        for dk in (0, 1):
            for l in range(nl):
                tot[dk * nl + l] = tot[dk * nl + l] + S.put(dk, l, I)
        S.scatter_f(tot, I)
        resg = S.Lmul_grid(tot)
        Iv_full = np.zeros(S.nv, complex)
        for k, c in on:
            Iv_full += c * S.Iv_unit[k]
        Iv_full[S.vi] += I[S.vsel]
        MvI = S.Mv @ Iv_full
        ef = S.read_src(resg) + S.Iv_unit @ MvI
        emfs, Vport = [], []
        for k, (s_in, s_out) in enumerate(S.sources):
            emfs.append(complex(ef[k]))
            Vport.append(complex(Vk[S.pos[S.pnode[s_in]]] - Vk[S.pos[S.pnode[s_out]]] + 1j * w * ef[k]))
        # energy: J^T Z J over every bar and the sources' filaments (non-conjugate; for one source equal to V I by reciprocity)
        Etot = np.sum(S.R * I * I) + 1j * w * (sum(np.sum(resg[k] * tot[k]) for k in range(2 * nl)) + np.sum(MvI * Iv_full) + np.sum(S.Ladd * I * I))
        return {"x": x, "it": it, "resid": resid, "Vk": Vk, "Vport": Vport, "emf": emfs, "energy": complex(Etot)}
    out = _Sys()
    out.f, out.solve = f, solve
    out.w, out.Dd, out.lu = w, Dd, lu        # the diagonal and its factored preconditioner, for a caller's own Krylov method (pcb coupling)
    out.lu_how = how                         # "" or why the factor was made with partial pivoting
    return out


def _gmres(op, b, x, ptol: float, check=None, restart: int = 300, op0=None, say=None):
    """One GMRES cycle on (1 + op) x = b, op the preconditioned system less the identity, from x (None:
    zero), until the residual estimate is under `ptol` or `restart` steps. Arnoldi runs on op alone (the
    same Krylov space; the 1 goes onto the Hessenberg diagonal), so the new vector is not mostly the last
    one and the orthogonalisation is honest about what it removed: classical Gram-Schmidt as two
    matrix-vector products against the basis held as one (k, n) array, done again only when the first
    pass took away nine tenths of the norm (on the boards so far it takes about half; one pass then leaves
    orthogonality at a few eps). The basis traffic is what bounds a step. `check(x)`, when given, is the
    true test on a candidate: it returns how far the real residual is above its target (1 or less is
    done); the estimate's target tightens by that and the cycle goes on, no restart. (x, steps, residual
    estimate). `op0`, when given, is op in full double and op a cheaper one with part of its work in single
    precision: the steps use op, a residual from a given x uses op0, and a cycle whose true residual stops
    falling hands back its candidate for the caller to go on from in double (iterative refinement).
    `say(step, estimate over its target)` is called at every step, for a caller that reports as it goes."""
    import numpy as np
    from scipy.linalg import get_lapack_funcs
    lartg = get_lapack_funcs("lartg", dtype=complex)
    n = len(b)
    if x is None:
        x = np.zeros(n, complex); r = b.copy()
    else:
        r = b - x - (op0 or op)(x)
    beta = float(np.linalg.norm(r))
    if beta == 0 or (beta <= ptol and (check is None or check(x) <= 1)):
        return x, 0, beta
    eps = np.finfo(float).eps
    Q = np.empty((restart + 1, n), complex)          # rows are touched as they are written
    H = np.zeros((restart, restart + 1), complex)    # H[col] is column col of the Hessenberg matrix
    giv = np.zeros((restart, 2), complex)
    S = np.zeros(restart + 1, complex); S[0] = beta
    Q[0] = r / beta
    presid = beta
    col = 0
    last_over = math.inf
    for col in range(restart):
        wv = op(Q[col])
        h0 = float(np.linalg.norm(wv))
        Qc = Q[: col + 1]
        h = np.zeros(col + 2, complex)
        hh = np.conj(Qc @ np.conj(wv))
        wv -= hh @ Qc
        h[: col + 1] += hh
        h1 = float(np.linalg.norm(wv))
        if h1 < 0.1 * h0:
            hh = np.conj(Qc @ np.conj(wv))
            wv -= hh @ Qc
            h[: col + 1] += hh
            h1 = float(np.linalg.norm(wv))
        h[col + 1] = h1
        h[col] += 1.0                                # the identity
        breakdown = h1 <= eps * max(h0, 1.0)
        if breakdown:
            h[col + 1] = 0
        else:
            Q[col + 1] = wv / h1
        for k in range(col):
            c, s = giv[k]
            n0, n1 = h[k], h[k + 1]
            h[k], h[k + 1] = c * n0 + s * n1, -np.conj(s) * n0 + c * n1
        c, s, mag = lartg(h[col], h[col + 1])
        giv[col] = (c, s)
        h[col], h[col + 1] = mag, 0
        H[col, : col + 2] = h
        S[col + 1] = -np.conj(s) * S[col]; S[col] = c * S[col]
        presid = float(abs(S[col + 1]))
        if say:
            say(col + 1, presid / ptol)
        if breakdown:
            break
        if presid <= ptol:
            if check is None:
                break
            xc = x + _solve_hess(H, S, col) @ Q[: col + 1]
            over = check(xc)
            if over <= 1:
                return xc, col + 1, presid
            if op0 is not None and over > 0.9 * last_over:
                return xc, col + 1, presid         # stalled at op's single-precision floor: on from xc's double residual
            last_over = over
            ptol = ptol / (1.5 * over)
    return x + _solve_hess(H, S, col) @ Q[: col + 1], col + 1, presid


def _solve_hess(H, S, col):
    """The least-squares coefficients from the rotated Hessenberg system (H[k] is column k, upper part)."""
    y = S[: col + 1].copy()
    if H[col, col] == 0:
        y[col] = 0
    for k in range(col, 0, -1):
        if y[k] != 0:
            y[k] /= H[k, k]
            y[:k] -= y[k] * H[k, :k]
    if y[0] != 0:
        y[0] /= H[0, 0]
    return y


@dataclass
class Net:
    """The solved network, for the questions asked of it after the solve: nodes are the kept ones."""
    lays: list
    g: Grid
    d: float
    a: object                # edge -> node
    b: object
    kind: object             # 0 x bar, 1 y bar, 2 via, 3 lumped
    lay: object
    j: object
    i: object
    xy: object               # node -> (x, y)
    nlay: object             # node -> layer index, -1 a pad node
    pnode: dict
    through: list
    src: str
    sink: str
    amps: float
    L: dict
    cells: dict
    board: Board
    lumped: list = None      # the parts' own inductance in the loop (loop_parts), set by the caller
    cbar: object = None      # per edge, True for a coarse cell's bar (system(coarse=)); None, none
    virt: object = None      # I -> (a, b, current) the grid's own bars over the coarse cells, for ridge()

    def stretches(self):
        path = [self.src] + [q for ab in self.through for q in ab] + [self.sink]
        return list(zip(path[::2], path[1::2]))


def ridge(net: Net, I, a: str, b: str):
    """The current's own path from pad a to pad b: the cheapest walk where a bar costs 1 / |I| (the
    in-phase part), so it keeps to the copper that carries the current, over any layer. [node]."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    lump = (net.kind == 3) & (net.nlay[net.a] < 0) & (net.nlay[net.b] < 0)
    ok = ~lump
    w = 1.0 / (np.abs(np.real(I[ok])) + 1e-4 * net.amps)
    ea_, eb_ = net.a, net.b
    if net.virt is not None:                 # over coarse cells the walk keeps to the grid: their bars' current on it
        ok = ok & ~net.cbar
        va, vb, vc = net.virt(I)
        w = np.concatenate([1.0 / (np.abs(np.real(I[ok])) + 1e-4 * net.amps), 1.0 / (np.abs(np.real(vc)) + 1e-4 * net.amps)])
        ea_, eb_ = np.concatenate([net.a[ok], va]), np.concatenate([net.b[ok], vb])
        ok = np.ones(len(ea_), bool)
    n = len(net.xy)
    G = coo_matrix((w, (ea_[ok], eb_[ok])), shape=(n, n)).tocsr()
    s, t = net.pnode[a], net.pnode[b]
    _, pred = dijkstra(G, directed=False, indices=s, return_predecessors=True)
    path = [t]
    while path[-1] != s and pred[path[-1]] >= 0:
        path.append(int(pred[path[-1]]))
    return path[::-1]


def ac_area(net: Net, I) -> float:
    """|m| / I of the in-phase current, the source closing out to in: the loop's area at this frequency, mm^2."""
    import numpy as np
    P = net.xy
    Ir = np.real(I)
    m = 0.5 * np.sum(Ir * (P[net.a, 0] * P[net.b, 1] - P[net.a, 1] * P[net.b, 0]))
    ps, pt = P[net.pnode[net.src]], P[net.pnode[net.sink]]
    m += 0.5 * net.amps * (pt[0] * ps[1] - pt[1] * ps[0])
    return abs(m) / net.amps


def stretch_hug(net: Net, r, path, frac=0.8, reach=6.0, every=0.5):
    """Along a stretch's ridge, cuts across it every `every` mm on the ridge's layer; on each, the width of
    the stretch's net carrying `frac` of the in-phase current crossing the cut. Cuts that see under half
    the current (at pads, at vias) are skipped. (median width mm, cuts used, layer changes)."""
    import numpy as np
    g, d = net.g, net.d
    cl = [q for q in path if net.nlay[q] >= 0]
    changes = sum(1 for p_, q_ in zip(cl, cl[1:]) if net.nlay[p_] != net.nlay[q_])
    ws = []
    step = max(1, int(round(every / d)))
    for k in range(2, len(cl) - 2, step):
        q0, q1, q = cl[k - 2], cl[k + 2], cl[k]
        if len({net.nlay[q0], net.nlay[q1], net.nlay[q]}) > 1:
            continue
        lay = net.lays[net.nlay[q]]
        tx, ty = net.xy[q1] - net.xy[q0]
        n_ = math.hypot(tx, ty)
        if n_ == 0:
            continue
        tx, ty = tx / n_, ty / n_
        x, y = net.xy[q]
        jj0, ii0 = int(round((y - g.Y[0]) / d)), int(round((x - g.X[0]) / d))
        netid = net.L[lay][jj0, ii0]
        vals = []
        for sstep in np.arange(-reach, reach + d / 2, d):
            px, py = x - ty * sstep, y + tx * sstep
            i_, j_ = int(round((px - g.X[0]) / d)), int(round((py - g.Y[0]) / d))
            if not (0 <= i_ < g.nx and 0 <= j_ < g.ny) or net.L[lay][j_, i_] != netid:
                vals.append(0.0); continue
            vals.append(float(np.real(r.Kx[lay][j_, i_]) * tx + np.real(r.Ky[lay][j_, i_]) * ty))
        vals = np.array(vals)
        if abs(vals.sum() * d) < 0.5 * net.amps:
            continue
        ws.append(hug(vals.astype(complex), d, frac)[0])
    return (float(np.median(ws)) if ws else float("nan"), len(ws), changes)


def microstrip_L(w: float, h: float, t: float) -> float:
    """Inductance per length of a trace over a plane, nH/mm: Hammerstad's microstrip Z0 in air (L does not
    see the dielectric) with Wheeler's thickness correction, over c."""
    we = w + t / math.pi * (1 + math.log(2 * h / t if w / h > 1 / (2 * math.pi) else 4 * math.pi * w / t)) if t > 0 else w
    u = we / h
    z0 = 60 * math.log(8 / u + u / 4) if u <= 1 else 120 * math.pi / (u + 1.393 + 0.667 * math.log(u + 1.444))
    return z0 / 299792458.0 * 1e6


JLC4 = {"F.Cu": 1.4858, "In1.Cu": 1.2754, "In2.Cu": 0.2104, "B.Cu": 0.0}      # JLC04161H-7628, mm above B.Cu
JLC4_T = {"F.Cu": 0.035, "In1.Cu": 0.0152, "In2.Cu": 0.0152, "B.Cu": 0.035}


def plane_board(length=10.0, w=0.5, h=1.5, margin=10.0, half=12.0, four=False) -> Board:
    """The proof: a trace `length` x `w` on F.Cu over a plane, a via down at the far end, the source
    closing the loop vertically at the near end (P.1 on top to Q.1 under it). Two layers: the plane is
    B.Cu h below. four: JLC's 4-layer stack, the plane on In1.Cu one prepreg (0.2104 mm) below, a
    through via, In2 and B.Cu bare."""
    if four:
        b = Board(thick=dict(JLC4_T), board_t=JLC4["F.Cu"], z=dict(JLC4))
        pl = "In1.Cu"
    else:
        b = Board(thick={"F.Cu": T_GUESS, "B.Cu": T_GUESS}, board_t=h)
        pl = "B.Cu"
    b.pads = [Pad("P", "1", 0, 0, 0, "rect", w, w, ["F.Cu"], "N", False),
              Pad("P", "2", length, 0, 0, "rect", w, w, ["F.Cu"], "N", False),
              Pad("Q", "1", 0, 0, 0, "rect", w, w, [pl], "N", False)]
    b.segs = [(0, 0, length, 0, w, "F.Cu", "N")]
    b.vias = [(length, 0, 0.6, 0.3, "N")]
    b.polys = [(pl, [(-margin, -half), (length + margin, -half), (length + margin, half), (-margin, half)], "N")]
    return b


def plane_of(b: Board) -> tuple:
    """The proof board's plane layer and its height under the trace."""
    pl = b.polys[0][0]
    z = zs(b)
    return pl, z["F.Cu"] - z[pl]


def plane_box(length, d, margin=10.0, half=12.0):
    """Cells centred so the trace's edges fall on cell boundaries (a 0.5 mm trace is 5 cells at 0.1)."""
    return (-margin - d / 2, -half - d / 2, length + margin + d / 2, half + d / 2)


def hug(k, d: float, frac=0.8):
    """The narrowest run of cells carrying `frac` of the in-phase current across a cut: (width mm, lo, hi)."""
    import numpy as np
    tot = k.sum()
    p = np.real(k * np.conj(tot) / abs(tot))
    c = np.concatenate([[0.0], np.cumsum(p)])
    want = frac * c[-1]
    best = (len(p), 0, len(p))
    hi = 0
    for lo in range(len(p)):
        hi = max(hi, lo)
        while hi < len(p) and c[hi] - c[lo] < want:
            hi += 1
        if c[hi] - c[lo] >= want and hi - lo < best[0]:
            best = (hi - lo, lo, hi)
    return best[0] * d, best[1], best[2]


def _check_cache(d: float, f: float, four: bool):
    """plane_check's (key, cache file, table): the key is this file's hash and the check's arguments."""
    import hashlib, os
    key = f"{hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:16]}:{d:g}:{f:g}:{int(four)}"
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pcb" / "current-check.json"
    try:
        table = json.loads(cache.read_text())
    except (OSError, ValueError):
        table = {}
    return key, cache, table


def check_note(d: float, f: float = 1e7, four: bool = False) -> str:
    """How the check line's number was got, said on the line: a cached number was not solved on this run."""
    key, cache, table = _check_cache(d, f, four)
    return f"cached in {cache}, not solved this run" if key in table else "solved this run"


def plane_check(d: float, f: float = 1e7, four: bool = False):
    """L per mm of the proof trace, solved (a 20 mm and a 10 mm run differenced, so the ends cancel) and by
    the formula: (solved nH/mm, formula nH/mm, the 10 mm loop's L nH). four: over In1 at JLC's prepreg.
    The number is the solver's, not any board's, so it is kept in ~/.cache/pcb/current-check.json under
    this file's hash: computed once per version of the solver."""
    key, cache, table = _check_cache(d, f, four)
    if key in table:
        return tuple(table[key])
    out = {}
    mg, hf = (3, 4) if four else (6, 8)
    for n in (10.0, 20.0):
        r, _ = solve_ac(plane_board(n, margin=mg, half=hf, four=four), d, "P.1", "Q.1", [], 1.0, [f], box=plane_box(n, d, mg, hf))
        out[n] = r[0].Lh * 1e9
    h = plane_of(plane_board(four=four))[1]
    got = ((out[20.0] - out[10.0]) / 10, microstrip_L(0.5, h, T_GUESS), out[10.0])
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        table[key] = list(got)
        cache.write_text(json.dumps(table, indent=1))
    except OSError:
        pass
    return got


# ---------------------------------------------------------------- the picture

def _png(rgb) -> bytes:
    import numpy as np
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[j].astype(np.uint8).tobytes() for j in range(h))
    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


_RAMP = [(0.0, (40, 30, 80)), (0.35, (120, 40, 140)), (0.6, (220, 70, 70)), (0.85, (250, 170, 40)), (1.0, (255, 250, 200))]


def colours(f):
    import numpy as np
    out = np.zeros(f.shape + (3,))
    for (a, ca), (b_, cb) in zip(_RAMP, _RAMP[1:]):
        m = (f >= a) & (f <= b_)
        t = ((f - a) / (b_ - a))[m][:, None]
        out[m] = np.array(ca) * (1 - t) + np.array(cb) * t
    return out


def map_png(r: Result, layer: str, kmax: float, kmin: float) -> bytes:
    """One layer: sheet current per cell, log scale kmin..kmax A/mm; copper with none is grey; bare board pale."""
    import numpy as np
    g = r.g
    K, cu = r.K[layer], r.L[layer] >= 0
    rgb = np.full((g.ny, g.nx, 3), 238.0)
    rgb[cu] = (190, 190, 190)
    on = K > kmin
    f = np.clip(np.log10(np.maximum(K, kmin) / kmin) / math.log10(kmax / kmin), 0, 1)
    rgb[on] = colours(f[on])
    return _png(rgb)


def streams(r: Result) -> list:
    """The loop as drawn: for each copper stretch, steepest descent of the potential from pad A's cells
    to pad B's (the current's own line, any layer, through the vias), then the part's link straight
    across to the next stretch. [(kind, [(x, y), ...])], kind 'cu' or 'part'."""
    import numpy as np
    g = r.g
    lays = list(r.V)
    order = stack(r.board) if r.board is not None else sorted(lays, key=lambda n: (n == "B.Cu", n != "F.Cu", n))
    out = []
    path = r.path
    for k in range(0, len(path), 2):
        a, z = path[k], path[k + 1]
        pa, ja, ia = r.cells[a]; pz, jz, iz = r.cells[z]
        goal = set(zip(jz.tolist(), iz.tolist()))
        la = pa.layers[0]
        # start: pad A's cell with the steepest drop to a neighbour outside the pad
        best, start = -1, None
        own = set(zip(ja.tolist(), ia.tolist()))
        for j, i in own:
            for dj, di in ((0, 1), (1, 0), (0, -1), (-1, 0)):
                nj, ni = j + dj, i + di
                if (nj, ni) in own or not (0 <= nj < g.ny and 0 <= ni < g.nx):
                    continue
                v0, v1 = r.V[la][j, i], r.V[la][nj, ni]
                if np.isfinite(v0) and np.isfinite(v1) and r.L[la][nj, ni] == r.L[la][j, i] and v0 - v1 > best:
                    best, start = v0 - v1, (la, nj, ni)
        pts = [(pa.x, pa.y)]
        cur = start
        seen = set()
        for _ in range(20000):
            if cur is None or (cur[1], cur[2]) in goal or cur in seen:
                break
            seen.add(cur)
            l, j, i = cur
            pts.append((g.X[i], g.Y[j]))
            v = r.V[l][j, i]
            nxt, drop = None, 0.0
            for dj in (-1, 0, 1):
                for di in (-1, 0, 1):
                    nj, ni = j + dj, i + di
                    if (dj or di) and 0 <= nj < g.ny and 0 <= ni < g.nx and r.L[l][nj, ni] == r.L[l][j, i]:
                        dv = (v - r.V[l][nj, ni]) / math.hypot(dj, di)
                        if np.isfinite(dv) and dv > drop:
                            nxt, drop = (l, nj, ni), dv
            for ol in order:                     # a via: the same cell on another layer, lower
                if ol != l and np.isfinite(r.V[ol][j, i]) and r.L[ol][j, i] == r.L[l][j, i] and v - r.V[ol][j, i] > drop * 0.1 and v - r.V[ol][j, i] > 0:
                    if r.K[ol][j, i] > r.K[l][j, i]:
                        nxt, drop = (ol, j, i), v - r.V[ol][j, i]
            cur = nxt
        pts.append((pz.x, pz.y))
        out.append(("cu", pts[::2] + [pts[-1]]))
        if k + 2 < len(path):
            q = r.cells[path[k + 2]][0]
            out.append(("part", [(pz.x, pz.y), (q.x, q.y)]))
    p0, p1 = r.cells[path[-1]][0], r.cells[path[0]][0]
    out.append(("part", [(p0.x, p0.y), (p1.x, p1.y)]))
    return out


def _pad_outline(p: Pad) -> str:
    a = math.radians(p.rot); c, s = math.cos(a), math.sin(a)
    if p.shape == "circle":
        return f"C {p.x} {p.y} {p.w / 2}"
    pts = []
    for lx, ly in ((-p.w / 2, -p.h / 2), (p.w / 2, -p.h / 2), (p.w / 2, p.h / 2), (-p.w / 2, p.h / 2)):
        pts.append((p.x + lx * c + ly * s, p.y - lx * s + ly * c))
    return pts


def svg_pair(cols: list, out: Path, title: str, sub: str, loop_refs=("C1", "U1", "L1", "C3"), S: float = 20.0,
             lin: bool = False, kmax: float = None, loops: list = None, heads: list = None, foot: list = None, frame: float = 0, layers: list = None) -> Path:
    """cols: [(label, Result, notes[])]: per board one map per layer (F.Cu over B.Cu), one scale and one
    window size in mm for every map, each centred on its own parts; pads, courtyards, refs, the loop drawn."""
    import numpy as np
    if kmax is None:
        kmax = max(float(np.max(np.stack(list(r.K.values())))) for _, r, _ in cols)
    kmin = kmax / 300
    boxes = []
    for _, r, _ in cols:
        own = [p for p in r.board.pads if not frame or p.ref in loop_refs]
        xs = [p.x - max(p.w, p.h) / 2 for p in own] + [p.x + max(p.w, p.h) / 2 for p in own]
        ys = [p.y - max(p.w, p.h) / 2 for p in own] + [p.y + max(p.w, p.h) / 2 for p in own]
        for ref, segs in r.board.court.items():
            if frame and ref not in loop_refs:
                continue
            for x0, y0, x1, y1 in segs:
                xs += [x0, x1]; ys += [y0, y1]
        m_ = frame or 2
        boxes.append((min(xs) - m_, min(ys) - m_, max(xs) + m_, max(ys) + m_))
    Wmm = max(b_[2] - b_[0] for b_ in boxes); Hmm = max(b_[3] - b_[1] for b_ in boxes)
    W, H = Wmm * S, Hmm * S
    pad, gap, txt, top = 30, 26, 200, 92
    lays = layers or [l for l in ("F.Cu", "B.Cu") if l in cols[0][1].K]
    tw = len(cols) * (W + pad) + pad
    th = top + len(lays) * (H + gap) + txt + 20 * len(foot or [])
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{tw:.0f}" height="{th:.0f}" font-family="Helvetica, Arial, sans-serif">',
         '<rect width="100%" height="100%" fill="white"/>',
         f'<text x="{pad}" y="34" font-size="22" font-weight="bold">{title}</text>',
         f'<text x="{pad}" y="60" font-size="14" fill="#555">{sub}</text>']
    for k, ((label, r, notes), bx) in enumerate(zip(cols, boxes)):
        cx, cy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
        wx0, wy0 = cx - Wmm / 2, cy - Hmm / 2           # the window, mm
        loop = loops[k] if loops else streams(r)
        for n, lay in enumerate(lays):
            X0 = pad + k * (W + pad); Y0 = top + n * (H + gap)
            M = lambda x, y: (X0 + (x - wx0) * S, Y0 + (y - wy0) * S)
            cid = f"c{k}{n}"
            o.append(f'<clipPath id="{cid}"><rect x="{X0:.1f}" y="{Y0:.1f}" width="{W:.1f}" height="{H:.1f}"/></clipPath>')
            o.append(f'<g clip-path="url(#{cid})">')
            img = base64.b64encode(lin_png(r.K[lay], kmax, r.L[lay] >= 0) if lin else map_png(r, lay, kmax, kmin)).decode()
            ix, iy = M(r.g.x0, r.g.y0)
            o.append(f'<rect x="{X0:.1f}" y="{Y0:.1f}" width="{W:.1f}" height="{H:.1f}" fill="rgb(238,238,238)"/>')
            o.append(f'<image x="{ix:.1f}" y="{iy:.1f}" width="{r.g.nx * r.g.d * S:.1f}" height="{r.g.ny * r.g.d * S:.1f}" preserveAspectRatio="none" style="image-rendering:pixelated" href="data:image/png;base64,{img}"/>')
            # the loop: filled faintly, then the line
            poly = [M(*q) for kind, pts in loop for q in pts]
            if not lin:
                o.append('<polygon points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in poly) + '" fill="#00c8ff" fill-opacity="0.16" stroke="none"/>')
            for kind, pts in loop:
                d = " ".join(f"{x:.1f},{y:.1f}" for x, y in (M(*q) for q in pts))
                dash = ' stroke-dasharray="5 4"' if kind == "part" else ""
                o.append(f'<polyline points="{d}" fill="none" stroke="#002a3a" stroke-width="5" stroke-linejoin="round" stroke-opacity="0.6"/>')
                o.append(f'<polyline points="{d}" fill="none" stroke="#3fe0ff" stroke-width="2.4" stroke-linejoin="round"{dash}/>')
            # parts
            for ref, segs in r.board.court.items():
                for x0, y0, x1, y1 in segs:
                    (a0, b0), (a1, b1) = M(x0, y0), M(x1, y1)
                    o.append(f'<line x1="{a0:.1f}" y1="{b0:.1f}" x2="{a1:.1f}" y2="{b1:.1f}" stroke="{"#ffffff" if lay == "B.Cu" else "#555"}" stroke-width="1" stroke-opacity="0.8"/>')
            for p in r.board.pads:
                if lay not in p.layers:
                    continue
                sh = _pad_outline(p)
                if isinstance(sh, str):
                    _, x, y, rr = sh.split(); (x, y) = M(float(x), float(y))
                    o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{float(rr) * S:.1f}" fill="none" stroke="{"white" if lay == "B.Cu" else "#222"}" stroke-width="1.3"/>')
                else:
                    o.append('<polygon points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in (M(*q) for q in sh)) + f'" fill="none" stroke="{"white" if lay == "B.Cu" else "#222"}" stroke-width="1.3"/>')
            refs = {}
            for p in r.board.pads:
                refs.setdefault(p.ref, []).append(p)
            for ref, ps in refs.items():
                segs = r.board.court.get(ref)
                ys_ = [y for s_ in segs for y in (s_[1], s_[3])] if segs else [q.y for q in ps]
                xs_ = [x for s_ in segs for x in (s_[0], s_[2])] if segs else [q.x for q in ps]
                x, y = M((min(xs_) + max(xs_)) / 2, min(ys_))
                bold = ref in loop_refs
                o.append(f'<text x="{x:.1f}" y="{y - 4:.1f}" font-size="{16 if bold else 12}" font-weight="{"bold" if bold else "normal"}" text-anchor="middle" '
                         f'fill="white" stroke="#111" stroke-width="3.2" paint-order="stroke">{ref}</text>')
            o.append("</g>")
            o.append(f'<rect x="{X0:.1f}" y="{Y0:.1f}" width="{W:.1f}" height="{H:.1f}" fill="none" stroke="#888"/>')
            o.append(f'<text x="{X0 + 6:.1f}" y="{Y0 + 18:.1f}" font-size="13" font-weight="bold" fill="#111" stroke="white" stroke-width="3" paint-order="stroke">{lay}</text>')
            # 5 mm bar
            bx0, by0 = X0 + W - 5 * S - 12, Y0 + H - 14
            o.append(f'<line x1="{bx0:.1f}" y1="{by0:.1f}" x2="{bx0 + 5 * S:.1f}" y2="{by0:.1f}" stroke="#111" stroke-width="7"/>')
            o.append(f'<line x1="{bx0:.1f}" y1="{by0:.1f}" x2="{bx0 + 5 * S:.1f}" y2="{by0:.1f}" stroke="white" stroke-width="3"/>')
            o.append(f'<text x="{bx0 + 2.5 * S:.1f}" y="{by0 - 8:.1f}" font-size="12" text-anchor="middle" fill="#111" stroke="white" stroke-width="3" paint-order="stroke">5 mm</text>')
        X0 = pad + k * (W + pad)
        ty = top + len(lays) * (H + gap) + 10
        o.append(f'<text x="{X0:.1f}" y="{ty}" font-size="17" font-weight="bold">{label}</text>')
        if heads:
            o.append(f'<text x="{X0:.1f}" y="{ty + 30}" font-size="20">{heads[k]}</text>')
        else:
            o.append(f'<text x="{X0:.1f}" y="{ty + 30}" font-size="20">loop area <tspan font-weight="bold">{r.area:.1f} mm²</tspan>   drop <tspan font-weight="bold">{r.drop * 1000:.2f} mV</tspan> at {r.amps:g} A ({r.drop / r.amps * 1000:.2f} mΩ)</text>')
            line = "  ".join(f"{a}→{b_} {v * 1000:.2f}" for a, b_, v in r.stretches)
            o.append(f'<text x="{X0:.1f}" y="{ty + 54}" font-size="12.5" fill="#333">copper drop by stretch, mV: {line}</text>')
        for n, t in enumerate(notes):
            o.append(f'<text x="{X0:.1f}" y="{ty + 78 + 19 * n}" font-size="12" fill="#555">{t}</text>')
    sx0, sy0 = tw - pad - 260, 40
    for i in range(100):
        cc = colours(np.array([i / 99]))[0]
        o.append(f'<rect x="{sx0 + i * 2.6:.1f}" y="{sy0}" width="2.7" height="12" fill="rgb({cc[0]:.0f},{cc[1]:.0f},{cc[2]:.0f})"/>')
    o.append(f'<text x="{sx0}" y="{sy0 - 6}" font-size="12" fill="#333">sheet current, A/mm, {"linear, saturating above the top" if lin else "log"}</text>')
    o.append(f'<text x="{sx0}" y="{sy0 + 28}" font-size="12">{0 if lin else kmin:.3g}</text><text x="{sx0 + 260}" y="{sy0 + 28}" font-size="12" text-anchor="end">{kmax:.3g}</text>')
    for n, t in enumerate(foot or []):
        o.append(f'<text x="{pad}" y="{th - 20 * len(foot) + 20 * n - 4}" font-size="13" fill="#222">{t}</text>')
    o.append(f'<text x="{pad}" y="{top - 10}" font-size="12.5" fill="#333">cyan: the loop the solved current takes (solid on copper, dashed through a part){"" if lin else ", its enclosed area shaded"}; white: pads and courtyards (dark on F.Cu). Every map at one scale.</text>')
    o.append("</svg>")
    out = Path(out)
    out.write_text("\n".join(o))
    png = out.with_suffix(".png")
    try:
        subprocess.run(["rsvg-convert", "-o", str(png), str(out)], check=True)
    except (OSError, subprocess.CalledProcessError):
        return out
    return png


def lin_png(K, kmax: float, cu=None) -> bytes:
    """|K| on one linear scale 0..kmax (above it saturates); bare board pale."""
    import numpy as np
    rgb = np.full(K.shape + (3,), 238.0)
    m = np.ones(K.shape, bool) if cu is None else cu
    rgb[m] = colours(np.clip(K[m] / kmax, 0, 1))
    return _png(rgb)


def proof_svg(res, g, out: Path, d: float, check, length=10.0, w=0.5, h=1.5, S=None, pl="B.Cu", stack_note="") -> Path:
    """One row per frequency: the plane's current (one linear scale), the cut across its middle with the
    width carrying 80 % of the return, and the current across that cut beside image theory's 2-D curve."""
    import numpy as np
    i = int((length / 2 - g.x0) / d)
    Wm, Hm = g.nx * d, g.ny * d
    S = S or 330.0 / Wm
    W, H = Wm * S, Hm * S
    PW = 210                      # the profile's width
    pad, top, gap = 30, 112, 22
    rows = []
    for r in res:
        k = r.Kx[pl][:, i]
        tot = k.sum()
        kin = np.real(k * np.conj(tot) / abs(tot)) / 1.0
        w80, lo, hi = hug(k, d, 0.8)
        w50 = hug(k, d, 0.5)[0]
        rows.append((r, kin, w80, lo, hi, w50))
    amps = abs(rows[0][1].sum() * d) or 1.0
    kref = 1.15 * max(float(np.max(x[1])) for x in rows)
    tw = pad + W + 24 + PW + 24 + 330 + pad
    th = top + len(rows) * (H + gap) + 120
    M = lambda X0, Y0: (lambda x, y: (X0 + (x - g.x0) * S, Y0 + (y - g.y0) * S))
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{tw:.0f}" height="{th:.0f}" font-family="Helvetica, Arial, sans-serif">',
         '<rect width="100%" height="100%" fill="white"/>',
         f'<text x="{pad}" y="34" font-size="22" font-weight="bold">How much the return hugs its trace, by frequency</text>',
         f'<text x="{pad}" y="58" font-size="13.5" fill="#444">A {length:g} mm x {w:g} mm trace on F.Cu (dashed), {h:.4g} mm over a {Wm:.0f} x {Hm:.0f} mm {pl} plane{stack_note}; {amps:.3g} A down a via, back by the plane.</text>',
         f'<text x="{pad}" y="78" font-size="13.5" fill="#444">The maps: the plane\'s current, one linear scale 0 to {kref:.3f} A/mm for every row (saturating where the current enters the plane).</text>',
         f'<text x="{pad}" y="98" font-size="13.5" fill="#444">Cyan: the width carrying 80 % of the return across the middle cut. Right of each map: the current across that cut, red solved, dashed image theory.</text>']
    for n, (r, kin, w80, lo, hi, w50) in enumerate(rows):
        X0, Y0 = pad, top + n * (H + gap)
        m = M(X0, Y0)
        Kmag = np.hypot(np.abs(r.Kx[pl]), np.abs(r.Ky[pl]))
        img = base64.b64encode(lin_png(Kmag, kref)).decode()
        o.append(f'<image x="{X0}" y="{Y0}" width="{W:.1f}" height="{H:.1f}" preserveAspectRatio="none" style="image-rendering:pixelated" href="data:image/png;base64,{img}"/>')
        (ax, ay), (bx, by) = m(0, -w / 2), m(length, w / 2)
        o.append(f'<rect x="{ax:.1f}" y="{ay:.1f}" width="{bx - ax:.1f}" height="{by - ay:.1f}" fill="none" stroke="white" stroke-width="1.4" stroke-dasharray="4 3"/>')
        vx, vy = m(length, 0); sx, sy = m(0, 0)
        o.append(f'<circle cx="{vx:.1f}" cy="{vy:.1f}" r="{0.3 * S:.1f}" fill="none" stroke="white" stroke-width="1.4"/>')
        o.append(f'<text x="{vx + 8:.1f}" y="{vy - 8:.1f}" font-size="11" fill="white">via</text>')
        if sx - 60 > X0:
            o.append(f'<text x="{sx - 8:.1f}" y="{sy - 8:.1f}" font-size="11" fill="white" text-anchor="end">source</text>')
        cx_, cy0 = m(length / 2, g.y0)
        o.append(f'<line x1="{cx_:.1f}" y1="{Y0}" x2="{cx_:.1f}" y2="{Y0 + H:.1f}" stroke="white" stroke-width="0.8" stroke-opacity="0.6"/>')
        ylo, yhi = Y0 + lo * d * S, Y0 + hi * d * S
        for xx in (cx_ - 7, cx_ + 7):
            pass
        o.append(f'<line x1="{cx_:.1f}" y1="{ylo:.1f}" x2="{cx_:.1f}" y2="{yhi:.1f}" stroke="#3fe0ff" stroke-width="4"/>')
        for yy in (ylo, yhi):
            o.append(f'<line x1="{cx_ - 9:.1f}" y1="{yy:.1f}" x2="{cx_ + 9:.1f}" y2="{yy:.1f}" stroke="#3fe0ff" stroke-width="3"/>')
        o.append(f'<rect x="{X0}" y="{Y0}" width="{W:.1f}" height="{H:.1f}" fill="none" stroke="#888"/>')
        # 5 mm bar
        bx0, by0 = X0 + W - 5 * S - 10, Y0 + H - 12
        o.append(f'<line x1="{bx0:.1f}" y1="{by0:.1f}" x2="{bx0 + 5 * S:.1f}" y2="{by0:.1f}" stroke="white" stroke-width="3"/>')
        o.append(f'<text x="{bx0 + 2.5 * S:.1f}" y="{by0 - 6:.1f}" font-size="11" text-anchor="middle" fill="white">5 mm</text>')
        # the profile across the cut, board y down the page as on the map
        P0 = X0 + W + 24
        o.append(f'<rect x="{P0}" y="{Y0}" width="{PW}" height="{H:.1f}" fill="#fafafa" stroke="#bbb"/>')
        o.append(f'<rect x="{P0}" y="{ylo:.1f}" width="{PW}" height="{yhi - ylo:.1f}" fill="#3fe0ff" fill-opacity="0.22"/>')
        ys = Y0 + (np.arange(len(kin)) + 0.5) * d * S
        xs = P0 + np.clip(kin / kref, 0, 1.05) * PW
        o.append('<polygon points="' + f"{P0},{ys[0]:.1f} " + " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys)) + f' {P0},{ys[-1]:.1f}" fill="#d0453a" fill-opacity="0.85" stroke="#8a1c14" stroke-width="1"/>')
        yy = g.Y
        lor = amps / (math.pi * w) * (np.arctan((yy + w / 2) / h) - np.arctan((yy - w / 2) / h))
        o.append('<polyline points="' + " ".join(f"{P0 + min(v / kref, 1.05) * PW:.1f},{Y0 + (k_ + 0.5) * d * S:.1f}" for k_, v in enumerate(lor)) + '" fill="none" stroke="#222" stroke-width="1.2" stroke-dasharray="4 3"/>')
        o.append(f'<text x="{P0 + PW - 4}" y="{Y0 + 14}" font-size="11" fill="#444" text-anchor="end">across the cut, A/mm</text>')
        # numbers
        T0 = P0 + PW + 24
        fl = f"{r.f / 1e6:g} MHz" if r.f >= 1e6 else (f"{r.f / 1e3:g} kHz" if r.f >= 1e3 else f"{r.f:g} Hz")
        o.append(f'<text x="{T0}" y="{Y0 + 34}" font-size="26" font-weight="bold">{fl}</text>')
        o.append(f'<text x="{T0}" y="{Y0 + 72}" font-size="17">80 % of the return in <tspan font-weight="bold">{w80:.{2 if w80 < 3 else 1}f} mm</tspan></text>')
        o.append(f'<text x="{T0}" y="{Y0 + 96}" font-size="15" fill="#333">50 % in {w50:.{2 if w50 < 3 else 1}f} mm</text>')
        o.append(f'<text x="{T0}" y="{Y0 + 130}" font-size="17">loop L <tspan font-weight="bold">{r.Lh * 1e9:.2f} nH</tspan></text>')
        o.append(f'<text x="{T0}" y="{Y0 + 154}" font-size="15" fill="#333">loop R {r.R * 1e3:.2f} mΩ</text>')
        o.append(f'<text x="{T0}" y="{Y0 + 178}" font-size="11.5" fill="#777">GMRES {r.iters} its, residual {r.resid:.0e}</text>')
    # the scale and the checks
    yb = top + len(rows) * (H + gap) + 4
    for q in range(100):
        cc = colours(np.array([q / 99]))[0]
        o.append(f'<rect x="{pad + q * 2.6:.1f}" y="{yb}" width="2.7" height="11" fill="rgb({cc[0]:.0f},{cc[1]:.0f},{cc[2]:.0f})"/>')
    o.append(f'<text x="{pad}" y="{yb + 25}" font-size="11.5">0</text><text x="{pad + 260}" y="{yb + 25}" font-size="11.5" text-anchor="end">{kref:.3f} A/mm, linear</text>')
    sl, fm, l10 = check
    yt = np.linspace(-200 * h - w, 200 * h + w, 400001)
    th_ = (np.arctan((yt + w / 2) / h) - np.arctan((yt - w / 2) / h)) / (math.pi * w)
    t80, t50 = (hug(th_.astype(complex), yt[1] - yt[0], q)[0] for q in (0.8, 0.5))
    foot = [f"Dashed: image theory for an endless {w:g} mm strip, I / (pi w) (atan((y + w/2)/h) - atan((y - w/2)/h)): 80 % in {t80:.2f} mm, 50 % in {t50:.2f} mm.",
            "A 10 mm loop's middle holds its 80 % a little tighter than an endless trace's; the 50 % width is image theory's.",
            f"L check: {sl:.3f} nH/mm solved (a 20 mm trace minus a 10 mm one, the ends cancel; {d:g} mm grid) vs {fm:.3f} nH/mm,",
            f"Hammerstad's microstrip in air with Wheeler's thickness ({(sl / fm - 1) * 100:+.1f} %). KCL by construction; V/I and J^T Z J / I^2 agree to {max(abs(x[0].Z / x[0].Z_energy - 1) for x in rows):.0e}."]
    for q, t_ in enumerate(foot):
        o.append(f'<text x="{pad}" y="{yb + 50 + 17 * q}" font-size="12.5" fill="#333">{t_}</text>')
    o.append("</svg>")
    out = Path(out)
    out.write_text("\n".join(o))
    png = out.with_suffix(".png")
    try:
        subprocess.run(["rsvg-convert", "-o", str(png), str(out)], check=True)
    except (OSError, subprocess.CalledProcessError):
        return out
    return png


class _View:
    """An AC solve dressed for svg_pair: |K| per layer, the board, its pads."""
    def __init__(self, r, net):
        import numpy as np
        self.K = {l: np.hypot(np.abs(r.Kx[l]), np.abs(r.Ky[l])) for l in r.Kx}
        self.L, self.g, self.board, self.cells = net.L, net.g, net.board, net.cells
        self.amps = net.amps


def ac_loop(net: Net, r) -> list:
    """The loop drawn: each stretch's ridge, then the part straight across, as streams() gives it."""
    out = []
    st = net.stretches()
    for k, (a, b) in enumerate(st):
        pth = ridge(net, r.I, a, b)
        pts = [tuple(net.xy[q]) for q in pth]
        out.append(("cu", pts[::2] + [pts[-1]]))
        nxt = st[k + 1][0] if k + 1 < len(st) else net.src
        q = net.cells[nxt][0]
        out.append(("part", [pts[-1], (q.x, q.y)]))
    return out


def part_L(b: Board, ref: str, role: str):
    """(nH, (low, high), source) for a part's own inductance from PARTS_L by its footprint, or None."""
    name = b.fpname.get(ref, "")
    for pat, ro, nh, rng, src in PARTS_L:
        if ro == role and re.search(pat, name, re.I):
            return nh, rng, src
    return None


def loop_parts(b: Board, src: str, through: list, esl=None, lpkg=None) -> list:
    """The parts the loop passes through, each with its own inductance: the source part (the --in and
    --out pads' part, a capacitor) its ESL, each --through part its package. esl: nH for the source part;
    lpkg: nH for every --through part, or {ref: nH}. [{ref, role, footprint, nH, range, source}];
    nH None where neither a default nor an override is known (counted as 0, and said)."""
    out = []
    def one(ref, role, over):
        d_ = part_L(b, ref, role)
        if over is not None:
            out.append({"ref": ref, "role": role, "footprint": b.fpname.get(ref, ""), "nH": float(over), "range": None, "source": "given on the command line"})
        elif d_:
            out.append({"ref": ref, "role": role, "footprint": b.fpname.get(ref, ""), "nH": d_[0], "range": list(d_[1]), "source": d_[2]})
        else:
            out.append({"ref": ref, "role": role, "footprint": b.fpname.get(ref, ""), "nH": None, "range": None,
                        "source": f"no default for footprint {b.fpname.get(ref, '?')!r}: give --{'esl' if role == 'esl' else 'lpkg'}"})
    one(src.split(".")[0], "esl", esl)
    seen = set()
    for a_, b_ in through:
        ref = a_.split(".")[0]
        if ref in seen:
            continue
        seen.add(ref)
        ov = lpkg.get(ref) if isinstance(lpkg, dict) else lpkg
        one(ref, "package", ov)
    return out


def parse_lpkg(s):
    """--lpkg: a number for every --through part, or REF=NH,REF=NH."""
    if s is None or s == "":
        return None
    if "=" not in s:
        return float(s)
    return {k.strip(): float(v) for k, v in (t.split("=", 1) for t in s.split(",") if t.strip())}


def edge_estimates(L_loop_nH: float, amps: float, trise_ns: float, coss_pF: float) -> dict:
    """From the whole loop's L only: the overshoot at the switch edge, L di/dt with I rising in t_rise,
    and the ring of L with the switch's C_oss. Both inputs assumed unless the datasheet gives them."""
    L = L_loop_nH * 1e-9
    return {"overshoot_V": L * amps / (trise_ns * 1e-9), "ring_MHz": 1 / (2 * math.pi * math.sqrt(L * coss_pF * 1e-12)) / 1e6,
            "trise_ns": trise_ns, "coss_pF": coss_pF, "from": "L_loop"}


def ac_numbers(r, net: Net, lumped=None) -> dict:
    """The numbers of one solve: Z, L, R, and per stretch the 80 % width, layer changes and its share of L."""
    w = 2 * math.pi * r.f
    st = []
    for (a, b), (_, _, v) in zip(net.stretches(), r.stretches):
        pth = ridge(net, r.I, a, b)
        wd, ncut, ch = stretch_hug(net, r, pth)
        w5 = stretch_hug(net, r, pth, 0.5)[0]
        st.append({"from": a, "to": b, "w80_mm": wd, "w50_mm": w5, "cuts": ncut, "layer_changes": ch, "L_share_nH": (v / net.amps / (1j * w)).real * 1e9})
    parts = [{"from": a, "to": b, "L_share_nH": (v / net.amps / (1j * w)).real * 1e9} for a, b, v in (r.links or [])]
    lumped = lumped if lumped is not None else net.lumped
    out = {"f_Hz": r.f, "L_nH": r.Lh * 1e9, "L_copper_nH": r.Lh * 1e9, "R_mohm": r.R * 1e3, "source_L_nH": (r.emf / (1j * w)).real * 1e9, "parts": parts,
           "stretches": st, "iters": r.iters, "resid": r.resid, "reciprocity": abs(r.Z / r.Z_energy - 1), "skipped": [list(x) for x in (r.skipped or [])]}
    if lumped is not None:
        lp = sum(q["nH"] or 0.0 for q in lumped)
        out.update({"L_parts_nH": lp, "L_loop_nH": r.Lh * 1e9 + lp, "parts_L": lumped})
    return out


def _fl(f):
    return f"{f / 1e6:g} MHz" if f >= 1e6 else (f"{f / 1e3:g} kHz" if f >= 1e3 else f"{f:g} Hz")


def ac_svg(sets: list, out: Path, title: str, sub: str, foot=None, S=36.0, refs=("C1", "U1"), frame=3.0) -> Path:
    """sets: [(label, AC)]: one column per solve, F.Cu over B.Cu, one linear scale."""
    import numpy as np
    views = [(_View(r, r.net)) for _, r in sets]
    allk = np.concatenate([v.K[l][v.K[l] > 0].ravel() for v in views for l in v.K])
    kmax = float(np.percentile(allk[allk > 0.01 * allk.max()], 90))
    cols, loops, heads = [], [], []
    for (label, r), v in zip(sets, views):
        nm = ac_numbers(r, r.net)
        notes = []
        for s_ in nm["stretches"]:
            notes.append(f"{s_['from']}→{s_['to']} copper: {s_['L_share_nH']:.2f} nH; 50 % of it in {s_['w50_mm']:.1f} mm, 80 % in {s_['w80_mm']:.1f} mm; {s_['layer_changes']} layer changes")
        notes.append("through the parts: " + ", ".join(f"{q['from']}→{q['to']} {q['L_share_nH']:.2f} nH" for q in nm["parts"]) + f", {r.net.sink}→{r.net.src} {nm['source_L_nH']:.2f} nH")
        cols.append((f"{label}, {_fl(r.f)}", v, notes))
        loops.append(ac_loop(r.net, r))
        if "L_loop_nH" in nm:
            notes.append("the parts' own: " + ", ".join(f"{q['ref']} {'ESL' if q['role'] == 'esl' else 'package'} " + (f"{q['nH']:.2f} nH" if q['nH'] is not None else "unknown (0)") for q in nm["parts_L"]))
            heads.append(f"L_copper <tspan font-weight=\"bold\">{nm['L_copper_nH']:.2f} nH</tspan>   L_loop <tspan font-weight=\"bold\">{nm['L_loop_nH']:.2f} nH</tspan>" + (f"   R {nm['R_mohm']:.1f} mΩ" if r.f <= 1.2e6 else ""))
        else:
            heads.append(f"L_copper <tspan font-weight=\"bold\">{nm['L_nH']:.2f} nH</tspan>" + (f"   R {nm['R_mohm']:.1f} mΩ" if r.f <= 1.2e6 else ""))
    # every layer that carries a tenth of the loop's peak current, top to bottom
    lays = [l for l in stack(sets[0][1].net.board) if any(float(v.K[l].max()) > 0.1 * kmax for v in views if l in v.K)]
    return svg_pair(cols, out, title, sub, loop_refs=refs, S=S, lin=True, kmax=kmax, loops=loops, heads=heads, foot=foot, frame=frame, layers=lays)


def run_ac(a) -> int:
    import time
    t0 = time.time()
    b = read(a.file)
    through = parse_through(a.through)
    print(f"pcb current {Path(a.file).name}: {a.amps:g} A in at {a.inp}, out at {a.out_pad}, at {', '.join(_fl(f) for f in a.freq)}")
    named = {a.inp.split(".")[0], a.out_pad.split(".")[0]} | {q.split(".")[0] for ab in through for q in ab}
    box = None
    if getattr(a, "crop", None):
        ps = [p for p in b.pads if p.ref in named]
        box = (min(p.x for p in ps) - a.crop, min(p.y for p in ps) - a.crop, max(p.x for p in ps) + a.crop, max(p.y for p in ps) + a.crop)
    st = stack(b); z = zs(b)
    print("  stack     " + ", ".join(f"{l} {b.thick[l] * 1000:.1f} um at {z[l]:.4f} mm" for l in st) + (f"; guessed {', '.join(b.guessed)}" if b.guessed else ""))
    lumped = loop_parts(b, a.inp, through, getattr(a, "esl", None), parse_lpkg(getattr(a, "lpkg", None)))
    for q in lumped:
        print(f"  part      {q['ref']} ({q['footprint'] or 'no footprint name'}) {'ESL' if q['role'] == 'esl' else 'package'} "
              + (f"{q['nH']:.2f} nH" + (f" (range {q['range'][0]:g}-{q['range'][1]:g})" if q['range'] else "") if q['nH'] is not None else "UNKNOWN, counted as 0")
              + f": {q['source']}")
        if q["nH"] is None:
            print(f"pcb current: WARNING: no inductance known for {q['ref']} ({q['footprint']!r}); L_loop leaves it out. Give "
                  f"--{'esl' if q['role'] == 'esl' else 'lpkg'} NH.", file=sys.stderr)
    four = len(b.thick) >= 4
    chk_d = min(a.grid, 0.05) if four else a.grid
    chk_note = check_note(chk_d, four=four)
    pool = None
    try:                                     # the proof check beside the board's solve, in its own process
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor
        pool = ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"))
        chk = pool.submit(plane_check, chk_d, four=four)
    except Exception:
        chk = None
    res, _ = solve_ac(b, a.grid, a.inp, a.out_pad, through, a.amps, a.freq, box=box, log=print)
    if res:
        res[0].net.lumped = lumped
    rows = []
    for r in res:
        nm = ac_numbers(r, r.net); rows.append(nm)
        print(f"  {_fl(r.f):>9}  L_copper {nm['L_copper_nH']:.3f} nH  L_loop {nm['L_loop_nH']:.3f} nH  R {nm['R_mohm']:.2f} mOhm{'' if r.f <= 1.2e6 else ' (a floor: no skin model)'}  " +
              "  ".join(f"{s_['from']}->{s_['to']} {s_['L_share_nH']:.2f} nH, 50 % in {s_['w50_mm']:.1f} mm, 80 % in {s_['w80_mm']:.1f} mm, {s_['layer_changes']} layer changes" for s_ in nm["stretches"]) +
              "  strips " + " ".join(f"{q['from']}->{q['to']} {q['L_share_nH']:.2f}" for q in nm["parts"]) + f" {a.out_pad}->{a.inp} {nm['source_L_nH']:.2f} nH")
    # the edge from the whole loop, at the frequency nearest 10 MHz (the plateau; 1 MHz is in transition on a thin plane)
    ref = min(rows, key=lambda x: abs(math.log10(x["f_Hz"] / 1e7)))
    est = edge_estimates(ref["L_loop_nH"], a.amps, a.trise, a.coss)
    print(f"  edge      from L_loop {ref['L_loop_nH']:.2f} nH at {_fl(ref['f_Hz'])}: overshoot ~ L x {a.amps:g} A / {a.trise:g} ns = {est['overshoot_V']:.2f} V; "
          f"ring with C_oss {a.coss:g} pF {est['ring_MHz']:.0f} MHz (t_rise and C_oss assumed unless given)")
    try:
        chk = chk.result() if chk is not None else plane_check(chk_d, four=four)
    except Exception:
        chk = plane_check(chk_d, four=four)
    if pool:
        pool.shutdown()
    print(f"  check     reciprocity worst {max(x['reciprocity'] for x in rows):.0e} (an algebra check of the matvec, to the solve's 1e-4); trace over {"In1 (JLC prepreg)" if four else "B.Cu"} {chk[0]:.4f} nH/mm vs microstrip {chk[1]:.4f} ({(chk[0] / chk[1] - 1) * 100:+.1f} %, the model's internal inductance; {chk_note})")
    out = Path(a.o) if a.o else Path(a.file).with_name(f"current-ac-{Path(a.file).stem}.svg")
    pic = ac_svg([(Path(a.file).stem, r) for r in res], out, "Copper current, AC", f"{a.amps:g} A, {a.inp} to {a.out_pad} through {a.through}", refs=tuple(sorted(named)))
    Path(out).with_suffix(".json").write_text(json.dumps({"board": str(a.file), "amps": a.amps, "grid_mm": a.grid, "rows": rows, "parts_L": lumped,
                                                          "edge": dict(est, f_Hz=ref["f_Hz"], L_loop_nH=ref["L_loop_nH"]),
                                                          "L_check": {"solved_nH_mm": chk[0], "formula_nH_mm": chk[1]}}, indent=1))
    print(f"  {pic}")
    print(f"  {time.time() - t0:.1f} s")
    return 0


def run_proof(a) -> int:
    import time
    t0 = time.time()
    freqs = a.freq or [100, 1e4, 1e5, 1e6, 1e7]
    base = Path(a.o) if a.o else Path("current-plane-proof.svg")
    for four in (False, True):
        d = min(a.grid, 0.05) if four else a.grid          # the return under a 0.21 mm prepreg is a few mm wide
        mg, hf = (4.0, 5.0) if four else (10.0, 12.0)
        bd = plane_board(margin=mg, half=hf, four=four)
        pl, h = plane_of(bd)
        name = "JLC 4-layer, F.Cu over In1.Cu" if four else "2-layer, F.Cu over B.Cu"
        print(f"pcb current --proof ({name}): 10 x 0.5 mm trace {h:.4g} mm over a plane, {d} mm grid")
        res, (_, _, g, _) = solve_ac(bd, d, "P.1", "Q.1", [], 1.0, freqs, box=plane_box(10.0, d, mg, hf), log=print)
        note = check_note(d, four=four)
        chk = plane_check(d, four=four)
        print(f"  L check   {chk[0]:.4f} nH/mm solved vs {chk[1]:.4f} formula ({(chk[0] / chk[1] - 1) * 100:+.1f} %); the 10 mm loop {chk[2]:.3f} nH; {note}")
        i = int((5.0 - g.x0) / d)
        rows = []
        for r in res:
            k = r.Kx[pl][:, i]
            rows.append({"f_Hz": r.f, "L_nH": r.Lh * 1e9, "R_mohm": r.R * 1e3, "w80_mm": hug(k, d)[0], "w50_mm": hug(k, d, 0.5)[0],
                         "iters": r.iters, "reciprocity": abs(r.Z / r.Z_energy - 1)})
            print(f"  {r.f:>12,.0f} Hz  80 % in {rows[-1]['w80_mm']:.2f} mm, 50 % in {rows[-1]['w50_mm']:.2f} mm")
        out = base.with_name(base.stem + ("-4layer" if four else "") + base.suffix)
        pic = proof_svg(res, g, out, d, chk, h=h, pl=pl, stack_note=" (JLC04161H-7628 prepreg)" if four else "")
        out.with_suffix(".json").write_text(json.dumps({"stack": name, "h_mm": h, "grid_mm": d, "rows": rows,
                                                        "L_check": {"solved_nH_mm": chk[0], "formula_nH_mm": chk[1], "loop10_nH": chk[2]}}, indent=1))
        print(f"  {pic}")
    print(f"  {time.time() - t0:.1f} s")
    return 0


# ---------------------------------------------------------------- the verb

def parse_through(s: str) -> list:
    out = []
    for item in (s or "").split(","):
        item = item.strip()
        if not item:
            continue
        a, _, b_ = item.partition(":")
        if not b_:
            raise SystemExit(f"pcb current: --through wants A:B pairs, e.g. U1.3:U1.5,L1.1:L1.2: {item!r}")
        out.append((a, b_))
    return out


def report(r: Result, d: float, chk) -> list[str]:
    got, want = chk
    lines = [f"  drop      {r.drop * 1000:.3f} mV at {r.amps:g} A = {r.drop / r.amps * 1000:.3f} mOhm of copper",
             f"  loop      {r.area:.2f} mm^2 enclosed",
             "  stretches " + "  ".join(f"{a}->{b_} {v * 1000:.3f} mV" for a, b_, v in r.stretches),
             f"  check     KCL residual {r.kcl:.2e} A of {r.amps:g} A in = out; plain 10 x 0.5 mm trace {got * 1000:.3f} mOhm vs rho L/(w t) {want * 1000:.3f} ({(got / want - 1) * 100:+.1f} %), grid {d} mm"]
    return lines


def run(a) -> int:
    lines_out()
    if getattr(a, "proof", False):
        return run_proof(a)
    if getattr(a, "all", False):
        from . import loops
        if not a.loops:
            spec = loops.find(Path(a.file))
            a.loops = str(Path(a.o).with_suffix(".find.json") if a.o else Path(a.file).with_name(f"loops-{Path(a.file).stem}.find.json"))
            Path(a.loops).write_text(json.dumps(spec, indent=1))
        if getattr(a, "refill", False):
            from .fill import refill
            filled = (Path(a.o).parent if a.o else Path(a.file).parent) / f"{Path(a.file).stem}-refilled.kicad_pcb"
            why = refill(Path(a.file), filled)
            if why:
                raise SystemExit(f"pcb current --refill: {why}")
            a.file, a.refill = filled, False
        return loops.run(a)
    if not (a.file and a.inp and a.out_pad):
        raise SystemExit("pcb current: BOARD --in PAD --out PAD, or --proof")
    if getattr(a, "refill", False):
        from .fill import refill
        filled = (Path(a.o).parent if a.o else Path(a.file).parent) / f"{Path(a.file).stem}-refilled.kicad_pcb"
        why = refill(Path(a.file), filled)
        if why:
            raise SystemExit(f"pcb current --refill: {why}")
        print(f"  refilled by KiCad: {filled}")
        a.file = filled
    if getattr(a, "freq", None):
        return run_ac(a)
    t0 = __import__("time").time()
    b = read(a.file)
    through = parse_through(a.through)
    r = solve(b, a.grid, a.inp, a.out_pad, through, a.amps)
    chk = trace_check(a.grid)
    print(f"pcb current {Path(a.file).name}: {a.amps:g} A in at {a.inp}, out at {a.out_pad}")
    for line in report(r, a.grid, chk):
        print(line)
    if b.guessed:
        print("  guessed   " + ", ".join(b.guessed))
    out = Path(a.o) if a.o else Path(a.file).with_name(f"current-{Path(a.file).stem}.svg")
    pic = svg_pair([(Path(a.file).stem, r, [])], out, "Copper current", f"{a.amps:g} A, {a.inp} to {a.out_pad} through {a.through}")
    Path(out).with_suffix(".json").write_text(json.dumps(
        {"board": str(a.file), "amps": a.amps, "drop_V": r.drop, "loop_mm2": r.area, "kcl_A": r.kcl,
         "stretches": [{"from": x, "to": y, "V": v} for x, y, v in r.stretches],
         "trace_check": {"solved_ohm": chk[0], "formula_ohm": chk[1]}, "grid_mm": a.grid}, indent=1))
    print(f"  {pic}")
    print(f"  {__import__('time').time() - t0:.1f} s")
    return 0


def add_args(p) -> None:
    """The verb's arguments, shared by `pcb current` (pcb/cli.py) and `python -m pcb.current`."""
    import argparse
    p.add_argument("file", type=Path, nargs="?")
    p.add_argument("--in", dest="inp", help="the pad the current goes in at, e.g. C1.1")
    p.add_argument("--out", dest="out_pad", help="the pad it comes out at, e.g. C1.2")
    p.add_argument("--through", default="", help="A:B pad pairs the current crosses off the copper (a switch, an inductor, a cap), in path order, e.g. U1.3:U1.5,L1.1:L1.2,C3.1:C3.2")
    p.add_argument("--freq", type=float, action="append", default=None, metavar="HZ",
                   help="solve at this frequency too, with every bar's partial inductance: the loop's L and R, the maps at it; repeatable")
    p.add_argument("--proof", action="store_true", help="no board: a 10 x 0.5 mm trace over a plane, 2-layer (B.Cu 1.5 mm down) and JLC 4-layer (In1 one 0.21 mm prepreg down), the return at each --freq (default 100 Hz to 10 MHz) and L against the microstrip formula")
    p.add_argument("--crop", type=float, default=None, metavar="MM", help="with --freq: solve only the copper within MM of the named parts' pads (a few mm is enough above 1 MHz on a 4-layer board: the return hugs; not on a 2-layer one)")
    p.add_argument("--esl", type=float, default=None, metavar="NH", help="with --freq: the source part's (the --in/--out cap's) ESL, nH; default by its footprint (PARTS_L in pcb/pcb/current.py)")
    p.add_argument("--lpkg", default=None, metavar="NH|REF=NH,...", help="with --freq: each --through part's package inductance, pin to pin, nH; default by its footprint")
    p.add_argument("--trise", type=float, default=4.0, metavar="NS", help="with --freq: the switch edge for the overshoot estimate, ns (default 4, assumed)")
    p.add_argument("--coss", type=float, default=200.0, metavar="PF", help="with --freq: the switch's C_oss for the ring estimate, pF (default 200, assumed)")
    p.add_argument("--refill", action="store_true", help="fill every pour with KiCad first, into BOARD-refilled.kicad_pcb beside the picture, and solve that (a saved fill can be stale)")
    p.add_argument("--amps", type=float, default=2.0, help="the current, A (default 2)")
    p.add_argument("--grid", type=float, default=0.1, help="cell size, mm (default 0.1)")
    p.add_argument("-o", default=None, help="the picture; default current-BOARD.svg beside the board (+ .png, + .json)")
    p.add_argument("--all", action="store_true", help="every loop on the board, from the netlist and the parts' pins.md plus the circuit file's bypass and near lines (lines win where they name a pin; `python -m pcb.loops BOARD` lists them without a solve), one whole-board network, each loop a port: "
                   "the table, the coupling matrix, the picture (pcb/pcb/loops.py); --freq default 10 MHz")
    p.add_argument("--jobs", type=int, default=2, help="with --all: ports solved at once in threads (default 2; each holds its own Krylov basis, about 1 GB on a 50 mm board)")
    p.add_argument("--pin-amps", type=float, default=0.1, help="with --all: each chip pin's assumed transient for the design driven at once, A (default 0.1; a hot loop takes --amps)")
    p.add_argument("--loops", default=None, help=argparse.SUPPRESS)


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="pcb current", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_args(p)
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
