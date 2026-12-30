# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A via where the designer says, and a lattice of them: `pcb via BOARD NET --at X,Y ...` and `--stitch MM`.

Every other via verb starts from a pad, so a second via on a heavy current's way down, or one in a patch of
pour the tracks walled off, went in by a scratch script (dock-h503, 12/14: 22 of them). Here a spot is held
to what KiCad will hold it to: the larger class clearance to every other net on every layer, hole to hole,
the edge, the rule areas, and off the net's own surface pads, whose paste a hole would drink. --at is all or
nothing, a refused spot named with what is in its way and the nearest that fits; --stitch passes over what
does not fit. Neither is a step of the route: a via beside every plane pad is astar's."""
import math

from . import board as B, near as N, units as U

OWN_PAD = 0.15     # mm off a surface pad of the via's own net, as pcb via and pcb ground keep it


class Judge:
    def __init__(self, b: B.Board, net: str, via: float, drill: float, clearance: float, classes: dict[str, float],
                 edge: float = 0.0, hole_gap: float = 0.25, islands=(), mouth: float | None = None):
        """`mouth`: a track width, for a via laid before the route (the near pass's link through the board):
        a spot in the mouth of another net's fine-pitch pin (egress.in_mouth) is refused too, as pcb via
        passes it. --at and --stitch give none: the designer's spot is held to KiCad's rules alone."""
        self.net, self.via, self.drill, self.hole_gap = net, via, drill, hole_gap
        self.clearance, self.classes, self.mouth = clearance, classes, mouth
        self.mouths = []
        if mouth is not None:
            from . import egress
            self.mouths = egress.mouths(b)
        own = classes.get(net, 0.0)
        self.items = [(it, max(clearance, own, classes.get(it.net, 0.0), edge if it.kind == "edge" else 0.0)) for it in N.items(b)]
        self.holes = [(x, y, d) for x, y, d in (b.via_holes or [])]
        self.holes += [(p.x, p.y, max(p.style.hole, p.style.hole_h)) for c in b.components for p in c.pads if p.style.hole]
        # a paste window is no copper and no pad
        bare = {f"{c.ref}.{p.number}" for c in b.components for p in c.pads if not p.copper}
        self.items = [(it, g) for it, g in self.items if not (it.kind == "pad" and it.name in bare)]
        self.islands = [(poly, [min(q[0] for q in poly), min(q[1] for q in poly), max(q[0] for q in poly), max(q[1] for q in poly)], lay)
                        for n, lay, poly in islands if n == net]

    def beside(self, pads, reach: float) -> "Judge":
        """This judge for spots no farther than `reach` from the copper of `pads`, reading only what a via
        there could come within its clearance of (a through link's spots, tried one by one)."""
        far = max(math.hypot(p.style.width, p.style.height or p.style.width) / 2 for p in pads) + reach + self.via / 2 \
            + max((need for _it, need in self.items), default=0.0)
        x0, y0 = min(p.x for p in pads) - far, min(p.y for p in pads) - far
        x1, y1 = max(p.x for p in pads) + far, max(p.y for p in pads) + far
        box = N._poly_item("box", "", "", (0, 1), [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        j = type(self).__new__(type(self))
        j.__dict__.update(self.__dict__)
        j.items = [(it, need) for it, need in self.items if it.kind in ("keepout", "edge") or N.gap(box, it) == 0.0]
        return j

    def why(self, x: float, y: float) -> str | None:
        """What stops a via here, or None."""
        v = N.Item("via", "new via", self.net, (0, 1), [((x, y), (x, y))], self.via / 2)
        worst = None
        for it, need in self.items:
            mine = it.net == self.net and it.kind in ("pad", "track", "via")
            if mine:
                if it.kind != "pad" or len(it.layers) > 1:      # its own track or via; a through pad's hole is judged below
                    continue
                need = OWN_PAD
            elif not N.blocks(it, "vias"):
                continue
            g = N.gap(v, it)
            if it.kind == "keepout":
                if g == 0.0:
                    return f"keepout {it.name}"
            elif g < need - 1e-4 and (worst is None or g - need < worst[0]):
                worst = (g - need, f"{it.kind} {it.name} at {U.mil(g)}, {U.mil(need)} wanted")
        if worst:
            return worst[1]
        for hx, hy, d in self.holes:
            g = math.hypot(hx - x, hy - y) - d / 2 - self.drill / 2
            if g < self.hole_gap - 1e-4:
                return f"the hole at {hx:.2f},{hy:.2f}, {max(g, 0):.2f} mm wall, {self.hole_gap:g} wanted"
        if self.mouths:
            from . import egress
            pin = egress.in_mouth(self.mouths, self.net, x, y, self.via / 2, self.clearance, self.mouth, self.classes)
            if pin:
                return f"the mouth of {pin}'s way out, a fine-pitch pin"
        return None

    def lands(self, x: float, y: float) -> str | None:
        """What is missing under a via here, or None: it joins the net's own copper (track, via, a pour's fill)
        on two layers. On one it carries nothing (dock-h503's third VBAT via, 12/15, past the end of the
        bottom run)."""
        from .route import inside
        v = N.Item("via", "", self.net, (0, 1), [((x, y), (x, y))], self.via / 2)
        on = {lay for it, _ in self.items if it.net == self.net and it.kind in ("track", "via") and N.gap(v, it) == 0.0 for lay in it.layers}
        on |= {lay for poly, bx, lay in self.islands if bx[0] <= x <= bx[2] and bx[1] <= y <= bx[3] and inside(x, y, poly)}
        if len(on) > 1:
            return None
        return f"{self.net} copper on one layer only, a via there joins nothing" if on else f"on no copper of {self.net}"

    def add(self, x: float, y: float) -> None:
        self.holes.append((x, y, self.drill))

    def nearest(self, x: float, y: float, reach: float = 2.0, step: float = 0.05) -> tuple[float, float] | None:
        n = int(reach / step)
        ring = sorted((math.hypot(i, j), i, j) for i in range(-n, n + 1) for j in range(-n, n + 1) if math.hypot(i, j) <= n)
        for _d, i, j in ring:
            q = (round(x + i * step, 3), round(y + j * step, 3))
            if self.why(*q) is None and self.lands(*q) is None:
                return q
        return None


def at(j: Judge, points: list[tuple[float, float]]) -> tuple[list[tuple[float, float]], list[str]]:
    """(the spots, what refuses the line): every spot fits or none is laid."""
    laid, bad = [], []
    for x, y in points:
        why = j.why(x, y) or j.lands(x, y)
        if why is None:
            laid.append((x, y))
            j.add(x, y)
            continue
        q = j.nearest(x, y)
        bad.append(f"{x:g},{y:g}: {why}" + (f"; {q[0]:g},{q[1]:g} fits" if q else "; nothing fits within 2 mm"))
    return laid, bad


def stitch(j: Judge, outline: list[tuple[float, float]], pitch: float) -> list[tuple[float, float]]:
    """A lattice `pitch` apart over the board: a spot that does not fit, or that a hole of the net already
    stands half a pitch from, is passed over."""
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    mine = [it.segs[0][0] for it, _ in j.items if it.net == j.net and it.kind == "via"]
    out = []
    nx, ny = int((max(xs) - min(xs)) / pitch), int((max(ys) - min(ys)) / pitch)
    x0, y0 = (min(xs) + max(xs) - nx * pitch) / 2, (min(ys) + max(ys) - ny * pitch) / 2
    from .route import inside
    for r in range(ny + 1):
        for c in range(nx + 1):
            x, y = round(x0 + c * pitch, 3), round(y0 + r * pitch, 3)
            if not inside(x, y, outline) or any(math.hypot(x - a, y - b) < pitch / 2 for a, b in mine + out):
                continue
            if j.why(x, y) is None and j.lands(x, y) is None:
                out.append((x, y))
                j.add(x, y)
    return out
