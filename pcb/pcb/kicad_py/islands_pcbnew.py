# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Run by kicad.kipy_run when kipy is absent: islands_pcbnew.py BOARD OUT.json [--renet]

islands.py on KiCad 10's own Python (pcbnew, SWIG) instead of the pinned 11
build's IPC API: the same copper islands by what touches, the same report.
The contact tests are islands.py's, copied below verbatim; only where the
geometry comes from differs. Pad shapes are pcbnew's TransformShapeToPolygon
per copper layer, the pours refilled by ZONE_FILLER. Written for the
cloud workspace, where there is no pinned build."""
import json
import math
import sys
from collections import defaultdict
from types import SimpleNamespace as NS

import pcbnew

board_path, out_path = sys.argv[1], sys.argv[2]
renet = "--renet" in sys.argv
b = pcbnew.LoadBoard(board_path)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())

n_cu = b.GetCopperLayerCount()
CU = [pcbnew.F_Cu] + [getattr(pcbnew, f"In{i}_Cu") for i in range(1, n_cu - 1)] + [pcbnew.B_Cu]
CELL = 1_000_000                            # nm: the spatial index's cell, 1 mm
MAXERR = b.GetDesignSettings().m_MaxError


def mm(v):
    return v / 1e6


class Grid:
    """Keys by bounding box, found by bounding box."""

    def __init__(self):
        self.cells = defaultdict(list)
        self.box = {}

    def add(self, key, box):
        self.box[key] = box
        for cx in range(box[0] // CELL, box[2] // CELL + 1):
            for cy in range(box[1] // CELL, box[3] // CELL + 1):
                self.cells[(cx, cy)].append(key)

    def near(self, box):
        seen = set()
        for cx in range(box[0] // CELL, box[2] // CELL + 1):
            for cy in range(box[1] // CELL, box[3] // CELL + 1):
                for key in self.cells.get((cx, cy), ()):
                    if key not in seen:
                        bx = self.box[key]
                        if bx[0] <= box[2] and box[0] <= bx[2] and bx[1] <= box[3] and box[1] <= bx[3]:
                            seen.add(key)
        return seen


def pts_of(ring):
    """A ring here is already a list of (x, y) in nm."""
    return ring


def chain_pts(sh):
    """A SHAPE_LINE_CHAIN's points (its arcs are already approximated in the point list)."""
    return [(sh.CPoint(i).x, sh.CPoint(i).y) for i in range(sh.PointCount())]


def bbox(pts, grow=0):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (int(min(xs)) - grow, int(min(ys)) - grow, int(max(xs)) + grow, int(max(ys)) + grow)


def seg_dist(p, a, c):
    dx, dy = c[0] - a[0], c[1] - a[1]
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def segs_cross(a, c, d, e):
    def orient(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return (v > 0) - (v < 0)
    o1, o2, o3, o4 = orient(a, c, d), orient(a, c, e), orient(d, e, a), orient(d, e, c)
    if o1 != o2 and o3 != o4:
        return True
    return seg_dist(d, a, c) == 0 or seg_dist(e, a, c) == 0 or seg_dist(a, d, e) == 0 or seg_dist(c, d, e) == 0


def inside(p, poly):
    """Ray cast: p within the closed polygon's edges."""
    c = False
    n = len(poly)
    x, y = p
    for i in range(n):
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            c = not c
    return c


def poly_dist(p, poly):
    """0 inside, else the distance to the nearest edge."""
    if inside(p, poly):
        return 0.0
    n = len(poly)
    return min(seg_dist(p, poly[i], poly[(i + 1) % n]) for i in range(n))


class Fill:
    """One zone's filled polygons on one layer, indexed edge by edge for the contact tests."""

    def __init__(self, polys):
        self.outlines = []                  # (outline pts, [hole pts])
        self._seg = []                      # every edge of every ring, outlines and holes
        self.edges = Grid()                 # edge index by bounding box
        self.rows = defaultdict(list)       # cell row -> edges crossing it, for the ray cast
        for pw in polys:
            o = pts_of(pw.outline)
            hs = [pts_of(h) for h in pw.holes]
            if len(o) < 3:
                continue
            self.outlines.append((o, hs))
            for ring in [o] + hs:
                n = len(ring)
                for i in range(n):
                    a, c = ring[i], ring[(i + 1) % n]
                    key = len(self._seg)
                    self._seg.append((a, c))
                    self.edges.add(key, bbox([a, c]))
                    for cy in range(min(a[1], c[1]) // CELL, max(a[1], c[1]) // CELL + 1):
                        self.rows[cy].append(key)

    def contains(self, p):
        """Inside an outline and outside its holes: every ring's crossings to the right, summed, odd."""
        x, y = p
        crossings = 0
        for key in self.rows.get(y // CELL, ()):
            (ax, ay), (bx, by) = self._seg[key]
            if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                crossings += 1
        return crossings % 2 == 1

    def collides(self, poly):
        """The polygon's copper meets the fill's: a vertex of one in the other, or edges crossing."""
        if any(self.contains(p) for p in poly):
            return True
        n = len(poly)
        for i in range(n):
            a, c = poly[i], poly[(i + 1) % n]
            for key in self.edges.near(bbox([a, c])):
                d, e = self._seg[key]
                if segs_cross(a, c, d, e):
                    return True
        return inside(self._seg[0][0], poly) if self._seg else False



# ---------------------------------------------------------------- the board's copper

pads = list(b.GetPads())


def pad_name(p):
    fp = p.GetParentFootprint()
    return (fp.GetReference() + "." if fp else "") + p.GetNumber()


pad_poly = {}                               # (pad index, layer) -> pts
for j, p in enumerate(pads):
    for l in CU:
        if not p.IsOnLayer(l):
            continue
        ps = pcbnew.SHAPE_POLY_SET()
        p.TransformShapeToPolygon(ps, l, 0, MAXERR, pcbnew.ERROR_INSIDE)
        if ps.OutlineCount():
            pad_poly[(j, l)] = chain_pts(ps.Outline(0))
    p.position = NS(x=p.GetPosition().x, y=p.GetPosition().y)


def via_layers(v):
    lo, hi = v.TopLayer(), v.BottomLayer()
    i0 = CU.index(lo) if lo in CU else 0
    i1 = CU.index(hi) if hi in CU else len(CU) - 1
    return CU[min(i0, i1):max(i0, i1) + 1]


def arc_chords(t):
    """An arc track as chords, a step of 2 degrees."""
    c, r = t.GetCenter(), t.GetRadius()
    a0 = math.radians(t.GetArcAngleStart().AsDegrees())
    sweep = math.radians(t.GetAngle().AsDegrees())
    n = max(2, int(abs(sweep) / math.radians(2)) + 1)
    return [(c.x + r * math.cos(a0 + sweep * i / n), c.y + r * math.sin(a0 + sweep * i / n)) for i in range(n + 1)]


items = []
for t in b.GetTracks():
    if t.Type() == pcbnew.PCB_VIA_T:
        p = (t.GetPosition().x, t.GetPosition().y)
        try:
            dia = t.GetWidth(pcbnew.F_Cu)
        except TypeError:
            dia = t.GetWidth()
        items.append({"kind": "via", "obj": t, "layers": via_layers(t), "ends": [p], "chain": None,
                      "reach": dia // 2, "net": t.GetNetname(), "box": bbox([p], dia // 2)})
    else:
        if t.Type() == pcbnew.PCB_ARC_T:
            chain = arc_chords(t)
            chain = [(t.GetStart().x, t.GetStart().y)] + chain[1:-1] + [(t.GetEnd().x, t.GetEnd().y)]
        else:
            chain = [(t.GetStart().x, t.GetStart().y), (t.GetEnd().x, t.GetEnd().y)]
        w = t.GetWidth()
        items.append({"kind": "track", "obj": t, "layers": [t.GetLayer()], "ends": [chain[0], chain[-1]], "chain": chain,
                      "reach": w // 2, "net": t.GetNetname(), "box": bbox(chain, w // 2)})

zones = []
for z in b.Zones():
    if z.GetIsRuleArea():
        continue
    filled = {}
    for l in z.GetLayerSet().CuStack():
        if l not in CU:
            continue
        try:
            fs = z.GetFilledPolysList(l)
        except Exception:
            continue
        polys = []
        for i in range(fs.OutlineCount()):
            polys.append(NS(outline=chain_pts(fs.Outline(i)), holes=[chain_pts(fs.Hole(i, h)) for h in range(fs.HoleCount(i))]))
        filled[l] = polys
    z.filled_polygons = filled
    zones.append(z)


def body_dist(it, p):
    """From p to the item's centreline (a via's centre)."""
    if it["chain"] is None:
        return math.dist(p, it["ends"][0])
    ch = it["chain"]
    return min(seg_dist(p, ch[i], ch[i + 1]) for i in range(len(ch) - 1))


def hit(it, p, acc):
    """pcbnew's HitTest(p, acc): p within the copper plus acc."""
    return body_dist(it, p) <= it["reach"] + acc


def pad_hit(j, l, p, acc):
    poly = pad_poly.get((j, l))
    return poly is not None and poly_dist(p, poly) <= acc


# ---------------------------------------------------------------- contact

parent = {}


def find(key):
    parent.setdefault(key, key)
    while parent[key] != key:
        parent[key] = parent[parent[key]]
        key = parent[key]
    return key


def union(a, c):
    ra, rb = find(a), find(c)
    if ra != rb:
        parent[rb] = ra


for i in range(len(items)):
    find(("t", i))
for j in range(len(pads)):
    find(("p", j))

by_layer = {l: Grid() for l in CU}
for i, it in enumerate(items):
    for l in it["layers"]:
        by_layer[l].add(i, it["box"])
pad_grid = {l: Grid() for l in CU}
for (j, l), poly in pad_poly.items():
    pad_grid[l].add(j, bbox(poly))

# track to track: an end (or a via) on another item's copper, a shared layer
for i, a in enumerate(items):
    for pt in a["ends"]:
        probe = bbox([pt], a["reach"])
        for l in a["layers"]:
            for j in by_layer[l].near(probe):
                if j != i and hit(items[j], pt, a["reach"]):
                    union(("t", i), ("t", j))
# track to pad: an end's copper in the pad's shape, or the track over the pad's centre, a shared layer.
# The end's copper, not its centreline point: a route ending 0.01 mm short of U1.2's edge
# overlaps it a full track wide, and KiCad joins them
for i, t in enumerate(items):
    for l in t["layers"]:
        cands = set()
        for pt in t["ends"]:
            cands |= pad_grid[l].near(bbox([pt], t["reach"]))
        cands |= pad_grid[l].near(t["box"])
        for j in cands:
            if any(pad_hit(j, l, pt, t["reach"]) for pt in t["ends"]) \
                    or (t["kind"] == "track" and hit(t, (pads[j].position.x, pads[j].position.y), 0)):
                union(("t", i), ("p", j))
# pours: a pad whose copper the fill touches, per layer. The fill's own shape against
# the pad's, not the pad's centre: a pad joined by thermal spokes sits in a clearance
# ring with its centre outside the fill, and every house pour is spoked; the
# centre test read GND apart on a board KiCad called complete. A pad the pour
# clears (connect_pads no, or another net) touches nothing and stays apart.
# Each filled polygon is its own copper: one zone fills as several islands where a keepout or
# another net cuts it, and joining them by the zone read a pad on a cut-off island as reached
# (SHT40 breakout: U1.4 GND on a 1 mm sliver of F.Cu under a keepout's edge, "complete",
# where KiCad's DRC had it unconnected)
for kz, z in enumerate(zones):
    for l, polys in z.filled_polygons.items():
        if l not in CU:
            continue
        for kp, pw in enumerate(polys):
            fill = Fill([pw])
            if not fill.outlines:
                continue
            node = ("z", (kz, l, kp))
            find(node)
            fbox = bbox([p for o, _ in fill.outlines for p in o])
            for j in pad_grid[l].near(fbox):
                if fill.collides(pad_poly[(j, l)]):
                    union(node, ("p", j))
            for i in by_layer[l].near(fbox):
                if any(fill.contains(pt) for pt in items[i]["ends"]):
                    union(node, ("t", i))


# ---------------------------------------------------------------- the report

def net_of(x):
    return x.GetNetname() if x is not None else ""


groups = defaultdict(list)
for key in list(parent):
    groups[find(key)].append(key)
out = []
changed = 0
for members in groups.values():
    pad_list = [pads[j] for kind, j in members if kind == "p"]
    trk = [items[i] for kind, i in members if kind == "t"]
    zon = list({kz[0]: zones[kz[0]] for kind, kz in members if kind == "z"}.values())
    if not trk and not zon:
        continue
    pad_nets = sorted({net_of(p) for p in pad_list if net_of(p) and not net_of(p).startswith("unconnected-")})
    worn = sorted({t["net"] for t in trk} | {net_of(z) for z in zon})
    out.append({"pads": sorted(pad_name(p) for p in pad_list), "pad_nets": pad_nets, "worn": worn,
                "tracks": len(trk), "zones": len(zon)})
    if renet and len(pad_nets) == 1:
        net = b.FindNet(pad_nets[0])
        if net is not None:
            for t in trk:
                if t["net"] != pad_nets[0]:
                    t["obj"].SetNet(net)
                    changed += 1
            for z in zon:
                if net_of(z) != pad_nets[0]:
                    z.SetNet(net)
                    changed += 1
bridges = []
for i, t in enumerate(items):
    hits = set()
    for l in t["layers"]:
        cands = pad_grid[l].near(t["box"])
        for j in cands:
            if any(pad_hit(j, l, pt, 0) for pt in t["ends"]) \
                    or (t["kind"] == "track" and hit(t, (pads[j].position.x, pads[j].position.y), 0)):
                hits.add(j)
    nets = sorted({net_of(pads[j]) for j in hits if net_of(pads[j]) and not net_of(pads[j]).startswith("unconnected-")})
    if len(nets) > 1:
        a, e = t["ends"][0], t["ends"][-1]
        bridges.append({"kind": t["kind"], "worn": t["net"],
                        "from": [round(mm(a[0]), 2), round(mm(a[1]), 2)], "to": [round(mm(e[0]), 2), round(mm(e[1]), 2)],
                        "pads": sorted(f"{pad_name(pads[j])} {net_of(pads[j])}" for j in hits)})
pad_of = defaultdict(list)
for p in pads:
    nm = net_of(p)
    if nm and not nm.startswith("unconnected-"):
        pad_of[nm].append(pad_name(p))
json.dump({"islands": out, "pads": pad_of, "bridges": bridges}, open(out_path, "w"), indent=1)
if renet:
    pcbnew.SaveBoard(board_path, b)
