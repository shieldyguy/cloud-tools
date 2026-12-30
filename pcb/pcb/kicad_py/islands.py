# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Run by kicad.kipy_run: islands.py BOARD OUT.json [--renet]

Copper islands by what touches, not by the nets the copper wears: tracks
and arcs joined end to end or end on another's body on a shared layer,
vias joining every layer at their spot, filled pours joining what lies in
their fill (a pad by its shape: spokes count), pads joining what lands in
their shape. Each island lists the pads it reaches. --renet gives every
track, arc and via of an island whose pads are all one net that net, and
saves the board.

The geometry is KiCad's, over the IPC API of the pinned 11 build: pad
shapes as KiCad draws them on each copper layer, the pours refilled; the
contact tests (a point within a track's width, a shape against a fill) are
done here, as pcbnew's HitTest and Collide did them. KiCad's own
connectivity is not used: the API's GetConnectedItems stays inside one
net, and an island is what touches whatever the net."""
import json
import math
import sys
from collections import defaultdict

import door
from kipy.board_types import ArcTrack
from kipy.proto.board.board_types_pb2 import BoardLayer

board_path, out_path = sys.argv[1], sys.argv[2]
renet = "--renet" in sys.argv
k, b = door.open_board(board_path)
b.refill_zones()

n_cu = b.get_copper_layer_count()
CU = [BoardLayer.BL_F_Cu] + [BoardLayer.Value(f"BL_In{i}_Cu") for i in range(1, n_cu - 1)] + [BoardLayer.BL_B_Cu]
CELL = 1_000_000                            # nm: the spatial index's cell, 1 mm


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


def pts_of(polyline):
    out = []
    for n in polyline.nodes:
        if n.has_point:
            out.append((n.point.x, n.point.y))
        else:
            a = n.arc
            out += [(a.start.x, a.start.y), (a.mid.x, a.mid.y), (a.end.x, a.end.y)]
    return out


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

fp_ref = {f.id.value: f.reference_field.text.value for f in b.get_footprints()}
pads = b.get_pads()
tracks = list(b.get_tracks())
vias = list(b.get_vias())
zones = [z for z in b.get_zones() if not z.is_rule_area()]


def pad_name(p):
    return fp_ref.get(p.parent.value, "?") + "." + p.number if p.parent else p.number


def pad_layers(p):
    return [l for l in CU if l in set(p.padstack.layers)]


pad_poly = {}                               # (pad index, layer) -> pts
for l in CU:
    on = [(j, p) for j, p in enumerate(pads) if l in pad_layers(p)]
    if not on:
        continue
    polys = b.get_pad_shapes_as_polygons([p for _, p in on], layer=l)
    if len(polys) != len(on):               # kipy drops a pad without a shape here; one at a time keeps the pairing
        polys = [b.get_pad_shapes_as_polygons(p, layer=l) for _, p in on]
    for (j, p), pw in zip(on, polys):
        if pw is not None:
            pad_poly[(j, l)] = pts_of(pw.outline)


def via_layers(v):
    d = v.padstack.drill
    lo, hi = CU.index(d.start_layer) if d.start_layer in CU else 0, CU.index(d.end_layer) if d.end_layer in CU else len(CU) - 1
    return CU[min(lo, hi):max(lo, hi) + 1]


def arc_chords(t):
    """An arc track as chords, a step of 2 degrees, from its start through its mid to its end. The sweep is read
    off the three points, not off the API's angle(): its sign did not always agree with start_angle(), and a
    quarter turn drawn the other way ended 1 mm from its real end, on another net's pad (the panel boards, 11/16:
    VBUS_C "shorted" to the fuse's far pad on boards KiCad's DRC called clean)."""
    s, m, e = (t.start.x, t.start.y), (t.mid.x, t.mid.y), (t.end.x, t.end.y)
    d = 2 * (s[0] * (m[1] - e[1]) + m[0] * (e[1] - s[1]) + e[0] * (s[1] - m[1]))
    if d == 0:
        return [s, m, e]
    ss, mm, ee = s[0] ** 2 + s[1] ** 2, m[0] ** 2 + m[1] ** 2, e[0] ** 2 + e[1] ** 2
    cx = (ss * (m[1] - e[1]) + mm * (e[1] - s[1]) + ee * (s[1] - m[1])) / d
    cy = (ss * (e[0] - m[0]) + mm * (s[0] - e[0]) + ee * (m[0] - s[0])) / d
    r = math.hypot(s[0] - cx, s[1] - cy)
    a0 = math.atan2(s[1] - cy, s[0] - cx)
    turn = lambda p: (math.atan2(p[1] - cy, p[0] - cx) - a0) % (2 * math.pi)
    sweep = turn(e)
    if turn(m) > sweep:                      # the mid lies the other way round
        sweep -= 2 * math.pi
    n = max(2, int(abs(sweep) / math.radians(2)) + 1)
    return [s] + [(cx + r * math.cos(a0 + sweep * i / n), cy + r * math.sin(a0 + sweep * i / n)) for i in range(1, n)] + [e]


items = []                                  # copper items by index: ("t", track) | ("v", via); each with layers, points, body
for t in tracks:
    chain = arc_chords(t) if isinstance(t, ArcTrack) else [(t.start.x, t.start.y), (t.end.x, t.end.y)]
    items.append({"kind": "track", "obj": t, "layers": [t.layer], "ends": [chain[0], chain[-1]], "chain": chain,
                  "reach": t.width // 2, "net": t.net.name, "box": bbox(chain, t.width // 2)})
for v in vias:
    p = (v.position.x, v.position.y)
    items.append({"kind": "via", "obj": v, "layers": via_layers(v), "ends": [p], "chain": None,
                  "reach": v.diameter // 2, "net": v.net.name, "box": bbox([p], v.diameter // 2)})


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
fills_on = {}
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
            # two pours whose fills overlap on a layer are one copper, as KiCad joins them
            # (Sessions main board: a small +5V pour at Q1 inside the big one, read as
            # "+5V incomplete" where KiCad's DRC had it whole)
            for onode, ofill, obox in fills_on.get(l, []):
                if obox[0] <= fbox[2] and fbox[0] <= obox[2] and obox[1] <= fbox[3] and fbox[1] <= obox[3] \
                        and any(fill.collides(o) for o, _ in ofill.outlines):
                    union(node, onode)
            fills_on.setdefault(l, []).append((node, fill, fbox))

# ---------------------------------------------------------------- the report

def net_of(x):
    return x.net.name if x.net is not None else ""


groups = defaultdict(list)
for key in list(parent):
    groups[find(key)].append(key)
out = []
changed = []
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
        net = next((n for n in b.get_nets() if n.name == pad_nets[0]), None)
        if net is not None:
            for t in trk:
                if t["net"] != pad_nets[0]:
                    t["obj"].net = net
                    changed.append(t["obj"])
            for z in zon:
                if net_of(z) != pad_nets[0]:
                    z.net = net
                    changed.append(z)
# the crossings: one track, arc or via whose copper lands on pads of two or more nets (the fix is there)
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
                        "from": [round(door.mm(a[0]), 2), round(door.mm(a[1]), 2)], "to": [round(door.mm(e[0]), 2), round(door.mm(e[1]), 2)],
                        "pads": sorted(f"{pad_name(pads[j])} {net_of(pads[j])}" for j in hits)})
pad_of = defaultdict(list)
for p in pads:
    nm = net_of(p)
    if nm and not nm.startswith("unconnected-"):
        pad_of[nm].append(pad_name(p))
json.dump({"islands": out, "pads": pad_of, "bridges": bridges}, open(out_path, "w"), indent=1)
if renet:
    # the save itself is most of the fix: KiCad's connectivity gives a track the net of the pads
    # it reaches as the pours fill, and pcbnew's script saved that too; `changed` is what
    # propagation does not touch (a zone, an island no pad names)
    if changed:
        b.update_items(changed)
    door.save(b, board_path)
k.close()
