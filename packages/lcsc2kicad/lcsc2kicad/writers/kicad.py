# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""KiCad symbol, footprint and 3D model from a ComponentData.

Forms copied from files KiCad 9 and 10 write (the demos shipped with
KiCad 10.0.6, its Device and power libraries), never composed from the
format document. Units: part units are 10 mil, Y down. A KiCad symbol
is mm, Y up (u*S, -v*S); a footprint is mm, Y down (u*S, v*S), the same
frame the part record uses, so pads go in as they are.

The 3D model: part.json holds the seated offset (mm, Y up, positioning
the STEP's origin) and rotation (degrees, counter-clockwise). KiCad was
measured on the bench (2026-09-04) to put the STEP's origin on the
footprint origin, add offset X and Z as written, offset Y in the Y-up
3D frame, turn the body clockwise by `rotate`, and apply the offset
after the rotation. So the offset goes in unchanged and the rotation
negated. Where the STEP lands relative to the pads is then exactly
where the footprint's author put it, which is the whole point.
"""
from __future__ import annotations

import math
import random
import re
import shutil
import uuid as _uuid
from pathlib import Path

from ..part import ComponentData, Footprint, Symbol, safe_filename

from .. import silkclip
from ..sx import Str, dump, parse

S = 0.254                                   # part unit -> mm
FP_VERSION = 20241229                       # the footprint form KiCad 9 and 10 write
SYM_VERSION = 20241209                      # the symbol library form
GENERATOR = ("lcsc2kicad", "0.1")
COURTYARD = 0.25                            # mm past pads and silk; a filed footprint has none, KiCad's DRC wants one
LIB = "PARTS"                                  # the library nickname: the parts library. The same in a project's tables and
                                            # KiCad's global ones; a project's copy is looked up first, the global one is the union
LIB_VAR = "PARTS_LIB"                          # the KiCad path variable naming the master library's folder

_LAYER = {"top_silk": "F.SilkS", "bottom_silk": "B.SilkS", "assembly": "F.Fab", "component_polarity": "F.Fab",
          "lead_shape": "F.Fab", "top_paste": "F.Paste", "bottom_paste": "B.Paste", "top_mask": "F.Mask",
          "bottom_mask": "B.Mask", "top_copper": "F.Cu", "bottom_copper": "B.Cu", "document": "Dwgs.User"}
_DRAWN = {"lead_shape", "assembly", "component_polarity", "document"}   # layers where a region only draws
_ELEC = {"input": "input", "output": "output", "bidirectional": "bidirectional", "passive": "passive",
         "power": "power_in", "unspecified": "passive"}
_OPEN_DRAIN = {"open_collector", "open_emitter"}   # KiCad's wired-OR outputs; part.json's five types flatten them to "output"
_PIN_ANGLE = {"right": 180, "left": 0, "up": 270, "down": 90}     # tip -> body; the part record's orientation is body -> tip
_SVG_PATH = re.compile(r"\s*M\s*-?[\d.]+[\s,]+-?[\d.]+\s*L")   # a TEXT whose string is its stroke path (pre-10/8 part.json)
_ORIENT = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "up": (0.0, -1.0), "down": (0.0, 1.0)}


class Ids:
    """Stable uuids: the same part writes the same bytes every time."""

    def __init__(self, seed: str):
        self.rng = random.Random(seed)

    def __call__(self) -> Str:
        return Str(str(_uuid.UUID(int=self.rng.getrandbits(128), version=4)))


def symbol_name(comp: ComponentData) -> str:
    """The library symbol's name: the MPN with characters KiCad's lib ids
    cannot carry made underscores (a colon would split LIB:NAME)."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", comp.mpn or comp.lcsc_id or "part")
    return re.sub(r"_+", "_", s).strip("_. ") or "part"


def footprint_name(comp: ComponentData) -> str:
    return safe_filename(comp.footprint.name or symbol_name(comp))


def model_name(comp: ComponentData) -> str | None:
    m = comp.model_3d
    if m is None or not m.step_file_path:
        return None
    return Path(m.step_file_path).stem


# --- symbol ---------------------------------------------------------------

def _font(hide: bool = False, size: float | None = None) -> list:
    e = ["effects", ["font", ["size", size or 1.27, size or 1.27]]]
    if hide:
        e.append(["hide", "yes"])
    return e


def _prop(key: str, value: str, x: float, y: float, hide: bool = False, just: str | None = None, rot: int = 0) -> list:
    e = _font(hide)
    if just:
        e.append(["justify", just])
    return ["property", Str(key), Str(value or ""), ["at", x, y, rot], e]


def _with_identity(node: list, comp: ComponentData) -> bool:
    """A library symbol gets the part's LCSC and MPN where it lacks them,
    after its last property, as other EDA libraries always carry them. The names are the ones sch writes on each placed part,
    so KiCad's Change Symbol updates them. Keywords too: the chooser
    searches name, description and keywords, never a custom field, so an
    LCSC id typed into it found nothing. True when the node changed."""
    have = {str(n[1]) for n in node if isinstance(n, list) and n and n[0] == "property"}
    add = [_prop(k, v, 0, 0, hide=True) for k, v in _identity(comp) if v and k not in have]
    if not add:
        return False
    last = max(i for i, n in enumerate(node) if isinstance(n, list) and n and n[0] == "property")
    node[last + 1:last + 1] = add
    return True


def _identity(comp: ComponentData) -> list[tuple[str, str]]:
    """The properties that say which filed part a symbol is: LCSC, MPN,
    and both again as keywords, the one place KiCad's chooser searches."""
    return [("LCSC", comp.lcsc_id or ""), ("MPN", comp.mpn or ""),
            ("ki_keywords", " ".join(v for v in (comp.lcsc_id, comp.mpn) if v))]


def _stroke(w: float = 0.254) -> list:
    return ["stroke", ["width", w], ["type", "default"]]


def _fill(kind: str = "none") -> list:
    return ["fill", ["type", kind]]


def _arc_centre(x1, y1, x2, y2, r, large, sweep):
    """SVG arc (equal radii, no rotation) -> (cx, cy, a1, delta): the
    centre, the start angle, and the signed sweep in radians, in the
    frame the points are given in. `sweep` is SVG's flag: angle
    increasing in that frame."""
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    d2 = dx * dx + dy * dy
    if d2 < 1e-12:
        return (x1 + x2) / 2, (y1 + y2) / 2, 0.0, 0.0
    r = max(r, math.sqrt(d2))
    k = math.sqrt(max(0.0, (r * r - d2) / d2))
    if bool(large) == bool(sweep):
        k = -k
    cx, cy = k * dy + (x1 + x2) / 2, -k * dx + (y1 + y2) / 2
    a1, a2 = math.atan2(y1 - cy, x1 - cx), math.atan2(y2 - cy, x2 - cx)
    delta = a2 - a1
    if sweep and delta < 0:
        delta += 2 * math.pi
    if not sweep and delta > 0:
        delta -= 2 * math.pi
    return cx, cy, a1, delta


def _arc_mid(x1, y1, x2, y2, r, large, sweep) -> tuple[float, float]:
    cx, cy, a1, delta = _arc_centre(x1, y1, x2, y2, r, large, sweep)
    rr = math.hypot(x1 - cx, y1 - cy)
    return cx + rr * math.cos(a1 + delta / 2), cy + rr * math.sin(a1 + delta / 2)


def _pin_type(pin, stacked: set, behind: set) -> str:
    """The electrical type one pin is written with.

    A hidden pin is one the schematic never wires (a pot's frame lugs):
    KiCad's no_connect type, so it needs no mark and raises no ERC finding;
    its pad stays on the footprint. The hidden pins of a stack are not that
    -- they are the other pads of one drawn pin (an ATmega's VCC on 4 and
    6), and no_connect would leave them out of the netlist, so the board
    would never hear of those pads.

    An output whose own library called it open collector or open emitter is
    written as that: part.json's five types flatten it to "output", and two
    plain Outputs on one net -- an LM393's two open drains wired together
    -- is ERC's `pin_to_pin`, "Pins of type Output and Output are
    connected", where two open-drain pins are a wired-OR and pass.

    A stack is one drawn pin over several pads, already one node, so a
    stack of outputs raises that same finding against itself
    (DRV8434PWPR's AOUT1 on pads 4 and 5). The drawn pin carries the type
    and the pads behind it go out passive: still in the netlist, with
    nothing of their own to drive against."""
    if pin.is_hidden and pin.number not in stacked:
        return "no_connect"
    if pin.electrical_type == "output":
        if pin.kicad_type in _OPEN_DRAIN:
            return pin.kicad_type
        if pin.number in behind:
            return "passive"
    return _ELEC.get(pin.electrical_type, "passive")


def symbol_node(comp: ComponentData, name: str, kind: str = "ic", value: str = "", lib: str | None = None,
                footprint: str = "") -> list:
    """The library symbol: geometry (Y up, mm) in NAME_0_1, pins in
    NAME_1_1, the properties KiCad requires. `comp` may already be turned
    the way a part is placed (sch bakes orientation into variants). With
    `lib`, the name is written as LIB:NAME (a schematic's lib_symbols);
    without, bare (a .kicad_sym). `footprint` is the LIB:NAME the symbol
    carries, so placing it from the chooser brings the pattern with it;
    left empty it is the part's own footprint under LIB, when it has pads
    (a project library written with none placed bare symbols)."""
    if not footprint and comp.footprint.pads:
        footprint = f"{LIB}:{footprint_name(comp)}"
    sym: Symbol = comp.symbol
    passive2 = kind in ("passive", "port") or len(sym.pins) == 2
    X = lambda u: u * S
    Y = lambda v: -v * S
    node = ["symbol", Str(f"{lib}:{name}" if lib else name)]
    if passive2:
        node.append(["pin_numbers", ["hide", "yes"]])
    node.append(["pin_names", ["offset", 0.254]] + ([["hide", "yes"]] if passive2 else []))
    node += [["exclude_from_sim", "no"], ["in_bom", "yes"], ["on_board", "yes"]]
    node += [_prop("Reference", comp.ref_des or "U", 0, 0), _prop("Value", value or comp.mpn or name, 0, 0),
             _prop("Footprint", footprint, 0, 0, hide=True), _prop("Datasheet", comp.datasheet_url or "", 0, 0, hide=True),
             _prop("Description", comp.description or "", 0, 0, hide=True)]
    node += [_prop(k, v, 0, 0, hide=True) for k, v in _identity(comp) if v]
    g = ["symbol", Str(f"{name}_0_1")]
    for r in sym.rectangles:
        g.append(["rectangle", ["start", X(r.x), Y(r.y)], ["end", X(r.x + r.width), Y(r.y + r.height)], _stroke(), _fill()])
    for ln in sym.lines:
        g.append(["polyline", ["pts", ["xy", X(ln.x1), Y(ln.y1)], ["xy", X(ln.x2), Y(ln.y2)]], _stroke(), _fill()])
    for p in sym.polylines:
        g.append(["polyline", ["pts"] + [["xy", X(x), Y(y)] for x, y in p.points], _stroke(), _fill()])
    for c in sym.circles:
        g.append(["circle", ["center", X(c.cx), Y(c.cy)], ["radius", c.radius * S], _stroke(), _fill()])
    for a in sym.arcs:
        # the arc's points and flags are in the part record's Y-down frame; the mid point found there, then flipped
        mx, my = _arc_mid(a.start_x, a.start_y, a.end_x, a.end_y, a.radius, a.large_arc, a.sweep)
        g.append(["arc", ["start", X(a.start_x), Y(a.start_y)], ["mid", X(mx), Y(my)], ["end", X(a.end_x), Y(a.end_y)], _stroke(), _fill()])
    for t in sym.text:
        g.append(["text", Str(t.text), ["at", X(t.x), Y(t.y), 0], _font()])
    node.append(g)
    pins = ["symbol", Str(f"{name}_1_1")]
    # which pin number is in a stack, and which stands behind the drawn one: _pin_type reads both
    groups = sym.stacks()
    stacked = {n for g in groups for n in g}
    behind = {n for g in groups for n in g[1:]}
    for p in sym.pins:
        shown = p.show_name and p.name != p.number and not p.is_hidden
        pin = ["pin", _pin_type(p, stacked, behind), "line",
               ["at", X(p.x), Y(p.y), _PIN_ANGLE[p.orientation]], ["length", p.length * S]]
        if p.is_hidden:
            pin.append(["hide", "yes"])
        pin += [["name", Str(p.name if shown else ""), _font()], ["number", Str(p.number), _font(size=p.number_size)]]
        pins.append(pin)
    node.append(pins)
    return node


def symbol_library(nodes: list[list]) -> str:
    doc = ["kicad_symbol_lib", ["version", SYM_VERSION], ["generator", Str(GENERATOR[0])], ["generator_version", Str(GENERATOR[1])]] + nodes
    return dump(doc) + "\n"


# --- footprint ------------------------------------------------------------

def _fp_text_effects(size_mm: float = 1.0) -> list:
    return ["effects", ["font", ["size", size_mm, size_mm], ["thickness", 0.15]]]


def _layer(name: str, guesses: list[str]) -> str:
    if name in _LAYER:
        return _LAYER[name]
    guesses.append(f"layer {name!r} drawn on Dwgs.User")
    return "Dwgs.User"


ANCHOR = 1.0                                # mm, a polygon pad's anchor circle when it fits inside the outline
ANCHOR_MIN = 0.01                           # mm, the anchor where it does not: a dot, so no copper past the outline


def _inside(px: float, py: float, pts: list[tuple[float, float]]) -> bool:
    hit = False
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        if (ay > py) != (by > py) and px < ax + (py - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def _edge_distance(px: float, py: float, pts: list[tuple[float, float]]) -> float:
    best = math.inf
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        vx, vy = bx - ax, by - ay
        L = vx * vx + vy * vy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L))
        best = min(best, math.hypot(px - ax - t * vx, py - ay - t * vy))
    return best


def _polygon_pad(p, guesses: list[str]) -> tuple[list[tuple[float, float]], float] | None:
    """A polygon pad's outline in the pad's own frame (mm, KiCad's custom
    pad primitives: relative to the anchor, before the pad's rotation) and
    its anchor size. part.json's polygon_points are footprint coordinates,
    part units, the closing point repeated; None when it has no outline.
    Without primitives KiCad draws a custom pad as its anchor alone, a
    circle the size of the pad's box, over every pin near it."""
    pts = [tuple(q) for q in (p.polygon_points or [])]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 3:
        guesses.append(f"pad {p.number}: polygon with {len(pts)} points, drawn as its box")
        return None
    a = math.radians(p.rotation or 0.0)
    c, s = math.cos(a), math.sin(a)
    local = []
    for x, y in pts:
        dx, dy = (x - p.x) * S, (y - p.y) * S
        # KiCad turns a pad's primitives by its angle (counter-clockwise on screen, Y down): undo that
        local.append((round(dx * c - dy * s, 4) + 0.0, round(dx * s + dy * c, 4) + 0.0))
    if _inside(0.0, 0.0, local) and _edge_distance(0.0, 0.0, local) >= ANCHOR / 2:
        return local, ANCHOR
    if not _inside(0.0, 0.0, local):
        guesses.append(f"pad {p.number}: its anchor lies outside its outline")
    return local, ANCHOR_MIN


def footprint_node(comp: ComponentData, name: str, model_path: str | None, guesses: list[str] | None = None) -> list:
    """The footprint, mm, Y down, the filed origin kept (the seated model
    offset is relative to it). `model_path` is what the (model ...) block
    names, e.g. ${KIPRJMOD}/NAME.3dshapes/X.step; None writes no model."""
    guesses = [] if guesses is None else guesses
    fp: Footprint = comp.footprint
    ids = Ids(f"fp:{name}")
    M = lambda u: round(u * S, 4)
    node = ["footprint", Str(name), ["version", FP_VERSION], ["generator", Str(GENERATOR[0])], ["generator_version", Str(GENERATOR[1])],
            ["layer", Str("F.Cu")], ["descr", Str(comp.package or name)], ["tags", Str("")]]
    xs, ys = [], []
    for p in fp.pads:
        if p.shape == "polygon" and p.polygon_points and len(p.polygon_points) >= 3:
            # the copper is the outline, not the box (whose width and height a turned pad has crossed)
            xs += [M(x) for x, _ in p.polygon_points]; ys += [M(y) for _, y in p.polygon_points]
            continue
        xs += [M(p.x) - M(p.width) / 2, M(p.x) + M(p.width) / 2]; ys += [M(p.y) - M(p.height) / 2, M(p.y) + M(p.height) / 2]
    for ln in fp.lines:
        xs += [M(ln.x1), M(ln.x2)]; ys += [M(ln.y1), M(ln.y2)]
    top = min(ys) if ys else -2.0
    bottom = max(ys) if ys else 2.0
    node += [["property", Str("Reference"), Str("REF**"), ["at", 0, round(top - 1.2, 3), 0], ["layer", Str("F.SilkS")], ["uuid", ids()], _fp_text_effects()],
             ["property", Str("Value"), Str(comp.mpn or name), ["at", 0, round(bottom + 1.2, 3), 0], ["layer", Str("F.Fab")], ["uuid", ids()], _fp_text_effects()],
             ["property", Str("Datasheet"), Str(""), ["at", 0, 0, 0], ["unlocked", "yes"], ["layer", Str("F.Fab")], ["hide", "yes"], ["uuid", ids()], _fp_text_effects(1.27)],
             ["property", Str("Description"), Str(comp.package or name), ["at", 0, 0, 0], ["unlocked", "yes"], ["layer", Str("F.Fab")], ["hide", "yes"], ["uuid", ids()], _fp_text_effects(1.27)]]
    # no part here (LCSC, MPN, its datasheet or description): a footprint is a package many parts share (every
    # 0603 resistor is R0603); the part's identity rides on the symbol and a
    # board seed stamps it on each placed instance, as KiCad's Update PCB does
    tht = any(p.layer == "tht" for p in fp.pads)
    node.append(["attr", "through_hole" if tht else "smd"])
    for ln in fp.lines:
        node.append(["fp_line", ["start", M(ln.x1), M(ln.y1)], ["end", M(ln.x2), M(ln.y2)],
                     ["stroke", ["width", max(M(ln.width), 0.1)], ["type", "solid"]], ["layer", Str(_layer(ln.layer, guesses))], ["uuid", ids()]])
    for a in fp.arcs:
        mx, my = _arc_mid(a.start_x, a.start_y, a.end_x, a.end_y, a.radius, a.large_arc, a.sweep)
        node.append(["fp_arc", ["start", M(a.start_x), M(a.start_y)], ["mid", M(mx), M(my)], ["end", M(a.end_x), M(a.end_y)],
                     ["stroke", ["width", max(M(a.line_width), 0.1)], ["type", "solid"]], ["layer", Str(_layer(a.layer, guesses))], ["uuid", ids()]])
    for c in fp.circles:
        node.append(["fp_circle", ["center", M(c.cx), M(c.cy)], ["end", M(c.cx + c.radius), M(c.cy)],
                     ["stroke", ["width", max(M(c.line_width), 0.1)], ["type", "solid"]], ["fill", "none"], ["layer", Str(_layer(c.layer, guesses))], ["uuid", ids()]])
    for pg in fp.polygons:
        # a cutout on a drawing layer subtracts nothing: the lead_shape region
        # draws a through-hole part's bent legs that way. KiCad gets its outline
        drawn = pg.region_type == "cutout" and pg.layer in _DRAWN
        if not (pg.region_type == "solid" or drawn) or len(pg.points) < 3:
            guesses.append(f"{pg.region_type} region on {pg.layer} with {len(pg.points)} points skipped")
            continue
        node.append(["fp_poly", ["pts"] + [["xy", M(x), M(y)] for x, y in pg.points],
                     ["stroke", ["width", 0.1 if drawn else 0], ["type", "solid"]], ["fill", "none" if drawn else "solid"],
                     ["layer", Str(_layer(pg.layer, guesses))], ["uuid", ids()]])
    for t in fp.text:
        layer = Str(_layer(t.layer, guesses))
        if t.path:
            # the filed strokes for the string: what its author saw, not KiCad's font guessing at it
            w = max(M(t.stroke_width or 0), 0.1)
            for sp in t.path:
                for (ax, ay), (bx, by) in zip(sp, sp[1:]):
                    node.append(["fp_line", ["start", M(ax), M(ay)], ["end", M(bx), M(by)],
                                 ["stroke", ["width", w], ["type", "solid"]], ["layer", layer], ["uuid", ids()]])
        elif _SVG_PATH.match(t.text):
            # filed: the parser took the stroke path for the string, and without the
            # footprint's origin it cannot be placed; filing the part again brings the strokes
            guesses.append(f"text at ({M(t.x)}, {M(t.y)}) holds an SVG path, not a string: dropped")
        else:
            node.append(["fp_text", "user", Str(t.text), ["at", M(t.x), M(t.y), t.rotation], ["layer", layer],
                         ["uuid", ids()], _fp_text_effects(max(M(t.size) / 5, 0.5))])
    # courtyard: KiCad's DRC wants one and a filed footprint draws none
    if xs:
        x0, y0, x1, y1 = round(min(xs) - COURTYARD, 3), round(min(ys) - COURTYARD, 3), round(max(xs) + COURTYARD, 3), round(max(ys) + COURTYARD, 3)
        for (ax, ay), (bx, by) in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
            node.append(["fp_line", ["start", ax, ay], ["end", bx, by], ["stroke", ["width", 0.05], ["type", "solid"]], ["layer", Str("F.CrtYd")], ["uuid", ids()]])
    for p in fp.pads:
        if p.layer == "npth":
            kind, layers, number = "np_thru_hole", [Str("*.Cu"), Str("*.Mask")], ""
        elif p.layer == "tht":
            kind, layers, number = "thru_hole", [Str("*.Cu"), Str("*.Mask")], p.number
        else:
            kind, layers, number = "smd", [Str("F.Cu"), Str("F.Paste"), Str("F.Mask")], p.number
        shape = {"rect": "rect", "oval": "oval", "circle": "circle", "polygon": "custom"}.get(p.shape, "rect")
        poly = _polygon_pad(p, guesses) if shape == "custom" else None
        if shape == "custom" and poly is None:
            shape = "rect"
        size = ["size", poly[1], poly[1]] if poly else ["size", max(M(p.width), 0.05), max(M(p.height), 0.05)]
        pad = ["pad", Str(number), kind, shape, ["at", M(p.x), M(p.y), p.rotation] if p.rotation else ["at", M(p.x), M(p.y)], size]
        if p.hole_diameter:
            if p.hole_length and p.hole_length > 0:
                # the filed slot runs along the pad's longer side (another writer's rule); KiCad's
                # oval drill is X then Y in the pad's own frame. Writing the length along Y always put
                # the RK09's lug slots across their pads, a 0.1 mm ring
                d, ln = M(p.hole_diameter), M(p.hole_length)
                pad.append(["drill", "oval", ln, d] if p.width > p.height else ["drill", "oval", d, ln])
            else:
                pad.append(["drill", M(p.hole_diameter)])
        pad.append(["layers"] + layers)
        if kind != "np_thru_hole":
            pad.append(["remove_unused_layers", "no"])
        if p.mask_expansion:
            pad.append(["solder_mask_margin", M(p.mask_expansion)])
        if p.paste_expansion:
            pad.append(["solder_paste_margin", M(p.paste_expansion)])
        if poly:
            pad.append(["options", ["clearance", "outline"], ["anchor", "circle"]])
            pad.append(["primitives", ["gr_poly", ["pts"] + [["xy", x, y] for x, y in poly[0]], ["width", 0], ["fill", "yes"]]])
        pad.append(["uuid", ids()])
        node.append(pad)
    m = comp.model_3d
    if model_path and m is not None and m.step_file_path:
        off, rz = m.offset, m.rotation.get("z", 0.0)
        # x and y as filed: a filed part's are 0, and a STEP taken from another EDA or
        # KiCad footprint can need a turn about x (a relay lying on its side
        # otherwise, the client control board); z keeps the filed sense, negated
        rx, ry = m.rotation.get("x", 0.0) or 0.0, m.rotation.get("y", 0.0) or 0.0
        node.append(["model", Str(model_path), ["offset", ["xyz", round(off.get("x", 0.0), 4), round(off.get("y", 0.0), 4), round(off.get("z", 0.0), 4)]],
                     ["scale", ["xyz", 1, 1, 1]], ["rotate", ["xyz", round(rx % 360, 4) if rx else 0, round(ry % 360, 4) if ry else 0, (-rz) % 360]]])
        if not getattr(m, "seated", False):
            guesses.append("part.json does not say the model was seated (filed, or --no-3d): the offset is used as filed")
    node.append(["embedded_fonts", "no"])
    # silk never prints on its own pads: EasyEDA drew the USB-C shell's outline across its shell pads
    # (TYPE-C_16PIN_2MD(073), J2 on the dock, 12/14); cut back off each mask opening (silkclip)
    cut = silkclip.clip_own(node, newid=Ids(f"silkclip:{name}"))
    for fate, say in (("cut", "silk cut back off its own pads"), ("gone", "silk wholly on its own pads, taken off"),
                      ("filled", "filled silk on its own pads, left (not cut)"), ("uncut", "silk on its own pads that is not cut")):
        rows = [r for r in cut if r["fate"] == fate]
        if rows:
            guesses.append(f"{say}: {len(rows)} shape(s), pad(s) {' '.join(sorted({t for r in rows for t in r['tags']}))}")
    return node


# --- a part's files -------------------------------------------------------

def write_part(comp: ComponentData, out_dir: Path, lib_name: str | None = None) -> dict:
    """X.kicad_sym, X.pretty/FP.kicad_mod and X.3dshapes/X.step under
    out_dir, X being the symbol name (or `lib_name` for all three).
    Returns {"symbol", "footprint", "model", "guesses"} with paths."""
    out_dir = Path(out_dir)
    lib = lib_name or symbol_name(comp)
    sym_name, fp_name = symbol_name(comp), footprint_name(comp)
    guesses: list[str] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    sym_path = out_dir / f"{lib}.kicad_sym"
    node = symbol_node(comp, sym_name, footprint=f"{lib}:{fp_name}")
    _with_identity(node, comp)
    sym_path.write_text(symbol_library([node]), encoding="utf-8")
    pretty = out_dir / f"{lib}.pretty"; pretty.mkdir(exist_ok=True)
    model = None
    mname = model_name(comp)
    if mname:
        shapes = out_dir / f"{lib}.3dshapes"; shapes.mkdir(exist_ok=True)
        model = shapes / f"{mname}.step"
        src = Path(comp.model_3d.step_file_path)
        if src.exists():
            if not model.exists() or src.stat().st_size != model.stat().st_size:
                shutil.copy2(src, model)
        else:
            guesses.append(f"STEP not on disk at {src}; the footprint names it anyway")
    fp_path = pretty / f"{fp_name}.kicad_mod"
    fp_path.write_text(dump(footprint_node(comp, fp_name, f"${{KIPRJMOD}}/{lib}.3dshapes/{mname}.step" if mname else None, guesses)) + "\n", encoding="utf-8")
    return {"symbol": sym_path, "footprint": fp_path, "model": model, "guesses": guesses}


def _drawing(node: list) -> list:
    """What two parts sharing a footprint name must agree on: all of it but
    the model and the Value text, which name the part that filed it."""
    return [c for c in node if not (isinstance(c, list) and c and (c[0] == "model" or c[:2] == ["property", Str("Value")]))]


def add_to_library(comp: ComponentData, folder: Path, lib: str = LIB, model_root: str = "${" + LIB_VAR + "}",
                   kind: str = "ic", value: str = "", sym: list | None = None, refresh: bool = False) -> dict:
    """The library at folder/LIB.kicad_sym, LIB.pretty and LIB.3dshapes
    grows by this part. Nothing already there is rewritten: a symbol of
    the same name is kept (`refresh` rewrites it) and only gains the
    part's LCSC and MPN if it lacks them, a footprint of the
    same name is kept and, when its pads or drawing differ from this
    part's, that is said. The footprint names its STEP as
    model_root/LIB.3dshapes/X.step (${PARTS_LIB}, the master library; a
    project library passes ${KIPRJMOD}). `sym` is a symbol node to file in
    place of the part's own (sch's turned variants). Returns
    {"symbol", "footprint", "model": added|kept|rewritten|none, "notes"};
    a kept symbol that gained its LCSC and MPN reads "identity added"."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    out = {"symbol": "none", "footprint": "none", "model": "none", "notes": notes}
    symfile = folder / f"{lib}.kicad_sym"
    doc = parse(symfile.read_text(encoding="utf-8"))[0] if symfile.exists() else \
        ["kicad_symbol_lib", ["version", SYM_VERSION], ["generator", Str(GENERATOR[0])], ["generator_version", Str(GENERATOR[1])]]
    node = list(sym) if sym is not None else symbol_node(comp, symbol_name(comp), kind, value,
                                                        footprint=f"{lib}:{footprint_name(comp)}")
    node[1] = Str(str(node[1]).split(":", 1)[-1])
    name = str(node[1])
    at = [i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] == "symbol" and str(n[1]) == name]
    if not at:
        _with_identity(node, comp)
        doc.append(node); out["symbol"] = "added"
    elif refresh:
        _with_identity(node, comp)
        doc[at[0]] = node; out["symbol"] = "rewritten"
    elif _with_identity(doc[at[0]], comp):
        # filed before its LCSC and MPN rode on the symbol: those
        # two are added and nothing else about it changes
        out["symbol"] = "identity added"
    else:
        out["symbol"] = "kept"
    if out["symbol"] != "kept":
        symfile.write_text(dump(doc) + "\n", encoding="utf-8")
    if not comp.footprint.pads:
        notes.append(f"{comp.mpn or comp.lcsc_id}: no footprint filed")
        return out
    fn = footprint_name(comp)
    pretty = folder / f"{lib}.pretty"; pretty.mkdir(exist_ok=True)
    mn = model_name(comp)
    if mn:
        src = Path(comp.model_3d.step_file_path)
        shapes = folder / f"{lib}.3dshapes"
        if src.exists():
            shapes.mkdir(exist_ok=True)
            dst = shapes / f"{mn}.step"
            if not dst.exists() or src.stat().st_size != dst.stat().st_size:
                shutil.copy2(src, dst); out["model"] = "added"
            else:
                out["model"] = "kept"
        else:
            notes.append(f"STEP not on disk ({src.name}); the footprint names it anyway")
    guesses: list[str] = []
    new = footprint_node(comp, fn, f"{model_root}/{lib}.3dshapes/{mn}.step" if mn else None, guesses)
    target = pretty / f"{fn}.kicad_mod"
    if target.exists() and not refresh:
        out["footprint"] = "kept"
        old = parse(target.read_text(encoding="utf-8"))[0]
        if dump(_drawing(old)) != dump(_drawing(new)):
            notes.append(f"footprint {fn} is already in {lib}.pretty and its drawing differs from this part's; kept as it was")
        return out
    out["footprint"] = "rewritten" if target.exists() else "added"
    target.write_text(dump(new) + "\n", encoding="utf-8")
    notes += guesses
    return out


def fp_lib_table(lib: str) -> str:
    return f'(fp_lib_table\n  (version 7)\n  (lib (name "{lib}")(type "KiCad")(uri "${{KIPRJMOD}}/{lib}.pretty")(options "")(descr ""))\n)\n'


def sym_lib_table(lib: str) -> str:
    return f'(sym_lib_table\n  (version 7)\n  (lib (name "{lib}")(type "KiCad")(uri "${{KIPRJMOD}}/{lib}.kicad_sym")(options "")(descr ""))\n)\n'
