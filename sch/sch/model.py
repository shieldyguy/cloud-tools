# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Neutral schematic model: circuit (what connects) and layout (where).

Units: mm, Y up. A part's local frame is its filed symbol scaled by
0.254 with Y negated. Placement applies hflip, then rotation (radians,
counter-clockwise), then translation.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

from lcsc2kicad.part import ComponentData, Pin

S = 0.254          # part unit -> mm
GRID = 2.54        # 100 mil: one "grid" of pin-blocks.md, and every spacing rule is still this many
PLAN = GRID / 2    # the grid a coordinate is snapped to: the half cell, KiCad's own 50 mil (claims.CELL)

PinRef = tuple[str, str]   # (refdes, pin number)


KINDS = ("ic", "connector", "passive")

# a filed part's ratings (part.json `ratings`, `parts ratings`) as KiCad
# symbol fields; only Voltage is ever shown (Part.rating)
RATING_FIELDS = (("voltage", "Voltage"), ("tolerance", "Tolerance"), ("tempco", "Tempco"),
                 ("power", "Power"), ("current", "Current"))
_CONNECTOR = {"J", "P", "CN", "X", "CON", "JP"}
_PASSIVE = {"R", "C", "L", "D", "F", "FB", "Z", "TH"}   # TH: a thermistor (nopart.py files one as TH)
_SMALL = {"RV", "VR", "RP"}          # pots and trimmers: passive when wired across two nets
_SWITCH = {"SW", "S", "BTN"}         # switches: no voltage line under the value (Part.rating)
# a transistor (Q) and a relay or solid-state relay (K) are drawn as a chip is -- a body with
# its pins on sides and ends, `templates.transistor_shape` among them. A two-pin Q (a
# phototransistor with no base pin: BPW85B on lm331-light-to-frequency) is a two-terminal
# part, drawn as a photodiode is: passive
_DEVICE = {"Q", "K"}
# the parts that print no part number unless their line asks: a resistor's and a capacitor's
# value says what it is; every other part's part number is what it is
_NO_PN = {"R", "RN", "C"}


def pn_by_default(ref: str, mpn: str) -> bool:
    """Whether a part prints its part number when its line says nothing:
    every part but the resistors and capacitors, and never a NO PART
    position, which has none."""
    import re as _re
    m = _re.match(r"[A-Za-z]+", ref or "")
    return bool(mpn) and not mpn.upper().startswith("NOPART-") and (m.group(0).upper() if m else "") not in _NO_PN


def classify_ref(ref: str, npins: int, two_nets: bool | None = None) -> str | None:
    """connector | passive | ic from the refdes prefix and pin count, or
    None when the prefix says nothing (Y1, RN1): the circuit file then has
    to say `kind=`. The placer and the checker both call this; they must
    never disagree about a part's kind."""
    import re as _re
    m = _re.match(r"[A-Za-z]+", ref)
    prefix = (m.group(0) if m else "").upper()
    if prefix in _CONNECTOR:
        return "connector"
    if prefix in _PASSIVE:
        if npins == 2:
            return "passive"
        return "passive" if (npins <= 4 and two_nets) else "ic"
    if prefix in _SWITCH and os.environ.get("SCH_SWITCH_KIND", "1") != "0":
        # a push button across two nets is a two-terminal part (A-B one node, C-D the other):
        # every library switch was filed so by hand, kind=passive; a switch on more nets is a body
        if npins == 2:
            return "passive"
        return "passive" if (npins <= 4 and two_nets) else "ic" if two_nets is not None else None
    if prefix in _SMALL:
        if two_nets is None:
            return "ic"
        return "passive" if (npins <= 4 and two_nets) else "ic"
    if prefix in _DEVICE and npins == 2 and os.environ.get("SCH_TWO_PIN_Q", "1") != "0":
        return "passive"
    if prefix in _DEVICE or prefix == "U" or prefix == "IC":
        return "ic"
    return None


@dataclass
class Part:
    ref: str
    ident: str              # what the circuit file names the part by: an LCSC id or an MPN, as typed
    value: str
    comp: ComponentData
    kind: str = ""          # "ic" | "connector" | "passive" | "port"
    declared: str = ""      # kind= from the circuit file, when given
    side: str = "top"       # side=bottom on the part line: the board seeds it on the bottom
    label: str = ""         # label= on the part line: a name (CHAIN_A, RATE); never the value
    show_pn: bool = False   # print the part number: every part but a resistor or capacitor, unless pn=hide or `hide pn`
    pn_under: bool = False  # the part number on the line under the value (the default, and pn=under); pn=show joins them with a colon
    show_rating: bool = True   # print a passive's voltage under its value; `hide rating` or rating=hide turns it off
    # A split part (`parts split`): U1A and U1B are two placements of one
    # component. base_ref is what the board and the BOM see; unit is
    # 1-based and 0 when the part is whole.
    base_ref: str = ""
    unit: int = 0
    # A unit with one pin in and one out of a split part one of whose other
    # units here is an amplifier (LM13700's Darlington buffer beside its
    # OTA): set by circuit.load, read by templates.amp_shape as an
    # amplifier of one input, a section of the amplifier's signal path.
    buffer: bool = False
    ratings: dict = field(default_factory=dict)   # part.json `ratings`: voltage, tolerance, tempco, power, current

    @property
    def rating(self) -> str:
        """The line printed under a passive's value: its voltage rating.
        Empty when
        the value is not shown or the part files no voltage. Never on a
        switch: JLC files a contact rating ("12V" on the BOOT tactile and
        every TM-001-M-02, faders) that reads as the switch's value;
        a switch shows its label or nothing. The rating stays a hidden
        field."""
        import re as _re
        v = self.ratings.get("voltage", "")
        m = _re.match(r"[A-Za-z]+", self.base_ref or self.ref)
        if m and m.group(0).upper() in _SWITCH:
            return ""
        shown = self.value or self.label or (self.show_pn and self.comp.mpn)
        return v if v and self.kind == "passive" and shown and self.show_rating else ""

    @property
    def note(self) -> str:
        """A NO PART position's need, the line under its "NO PART": a
        NOPART- part's value "NO PART RF choke" prints as "NO PART" over
        "RF choke" (the drafter asked it on two lines on gali-s66 and
        gva-63, and one line ran a long need off the tile)."""
        if not (self.comp.mpn or self.ident or "").upper().startswith("NOPART-"):
            return ""
        v = (self.value or "").strip()
        return v[len("NO PART"):].strip(" :") if v.upper().startswith("NO PART ") else ""

    @property
    def pn_line(self) -> str:
        """pn=under: the part number on the line under the value ("10kΩ"
        over "MCP41010-I/SN"; the drafter asked it on two lines on
        mcp41010 rheostat, where pn=show joined them with a colon).
        Empty when there is no value to stand under, or it is the value,
        or the line is taken: a passive's voltage or a NO PART need stands
        there and the part number joins the value with a colon instead."""
        if not (self.show_pn and self.pn_under) or self.rating or self.note:
            return ""
        name = self.value or self.label
        mpn = self.comp.mpn or ""
        return mpn if name and mpn and mpn != name else ""

    @property
    def line2(self) -> str:
        """The line printed under the value, in the Voltage spot: a
        passive's voltage rating, a NO PART position's need (`note`), or
        a part number printed under its value (`pn_line`)."""
        return self.rating or self.note or self.pn_line

    @property
    def line2_field(self) -> str:
        """The KiCad field the second line is written to."""
        return "Voltage" if self.rating else "Need" if self.note else "PN"

    @property
    def text(self) -> str:
        """What the sheet shows in the value field: the part's value, else its
        label; with show_pn, that and the part number: "P-FET: AO4407A".
        A NO PART position shows "NO PART", its need on the line under it."""
        name = "NO PART" if self.note and not self.rating else (self.value or self.label)
        mpn = self.comp.mpn if self.show_pn else ""
        if not mpn or mpn == name or self.pn_line:
            return name
        return f"{name}: {mpn}" if name else mpn

    @property
    def lcsc_id(self) -> str:
        """The filed part's LCSC id, from part.json; empty when none was
        filed. Never the circuit's token: a part named by MPN has no id
        until the library says so (D11 on the flux module)."""
        return self.comp.lcsc_id or ""


@dataclass
class Net:
    name: str
    pins: list[PinRef]
    power: bool = False     # drawn as ports at every pin, never as a wire
    reference: str = ""     # "up" or "down": a reference net, its own symbol standing that way (`reference` line)


@dataclass
class Circuit:
    title: str
    parts: dict[str, Part]
    nets: list[Net]
    warnings: list[str] = field(default_factory=list)
    blocks: dict = field(default_factory=dict)     # name -> [refs], from `block` lines
    plan: str = ""                                 # the chillest way to get this done, from `plan` lines
    wrong_parts: list = field(default_factory=list)  # passives whose value is not their part number's (circuit.load)
    rules: list = field(default_factory=list)      # the placement vocabulary, from face/drops/rail/room/group/column/clear
    jumpers: set = field(default_factory=set)      # refs said kind=jumper: strap headers, no ground pin owed
    dnp: set = field(default_factory=set)          # refs whose part line says dnp: drawn and placed, not fitted
    holes: set = field(default_factory=set)        # refs whose part line says holes: footprint on the board, nothing fitted, off the BOM
    power_order: list = field(default_factory=list)  # the power line's nets in the order written
    devboard: bool = False                         # `devboard`: connectors held to GND, supply, signals
    labels: dict = field(default_factory=dict)     # net -> the text its labels read on the sheet (`label NET TEXT`)
    bypass_apart: bool = False                     # `bypass apart`: the declared caps drawn apart from their pins
    bypass_near: bool = False                      # `bypass near`: a lone cap on an end pin close to the pin's column
    ground_level: bool = False                     # `ground level`: a chip's bottom ground pins on the anchor's one ground baseline
    pin_text: dict = field(default_factory=dict)   # ref -> {"numbers"|"names": shown}, the circuit file's `numbers REF off` lines
    open_pins: set = field(default_factory=set)    # {(ref, pin number)} the file leaves open on purpose (`open U1.6`)
    joined: set = field(default_factory=set)       # nets whose output pins are joined on purpose (`joined VO`)

    def label_net(self, text: str) -> str:
        """The net a label reading `text` stands for: the net whose
        `label` line says that text, else the text itself."""
        for net, t in self.labels.items():
            if t == text:
                return net
        return text

    def net_of(self, ref: str, pin: str) -> Net | None:
        for n in self.nets:
            if (ref, pin) in n.pins:
                return n
        return None


@dataclass
class Placement:
    ref: str
    x: float = 0.0
    y: float = 0.0
    angle: float = 0.0      # radians CCW
    hflip: bool = False
    text_side: int = 1      # +1: refdes/value to the right of a standing part, -1: left
    texts: dict | None = None   # a pull's record of where the person left Reference/Value: {key: [dx, dy, rot, [justify...]]}, mm from the origin, Y up
    absorbed: list | None = None   # a pull's record of the turn and mirror KiCad had on the instance, so a second pull adds nothing


@dataclass
class Port:
    """A one-pin net port. The pin tip is the part origin."""
    id: str                 # refdes-like, unique
    net: str
    kind: str               # "vcc" | "gnd" | "net"
    x: float
    y: float
    angle: float = 0.0


# Wire endpoints: ("pin", ref, pinnum) | ("port", port_id) | ("wire", wire_index, point_index)
End = tuple


@dataclass
class Wire:
    net: str
    points: list[tuple[float, float]]
    end1: End
    end2: End
    drawn: bool = False     # the placer's, a paste's or a pull's, not this router's: --rewire keeps it


def snap_quarter(angle: float) -> float:
    """A quarter turn written to four decimals (an Angle of 4.7124)
    becomes the exact multiple of pi/2; any other angle is returned as is."""
    q = angle / (math.pi / 2)
    return round(q) * (math.pi / 2) if abs(q - round(q)) < 1e-3 else angle


def turn(angle: float) -> tuple[float, float]:
    """cos and sin, exact at quarter turns: cos(4.7124) is -1e-5, and a pin
    20 units out then lands 0.0001 mm off its wire, which KiCad reads as
    unconnected (node board's C1 and R1)."""
    q = angle / (math.pi / 2)
    if abs(q - round(q)) < 1e-3:
        return [(1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0)][int(round(q)) % 4]
    return math.cos(angle), math.sin(angle)


@dataclass
class Layout:
    circuit: Circuit
    placements: dict[str, Placement]
    ports: list[Port] = field(default_factory=list)
    wires: list[Wire] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    port_rects: list[tuple[float, float, float, float]] = field(default_factory=list)
    claims: object = None          # claims.Claims, created by the placer
    port_for: dict = field(default_factory=dict)   # (ref, pin) -> port id, placed with the part
    port_seq: int = 0                              # ids never repeat, even after a port is dropped
    bus_caps: set = field(default_factory=set)     # decoupling caps whose VCC pin joins the IC's feed wire
    # typed outcomes: what the search scores and the build fails on.
    # warnings are the report for a person; nothing decides on their text.
    spare: list = field(default_factory=list)      # refs that found no slot and sit in the spare row
    bare: list = field(default_factory=list)       # (ref, pin) with neither a wire nor a port after routing

    def new_port_id(self) -> str:
        self.port_seq += 1
        return f"PORT{self.port_seq}"

    # -- geometry -----------------------------------------------------
    def local_pin_tip(self, part: Part, pin: Pin) -> tuple[float, float]:
        return pin.x * S, -pin.y * S

    def local_pin_body(self, part: Part, pin: Pin) -> tuple[float, float]:
        dx, dy = _ORIENT[pin.orientation]
        return (pin.x - pin.length * dx) * S, -(pin.y - pin.length * dy) * S

    def to_sheet(self, pl: Placement, x: float, y: float) -> tuple[float, float]:
        if pl.hflip:
            x = -x
        c, s = turn(pl.angle)
        return pl.x + x * c - y * s, pl.y + x * s + y * c

    def pin(self, ref: str, num: str) -> Pin:
        for p in self.circuit.parts[ref].comp.symbol.pins:
            if p.number == num:
                return p
        raise KeyError(f"{ref} has no pin {num}")

    def pin_tip(self, ref: str, num: str) -> tuple[float, float]:
        part = self.circuit.parts[ref]
        pl = self.placements[ref]
        return self.to_sheet(pl, *self.local_pin_tip(part, self.pin(ref, num)))

    def pin_dir(self, ref: str, num: str) -> tuple[float, float]:
        """Unit vector pointing out of the part along the placed pin."""
        pl = self.placements[ref]
        dx, dy = _ORIENT[self.pin(ref, num).orientation]
        dy = -dy                    # part units are Y down -> Y up
        if pl.hflip:
            dx = -dx
        c, s = turn(pl.angle)
        return round(dx * c - dy * s, 6), round(dx * s + dy * c, 6)


# direction from body toward pin tip, in part (Y down) units
_ORIENT = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "up": (0.0, -1.0), "down": (0.0, 1.0)}


def snap(v: float, g: float = GRID) -> float:
    """Onto the drawing grid: a column, a row, a gap between two extents."""
    return round(round(v / g) * g, 4)


def snap_pin(v: float) -> float:
    """Onto the planning grid for a coordinate that lines up with a pin: the
    full grid, unless the value already stands exactly on the half cell,
    where it is left. Nothing is ever snapped away from a pin.

    762 symbols of the public library carry a pin an odd number of half
    cells from their origin (KiCad's Device:R, Device:C,
    Device:R_Potentiometer, ...). A two-pin passive copes -- its pins are a
    whole number of grids apart, so the whole part lands on the grid -- but
    a potentiometer's wiper stands 1.5 grids off its other two, and the
    series resistor placed on its row was rounded to the full grid half a
    grid above it: `row-is-node` and `one-wire` both failed and the wire
    came out with a kink at each end.

    The half cell is 1.27 mm, KiCad's own 50 mil and the router's cell
    (claims.CELL), so nothing written here leaves KiCad's grid; and every
    spacing rule is still counted in whole GRIDs, so a rule that said two
    grids still means 5.08 mm."""
    k = round(v / PLAN)
    if abs(v - k * PLAN) < 1e-4 and k % 2:
        return round(k * PLAN, 4)
    return snap(v)
