# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The board's steady temperature rise over ambient, from each part's watts.

The model: the copper as one sheet that spreads heat sideways, each face
losing h x area x rise to the air. Sheet conductance per square is 385
W/mK x each copper layer's thickness x its coverage, plus FR4's 0.3 W/mK
x the board's thickness (about 2 % of it). Thicknesses come from the
board's stackup; a board without one is 35 um (1 oz) outer, 15.2 um
inner, and the output says it guessed. Each part's watts spread evenly
over its courtyard (its pads and drawing where it has none). A shaded
face region loses nothing: the bottom under a module on standoffs, the
top under a shield can. Junction = the hottest board cell under the
part + W x psi, psi being the datasheet's psiJB in K/W (--psi for a
line that gives none). The grid is solved directly (scipy's sparse LU), exact
for the grid; no iteration tolerance.

The load table, one file, written by hand:

    # client test board
    U16 1.2  psi=10        # stepper, 1.2 A
    R77 R78 0.16           # both sense resistors, 0.16 W each

    [typical]              # 2 pumps at 0.25 A, one solenoid held at 1 A
    U21 0.9  psi=15
    U17 450mW

    [worst]                # every port at the 1.5 A limit
    U21 U22 U23 U24 2  psi=15

A line is refs, then watts (0.9, 0.9W, 900mW), then psi=K/W if the part
has one. `#` starts a comment; the comment on a [name] line is the
case's note. Lines above the first [name] are in every case, and a
case's own line for a part replaces the shared one. A file with no
[name] is one case named after the file.

The check beside every answer: total W / (exposed area x h), the rise
of a board that spread its heat perfectly. With no face shaded the map's
mean equals it (energy balance); shading lifts the mean a little above
it, and a mean far from it is a bug in the model. The picture: the map
over the outline, the listed parts' courtyards and refs with their
junction rise, the hottest point marked, shaded regions dashed, a
scale in K. Reads the board only; writes nothing to it, so no
before-copy."""
from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

K_CU = 385.0          # W/mK
K_FR4 = 0.3           # W/mK, in-plane, glass-epoxy
OUTER_GUESS = 0.035   # mm, 1 oz
INNER_GUESS = 0.0152  # mm, JLC's 0.5 oz inner


def need_numpy():
    """numpy and scipy, or the one line that installs them into this python."""
    try:
        import numpy  # noqa: F401
        import scipy.sparse  # noqa: F401
    except ImportError:
        raise SystemExit(f"pcb heat needs numpy and scipy: {sys.executable} -m pip install numpy scipy")


# ---------------------------------------------------------------- load table

@dataclass
class Case:
    name: str
    note: str = ""
    loads: dict = field(default_factory=dict)       # ref -> (watts, psi or None)


_W = re.compile(r"^([0-9]*\.?[0-9]+(?:e-?[0-9]+)?)(mw|w)?$", re.I)


def read_loads(path: Path) -> list[Case]:
    """The cases in a load table, in file order, each with the shared lines
    above the first [name] folded in under its own."""
    shared: dict = {}
    cases: list[Case] = []
    cur = shared
    for n, raw in enumerate(Path(path).read_text().splitlines(), 1):
        line, _, note = raw.partition("#")
        line = line.strip()
        if not line:
            continue
        where = f"{path.name}:{n}"
        if line.startswith("["):
            if not line.endswith("]") or not line[1:-1].strip():
                raise SystemExit(f"{where}: a case is [name] on its own line: {raw.strip()!r}")
            name = line[1:-1].strip()
            if any(c.name == name for c in cases):
                raise SystemExit(f"{where}: case [{name}] twice")
            cases.append(Case(name, note.strip()))
            cur = cases[-1].loads
            continue
        toks = line.split()
        psi = None
        if toks[-1].lower().startswith("psi="):
            try:
                psi = float(toks.pop()[4:])
            except ValueError:
                raise SystemExit(f"{where}: psi=K/W wants a number: {raw.strip()!r}")
        m = _W.match(toks[-1]) if toks else None
        if not m or len(toks) < 2:
            raise SystemExit(f"{where}: REF [REF ...] WATTS [psi=K/W], e.g. `U21 0.9 psi=15`: {raw.strip()!r}")
        w = float(m.group(1)) / (1000.0 if (m.group(2) or "").lower() == "mw" else 1.0)
        for ref in toks[:-1]:
            if ref in cur:
                raise SystemExit(f"{where}: {ref} twice in one {'case' if cur is not shared else 'shared block'}")
            cur[ref] = (w, psi)
    if not cases:
        return [Case(Path(path).stem, "", shared)]
    for c in cases:
        c.loads = {**shared, **c.loads}
    return cases


# ---------------------------------------------------------------- the board

def copper(path: Path, outer_cover: float, inner_cover: float) -> tuple[list[tuple[str, float, float]], float, list[str]]:
    """(layer, thickness mm, coverage) per copper layer, the board's
    thickness in mm, and what was guessed. From the (stackup ...) node
    when the board has one, else 1 oz outer and 15.2 um inner."""
    from lcsc2kicad import sx
    from .kicad import copper_index
    doc = sx.parse(Path(path).read_text(encoding="utf-8"))[0]
    names = sorted(copper_index(doc), key=lambda n: (n == "B.Cu", n != "F.Cu", n))
    setup = sx.get(doc, "setup") or []
    st = sx.get(setup, "stackup")
    thick, guesses = {}, []
    board_t = 0.0
    if st is not None:
        for l in sx.find(st, "layer"):
            t = sx.get(l, "thickness")
            if t is None:
                continue
            kind = str((sx.get(l, "type") or [None, ""])[1])
            if kind == "copper":
                thick[str(l[1])] = float(t[1])
            elif kind in ("core", "prepreg"):
                board_t += float(t[1])
    for n in names:
        if n not in thick:
            thick[n] = OUTER_GUESS if n in ("F.Cu", "B.Cu") else INNER_GUESS
            guesses.append(f"{n} {thick[n] * 1000:g} um")
    if board_t:
        board_t += sum(thick.values())
    else:
        g = sx.get(sx.get(doc, "general") or [], "thickness")
        board_t = float(g[1]) if g else 1.6
    layers = [(n, thick[n], outer_cover if n in ("F.Cu", "B.Cu") else inner_cover) for n in names]
    return layers, board_t, (["no stackup in the board: " + ", ".join(guesses)] if guesses else [])


def footprint_box(c) -> tuple[float, float, float, float]:
    """A part's courtyard extent in the board frame, or its pads and drawing."""
    pts = [p for s in c.shapes if s.layer in ("TopCourtyard", "BottomCourtyard") for p in s.points]
    if pts:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)
    return c.bbox()


@dataclass
class Grid:
    x0: float
    y0: float
    d: float              # mm
    nx: int
    ny: int
    inside: object        # bool [ny, nx], row 0 at y0 (the bottom: board frame is Y up)

    def overlap(self, box):
        """Each cell's area inside box (x0, y0, x1, y1), mm2, [ny, nx]."""
        import numpy as np
        bx0, by0, bx1, by1 = box
        ex = self.x0 + self.d * np.arange(self.nx + 1)
        ey = self.y0 + self.d * np.arange(self.ny + 1)
        ox = np.clip(np.minimum(ex[1:], bx1) - np.maximum(ex[:-1], bx0), 0, None)
        oy = np.clip(np.minimum(ey[1:], by1) - np.maximum(ey[:-1], by0), 0, None)
        return np.outer(oy, ox)

    def centres_in(self, box):
        import numpy as np
        bx0, by0, bx1, by1 = box
        cx = self.x0 + self.d * (np.arange(self.nx) + 0.5)
        cy = self.y0 + self.d * (np.arange(self.ny) + 0.5)
        return np.outer((cy >= by0) & (cy <= by1), (cx >= bx0) & (cx <= bx1))


def grid_over(loops: list, d: float) -> Grid:
    """Cells of d mm over the closed Edge.Cuts loops, a cell inside when
    its centre is (even-odd, so a cutout is out)."""
    import numpy as np
    closed = [pts for pts, c in loops if c]
    if not closed:
        raise SystemExit("heat: the board has no closed outline on Edge.Cuts; pcb outline --snap closes one")
    xs = [x for pts in closed for x, _ in pts]; ys = [y for pts in closed for _, y in pts]
    x0, y0 = min(xs), min(ys)
    nx, ny = max(1, round((max(xs) - x0) / d)), max(1, round((max(ys) - y0) / d))
    cx = x0 + d * (np.arange(nx) + 0.5)
    cy = y0 + d * (np.arange(ny) + 0.5)
    X, Y = np.meshgrid(cx, cy)
    inside = np.zeros((ny, nx), bool)
    for pts in closed:
        for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
            if ay == by:
                continue
            cross = ((ay > Y) != (by > Y)) & (X < ax + (Y - ay) * (bx - ax) / (by - ay))
            inside ^= cross
    return Grid(x0, y0, d, nx, ny, inside)


# ---------------------------------------------------------------- the solve

def solve(inside, d_mm: float, sheet: float, h_top, h_bot, q):
    """Rise over ambient, K, per cell. inside: bool [ny, nx]; sheet: W/K
    per square between neighbouring cells; h_top, h_bot: W/m2K per cell
    ([ny, nx] or a number; 0 where a face is shaded); q: W per cell.
    Cells outside are 0. Direct sparse solve."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve
    ny, nx = inside.shape
    idx = -np.ones((ny, nx), int)
    idx[inside] = np.arange(int(inside.sum()))
    n = int(inside.sum())
    area = (d_mm * 1e-3) ** 2
    ha = (np.broadcast_to(h_top, inside.shape) + np.broadcast_to(h_bot, inside.shape)) * area
    diag = ha[inside].astype(float).copy()
    rows, cols = [], []
    for a, b in ((idx[:, :-1], idx[:, 1:]), (idx[:-1, :], idx[1:, :])):
        m = (a >= 0) & (b >= 0)
        rows.append(a[m]); cols.append(b[m])
    r, c = np.concatenate(rows), np.concatenate(cols)
    np.add.at(diag, r, sheet); np.add.at(diag, c, sheet)
    A = coo_matrix((np.concatenate([diag, -sheet * np.ones(2 * len(r))]),
                    (np.concatenate([np.arange(n), r, c]), np.concatenate([np.arange(n), c, r]))), shape=(n, n)).tocsc()
    if not diag.any() or not ha[inside].any():
        raise SystemExit("heat: every face is shaded; the heat has nowhere to go")
    t = np.zeros((ny, nx))
    t[inside] = spsolve(A, np.asarray(q, float)[inside])
    return t


# ---------------------------------------------------------------- the verb

def _shades(b, specs: list[str], g: Grid):
    """[(face, box, label)] from --shade: REF (the face the part sits on,
    under its courtyard) or X,Y,W,H[,top] (board frame, bottom by default)."""
    out = []
    for s in specs:
        parts = s.split(",")
        if len(parts) in (4, 5):
            try:
                x, y, w, h = (float(v) for v in parts[:4])
            except ValueError:
                raise SystemExit(f"--shade {s}: X,Y,W,H[,top|bottom] in mm, board frame, or a REF")
            face = parts[4].strip().lower() if len(parts) == 5 else "bottom"
            if face not in ("top", "bottom"):
                raise SystemExit(f"--shade {s}: the face is top or bottom")
            out.append((face, (x, y, x + w, y + h), f"{face} shaded"))
        else:
            c = b.component(s)
            if c is None:
                raise SystemExit(f"--shade {s}: no part {s!r} on the board, and not X,Y,W,H")
            face = "bottom" if c.side == "Bottom" else "top"
            out.append((face, footprint_box(c), f"{face} shaded under {s}"))
    return out


def run(a, work: Path, rsvg) -> int:
    need_numpy()
    import numpy as np
    from . import kicad
    t0 = __import__("time").time()
    if a.file.suffix.lower() != ".kicad_pcb":
        raise SystemExit("heat is for a KiCad board")
    cases = read_loads(a.loads)
    if a.case:
        by = {c.name: c for c in cases}
        miss = [n for n in a.case if n not in by]
        if miss:
            raise SystemExit(f"--case {' '.join(miss)}: {a.loads.name} has " + " ".join(f"[{c.name}]" for c in cases))
        cases = [by[n] for n in a.case]
    try:
        oc, ic = (float(v) / 100 for v in a.cover.split(","))
    except ValueError:
        raise SystemExit(f"--cover {a.cover}: OUTER,INNER in %, e.g. 60,90")
    b = kicad.load(a.file)
    layers, board_t, guesses = copper(a.file, oc, ic)
    sheet = K_CU * sum(t * cov for _n, t, cov in layers) * 1e-3 + K_FR4 * board_t * 1e-3
    g = grid_over(b.edge_loops, a.grid)
    h_top = np.full((g.ny, g.nx), a.h); h_bot = np.full((g.ny, g.nx), a.h)
    shades = _shades(b, a.shade or [], g)
    for face, box, _l in shades:
        (h_top if face == "top" else h_bot)[g.centres_in(box)] = 0.0
    exposed = float(((h_top > 0).astype(int) + (h_bot > 0))[g.inside].sum()) * (g.d * 1e-3) ** 2
    print(f"{a.file.name}: {g.nx} x {g.ny} cells of {g.d:g} mm, h {a.h:g} W/m2K per face, "
          f"sheet {sheet:.4f} W/K per square (" + ", ".join(f"{n} {t * 1000:g} um x {cov * 100:g} %" for n, t, cov in layers)
          + f", FR4 {board_t:.2f} mm)")
    for gs in guesses:
        print(f"  guess: {gs}")
    for face, box, label in shades:
        print(f"  {label}: x {box[0]:.1f}..{box[2]:.1f}, y {box[1]:.1f}..{box[3]:.1f}")
    shown = []
    for case in cases:
        q = np.zeros((g.ny, g.nx))
        boxes = {}
        for ref, (w, _psi) in case.loads.items():
            c = b.component(ref)
            if c is None:
                raise SystemExit(f"{a.loads.name} [{case.name}]: no part {ref} on {a.file.name}")
            box = footprint_box(c)
            ov = g.overlap(box) * g.inside
            if w > 0 and ov.sum() <= 0:
                raise SystemExit(f"{ref} sits off the outline; its {w:g} W has nowhere to go")
            boxes[ref] = (box, ov > 0)
            if w > 0:
                q += w * ov / ov.sum()
        t = solve(g.inside, g.d, sheet, h_top, h_bot, q)
        tot = float(q.sum())
        mean = float(t[g.inside].mean())
        jmax = np.unravel_index(int(np.argmax(np.where(g.inside, t, -1))), t.shape)
        hx, hy = g.x0 + g.d * (jmax[1] + 0.5), g.y0 + g.d * (jmax[0] + 0.5)
        lumped = tot / (exposed * a.h) if exposed else float("inf")
        print(f"\n[{case.name}]" + (f"  {case.note}" if case.note else ""))
        print(f"  {tot:.2f} W; lumped check {tot:.2f} W / ({exposed * 1e4:.1f} cm2 exposed x {a.h:g}) = +{lumped:.1f} K; "
              f"map mean +{mean:.1f} K, max +{t.max():.1f} K at {hx:.1f},{hy:.1f}")
        rows = []
        for ref, (w, psi) in sorted(case.loads.items(), key=lambda kv: -kv[1][0]):
            if w < a.min:
                continue
            p = a.psi if psi is None else psi
            local = float(t[boxes[ref][1]].max())
            rows.append((ref, w, local, local + w * p, p))
        if rows:
            print(f"  {'part':6}{'W':>6}{'board':>8}{'junction':>10}{'psi':>6}")
            for ref, w, local, j, p in rows:
                print(f"  {ref:6}{w:6.2f}{'+%.1f K' % local:>8}{'+%.1f K' % j:>10}{p:6g}")
        left = sum(1 for _r, (w, _p) in case.loads.items() if 0 < w < a.min)
        if left:
            print(f"  {left} part(s) under {a.min:g} W not listed; --min 0 lists them")
        out = _out(a, work, case, len(cases))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(_svg(b, g, t, case, rows, boxes, shades, (hx, hy), tot, mean, lumped, a))
        shown.append(out)
        conv = rsvg()
        if conv:
            import subprocess
            png = out.with_suffix(".png")
            subprocess.run([conv, str(out), "-o", str(png)], check=False)
            shown.append(png)
    print()
    for p in shown:
        print(p)
    print(f"  {__import__('time').time() - t0:.1f} s")
    return 0


def _out(a, work: Path, case: Case, n: int) -> Path:
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", case.name).strip("-") or "case"
    if a.o:
        return a.o if n == 1 else a.o.with_name(f"{a.o.stem}-{slug}{a.o.suffix}")
    return work / "tiles" / f"heat-{a.file.stem}-{slug}.svg"


# ---------------------------------------------------------------- the picture

_STOPS = [(0.0, (0, 0, 4)), (0.13, (31, 12, 72)), (0.25, (85, 15, 109)), (0.38, (136, 34, 106)),
          (0.5, (186, 54, 85)), (0.63, (227, 89, 51)), (0.75, (249, 140, 10)), (0.88, (249, 201, 50)), (1.0, (252, 255, 164))]


def colour(f: float) -> str:
    """inferno, 0 to 1."""
    f = min(1.0, max(0.0, f))
    for (fa, ca), (fb, cb) in zip(_STOPS, _STOPS[1:]):
        if f <= fb:
            u = (f - fa) / (fb - fa)
            return "#%02x%02x%02x" % tuple(round(x + (y - x) * u) for x, y in zip(ca, cb))
    return "#fcffa4"


def _ticks(lo: float, hi: float) -> list[float]:
    span = max(hi - lo, 1e-9)
    step = next(s for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000) if span / s <= 8)
    v = math.ceil(lo / step) * step
    out = []
    while v <= hi + 1e-9:
        out.append(v); v += step
    return out


def _svg(b, g: Grid, t, case: Case, rows, boxes, shades, hot, tot, mean, lumped, a) -> str:
    import numpy as np
    PX = max(4.0, min(14.0, 1100.0 / max(g.nx * g.d, g.ny * g.d)))
    m = 12.0
    top = 44.0
    bw, bh = g.nx * g.d * PX, g.ny * g.d * PX
    W, H = max(m + bw + 110, 640.0), top + bh + m + 16
    X = lambda x: m + (x - g.x0) * PX
    Y = lambda y: top + (g.y0 + g.ny * g.d - y) * PX
    lo, hi = float(t[g.inside].min()), float(t[g.inside].max())
    span = max(hi - lo, 1e-9)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}" font-family="Helvetica, Arial, sans-serif">',
         '<rect width="100%" height="100%" fill="white"/>',
         f'<text x="{m}" y="17" font-size="13" font-weight="bold">{escape(b.path.name)}  [{escape(case.name)}]  {tot:.2f} W: '
         f'mean +{mean:.1f} K, max +{hi:.1f} K (lumped check +{lumped:.1f} K)</text>',
         f'<text x="{m}" y="34" font-size="11" fill="#555">rise over ambient; h {a.h:g} W/m2K per face; copper cover {a.cover.replace(",", " % outer, ")} % inner; '
         f'{g.d:g} mm grid; Tj = board + W x psi</text>']
    # the map: 64 levels, each row as runs of one level
    lev = np.clip(((t - lo) / span * 63.999).astype(int), 0, 63)
    o.append('<g shape-rendering="crispEdges">')
    for j in range(g.ny):
        i = 0
        while i < g.nx:
            if not g.inside[j, i]:
                i += 1; continue
            k = i
            while k + 1 < g.nx and g.inside[j, k + 1] and lev[j, k + 1] == lev[j, i]:
                k += 1
            y = g.y0 + (j + 1) * g.d
            o.append(f'<rect x="{X(g.x0 + i * g.d):.1f}" y="{Y(y):.1f}" width="{(k - i + 1) * g.d * PX + 0.3:.1f}" '
                     f'height="{g.d * PX + 0.3:.1f}" fill="{colour((lev[j, i] + 0.5) / 64)}"/>')
            i = k + 1
    o.append('</g>')
    closed = [pts for pts, c in b.edge_loops if c]
    d = " ".join("M" + " L".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts) + " Z" for pts in closed)
    o.append(f'<path d="{d}" fill="none" stroke="#111" stroke-width="1.5"/>')
    halo = 'paint-order="stroke" stroke="#000" stroke-width="2.5" stroke-linejoin="round"'
    for face, (x0, y0, x1, y1), label in shades:
        o.append(f'<rect x="{X(x0):.1f}" y="{Y(y1):.1f}" width="{(x1 - x0) * PX:.1f}" height="{(y1 - y0) * PX:.1f}" '
                 f'fill="none" stroke="#9ef" stroke-width="1.2" stroke-dasharray="6 4"/>')
        o.append(f'<text x="{X(x0) + 4:.1f}" y="{Y(y0) - 5:.1f}" font-size="11" fill="#9ef" {halo}>{escape(label)}</text>')
    for ref, w, local, j, _p in rows:
        (x0, y0, x1, y1), _ = boxes[ref]
        o.append(f'<rect x="{X(x0):.1f}" y="{Y(y1):.1f}" width="{(x1 - x0) * PX:.1f}" height="{(y1 - y0) * PX:.1f}" '
                 f'fill="none" stroke="#fff" stroke-width="1.2"/>')
        o.append(f'<text x="{X(x1) + 3:.1f}" y="{Y(y1) + 10:.1f}" font-size="11" font-weight="bold" fill="#fff" {halo}>{escape(ref)}</text>')
        o.append(f'<text x="{X(x1) + 3:.1f}" y="{Y(y1) + 22:.1f}" font-size="10" fill="#fff" {halo}>{w:.2g} W, Tj +{j:.1f}</text>')
    hx, hy = hot
    o.append(f'<path d="M{X(hx) - 6:.1f},{Y(hy):.1f} h12 M{X(hx):.1f},{Y(hy) - 6:.1f} v12" stroke="#0ff" stroke-width="2"/>')
    if not any(b0 <= hx <= b2 and b1 <= hy <= b3 for (b0, b1, b2, b3), _ in (boxes[r[0]] for r in rows)):
        o.append(f'<text x="{X(hx) + 7:.1f}" y="{Y(hy) + 16:.1f}" font-size="11" fill="#0ff" {halo}>+{hi:.1f} K</text>')
    # the scale
    sx0, sy0, sh = m + bw + 24, top, bh
    for k in range(64):
        o.append(f'<rect x="{sx0:.1f}" y="{sy0 + sh * (1 - (k + 1) / 64):.1f}" width="18" height="{sh / 64 + 0.5:.2f}" fill="{colour((k + 0.5) / 64)}"/>')
    o.append(f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="18" height="{sh:.1f}" fill="none" stroke="#333" stroke-width="0.8"/>')
    for v in _ticks(lo, hi):
        yy = sy0 + sh * (1 - (v - lo) / span)
        o.append(f'<line x1="{sx0 + 18:.1f}" y1="{yy:.1f}" x2="{sx0 + 23:.1f}" y2="{yy:.1f}" stroke="#333"/>')
        o.append(f'<text x="{sx0 + 26:.1f}" y="{yy + 4:.1f}" font-size="11">+{v:g} K</text>')
    o.append(f'<text x="{sx0:.1f}" y="{sy0 + sh + 14:.1f}" font-size="10" fill="#555">rise, K</text>')
    o.append("</svg>")
    return "\n".join(o)
