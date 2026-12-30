# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A board's envelope as one solid to 3D print: the board, and on it each
part as a plain block, as tall as the part.

The board comes from a STEP assembly: KiCad's own export of a .kicad_pcb
(every part its 3D model), or any STEP with a board body in it. The board
keeps its own edge and holes. Each other part is every solid under one
top-level name in the assembly (KiCad puts the reference there) and becomes
at most two blocks:

    above   what stands over the board's top face, seen straight down, from
            that face up to the part's highest point
    below   what hangs under the bottom face (a through-hole part's pins),
            from that face down to its lowest point

Seen straight down, each solid of a part is wrapped tight (its convex
hull, from points along its edges: no surface is meshed) and the wraps are
joined. A notch in the joined shape narrower than `gap` is filled, and
pieces nearer than `gap` to each other become one block, so a row of pins
is a bar and a connector with its legs one block. There is no cavity, no
undercut and nothing inside. A hole in the board that a part reaches into
is filled; every other hole stays open, a round one as a true cylinder.

A curved edge is 24 points, so a round part's block is inside the true
circle by under 1 % of its radius. The STEP is read, and the solid built,
fused and written, by OpenCascade (gmsh's); the shapes are joined in the
plane by shapely.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

EPS = 0.05          # mm either side of a board face that counts as on it: a model seated 0.02 into the board is not in it
CURVE = 24          # points along an edge that is not a straight line


@dataclass
class Part:
    name: str
    above: list = field(default_factory=list)     # shapely polygons, one per block
    below: list = field(default_factory=list)
    sunk: list = field(default_factory=list)      # what is under the top face, seen from above: for the holes
    top: float = 0.0                              # mm over the board's top face
    depth: float = 0.0                            # mm under its bottom face


@dataclass
class Shadows:
    slab: object                 # the board's edge seen from above
    holes: list                  # its open holes: (x, y, r) for a round one, a polygon otherwise
    bot: float
    top: float
    parts: dict[str, Part]
    open_holes: list[float]      # diameters, 0.0 for one that is not round
    filled: int
    notes: list[str]


@dataclass
class Result:
    out: Path
    size: tuple[float, float, float]              # board x, y, thickness
    parts: list[Part]
    open_holes: list[float]
    filled: int
    pieces: int
    volume: float
    bbox: tuple
    notes: list[str]

    def lines(self) -> list[str]:
        up = [p for p in self.parts if p.above]
        dn = [p for p in self.parts if p.below]
        out = [f"{self.out}",
               f"  board {self.size[0]:.2f} x {self.size[1]:.2f} mm, {self.size[2]:.2f} thick; {len(self.parts)} parts"]
        if up:
            t = max(up, key=lambda p: p.top)
            out.append(f"  above the board: {len(up)} parts, the tallest {t.name} at {t.top:.2f} mm")
        if dn:
            d = max(dn, key=lambda p: p.depth)
            out.append(f"  below the board: {len(dn)} parts ({' '.join(sorted(p.name for p in dn))}), the deepest {d.name} at {d.depth:.2f} mm")
        else:
            out.append("  below the board: nothing; it lies flat on its bottom face")
        if self.open_holes or self.filled:
            sizes: dict[str, int] = {}
            for dia in self.open_holes:
                k = f"{dia:.2f} mm" if dia else "not round"
                sizes[k] = sizes.get(k, 0) + 1
            said = ", ".join(f"{n} x {k}" for k, n in sorted(sizes.items()))
            out.append(f"  holes: {len(self.open_holes)} open" + (f" ({said})" if said else "")
                       + f", {self.filled} filled where a part reaches into the board")
        x0, y0, z0, x1, y1, z1 = self.bbox
        out.append(f"  {'one solid' if self.pieces == 1 else str(self.pieces) + ' solids'}, {self.volume:.0f} mm3, "
                   f"{x1 - x0:.2f} x {y1 - y0:.2f} x {z1 - z0:.2f} mm overall")
        out += ["  " + n for n in self.notes]
        return out


def _need():
    try:
        import gmsh
        import numpy
        import shapely
    except ImportError as e:      # one line, what and where
        raise SystemExit(f"pcb envelope wants gmsh, shapely and numpy, and {e.name} is not in this Python "
                         f"({sys.executable}); pip install gmsh shapely numpy into it (gmsh is GPL-2.0-or-later: "
                         "installed, never shipped)") from None
    return gmsh, numpy, shapely


def _quiet(fn):
    """fn run with the process's own stdout closed to it: what a C library prints there is not this tool's report."""
    import os
    sys.stdout.flush()
    keep = os.dup(1)
    null = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null, 1)
        return fn()
    finally:
        os.dup2(keep, 1); os.close(keep); os.close(null)


def _side(np, lines, z0: float, keep_above: bool):
    """The points of the polylines (each an (n, 3) array) on one side of the
    plane z = z0, with the points where they cross it, as (x, y) rows."""
    out = []
    for p in lines:
        z = p[:, 2] if keep_above else -p[:, 2]
        lim = z0 if keep_above else -z0
        ins = z >= lim
        if ins.all():
            out.append(p[:, :2]); continue
        if ins.any():
            out.append(p[ins][:, :2])
        cross = np.nonzero(ins[:-1] != ins[1:])[0]
        if len(cross):
            a, b = p[cross], p[cross + 1]
            za, zb = z[cross], z[cross + 1]
            f = ((lim - za) / (zb - za))[:, None]
            out.append((a + f * (b - a))[:, :2])
    return np.concatenate(out) if out else np.zeros((0, 2))


def _wrap(shapely, pts):
    """The points wrapped tight: their convex hull, when it has any area."""
    if len(pts) < 3:
        return None
    h = shapely.MultiPoint(pts).convex_hull
    return h if h.geom_type == "Polygon" and h.area > 1e-6 else None


def _blocks(shapely, wraps: list, gap: float) -> list:
    """A part's wraps as blocks, one polygon each. The wraps are joined; a
    notch narrower than `gap` is filled (a disc `gap` across rolled round
    the outside: outer corners stay sharp, an inner corner fills to that
    radius); pieces nearer than `gap` to each other become one block,
    their hull; holes are filled."""
    wraps = [w for w in wraps if w is not None]
    if not wraps:
        return []
    geom = shapely.union_all(wraps)
    if gap > 0:
        geom = geom.buffer(gap / 2, quad_segs=12).buffer(-gap / 2, quad_segs=12)
    isles = [shapely.Polygon(g.exterior) for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and g.area > 0.01]
    groups: list[list] = []
    for g in isles:
        near = [grp for grp in groups if any(g.distance(o) < gap for o in grp)]
        for grp in near:
            groups.remove(grp)
        groups.append([g] + [o for grp in near for o in grp])
    out = []
    for grp in groups:
        g = (grp[0] if len(grp) == 1 else shapely.union_all(grp).convex_hull).simplify(0.01)
        if g.is_valid and not g.is_empty:
            out.append(g)
    return out


def _ring(loop) -> list[tuple[float, float]]:
    """A step.Loop as corners: a line its start, an arc its circle in chords
    no more than 0.005 mm inside it, a sampled edge its samples."""
    from .step import _circle_centre
    pts: list[tuple[float, float]] = []
    for e in loop.edges:
        if e.kind == "arc":
            a, m, b = e.pts
            c = _circle_centre(a, m, b)
            if c is not None:
                r = math.dist(c, a)
                a0, a1, a2 = (math.atan2(q[1] - c[1], q[0] - c[0]) for q in (a, m, b))
                ccw = ((a1 - a0) % (2 * math.pi)) < ((a2 - a0) % (2 * math.pi))
                sweep = (a2 - a0) % (2 * math.pi) if ccw else -((a0 - a2) % (2 * math.pi))
                n = max(2, math.ceil(abs(sweep) / (2 * math.acos(max(0.0, 1 - 0.005 / r)))))
                pts += [(c[0] + r * math.cos(a0 + sweep * i / n), c[1] + r * math.sin(a0 + sweep * i / n)) for i in range(n)]
                continue
        pts += e.pts[:-1]
    return pts


def shadows(step_path: Path, body: str | None = None, gap: float = 2.54, flat: bool = False,
            thickness: float | None = None) -> Shadows:
    """The STEP read: the board's own shape and every part's blocks.
    `thickness` is the finished board's when it is known (the board file's):
    KiCad's STEP board body is the laminate alone, copper and mask left off
    its top, and the parts stand on the finished face."""
    gmsh, np, shapely = _need()
    from . import step as S, steptree
    notes: list[str] = []
    g = S._open()
    try:
        g.option.setNumber("Geometry.OCCImportLabels", 0)        # names come from the file's own tree
        g.model.occ.importShapes(str(step_path))
        g.model.occ.synchronize()
        vols = g.model.getEntities(3)
        tree = steptree.solids(step_path)
        if len(tree) != len(vols):
            raise SystemExit(f"pcb envelope: {step_path.name} lists {len(tree)} solids in its assembly tree and holds {len(vols)}: "
                             "which solids make one part cannot be read from it")
        bodies = []
        for i, (_, tag) in enumerate(vols):
            x0, y0, z0, x1, y1, z1 = g.model.occ.getBoundingBox(3, tag)
            bodies.append(S.Body(tag, tree[i].name, z1 - z0, (x1 - x0) * (y1 - y0), (x0, y0, z0, x1, y1, z1), tree[i].path))
        board = S.pick(bodies, body)
        ol = S.outline_of(g, board, notes, tol=0.005)
        if ol.frame.tilt_deg > 0.05:
            raise SystemExit(f"pcb envelope: the board body {board.name!r} is tilted {ol.frame.tilt_deg:.2f} deg from flat in this STEP; "
                             "an envelope is built on a board lying in XY")
        bot, top = round(board.bbox[2], 4), round(board.bbox[5], 4)       # OpenCascade pads a box by 1e-7
        if thickness and abs(thickness - (top - bot)) > 1e-4:
            notes.append(f"the board is {thickness:.2f} mm thick by its file; the STEP's board body is {top - bot:.2f}")
            top = round(bot + thickness, 4)

        def edges(tag: int) -> list:
            """Every edge of a solid as a polyline: a line its two ends, any other curve CURVE points."""
            faces = g.model.getBoundary([(3, tag)], combined=False, oriented=False, recursive=False)
            out = []
            for c in {abs(c) for _, c in g.model.getBoundary(faces, combined=False, oriented=False, recursive=False)}:
                (t0,), (t1,) = g.model.getParametrizationBounds(1, c)
                n = 2 if g.model.getType(1, c) == "Line" else CURVE
                out.append(np.asarray(g.model.getValue(1, c, [t0 + (t1 - t0) * i / (n - 1) for i in range(n)])).reshape(-1, 3))
            return out

        parts: dict[str, Part] = {}
        wraps: dict[str, tuple[list, list, list]] = {}
        for b, node in zip(bodies, tree):
            if b.tag == board.tag:
                continue
            name = node.top or node.name or f"#{b.tag}"
            p = parts.setdefault(name, Part(name))
            up, dn, sunk = wraps.setdefault(name, ([], [], []))
            z0, z1 = b.bbox[2], b.bbox[5]
            lines = edges(b.tag) if (z1 > top + EPS or z0 < top - EPS) else []
            if z1 > top + EPS:
                up.append(_wrap(shapely, _side(np, lines, top + EPS, True)))
                p.top = max(p.top, z1 - top)
            if z0 < top - EPS:
                sunk.append(_wrap(shapely, _side(np, lines, top - EPS, False)))
            if z0 < bot - EPS and not flat:
                dn.append(_wrap(shapely, _side(np, lines, bot - EPS, False)))
                p.depth = max(p.depth, bot - z0)
        for name, (up, dn, sunk) in wraps.items():
            p = parts[name]
            p.above, p.below = _blocks(shapely, up, gap), _blocks(shapely, dn, gap)
            p.sunk = [w for w in sunk if w is not None]
            p.top, p.depth = (p.top if p.above else 0.0), (p.depth if p.below else 0.0)
        # the board's holes: one a part reaches into is filled, the rest stay
        holes, open_holes, filled = [], [], 0
        reach = [w for p in parts.values() for w in p.sunk]
        for (cx, cy), dia in ol.holes:
            if any(w.intersects(shapely.Point(cx, cy).buffer(dia / 2)) for w in reach):
                filled += 1
            else:
                holes.append((cx, cy, dia / 2)); open_holes.append(round(dia, 2))
        for loop in ol.cutouts:
            cut = shapely.Polygon(_ring(loop))
            if any(w.intersects(cut) for w in reach):
                filled += 1
            else:
                holes.append(cut); open_holes.append(0.0)
        slab = shapely.Polygon(_ring(ol.outer))
    finally:
        g.finalize()
    return Shadows(slab, holes, bot, top, parts, open_holes, filled, notes)


def _prism(occ, poly, z0: float, z1: float) -> int:
    """poly's outside from z0 to z1 as a volume."""
    pts = list(poly.exterior.coords)[:-1]
    tags = [occ.addPoint(x, y, z0) for x, y in pts]
    loop = occ.addCurveLoop([occ.addLine(tags[i], tags[(i + 1) % len(tags)]) for i in range(len(tags))])
    return [t for d, t in occ.extrude([(2, occ.addPlaneSurface([loop]))], 0, 0, z1 - z0) if d == 3][0]


def solid(sh: Shadows, out: Path) -> Result:
    """The blocks on the board, fused to one solid and written as STEP."""
    _need()
    from . import step as S
    slab, bot, top, parts, notes = sh.slab, sh.bot, sh.top, sh.parts, list(sh.notes)
    g = S._open()
    try:
        occ = g.model.occ
        base = _prism(occ, slab, bot, top)
        drills = [occ.addCylinder(h[0], h[1], bot - 1, 0, 0, top - bot + 2, h[2]) if isinstance(h, tuple)   # a round hole is a true cylinder
                  else _prism(occ, h, bot - 1, top + 1) for h in sh.holes]
        if drills:
            occ.synchronize()
            base = [t for d, t in occ.cut([(3, base)], [(3, t) for t in drills])[0] if d == 3][0]
        tools = []
        for p in parts.values():
            tools += [_prism(occ, poly, top, top + p.top) for poly in p.above if p.top > 0]
            tools += [_prism(occ, poly, bot - p.depth, bot) for poly in p.below if p.depth > 0]
        occ.synchronize()
        if tools:
            made, _ = occ.fuse([(3, base)], [(3, t) for t in tools])
            occ.synchronize()
        else:
            made = [(3, base)]
        solids = [t for d, t in made if d == 3]
        volume = sum(occ.getMass(3, t) for t in solids)
        boxes = [occ.getBoundingBox(3, t) for t in solids]
        bbox = tuple(min(b[i] for b in boxes) for i in range(3)) + tuple(max(b[i] for b in boxes) for i in range(3, 6))
        if len(solids) > 1:
            notes.append(f"{len(solids)} solids, not one: a part's block does not touch the board (a part off the board's edge)")
        out.parent.mkdir(parents=True, exist_ok=True)
        _quiet(lambda: g.write(str(out)))       # OpenCascade's STEP writer prints its transfer statistics on stdout
    finally:
        g.finalize()
    x0, y0, x1, y1 = slab.bounds
    return Result(out, (x1 - x0, y1 - y0, top - bot), sorted(parts.values(), key=lambda p: p.name),
                  sh.open_holes, sh.filled, len(solids), volume, bbox, notes)


def envelope(step_path: Path, out: Path, body: str | None = None, gap: float = 2.54, flat: bool = False,
             thickness: float | None = None) -> Result:
    return solid(shadows(step_path, body, gap, flat, thickness), out)


def board_step(board: Path, out: Path) -> Path:
    """KiCad's own STEP of a board, every part its 3D model, at out; the one
    already there is kept when it is newer than the board file."""
    import subprocess
    from . import kicad as K
    if out.exists() and out.stat().st_mtime >= board.stat().st_mtime:
        return out
    exe = K.cli(board)
    if not exe:
        raise SystemExit("pcb envelope: kicad-cli not found, and it exports the board with its 3D models: KICAD_CLI, or kicad-cli on PATH")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    r = subprocess.run([exe, "pcb", "export", "step", "--subst-models", "--force", "-o", str(out.resolve()), str(board.resolve())],
                       capture_output=True, text=True, timeout=900, env=K.kicad_env())
    if not out.exists():
        raise SystemExit(f"pcb envelope: kicad-cli pcb export step failed: {(r.stderr or r.stdout).strip()[-300:] or 'no output'}")
    return out


def board_facts(board: Path) -> tuple[float | None, list[str]]:
    """The finished thickness the board file states, and its footprints' references."""
    import re
    text = board.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"\(general\b.*?\(thickness\s+([\d.]+)\)", text, flags=re.S)
    refs = re.findall(r'\(property\s+"Reference"\s+"([^"]+)"', text)
    return (float(m.group(1)) if m else None), refs
