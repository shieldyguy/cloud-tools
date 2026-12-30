# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Scene: what is actually drawn, in sheet mm (Y up). Built from a Layout
before writing, or read back from the written sheet, so the renderer and
the collision check look at the same picture the EDA will.
"""
from __future__ import annotations

import functools
import math
import os
import re
from dataclasses import dataclass, field

from .model import S

# text metrics: a marking font of 6 is about this tall on the sheet
MARK_H = 1.6
MARK_W = 1.05      # per character
PIN_H = 1.4
PIN_W = 0.85
SYM_TEXT_H = 1.75  # a symbol's own text: KiCad's 1.27 mm is the letters' height, this the font's

# KiCad's stroke font (newstroke), each character's advance in 1/21 of the
# text size, read off kicad-cli's SVG of a calibration sheet (one and ten of
# every printable character, textLength): a 1.27 mm text is 0.0605 mm a unit,
# and KiCad's box runs 0.2032 mm past the advances. The letters themselves
# (the stroked paths) stand 0.27 mm inside that box at either end, whichever
# way the text is justified. Anything not in the table reads 21.
_KICAD_UNITS = {c: u for u, cs in (
    (8, "`"), (10, "!',.:;Iij"), (11, "l"), (12, "^ft"), (13, "r"), (14, "()[]{}"), (15, "~"),
    (16, ' *JT_vy"'), (17, "Lksxz"), (18, "?AFVYce"), (19, "Eabdghnopqu"),
    (20, "$0123456789SXZ|"), (21, "#BCDGKPR"), (22, "/HNOQUw\\"), (24, "%MW"),
    (26, "&+-<=>"), (27, "@"), (28, "m")) for c in cs}
KICAD_TEXT = 1.27
KICAD_LINE = 0.16 * KICAD_TEXT       # KiCad's box past the advances
KICAD_INSET = 0.21 * KICAD_TEXT      # the box's end to the nearest letter's ink


# the switch is asked for on every text box drawn or checked, 40 million times in one
# `sch pack` of a 564-part sheet: read from the environment's own table where the
# platform keeps one (posix), through os.environ.get anywhere else. Same answer.
_ENV_DATA = getattr(os.environ, "_data", None)
try:
    _ENV_KEY = os.environ.encodekey("SCH_KICAD_TEXT_W")
    _ENV_OFF = os.environ.encodevalue("0")
except Exception:
    _ENV_DATA = None


def _kicad_w(legacy: bool) -> bool:
    if legacy:
        return False
    if _ENV_DATA is not None:
        return _ENV_DATA.get(_ENV_KEY) != _ENV_OFF
    return os.environ.get("SCH_KICAD_TEXT_W", "1") != "0"


@functools.lru_cache(maxsize=1 << 16)
def _plain_w(s: str) -> float:
    if not s:
        return 0.0
    return sum(_KICAD_UNITS.get(c, 21) for c in s) * KICAD_TEXT / 21 + KICAD_LINE - 2 * KICAD_INSET


def text_w(s: str, legacy: bool = False) -> float:
    """How wide KiCad draws a marking (reference, value, part number, a
    flag's name: 1.27 mm stroke text), first letter to last. At 1.05 mm a
    character the checks read 'LM809M3-3.08/NOPB' 17.9 mm long where KiCad
    draws 20.7, so a value justified toward its body reached past every box
    that held it clear (lm809-reset-valid-to-0v). `legacy` (or
    SCH_KICAD_TEXT_W=0): 1.05 a character, from the anchor. A string's
    width is worked out once and remembered."""
    if not _kicad_w(legacy):
        return len(s) * MARK_W
    return _plain_w(kicad_plain(s) if "{" in s else s)


def text_span(s: str, x: float, just: str, legacy: bool = False) -> tuple[float, float]:
    """Where a marking anchored at `x` prints along its line, from its
    justification (start/Left/left, end/Right/right, else centred): the
    letters start KICAD_INSET past the anchor, as KiCad draws them."""
    kicad = _kicad_w(legacy)
    w = _plain_w(kicad_plain(s) if "{" in s else s) if kicad else len(s) * MARK_W
    d = KICAD_INSET if kicad and w else 0.0
    just = (just or "").lower()
    if just in ("start", "left"):
        return x + d, x + d + w
    if just in ("end", "right"):
        return x - d - w, x - d
    return x - w / 2, x + w / 2


@dataclass
class Text:
    s: str
    x: float
    y: float
    h: float
    anchor: str = "middle"    # middle | start | end
    owner: str = ""
    angle: float = 0.0        # 90: reads upward along a vertical wire (a label there)

    def bbox(self, legacy: bool = False):
        if self.h >= MARK_H:
            lo, hi = text_span(self.s, self.y if self.angle else self.x, self.anchor, legacy)
        else:
            w = len(self.s) * PIN_W
            c = self.y if self.angle else self.x
            lo = {"middle": c - w / 2, "start": c, "end": c - w}[self.anchor]
            hi = lo + w
        if self.angle:
            return self.x - self.h / 2, lo, self.x + self.h / 2, hi
        return lo, self.y - self.h / 2, hi, self.y + self.h / 2


@dataclass
class Item:
    ref: str
    kind: str                       # ic | connector | passive | port
    segs: list[tuple[float, float, float, float]] = field(default_factory=list)
    arcs: list[tuple] = field(default_factory=list)   # (x1,y1,x2,y2,r,large,sweep)
    arc_boxes: list[tuple] = field(default_factory=list)   # each arc's box, its bulge included
    circles: list[tuple[float, float, float]] = field(default_factory=list)
    pins: list[tuple[float, float, float, float]] = field(default_factory=list)   # body->tip
    texts: list[Text] = field(default_factory=list)
    body: tuple[float, float, float, float] | None = None   # bbox of body shapes
    flag_shape: str = ""                                     # a flag's direction as the sheet draws it: input | output | bidirectional | passive


@dataclass
class Scene:
    title: str
    items: list[Item] = field(default_factory=list)
    wires: list[tuple[str, list[tuple[float, float]]]] = field(default_factory=list)
    texts: list[Text] = field(default_factory=list)
    # from a read sheet: net -> [(wire id, points, end1, end2)], ends
    # ("pin", ref, num, (tip x, y)) | ("port", net) | ("wire", id) | ("open",)
    trace: dict = field(default_factory=dict)
    # from a read sheet: (ref, num) -> tip (x, y) for every placed pin
    tips: dict = field(default_factory=dict)


def arc_points(a) -> list[tuple[float, float]]:
    """The points that bound one symbol arc, in the symbol's own frame:
    its two ends and every quarter-turn of its circle the sweep passes.
    An arc's chord is not its extent: an inductor's bumps stand a radius
    off the line through their ends, and a box from the ends alone was a
    line, so its labels were set on the coil and no check saw the coil."""
    from lcsc2kicad.writers.kicad import _arc_centre
    x1, y1, x2, y2 = a.start_x, a.start_y, a.end_x, a.end_y
    cx, cy, a1, delta = _arc_centre(x1, y1, x2, y2, a.radius, a.large_arc, a.sweep)
    pts = [(x1, y1), (x2, y2)]
    if abs(delta) < 1e-9:
        return pts
    rr = math.hypot(x1 - cx, y1 - cy)
    lo, hi = (a1, a1 + delta) if delta > 0 else (a1 + delta, a1)
    k = math.ceil(lo / (math.pi / 2) - 1e-9)
    while k * math.pi / 2 <= hi + 1e-9:
        t = k * math.pi / 2
        pts.append((cx + rr * math.cos(t), cy + rr * math.sin(t)))
        k += 1
    return pts


def _xf(x, y, X, Y, angle, hflip):
    if hflip:
        x = -x
    c, s = math.cos(angle), math.sin(angle)
    return X + x * c - y * s, Y + x * s + y * c


def body_center(comp, angle, hflip) -> tuple[float, float]:
    """Centre of the symbol's shapes (pins excluded) relative to the part
    origin, in sheet mm after rotation. Marking offsets are measured
    from here, not from the origin."""
    xs, ys = [], []
    sym = comp.symbol
    for r in sym.rectangles:
        xs += [r.x, r.x + r.width]; ys += [r.y, r.y + r.height]
    for ln in sym.lines:
        xs += [ln.x1, ln.x2]; ys += [ln.y1, ln.y2]
    for pl in sym.polylines:
        for x, y in pl.points:
            xs.append(x); ys.append(y)
    for c in sym.circles:
        xs += [c.cx - c.radius, c.cx + c.radius]; ys += [c.cy - c.radius, c.cy + c.radius]
    for a in sym.arcs:
        xs += [a.start_x, a.end_x]; ys += [a.start_y, a.end_y]
    if not xs:
        return 0.0, 0.0
    bx0, bx1 = min(xs) * S, max(xs) * S
    by0, by1 = -max(ys) * S, -min(ys) * S
    corners = [_xf(x, y, 0, 0, angle, hflip) for x in (bx0, bx1) for y in (by0, by1)]
    return (min(c[0] for c in corners) + max(c[0] for c in corners)) / 2, (min(c[1] for c in corners) + max(c[1] for c in corners)) / 2


def _placed_side(orientation: str, angle: float, hflip: bool) -> str:
    """Which sheet side a pin leaves from after flip and rotation."""
    dx, dy = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "up": (0.0, 1.0), "down": (0.0, -1.0)}[orientation]
    if hflip:
        dx = -dx
    c, s = math.cos(angle), math.sin(angle)
    rx, ry = dx * c - dy * s, dx * s + dy * c
    if abs(rx) >= abs(ry):
        return "right" if rx > 0 else "left"
    return "up" if ry > 0 else "down"


UNIT_TEXT_CLEAR = 2.54     # a grid between a supply unit's pin names and its reference


def _bodiless_unit_marks(sym, angle, hflip, text_side: int):
    """A split part's supply unit as filed: two pins on one standing column,
    no body (TL082's U1C, OPA1679's U1E). Its reference over its value stand
    beside the column, level with the gap between the pins' inner ends, their
    near edge a grid clear of the pin names standing on the column. Measured
    off a made-up 20-unit body before, the pair stood wherever that box put
    it, and drafters moved it by hand round after round, 'far', then
    'crammed' (opa2333-input-current-limit). None for anything else;
    SCH_UNIT_TEXT_GRID=0 measures off the made-up body again."""
    if os.environ.get("SCH_UNIT_TEXT_GRID", "1") == "0" or len(sym.pins) != 2:
        return None
    if {_placed_side(p.orientation, angle, hflip) for p in sym.pins} != {"up", "down"}:
        return None
    from .model import _ORIENT
    ends = []
    for p in sym.pins:
        dx, dy = _ORIENT[p.orientation]
        ends.append(_xf((p.x - p.length * dx) * S, -(p.y - p.length * dy) * S, 0, 0, angle, hflip))
    if abs(ends[0][0] - ends[1][0]) > 1e-6:
        return None                              # not one column
    x = ends[0][0]
    cy = (ends[0][1] + ends[1][1]) / 2
    off = PIN_H / 2 + UNIT_TEXT_CLEAR
    if text_side < 0:
        return (x - off, cy + MARK_H * 0.65, "Right"), (x - off, cy - MARK_H * 0.65, "Right")
    return (x + off, cy + MARK_H * 0.65, "Left"), (x + off, cy - MARK_H * 0.65, "Left")


def marking_positions(comp, angle, hflip, text_side: int = 1) -> tuple[tuple[float, float, str], tuple[float, float, str]]:
    """Where RefDes and Value go, relative to the part origin in sheet mm
    (after rotation): beside a vertical two-pin part, above/below anything
    else. Returned as ((x, y, horz), (x, y, horz)); the writer and the
    renderer both use this so the sheet and the SVG agree."""
    xs, ys = [], []
    sym = comp.symbol
    for r in sym.rectangles:
        xs += [r.x, r.x + r.width]; ys += [r.y, r.y + r.height]
    for ln in sym.lines:
        xs += [ln.x1, ln.x2]; ys += [ln.y1, ln.y2]
    for pl in sym.polylines:
        for x, y in pl.points:
            xs.append(x); ys.append(y)
    for c in sym.circles:
        xs += [c.cx - c.radius, c.cx + c.radius]; ys += [c.cy - c.radius, c.cy + c.radius]
    for a in sym.arcs:
        # the bulge, not the chord: a lying inductor's reference was set on its bumps
        for x, y in arc_points(a):
            xs.append(x); ys.append(y)
    unit = _bodiless_unit_marks(sym, angle, hflip, text_side) if not xs else None
    if unit is not None:
        return unit
    if not xs:
        xs, ys = [-10, 10], [-10, 10]
    # local body bbox in mm, Y up
    bx0, bx1 = min(xs) * S, max(xs) * S
    by0, by1 = -max(ys) * S, -min(ys) * S
    corners = [_xf(x, y, 0, 0, angle, hflip) for x in (bx0, bx1) for y in (by0, by1)]
    x0, x1 = min(c[0] for c in corners), max(c[0] for c in corners)
    y0, y1 = min(c[1] for c in corners), max(c[1] for c in corners)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    # a two-pin part stands when its placed pins point up and down; the
    # body's shape says nothing (a lying capacitor's plates are taller
    # than they are wide, and its labels then sat on the wire's approach)
    two_pin_vertical = len(sym.pins) == 2 and {_placed_side(p.orientation, angle, hflip) for p in sym.pins} == {"up", "down"}
    if two_pin_vertical:
        if text_side < 0:
            return (x0 - 0.9, cy + MARK_H * 0.65, "Right"), (x0 - 0.9, cy - MARK_H * 0.65, "Right")
        return (x1 + 0.9, cy + MARK_H * 0.65, "Left"), (x1 + 0.9, cy - MARK_H * 0.65, "Left")
    sides = {_placed_side(p.orientation, angle, hflip) for p in sym.pins}
    placed = [(_placed_side(p.orientation, angle, hflip), _xf(p.x * S, -p.y * S, 0, 0, angle, hflip)) for p in sym.pins]
    # a pin's number sits 1.1 mm beside it: labels on an edge that a
    # sideways pin runs along step past that number
    def edge_lift(ye):
        return 1.3 if any(sd in ("left", "right") and abs(t[1] - ye) < 1.5 for sd, t in placed) else 0.0
    if "up" in sides or "down" in sides:
        # labels go on the first side with no pins: top, bottom, right, left
        if "up" not in sides:
            # over the body the reference stands over the value, as on every other part: nearest
            # the body first, a transistor or an unused buffer read value over reference
            l = edge_lift(y1)
            return (cx, y1 + MARK_H * 2.0 + l, "Center"), (cx, y1 + MARK_H * 0.8 + l, "Center")
        if "down" not in sides:
            l = edge_lift(y0)
            return (cx, y0 - MARK_H * 0.8 - l, "Center"), (cx, y0 - MARK_H * 2.0 - l, "Center")
        # a vertical pin at that edge carries its number 1.1 mm outside it
        edge_pin = lambda xe: any(_placed_side(p.orientation, angle, hflip) in ("up", "down")
                                  and abs(_xf(p.x * S, -p.y * S, 0, 0, angle, hflip)[0] - xe) < 1.5 for p in sym.pins)
        # text_side -1 (`sch edit "text REF left"`) asks for the left first
        if "right" not in sides and not (text_side < 0 and "left" not in sides):
            gap = 2.6 if edge_pin(x1) else 0.9
            return (x1 + gap, cy + MARK_H * 0.65, "Left"), (x1 + gap, cy - MARK_H * 0.65, "Left")
        if "left" not in sides:
            gap = 2.6 if edge_pin(x0) else 0.9
            return (x0 - gap, cy + MARK_H * 0.65, "Right"), (x0 - gap, cy - MARK_H * 0.65, "Right")
        # pins on all four sides: the labels start just right of the top
        # centre. When a top pin stands there too (a 24-pin USB-C's shell pins
        # at cx +- 1.27: Micro J J1) they move to the top-right corner,
        # outside every pin; an op amp with its one supply pin at the centre
        # keeps them, and the wire routes that grew around them (vref's loop)
        # text_side -1 mirrors them to the left of the centre (or the
        # top-left corner): RV2's value sat under the SVF_RES_W flag on its
        # right, and `text RV2 left` printed ok and moved nothing (svf)
        if text_side == 3:
            # under its feedback row (below): the same pair beside the bottom pin
            crowded = any(sd == "down" and t[0] > cx + 0.6 for sd, t in placed)
            # past the bottom pin's number, which stands just right of the pin: at
            # 1.2 the value landed on it (expo-single-supply's "4TLV9152")
            xr = x1 + 1.2 if crowded else cx + 2.8
            return (xr, y0 - MARK_H * 0.8, "Left"), (xr, y0 - MARK_H * 2.0, "Left")
        # KiCad prints a standing pin's number left of it, 1.27 mm tall: ending 2.2 mm off the
        # pin a part number read on into it ('MAX3485ESA+T8', max3485-typical-half-duplex);
        # 2.8 leaves a letter's gap
        past = 2.8 if os.environ.get("SCH_PAST_NUMBER_GAP", "1") != "0" else 2.2
        if text_side == -3:
            # under the body left of the bottom pin, past its number: the fourth spot the
            # chip-text settle tries (kicad_out._settle_chip_text), where a wire runs beside
            # the top pin on both sides and past the bottom pin's right (ina169-offset-divider's
            # VO column, tps74801-typical's C4 and EN)
            crowded = any(sd == "down" and t[0] < cx - 0.6 for sd, t in placed)
            xl = x0 - 1.2 if crowded else cx - past
            return (xl, y0 - MARK_H * 0.8, "Right"), (xl, y0 - MARK_H * 2.0, "Right")
        if text_side < 0:
            crowded = any(sd == "up" and t[0] < cx - 0.6 for sd, t in placed)
            xl = x0 - 1.2 if crowded else cx - 1.2
            if not crowded and os.environ.get("SCH_LEFT_PAST_NUMBER", "1") != "0" and \
                    any(sd == "up" and abs(t[0] - cx) <= 0.6 for sd, t in placed):
                # the top pin at the centre prints its number just left of it: right-justified
                # at 1.2 the part number ended on it (lt3465a-two-led's 'LT3465AES6#TRPBF' on '5')
                xl = cx - past
            return (xl, y1 + MARK_H * 2.0, "Right"), (xl, y1 + MARK_H * 0.8, "Right")
        crowded = any(sd == "up" and t[0] > cx + 0.6 for sd, t in placed)
        if crowded:
            return (x1 + 1.2, y1 + MARK_H * 2.0, "Left"), (x1 + 1.2, y1 + MARK_H * 0.8, "Left")
        return (cx + 1.2, y1 + MARK_H * 2.0, "Left"), (cx + 1.2, y1 + MARK_H * 0.8, "Left")
    # pin numbers sit 1.1 mm beside horizontal pins; keep the markings above/below them
    lift = 1.3 if any(p.orientation in ("left", "right") for p in sym.pins) else 0.0
    # a small part whose pins all leave one side: anchor the text at the
    # pin-side body edge so it grows away from the pins, never over them
    sides = {_placed_side(p.orientation, angle, hflip) for p in sym.pins}
    if sides == {"right"} or sides == {"left"}:
        side = next(iter(sides))
        if side == "right":
            return (x1, y1 + MARK_H * 0.8 + lift, "Right"), (x1, y0 - MARK_H * 0.8 - lift, "Right")
        return (x0, y1 + MARK_H * 0.8 + lift, "Left"), (x0, y0 - MARK_H * 0.8 - lift, "Left")
    if len(sym.pins) == 2 and sides == {"left", "right"} and text_side == -2:
        # before its near end (-2): both right-justified a grid and a half short of the left tip,
        # past a grid of lead and the wire turning there, reference over value. A bridge across
        # an amplifier's gain pins with an input row a grid over it and its own U a row under it
        # (a transformer's secondary into ina821's pins 1 and 4) has no room over or under
        xl = min(t[0] for _sd, t in placed) - 1.5 * 2.54
        py = sum(t[1] for _sd, t in placed) / 2
        return (xl, py + MARK_H * 0.65, "Right"), (xl, py - MARK_H * 0.65, "Right")
    if len(sym.pins) == 2 and sides == {"left", "right"} and text_side in (1, 2, 3) \
            and os.environ.get("SCH_ONE_SIDED_LABELS", "1") != "0":
        # a body drawn to one side of its wire (an inductor's bumps): the
        # side the body leaves bare is the wire's own line, and a label
        # there stood on the wire. Both labels stand over it, reference
        # over value, as a resistor's split pair clears its body: measured
        # from the wire by the body's own height, on whichever side it bulges
        py = sum(t[1] for _sd, t in placed) / 2
        up, down = y1 - py, py - y0
        if min(up, down) < 0.3 and max(up, down) > 0.3:
            e = max(up, down) + lift
            if text_side == 3:
                return (cx, py - e - MARK_H * 0.8, "Center"), (cx, py - e - MARK_H * 2.0, "Center")
            return (cx, py + e + MARK_H * 2.0, "Center"), (cx, py + e + MARK_H * 0.8, "Center")
    if len(sym.pins) == 2 and sides == {"left", "right"} and text_side in (2, 3):
        # a lying two-pin part's labels both over it (2) or both under it
        # (3), reference nearest the body: chosen by kicad_out._clear_side
        # when a row runs between the default pair (codec C7 and C8)
        if text_side == 3:
            return (cx, y0 - MARK_H * 0.8 - lift, "Center"), (cx, y0 - MARK_H * 2.0 - lift, "Center")
        if os.environ.get("SCH_OVER_REF_TOP", "1") != "0":
            # over the body the reference stands over the value, as on every
            # other part: nearest the body first read "100Ω / R1" over
            # sit9367-lvds-dc-single's bridge (round 2 asked them swapped)
            return (cx, y1 + MARK_H * 2.0 + lift, "Center"), (cx, y1 + MARK_H * 0.8 + lift, "Center")
        return (cx, y1 + MARK_H * 0.8 + lift, "Center"), (cx, y1 + MARK_H * 2.0 + lift, "Center")
    if text_side == 2 and sides == {"left", "right"} and len(sym.pins) > 2:
        # a tact switch at the top of a chain to its rail (pinblocks stack): reference over
        # value, both over the body, so nothing stands between it and the part under it
        return (cx, y1 + MARK_H * 2.0 + lift, "Center"), (cx, y1 + MARK_H * 0.8 + lift, "Center")
    if text_side == 3 and sides == {"left", "right"}:
        # an amplifier hanging under its feedback row: the row's part
        # stands over the body with its own value under it, and a reference
        # over the body read as a third line of that part's text ("2.2nF /
        # 50V / U2A"). Reference over value, both under the body, as an OTA's
        return (cx, y0 - MARK_H * 0.8 - lift, "Center"), (cx, y0 - MARK_H * 2.0 - lift, "Center")
    return (cx, y1 + MARK_H * 0.8 + lift, "Center"), (cx, y0 - MARK_H * 0.8 - lift, "Center")


def rating_positions(comp, angle, hflip, text_side: int = 1, lift: bool = False):
    """Reference, value and a third line, the rating: one line past the
    value, on the side away from the reference. Beside a body, where
    reference and value centre on it, the three lines centre on it
    instead. Three (x, y, horz) the way `marking_positions` gives two.
    `lift` (a part number under its value, pn=under): over or under a
    body, where the third line would land on the body, reference and
    value step a line away from it and the third line takes the value's
    spot, so the stack reads reference, value, part number off the body."""
    (rx, ry, rh), (vx, vy, vh) = marking_positions(comp, angle, hflip, text_side)
    d = vy - ry
    apart = abs(d) > MARK_H * 1.5             # value and reference on opposite sides of the body
    if apart:
        d = math.copysign(MARK_H * 1.3, d)
    if rh == vh and rh in ("Left", "Right") and not apart \
            and abs((ry + vy) / 2 - body_center(comp, angle, hflip)[1]) < 1e-6:
        # reference and value beside the body, centred on it: the three lines centre on it.
        # A turned connector's reference and value stand at its two ends, centred on it too;
        # there the third line goes past the value and the two stay off the body
        ry, vy = ry - d / 2, vy - d / 2
    elif lift and abs(vy - ry) <= MARK_H * 1.5 and _toward_body(comp, angle, hflip, vy, d):
        return (rx, ry - d, rh), (vx, vy - d, vh), (vx, vy, vh)
    cy = body_center(comp, angle, hflip)[1]
    if (rh == vh == "Center" and 0 < d <= MARK_H * 1.5 and 0 < ry - cy < vy - cy
            and os.environ.get("SCH_OVER_STACK", "1") != "0"):
        # both over the body, reference nearest (text_side 2): a third line stacked on past the
        # value read bottom up, "need / NO PART / Y1" (ds1302's crystal); three lines read top
        # down instead, reference, value, then the third line nearest the body
        return (rx, vy + d, rh), (vx, vy, vh), (vx, ry, vh)
    if (rh == vh == "Center" and -MARK_H * 1.5 <= d < 0 and 0 < vy - cy < ry - cy and text_side == 2
            and os.environ.get("SCH_OVER_STACK", "1") != "0"):
        # both over a lying two-pin body, reference on top: a third line goes
        # nearest the body and the two step up a line, reading top down
        return (rx, ry - d, rh), (vx, vy - d, vh), (vx, vy, vh)
    return (rx, ry, rh), (vx, vy, vh), (vx, vy + d, vh)


def _toward_body(comp, angle, hflip, vy, d) -> bool:
    """The line past the value at `vy` (a step `d`) heads into the body's height."""
    cy = body_center(comp, angle, hflip)[1]
    return (cy - vy) * d > 0


def _box(s: str, x: float, y: float, horz: str):
    x0, x1 = text_span(s, x, horz)
    return (x0, y - MARK_H / 2, x1, y + MARK_H / 2)


def rating_placed(layout, part, pl, text_side: int, _cache: dict | None = None):
    """`rating_positions` for a part on a routed sheet. A wire through the
    rating's own line puts it after the value on the value's line ("22nF
    50V"), else one line past the reference on the far side, whichever is
    clear first; when none is, the third line stands. The charge-pump cap
    of the DRV8876 block has a drawn loop one line under its value and a
    wire just past it: its rating goes over the reference. Another
    part's body or markings, or a port, count as a wire does. A value
    justified toward the body has no room after it."""
    r, v, g = rating_positions(part.comp, pl.angle, pl.hflip, text_side)
    # a NO PART need reads under "NO PART" as a part number reads under its value: stepped off
    # the body, never run on after it ("NO PART1.8 V window detector", tps3702-soc-rails' U2)
    need = bool(getattr(part, "note", "")) and not getattr(part, "rating", "") \
        and os.environ.get("SCH_NEED_UNDER", "1") != "0"
    if getattr(part, "pn_line", "") or (need and part.kind == "ic"):
        lifted = rating_positions(part.comp, pl.angle, pl.hflip, text_side, lift=True)
        if lifted != (r, v, g):
            return lifted                    # reference, value, part number, stepped off the body
    # `_cache` is one caller's, for one unchanged layout (scene_from_layout asks for every rated
    # part in turn): the wires' segments and every other part's and port's boxes are the same for
    # each, and building them again per part made a 245-part sheet six seconds a scene, ten scenes
    # a spot tried (quick-quack-1ch, 12/27: two minutes to place one new part)
    c = _cache if _cache is not None else {}
    if "segs" not in c:
        c["segs"] = [(a[0], a[1], b[0], b[1]) for w in getattr(layout, "wires", None) or []
                     for a, b in zip(w.points, w.points[1:])]
    segs = c["segs"]
    # every other part's body, pins and markings, and this part's own body
    # and markings: a drawn block's geometry is fixed by its pin sheet, and
    # C1's 630V landed on D1's refdes there (series-past-series)
    from .place import part_item
    if "others" not in c:
        c["others"] = {ref: item_rects(part_item(layout, ref), pad=0.0) for ref in layout.placements}
        c["ports"] = [q for po in getattr(layout, "ports", None) or [] for q in item_rects(port_item(po), pad=0.0)]
    rects = []
    for ref in layout.placements:
        if ref != part.ref:
            rects += c["others"][ref]
            continue
        it = part_item(layout, ref)
        if ref == part.ref:
            # its own reference and value stand where this call puts them, not where the
            # placement's present side drew them: trying ref2033-noise-test's C3 over its
            # body, the need met C3's own labels still under it and went to the top line
            own = {part.line2} if os.environ.get("SCH_RATING_OWN_SIDE", "1") == "0" else \
                {part.line2, part.base_ref or part.ref, part.text}
            it.texts = [t for t in it.texts if t.s not in own]
        rects += item_rects(it, pad=0.0)
    rects += c["ports"]

    def hits(s, spot):
        box = _box(s, pl.x + spot[0], pl.y + spot[1], spot[2])
        return any(_seg_hits_box(sg, box, pad=0.2) for sg in segs) \
            or any(q[0] < box[2] and box[0] < q[2] and q[1] < box[3] and box[1] < q[3] for q in rects)

    if not hits(part.line2, g):
        return r, v, g
    w = text_w(part.text)
    tries = [] if v[2] == "Right" or need else [(v[0] + (w / 2 if v[2] == "Center" else w) + MARK_W * 0.8, v[1], "Left")]
    tries.append((r[0], r[1] - (g[1] - v[1]), r[2]))
    return r, v, next((t for t in tries if not hits(part.line2, t)), g)


def kicad_plain(s: str) -> str:
    """A KiCad text as KiCad prints it, its markup read: C_{h} is C with a
    subscript h, V^{2} a superscript, ~{RESET} an overbar. The tile printed
    the braces (LF398's hold capacitor pin, C_{h}), so its text ran long and
    read as nothing a datasheet prints. The marks go; the letters stay."""
    if "{" not in s or os.environ.get("SCH_KICAD_MARKUP", "1") == "0":
        return s
    prev = None
    while prev != s:
        prev, s = s, re.sub(r"[_^~]\{([^{}]*)\}", r"\1", s)
    return s


def item_from_symbol(ref, kind, comp, X, Y, angle, hflip, value="", show_pin_names=True, text_side: int = 1,
                     rating: str = "", lift: bool = False, pin_text: dict | None = None) -> Item:
    """`pin_text` is the part's own switch (`sch edit "numbers Q2 off"`,
    `names Q2 off`): {"numbers": bool, "names": bool}, each word present
    only when said. The KiCad writer turns the part's entry by it, so the
    tile and the overlap report honour it too: before, they printed a
    triac's A1 over its A2 after both were hidden (moc3023m-basic)."""
    sym = comp.symbol
    said = pin_text or {}
    names_on = said.get("names", kind != "passive")
    numbers_on = said.get("numbers", kind != "passive")
    it = Item(ref=ref, kind=kind)
    T = lambda x, y: _xf(x * S, -y * S, X, Y, angle, hflip)
    xs, ys = [], []
    def seg(x1, y1, x2, y2):
        a, b = T(x1, y1), T(x2, y2)
        it.segs.append((a[0], a[1], b[0], b[1]))
        xs.extend([a[0], b[0]]); ys.extend([a[1], b[1]])
    for r in sym.rectangles:
        seg(r.x, r.y, r.x + r.width, r.y); seg(r.x + r.width, r.y, r.x + r.width, r.y + r.height)
        seg(r.x + r.width, r.y + r.height, r.x, r.y + r.height); seg(r.x, r.y + r.height, r.x, r.y)
    for ln in sym.lines:
        seg(ln.x1, ln.y1, ln.x2, ln.y2)
    for pl in sym.polylines:
        for (x1, y1), (x2, y2) in zip(pl.points, pl.points[1:]):
            seg(x1, y1, x2, y2)
    for c in sym.circles:
        cx, cy = T(c.cx, c.cy)
        it.circles.append((cx, cy, c.radius * S)); xs += [cx - c.radius * S, cx + c.radius * S]; ys += [cy - c.radius * S, cy + c.radius * S]
    for a in sym.arcs:
        p1, p2 = T(a.start_x, a.start_y), T(a.end_x, a.end_y)
        sweep = a.sweep if not hflip else not a.sweep
        it.arcs.append((p1[0], p1[1], p2[0], p2[1], a.radius * S, a.large_arc, sweep))
        bp = [T(x, y) for x, y in arc_points(a)]
        bx, by = [q[0] for q in bp], [q[1] for q in bp]
        it.arc_boxes.append((min(bx), min(by), max(bx), max(by)))
        xs += bx; ys += by
    if xs:
        it.body = (min(xs), min(ys), max(xs), max(ys))
    # the symbol's own words (a MOSFET's NMOS, an op amp's unit number):
    # KiCad draws them, 1.27 mm tall, centred, level or standing with the
    # part as its text always reads; the writer leaves their size and
    # angle behind, so this does too (never drawn here before)
    stand = abs(math.sin(angle)) > 0.5
    for t in getattr(sym, "text", None) or []:
        tx, ty = T(t.x, t.y)
        it.texts.append(Text(t.text, tx, ty, SYM_TEXT_H, "middle", ref, 90.0 if stand else 0.0))
    from .model import _ORIENT
    for p in sym.pins:
        if p.is_hidden and kind != "port":
            continue                             # never drawn: a pot's frame lugs
        dx, dy = _ORIENT[p.orientation]
        tip, body = T(p.x, p.y), T(p.x - p.length * dx, p.y - p.length * dy)
        it.pins.append((body[0], body[1], tip[0], tip[1]))
        if show_pin_names and (names_on or numbers_on):
            # name just inside the body end, number just outside beside the pin.
            # A pin that stands carries both along itself, reading up, as KiCad
            # draws them: level, two names a grid apart on one edge were drawn
            # one over the other ("VSSGND" on an analog switch's supply unit,
            # and 116 more parts of the public library). The sheet
            # itself was right -- KiCad turns the text -- so what was wrong was
            # the tile, the collision report and the room the placer keeps
            ux, uy = (tip[0] - body[0]), (tip[1] - body[1])
            L = math.hypot(ux, uy) or 1.0
            ux, uy = ux / L, uy / L
            stands = abs(ux) <= 0.5
            turn = 90.0 if stands else 0.0
            if names_on and p.name != p.number and not p.is_hidden and getattr(p, "show_name", True):
                nx, ny = body[0] - ux * 0.8, body[1] - uy * 0.8
                # reading up, the name runs away from the tip: a pin pointing
                # down starts at the body end, one pointing up ends there
                anchor = ("start" if uy < 0 else "end") if stands else ("end" if ux > 0.5 else "start")
                it.texts.append(Text(kicad_plain(p.name), nx, ny, PIN_H, anchor, ref, turn))
            mx, my = (body[0] + tip[0]) / 2 - uy * 1.1, (body[1] + tip[1]) / 2 + ux * 1.1
            if numbers_on:
                it.texts.append(Text(p.number, mx, my, PIN_H * 0.85 * ((getattr(p, "number_size", None) or 1.27) / 1.27), "middle", ref, turn))
    if kind != "port":
        A = {"Center": "middle", "Left": "start", "Right": "end"}
        if value and rating:
            (rx, ry, rh), (vx, vy, vh), (gx, gy, gh) = rating_positions(comp, angle, hflip, text_side, lift=lift)
            it.texts.append(Text(rating, X + gx, Y + gy, MARK_H, A[gh], ref))
        else:
            (rx, ry, rh), (vx, vy, vh) = marking_positions(comp, angle, hflip, text_side)
        it.texts.append(Text(ref, X + rx, Y + ry, MARK_H, A[rh], ref))
        if value:
            it.texts.append(Text(value, X + vx, Y + vy, MARK_H, A[vh], ref))
    return it


def item_bbox(it: Item, pad: float = 0.0) -> tuple[float, float, float, float]:
    """Everything the item draws: body, pins, and all its text."""
    xs, ys = [], []
    for x1, y1, x2, y2 in it.segs:
        xs += [x1, x2]; ys += [y1, y2]
    for bx, by, tx, ty in it.pins:
        xs += [bx, tx]; ys += [by, ty]
    for cx, cy, r in it.circles:
        xs += [cx - r, cx + r]; ys += [cy - r, cy + r]
    for b in it.arc_boxes:
        xs += [b[0], b[2]]; ys += [b[1], b[3]]
    for t in it.texts:
        b = t.bbox(); xs += [b[0], b[2]]; ys += [b[1], b[3]]
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def body_groups(it: Item) -> list[list[float]]:
    """The body strokes as boxes, one per connected group: a stacked
    multi-unit symbol is one box per unit, not one around both. Strokes
    closer than 2.6 mm belong to one body (capacitor plates, a diode's
    bar); units sit further apart."""
    segs = list(it.segs)
    # an arc joins the strokes its ends meet and its box is its bulge's: an
    # inductor drawn in arcs alone had no body here, and text-clear read
    # every label against nothing
    n_segs = len(segs)
    segs += [(a[0], a[1], a[2], a[3]) for a in it.arcs]
    parent = list(range(len(segs)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    ends = {}
    for i, (x1, y1, x2, y2) in enumerate(segs):
        for pt in ((round(x1, 2), round(y1, 2)), (round(x2, 2), round(y2, 2))):
            if pt in ends:
                parent[find(i)] = find(ends[pt])
            else:
                ends[pt] = i
    groups: dict[int, list] = {}
    for i in range(len(segs)):
        groups.setdefault(find(i), []).append(i)
    boxes = []
    def box(i):
        if i >= n_segs and len(it.arc_boxes) == len(it.arcs):
            return it.arc_boxes[i - n_segs]
        sg = segs[i]
        return (min(sg[0], sg[2]), min(sg[1], sg[3]), max(sg[0], sg[2]), max(sg[1], sg[3]))
    for g in groups.values():
        bs = [box(i) for i in g]
        boxes.append([min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)])
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a[0] < b[2] + 2.6 and b[0] < a[2] + 2.6 and a[1] < b[3] + 2.6 and b[1] < a[3] + 2.6:
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    boxes.pop(j); merged = True
                    break
            if merged:
                break
    return boxes


def item_rects(it: Item, pad: float = 0.0, texts: bool = True) -> list[tuple[float, float, float, float]]:
    """What the item occupies, piece by piece: each body group, each
    pin, each text (unless `texts` is False; `item_text_rects` alone)."""
    out = [(b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad) for b in body_groups(it)]
    for cx, cy, r in it.circles:
        out.append((cx - r - pad, cy - r - pad, cx + r + pad, cy + r + pad))
    for i, a in enumerate(it.arcs):
        b = it.arc_boxes[i] if len(it.arc_boxes) == len(it.arcs) else (min(a[0], a[2]), min(a[1], a[3]), max(a[0], a[2]), max(a[1], a[3]))
        out.append((b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad))
    for bx, by, tx, ty in it.pins:
        out.append((min(bx, tx) - 0.3, min(by, ty) - 0.3, max(bx, tx) + 0.3, max(by, ty) + 0.3))
    if texts:
        out += item_text_rects(it)
    return out


def item_text_rects(it: Item, legacy: bool = False) -> list[tuple[float, float, float, float]]:
    """Each text's box and a 0.2 mm margin. `legacy`: measured at 1.05 mm a
    character from the anchor, as the house's rows were spaced by (text-clear)."""
    out = []
    for t in it.texts:
        b = t.bbox(legacy)
        out.append((b[0] - 0.2, b[1] - 0.2, b[2] + 0.2, b[3] + 0.2))
    return out


def port_item(po, reference: str = "") -> Item:
    from .ports import port_symbol
    from .place import ground_name_hidden
    # a net flag is drawn for its angle and placed unrotated: the box
    # stays horizontal, the pin arrives from whichever side
    reference = reference or getattr(po, "reference", "")
    if reference and po.kind in ("vcc", "gnd"):
        reference = "up" if po.kind == "vcc" else "down"       # the port's own way: a reference faced up at one pin
    comp = port_symbol(po.kind, po.net, po.angle, reference)
    it = item_from_symbol(po.id, "port", comp, po.x, po.y, 0.0 if po.kind in ("net", "label") else po.angle, False, show_pin_names=False)
    it.port_kind, it.net = po.kind, po.net
    if po.kind == "label":
        from .ports import LABEL_H, label_text
        tx, ty, anchor, ang = label_text(po.net, po.angle)
        it.texts.append(Text(po.net, po.x + tx, po.y + ty, LABEL_H, anchor, po.id, ang))
    elif po.kind != "gnd" or not ground_name_hidden(po.net):     # GND's shape is its name; GND1, AGND, VREF drawn as ground are not
        ox, oy, horz = port_name_pos(po, reference)
        # a flag whose pin runs up or down is drawn as a standing box, and
        # its name stands with it. Written flat it ran six millimetres out
        # of a two-millimetre-wide box: three of the four overlaps in the
        # placer's own drawings were that, and the tile a drafter judges
        # drew it flat too, which KiCad never does
        ang = 0.0
        if po.kind == "net":
            from .ports import flag_body
            ang = 90.0 if flag_body(po.angle)[0] == 0 else 0.0
        it.texts.append(Text(po.net, po.x + ox, po.y + oy, MARK_H,
                             {"Center": "middle", "Left": "start", "Right": "end"}[horz], po.id, ang))
    return it


def port_name_pos(po, reference: str = "") -> tuple[float, float, str]:
    """Name position relative to the port origin (sheet mm) and anchor:
    inside a flag's box; beyond a standing supply bar, above a lying one."""
    from .ports import BODY_DIR, name_offset_mm
    if po.kind == "net":
        return name_offset_mm(po.kind, po.net, po.angle)
    ox, oy, horz = name_offset_mm(po.kind, po.net, reference=reference)
    rx, ry = _xf(ox, oy, 0, 0, po.angle, False)
    d0 = BODY_DIR[po.kind]
    c, sn = math.cos(po.angle), math.sin(po.angle)
    bx, by = d0[0] * c - d0[1] * sn, d0[0] * sn + d0[1] * c      # where the body points
    if abs(by) >= 0.5:
        return rx, ry, "Center"          # bar stands upright: name beyond it
    return bx * 2.6, 2.9, "Center"       # bar lies sideways: name above it


def part_pin_text(layout, ref) -> dict:
    """The part's pin text switch from the circuit file's `numbers REF off`
    line and `sch edit "numbers REF off"` (the edit over the line), keyed
    by the part's base ref (every unit of U1 shares U1's)."""
    part = layout.circuit.parts[ref]
    key = getattr(part, "base_ref", None) or ref
    return {**((getattr(layout.circuit, "pin_text", None) or {}).get(key) or {}),
            **((getattr(layout, "pin_text", None) or {}).get(key) or {})}


def scene_from_layout(layout) -> Scene:
    """The routed layout as the KiCad writer will draw it. A net flag
    stands where the writer anchors it and points the way the writer
    turns it -- away from the wire that reaches it, on a stub when that
    wire runs on (kicad_out._port_anchor) -- not the way its port record
    says. Built from the record, C1.1's pinned ISENSE flag on highside-out
    stood up through the DIAG flag, and `where` scored every spot against
    an overlap the sheet never had."""
    import copy, math
    from .kicad_out import _port_anchor
    sc = Scene(title=layout.circuit.title)
    rc: dict = {}                                # rating_placed's boxes, built once for this layout
    for ref, pl in layout.placements.items():
        part = layout.circuit.parts[ref]
        it = item_from_symbol(ref, part.kind, part.comp, pl.x, pl.y, pl.angle, pl.hflip, part.text,
                              text_side=pl.text_side, rating=part.line2, lift=bool(part.pn_line),
                              pin_text=part_pin_text(layout, ref))
        if part.line2 and part.text:
            gx, gy, gh = rating_placed(layout, part, pl, pl.text_side, rc)[2]
            t = next(t for t in it.texts if t.s == part.line2)
            t.x, t.y, t.anchor = pl.x + gx, pl.y + gy, {"Center": "middle", "Left": "start", "Right": "end"}[gh]
        sc.items.append(it)
    stubs: list = []
    from .ports import as_flag
    for po in layout.ports:
        po = as_flag(po, layout.circuit)         # a flagged terminal drawn as a rail wears its flag
        if po.kind == "net":
            ax, ay, (bx, by) = _port_anchor(layout, po, stubs)
            po = copy.copy(po)
            po.x, po.y, po.angle = ax, ay, math.atan2(by, bx)
        sc.items.append(port_item(po))
    for w in layout.wires:
        sc.wires.append((w.net, list(w.points)))
    by_xy = {(round(po.x, 3), round(po.y, 3)): po.net for po in layout.ports}
    for a, b in stubs:
        sc.wires.append((by_xy.get((round(a[0], 3), round(a[1], 3)), ""), [a, b]))
    return sc


# --- collision report ------------------------------------------------------

def _overlap(a, b, pad=0.0):
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def _seg_hits_box(seg, box, pad=0.2):
    x1, y1, x2, y2 = seg
    bx0, by0, bx1, by1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    # axis-aligned segments only (wires are Manhattan)
    if abs(y1 - y2) < 1e-6:
        return by0 <= y1 <= by1 and min(x1, x2) < bx1 and max(x1, x2) > bx0
    if abs(x1 - x2) < 1e-6:
        return bx0 <= x1 <= bx1 and min(y1, y2) < by1 and max(y1, y2) > by0
    return False


def _piled(a: Text, b: Text) -> bool:
    """Two texts of one part past sitting close and into each other.

    A pin's name and its number are drawn a hair apart on purpose, and
    the character-width model is good to about a millimetre, so a small
    overlap says nothing: J1's `GND` runs 0.06 mm into `A1B12` on two
    blocks and a drafter can see it, which is a rendering question and
    not a defect. A third of a character in both axes is past that."""
    ax, ay = a.bbox(), b.bbox()
    over_x = min(ax[2], ay[2]) - max(ax[0], ay[0])
    over_y = min(ax[3], ay[3]) - max(ax[1], ay[1])
    return over_x > PIN_W / 3 and over_y > PIN_H / 3


def collisions(sc: Scene) -> list[str]:
    out = []
    texts = [t for it in sc.items for t in it.texts] + sc.texts
    # each text's box once: asked for inside these loops it was worked out again for every
    # pair, 29 million times on a 564-part sheet. A text met twice is one object, one box
    box_of = {id(t): t.bbox() for t in texts}
    for i, a in enumerate(texts):
        abox = box_of[id(a)]
        for b in texts[i + 1:]:
            if a.owner == b.owner and a.h < MARK_H and b.h < MARK_H and not _piled(a, b):
                continue        # pin name/number pairs on one part sit close by design
            if _overlap(abox, box_of[id(b)]):
                out.append(f"text '{a.s}' ({a.owner}) overlaps text '{b.s}' ({b.owner})")
    bodies = [(it.ref, b) for it in sc.items if it.body for b in body_groups(it)]
    for t in texts:
        tbox = box_of[id(t)]
        for ref, box in bodies:
            if ref != t.owner and _overlap(tbox, box):
                out.append(f"text '{t.s}' ({t.owner}) sits on {ref}")
    for it in sc.items:
        if it.kind != "port":
            continue
        for t in it.texts:
            if any(_seg_hits_box(sg, box_of[id(t)], pad=0.0) for sg in it.segs + it.pins):
                out.append(f"port {it.ref} name '{t.s}' sits on its own symbol")
    for i, (ra, ba) in enumerate(bodies):
        for rb, bb in bodies[i + 1:]:
            if _overlap(ba, bb):
                out.append(f"{ra} overlaps {rb}")
    for net, pts in sc.wires:
        for p, q in zip(pts, pts[1:]):
            seg = (p[0], p[1], q[0], q[1])
            for ref, box in bodies:
                if _seg_hits_box(seg, box) and not _touches_pin(seg, sc, ref):
                    out.append(f"wire {net} crosses {ref}")
            for t in texts:
                if _seg_hits_box(seg, box_of[id(t)], pad=0.0):
                    out.append(f"wire {net} runs through text '{t.s}' ({t.owner})")
    for it in sc.items:
        for seg in it.pins:
            for t in texts:
                if t.h >= MARK_H and _seg_hits_box(seg, box_of[id(t)], pad=0.0):
                    out.append(f"pin of {it.ref} runs through text '{t.s}' ({t.owner})")
    seen, dedup = set(), []
    for o in out:
        if o not in seen:
            seen.add(o); dedup.append(o)
    return dedup


def _touches_pin(seg, sc, ref):
    """True when the segment merely ends on one of this part's pin tips and
    does not run along the part otherwise."""
    for it in sc.items:
        if it.ref != ref:
            continue
        for bx, by, tx, ty in it.pins:
            for (x, y), (ox, oy) in (((seg[0], seg[1]), (seg[2], seg[3])), ((seg[2], seg[3]), (seg[0], seg[1]))):
                if abs(x - tx) < 1e-3 and abs(y - ty) < 1e-3:
                    # leaving the tip along the pin's own axis away from the body is fine
                    ax, ay = tx - bx, ty - by
                    if (ox - x) * ax + (oy - y) * ay >= -1e-6 and abs((ox - x) * ay - (oy - y) * ax) < 1e-3:
                        return True
                    # leaving perpendicular to the pin is fine too (a T at the tip)
                    if abs((ox - x) * ax + (oy - y) * ay) < 1e-6:
                        return True
    return False
