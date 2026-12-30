# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Board outline from a STEP file, through gmsh's OpenCascade.

The board is one body in the assembly, chosen by name. Its top is the
largest planar face whose normal points +Z; the face's outer loop is
the outline, inner loops are cutouts, and an inner loop that is one
full circle is a hole. Coordinates come out exactly as they are in the
STEP (mm, the CAD origin kept) so that a later step can match other
bodies in the same file to placed components.

Edges: a Line is two points, a Circle arc is start / mid / end,
anything else is sampled to a chord tolerance and reported as sampled.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

Pt = tuple[float, float]


@dataclass
class Edge:
    kind: str                 # line | arc | sampled
    pts: list[Pt]             # line: [a, b]; arc: [a, m, b]; sampled: [a, ..., b]
    src: str = ""             # the curve type gmsh reported, for sampled edges


@dataclass
class Loop:
    edges: list[Edge]

    def points(self) -> list[Pt]:
        out: list[Pt] = []
        for e in self.edges:
            out += e.pts[:-1]
        return out

    def bbox(self):
        xs = [x for e in self.edges for x, _ in e.pts]; ys = [y for e in self.edges for _, y in e.pts]
        return min(xs), min(ys), max(xs), max(ys)

    def circle(self) -> tuple[Pt, float] | None:
        """(centre, diameter) when the loop is one circle: every edge an
        arc and every point the same distance from their common centre."""
        arcs = [e for e in self.edges if e.kind == "arc"]
        if len(arcs) != len(self.edges) or not arcs:
            return None
        c = _circle_centre(*arcs[0].pts)
        if c is None:
            return None
        r = math.dist(c, arcs[0].pts[0])
        for e in arcs:
            for p in e.pts:
                if abs(math.dist(c, p) - r) > 1e-4:
                    return None
        return c, 2 * r


@dataclass
class Body:
    tag: int
    name: str            # the solid's own name (Fusion body name) when the tree lines up, else gmsh's label leaf
    thickness: float
    area: float
    bbox: tuple[float, float, float, float, float, float]
    path: str = ""       # Assembly/Occurrence:1/Body


@dataclass
class Frame:
    """The board plane as a 2D frame in the STEP's space. Origin is the
    STEP origin projected onto the top face; X is the STEP X axis
    projected into the plane; Y is normal x X. A board lying flat is
    the identity, so its coordinates stay exactly the STEP's."""
    origin: tuple[float, float, float]
    ex: tuple[float, float, float]
    ey: tuple[float, float, float]
    n: tuple[float, float, float]
    tilt_deg: float
    notes: list[str] = field(default_factory=list)

    @staticmethod
    def fit(n, centre) -> "Frame":
        nx, ny, nz = n
        tilt = math.degrees(math.acos(max(-1.0, min(1.0, nz))))
        if tilt < 0.05:
            return Frame((0.0, 0.0, centre[2]), (1, 0, 0), (0, 1, 0), (0, 0, 1), 0.0)
        ex = (1 - nx * nx, -nx * ny, -nx * nz)                 # X with its normal component removed
        l = math.sqrt(sum(v * v for v in ex)); ex = tuple(v / l for v in ex)
        ey = (ny * ex[2] - nz * ex[1], nz * ex[0] - nx * ex[2], nx * ex[1] - ny * ex[0])
        d = sum(c * v for c, v in zip(centre, n))              # plane: p . n = d
        origin = tuple(d * v for v in n)                       # STEP origin projected onto the plane
        return Frame(origin, ex, ey, tuple(n), tilt,
                     [f"board plane is tilted {tilt:.2f} deg from XY (normal {nx:.3f}, {ny:.3f}, {nz:.3f}); "
                      f"outline is in the board plane, origin = STEP origin projected onto it, X = STEP X projected"])

    def to2d(self, p) -> Pt:
        d = (p[0] - self.origin[0], p[1] - self.origin[1], p[2] - self.origin[2])
        return (round(sum(a * b for a, b in zip(d, self.ex)), 6), round(sum(a * b for a, b in zip(d, self.ey)), 6))

    def to3d(self, x: float, y: float, z: float = 0.0):
        return tuple(self.origin[i] + x * self.ex[i] + y * self.ey[i] + z * self.n[i] for i in range(3))


@dataclass
class Outline:
    body: Body
    frame: Frame
    outer: Loop
    cutouts: list[Loop] = field(default_factory=list)
    holes: list[tuple[Pt, float]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _circle_centre(a: Pt, m: Pt, b: Pt) -> Pt | None:
    ax, ay = a; mx, my = m; bx, by = b
    d = 2 * (ax * (my - by) + mx * (by - ay) + bx * (ay - my))
    if abs(d) < 1e-12:
        return None
    ux = ((ax * ax + ay * ay) * (my - by) + (mx * mx + my * my) * (by - ay) + (bx * bx + by * by) * (ay - my)) / d
    uy = ((ax * ax + ay * ay) * (bx - mx) + (mx * mx + my * my) * (ax - bx) + (bx * bx + by * by) * (mx - ax)) / d
    return ux, uy


def _leaf(label: str) -> str:
    """gmsh reports a STEP label as a path, Shapes/<assembly>/<n>/<body>;
    the body name is the last part."""
    return label.rsplit("/", 1)[-1] if label else ""


def _open():
    try:
        import gmsh
    except ImportError:          # never a traceback: one line, what and where
        raise SystemExit("pcb outline: reading a STEP file wants gmsh, which is not in this Python "
                         f"({sys.executable}); `pip install gmsh` into it (GPL-2.0-or-later, so it is "
                         "installed, never shipped). The other forms of pcb outline (--rect, --fit, "
                         "--grow, --ears, --holes, --notch, --slot, --snap, --chamfer) want none.") from None
    if not gmsh.isInitialized():
        gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("Geometry.OCCImportLabels", 1)
    gmsh.model.add("pcb")
    return gmsh


def _bodies(gmsh, path: Path, notes: list[str]) -> list[Body]:
    """Every solid with its name, Z extent, footprint, and bounding box.
    Names come from the file's assembly tree (steptree) when it lists
    exactly as many solids as gmsh loaded volumes; otherwise from
    gmsh's labels, and a note says so."""
    from . import steptree
    vols = gmsh.model.getEntities(3)
    tree = steptree.solids(path)
    if len(tree) != len(vols):
        notes.append(f"assembly tree lists {len(tree)} solids, gmsh loaded {len(vols)}: names are gmsh's labels, not body names")
        tree = None
    out = []
    for i, (dim, tag) in enumerate(vols):
        x0, y0, z0, x1, y1, z1 = gmsh.model.getBoundingBox(dim, tag)
        label = _leaf(gmsh.model.getEntityName(dim, tag))
        name, p = (tree[i].name, tree[i].path) if tree else (label, gmsh.model.getEntityName(dim, tag))
        out.append(Body(tag, name, z1 - z0, (x1 - x0) * (y1 - y0), (x0, y0, z0, x1, y1, z1), p))
    return out


def bodies(path: Path) -> tuple[list[Body], list[str]]:
    gmsh = _open()
    try:
        gmsh.model.occ.importShapes(str(path))
        gmsh.model.occ.synchronize()
        notes: list[str] = []
        return _bodies(gmsh, path, notes), notes
    finally:
        gmsh.finalize()


def pick(bs: list[Body], name: str | None) -> Body:
    """The body named (body name, occurrence name, path, or volume tag);
    else the only body in the file; else the one body whose name
    contains pcb or board; else refuse with the list."""
    if name:
        for b in bs:
            if name in (b.name, b.path, str(b.tag)) or b.path.endswith("/" + name):
                return b
        raise SystemExit(f"no body {name!r}; bodies: " + ", ".join(f"{b.path or b.name or '?'}(#{b.tag})" for b in bs))
    if len(bs) == 1:
        return bs[0]
    hits = [b for b in bs if "pcb" in b.name.lower() or "board" in b.name.lower()]
    if len(hits) == 1:
        return hits[0]
    raise SystemExit(("no body named like pcb/board" if not hits else f"{len(hits)} bodies named like pcb/board")
                     + "; say which with --body: " + ", ".join(f"{b.name or '?'}(#{b.tag}) {b.thickness:.2f} mm thick" for b in bs))


def outline(path: Path, body_name: str | None, tol: float = 0.05) -> Outline:
    gmsh = _open()
    try:
        gmsh.model.occ.importShapes(str(path))
        gmsh.model.occ.synchronize()
        notes: list[str] = []
        bs = _bodies(gmsh, path, notes)
        return outline_of(gmsh, pick(bs, body_name), notes, tol)
    finally:
        gmsh.finalize()


def outline_of(gmsh, body: Body, notes: list[str], tol: float = 0.05) -> Outline:
    """The outline of one body of the model gmsh has open."""
    # top face: the largest planar face with any upward component
    best = None
    for _, f in gmsh.model.getBoundary([(3, body.tag)], combined=False, oriented=False, recursive=False):
        if gmsh.model.getType(2, f) != "Plane":
            continue
        lo, hi = gmsh.model.getParametrizationBounds(2, f)
        n = gmsh.model.getNormal(f, [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2])
        if n[2] <= 0:
            continue
        a = gmsh.model.occ.getMass(2, f)
        if best is None or a > best[0]:
            best = (a, f, tuple(n))
    if best is None:
        raise SystemExit(f"{body.name or body.tag}: no planar face facing up")
    face, n = best[1], best[2]
    centre = tuple(gmsh.model.occ.getCenterOfMass(2, face))
    frame = Frame.fit(n, centre)
    notes += frame.notes
    # curves of the face, chained into loops by shared endpoints
    edges: dict[int, Edge] = {}
    ends: dict[int, tuple[Pt, Pt]] = {}
    for _, c in gmsh.model.getBoundary([(2, face)], combined=False, oriented=False, recursive=False):
        c = abs(c)
        t0, t1 = (v[0] for v in gmsh.model.getParametrizationBounds(1, c))
        kind = gmsh.model.getType(1, c)
        P = lambda t: frame.to2d(gmsh.model.getValue(1, c, [t]))
        a, b = P(t0), P(t1)
        if kind == "Line":
            e = Edge("line", [a, b])
        elif kind == "Circle" and math.dist(a, b) <= 1e-4:
            # a full circle is one edge that ends where it starts:
            # two half arcs, so every arc has three distinct points
            q = lambda f_: P(t0 + (t1 - t0) * f_)
            edges[c] = Edge("arc", [a, q(0.25), q(0.5)]); ends[c] = (a, q(0.5))
            edges[-c] = Edge("arc", [q(0.5), q(0.75), a]); ends[-c] = (q(0.5), a)
            continue
        elif kind == "Circle":
            e = Edge("arc", [a, P((t0 + t1) / 2), b])
        else:
            nseg = 8
            while True:
                pts = [P(t0 + (t1 - t0) * i / nseg) for i in range(nseg + 1)]
                # chord error against the midpoint of each sub-span
                err = max(math.dist(P(t0 + (t1 - t0) * (i + 0.5) / nseg), ((pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2)) for i in range(nseg))
                if err <= tol or nseg >= 512:
                    break
                nseg *= 2
            e = Edge("sampled", pts, kind)
            notes.append(f"edge #{c} is a {kind}: sampled to {nseg} chords at {tol} mm")
        edges[c] = e
        ends[c] = (a, b)
    loops = _chain(edges, ends)
    loops.sort(key=lambda l: -(l.bbox()[2] - l.bbox()[0]) * (l.bbox()[3] - l.bbox()[1]))
    outer, inner = loops[0], loops[1:]
    holes, cutouts = [], []
    for l in inner:
        c = l.circle()
        (holes if c else cutouts).append(c or l)
    return Outline(body, frame, outer, cutouts, holes, notes)


def _chain(edges: dict[int, Edge], ends: dict[int, tuple[Pt, Pt]]) -> list[Loop]:
    """Join edges end to end into closed loops, reversing an edge when
    its far end is the one that matches."""
    left = dict(edges)
    loops: list[Loop] = []
    while left:
        c, e = left.popitem()
        loop = [e]
        head, tail = ends[c]
        cur = tail
        while math.dist(cur, head) > 1e-4:
            for k, (a, b) in list(ends.items()):
                if k not in left:
                    continue
                if math.dist(a, cur) <= 1e-4:
                    nxt = left.pop(k); cur = b
                elif math.dist(b, cur) <= 1e-4:
                    nxt = left.pop(k); nxt = Edge(nxt.kind, list(reversed(nxt.pts)), nxt.src); cur = a
                else:
                    continue
                loop.append(nxt)
                break
            else:
                raise SystemExit(f"open loop: no edge continues from {cur}")
        loops.append(Loop(loop))
    return loops
