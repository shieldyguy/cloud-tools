# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Read a .kicad_sch back into a Scene and its nets.

A KiCad sheet carries no net list either: nets are what touches what,
so the same geometry check the other readers use (`touching.connect`)
runs on the placed pins, wires, labels and power symbols. Every
library symbol is embedded in the sheet's lib_symbols, so nothing is
read from any library. Same return shape as check.read, so the build
report, the tiles, score and trace run on the .kicad_sch unchanged.

Frame: the file is mm, Y down; the scene is mm, Y up (y negated), so
`sch look` windows map through kicad_out.sheet_frame the way the
imported ones do.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from lcsc2kicad.part import Arc, Circle, ComponentData, Footprint, Line, Pin, Polyline, Rectangle, Symbol, TextItem

from .touching import connect
from .model import GRID, S, Port, classify_ref
from .scene import MARK_H, Scene, Text, item_from_symbol, port_item
from . import sexpr

# a pin's angle is tip -> body; the part record's orientation is body -> tip
_ORIENT_OF_ANGLE = {0: "left", 180: "right", 90: "down", 270: "up"}
# the part record's Pin (lcsc2kicad.part) has no power type; a supply pin is `unspecified` there
# a global label's shape is the flag's direction; `passive` is a flag with none
_SHAPE_BACK = {"input": "in", "output": "out", "bidirectional": "inout"}
# an open-drain output comes back as an output and keeps what it was in kicad_type, which the
# writer puts back (lcsc2kicad.writers.kicad._pin_type): a sheet read in and written out again
# keeps its wired-OR, and does not come back as a passive pin KiCad's ERC says nothing about
_ELEC_BACK = {"input": "input", "output": "output", "bidirectional": "bidirectional", "passive": "passive",
              "open_collector": "output", "open_emitter": "output",
              "power_in": "unspecified", "power_out": "unspecified", "unspecified": "unspecified"}


def _prop(node: list, key: str) -> list | None:
    for c in node:
        if isinstance(c, list) and c and c[0] == "property" and len(c) > 2 and str(c[1]) == key:
            return c
    return None


def _second_line(node: list) -> list | None:
    """The field printed on the line under the value: the Voltage, the Need
    or the PN, whichever is shown. A connector's filed voltage is written
    hidden beside its shown PN, and taking Voltage first because it was
    there left the part number off every tile (pos-charging's J1, 12/11)."""
    return next((p for p in (_prop(node, k) for k in ("Voltage", "Need", "PN")) if p is not None and not sexpr.hidden(p)), None)


def _name_label(node: list) -> bool:
    """A hidden label the KiCad writer puts on a wire-only net to give it
    the circuit's name (kicad_out._name_labels)."""
    from .kicad_out import NAME_LABEL
    note = _prop(node, "Note")
    return bool(note) and len(note) > 2 and str(note[2]) == NAME_LABEL


def _unit_of(child: list) -> int | None:
    """The unit a lib_symbols child body belongs to, from its NAME_u_b
    suffix. 0 is the body common to every unit; None when the name does
    not carry one."""
    m = re.search(r"_(\d+)_(\d+)$", str(child[1])) if len(child) > 1 else None
    return int(m.group(1)) if m else None


def _unit_count(lib: list) -> int:
    """How many units a lib_symbols entry draws. One for an ordinary
    part; two for a dual op amp split by `parts split`."""
    us = {u for u in (_unit_of(c) for c in sexpr.find(lib, "symbol") if c is not lib) if u}
    return max(us) if us else 1


def _unit_suffix(lib: list | None, unit: int) -> str:
    """KiCad shows unit 2 of U1 as U1B, and that is the refdes sch uses
    for it. Empty for a part drawn as one unit."""
    if lib is None or unit < 1 or _unit_count(lib) < 2:
        return ""
    return chr(ord("A") + unit - 1)


def _entry_pin_text(lib, name: str) -> dict:
    """What KiCad prints of a lib_symbols entry's pins: {"numbers": False}
    for an entry whose (pin_numbers (hide yes)), the same for names; a
    shown switch the entry's name carries (`sch edit "numbers J1"`, the
    _pins-n1 suffix) as True. The tile and the overlap report read the
    sheet through this, so a triac whose A1 and A2 were hidden by
    `names Q2 off` stopped reporting them overlapping (moc3023m-basic)."""
    from .kicad_out import pin_text_of
    out = dict(pin_text_of(name))
    if lib is None:
        return out
    for key, word in (("pin_numbers", "numbers"), ("pin_names", "names")):
        node = sexpr.get(lib, key)
        if node is not None and any((isinstance(h, list) and h and h[0] == "hide" and (len(h) == 1 or str(h[1]) == "yes"))
                                    or (not isinstance(h, list) and str(h) == "hide") for h in node[1:]):
            out[word] = False
    return out


def _symbol(lib: list, unit: int = 0) -> tuple[Symbol, bool, str]:
    """A lib_symbols entry as a symbol in symbol units (Y down), whether it
    is a power symbol, and its value. `unit` picks one unit of a split
    part; 0 takes the whole entry. The units of a multi-unit symbol are
    each drawn about the same origin, so merging them would stack every
    unit's pins on top of the first one's (the dual op amp)."""
    sym = Symbol()
    U = lambda v: v / S
    V = lambda v: -v / S
    for child in sexpr.find(lib, "symbol"):
        if child is lib:
            continue
        u = _unit_of(child)
        if unit and u not in (None, 0, unit):
            continue
        for g in child:
            if not isinstance(g, list) or not g:
                continue
            kind = g[0]
            if kind == "rectangle":
                (x0, y0), (x1, y1) = sexpr.floats(g, "start"), sexpr.floats(g, "end")
                xa, xb = sorted((U(x0), U(x1))); ya, yb = sorted((V(y0), V(y1)))
                sym.rectangles.append(Rectangle(x=xa, y=ya, width=xb - xa, height=yb - ya))
            elif kind == "polyline":
                pts = [(U(float(p[1])), V(float(p[2]))) for p in sexpr.find(sexpr.get(g, "pts") or [], "xy")]
                if len(pts) == 2:
                    sym.lines.append(Line(x1=pts[0][0], y1=pts[0][1], x2=pts[1][0], y2=pts[1][1]))
                elif len(pts) > 2:
                    sym.polylines.append(Polyline(points=pts))
            elif kind == "circle":
                cx, cy = sexpr.floats(g, "center"); r = sexpr.floats(g, "radius", 1)[0]
                sym.circles.append(Circle(cx=U(cx), cy=V(cy), radius=U(r)))
            elif kind == "arc":
                (x1, y1), (xm, ym), (x2, y2) = sexpr.floats(g, "start"), sexpr.floats(g, "mid"), sexpr.floats(g, "end")
                # centre from three points; sweep and size from where the mid point sits
                d = 2 * (x1 * (ym - y2) + xm * (y2 - y1) + x2 * (y1 - ym))
                if abs(d) < 1e-9:
                    sym.lines.append(Line(x1=U(x1), y1=V(y1), x2=U(x2), y2=V(y2))); continue
                ux = ((x1 * x1 + y1 * y1) * (ym - y2) + (xm * xm + ym * ym) * (y2 - y1) + (x2 * x2 + y2 * y2) * (y1 - ym)) / d
                uy = ((x1 * x1 + y1 * y1) * (x2 - xm) + (xm * xm + ym * ym) * (x1 - x2) + (x2 * x2 + y2 * y2) * (xm - x1)) / d
                r = math.hypot(x1 - ux, y1 - uy)
                a1, am, a2 = (math.atan2(y - uy, x - ux) for x, y in ((x1, y1), (xm, ym), (x2, y2)))
                ccw = ((am - a1) % (2 * math.pi)) < ((a2 - a1) % (2 * math.pi))
                span = (a2 - a1) % (2 * math.pi) if ccw else (a1 - a2) % (2 * math.pi)
                sym.arcs.append(Arc(start_x=U(x1), start_y=V(y1), end_x=U(x2), end_y=V(y2), radius=U(r),
                                    large_arc=span > math.pi, sweep=not ccw))
            elif kind == "text":
                x, y = sexpr.floats(g, "at")
                sym.text.append(TextItem(text=str(g[1]), x=U(x), y=V(y)))
            elif kind == "pin":
                x, y, ang = sexpr.floats(g, "at", 3)
                length = sexpr.floats(g, "length", 1)[0]
                orient = _ORIENT_OF_ANGLE.get(int(round(ang)) % 360, "left")
                name = sexpr.get(g, "name"); number = sexpr.get(g, "number")
                sym.pins.append(Pin(number=str(number[1]) if number else "", name=str(name[1]) if name else "",
                                    x=U(x), y=V(y), length=U(length) if length else 0.0, orientation=orient,
                                    electrical_type=_ELEC_BACK.get(str(g[1]), "unspecified"), kicad_type=str(g[1]),
                                    is_hidden=bool(sexpr.get(g, "hide")), show_name=bool(name and str(name[1]))))
    power = sexpr.get(lib, "power") is not None
    vp = _prop(lib, "Value")
    return sym, power, str(vp[2]) if vp else ""


from dataclasses import dataclass, field as _field


@dataclass
class Sym:
    ref: str
    lib_id: str
    x: float                # scene frame: sheet x
    y: float                # scene frame: -sheet y (Y up)
    angle: float            # degrees, as the instance carries it
    mirror_x: bool
    mirror_y: bool
    props: dict[str, str]
    hidden: set[str]
    symbol: Symbol
    power: bool
    lib_value: str
    texts: dict = _field(default_factory=dict)      # Reference/Value/Voltage: [dx, dy, rot, [justify...]] from the instance origin, Y up

    @property
    def lib_name(self) -> str:
        return self.lib_id.split(":", 1)[-1]


@dataclass
class PortIn:
    net: str
    kind: str               # vcc | gnd | net
    x: float
    y: float
    angle: float            # radians, sch's flag/port convention
    shape: str = ""         # in | out | inout, from a global label's shape
    note: str = ""          # the flag's caption, from the label's Note field
    hier: bool = False      # a hierarchical label: the page's connection to the root's sheet pin of that name


@dataclass
class Contents:
    symbols: list = _field(default_factory=list)          # placed parts (not power symbols, not the flag)
    ports: list = _field(default_factory=list)            # labels and power symbols as PortIn
    wires: list = _field(default_factory=list)            # [[(x, y), (x, y)]] scene frame
    pin_tips: dict = _field(default_factory=dict)         # (ref, num) -> (x, y)
    pin_names: dict = _field(default_factory=dict)        # ref -> {num: name}
    junctions: list = _field(default_factory=list)        # KiCad's junction items, scene mm: where wires join off their ends
    wire_nets: dict = _field(default_factory=dict)        # net -> [points lists], after connect()
    nets: dict = _field(default_factory=dict)             # net -> {(ref, num)}, after connect()
    power_nets: set = _field(default_factory=set)         # nets carrying a vcc/gnd symbol


_LABEL_ANGLE = {0: 0.0, 180: math.pi, 90: math.pi / 2, 270: -math.pi / 2}


def contents(path: Path) -> Contents:
    """Everything in the file the readers and pull want, in the scene
    frame (x, -y). Connectivity is not run here; read() does that."""
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else []
    raw: dict[str, list] = {}
    for lib in sexpr.get(top, "lib_symbols") or []:
        if isinstance(lib, list) and lib and lib[0] == "symbol":
            raw[str(lib[1])] = lib
    cache: dict[tuple, tuple[Symbol, bool, str]] = {}

    def libs_get(lib_id: str, unit: int):
        """A split part's units share one entry; each instance sees only
        the body its own (unit N) names."""
        key = (lib_id, unit)
        if key not in cache:
            lib = raw.get(lib_id)
            cache[key] = _symbol(lib, unit) if lib is not None else (Symbol(), False, "")
        return cache[key]
    c = Contents()
    ncs: list = []
    for node in top:
        if not isinstance(node, list) or not node:
            continue
        head = node[0]
        if head == "symbol":
            lib_id = str(sexpr.get(node, "lib_id")[1])
            un = sexpr.get(node, "unit")
            unit_no = int(str(un[1])) if un else 0
            variant = sexpr.get(node, "lib_name")             # an import's per-instance variant: what KiCad draws
            drawn = str(variant[1]) if variant is not None and str(variant[1]) in raw else lib_id
            sym, power, libval = libs_get(drawn, unit_no)
            x, y, ang = sexpr.floats(node, "at", 3)
            ang %= 360.0                                      # a resave wrote thermo's quarter turn as 270 where sch wrote -90
            mirror = sexpr.get(node, "mirror")
            mx = bool(mirror and str(mirror[1]) == "x"); my = bool(mirror and str(mirror[1]) == "y")
            props, hidden, texts = {}, set(), {}
            for cnode in node:
                if isinstance(cnode, list) and cnode and cnode[0] == "property" and len(cnode) > 2:
                    props[str(cnode[1])] = str(cnode[2])
                    if sexpr.hidden(cnode):
                        hidden.add(str(cnode[1]))
                    elif str(cnode[1]) in ("Reference", "Value", "Voltage", "Need", "PN"):
                        px, py, prot = sexpr.floats(cnode, "at", 3)
                        eff = sexpr.get(cnode, "effects"); jst = sexpr.get(eff, "justify") if eff else None
                        # a NO PART need line takes the Voltage spot: the line under the value
                        texts["Voltage" if str(cnode[1]) in ("Need", "PN") else str(cnode[1])] = [round(px - x, 4), round(-(py - y), 4), int(round(prot)) % 360, [str(j) for j in jst[1:]] if jst else []]
            ref = props.get("Reference", "?") + _unit_suffix(raw.get(lib_id), unit_no)
            if ref.startswith("#FLG") or lib_id.endswith(":PWR_FLAG"):
                c.pin_tips[(ref, "1")] = (x, -y)              # ERC's marker: a wire may end on it; never a part
                continue
            if power:
                gnd = ":PWR_GND_" in lib_id or (sym.pins and sym.pins[0].orientation == "up")
                m = re.search(r"_r([0-3])$", lib_id)
                q = int(m.group(1)) if m else 0
                c.ports.append(PortIn(props.get("Value", libval), "gnd" if gnd else "vcc", x, -y, q * math.pi / 2 + math.radians(ang)))
                continue
            c.symbols.append(Sym(ref, lib_id, x, -y, ang, mx, my, props, hidden, sym, False, libval, texts))
            a = math.radians(ang); cs, sn = math.cos(a), math.sin(a)
            c.pin_names[ref] = {}
            for pin in sym.pins:
                c.pin_tips[(ref, pin.number)] = instance_point(x, -y, cs, sn, mx, my, pin.x * S, -pin.y * S)
                c.pin_names[ref][pin.number] = pin.name
        elif head == "wire":
            pts = [(float(p[1]), -float(p[2])) for p in sexpr.find(sexpr.get(node, "pts") or [], "xy")]
            if len(pts) >= 2:
                c.wires.append(pts)
        elif head in ("label", "global_label", "hierarchical_label"):
            if _name_label(node):
                continue                        # the writer's hidden net name, not a flag anyone drew
            # a local label is a label (text on the wire); a global or
            # hierarchical one is a port (a body at the wire's end)
            x, y, ang = sexpr.floats(node, "at", 3)
            sh = sexpr.get(node, "shape")
            note = _prop(node, "Note")
            c.ports.append(PortIn(str(node[1]), "label" if head == "label" else "net", x, -y,
                                  _LABEL_ANGLE.get(int(round(ang)) % 360, 0.0),
                                  shape=_SHAPE_BACK.get(str(sh[1]) if sh else "", ""),
                                  note=str(note[2]).strip() if note and len(note) > 2 else "",
                                  hier=head == "hierarchical_label"))
        elif head == "junction":
            x, y = sexpr.floats(node, "at")
            c.junctions.append((x, -y))
        elif head == "no_connect":
            x, y = sexpr.floats(node, "at")[:2]
            ncs.append((x, -y))
    c.wires = _without_nc_stubs(c.wires, ncs)
    return c


def _without_nc_stubs(wires: list, ncs: list) -> list:
    """A two-point wire ending on a no-connect mark is the mark's stub (the
    KiCad writer stands a short pin's X a grid out), not a wire of any net."""
    if not ncs:
        return wires
    at = {(round(x, 3), round(y, 3)) for x, y in ncs}
    stub = lambda w: len(w) == 2 and any((round(p[0], 3), round(p[1], 3)) in at for p in w)
    # ... unless another wire ends on it: KiCad joins the two, and the pin
    # with them. faders-b's ENVB_LED turned a corner on the end of U1.20's
    # stub; dropped here, the reader saw a split where KiCad's
    # netlist had U1.20 on ENVB_LED
    from .touching import _on_wire
    ends = [(i, e) for i, w in enumerate(wires) for e in (w[0], w[-1])]
    def touched(i, w):
        return any(j != i and _on_wire(w, e) for j, e in ends)
    return [w for i, w in enumerate(wires) if not (stub(w) and not touched(i, w))]


def instance_point(X: float, Y: float, cs: float, sn: float, mx: bool, my: bool, lx: float, ly: float) -> tuple[float, float]:
    """A symbol-frame point (mm, Y up) on the sheet: KiCad turns the
    symbol by the instance angle first, then mirrors it in the sheet's
    frame, (mirror y) flipping X and (mirror x) flipping Y. Measured with
    kicad-cli's netlist on J4 of the flux module in all twelve
    orientations; before that the flip came first and (mirror x)
    not at all, and a turned-and-mirrored part read with its pins off
    their wires."""
    rx, ry = lx * cs - ly * sn, lx * sn + ly * cs
    if my:
        rx = -rx
    if mx:
        ry = -ry
    return (X + rx, Y + ry)


def drawn_orientation(angle: float, hflip: bool, vflip: bool) -> tuple[float, bool]:
    """The instance's turn and mirror as scene._xf applies them: mirror X,
    then turn. KiCad turns first and mirrors in the sheet's frame
    (instance_point), so a mirrored part's angle runs the other way, and
    (mirror x) is a half turn past (mirror y). Drawn without this, Q1 on
    svf-bjt-3v3 at 90 with (mirror y) lay upside down off its own wires
    while its pin tips read true."""
    if hflip and vflip:
        return angle + math.pi, False
    if vflip:
        return math.pi - angle, True
    if hflip:
        return -angle, True
    return angle, False


def _parts_only(nets: dict) -> dict:
    """PWR_FLAG anchors out of the nets: they are wire ends, not pins."""
    return {n: {p for p in pins if not p[0].startswith("#")} for n, pins in nets.items()}


def lcsc_findings(sheet: Path, circuit) -> list[str]:
    """Every symbol whose LCSC field is not the filed id of the part the
    circuit names for it. The id is what gets ordered; the
    writer put the circuit's token there and the flux module carried 92
    MPNs in that field."""
    out = []
    for sy in contents(sheet).symbols:
        part = circuit.parts.get(sy.ref)
        if part is None:
            continue
        want, have = part.comp.lcsc_id or "", sy.props.get("LCSC", "")
        if have != want:
            out.append(f"{sy.ref}: LCSC field says {have or 'nothing'}; the filed id for {part.comp.mpn or part.ident} is {want or 'none'}")
    return out


def compare_sheets(a: Path, b: Path, circuit=None) -> list[str]:
    """What differs between two KiCad sheets as drawings: a part's pin
    tips, a label or power symbol at a place, the points the wires
    cover, the nets. Empty means the same drawing. The replay's
    acceptance test: replay(pull(sheet)) compares equal to sheet."""
    A, B = SheetView(a, circuit), SheetView(b, circuit)
    out: list[str] = []
    if a.name == b.name:                                   # a sheet and its staged copy: tell them apart by folder
        a, b = Path(f"{a.parent.name}/{a.name}"), Path(f"{b.parent.name}/{b.name}")
    tips = lambda v: {k: (round(t[0], 2), round(t[1], 2)) for k, t in v.c.pin_tips.items() if not k[0].startswith("#")}
    ta, tb = tips(A), tips(B)
    for k in sorted(set(ta) | set(tb)):
        if ta.get(k) != tb.get(k):
            out.append(f"{k[0]}.{k[1]}: pin at {ta.get(k)} in {a.name}, {tb.get(k)} in {b.name}")
    ports = lambda v: {(p.net, p.kind, round(p.x, 2), round(p.y, 2)) for p in v.c.ports}
    pa, pb = ports(A), ports(B)
    for n, k, x, y in sorted(pa - pb):
        out.append(f"{n} {k} at ({x}, {y}): only in {a.name}")
    for n, k, x, y in sorted(pb - pa):
        out.append(f"{n} {k} at ({x}, {y}): only in {b.name}")
    def cover(wires) -> set:
        pts = set()
        for w in wires:
            for (x1, y1), (x2, y2) in zip(w, w[1:]):
                n = max(1, int(round((abs(x2 - x1) + abs(y2 - y1)) / (GRID / 2))))
                pts.update((round(x1 + (x2 - x1) * i / n, 2), round(y1 + (y2 - y1) * i / n, 2)) for i in range(n + 1))
        return pts
    ca, cb = cover(A.c.wires), cover(B.c.wires)
    if ca != cb:
        only_a, only_b = sorted(ca - cb), sorted(cb - ca)
        out.append(f"wires: {len(only_a)} points only in {a.name} {only_a[:3]}, {len(only_b)} only in {b.name} {only_b[:3]}")
    na = {n: frozenset(p) for n, p, _ in A.nets()}; nb = {n: frozenset(p) for n, p, _ in B.nets()}
    for n in sorted(set(na) | set(nb)):
        if na.get(n) != nb.get(n):
            out.append(f"net {n}: {sorted(na.get(n, ()))} in {a.name}, {sorted(nb.get(n, ()))} in {b.name}")
    return out


class SheetView:
    """What sync.write_circuit reads off a KiCad sheet: the parts by
    identity, the nets by pin number, which nets are power."""

    def __init__(self, path: Path, circuit=None):
        self.path = path
        self.c = contents(path)
        sc = Scene(title=path.stem)
        pin_tips = list(self.c.pin_tips.items())
        if circuit is not None and getattr(circuit, "labels", None):
            # a label reads its text; the net is the circuit's (`label SVF_LP LP`)
            for po in self.c.ports:
                if po.kind in ("net", "label"):
                    po.net = circuit.label_net(po.net)
        labels = [(po.net, (po.x, po.y)) for po in self.c.ports]
        self.findings: list[dict] = []          # the errors with their places, for the pull's report
        self.c.nets, self.errors = connect(sc, pin_tips, self.c.wires, labels, circuit, pin_mid=False,
                                           junctions=self.c.junctions, findings=self.findings)
        self.c.nets = _parts_only(self.c.nets)
        self.c.wire_nets = {name: [pts for _, pts, _, _ in tr] for name, tr in sc.trace.items()}
        self.c.power_nets = {po.net for po in self.c.ports if po.kind in ("vcc", "gnd")}

    def parts(self) -> dict:
        from .sheet import SheetPart
        out = {}
        for sy in self.c.symbols:
            mpn = sy.props.get("MPN") or re.sub(r"_r[0-3]f?$", "", sy.lib_name)
            value = "" if "Value" in sy.hidden else sy.props.get("Value", "")      # a build hides the Value it invented from the MPN
            if value == "NO PART" and sy.props.get("Need"):
                value = f"NO PART {sy.props['Need']}"                                 # a NO PART need on the line under it
            out[sy.ref] = SheetPart(ref=sy.ref, mpn=mpn, value=value, lcsc=sy.props.get("LCSC", ""),
                                    fields={"Footprint": sy.props.get("Footprint", ""), "Description": sy.props.get("Description", ""),
                                            "Value": sy.props.get("Value", "")},        # as written, hidden or not: an import's MPN often sits here
                                    label=sy.props.get("Label", "").strip())
        return out

    def nets(self) -> list:
        return [(name, sorted(pins), name in self.c.power_nets) for name, pins in sorted(self.c.nets.items())]

    def blocks(self) -> dict:
        """ref -> block name, from each symbol's Block property (a build writes it; a person sets it in KiCad)."""
        return {sy.ref: sy.props["Block"].strip() for sy in self.c.symbols if sy.props.get("Block", "").strip()}

    def flags(self) -> tuple[dict, list[str]]:
        """net -> (direction, caption) for the terminals the sheet marks,
        and what to report. A terminal is a global label; its shape is the
        direction and its Note field the caption.

        A net can wear several labels, and the caption belongs to the net,
        so the labels have to agree: blanks are ignored, one distinct value
        wins however many labels carry it, and two that differ is reported
        rather than settled by whichever came first. A build writes the
        caption onto every label of the net, so they only disagree if
        someone has edited one of them (VREF wears four)."""
        out: dict[str, tuple[str, str]] = {}
        notes: list[str] = []
        for net in sorted({p.net for p in self.c.ports if p.kind == "net"}):
            mine = [p for p in self.c.ports if p.kind == "net" and p.net == net]
            shapes = sorted({p.shape for p in mine if p.shape})
            texts = sorted({p.note for p in mine if p.note})
            # in at one end and out at the other is the build's own drawing: a flag's
            # shape follows the signal at its end, so the pair is no disagreement
            if len(shapes) > 1 and set(shapes) == {"in", "out"}:
                shapes = []
            if len(shapes) > 1:
                notes.append(f"flag {net}: its labels disagree about direction ({', '.join(shapes)}); "
                             "left as the circuit file has it")
            if len(texts) > 1:
                notes.append(f"flag {net}: its labels disagree about the note ({'; '.join(repr(t) for t in texts)}); "
                             "left as the circuit file has it")
            shape = shapes[0] if len(shapes) == 1 else ""
            text = texts[0] if len(texts) == 1 else ""
            # every net port is written as a global label, `passive` when the
            # net is no terminal, so a label alone says nothing: a direction
            # or a note is what declares one
            if shape or text:
                out[net] = (shape, text)
        return out, notes

    def pin_map(self) -> dict:
        """ref -> {pin name or number -> number}. Names the sheet hides
        (an op amp's inputs, drawn as glyphs) come from the filed part in
        the parts library, so `U1.VCC+` in a circuit file still resolves."""
        from . import library
        norm = lambda t: "".join(ch for ch in t.upper() if ch not in " _")
        out = {}
        parts = self.parts()
        for ref, names in self.c.pin_names.items():
            m = out.setdefault(ref, {})
            filed = {}
            sp = parts.get(ref)
            if sp is not None:
                try:
                    path = library._index().get(sp.lcsc) or library._index().get(sp.mpn)
                    filed = {p.number: p.name for p in library.load(path).symbol.pins} if path else {}
                except Exception:
                    filed = {}
            for num, name in names.items():
                m[num] = num
                for nm in (name, filed.get(num, "")):
                    if nm:
                        m.setdefault(norm(nm), num); m.setdefault(nm, num)
        return out


def read(path: Path, kinds: dict | None = None, circuit=None, joins: dict | None = None, tees: bool = False):
    """Return (scene, nets, errors) like check.read. `joins`, a dict, gets
    what the joins were read from (pin_tips, wires with every no-connect
    stub kept, labels, junctions, ncs): connectivity.where walks it.
    `tees`: a wire's end on another wire's middle joins it whether or not
    a junction dot is written there (landings.probe)."""
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else []
    raw: dict[str, list] = {}
    for lib in sexpr.get(top, "lib_symbols") or []:
        if isinstance(lib, list) and lib and lib[0] == "symbol":
            raw[str(lib[1])] = lib
    cache: dict[tuple, tuple[Symbol, bool, str]] = {}

    def libs_get(lib_id: str, unit: int):
        """A split part's units share one entry; each instance sees only
        the body its own (unit N) names."""
        key = (lib_id, unit)
        if key not in cache:
            lib = raw.get(lib_id)
            cache[key] = _symbol(lib, unit) if lib is not None else (Symbol(), False, "")
        return cache[key]
    sc = Scene(title=path.stem)
    pin_tips: list = []
    wires: list = []
    junctions: list = []
    ncs: list = []
    labels: list = []
    nports = 0
    for node in top:
        if not isinstance(node, list) or not node:
            continue
        head = node[0]
        if head == "symbol":
            lib_id = str(sexpr.get(node, "lib_id")[1])
            un = sexpr.get(node, "unit")
            unit_no = int(str(un[1])) if un else 0
            variant = sexpr.get(node, "lib_name")             # an import's per-instance variant: what KiCad draws
            drawn = str(variant[1]) if variant is not None and str(variant[1]) in raw else lib_id
            sym, power, libval = libs_get(drawn, unit_no)
            x, y, ang = sexpr.floats(node, "at", 3)
            ang %= 360.0                                      # 270 and -90 are one turn
            X, Y = x, -y
            angle = math.radians(ang)
            mirror = sexpr.get(node, "mirror")
            hflip = bool(mirror and str(mirror[1]) == "y")
            vflip = bool(mirror and str(mirror[1]) == "x")
            rp, vp, gp = _prop(node, "Reference"), _prop(node, "Value"), _second_line(node)
            ref = (str(rp[2]) if rp else "?") + _unit_suffix(raw.get(lib_id), unit_no)
            value = str(vp[2]) if vp else libval
            if ref.startswith("#FLG") or lib_id.endswith(":PWR_FLAG"):
                pin_tips.append(((ref, "1"), (X, Y)))     # ERC's marker: a wire end, not a port or a part
                continue
            if power:
                nports += 1
                gnd = ":PWR_GND_" in lib_id or (sym.pins and sym.pins[0].orientation == "up")
                kind = "gnd" if gnd else "vcc"
                labels.append((value, (X, Y)))
                ref = "down" if ":PWR_REF_DOWN_" in lib_id else "up" if ":PWR_REF_UP_" in lib_id else ""
                sc.items.append(port_item(Port(f"PORT{nports}", value, kind, X, Y, angle), ref))
                continue
            comp = ComponentData(lcsc_id=str(_prop(node, "LCSC")[2]) if _prop(node, "LCSC") else "", manufacturer="",
                                 mpn=lib_id.split(":", 1)[-1], description="", package="", ref_des="U",
                                 value=value, symbol=sym, footprint=Footprint(name="", pads=[]))
            kind = (kinds or {}).get(ref) or classify_ref(ref, len(sym.pins)) or "ic"
            shown_value = "" if not vp or sexpr.hidden(vp) else value
            it = item_from_symbol(ref, kind, comp, X, Y, *drawn_orientation(angle, hflip, vflip), shown_value,
                                  pin_text=_entry_pin_text(raw.get(drawn), drawn))
            it.texts = [t for t in it.texts if t.s not in (ref, shown_value)]
            for p, txt in ((rp, ref), (vp, shown_value), (gp, str(gp[2]) if gp else "")):
                if p is None or sexpr.hidden(p) or not txt:
                    continue
                px, py = sexpr.floats(p, "at")
                eff = sexpr.get(p, "effects"); jst = sexpr.get(eff, "justify") if eff else None
                # KiCad flips a field's justify with its symbol, so the token in
                # the file is not the side the marking grows to: at 90 and 180
                # left draws right, and the mirror swaps which angles do it
                # (measured against kicad-cli; kicad_out writes the token
                # pre-flipped). Read the drawn side, or every check that asks
                # where a marking sits reads it on the wrong side of its anchor.
                side = str(jst[1]) if jst else ""
                if (int(round(ang)) % 360 in (90, 180)) != hflip:
                    side = {"left": "right", "right": "left"}.get(side, side)
                anchor = {"left": "start", "right": "end"}.get(side, "middle")
                it.texts.append(Text(txt, px, -py, MARK_H, anchor, ref))
            sc.items.append(it)
            c, s = math.cos(angle), math.sin(angle)
            for pin in sym.pins:
                tip = instance_point(X, Y, c, s, vflip, hflip, pin.x * S, -pin.y * S)
                sc.tips[(ref, pin.number)] = tip
                pin_tips.append(((ref, pin.number), tip))
        elif head == "wire":
            pts = [(float(p[1]), -float(p[2])) for p in sexpr.find(sexpr.get(node, "pts") or [], "xy")]
            if len(pts) >= 2:
                wires.append(pts)
        elif head in ("label", "global_label", "hierarchical_label"):
            name = str(node[1])
            # the text drawn is the label's; the net is the circuit's (`label SVF_LP LP`)
            net = circuit.label_net(name) if circuit is not None and getattr(circuit, "labels", None) else name
            x, y, ang = sexpr.floats(node, "at", 3)
            ang %= 360.0
            labels.append((net, (x, -y)))
            if _name_label(node):
                continue                        # it names the net; nothing is drawn
            nports += 1
            sh = sexpr.get(node, "shape")
            it = port_item(Port(f"PORT{nports}", name, "label" if head == "label" else "net", x, -y, math.radians(ang)))
            it.net = net
            if head in ("global_label", "hierarchical_label") and sh and len(sh) > 1:
                it.flag_shape = str(sh[1])
            sc.items.append(it)
        elif head == "junction":
            jx, jy = sexpr.floats(node, "at")[:2]
            junctions.append((jx, -jy))
        elif head == "no_connect":
            nx, ny = sexpr.floats(node, "at")[:2]
            ncs.append((nx, -ny))
    if joins is not None:
        joins.update(pin_tips=list(pin_tips), wires=list(wires), labels=list(labels), junctions=list(junctions), ncs=list(ncs))
    wires = _without_nc_stubs(wires, ncs)
    nets, errors = connect(sc, pin_tips, wires, labels, circuit, pin_mid=False, junctions=None if tees else junctions)
    nets = _parts_only(nets)
    return sc, nets, errors


# ---------------------------------------------------------------- a project of pages

def _net_at(v, x: float, y: float, label: str | None = None) -> str | None:
    """The page net a label at (x, y) sits on. The net that already wears
    the label's name wins; otherwise the one net whose wire passes there.
    Two different nets through the point (wires crossing under the label,
    no junction) is no answer: None, and the caller falls back to the name.
    Taking the first one merged a client board's K1.A1 and K1.A2."""
    hits = set()
    for name, runs in v.c.wire_nets.items():
        for pts in runs:
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                if abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) < 0.02 and \
                        min(x1, x2) - 0.01 <= x <= max(x1, x2) + 0.01 and min(y1, y2) - 0.01 <= y <= max(y1, y2) + 0.01:
                    hits.add(name)
    if label is not None and label in hits:
        return label
    return next(iter(hits)) if len(hits) == 1 else None


def page_name(sheet_file: str) -> str:
    """A page is named for its file: the stem, spaces to underscores."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", Path(sheet_file).stem)


def sheets_of(root: Path) -> list[tuple[str, Path, list[tuple[str, tuple[float, float]]]]]:
    """The root's sheet symbols: (page name, sub-sheet path, [(pin name,
    (x, -y))]) in file order. Empty for a sheet that is its own design."""
    doc = sexpr.parse(root.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else []
    out = []
    for node in top:
        if not (isinstance(node, list) and node and node[0] == "sheet"):
            continue
        file = None
        for p in sexpr.find(node, "property"):
            if len(p) > 2 and str(p[1]) == "Sheetfile":
                file = str(p[2])
        if not file:
            continue
        pins = []
        for pn in sexpr.find(node, "pin"):
            x, y = sexpr.floats(pn, "at")[:2]
            pins.append((str(pn[1]), (x, -y)))
        out.append((page_name(file), root.parent / file, pins))
    return out


class ProjectView:
    """What sync.write_circuit reads off a KiCad project: every page's
    parts and nets as one design. A net joins across pages three ways: a
    power symbol by its value, a global label by its name, a hierarchical
    label through the root's sheet pin of that name and whatever the root
    wires that pin to. A local label or an unlabelled net is the page's
    own, and keeps its name unless another page uses it too, when the
    page's name is put in front."""

    def __init__(self, root: Path, circuit=None):
        self.root = root
        self.pages = sheets_of(root)
        if not self.pages:
            raise ValueError(f"{root.name}: no sheet symbols; it is one sheet, not a project")
        self.views = {name: SheetView(sub, circuit) for name, sub, _ in self.pages}
        # the root's own run: each sheet pin stands as a pin of a part named for its page
        rc = contents(root)
        pin_tips = list(rc.pin_tips.items())
        for name, _, pins in self.pages:
            for pname, pt in pins:
                pin_tips.append(((f"@{name}", pname), pt))
        labels = [(po.net, (po.x, po.y)) for po in rc.ports]
        root_found: list[dict] = []
        root_nets, self.errors = connect(Scene(title=root.stem), pin_tips, rc.wires, labels, circuit, pin_mid=False,
                                         junctions=rc.junctions, findings=root_found)
        self.findings = [dict(f, page="root") for f in root_found]
        for name, v in self.views.items():
            self.errors += [f"{name}: {e}" for e in v.errors]
            self.findings += [dict(f, page=name) for f in v.findings]
        root_power = {po.net for po in rc.ports if po.kind in ("vcc", "gnd")}
        root_global = {po.net for po in rc.ports if po.kind == "net" and not po.hier}
        # union-find over (page, net) keys; "@" is the root, "@power"/"@global" the shared names
        parent: dict = {}
        def find(k):
            parent.setdefault(k, k)
            while parent[k] != k:
                parent[k] = parent[parent[k]]; k = parent[k]
            return k
        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
        for name, v in self.views.items():
            for net in v.c.nets:
                find((name, net))
            for net in v.c.power_nets:
                union((name, net), ("@power", net))
            for po in v.c.ports:
                if po.kind == "net" and not po.hier:
                    # the net the label sits on, which a local label on the same wire may have named
                    # (PA12 under RAW_RIGHT_EN on the control board MCU page): joined under the global name
                    net = _net_at(v, po.x, po.y, po.net) or po.net
                    if net in v.c.nets:
                        union((name, net), ("@global", po.net))
        for rnet, pins in root_nets.items():
            find(("@", rnet))
            if rnet in root_power:
                union(("@", rnet), ("@power", rnet))
            elif rnet in root_global:
                union(("@", rnet), ("@global", rnet))
            for ref, pin in pins:
                if ref.startswith("@"):
                    page = ref[1:]
                    v = self.views.get(page)
                    if v is None:
                        continue
                    # the page's hierarchical label of that name is the net wired to the pin: the net it
                    # sits on, which a local label on the same wire may have named (PA8 under LEFT_TURN)
                    for po in (po for po in v.c.ports if po.hier and po.net == pin):
                        net = _net_at(v, po.x, po.y, pin) or pin
                        if net in v.c.nets:
                            union((page, net), ("@", rnet))
        # a rail and a global label of one name are one net, as KiCad has them: a client board's
        # RUNNING_LIGHT, a rail into F1 on one page and flags on J2/J3/K1 on another, came apart
        # in a pull while KiCad's own netlist held it whole
        for k in [k for k in parent if k[0] == "@power"]:
            if ("@global", k[1]) in parent:
                union(k, ("@global", k[1]))
        # every group: its pins, its power flag, its name
        groups: dict = {}
        for name, v in self.views.items():
            for net, pins in v.c.nets.items():
                g = groups.setdefault(find((name, net)), {"pins": set(), "power": False, "names": []})
                g["pins"] |= set(pins)
                g["power"] = g["power"] or net in v.c.power_nets
                g["names"].append((name, net))
        used: dict[str, int] = {}
        self._nets: dict[str, tuple[set, bool]] = {}
        for k, g in groups.items():
            r = find(k)
            shared = [kk for kk in parent if find(kk) == r and kk[0] in ("@power", "@global")]
            if shared:
                cand = sorted(kk[1] for kk in shared if kk[0] == "@power") or sorted(kk[1] for kk in shared)
                nm = cand[0]
            else:
                roots = sorted(kk[1] for kk in parent if find(kk) == r and kk[0] == "@")
                if roots and not roots[0].startswith("N$"):
                    nm = roots[0]
                else:
                    hier = sorted({net for page, net in g["names"] if any(po.hier and po.net == net for po in self.views[page].c.ports)})
                    if hier:
                        nm = hier[0]
                    else:
                        page, net = g["names"][0]
                        nm = net if len({p for p, _ in g["names"]}) == 1 else f"{page}_{net}"
                        if net.startswith("N$"):
                            nm = f"{page}_{net}"
            if nm in used:
                used[nm] += 1; nm = f"{nm}_{used[nm]}"
            else:
                used[nm] = 0
            self._nets[nm] = (g["pins"], g["power"])
        self.c = self.views[self.pages[0][0]].c if self.views else Contents()

    def parts(self) -> dict:
        out: dict = {}
        where: dict[str, str] = {}
        for name, v in self.views.items():
            for ref, sp in v.parts().items():
                if ref in out:
                    raise ValueError(f"{ref} is on page {where[ref]} and on page {name}; a refdes names one part in a design")
                out[ref] = sp; where[ref] = name
        return out

    def nets(self) -> list:
        return [(name, sorted(pins), power) for name, (pins, power) in sorted(self._nets.items())]

    def pin_map(self) -> dict:
        out: dict = {}
        for v in self.views.values():
            out.update(v.pin_map())
        return out

    def blocks(self) -> dict:
        """ref -> block: the symbol's Block property, else the page it is on."""
        out: dict = {}
        for name, v in self.views.items():
            said = v.blocks()
            for sy in v.c.symbols:
                out[sy.ref] = said.get(sy.ref, name)
        return out

    def page_blocks(self) -> dict:
        """page -> the blocks drawn on it, in page order."""
        b = self.blocks()
        out: dict = {}
        for name, v in self.views.items():
            out[name] = sorted({b[sy.ref] for sy in v.c.symbols})
        return out

    def flags(self) -> tuple[dict, list[str]]:
        """The terminals: global labels wearing a direction or a note, on a
        net the design still calls by that name. A hierarchical label is the
        page's joint to the root, never a terminal."""
        out: dict = {}; notes: list[str] = []
        for name, v in self.views.items():
            f, n = v.flags()
            hier = {po.net for po in v.c.ports if po.hier}
            out.update({k: val for k, val in f.items() if k in self._nets and k not in hier})
            notes += [f"{name}: {x}" for x in n]
        return out, notes


PAPER_MM = {"A5": (210.0, 148.0), "A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0),
            "A1": (841.0, 594.0), "A0": (1189.0, 841.0), "A": (279.4, 215.9), "B": (431.8, 279.4),
            "C": (558.8, 431.8), "D": (863.6, 558.8), "E": (1117.6, 863.6)}


def page(path: Path) -> dict | None:
    """The sheet's paper and its free text, for a picture of the whole page:
    {"paper": (name, w, h), "title": str, "texts": [(x, y, s, size, bold)]},
    sheet mm, y down as the file has it. None when the file names no paper.
    The free text is the blocks' names (blocks.title_spots) and any a person
    wrote; the scene leaves it out, so no tile and no look shows it."""
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else []
    p = sexpr.get(top, "paper")
    if not p:
        return None
    name = str(p[1])
    if name == "User" and len(p) >= 4:
        w, h = float(p[2]), float(p[3])
    elif name in PAPER_MM:
        w, h = PAPER_MM[name]
    else:
        return None
    if str(p[-1]) == "portrait":
        w, h = h, w
    tb = sexpr.get(top, "title_block")
    t = sexpr.get(tb, "title") if tb else None
    title = str(t[1]) if t else path.stem
    texts = []
    for node in top:
        if isinstance(node, list) and node and node[0] == "text":
            x, y = sexpr.floats(node, "at", 2)
            font = sexpr.get(sexpr.get(node, "effects") or [], "font") or []
            size = sexpr.get(font, "size")
            bold = sexpr.get(font, "bold")
            texts.append((x, y, str(node[1]), float(size[1]) if size else 1.27,
                          bold is not None and (len(bold) == 1 or str(bold[1]) != "no")))
    return {"paper": (name, w, h), "title": title, "texts": texts}
