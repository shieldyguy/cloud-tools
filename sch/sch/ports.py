# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""One-pin net port symbols, drawn in symbol units (Y down) so the same
writer path handles them. The pin tip is at the origin; the body extends
away from it: up for VCC, down for GND, and for a net flag whichever way
`angle` says — a flag's box never rotates (a box is not directional
), so the four orientations are four drawings of a horizontal
box, the pin arriving from a different side of it each time.
"""
from __future__ import annotations

from lcsc2kicad.part import ComponentData, Footprint, Line, Pad, Pin, Symbol


# which way a port's body points from its pin tip, before rotation
BODY_DIR = {"vcc": (0.0, 1.0), "gnd": (0.0, -1.0), "net": (1.0, 0.0), "label": (1.0, 0.0)}

# a label, KiCad's local label: text on the wire at its anchor, no box,
# no pin (model our net labels on KiCad's). Text 1.27 high,
# its bottom 0.35 above the wire, running from the anchor the way the
# body points; on a vertical wire it runs along the wire, beside it.
LABEL_H = 1.27
LABEL_GAP = 0.3         # mm from the anchor to the first letter
LABEL_LIFT = 0.35       # mm from the wire to the text's bottom edge


def _pad():
    return Footprint(name="NONE", pads=[Pad(number="1", x=0.0, y=0.0, width=6.0, height=6.0,
                                            shape="circle", hole_diameter=3.5, layer="tht")])


def flag_body(angle: float) -> tuple[int, int]:
    """Which way a net flag's pin points from its tip, from the port's
    angle: (1,0) right, (0,1) up, (-1,0) left, (0,-1) down."""
    import math
    return axis(math.cos(angle), math.sin(angle))


def as_flag(po, circuit):
    """A rail symbol on a flagged terminal the file keeps off the `power` line
    (circuit.flag_rails: an LDO's IN that a `bypass` line decouples) is drawn as
    that terminal's flag, standing where the symbol stands and pointing the way
    it points: a copy of the port as a flag. Any other port is itself. The
    layout keeps the symbol, so the placer and the checker read a rail."""
    import copy
    import math
    if getattr(po, "kind", "") != "vcc" or po.net not in (getattr(circuit, "flag_rails", None) or ()):
        return po
    q = copy.copy(po)
    q.kind = "net"
    q.angle = math.atan2(math.cos(po.angle), -math.sin(po.angle))      # the symbol's body direction
    return q


def axis(dx: float, dy: float) -> tuple[int, int]:
    """A direction as one of the four. Rounding each axis on its own gives
    (1,1) for anything diagonal, and a label has no such rotation: a
    port on a diagonal wire crashed the KiCad writer. Ties go horizontal, the way a label reads."""
    return (0, 1 if dy > 0 else -1) if abs(dy) > abs(dx) else (1 if dx >= 0 else -1, 0)


def _flag_box(net: str, body: tuple[int, int]):
    """The pin and the box for a flag whose pin runs from the tip in
    `body`. Symbol units, Y down. Returns (pin, box corners, box centre).
    The body starts at the anchor and ends in a point, 5.9 units of text
    per letter plus the arrow, as KiCad's global label draws."""
    bx, by = body[0], -body[1]                     # to Y down
    w = 6 * max(len(net), 1) + 8                   # text and the pointed end
    if bx:
        orient = "left" if bx > 0 else "right"
        x0, x1 = (0, w) if bx > 0 else (-w, 0)
        y0, y1 = -4, 4
        tip_x = x1 if bx > 0 else x0
        base_x = x0 if bx > 0 else x1
        pts = [(base_x, y0), (tip_x - 4 * bx, y0), (tip_x, 0), (tip_x - 4 * bx, y1), (base_x, y1), (base_x, y0)]
    else:
        orient = "down" if by < 0 else "up"
        x0, x1 = -4, 4
        y0, y1 = (-w, 0) if by < 0 else (0, w)
        tip_y = y0 if by < 0 else y1
        base_y = y1 if by < 0 else y0
        pts = [(x0, base_y), (x0, tip_y + 4 * (1 if by < 0 else -1)), (0, tip_y), (x1, tip_y + 4 * (1 if by < 0 else -1)), (x1, base_y), (x0, base_y)]
    pin = Pin(number="1", name=net, x=0, y=0, length=0, orientation=orient,
              electrical_type="passive", is_hidden=True)
    return pin, pts, ((x0 + x1) / 2, (y0 + y1) / 2)


def flag_box_grids(net: str) -> float:
    """How far a net flag's box reaches from its tip, in grids: the
    text and the pointed end, as `_flag_box` draws it."""
    _, pts, _ = _flag_box(net, (1, 0))
    xs = [x for x, _ in pts]
    return (max(xs) - min(xs)) / 10


def port_symbol(kind: str, net: str, angle: float = 0.0, reference: str = "") -> ComponentData:
    if reference:
        # a reference: an open triangle off the pin, pointing the way the
        # net stands, so V/2 never reads as GND or a rail as a plain bar
        s = 1 if reference == "down" else -1
        sym = Symbol(pins=[Pin(number="1", name=net, x=0, y=0, length=10, orientation="up" if s > 0 else "down",
                               electrical_type="passive", is_hidden=True)],
                     lines=[Line(x1=-6, y1=10 * s, x2=6, y2=10 * s), Line(x1=6, y1=10 * s, x2=0, y2=17 * s),
                            Line(x1=0, y1=17 * s, x2=-6, y2=10 * s)])
    elif kind == "vcc":
        sym = Symbol(pins=[Pin(number="1", name=net, x=0, y=0, length=10, orientation="down",
                               electrical_type="passive", is_hidden=True)],
                     lines=[Line(x1=-6, y1=-10, x2=6, y2=-10)])
    elif kind == "gnd":
        sym = Symbol(pins=[Pin(number="1", name=net, x=0, y=0, length=10, orientation="up",
                               electrical_type="passive", is_hidden=True)],
                     lines=[Line(x1=-6, y1=10, x2=6, y2=10), Line(x1=-4, y1=13, x2=4, y2=13),
                            Line(x1=-2, y1=16, x2=2, y2=16)])
    elif kind == "label":
        bx, by = flag_body(angle)
        orient = {(1, 0): "left", (-1, 0): "right", (0, 1): "down", (0, -1): "up"}[(bx, by)]   # body -> tip
        sym = Symbol(pins=[Pin(number="1", name=net, x=0, y=0, length=0, orientation=orient,
                               electrical_type="passive", is_hidden=True)])
    else:
        # a plain box: the net is not directional, and a pointed flag
        # read as if it were. Wide enough for the name, one two-point
        # line per side.
        pin, pts, _ = _flag_box(net, flag_body(angle))
        sym = Symbol(pins=[pin], lines=[Line(x1=a[0], y1=a[1], x2=b[0], y2=b[1]) for a, b in zip(pts, pts[1:])])
    return ComponentData(lcsc_id="", manufacturer="", mpn=net, description=f"net port {kind}",
                         package="", ref_des="PORT", value="", symbol=sym, footprint=_pad())


def label_text(net: str, angle: float) -> tuple[float, float, str, float]:
    """A label's text relative to its anchor (mm, Y up): (x, y of the
    text's centre line, anchor, rotation). Horizontal: from the anchor
    outward, lifted above the wire. Vertical: along the wire, to its
    left, reading upward."""
    bx, by = flag_body(angle)
    if bx:
        return LABEL_GAP * bx, LABEL_LIFT + LABEL_H / 2, ("start" if bx > 0 else "end"), 0.0
    return -(LABEL_LIFT + LABEL_H / 2), LABEL_GAP * by, ("start" if by > 0 else "end"), 90.0


def name_offset_mm(kind: str, net: str, angle: float = 0.0, reference: str = "") -> tuple[float, float, str]:
    """Where the net name text sits relative to the port origin (mm, Y up),
    and its horizontal anchor: inside the box for a flag, whichever way
    its pin runs."""
    if kind == "label":
        x, y, a, _ = label_text(net, angle)
        return x, y, {"start": "Left", "end": "Right"}[a]
    if kind == "vcc":
        # a reference standing up is a triangle, taller than a rail's bar: its name clears the point
        return 0.0, (5.6 if reference else 3.9), "Center"
    if kind == "gnd":
        return 0.0, -5.6, "Center"
    _, _, (cx, cy) = _flag_box(net, flag_body(angle))
    return cx * 0.254, -cy * 0.254, "Center"
