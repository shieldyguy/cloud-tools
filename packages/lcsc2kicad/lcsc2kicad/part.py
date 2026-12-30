# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The part record: part.json's shape, as tools reads and writes it.

part.json on disk is the contract between tools and the parts repo. The
parts repo's filer files parts (fetch, parse, STEP, seat) and
keeps its own copy of these models for that; tools reads the files and
owns this copy, so sch, pcb, sim, lcsc2kicad's writers and `parts` start
with no parts repo installed. Models and the file reader/writer only:
nothing here fetches.

The classes are the filer's own models (parts repo 8a31981),
unchanged: the same field names, types and defaults, so a part.json either
side writes reads the same on the other. The build holds the two together:
every part of the library round-trips through this record.

All coordinates are in part units (one unit is 0.254 mm, 10 mil),
Y down.

    from lcsc2kicad.part import ComponentData, read, write
    comp, raw = read("parts/NE556DR/part.json")      # the model, and the file's own dict
    write("part.json", comp, raw)                     # the model's fields over the dict; extras kept
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Symbol primitives
# ---------------------------------------------------------------------------


class Pin(BaseModel):
    """Schematic symbol pin."""

    model_config = ConfigDict(populate_by_name=True)

    number: str
    name: str
    x: float
    y: float
    length: float
    orientation: Literal["left", "right", "up", "down"]
    electrical_type: Literal["unspecified", "input", "output", "bidirectional", "passive"] = "unspecified"
    # the finer type the pin's own library gave it, where electrical_type's five flattened it:
    # an open-drain output (open_collector, open_emitter) or a tri-state one reads "output" above
    # and keeps what it really was here, which the KiCad writer puts back (writers.kicad._pin_type)
    kicad_type: str | None = None
    is_hidden: bool = False
    show_name: bool = True
    show_number: bool = True
    owner_part_id: int = 1
    number_size: float | None = None  # mm, the number's text where it is smaller than the writer's 1.27 (parts sides)


class Rectangle(BaseModel):
    """Schematic rectangle primitive."""

    model_config = ConfigDict(populate_by_name=True)

    x: float
    y: float
    width: float
    height: float
    line_width: float = 10.0
    owner_part_id: int = 1


class Line(BaseModel):
    """Schematic line segment."""

    model_config = ConfigDict(populate_by_name=True)

    x1: float
    y1: float
    x2: float
    y2: float
    line_width: float = 10.0
    owner_part_id: int = 1


class Arc(BaseModel):
    """Schematic arc (SVG endpoint parameterization).

    start_x/start_y and end_x/end_y are the arc endpoints.
    radius, large_arc, and sweep define the arc shape per SVG spec.
    """

    model_config = ConfigDict(populate_by_name=True)

    start_x: float
    start_y: float
    end_x: float
    end_y: float
    radius: float
    large_arc: bool
    sweep: bool
    line_width: float = 10.0
    owner_part_id: int = 1


class Circle(BaseModel):
    """Schematic circle primitive."""

    model_config = ConfigDict(populate_by_name=True)

    cx: float
    cy: float
    radius: float
    line_width: float = 10.0
    owner_part_id: int = 1


class Polyline(BaseModel):
    """Schematic polyline (connected line segments)."""

    model_config = ConfigDict(populate_by_name=True)

    points: list[tuple[float, float]]
    line_width: float = 10.0
    owner_part_id: int = 1


class TextItem(BaseModel):
    """Schematic text annotation."""

    model_config = ConfigDict(populate_by_name=True)

    text: str
    x: float
    y: float
    size: float = 50.0
    rotation: float = 0.0
    owner_part_id: int = 1


def pin_stacks(pins) -> list[list[str]]:
    """The symbol's stacked pins: pin numbers drawn at one place in one
    unit, as a list a stack, the drawn pin first. A pin that stands alone
    is not listed.

    KiCad's own libraries draw a chip's two or three same-name power pins
    on top of each other and hide all but one (an ATmega's VCC on 4 and 6,
    a clock buffer's three VDDs): one pin on the drawing, a pad each on the
    board. The place is what makes the stack, not the name -- the extra
    pins are often named by their own number or their own pad.

    The one definition: sch's pinstack reads it for the drawing, the file
    and the netlist guard, and the KiCad writer for which hidden pin keeps
    its electrical type and so stays in the netlist."""
    order: list[tuple] = []
    by: dict[tuple, list] = {}
    for p in pins:
        k = (p.owner_part_id or 1, round(float(p.x), 4), round(float(p.y), 4), p.orientation)
        if k not in by:
            by[k] = []
            order.append(k)
        by[k].append(p)
    out = []
    for k in order:
        members = by[k]
        if len(members) < 2:
            continue
        first = ([p for p in members if not p.is_hidden] or members)[0]
        out.append([first.number] + [p.number for p in members if p.number != first.number])
    return out


class Symbol(BaseModel):
    """Complete schematic symbol composed of primitives."""

    model_config = ConfigDict(populate_by_name=True)

    pins: list[Pin] = Field(default_factory=list)
    rectangles: list[Rectangle] = Field(default_factory=list)
    lines: list[Line] = Field(default_factory=list)
    arcs: list[Arc] = Field(default_factory=list)
    circles: list[Circle] = Field(default_factory=list)
    polylines: list[Polyline] = Field(default_factory=list)
    text: list[TextItem] = Field(default_factory=list)

    def stacks(self) -> list[list[str]]:
        """This symbol's stacked pins (pin_stacks)."""
        return pin_stacks(self.pins)


# ---------------------------------------------------------------------------
# Footprint primitives
# ---------------------------------------------------------------------------


class Pad(BaseModel):
    """PCB footprint pad."""

    model_config = ConfigDict(populate_by_name=True)

    number: str
    x: float
    y: float
    width: float
    height: float
    shape: Literal["rect", "oval", "circle", "polygon"]
    hole_diameter: float = 0.0
    hole_length: float = 0.0  # >0 for slot/obround holes (length of slot)
    rotation: float = 0.0
    layer: Literal["smd", "tht", "npth"] = "smd"
    plated: bool = True
    polygon_points: list[tuple[float, float]] | None = None
    paste_expansion: float | None = None
    mask_expansion: float | None = None


class FootprintLine(BaseModel):
    """PCB footprint line/track segment."""

    model_config = ConfigDict(populate_by_name=True)

    x1: float
    y1: float
    x2: float
    y2: float
    layer: str
    width: float = 10.0


class FootprintArc(BaseModel):
    """PCB footprint arc (SVG endpoint parameterization)."""

    model_config = ConfigDict(populate_by_name=True)

    start_x: float
    start_y: float
    end_x: float
    end_y: float
    radius: float
    large_arc: bool
    sweep: bool
    layer: str
    line_width: float = 10.0


class FootprintCircle(BaseModel):
    """PCB footprint circle."""

    model_config = ConfigDict(populate_by_name=True)

    cx: float
    cy: float
    radius: float
    layer: str
    line_width: float = 10.0


class Polygon(BaseModel):
    """PCB footprint filled polygon (e.g., copper pour, courtyard, mask opening).

    ``region_type`` mirrors the filed SOLIDREGION type field and routes to
    a writer's region kind: ``solid`` becomes a filled region
    (copper or layer fill), ``cutout`` and ``npth`` become Kind=Cutout
    (subtractive  -  keepout from polygon fill, board cutout, etc.).
    """

    model_config = ConfigDict(populate_by_name=True)

    points: list[tuple[float, float]]
    layer: str
    region_type: Literal["solid", "cutout", "npth"] = "solid"


class FootprintText(BaseModel):
    """PCB footprint text (designator, value, fab notes)."""

    model_config = ConfigDict(populate_by_name=True)

    text: str
    x: float
    y: float
    layer: str
    size: float = 50.0
    rotation: float = 0.0
    # the filed strokes for the string, origin-relative, one list of
    # points per stroke; a writer draws these rather than set the string in
    # its own font. None in a part filed.
    path: list[list[tuple[float, float]]] | None = None
    stroke_width: float = 0.0


class Footprint(BaseModel):
    """Complete PCB footprint composed of primitives."""

    model_config = ConfigDict(populate_by_name=True)

    name: str
    pads: list[Pad] = Field(default_factory=list)
    lines: list[FootprintLine] = Field(default_factory=list)
    arcs: list[FootprintArc] = Field(default_factory=list)
    circles: list[FootprintCircle] = Field(default_factory=list)
    polygons: list[Polygon] = Field(default_factory=list)
    text: list[FootprintText] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 3D model reference
# ---------------------------------------------------------------------------


class Model3D(BaseModel):
    """Optional 3D STEP model reference."""

    model_config = ConfigDict(populate_by_name=True)

    step_url: str | None = None
    step_file_path: str | None = None
    rotation: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0, "z": 0.0})
    offset: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0, "z": 0.0})
    # The 2D body-outline centre (mm, footprint space), captured BEFORE
    # seat_model_3d mutates `offset`. The writer draws the body bounding box
    # here: `offset` ends up pointing at the STEP file's origin (so the visible
    # body lands on this centre), so it cannot double as the box centre.
    bbox_center: dict[str, float] | None = None
    # Body extents in the model's OWN frame, before `rotation.z` is applied.
    # A 90-degree part has these swapped relative to the placed footprint.
    width: float | None = None
    height: float | None = None
    # True once seat_model_3d has rewritten `offset` from the STEP's own
    # geometry (offset then positions the STEP origin, not the visible
    # centre). A part filed --no-3d and given a STEP later has False here
    # and a raw offset; a writer that sees False with a step_file_path
    # is looking at an unseated model.
    seated: bool = False
    # Advisory set by seat_model_3d when its computed anchor disagrees with
    # the part's own declared numbers, or by a human doing a manual seat.
    # Presence means: the offset below is the best automatic guess, and
    # pin/pad alignment needs eyeballing before fab.
    seat_note: str | None = None


# ---------------------------------------------------------------------------
# Top-level component
# ---------------------------------------------------------------------------


class ComponentData(BaseModel):
    """Complete component data for one LCSC part.

    This is the intermediate JSON schema serialized to disk and consumed
    by another EDA's writer.
    """

    model_config = ConfigDict(populate_by_name=True)

    lcsc_id: str
    manufacturer: str
    mpn: str
    description: str
    datasheet_url: str = ""
    jlcpcb_part_number: str = ""
    jlcpcb_basic_part: bool = False
    package: str
    ref_des: str = "U"
    component_type: str = "Standard"
    # JLC-sourced top-level category (e.g. "Connectors", "Resistors",
    # "Embedded Processors & Controllers"). Populated from pcbparts.dev when
    # available; left empty otherwise. Informational only  -  another EDA's library
    # importer keyword-scans the *description* for category, not this field.
    category: str = ""
    value: str = ""
    part_count: int = 1
    symbol: Symbol
    footprint: Footprint
    model_3d: Model3D | None = None


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

import json as _json
import re as _re
from pathlib import Path as _Path


def safe_filename(name: str) -> str:
    """A string as a file or directory name: printable ASCII, the characters
    a filesystem or KiCad's LIB:NAME cannot carry made underscores, runs of
    underscores collapsed; "unnamed" when nothing is left. The filer's own
    safe_filename rule, so a name either side derives agrees."""
    ascii_only = name.encode("ascii", errors="ignore").decode("ascii")
    cleaned = _re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", ascii_only)
    cleaned = _re.sub(r"_+", "_", cleaned).strip("_. ")
    return cleaned or "unnamed"


def read(path) -> tuple[ComponentData, dict]:
    """A part.json: (the model, the file's own dict). The dict keeps what the
    model does not carry (_filed, specs, ratings, params, units, panel...),
    which every writer of the file has to keep too."""
    raw = _json.loads(_Path(path).read_text(encoding="utf-8"))
    return ComponentData.model_validate(raw), raw


def merge(comp: ComponentData, raw: dict | None = None) -> dict:
    """The model's fields over the file's dict, in the file's own key order;
    a field the file did not carry and the model left at its default stays
    out, so reading a file and writing it back changes nothing."""
    return _over(raw or {}, comp.model_dump(mode="json", exclude_unset=True))


def _over(raw, new):
    """`new` laid over `raw` all the way down: a key only the file has is kept
    at any depth (model_3d's `note`, a pin's `kicad_type`); a list is matched
    item by item while its length holds, and taken whole when it changed."""
    if isinstance(raw, dict) and isinstance(new, dict):
        out = dict(raw)
        for k, v in new.items():
            out[k] = _over(raw[k], v) if k in raw else v
        return out
    if isinstance(raw, list) and isinstance(new, list) and len(raw) == len(new):
        return [_over(a, b) for a, b in zip(raw, new)]
    return new


def write(path, comp: ComponentData, raw: dict | None = None, indent: int = 1) -> dict:
    """part.json from the model and the dict it was read with. -> what was written."""
    out = merge(comp, raw)
    _Path(path).write_text(_json.dumps(out, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")
    return out
