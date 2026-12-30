# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A parts library in tools' own layout, written from a cloud-parts checkout:
the offline evaluation environment carries cloud-parts (12,066 parts,
KiCad's own symbols, footprints and STEP models, a parameter table read from
the datasheets) and never the private parts repo, so tools has to stand on a
view of cloud-parts as its only library. `parts library import` runs this
through sch's own python, as `parts adopt` runs sch.part_adopt: the KiCad
symbol reader and lcsc2kicad's symbol writer are here.

    python -m sch.cloud_parts CLOUD_PARTS --into VIEW [--datasheets DIR] [--only MPN,MPN] [--quiet]

VIEW is then a parts repo: PARTS_REPO=VIEW, and sch, pcb, sim and the reading
verbs of `parts` find everything there.

The datasheet PDFs are a separate repository, cloud-datasheets. A part's
datasheet_path (selection.csv) is looked for under --datasheets DIR, then
$CLOUD_DATASHEETS, then a cloud-datasheets folder beside CLOUD_PARTS, then
CLOUD_PARTS itself, as cloud-parts looks for them. None found is no failure:
the parts convert without datasheet.pdf and the summary says so.

    VIEW/parts/<dirname(MPN)>/part.json   symbol (KiCad's, flattened, units kept),
                                          footprint pads, params from table/<kind>.jsonl,
                                          ratings from the params, value for a passive
                              pins.md     a stub: pin rows and types from the symbol,
                                          every Limit cell empty (not stated)
                              datasheet.pdf      symlink to the PDF in cloud-datasheets, when found
                              model/<file>.step  symlink into the view's PARTS.3dshapes
    VIEW/kicad/PARTS.pretty/<footprint_name(MPN)>.kicad_mod   KiCad's footprint, copied:
                                          renamed, Value the MPN, model ${PARTS_LIB}/PARTS.3dshapes
                                          (no model line when cloud-parts has no STEP)
              PARTS.pretty/Fiducial_*, MountingHole_*   the stock footprints pcb places
                                          (vendor/kicad-footprints, KiCad's library)
              PARTS.3dshapes/<file>.step     the STEP files, copied
              PARTS.kicad_sym                every symbol, written by lcsc2kicad's writer
    VIEW/import.json                      what was written from where, and every skip

Idempotent: a file is written only when its bytes would change; a run over an
up-to-date view writes nothing. Nothing is fetched; nothing in cloud-parts is
written. A part that cannot be converted is skipped with its reason and the
rest go on.

A single amplifier's supply unit
--------------------------------
KiCad draws a dual op amp as three units -- A and B the amplifiers, C the two
supply pins by themselves -- and a single op amp or comparator as one unit
with the supply pins on the triangle. A sheet then forces a rail symbol and a
ground symbol onto the body, and an amplifier drawn turned over wears them
upside down, so the importer draws those pins apart instead (the author, 2026-11-24:
"just like U1C", and "I definitely want that change pushed back to our library
stuff too"). The part arrives as unit A, the triangle with its signal pins, and
unit B, the supply, drawn where Opamp_Dual draws a dual's supply unit.

The rule, all of it from what the importer already has in hand, and all of it
required (sch.cloud_parts.supply_unit):

    kind                opamp or comparator, the cloud-parts table's own word
    channels            1 -- one amplifier, so every pin on the body is its own
    KiCad units         1 -- the symbol has no supply unit already
                        (THS4551xRGT's unit 2 is KiCad's; it is left alone)
    body                a closed three-cornered polyline, an amplifier
                        triangle; a box is some other device the table calls an
                        opamp (the video amp THS7374, the clock buffer CDCV304)
    power_in            two places carry one, one drawn above the body and one
                        below -- where Opamp_Dual draws V+ and V-

Every pin drawn at those two places moves, a stacked pin's hidden twins with
it; nothing else does, and no geometry is invented or shifted. It does not need
to be: KiCad already draws a single amplifier's supply pins clear of the body,
one above and one below on the body's own axis -- for most of them (34 of the
43 in cloud-parts at 2026-11-23) at the very coordinates Opamp_Dual's unit 3
uses, and for the rest a grid or two along the same two lines. A shutdown,
offset-null, latch, hysteresis, Rg or Ref pin on the body is the circuit's
business and stays on unit A beside the inputs it works with.

What that writes is an ordinary split part, the same shape `parts split` files:
part_count 2, a `units` list of A (owner 1) and B (owner 2), each pin and shape
owned by its unit, both bodies in PARTS.kicad_sym, and the pins.md stub saying
which pins unit B carries. part.json's `_filed.supply_unit` records that this
tool made the split, so the second unit is not read as KiCad's own drawing;
import.json lists every part split under `supply_unit_split`.

A circuit file that names such a part without a unit letter (`part U2 <MPN>`,
nets on `U2.5`) still loads and still builds: a unit map never changes a sheet
already drawn, and sch stacks the units of a part placed whole. `U2A`/`U2B` is
how a sheet opts into the two bodies.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import json
import math
import os
import re
import string
import subprocess
import sys
from pathlib import Path

from lcsc2kicad.part import ComponentData
from lcsc2kicad.sx import Str, dump, floats, get, parse
from lcsc2kicad.writers.kicad import symbol_library, symbol_name, symbol_node

from .part_adopt import S, read_footprint
from .parts_repo import cache

LIB = "PARTS"
TOOLS = Path(__file__).resolve().parents[2]
STOCK = TOOLS / "vendor" / "kicad-footprints"          # Fiducial.pretty, MountingHole.pretty

# ------------------------------------------------------------------ kinds

# cloud-parts kind -> (component_type, category) in JLC's words, the ones the
# private library carries: sim's models.kind_of matches the category first
# (Operational Amplifier, MOSFET, Schottky, Zener, Resistor...), so these
# are what make sim read a part's kind the same as it does a filed JLC part.
KIND_MAP = {
    "resistor": ("Resistors", "Chip Resistor - Surface Mount"),
    "capacitor": ("Capacitors", "Multilayer Ceramic Capacitors MLCC - SMD/SMT"),
    "inductor": ("Inductors", "Inductors/Coils/Transformers"),
    "ferrite_bead": ("Inductors", "Ferrite Beads"),
    "common_mode_choke": ("Inductors", "Common Mode Filters"),
    "potentiometer": ("Resistors", "Potentiometers, Variable Resistors"),
    "diode": ("Diodes", "Switching Diode"),
    "zener": ("Diodes", "Zener Diodes"),
    "tvs": ("Diodes", "TVS"),
    "led": ("Diodes", "Light Emitting Diodes (LED)"),
    "bridge_rectifier": ("Diodes", "Bridge Rectifiers"),
    "bjt": ("Transistors", "Bipolar Transistors - BJT"),
    "mosfet": ("Transistors", "MOSFETs"),
    "opamp": ("Integrated Circuits", "Operational Amplifier"),
    "comparator": ("Integrated Circuits", "Comparators"),
    "ldo": ("Integrated Circuits", "Linear Voltage Regulators (LDO)"),
    "switching_regulator": ("Integrated Circuits", "DC-DC Converters"),
    "power_module": ("Integrated Circuits", "Power Modules"),
    "voltage_reference": ("Integrated Circuits", "Voltage References"),
    "supervisor": ("Integrated Circuits", "Supervisors"),
    "battery_charger": ("Integrated Circuits", "Battery Management ICs"),
    "current_monitor": ("Integrated Circuits", "Current Sense Amplifiers"),
    "power_switch": ("Integrated Circuits", "Power Distribution Switches"),
    "led_driver": ("Integrated Circuits", "LED Drivers"),
    "motor_driver": ("Integrated Circuits", "Motor Driver ICs"),
    "mcu": ("Integrated Circuits", "Microcontrollers (MCU/MPU/SOC)"),
    "memory": ("Integrated Circuits", "Memory"),
    "interface": ("Integrated Circuits", "Interface ICs"),
    "logic": ("Integrated Circuits", "Logic"),
    "analog_switch": ("Integrated Circuits", "Analog Switches / Multiplexers"),
    "adc": ("Integrated Circuits", "Analog To Digital Converters (ADCs)"),
    "audio": ("Integrated Circuits", "Audio Amplifiers / Codecs"),
    "rtc": ("Integrated Circuits", "Real-time Clocks (RTC)"),
    "sensor": ("Integrated Circuits", "Sensors"),
    "thermistor": ("Sensors", "Thermistors"),
    "optocoupler": ("Optoelectronics", "Optocouplers"),
    "wireless_module": ("Modules", "Wireless Modules"),
    "ac_dc": ("Power Supplies", "AC-DC Converters"),
    "display": ("Displays", "Display Modules"),
    "crystal": ("Crystal Oscillators", "Crystals"),
    "connector": ("Connectors", "Connectors"),
    "switch": ("Switches", "Switches"),
    "relay": ("Relays", "Relays"),
    "fuse": ("Fuses", "Fuses"),
    "other": ("Integrated Circuits", ""),
}
# a diode's type refines its category (sim: Schottky, Rectifier, Fast Recovery)
_DIODE_CAT = {"schottky": "Schottky Barrier Diodes (SBD)", "rectifier": "Diodes - General Purpose Rectifier",
              "fast_recovery": "Diodes - Fast Recovery Rectifiers", "switching": "Switching Diode"}
_SWITCH_CAT = {"tactile": "Tactile Switches", "push": "Pushbutton Switches", "toggle": "Toggle Switches",
               "slide": "Slide Switches", "dip": "DIP Switches"}
# kinds whose inputs and outputs are analog in pins.md's closed set
_ANALOG = {"opamp", "comparator", "ldo", "switching_regulator", "power_module", "voltage_reference",
           "current_monitor", "adc", "audio", "analog_switch", "battery_charger", "led_driver", "supervisor",
           "power_switch", "motor_driver", "sensor", "optocoupler", "ac_dc"}

# KiCad's electrical type -> part.json's (the part record's Pin has five; a
# supply pin is `unspecified` there, as sch.kicad_in reads a sheet back)
_ELEC = {"input": "input", "output": "output", "bidirectional": "bidirectional", "tri_state": "output",
         "passive": "passive", "open_collector": "output", "open_emitter": "output",
         "power_in": "unspecified", "power_out": "unspecified", "unspecified": "unspecified",
         "free": "unspecified", "no_connect": "unspecified"}
_ORIENT = {0: "left", 180: "right", 90: "down", 270: "up"}      # KiCad's angle is tip -> body
_GROUND = re.compile(r"^(?:[ADP]?GND[A-Z0-9_]*|VSS[A-Z0-9_]*|EP|PAD|0V|COM|GND_?\d*)$", re.I)


# ------------------------------------------------------------------ values

_PREFIX = [(1e9, "G"), (1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n"), (1e-12, "p")]


def eng(v: float, unit: str) -> str:
    """10000 -> 10kΩ, 1e-7 F -> 100nF, 32768 Hz -> 32.768kHz: the private
    library's value strings (an SI prefix, no trailing zeros, u for micro)."""
    if v == 0:
        return "0" + unit
    for scale, p in _PREFIX:
        if abs(v) >= scale * 0.9999999:
            m = v / scale
            break
    else:
        scale, p = _PREFIX[-1]
        m = v / scale
    s = ("%.6g" % m)
    if "e" in s:
        s = repr(round(m, 6))
    s = s.rstrip("0").rstrip(".") if "." in s else s
    return s + p + unit


# the field that is a passive's value, and its unit
_VALUE = {"resistor": ("resistance", "Ω"), "capacitor": ("capacitance", "F"), "inductor": ("inductance", "H"),
          "potentiometer": ("resistance", "Ω"), "crystal": ("frequency", "Hz"), "ferrite_bead": ("impedance", "Ω"),
          "common_mode_choke": ("inductance", "H")}


def value_of(params: dict) -> str:
    k = params.get("kind")
    field = _VALUE.get(k)
    if not field or not isinstance(params.get(field[0]), (int, float)):
        return ""
    return eng(float(params[field[0]]), field[1])


def _pct(v) -> str:
    return "±%s%%" % ("%g" % v)


def ratings_of(params: dict) -> dict:
    """What `parts ratings` files from JLC's spec table, from the table's
    values instead: voltage, tolerance, tempco, power, current, each in the
    private library's form ("50V", "±1%", "X7R", "±100ppm/℃", "62.5mW").
    Only where lib/ratings.py fills the same field for the same kind."""
    k, p, out = params.get("kind"), params, {}
    num = lambda f: p.get(f) if isinstance(p.get(f), (int, float)) and not isinstance(p.get(f), bool) else None
    if k in ("capacitor", "fuse", "switch") and num("voltage") is not None:
        out["voltage"] = eng(num("voltage"), "V")
    if k in ("resistor", "capacitor", "inductor", "potentiometer", "zener") and num("tolerance") is not None:
        out["tolerance"] = _pct(num("tolerance"))
    if k in ("resistor", "potentiometer") and num("tempco") is not None:
        out["tempco"] = "±%gppm/℃" % num("tempco")
    if k == "capacitor" and p.get("dielectric") in ("C0G", "X5R", "X6S", "X7R", "X7S", "X7T", "X8R", "Y5V", "Z5U"):
        out["tempco"] = p["dielectric"]
    if k in ("resistor", "potentiometer", "zener", "bjt", "mosfet") and num("power") is not None:
        out["power"] = eng(num("power"), "W")
    if k in ("inductor", "ferrite_bead", "fuse", "common_mode_choke", "switch") and num("current") is not None:
        out["current"] = eng(num("current"), "A")
    return out


# ------------------------------------------------------------------ symbols


class Skip(Exception):
    """This part cannot be converted; the message is the reason."""


_libs: dict[str, list] = {}


def _library(cloud: Path, lib: str) -> dict[str, list]:
    """A .kicad_sym of cloud-parts, read once: name -> symbol node."""
    if lib not in _libs:
        path = cloud / "kicad" / "symbols" / f"{lib}.kicad_sym"
        if not path.is_file():
            raise Skip(f"no symbol library {lib}.kicad_sym")
        doc = parse(path.read_text(encoding="utf-8"))[0]
        _libs[lib] = {str(n[1]): n for n in doc if isinstance(n, list) and n and n[0] == "symbol"}
    return _libs[lib]


def _props(node: list) -> dict[str, str]:
    return {str(c[1]): str(c[2]) for c in node if isinstance(c, list) and c and c[0] == "property" and len(c) > 2}


def _hidden(node) -> bool:
    if node is None:
        return False
    for c in node[1:]:
        if not isinstance(c, list) and str(c) == "hide":
            return True
    h = get(node, "hide")
    return h is not None and (len(h) == 1 or str(h[1]) == "yes")


def resolve(cloud: Path, ref: str) -> tuple[list, list, dict]:
    """LIB:NAME -> (the node that carries the drawing, the named node, notes).
    A symbol that `extends` a parent is drawn by the parent (flattened in):
    its own properties win, the parent's units, pins and options are its."""
    lib, _, name = ref.partition(":")
    syms = _library(cloud, lib)
    if name not in syms:
        raise Skip(f"symbol {ref} not in {lib}.kicad_sym")
    node, seen, notes = syms[name], [name], {}
    draw = node
    while get(draw, "extends") is not None:
        parent = str(get(draw, "extends")[1])
        if parent in seen or parent not in syms:
            raise Skip(f"symbol {ref} extends {parent}, which {lib}.kicad_sym does not have")
        seen.append(parent)
        draw = syms[parent]
    if draw is not node:
        notes["flattened"] = ":".join((lib, str(draw[1])))
    return draw, node, notes


def stacked(number: str) -> list[str]:
    """'[1,15,38,39]' -> ['1', '15', '38', '39']; '[4-6]' -> ['4', '5', '6'];
    an ordinary number -> [number]."""
    m = re.fullmatch(r"\[(.*)\]", number.strip())
    if not m:
        return [number]
    out = []
    for chunk in m.group(1).split(","):
        chunk = chunk.strip()
        r = re.fullmatch(r"(\d+)\s*-\s*(\d+)", chunk)
        if r and int(r.group(1)) <= int(r.group(2)):
            out += [str(n) for n in range(int(r.group(1)), int(r.group(2)) + 1)]
        elif chunk:
            out.append(chunk)
    return out or [number]


_BUBBLE = 0.635 / S                     # an inverted pin's bubble, radius (KiCad draws it 1.27 mm across)
_DIR = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "up": (0.0, -1.0), "down": (0.0, 1.0)}   # body -> tip, Y down


def _pin_style(style: str, x: float, y: float, length: float, orient: str, dropped: dict) -> list:
    """A pin's graphic style as drawing: part.json's pin has no style, so the
    bubble of an inverted pin (a NOR's output) is a circle at the body and a
    clock pin's wedge a polyline inside it; without them a 74HC02 reads as an
    OR gate. Styles other than these two are counted and dropped."""
    dx, dy = _DIR[orient]
    bx, by = x - length * dx, y - length * dy              # where the pin meets the body
    if style == "inverted":
        return [("circles", {"cx": bx + _BUBBLE * dx, "cy": by + _BUBBLE * dy, "radius": _BUBBLE})]
    if style == "clock":
        s, px, py = _BUBBLE, abs(dy), abs(dx)
        return [("polylines", {"points": [(bx + px * s, by + py * s), (bx - dx * s, by - dy * s),
                                          (bx - px * s, by - py * s)]})]
    if style != "line":
        dropped["styles"] = dropped.get("styles", 0) + 1
    return []


def read_symbol(draw: list) -> tuple[dict, int, dict]:
    """A KiCad library symbol as part.json's symbol (symbol units, Y down),
    with every pin and shape owned by its KiCad unit. Body style 1 only:
    a De Morgan body (style 2) is the same gate drawn the other way and its
    pins are the same pins again. Shapes common to every unit (unit 0) are
    given to each unit; a pin common to every unit goes to unit 1.
    -> (symbol dict, unit count, counts of what was dropped or moved)."""
    base = str(draw[1])
    U = lambda v: v / S
    V = lambda v: -v / S
    pin_names = get(draw, "pin_names")
    pin_numbers = get(draw, "pin_numbers")
    names_hidden, numbers_hidden = _hidden(pin_names), _hidden(pin_numbers)
    children = []
    for child in draw:
        if not (isinstance(child, list) and child and child[0] == "symbol"):
            continue
        m = re.fullmatch(re.escape(base) + r"_(\d+)_(\d+)", str(child[1]))
        if not m:
            continue
        children.append((int(m.group(1)), int(m.group(2)), child))
    units = max([u for u, _b, _c in children] + [1])
    sym = {k: [] for k in ("pins", "rectangles", "lines", "arcs", "circles", "polylines", "text")}
    dropped = {"demorgan": 0, "common_pins": 0, "beziers": 0, "stacked": 0}
    for u, b, child in children:
        if b not in (0, 1):
            dropped["demorgan"] += 1
            continue
        owners = [u] if u else list(range(1, units + 1))
        for g in child:
            if not isinstance(g, list) or not g:
                continue
            kind = str(g[0])
            if kind == "pin":
                x, y, ang = floats(g, "at", 3)
                length = floats(g, "length", 1)[0]
                nm, no = get(g, "name"), get(g, "number")
                name = str(nm[1]) if nm is not None else ""
                number = str(no[1]) if no is not None else ""
                plain = name in ("", "~")
                name = number if plain else re.sub(r"~\{([^}]*)\}", r"\1#", name)
                if not u and units > 1:
                    dropped["common_pins"] += 1
                numbers = stacked(number)
                if len(numbers) > 1:
                    dropped["stacked"] += 1
                orient = _ORIENT.get(int(round(ang)) % 360, "left")
                style = str(g[2]) if len(g) > 2 and not isinstance(g[2], list) else "line"
                length = U(length)
                for key, shape in _pin_style(style, U(x), V(y), length, orient, dropped):
                    for o in ([u] if u else [1]):
                        sym[key].append(dict(shape, owner_part_id=o))
                if style == "inverted" and length > 2 * _BUBBLE:
                    length -= 2 * _BUBBLE                 # the pin ends where KiCad draws it, at the bubble
                hide = _hidden(g)
                for i, n in enumerate(numbers):
                    # KiCad 10's stacked pin, "[1,15,38,39]": one pin on the drawing, a pad
                    # each on the board. part.json has one pin a number, so it is the first
                    # number where KiCad drew it and the rest hidden on top of it, the
                    # stacked-pin form KiCad's libraries used before 10
                    # a hidden pin shows neither name nor number, as in KiCad (sch prints a
                    # hidden pin's number otherwise: STM32F030's pin 47 on top of 23)
                    gone = hide or i > 0
                    sym["pins"].append({
                        "number": n, "name": name, "x": U(x), "y": V(y), "length": length,
                        "orientation": orient,
                        "electrical_type": _ELEC.get(str(g[1]), "unspecified"), "kicad_type": str(g[1]),
                        "is_hidden": gone, "show_name": not (plain or names_hidden or gone),
                        "show_number": not (numbers_hidden or gone), "owner_part_id": u or 1, "number_size": None})
                continue
            shapes = []
            if kind == "rectangle":
                (x0, y0), (x1, y1) = floats(g, "start"), floats(g, "end")
                xa, xb = sorted((U(x0), U(x1)))
                ya, yb = sorted((V(y0), V(y1)))
                shapes.append(("rectangles", {"x": xa, "y": ya, "width": xb - xa, "height": yb - ya}))
            elif kind == "polyline":
                pts = [(U(float(p[1])), V(float(p[2]))) for p in (get(g, "pts") or [])[1:]
                       if isinstance(p, list) and p and p[0] == "xy"]
                if len(pts) == 2:
                    shapes.append(("lines", {"x1": pts[0][0], "y1": pts[0][1], "x2": pts[1][0], "y2": pts[1][1]}))
                elif len(pts) > 2:
                    shapes.append(("polylines", {"points": pts}))
            elif kind == "circle":
                cx, cy = floats(g, "center")
                r = floats(g, "radius", 1)[0]
                shapes.append(("circles", {"cx": U(cx), "cy": V(cy), "radius": U(r)}))
            elif kind == "arc":
                shapes.append(_arc(g, U, V))
            elif kind == "text":
                x, y = floats(g, "at")[:2]
                shapes.append(("text", {"text": str(g[1]), "x": U(x), "y": V(y)}))
            elif kind == "bezier":
                dropped["beziers"] += 1
            for key, shape in shapes:
                for o in owners:
                    sym[key].append(dict(shape, owner_part_id=o))
    return sym, units, dropped


# ------------------------------------------------------------------ the supply unit

# The kinds whose body is an amplifier: cloud-parts' own words for them.
SUPPLY_UNIT_KINDS = ("opamp", "comparator")


def _triangle(sym: dict, owner: int = 1) -> bool:
    """The amplifier body: a closed three-cornered polyline, the way KiCad
    draws an op amp or a comparator. A part drawn as a box has none --
    the video amp THS7374 and the clock buffer CDCV304, both of which the
    table files as opamps, are rectangles with two power_in pins each."""
    for p in sym.get("polylines", []):
        pts = p.get("points") or []
        if p.get("owner_part_id") != owner or len(pts) != 4:
            continue
        if abs(pts[0][0] - pts[-1][0]) < 1e-9 and abs(pts[0][1] - pts[-1][1]) < 1e-9:
            return True
    return False


def supply_unit(kind: str, params: dict, sym: dict, units: int) -> list[dict]:
    """The pins that become a unit of their own, or [] for a part the rule
    leaves alone. KiCad draws a dual op amp as three units -- A and B the
    amplifiers, C the two supply pins by themselves -- but a single op amp
    or comparator as one unit with the supply pins on the triangle. A
    sheet then forces a rail symbol and a ground symbol onto the body, and
    turning the amplifier over turns them upside down, so the author ruled
    (2026-11-24) that the importer draw those pins apart, "just like U1C".

    All of this is what the importer already knows, and all of it has to
    hold:

      * the table's kind is opamp or comparator,
      * the table says one channel -- one amplifier, so every pin on the
        body is that amplifier's,
      * the KiCad symbol is one unit (a symbol that already has a supply
        unit, THS4551xRGT's unit 2, needs nothing),
      * its body is a closed triangle (a box is some other device the
        table calls an opamp),
      * exactly two places on it carry a power_in pin, one drawn above the
        body and one below -- where Opamp_Dual draws V+ and V-.

    Every pin drawn at those two places goes, a stacked pin's hidden
    twins with it. Everything else stays on the amplifier: a shutdown,
    offset-null, latch, hysteresis, Rg or Ref pin is the circuit's
    business and belongs beside the inputs it works with."""
    if kind not in SUPPLY_UNIT_KINDS or params.get("channels") != 1 or units != 1:
        return []
    if not _triangle(sym):
        return []
    at = lambda p: (round(p["x"], 6), round(p["y"], 6))
    places = {at(p): p["orientation"] for p in sym["pins"] if p.get("kicad_type") == "power_in"}
    if len(places) != 2 or set(places.values()) != {"up", "down"}:
        return []
    return [p for p in sym["pins"] if at(p) in places]


def _arc(g: list, U, V):
    """A KiCad arc (start, mid, end) as part.json's SVG-style arc, the way
    sch.kicad_in reads one off a sheet; a degenerate one as a line."""
    (x1, y1), (xm, ym), (x2, y2) = floats(g, "start"), floats(g, "mid"), floats(g, "end")
    d = 2 * (x1 * (ym - y2) + xm * (y2 - y1) + x2 * (y1 - ym))
    if abs(d) < 1e-9:
        return "lines", {"x1": U(x1), "y1": V(y1), "x2": U(x2), "y2": V(y2)}
    ux = ((x1 * x1 + y1 * y1) * (ym - y2) + (xm * xm + ym * ym) * (y2 - y1) + (x2 * x2 + y2 * y2) * (y1 - ym)) / d
    uy = ((x1 * x1 + y1 * y1) * (x2 - xm) + (xm * xm + ym * ym) * (x1 - x2) + (x2 * x2 + y2 * y2) * (xm - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1, am, a2 = (math.atan2(y - uy, x - ux) for x, y in ((x1, y1), (xm, ym), (x2, y2)))
    ccw = ((am - a1) % (2 * math.pi)) < ((a2 - a1) % (2 * math.pi))
    span = (a2 - a1) % (2 * math.pi) if ccw else (a1 - a2) % (2 * math.pi)
    return "arcs", {"start_x": U(x1), "start_y": V(y1), "end_x": U(x2), "end_y": V(y2), "radius": U(r),
                    "large_arc": span > math.pi, "sweep": not ccw}


# ------------------------------------------------------------------ footprints

_MODEL = re.compile(r'\(model\s+"([^"]*)"')


def _block_end(text: str, start: int) -> int:
    """The index just past the s-expression that opens at text[start]."""
    depth, i, n, quoted = 0, start, len(text), False
    while i < n:
        ch = text[i]
        if quoted:
            if ch == "\\":
                i += 1
            elif ch == '"':
                quoted = False
        elif ch == '"':
            quoted = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def footprint_text(src: str, fpn: str, mpn: str, step: str | None) -> str:
    """KiCad's footprint as it stands, three things changed: its name (the
    part's own, footprint_name(MPN)), its Value (the MPN, as every footprint
    `parts library add` files says), and its model line, which names
    ${PARTS_LIB}/PARTS.3dshapes/<step> -- or is taken out when there is no STEP,
    so a board never names a body that is nowhere. Offset, rotation and
    scale stay KiCad's: the library seats its own models."""
    text = re.sub(r'^\(footprint\s+"(?:[^"\\]|\\.)*"', lambda _m: '(footprint "%s"' % _q(fpn), src, count=1)
    text = re.sub(r'(\(property\s+"Value"\s+)"(?:[^"\\]|\\.)*"', lambda m: m.group(1) + '"%s"' % _q(mpn), text, count=1)
    out, pos = [], 0
    for m in _MODEL.finditer(text):
        if m.start() < pos:
            continue
        end = _block_end(text, m.start())
        if step:
            out.append(text[pos:m.start()] + '(model "${%s_LIB}/%s.3dshapes/%s"' % (LIB, LIB, _q(step)) + text[m.end():end])
        else:
            a = text.rfind("\n", 0, m.start())
            out.append(text[pos:a if a >= pos else m.start()])
        pos = end
    out.append(text[pos:])
    return "".join(out)


def _q(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def model_place(src: str) -> dict:
    """The (offset)(scale)(rotate) of the footprint's model line, for
    part.json's model_3d record."""
    m = _MODEL.search(src)
    if not m:
        return {}
    node = parse(src[m.start():_block_end(src, m.start())])[0]
    xyz = lambda k: (floats(get(node, k), "xyz", 3) if get(node, k) is not None else None) or [0.0, 0.0, 0.0]
    return {"offset": dict(zip("xyz", xyz("offset"))), "rotation": dict(zip("xyz", xyz("rotate")))}


# ------------------------------------------------------------------ writing


DATASHEETS_REPO = "cloud-datasheets"


def datasheet_roots(cloud: Path, given: Path | None = None, env=None) -> list[tuple[Path, str]]:
    """The folders a datasheet_path is looked for under, in order, each with
    how it was named: --datasheets, $CLOUD_DATASHEETS, a cloud-datasheets
    folder beside the checkout, the checkout itself (cloud-parts' own order,
    lib/cloud_parts.py, with the option ahead of it)."""
    env = os.environ if env is None else env
    roots = []
    if given:
        roots.append((Path(given).expanduser().resolve(), "--datasheets"))
    if env.get("CLOUD_DATASHEETS"):
        roots.append((Path(env["CLOUD_DATASHEETS"]).expanduser().resolve(), "$CLOUD_DATASHEETS"))
    here = Path(os.path.abspath(cloud))              # beside the path as given, as cloud-parts does (a link's folder)
    roots.append((here.parent / DATASHEETS_REPO, f"../{DATASHEETS_REPO} beside cloud-parts"))
    roots.append((here, "inside cloud-parts"))
    return roots


def find_datasheet(rel: str, roots: list[tuple[Path, str]]) -> tuple[Path, int] | None:
    """The PDF datasheet_path `rel` names, and the index of the root it is under; None when absent."""
    if not rel:
        return None
    for i, (root, _how) in enumerate(roots):
        p = root / rel
        if p.is_file():
            return p.resolve(), i
    return None


class Writer:
    """Writes into the view only what would change, and counts it."""

    def __init__(self, dry: bool = False):
        self.dry, self.written, self.kept, self.seen = dry, 0, 0, set()

    def text(self, path: Path, body: str) -> bool:
        return self.bytes(path, body.encode("utf-8"))

    def bytes(self, path: Path, body: bytes) -> bool:
        if path.is_file() and not path.is_symlink() and path.read_bytes() == body:
            self.kept += 1
            return False
        if not self.dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_symlink():
                path.unlink()
            tmp = path.with_name(path.name + ".import-tmp")
            tmp.write_bytes(body)
            os.replace(tmp, path)
        self.written += 1
        return True

    def copy(self, src: Path, dst: Path) -> bool:
        if dst in self.seen:                          # a STEP many footprints share: looked at once a run
            return False
        self.seen.add(dst)
        if dst.is_file() and not dst.is_symlink() and dst.stat().st_size == src.stat().st_size \
                and dst.read_bytes() == src.read_bytes():
            self.kept += 1
            return False
        return self.bytes(dst, src.read_bytes())

    def link(self, target: str, path: Path) -> bool:
        if path.is_symlink() and os.readlink(path) == target:
            self.kept += 1
            return False
        if not self.dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_symlink() or path.exists():
                path.unlink()
            os.symlink(target, path)
        self.written += 1
        return True

    def unlink(self, path: Path) -> bool:
        """A symlink an earlier run wrote that this run would not (a datasheet no longer found)."""
        if not path.is_symlink():
            return False
        if not self.dry:
            path.unlink()
        self.written += 1
        return True


_FP_PREFIX = re.compile(r"^(?:R|C|L|D|LED|Fuse|Texas|CP)_")
_PKG_TOKEN = re.compile(r"\d{4}|SM[ABC]|(?:[A-Z]{2,}[A-Za-z]*|TO)-?\d+[A-Za-z0-9.-]*")


def package_of(footprint: str) -> str:
    """The package word a KiCad footprint name starts with, the column `parts
    find` matches package = '0603' against: 'Resistor_SMD:R_0603_1608Metric'
    -> '0603', 'Package_SO:SOIC-8_3.9x4.9mm_P1.27mm' -> 'SOIC-8',
    'Package_DFN_QFN:QFN-28-1EP_4x4mm...' -> 'QFN-28-EP'; a name with no
    package word (a JST header) is its own package. cloud-parts' rule
    (lib/eval_parts.package_of), so both searches read a part alike."""
    if not footprint:
        return ""
    name = _FP_PREFIX.sub("", footprint.split(":")[-1])
    tok = name.split("_")[0]
    if not _PKG_TOKEN.fullmatch(tok):
        return name
    return re.sub(r"-1EP$", "-EP", tok)


def params_of(row: dict) -> dict:
    """A table row's params as `parts find` reads them: the kind and every
    field read as a value; a field read as null (not stated, with its
    reason) is left out, so the search keeps the part as "may fit". As
    cloud-parts' lib/eval_parts.part_of builds them; the schema is the same
    parts_params.json."""
    params = {"kind": row["kind"]}
    for f, cell in (row.get("fields") or {}).items():
        if isinstance(cell, dict) and cell.get("value") is not None:
            params[f] = cell["value"]
    return params


def _git_head(cloud: Path) -> tuple[str, str]:
    try:
        r = subprocess.run(["git", "-C", str(cloud), "log", "-1", "--format=%h %cs"],
                           capture_output=True, text=True, timeout=20)
        sha, date = (r.stdout.split() + ["", ""])[:2]
        return sha, date
    except (OSError, subprocess.SubprocessError):
        return "", ""


def _description(kind: str, params: dict, title: str | None, sym_desc: str) -> str:
    """What the part is, in words sim reads for polarity (NPN, P-channel),
    then the datasheet's own title or KiCad's description."""
    words = {"bjt": {"npn": "NPN", "pnp": "PNP", "npn_pnp": "NPN/PNP"}.get(params.get("polarity"), ""),
             "mosfet": {"n": "N-channel", "p": "P-channel", "n_p": "N- and P-channel"}.get(params.get("channel"), "")}
    head = " ".join(w for w in (kind.replace("_", " "), words.get(kind, "")) if w)
    tail = (title or sym_desc or "").strip()
    return f"{head}: {tail}" if tail else head


def pins_md(mpn: str, d: dict, sel: dict, sym_ref: str, extracted: str) -> str:
    """The pin table stub: each pin's row with its type and direction from
    the KiCad symbol, every Limit cell empty -- not stated, which is what
    parts_cache reads an empty cell as. Nothing here is from the datasheet;
    the stub says so in its own words."""
    kind = d["params"].get("kind", "")
    analog = kind in _ANALOG
    rows, supplies, seen = [], [], set()
    for p in sorted(d["symbol"]["pins"], key=lambda p: (0, int(p["number"])) if p["number"].isdigit() else (1, p["number"])):
        if p["number"] in seen or not p["number"]:
            continue
        seen.add(p["number"])
        k, name = p.get("kicad_type", ""), p["name"]
        if k == "power_in":
            t, dr = ("ground", "-") if _GROUND.match(name) else ("power_in", "in")
            if t == "power_in" and re.fullmatch(r"[A-Za-z0-9_+]+", name):
                supplies.append(f"{p['number']} ({name})")
        elif k == "power_out":
            t, dr = "power_out", "out"
        elif k == "input":
            t, dr = ("analog_in" if analog else "logic_in"), "in"
        elif k in ("output", "tri_state"):
            t, dr = ("analog_out" if analog else "logic_out"), "out"
        elif k in ("open_collector", "open_emitter"):
            t, dr = "logic_od", "out"
        elif k == "bidirectional":
            t, dr = "logic_io", "inout"
        elif k == "no_connect":
            t, dr = "nc", "-"
        else:
            t, dr = "passive", "-"
        if _GROUND.match(name) and t in ("passive", "power_in"):
            t, dr = "ground", "-"
        cell = name.replace("|", "/")
        rows.append(f"| {p['number']} | {cell} | {t} | {dr} |  | KiCad type {k or '?'} | KiCad symbol {sym_ref} |")
    title = (d.get("description") or "").replace("\n", " ")
    rev = (sel.get("revision_or_date") or "").strip()
    head = [f"# {mpn} — {title}", "",
            "- datasheet: datasheet.pdf" + (f" — {rev}" if rev else ""),
            f"- package: {d.get('package') or ''}"]
    if supplies:
        head.append("- supply pin: " + ", ".join(supplies))
    split = (d.get("_filed") or {}).get("supply_unit")
    if split:
        head.append(f"- supply unit: {split['suffix']} — "
                    + ", ".join(f"{n} ({nm})" for n, nm in zip(split["pins"], split["names"]))
                    + ", drawn apart from the amplifier by `parts library import`;"
                      " the KiCad symbol draws them on the triangle")
    head += [f"- extracted: {extracted}", "",
             "A stub written by `parts library import` from cloud-parts: the pin rows and types are the KiCad",
             "symbol's, and no limit is stated (every Limit cell is empty). What an output swings to and what",
             "an input survives are still to be read from the datasheet (board-review skill).", "",
             "| Pin | Name | Type | Dir | Swing / Limit | Notes | Source |",
             "|-----|------|------|-----|---------------|-------|--------|"]
    return "\n".join(head + rows) + "\n"


def convert(cloud: Path, view: Path, sel: dict, row: dict, titles: dict, w: Writer, extracted: str,
            pc, roots: list[tuple[Path, str]] | None = None) -> dict:
    """One part into the view. -> what was done, for the table and import.json."""
    if roots is None:
        roots = datasheet_roots(cloud)
    mpn = row["mpn"]
    folder_name = pc.dirname(mpn)
    fpn = pc.footprint_name(mpn)
    sym_ref = sel.get("kicad_symbol") or ""
    fp_ref = sel.get("footprint") or ""
    if not sym_ref:
        raise Skip("no KiCad symbol named in selection.csv")
    if not fp_ref:
        raise Skip("no KiCad footprint named in selection.csv")
    draw, node, notes = resolve(cloud, sym_ref)
    props = _props(draw)
    props.update(_props(node))
    sym, units, dropped = read_symbol(draw)
    if not sym["pins"]:
        raise Skip(f"symbol {sym_ref} has no pins")
    lib, _, name = fp_ref.partition(":")
    fp_file = cloud / "kicad" / "footprints" / f"{lib}.pretty" / f"{name}.kicad_mod"
    if not fp_file.is_file():
        raise Skip(f"footprint {fp_ref} not in cloud-parts' kicad/footprints")
    footprint = read_footprint(fp_file)
    if not footprint["pads"]:
        raise Skip(f"footprint {fp_ref} has no pads")
    footprint["name"] = fpn
    params = params_of(row)
    kind = params.get("kind") or row.get("kind") or "other"
    ctype, cat = KIND_MAP.get(kind, ("Integrated Circuits", ""))
    if kind == "diode" and params.get("type") in _DIODE_CAT:
        cat = _DIODE_CAT[params["type"]]
    if kind == "switch" and params.get("style") in _SWITCH_CAT:
        cat = _SWITCH_CAT[params["style"]]
    # a single amplifier's supply pins off the triangle and into a unit of
    # their own (supply_unit): the part arrives as A the amplifier and B the
    # supply, the way KiCad's own dual arrives
    supply = supply_unit(kind, params, sym, units)
    if supply:
        for p in supply:
            p["owner_part_id"] = 2
        units = 2
    # the STEP: cloud-parts' model, named by the footprint, when it is there
    src_fp = fp_file.read_text(encoding="utf-8")
    m = _MODEL.search(src_fp)
    step_name, step_src = None, None
    if m:
        rel = m.group(1).replace("${CLOUD_PARTS}/", "")
        cand = cloud / rel
        if cand.is_file():
            step_src, step_name = cand, cand.name
    ref = (props.get("Reference") or "U").rstrip("?") or "U"
    sym_desc = props.get("Description", "")
    d = {"lcsc_id": "", "manufacturer": sel.get("manufacturer") or "", "mpn": mpn,
         "description": _description(kind, params, titles.get(mpn), sym_desc),
         "datasheet_url": sel.get("final_url") or sel.get("source_url") or "",
         "jlcpcb_part_number": "", "jlcpcb_basic_part": False,
         "package": name, "ref_des": ref, "component_type": ctype, "category": cat,
         "value": value_of(params), "part_count": units,
         "symbol": sym, "footprint": footprint, "model_3d": None}
    if step_name:
        place = model_place(src_fp)
        d["model_3d"] = {"step_url": "", "step_file_path": f"model/{step_name}",
                         "rotation": place.get("rotation", {"x": 0.0, "y": 0.0, "z": 0.0}),
                         "offset": place.get("offset", {"x": 0.0, "y": 0.0, "z": 0.0}),
                         "bbox_center": None, "width": None, "height": None, "seated": True,
                         "seat_note": "KiCad's library footprint seats its own model; the footprint's model line is authoritative"}
    if units > 1:
        d["units"] = {"source": "easyeda", "list": [{"suffix": string.ascii_uppercase[i], "owner": i + 1}
                                                     for i in range(units)]}
    d["_filed"] = {"from": f"cloud-parts {sym_ref} {fp_ref}", "by": "parts library import", "converter": "cloud-parts",
                   "kicad_symbol": sym_ref, "kicad_footprint": fp_ref}
    if notes.get("flattened"):
        d["_filed"]["flattened_from"] = notes["flattened"]
    if supply:
        # so the second unit is read as this tool's doing and not as KiCad's
        # own drawing: KiCad draws these pins on the triangle
        d["_filed"]["supply_unit"] = {
            "suffix": string.ascii_uppercase[1], "pins": [p["number"] for p in supply],
            "names": [p["name"] for p in supply],
            "why": f"{sym_ref} draws the supply pins on the amplifier body; `parts library import` "
                   "gives them a unit of their own, where KiCad's own Opamp_Dual draws a dual's "
                   "supply unit (the author 2026-11-24)"}
    d["specs"] = {"KiCad symbol": sym_ref, "KiCad footprint": fp_ref}
    d["ratings"] = ratings_of(params)
    d["params"] = params
    d["params_filed"] = {"by": "cloud-parts",
                         "from": "table/%s.jsonl (values read from the datasheet, each cited by page)" % kind}
    d["jlc_package"] = package_of(fp_ref)
    comp = ComponentData.model_validate(d)                       # the shape sch reads, or Skip
    # a pin the board has no pad for is a net that is never made: the symbol
    # and footprint cloud-parts pairs disagree (MAX3232 on SOIC-8), and
    # filing it would draw a sheet whose board is missing connections
    pad_nums = {p["number"] for p in footprint["pads"] if p["number"]}
    unpadded = sorted({p["number"] for p in sym["pins"] if p.get("kicad_type") != "no_connect"} - pad_nums - {""},
                      key=lambda n: (len(n), n))
    if unpadded:
        raise Skip(f"symbol pin {','.join(unpadded)} has no pad on footprint {fp_ref} "
                   "(cloud-parts' symbol and footprint disagree)")
    # -- the part folder
    pdir = view / "parts" / folder_name
    w.text(pdir / "part.json", json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    w.text(pdir / "pins.md", pins_md(mpn, d, sel, sym_ref, extracted))
    found = find_datasheet(sel.get("datasheet_path") or "", roots)
    has_ds = found is not None
    if found:
        w.link(str(found[0]), pdir / "datasheet.pdf")
    else:
        w.unlink(pdir / "datasheet.pdf")
    if step_name:
        w.link(os.path.join("..", "..", "..", "kicad", f"{LIB}.3dshapes", step_name), pdir / "model" / step_name)
        w.copy(step_src, view / "kicad" / f"{LIB}.3dshapes" / step_name)
    # -- the footprint, KiCad's own
    w.text(view / "kicad" / f"{LIB}.pretty" / f"{fpn}.kicad_mod", footprint_text(src_fp, fpn, mpn, step_name))
    return {"mpn": mpn, "folder": folder_name, "kind": kind, "units": units, "comp": comp, "d": d,
            "supply_unit": bool(supply),
            "flattened": notes.get("flattened", ""), "model": bool(step_name), "datasheet": has_ds,
            "datasheet_root": found[1] if found else None, "datasheet_named": bool(sel.get("datasheet_path")),
            "dropped": dropped,
            "power_pins": sum(1 for p in sym["pins"] if p.get("kicad_type") in ("power_in", "power_out"))}


def symbol_nodes(done: list[dict], units_mod) -> list[list]:
    """Every converted part's symbol for PARTS.kicad_sym, as lcsc2kicad writes
    a design's own symbol file; a part of several units gets one numbered
    body per unit, as sch writes a split part into a sheet."""
    out = []
    for r in sorted(done, key=lambda r: symbol_name(r["comp"])):
        comp, d = r["comp"], r["d"]
        name = symbol_name(comp)
        kind = "passive" if len(comp.symbol.pins) == 2 else "ic"
        fp = f"{LIB}:{d['footprint']['name']}"
        if r["units"] > 1:
            comps = [ComponentData.model_validate(units_mod.derive(d, u["suffix"])) for u in d["units"]["list"]]
            first = symbol_node(comps[0], name, kind, comp.value or "", footprint=fp)
            node = [e for e in first if not (isinstance(e, list) and e and e[0] == "symbol")]
            for i, c in enumerate(comps, 1):
                n = symbol_node(c, name, kind, comp.value or "", footprint=fp)
                shapes = []
                for k in (e for e in n if isinstance(e, list) and e and e[0] == "symbol"):
                    shapes += k[2:]
                node.append(["symbol", Str(f"{name}_{i}_1")] + shapes)
        else:
            node = symbol_node(comp, name, kind, comp.value or "", footprint=fp)
        out.append(node)
    return out


def stock(view: Path, w: Writer) -> list[str]:
    """The stock footprints pcb places by name from PARTS.pretty (a fiducial, the
    mounting holes): vendor/kicad-footprints, KiCad's own library."""
    got = []
    for f in sorted(STOCK.glob("*.pretty/*.kicad_mod")):
        w.copy(f, view / "kicad" / f"{LIB}.pretty" / f.name)
        got.append(f.stem)
    return got


def run(cloud: Path, view: Path, only: set[str] | None = None, quiet: bool = False, dry: bool = False,
        datasheets: Path | None = None) -> int:
    roots = datasheet_roots(cloud, datasheets)
    cloud, view = cloud.resolve(), view.resolve()
    if not (cloud / "selection.csv").is_file():
        raise SystemExit(f"{cloud}: no selection.csv -- not a cloud-parts checkout")
    try:
        view.relative_to(cloud)
        raise SystemExit(f"{view} is inside the cloud-parts checkout; the view goes elsewhere")
    except ValueError:
        pass
    pc = cache()
    sel = {r["mpn"]: r for r in csv.DictReader((cloud / "selection.csv").open(encoding="utf-8"))}
    tpath = cloud / "lib" / "datasheet_titles.json"
    titles = json.loads(tpath.read_text(encoding="utf-8")) if tpath.is_file() else {}
    rows = []
    for t in sorted((cloud / "table").glob("*.jsonl")):
        for line in t.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    in_table = {r["mpn"] for r in rows}
    sha, date = _git_head(cloud)
    extracted = date or datetime.date.today().isoformat()
    extracted = f"{extracted} (the KiCad symbol in cloud-parts{' ' + sha if sha else ''}; not read from the datasheet)"
    w = Writer(dry)
    done, skipped, folders = [], [], {}
    for row in sorted(rows, key=lambda r: r["mpn"]):
        mpn = row["mpn"]
        if only and mpn not in only and pc.dirname(mpn) not in only:
            continue
        if mpn not in sel:
            skipped.append((mpn, "in table/ but not in selection.csv"))
            continue
        fn = pc.dirname(mpn)
        if fn in folders:
            skipped.append((mpn, f"folder {fn} is already {folders[fn]}'s"))
            continue
        try:
            r = convert(cloud, view, sel[mpn], row, titles, w, extracted, pc, roots)
        except Skip as e:
            skipped.append((mpn, str(e)))
            continue
        except Exception as e:                       # one part never stops the rest; its reason is reported
            skipped.append((mpn, f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"))
            continue
        folders[fn] = mpn
        done.append(r)
    for mpn in sorted(set(sel) - in_table):
        if not only or mpn in only:
            skipped.append((mpn, "in selection.csv but no table row"))
    stock_fps = stock(view, w)
    if done:
        from .library import units as _units
        nodes = symbol_nodes(done, _units())
        w.text(view / "kicad" / f"{LIB}.kicad_sym", symbol_library(nodes))
    w.text(view / "kicad" / "NOTICE.txt", NOTICE % {"cloud": cloud, "sha": sha or "?"})
    stale, kept_other = [], []
    pdir = view / "parts"
    if pdir.is_dir() and not only:
        # a folder an earlier run wrote for a part this run did not (gone from
        # cloud-parts, or skipped now): taken out with its own footprint, so the
        # view says what cloud-parts says. A folder this tool did not write is
        # never touched, only named.
        mine = {r["folder"] for r in done}
        for p in sorted(pdir.iterdir()):
            if not p.is_dir() or p.name in mine:
                continue
            try:
                ours = json.loads((p / "part.json").read_text(encoding="utf-8"))["_filed"]["by"] == "parts library import"
            except (OSError, ValueError, KeyError, TypeError):
                ours = False
            if not ours:
                kept_other.append(p.name)
                continue
            stale.append(p.name)
            if not dry:
                import shutil
                shutil.rmtree(p)
                fp = view / "kicad" / f"{LIB}.pretty" / f"{pc.footprint_name(p.name)}.kicad_mod"
                if fp.is_file():
                    fp.unlink()
    record = {"from": str(cloud), "commit": sha, "written": datetime.date.today().isoformat(),
              "by": "parts library import", "parts": len(done), "skipped": [{"mpn": m, "why": y} for m, y in skipped],
              "multi_unit": sorted(r["mpn"] for r in done if r["units"] > 1),
              "supply_unit_split": sorted(r["mpn"] for r in done if r["supply_unit"]),
              "flattened": sorted(r["mpn"] for r in done if r["flattened"]),
              "no_model": sorted(r["mpn"] for r in done if not r["model"]),
              "no_datasheet": sorted(r["mpn"] for r in done if not r["datasheet"]),
              "datasheets": datasheet_record(roots, done),
              "stacked_pins_expanded": sorted(r["mpn"] for r in done if r["dropped"]["stacked"]),
              "demorgan_bodies_dropped": sorted(r["mpn"] for r in done if r["dropped"]["demorgan"]),
              "stock_footprints": stock_fps, "removed": stale, "not_ours": kept_other}
    if not only:
        w.text(view / "import.json", json.dumps(record, indent=1) + "\n")
    report(record, done, skipped, w, view, quiet)
    return 0 if done else 1


def datasheet_record(roots: list[tuple[Path, str]], done: list[dict]) -> dict:
    """Where the datasheets were looked for and found, for import.json and the summary."""
    found = [0] * len(roots)
    for r in done:
        if r["datasheet_root"] is not None:
            found[r["datasheet_root"]] += 1
    return {"named": sum(1 for r in done if r["datasheet_named"]), "linked": sum(found),
            "looked_in": [{"path": str(p), "as": how, "found": n} for (p, how), n in zip(roots, found)]}


def datasheet_line(rec: dict, parts: int) -> str:
    if not rec["linked"]:
        where = ", ".join(f"{e['path']} ({e['as']})" for e in rec["looked_in"])
        return (f"datasheets none found, looked under {where}; the parts are usable without them "
                f"(clone cloud-datasheets beside cloud-parts, or --datasheets DIR)")
    where = "; ".join(f"{e['found']} under {e['path']} ({e['as']})" for e in rec["looked_in"] if e["found"])
    return f"datasheets{rec['linked']:5d} of {parts} parts linked ({rec['named']} name one): {where}"


NOTICE = """kicad/ in this view was written by `parts library import` from cloud-parts
(%(cloud)s, commit %(sha)s).

PARTS.pretty, PARTS.3dshapes and the symbols in PARTS.kicad_sym come from KiCad's own
libraries (kicad-symbols, kicad-footprints, kicad-packages3D), as cloud-parts
carries them: CC-BY-SA 4.0 with the KiCad libraries exception (see
cloud-parts' LICENSES/KiCad-libraries.md and NOTICE). Changed here: each
footprint renamed to its part number, its Value set to that number and its
model path pointed at ${PARTS_LIB}/PARTS.3dshapes; each symbol redrawn by
lcsc2kicad's writer from the part's part.json. The Fiducial and MountingHole
footprints are KiCad's, from tools' vendor/kicad-footprints, unchanged.
"""


def report(record: dict, done: list, skipped: list, w: Writer, view: Path, quiet: bool) -> None:
    by_kind: dict[str, int] = {}
    for r in done:
        by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
    if not quiet:
        width = max([len(k) for k in by_kind] + [4])
        print(f"{'kind':<{width}}  parts")
        for k in sorted(by_kind):
            print(f"{k:<{width}}  {by_kind[k]:5d}")
        print()
    print(f"written   {len(done):5d} parts into {view}")
    print(f"  multi-unit {len(record['multi_unit'])} ({len(record['supply_unit_split'])} of them a single amplifier "
          f"given a supply unit), flattened from a parent symbol {len(record['flattened'])}, "
          f"no 3D model {len(record['no_model'])}, no datasheet {len(record['no_datasheet'])}, "
          f"De Morgan body dropped {len(record['demorgan_bodies_dropped'])}, "
          f"stacked pins expanded {len(record['stacked_pins_expanded'])}")
    print(f"  stock footprints {len(record['stock_footprints'])}: {' '.join(record['stock_footprints']) or 'none (vendor/kicad-footprints missing)'}")
    print(f"  files written {w.written}, already as they are {w.kept}" + ("  (dry run: nothing written)" if w.dry else ""))
    print(datasheet_line(record["datasheets"], len(done)))
    reasons: dict[str, list[str]] = {}
    for mpn, why in skipped:
        head, _, tail = why.partition(" (")
        key = re.sub(r"\bpin \S+", "pin N", re.sub(r"\b(symbol|footprint) (?!pin\b)\S+", r"\1 X", head))
        key += " (" + tail if tail else ""
        reasons.setdefault(key, []).append(mpn)
    print(f"skipped   {len(skipped):5d}")
    for why, ms in sorted(reasons.items(), key=lambda kv: -len(kv[1])):
        print(f"  {len(ms):4d}  {why}: {' '.join(ms[:8])}{' ...' if len(ms) > 8 else ''}")
    if record["removed"]:
        print(f"removed   {len(record['removed']):5d} folders an earlier run wrote for parts not written now: "
              f"{' '.join(record['removed'][:8])}{' ...' if len(record['removed']) > 8 else ''}")
    if record["not_ours"]:
        print(f"left      {len(record['not_ours']):5d} folders this import did not write (untouched): "
              f"{' '.join(record['not_ours'][:8])}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sch.cloud_parts", description=__doc__.split("\n\n")[0])
    ap.add_argument("cloud", type=Path, help="the cloud-parts checkout")
    ap.add_argument("--into", type=Path, required=True, help="the view to write (a parts repo: parts/ and kicad/)")
    ap.add_argument("--datasheets", type=Path, default=None,
                    help="the cloud-datasheets checkout (default: $CLOUD_DATASHEETS, then ../cloud-datasheets "
                         "beside CLOUD_PARTS, then CLOUD_PARTS itself); none found is not an error")
    ap.add_argument("--only", default="", help="comma-separated MPNs (or folder names); the rest are left alone")
    ap.add_argument("--quiet", action="store_true", help="no per-kind table")
    ap.add_argument("--dry-run", action="store_true", help="count what would be written; write nothing")
    a = ap.parse_args(argv)
    only = {s.strip() for s in a.only.split(",") if s.strip()} or None
    return run(a.cloud, a.into, only, a.quiet, a.dry_run, a.datasheets)


if __name__ == "__main__":
    sys.exit(main())
