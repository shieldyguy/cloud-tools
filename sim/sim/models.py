# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""What a part is, and what stands in for it in the deck.

A part's kind is read off the filed part: JLC's category first, then
the description and part number for polarity, then the refdes prefix.
A filed SPICE model (`spice/model.lib` beside part.json, with
`spice/pins.md` mapping its nodes to symbol pins) is used whole. With
no filed model, a generic one stands in and the report names it as a
guess: the op amp is a behavioural block (rails, a pole at its gain-
bandwidth, no slew limit, no phase inversion outside the common-mode
range), the diodes and transistors carry textbook parameters, the
MOSFET is a level-1 square-law device. A part with no model of either
sort is left out of the deck and named, never guessed silently."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# --- kinds by JLC category, in order; the first match wins
_CATEGORY = [
    (r"Operational Amplifier|InputAmplifier", "opamp"),
    (r"Bipolar Transistor|BJT", "bjt"),
    (r"MOSFET", "mos"),
    (r"Schottky", "schottky"),
    (r"Light Emitting Diode", "led"),
    (r"Zener", "zener"),
    (r"Switching Diode|General Purpose Diode|Rectifier|Fast Recovery", "diode"),
    (r"Potentiometer|Variable Resistor|Trimmer", "pot"),
    (r"Tactile|Toggle|Slide Switch|DIP Switch|Pushbutton", "switch"),
    (r"Connector|Pin Header|Screw terminal|Terminal Block|IDC|USB|Audio Jack", "connector"),
    (r"Resistor", "resistor"),
    (r"Capacitor", "capacitor"),
    (r"Inductor", "inductor"),
]
# --- polarity and kind hints from the part number, where the category says nothing
_MPN = [
    (r"^TL07[124]|^LM358|^LM2904|^TL08[124]|^MCP600|^OPA|^NE5532|^LM324|^TLV", "opamp"),
    (r"^MMBT3906|^2N3906|^BC5[5-6]\d|^BC8[5-6]\d|^S8550", "pnp"),
    (r"^MMBT3904|^2N3904|^BC5[4-5]\d|^BC8[4-5]\d|^S8050|^MMBT2222|^2N2222", "npn"),
    (r"^AO3401|^AO4407|^SI2301|^DMP|^IRF9|^IRLML6402", "pmos"),
    (r"^AO3400|^AO4406|^AON7534|^SI2302|^DMN|^IRF|^IRLML2502|\d+N\d\d$", "nmos"),
    (r"^1N4148|^1N400|^1N4007", "diode"),
    (r"^B5819|^1N5819|^SS[123]4|^SS14|^1N5711|^BAT", "schottky"),
    (r"^BZT52|^BZX84|^BZX55|^MMSZ|^1N47", "zener"),
    (r"^XL-1608|^KT-0603|^FC-1608|LED", "led"),
]
_PREFIX = {"R": "resistor", "C": "capacitor", "L": "inductor", "RV": "pot", "VR": "pot", "RP": "pot",
           "JP": "switch", "SW": "switch", "J": "connector", "P": "connector", "CN": "connector", "X": "connector", "CON": "connector",
           "D": "diode", "Q": "npn"}


def _mpn_kind(mpn: str) -> str | None:
    for pat, kind in _MPN:
        if re.search(pat, mpn or "", re.I):
            return kind
    return None


_RAIL_TO_RAIL = re.compile(r"^MCP6[0-9L]|^TLV[269]\d|^LMV\d|^OPA2?3[0-9]{2}|^TSV9|^NCS2\d|^LM61[34]2|^AD8[56]\d\d|^TLC27", re.I)


def rail_to_rail(mpn: str) -> bool:
    """Whether the op amp's output swings to within tens of millivolts of
    each rail. The generic model keeps 1.5 V back, a TL07x's habit, which
    left an MCP6004 on 3.3 V with 0.3 V of swing (the SVF)."""
    return bool(_RAIL_TO_RAIL.search((mpn or "").strip()))


# gain-bandwidth by family, the datasheet's typical; the generic model's
# 3meg is a TL07x. It matters where the loop counts on the op amp's lag:
# the SVF's resonant end at 6 kHz oscillates with an MCP6004's 1 MHz and
# not with an ideal one.
_GBW = ((r"^MCP600[1-4]", "1meg"), (r"^MCP6L0[1-4]", "1meg"), (r"^MCP60[24][12]", "10meg"),
        (r"^LM[23]?358|^LM324|^LM2904|^LM2902", "1meg"), (r"^LMV3(21|58|24)", "1meg"),
        (r"^TLV[29]37[124]", "3meg"), (r"^TLV906[1-4]", "10meg"), (r"^NE553[24]|^SA553[24]", "10meg"), (r"^OPA2?134", "8meg"),
        (r"^TL07[124]|^TL08[124]", "3meg"), (r"^OPA2?170", "1.2meg"), (r"^OPA2?1[68]8", "2meg"))


def gbw_of(mpn: str) -> str | None:
    """The family's typical gain-bandwidth as a SPICE number, or None when
    the part number names no family this table knows."""
    m = (mpn or "").strip()
    return next((v for pat, v in _GBW if re.search(pat, m, re.I)), None)


def kind_of(ref: str, comp, pins: list[tuple[str, str]]) -> tuple[str | None, str]:
    """(kind, how it was decided) for a filed part with pins [(number,
    name)]: resistor capacitor inductor pot switch connector diode
    schottky led zener npn pnp nmos pmos opamp, or None when nothing says."""
    npins = len(pins)
    names = {(n or "").strip().upper() for _, n in pins}
    cat = getattr(comp, "category", None) or ""
    desc = getattr(comp, "description", None) or ""
    mpn = getattr(comp, "mpn", None) or ""
    hint = _mpn_kind(mpn)
    kind = next((k for pat, k in _CATEGORY if re.search(pat, cat, re.I)), None)
    how = f"category {cat.strip()!r}" if kind else ""
    if kind is None and hint:
        kind, how = hint, "the part number"
    p = re.match(r"[A-Za-z]+", ref)
    prefix = (p.group(0) if p else "").upper()
    if prefix in ("JP", "SW") and kind in (None, "connector"):
        kind, how = "switch", f"refdes prefix {prefix} (a jumper is a header on the sheet)"
    if kind == "bjt":
        if hint in ("npn", "pnp"):
            kind, how = hint, how + ", polarity from the part number"
        elif re.search(r"\bPNP\b", desc, re.I):
            kind, how = "pnp", how + ", PNP in the description"
        elif re.search(r"\bNPN\b", desc, re.I):
            kind, how = "npn", how + ", NPN in the description"
        else:
            kind, how = "npn", how + "; nothing says the polarity, NPN guessed"
    if kind == "mos":
        if hint in ("nmos", "pmos"):
            kind, how = hint, how + ", channel from the part number"
        elif re.search(r"P-?channel|PMOS", desc, re.I):
            kind, how = "pmos", how + ", P-channel in the description"
        elif re.search(r"N-?channel|NMOS", desc, re.I):
            kind, how = "nmos", how + ", N-channel in the description"
        else:
            kind, how = "nmos", how + "; nothing says the channel, N guessed"
    if kind is None:
        kind = _PREFIX.get(prefix)
        if prefix == "Q":                              # a Q is a BJT or a MOSFET; the pin names say which
            kind = "nmos" if {"D", "G", "S"} <= names else "npn" if {"C", "B", "E"} <= names else None
        how = f"refdes prefix {prefix}, pin names {sorted(names)}" if kind else ""
    if kind in ("resistor", "capacitor", "inductor", "diode", "schottky", "led", "zener") and npins != 2:
        return None, f"{kind} by {how} but {npins} pins"
    return kind, how


# --- generic models; the report names each one used as a guess
DIODE = {
    "diode": ".model D_GENERIC D(Is=2.52n Rs=0.568 N=1.752 Cjo=4p M=0.4 tt=20n)",        # 1N4148 textbook
    "schottky": ".model D_SCHOTTKY D(Is=1u Rs=0.1 N=1.1 Cjo=100p)",                     # a 1 A Schottky, roughly
}
# LEDs by colour: Is and N chosen so the forward drop at 2 mA is the colour's usual one
LED = {
    "red": ".model D_LED_RED D(Is=3.1e-20 Rs=2 N=1.8 Cjo=30p)",       # 1.8 V
    "yellow": ".model D_LED_YELLOW D(Is=1.2e-20 Rs=2 N=1.9 Cjo=30p)",  # 2.0 V
    "green": ".model D_LED_GREEN D(Is=4.6e-21 Rs=2 N=2.0 Cjo=30p)",    # 2.1 V
    "blue": ".model D_LED_BLUE D(Is=5e-23 Rs=2 N=2.4 Cjo=30p)",        # 2.8 V
    "white": ".model D_LED_WHITE D(Is=5e-23 Rs=2 N=2.4 Cjo=30p)",      # 2.8 V
}
NPN = ".model Q_NPN NPN(Is=6.734f Xti=3 Eg=1.11 Vaf=74.03 Bf=200 Ne=1.259 Ise=6.734f Ikf=66.78m Xtb=1.5 Br=0.7371 Nc=2 Isc=0 Ikr=0 Rc=1 Cjc=3.638p Mjc=0.3085 Vjc=0.75 Fc=0.5 Cje=4.493p Mje=0.2593 Vje=0.75 Tr=239.5n Tf=301.2p Itf=0.4 Vtf=4 Xtf=2 Rb=10)"
PNP = ".model Q_PNP PNP(Is=1.41f Xti=3 Eg=1.11 Vaf=18.7 Bf=180.7 Ne=1.5 Ise=0 Ikf=80m Xtb=1.5 Br=4.977 Nc=2 Isc=0 Ikr=0 Rc=2.5 Cjc=9.728p Mjc=0.5776 Vjc=0.75 Fc=0.5 Cje=8.063p Mje=0.3677 Vje=0.75 Tr=33.42n Tf=179.3p Itf=0.4 Vtf=4 Xtf=6 Rb=10)"
# a small logic-level power MOSFET, square law: Vth 1.8 V, 10 A at Vgs = 5 V
NMOS = ".model M_NMOS NMOS(Level=1 Vto=1.8 Kp=2 Lambda=0.01 Cgs=500p Cgd=100p)"
PMOS = ".model M_PMOS PMOS(Level=1 Vto=-1.8 Kp=2 Lambda=0.01 Cgs=500p Cgd=100p)"
OPAMP = """.subckt OPAMP inp inn out vp vn params: gbw=3meg a0=1e5 sat=1.5 slew=1meg
* generic single-supply op amp, built the way the part is: an input pair
* delivers a limited current into the compensation node; the node's
* resistance is the gain (a0), its capacitance the pole (gbw/a0), and the
* current limit over that capacitance the slew (slew, V/s). A stiff shunt
* holds the node `sat` volts inside each rail, so nothing winds up and it
* leaves the rail at the slew rate. Every limit is a tanh, so the operating
* point converges (the SVF). The pair's linear range comes out at
* slew/(2 pi gbw), 53 mV at the defaults, as a real pair's does. No input
* phase inversion, no offset. limit() is not used: ngspice 47 reads it as 0.
* Until the pole was driven by a rail-clamped voltage through a
* resistor, so the output could ramp only at rail/RC, 0.3 V/ms, and the
* filter run at line level was a relaxation oscillator at 240 Hz; every
* bench before ran at millivolts and never saw it.
* c1 = a0/(2 pi 1meg gbw); imax = slew c1; gm = a0/1meg. The node's 1 meg
* is a conductance (G2), not a resistor: a resistor has thermal noise, and
* this block's noise is what its en and in say (OPAMPN), nothing of its own.
G1 0 n1 value={slew*a0/(2*3.14159265*1meg*gbw)*tanh((a0/1meg)*(v(inp)-v(inn))/(slew*a0/(2*3.14159265*1meg*gbw)))}
G2 n1 0 n1 0 1u
C1 n1 0 {a0/(2*3.14159265*1meg*gbw)}
Gc n1 0 value={5*slew*a0/(2*3.14159265*1meg*gbw)*(tanh((v(n1)-(v(vp)-sat))/0.02)+tanh((v(n1)-(v(vn)+sat))/0.02))}
Eo out 0 value={v(n1)}
.ends"""
# A part's own noise, for a `noise` bench. ngspice counts the noise of resistors
# and semiconductors only, so a behavioural model has none. The generator is two
# diodes at 1 uA each: a diode's shot noise (2qI) and flicker (KF I / f) are in
# every SPICE, their difference carries no DC, and KF = 2q fc puts the 1/f corner
# at fc. The scale is the pair's own noise at 27 C, sqrt(4 q 1uA) kT/(q 1uA).
NOISE = """.subckt NOISEV a b params: en=1n fc=0
* a noise voltage in series from a to b: en V/rtHz, its 1/f corner at fc Hz
I1 0 1 1u
I2 0 2 1u
D1 1 0 DN
D2 2 0 DN
.model DN D(IS=1e-14 N=1 KF={2*1.602176634e-19*fc} AF=1)
E1 a b value={en/(sqrt(4*1.602176634e-19*1u)*(1.380649e-23*300.15/1.602176634e-19)/1u)*(v(1)-v(2))}
.ends
.subckt NOISEI a b params: in=1p
* a noise current from a to b: in A/rtHz
I1 0 1 1u
I2 0 2 1u
D1 1 0 DN
D2 2 0 DN
.model DN D(IS=1e-14 N=1)
G1 a b value={in/(sqrt(4*1.602176634e-19*1u)*(1.380649e-23*300.15/1.602176634e-19)/1u)*(v(1)-v(2))}
.ends"""
OPAMPN = """.subckt OPAMPN inp inn out vp vn params: gbw=3meg a0=1e5 sat=1.5 slew=1meg en=0 in=0 fc=0
* the generic op amp with the noise its datasheet gives: en in series with the
* + input, in at each input
Xen inp ip NOISEV en={en} fc={fc}
Xip ip 0 NOISEI in={in}
Xin inn 0 NOISEI in={in}
Xa ip inn out vp vn OPAMP gbw={gbw} a0={a0} sat={sat} slew={slew}
.ends"""


def zener_volts(mpn: str, desc: str = "") -> float | None:
    """BZT52C15 -> 15, BZX84C5V1 -> 5.1, MMSZ5231B -> None; else the
    middle of a '14.25V~15.75V' span in the description."""
    m = re.search(r"C(\d+)V(\d+)", mpn or "")
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = re.search(r"C(\d+(?:\.\d+)?)(?:$|[^\dV])", mpn or "")
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)V~(\d+(?:\.\d+)?)V", desc or "")
    if m:
        return (float(m.group(1)) + float(m.group(2))) / 2
    return None


def zener(volts: float) -> tuple[str, str]:
    """(model name, .model line) for a generic zener at this voltage."""
    name = f"D_ZENER_{volts:g}".replace(".", "V")
    return name, f".model {name} D(Is=1n Rs=0.5 N=1.2 BV={volts:g} IBV=5m Cjo=50p)"


def led_colour(value: str, mpn: str, label: str = "") -> tuple[str, bool]:
    """(colour, said): from the part line's label, else its value word,
    else the part number's suffix letter, else red and not said."""
    for c in LED:
        if re.search(rf"\b{c}\b", label or "", re.I) or re.search(rf"\b{c}\b", value or "", re.I):
            return c, True
    m = re.search(r"-?(\d{4})?(UB|U?B|R|G|Y|W)C?(-|$|\d)", mpn or "")
    if m:
        return {"UB": "blue", "B": "blue", "R": "red", "G": "green", "Y": "yellow", "W": "white"}[m.group(2)], True
    return "red", False


# --- pin roles, from the names part.json carries
_ROLE = {
    # Microchip names them VIN+ VIN- VOUT, and VINA+ .. VOUTD across a package: the
    # MCP6004 was left out of a bench whole, all four units, and the filter ran
    # with no op amps in it and every node following the input
    "opamp": [(r"^\+IN/([A-D])|^IN\+/([A-D])|^IN ?([A-D])\+$|^(\d)?IN\+|^\+IN(\d)?|^IN\+(\d)?|^IN(\d)\+$|^VIN([A-D])?\+$|^\+$", "inp"),
              (r"^-IN/([A-D])|^IN-/([A-D])|^IN ?([A-D])-$|^(\d)?IN-|^-IN(\d)?|^IN-(\d)?|^IN(\d)-$|^VIN([A-D])?-$|^-$", "inn"),
              (r"^OUT/([A-D])|^OUT ?([A-D])$|^(\d)?OUT(\d)?$|^VOUT([A-D])?$", "out"),
              (r"^V(CC|DD|S)?\+|^V\+|^VCC$|^VDD$|^VS$", "vp"), (r"^V(CC|DD|S|EE|SS)?-|^V-|^GND$|^VSS$|^VEE|^VEE/GND", "vn")],
    "npn": [(r"^C(\d)?$|^C", "c"), (r"^B(\d)?$|^B", "b"), (r"^E(\d)?$|^E", "e")], "pnp": [(r"^C(\d)?$|^C", "c"), (r"^B(\d)?$|^B", "b"), (r"^E(\d)?$|^E", "e")],
    "nmos": [(r"^D", "d"), (r"^G", "g"), (r"^S", "s")], "pmos": [(r"^D", "d"), (r"^G", "g"), (r"^S", "s")],
}
for _k in ("diode", "schottky", "led", "zener"):
    _ROLE[_k] = [(r"^A|^\+", "a"), (r"^K|^C|^-", "k")]


def roles(kind: str, pins: list[tuple[str, str]]) -> dict[str, list[tuple[str, str]]]:
    """role -> [(unit, pin number)] for a part's pins [(number, name)].
    The unit is the digit or letter in the name ('1IN+' -> '1', 'OUT/A' -> 'A',
    'IN A+' -> 'A', a dual transistor's 'C2' -> '2'), else ''."""
    out: dict[str, list[tuple[str, str]]] = {}
    for num, name in pins:
        n = (name or "").strip().upper()
        for pat, role in _ROLE.get(kind, []):
            m = re.search(pat, n)
            if m:
                unit = next((g for g in m.groups() if g and (g.isdigit() or g in "ABCD")), "")
                out.setdefault(role, []).append((unit, num))
                break
    if kind == "opamp" and "inp" in out and "inn" in out and "out" not in out:
        # KiCad's own op amp symbols name the inputs + and - and leave the output unnamed
        for num, name in pins:
            if (name or "").strip() in ("", "~", num):
                out.setdefault("out", []).append(("", num))
    return out


# --- a filed model: parts/<PART>/spice/model.lib and pins.md
@dataclass
class Filed:
    name: str                       # the .subckt or .model name
    letter: str                     # X for a subckt; D, Q, M for a .model
    units: list[list[str]] = field(default_factory=list)   # per unit, the symbol pin numbers in the model's node order
    text: str = ""
    file: str = ""                  # the .lib's name as written beside the netlist
    source: str = "the filed model"


_DEVICE = {"D": "D", "NPN": "Q", "PNP": "Q", "NMOS": "M", "PMOS": "M", "VDMOS": "M"}


def filed(part_dir: Path | None, source: str | None = None) -> Filed | None:
    """The model filed beside part.json, or None; `source` is how the report
    names a model that came from somewhere else (a bench's `model REF lib`). pins.md lists the
    symbol pin on each of the model's nodes, one per line in node order
    (`IN 1`: node IN is pin 1; a bare `1` does too); `unit 2` starts the
    map for a second unit of one package, supply pins repeated."""
    if part_dir is None:
        return None
    lib, pins = part_dir / "spice" / "model.lib", part_dir / "spice" / "pins.md"
    if not lib.is_file() or not pins.is_file():
        return None
    text = lib.read_text()
    m = re.search(r"^\s*\.subckt\s+(\S+)", text, re.I | re.M)
    if m:
        name, letter = m.group(1), "X"
    else:
        m = re.search(r"^\s*\.model\s+(\S+)\s+(\w+)", text, re.I | re.M)
        if not m or m.group(2).upper() not in _DEVICE:
            raise SystemExit(f"{lib}: no .subckt or .model D|NPN|PNP|NMOS|PMOS in it")
        name, letter = m.group(1), _DEVICE[m.group(2).upper()]
    units: list[list[str]] = [[]]
    rows = [raw.split("#", 1)[0].strip() for raw in pins.read_text().splitlines()]
    rows = [r for r in rows if r]
    for i, row in enumerate(rows):
        if i + 1 < len(rows) and re.match(r"^\|?\s*-", rows[i + 1]):
            continue                                   # a markdown table's header row, above its rule
        line = row.strip("|").strip()
        if not line or line.startswith("-"):
            continue
        w = line.replace("|", " ").split()
        if w[0].lower() == "unit":
            if units[-1]:
                units.append([])
            continue
        units[-1].append(w[-1])
    if not units[-1]:
        units.pop()
    if not units:
        raise SystemExit(f"{pins}: no pins listed")
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", part_dir.name)
    return Filed(name, letter, units, text, f"{safe}.lib", **({"source": source} if source else {}))


# --- a model from the cloud-spice library: one .lib per part, index.csv naming it
def spice_root() -> Path | None:
    """The cloud-spice folder: $CLOUD_SPICE, else cloud-spice beside
    $CLOUD_PARTS, else ~/cloud-spice. None when there is none."""
    import os
    places = []
    if os.environ.get("CLOUD_SPICE"):
        places.append(Path(os.environ["CLOUD_SPICE"]).expanduser())
    if os.environ.get("CLOUD_PARTS"):
        places.append(Path(os.environ["CLOUD_PARTS"]).expanduser().parent / "cloud-spice")
    places.append(Path.home() / "cloud-spice")
    return next((d for d in places if (d / "index.csv").is_file()), None)


_INDEX: dict[Path, dict[str, str]] = {}


def _spice_index(root: Path) -> dict[str, str]:
    if root not in _INDEX:
        import csv
        with open(root / "index.csv", newline="") as f:
            _INDEX[root] = {r["mpn"].upper(): r["file"] for r in csv.DictReader(f)}
    return _INDEX[root]


def cloud(mpn: str | None, symbol_pins: list[str]) -> Filed | None:
    """The cloud-spice model of this part number, or None. The file's
    header carries the node order (`* Pins: ...`) and, on its `* KiCad:`
    line, the subcircuit's name (Sim.Name) and the symbol pin on each node
    (Sim.Pins "1=OUT 2=INN ..."). A node named more than once is a package
    of several units: the first unit takes each node's first pin, the
    second its second; a node named once (a supply) is shared. A model
    with no pin map, or one that names a pin the symbol does not have, is
    not used; a unit none of whose own pins is drawn is left out."""
    root = spice_root()
    if root is None or not mpn:
        return None
    rel = _spice_index(root).get(mpn.upper())
    if not rel or not (root / rel).is_file():
        return None
    text = (root / rel).read_text()
    head = text.split("\n.", 1)[0]
    nodes = re.search(r"^\* Pins: ([^.(]+)", head, re.M)
    name = re.search(r"Sim\.Name (\S+?);", head)
    simpins = re.search(r'Sim\.Pins "([^"]+)"', head)
    if not (nodes and name and simpins):
        return None
    on: dict[str, list[str]] = {}
    for pair in simpins.group(1).split():
        pin, _, node = pair.partition("=")
        on.setdefault(node, []).append(pin)
    order = nodes.group(1).split()
    if any(n not in on for n in order):
        return None
    count = max(len(on[n]) for n in order)
    if any(len(on[n]) not in (1, count) for n in order):
        return None
    units = [[on[n][i if len(on[n]) > 1 else 0] for n in order] for i in range(count)]
    have = set(symbol_pins)
    own = [[on[n][i] for n in order if len(on[n]) > 1] for i in range(count)]
    # a unit of the package the circuit does not draw (half of a dual) gets no instance
    units = [u for u, o in zip(units, own) if not o or any(pin in have for pin in o)]
    if not units or any(pin not in have for unit in units for pin in unit):
        return None
    if not re.search(rf"^\s*\.subckt\s+{re.escape(name.group(1))}\b", text, re.I | re.M):
        return None
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", mpn)
    return Filed(name.group(1), "X", units, text, f"{safe}.lib", "from cloud-spice")

