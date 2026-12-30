# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Run by kicad.kipy_run: silkdump.py BOARD TEXTS.json FACE SIZE THICK MASK TENT_F TENT_B

The board's geometry as KiCad holds it, for pcb silk (labels.py): every part
with its courtyard, pads, holes, silk, mask and texts as obstacles per side,
the outline, and each label text's ink box at 0 and 90 degrees about its
anchor, measured in FACE at SIZE mm with THICK mm strokes. TEXTS.json lists
[text, side] pairs to measure. MASK is the board's pad-to-mask clearance in
mm, TENT_F and TENT_B its via tenting (yes/no). One JSON: line on stdout, the
pcb frame: mm, Y up.

The shapes come over the API of the pinned 11 build (pad shapes as KiCad
draws them, text as glyph polygons); a stroke's width, a hole, a pad's mask
expansion and the chaining of outline and courtyard are done here, as
pcbnew's TransformShapeToPolygon and GetBoardPolygonOutlines did them.
A face KiCad cannot find is drawn in its fallback font: the X measured in
FACE and in a face that does not exist coming out the same says so, and the
JSON carries "face_missing".
"""
import json
import math
import sys

import door
from kipy.board_types import (ArcTrack, BoardArc, BoardBezier, BoardCircle, BoardPolygon, BoardRectangle, BoardSegment,
                              BoardText, BoardTextBox, Field)
from kipy.common_types import Text
from kipy.geometry import Vector2, arc_angle, arc_center, arc_radius, arc_start_angle
from kipy.proto.board.board_types_pb2 import BoardLayer as L, PadType

board_path, texts_path, face = sys.argv[1], sys.argv[2], sys.argv[3]
size_nm, thick_nm, mask_nm = (int(round(float(sys.argv[i]) * 1e6)) for i in (4, 5, 6))
tented = {"F": sys.argv[7] == "yes", "B": sys.argv[8] == "yes"}
k, b = door.open_board(board_path)
mm = door.mm
ERR = 5000                                      # nm: an arc's chord error, KiCad's ARC_HIGH_DEF
CHAIN = 10000                                   # nm: ends this close join, KiCad's outline chaining epsilon
SIDES = {"F": dict(cu=L.BL_F_Cu, silk=L.BL_F_SilkS, mask=L.BL_F_Mask, crt=L.BL_F_CrtYd, fab=L.BL_F_Fab),
         "B": dict(cu=L.BL_B_Cu, silk=L.BL_B_SilkS, mask=L.BL_B_Mask, crt=L.BL_B_CrtYd, fab=L.BL_B_Fab)}


# ---------------------------------------------------------------- geometry, nm

def xy(v):
    return (v.x, v.y)


def box_of(pts):
    """[x0, y0, x1, y1] in the pcb frame (mm, Y up) round a set of KiCad points."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [round(mm(min(xs)), 4), round(-mm(max(ys)), 4), round(mm(max(xs)), 4), round(-mm(min(ys)), 4)]


def pcb(pts):
    return [(round(mm(x), 4), round(-mm(y), 4)) for x, y in pts]


def chords(start, mid, end):
    """An arc through three points as chords within ERR."""
    s, m, e = Vector2.from_xy(*start), Vector2.from_xy(*mid), Vector2.from_xy(*end)
    c, r = arc_center(s, m, e), arc_radius(s, m, e)
    a0, sweep = arc_start_angle(s, m, e), arc_angle(s, m, e)
    if c is None or a0 is None or sweep is None or r <= ERR:
        return [start, mid, end]
    step = 2 * math.acos(max(-1.0, 1 - ERR / r))
    n = max(2, int(math.ceil(abs(sweep) / step)))
    return [(c.x + r * math.cos(a0 + sweep * i / n), c.y + r * math.sin(a0 + sweep * i / n)) for i in range(n + 1)]


def circle_pts(c, r, n=None):
    if n is None:
        n = max(16, int(math.ceil(math.pi / math.acos(max(-1.0, 1 - ERR / r))))) if r > ERR else 16
    return [(c[0] + r * math.cos(2 * math.pi * i / n), c[1] + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def capsule(a, c, w):
    """The copper of a stroke from a to c, w wide."""
    r = w / 2
    if r <= 0:
        return [a, c] if a != c else [a]
    if a == c:
        return circle_pts(a, r)
    ang = math.atan2(c[1] - a[1], c[0] - a[0])
    out = []
    for cen, base in ((c, ang - math.pi / 2), (a, ang + math.pi / 2)):
        for i in range(9):
            t = base + math.pi * i / 8
            out.append((cen[0] + r * math.cos(t), cen[1] + r * math.sin(t)))
    return out


def hull(pts):
    pts = sorted(set((float(x), float(y)) for x, y in pts))
    if len(pts) <= 2:
        return pts

    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]
    return half(pts) + half(pts[::-1])


def inflate(poly, e):
    """The polygon grown by e all round (a convex hull: pads are convex but the custom few)."""
    if e <= 0 or not poly:
        return poly
    ring = circle_pts((0, 0), e, 16)
    return hull([(x + dx, y + dy) for x, y in poly for dx, dy in ring])


def inside(p, poly):
    c = False
    n = len(poly)
    x, y = p
    for i in range(n):
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            c = not c
    return c


def bezier_pts(p0, p1, p2, p3, n=16):
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def chain_of(s):
    """A shape's centreline: (points, closed)."""
    if isinstance(s, BoardSegment):
        return [xy(s.start), xy(s.end)], False
    if isinstance(s, BoardArc):
        return chords(xy(s.start), xy(s.mid), xy(s.end)), False
    if isinstance(s, BoardCircle):
        c = xy(s.center)
        r = math.dist(c, xy(s.radius_point)) if hasattr(s, "radius_point") else s.radius
        return circle_pts(c, r), True
    if isinstance(s, BoardRectangle):
        (x0, y0), (x1, y1) = xy(s.top_left), xy(s.bottom_right)
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], True
    if isinstance(s, BoardPolygon):
        pts = []
        for pw in s.polygons:
            for n in pw.outline.nodes:
                if n.has_point:
                    pts.append(xy(n.point))
                else:
                    pts += chords(xy(n.arc.start), xy(n.arc.mid), xy(n.arc.end))
        return pts, True
    if isinstance(s, BoardBezier):
        return bezier_pts(xy(s.start), xy(s.control1), xy(s.control2), xy(s.end)), False
    return [], False


def shape_polys(s):
    """A shape's ink as polygons: strokes as capsules, a filled shape as its area."""
    w = s.attributes.stroke.width if s.attributes and s.attributes.stroke else 0
    filled = bool(s.attributes and s.attributes.fill and s.attributes.fill.filled)
    pts, closed = chain_of(s)
    if not pts:
        return []
    if isinstance(s, BoardCircle):
        c = xy(s.center)
        r = math.dist(c, pts[0])
        return [circle_pts(c, r + w / 2)]
    if closed and filled:
        return [inflate(pts, w / 2)] if isinstance(s, (BoardRectangle, BoardPolygon)) and w else [pts]
    if closed:
        pts = pts + pts[:1]
    return [capsule(a, c, w) for a, c in zip(pts, pts[1:])] if len(pts) > 1 else [circle_pts(pts[0], w / 2)]


def loops(shapes):
    """Closed loops from shapes' centrelines: closed shapes as they are, open ones chained end to end."""
    closed, open_ = [], []
    for s in shapes:
        pts, c = chain_of(s)
        if len(pts) < 2:
            continue
        (closed if c else open_).append(pts)
    while open_:
        cur = open_.pop(0)
        grown = True
        while grown and math.dist(cur[0], cur[-1]) > CHAIN:
            grown = False
            for i, seg in enumerate(open_):
                if math.dist(cur[-1], seg[0]) <= CHAIN:
                    cur += seg[1:]
                elif math.dist(cur[-1], seg[-1]) <= CHAIN:
                    cur += seg[-2::-1]
                else:
                    continue
                open_.pop(i)
                grown = True
                break
        if math.dist(cur[0], cur[-1]) <= CHAIN and len(cur) > 3:
            closed.append(cur[:-1])
    return [c for c in closed if len(c) >= 3]


def margin(ovr):
    """A solder mask override's margin, or None when none is set."""
    if ovr is None:
        return None
    p = ovr.proto if hasattr(ovr, "proto") else ovr
    return p.solder_mask_margin.value_nm if p.HasField("solder_mask_margin") else None


# ---------------------------------------------------------------- text

def shown(value):
    return b.expand_text_variables(value) if "${" in value else value


def ink_of(text):
    """The text's glyph ink box: get_text_as_shapes is KiCad's GetEffectiveTextShape."""
    pts = []
    for cs in k.get_text_as_shapes([text]):
        for s in cs.shapes:
            if hasattr(s, "polygons"):
                for pw in s.polygons:
                    pts += [xy(n.point) for n in pw.outline.nodes if n.has_point]
            elif hasattr(s, "start"):
                r = (s.attributes.stroke.width if s.attributes and s.attributes.stroke else 0) / 2
                for p in (xy(s.start), xy(s.end)):
                    pts += [(p[0] - r, p[1] - r), (p[0] + r, p[1] + r)]
    return box_of(pts) if pts else None


def as_text(item):
    t = item.text if isinstance(item, Field) else item
    return t.as_text() if hasattr(t, "as_text") else t


def scratch(value, side, ang, face_name):
    t = Text()
    t.value = value
    t.position = Vector2.from_xy(0, 0)
    t.layer = L.BL_B_SilkS if side == "B" else L.BL_F_SilkS
    a = t.attributes
    a.font_name = face_name.split(":")[0]                  # "Open Gorton:bold": the face, and its bold cut
    if face_name.endswith(":bold"):
        a.bold = True
    a.size = Vector2.from_xy(size_nm, size_nm)
    a.stroke_width = thick_nm
    a.angle = ang
    a.mirrored = side == "B"
    return t


out = {"measure": {}, "parts": [], "obs": {"F": [], "B": []}, "outline": {"outer": [], "holes": []}}
for value, side in json.load(open(texts_path)):
    for ang in (0, 90):
        out["measure"][f"{value}|{side}|{ang}"] = ink_of(scratch(value, side, ang, face))
out["face_missing"] = k.get_text_as_shapes([scratch("X", "F", 0, face)])[0].proto \
    == k.get_text_as_shapes([scratch("X", "F", 0, "no-such-face-" + face)])[0].proto


def ob(s, kind, owner, bx, ps, text=""):
    out["obs"][s].append([kind, owner, bx, [pcb(p) for p in ps], text])


# ---------------------------------------------------------------- the board

def layer_name(l):
    return L.Name(l)


edge_shapes = [s for s in b.get_shapes() if s.layer == L.BL_Edge_Cuts]
for fp in b.get_footprints():
    ref = fp.reference_field.text.value
    fs = "B" if fp.layer == L.BL_B_Cu else "F"
    sides = SIDES[fs]
    shapes = list(fp.definition.shapes)
    edge_shapes += [s for s in shapes if s.layer == L.BL_Edge_Cuts]
    crt = [pcb(p) for p in loops([s for s in shapes if s.layer == sides["crt"]])]
    # the drawn body, its fab outline's box: a label never sits on it (svf RV2)
    fab = [q for s in shapes if s.layer == sides["fab"] for q in pcb(chain_of(s)[0])]
    body = [min(x for x, _ in fab), min(y for _, y in fab), max(x for x, _ in fab), max(y for _, y in fab)] if len(fab) > 1 else None
    lab = fp.reference_field
    ls = "B" if lab.layer == L.BL_B_SilkS else "F" if lab.layer == L.BL_F_SilkS else None
    bb = b.get_item_bounding_box(fp)
    pos = fp.position
    lab_text = as_text(lab)
    lab_ink = ink_of(lab_text) if ls else None
    out["parts"].append({"ref": ref, "fpid": f"{fp.definition.id.library}:{fp.definition.id.name}", "side": fs,
                         "x": mm(pos.x), "y": -mm(pos.y), "rot": fp.orientation.degrees, "crt": crt, "body": body, "pads": len(fp.definition.pads),
                         "bbox": [round(mm(bb.pos.x), 4), round(-mm(bb.pos.y + bb.size.y), 4), round(mm(bb.pos.x + bb.size.x), 4), round(-mm(bb.pos.y), 4)] if bb else None,
                         "label": {"side": ls, "shown": bool(lab.visible) and ls is not None, "text": shown(lab_text.value), "ink": lab_ink}})
    fp_mask = margin(fp.overrides.solder_mask) if fp.overrides is not None else None
    for pad in fp.definition.pads:
        num = ref + "." + pad.number if pad.number else ref
        ps = pad.padstack
        drill = ps.drill.diameter if ps.drill else None
        if pad.pad_type == PadType.PT_NPTH or (drill is not None and drill.x > 0):
            c = xy(pad.position)
            w, h = drill.x, drill.y or drill.x
            if abs(w - h) < 1:
                hole = circle_pts(c, w / 2)
            else:
                ang = math.radians(ps.angle.degrees if hasattr(ps.angle, "degrees") else float(ps.angle or 0))
                half = abs(w - h) / 2
                dx, dy = (half, 0) if w > h else (0, half)
                rot = lambda px, py: (c[0] + px * math.cos(ang) + py * math.sin(ang), c[1] - px * math.sin(ang) + py * math.cos(ang))
                hole = capsule(rot(-dx, -dy), rot(dx, dy), min(w, h))
            for s in ("F", "B"):
                ob(s, "hole", num, box_of(hole), [hole])
        layers = set(ps.layers)
        for s, ly in SIDES.items():
            if ly["mask"] not in layers:
                continue
            lay = ly["cu"] if ly["cu"] in layers else ly["mask"]
            pw = b.get_pad_shapes_as_polygons(pad, layer=lay)
            if pw is None:
                continue
            outer = ps.front_outer_layers if s == "F" else ps.back_outer_layers
            e = margin(outer.solder_mask_settings) if outer is not None else None
            if e is None:
                e = fp_mask if fp_mask is not None else mask_nm
            poly = inflate([xy(n.point) for n in pw.outline.nodes if n.has_point], max(0, e))
            ob(s, "pad", num, box_of(poly), [poly])
    for it in shapes:
        for s, ly in SIDES.items():
            if it.layer not in (ly["silk"], ly["mask"]):
                continue
            kind = "mask" if it.layer == ly["mask"] else "silk"
            polys = shape_polys(it)
            if polys:
                ob(s, kind, ref, box_of([p for poly in polys for p in poly]), polys)
    for it in fp.texts_and_fields:
        for s, ly in SIDES.items():
            if it.layer not in (ly["silk"], ly["mask"]):
                continue
            kind = "mask" if it.layer == ly["mask"] else "silk"
            if isinstance(it, Field):
                if it.field_id == lab.field_id or not it.visible or kind != "silk":
                    continue
                t = as_text(it)
                ob(s, "text", ref, ink_of(t), [], shown(t.value))
            elif isinstance(it, BoardText):
                t = as_text(it)
                ob(s, "text" if kind == "silk" else "mask", ref, ink_of(t), [], shown(t.value))
            elif isinstance(it, BoardTextBox):
                bb = b.get_item_bounding_box(it)
                if bb:
                    ob(s, kind, ref, box_of([(bb.pos.x, bb.pos.y), (bb.pos.x + bb.size.x, bb.pos.y + bb.size.y)]), [])
    if ls:
        ob(ls, "label", ref, lab_ink if lab.visible else None, [], shown(lab_text.value))

for it in b.get_text():
    for s, ly in SIDES.items():
        if it.layer not in (ly["silk"], ly["mask"]):
            continue
        kind = "mask" if it.layer == ly["mask"] else "silk"
        if isinstance(it, BoardText):
            u = it.id.value
            kind2 = "pin" if u.startswith("70696e73") else "name" if u.startswith("6e616d65") else "text"
            t = it.as_text()
            ob(s, kind2 if kind == "silk" else "mask", "", ink_of(t), [], shown(t.value))
        else:
            bb = b.get_item_bounding_box(it)
            if bb:
                ob(s, kind, "", box_of([(bb.pos.x, bb.pos.y), (bb.pos.x + bb.size.x, bb.pos.y + bb.size.y)]), [])
for it in b.get_shapes():
    for s, ly in SIDES.items():
        if it.layer not in (ly["silk"], ly["mask"]):
            continue
        kind = "mask" if it.layer == ly["mask"] else "silk"
        polys = shape_polys(it)
        if polys:
            ob(s, kind, "", box_of([p for poly in polys for p in poly]), polys)
for it in b.get_dimensions():
    for s, ly in SIDES.items():
        if it.layer not in (ly["silk"], ly["mask"]):
            continue
        bb = b.get_item_bounding_box(it)
        if bb:
            ob(s, "mask" if it.layer == ly["mask"] else "silk", "", box_of([(bb.pos.x, bb.pos.y), (bb.pos.x + bb.size.x, bb.pos.y + bb.size.y)]), [])

for v in b.get_vias():
    c = xy(v.position)
    r = v.diameter / 2
    for s in ("F", "B"):
        outer = v.padstack.front_outer_layers if s == "F" else v.padstack.back_outer_layers
        mode = outer.solder_mask_mode if outer is not None else 0
        if mode == 1 or (mode not in (2,) and tented[s]):
            continue
        e = margin(outer.solder_mask_settings) if outer is not None else None
        e = r + max(0, mask_nm if e is None else e)
        ob(s, "via", "", [round(mm(c[0] - e), 4), round(-mm(c[1] + e), 4), round(mm(c[0] + e), 4), round(-mm(c[1] - e), 4)],
           [[(c[0] + e * math.cos(t * 0.3927), c[1] + e * math.sin(t * 0.3927)) for t in range(16)]])

rings = loops(edge_shapes)
for i, ring in enumerate(rings):
    others = [r for j, r in enumerate(rings) if j != i]
    depth = sum(1 for r in others if inside(ring[0], r))
    (out["outline"]["outer"] if depth % 2 == 0 else out["outline"]["holes"]).append(pcb(ring))

k.close()
print("JSON:" + json.dumps(out))
