# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A board as Python objects, everything in mm.

The frame is a plain math frame: Y up, Angle CCW. Footprint-to-board
transform, applied to every pad and shape point: mirror X for a
Bottom-side component, rotate CCW by the component Angle, translate to
the component X/Y (the pattern centre).

`pcb.kicad` builds one of these from a .kicad_pcb; everything else here
reads a Board, never a file.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PadStyle:
    name: str
    through: bool
    shape: str            # Ellipse | Obround | Rectangle | Polygon | D-shape | Fiducial
    width: float
    height: float
    hole: float           # drill diameter (slot width), 0 for surface
    hole_h: float = 0.0   # slot length for an obround hole, else 0
    corner: float = 0.0
    points: list[tuple[float, float]] = field(default_factory=list)   # Polygon only, local mm


@dataclass
class Pad:
    id: int
    number: str
    style: PadStyle
    x: float              # board mm, transformed
    y: float
    angle: float          # file-frame radians, pad angle + component angle
    side: str             # Top | Bottom | Both (through)
    net: int              # net Id or -1
    numbered: bool = True # False: the pattern gives no Number (a peg); .number is the Id then
    copper: bool = True   # False: a pad on no copper layer (a paste window `pcb thermal` cuts off an exposed pad's vias)


@dataclass
class Shape:
    type: str             # Line | Arc | Rectangle | Obround | FillRect | FillObround | Polyline | Polygon | Text
    layer: str
    width: float          # stroke, mm (0 = layer default)
    points: list[tuple[float, float]]
    text: str = ""
    size: float = 0.0     # text height, mm


def pad_box(p: Pad) -> tuple[float, float, float, float]:
    """A pad's box in the board frame: its own rectangle, turned by its angle.
    Sized as a square of its longest side, L1's 3.0 x 7.5 mm pads made a
    10.2 mm inductor read 14.2 mm in bbox() and in the picture's grey box
    (power-buck-2); route.extent() and Component.bbox() both call this."""
    w, h = p.style.width / 2, (p.style.height or p.style.width) / 2
    ca, sa = abs(math.cos(p.angle)), abs(math.sin(p.angle))
    hx, hy = w * ca + h * sa, w * sa + h * ca
    return p.x - hx, p.y - hy, p.x + hx, p.y + hy


@dataclass
class Pattern:
    style: str
    name: str
    refdes: str
    mounting: str
    pads: list
    shapes: list
    holes: list
    origin: tuple[float, float]   # the point placement X/Y lands on, relative to the pattern centre (mm)
    fields: dict = None           # field name -> text


@dataclass
class Component:
    id: int
    ref: str
    name: str
    value: str
    pattern: str
    x: float
    y: float
    angle: float
    side: str
    pads: list[Pad]
    shapes: list[Shape]
    holes: list[tuple[float, float, float, float]]   # x, y, keepout diam, drill diam
    locked: bool = False                              # KiCad's lock: put refuses it, tuck leaves it where it is

    @property
    def mounting(self) -> bool:
        """A KiCad MountingHole: an ear or a corner hole `pcb outline` laid,
        mechanical, placed with the outline. An ear's hole stands on a tab
        past the body edge on purpose (svf: read as a misplaced part)."""
        return str(self.pattern).startswith("MountingHole:")

    def bbox(self) -> tuple[float, float, float, float]:
        xs, ys = [], []
        for p in self.pads:
            x0, y0, x1, y1 = pad_box(p)
            xs += [x0, x1]; ys += [y0, y1]
        for s in self.shapes:
            for x, y in s.points:
                xs.append(x); ys.append(y)
        for x, y, d, _ in self.holes:
            xs += [x - d / 2, x + d / 2]; ys += [y - d / 2, y + d / 2]
        if not xs:
            return self.x, self.y, self.x, self.y
        return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Trace:
    net: int
    points: list[tuple[float, float, int, float, int]]   # x, y, layer id, width, via style (-1 none)


@dataclass
class Pour:
    net: int
    layer: int
    points: list[tuple[float, float]]
    # the copper as filled, one polygon per filled_polygon on this layer
    # ([] when the file holds none: not filled); None where the file has
    # no such record
    fills: list[list[tuple[float, float]]] | None = None


@dataclass
class SilkText:
    """A text as the silkscreen carries it: a footprint's reference or other field, an fp_text, or a
    board gr_text on F.SilkS or B.SilkS, shown (not hidden). x, y the anchor in the board frame; angle
    degrees counter-clockwise as seen from the top, turned upright as KiCad shows a footprint's text;
    justify left, right or centre in the text's own reading frame; mirror: a back-side text, read from
    the top as KiCad draws it, mirrored. ref: the footprint's reference, "" for a board text;
    is_ref: this text names that part."""
    text: str
    x: float
    y: float
    size: float           # mm, the glyph height
    thickness: float      # mm, the stroke
    angle: float
    justify: str
    layer: str            # TopSilk | BottomSilk
    mirror: bool
    ref: str = ""
    is_ref: bool = False
    width: float = 0.0    # mm across, KiCad's own box (silk.text_width)


@dataclass
class Keepout:
    """A rule area: `what` it forbids (tracks, vias, pads, copperpour,
    footprints) on each copper layer it names."""
    name: str
    layers: tuple[int, ...]
    what: frozenset[str]
    points: list[tuple[float, float]]


@dataclass
class Board:
    path: Path
    version: str
    units: str
    outline: list[tuple[float, float, bool]]        # x, y, arc-start flag
    layers: dict[int, str]                          # copper layer Id -> name
    grid: float                                     # mm
    nets: dict[int, str]                            # net Id -> name
    patterns: dict[str, Pattern]
    components: list[Component]
    traces: list[Trace]
    pours: list[Pour]
    shapes: list[Shape]                             # free board shapes
    guesses: list[str]
    keepouts: list["Keepout"] = None                # rule areas that forbid copper
    inner: tuple[int, ...] = ()                     # inner copper layer ids, In1.Cu 2 and on; a KiCad board's
    via_holes: list = None                          # KiCad: (x, y, drill) per via, board frame, for hole-to-hole
    edge_loops: list = None                         # KiCad: (points, closed) per Edge.Cuts chain; a panel's islands and tabs
    silk_text: list = None                          # KiCad: SilkText, every shown text on F.SilkS and B.SilkS

    def through(self) -> tuple[int, ...]:
        """Every copper layer a through pad or via is on: top, bottom and the inner ones."""
        return (0, 1) + tuple(self.inner or ())

    def component(self, ref: str) -> Component | None:
        for c in self.components:
            if c.ref == ref:
                return c
        return None

    def ratlines(self, pairs: bool = False):
        """Unrouted connections derived from pad NetId: a minimum spanning
        tree per net over pad centres; traces are not subtracted, so on a
        routed board these are every connection, routed or not."""
        by_net: dict[int, list] = {}
        for c in self.components:
            for p in c.pads:
                if p.net >= 0:
                    by_net.setdefault(p.net, []).append(((p.x, p.y), (c.id, p.id)))
        out = []
        for net, pts in by_net.items():
            if len(pts) < 2:
                continue
            done = [pts[0]]
            rest = pts[1:]
            while rest:
                best = None
                for a in done:
                    for b in rest:
                        d = (a[0][0] - b[0][0]) ** 2 + (a[0][1] - b[0][1]) ** 2
                        if best is None or d < best[0]:
                            best = (d, a, b)
                _, a, b = best
                out.append((net, a[1], b[1]) if pairs else (net, a[0], b[0]))
                done.append(b); rest.remove(b)
        return out

