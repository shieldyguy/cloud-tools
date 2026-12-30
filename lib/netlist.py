#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Protel netlist parsing — shared by netlist-check and netlist-resolve.

Not a tool; nothing here prints. Import it:

    import os, sys
    sys.path.insert(0, os.path.expanduser("~/tools/lib"))
    from netlist import parse_netlist, is_power, rail_voltage

One parser for both tools. A netlist that parses two ways is a bug you find
twice and fix once.
"""

import re

# ---------------------------------------------------------------- parsing


def parse_netlist(path):
    """Protel netlist or sch circuit file -> (components, nets).

    components: designator -> part number
    nets:       net name   -> [(designator, pin), ...]

    The format is read off the content: a circuit file has `part` and
    `net` statements, a Protel export has `[` and `(` blocks.
    """
    text = open(path, encoding="utf-8", errors="replace").read()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if is_circuit(text):
        return parse_circuit(text)

    components = {}
    for block in re.findall(r"\[\s*\n(.*?)\n\]", text, re.S):
        lines = [ln.strip() for ln in block.split("\n")]
        if lines and lines[0]:
            components[lines[0]] = lines[2] if len(lines) > 2 else ""

    nets = {}
    for name, body in re.findall(r"\(\s*\n([^\n]+)\n(.*?)\)\s*\n", text, re.S):
        pins = []
        for entry in body.strip().split("\n"):
            entry = entry.strip()
            if "-" in entry:
                desig, pin = entry.rsplit("-", 1)
                if pin.isdigit():
                    pins.append((desig, int(pin)))
        nets[name.strip()] = pins
    return components, nets


# ---------------------------------------------------------------- circuit file

# The `sch` circuit format (~/tools/sch/sch/circuit.py is the drawing
# tool's own parser):
#
#     part U1 DRV8220DSGR DRV8220 kind=ic  # refdes, part number, value, kind=
#     net  VS  U1.22 U1.VS C1.1            # pins by number or symbol name
#
# The part number the parts library is keyed by is the MPN, which lives in
# the filed part.json, not on the part line. A part that was never filed
# falls back to its value, then its LCSC id, so `parts --missing` names it.

_CIRCUIT_VERB = re.compile(r"^\s*(part|net)\s+\S", re.M)


def is_circuit(text):
    return bool(_CIRCUIT_VERB.search(text)) and not re.search(r"^\[\s*$", text, re.M)


def _pin_key(name):
    return "".join(ch for ch in name.upper() if ch not in " _")


def _symbol_pins(lcsc):
    """[(number, name)] from the filed part.json, and its MPN. None if unfiled."""
    import json
    import os
    import parts_cache
    # The token is an LCSC id or an MPN; both name a filed part (README: "an
    # MPN and an LCSC id are interchangeable on every verb").
    pj = parts_cache.filed(lcsc)
    path = os.path.dirname(pj) if pj else parts_cache.by_lcsc(lcsc)
    if path is None:
        return None, None
    with open(os.path.join(path, "part.json"), encoding="utf-8") as f:
        d = json.load(f)
    pins = [(p.get("number", ""), p.get("name", ""))
            for p in d.get("symbol", {}).get("pins", [])]
    return d.get("mpn") or None, pins


def parse_circuit(text):
    components, nets, pins_of = {}, {}, {}
    for raw in text.split("\n"):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        words = line.split()
        verb, args = words[0].lower(), words[1:]
        if verb == "part" and len(args) >= 2:
            ref, lcsc = args[0], args[1]
            value = " ".join(w for w in args[2:] if "=" not in w)   # kind=, label= are attributes, not the value
            mpn, pins = _symbol_pins(lcsc)
            components[ref] = mpn or value or lcsc
            pins_of[ref] = pins or []
        elif verb == "net" and len(args) >= 2:
            name = args[0]
            for w in args[1:]:
                if "." not in w:
                    continue
                ref, pin = w.split(".", 1)
                number = _pin_number(pins_of.get(ref, []), pin)
                if number is not None:
                    nets.setdefault(name, []).append((ref, number))
    return components, nets


def _pin_number(pins, key):
    """Circuit files name pins by number or by symbol name; bundles want the
    number (an int, or the string a lettered pin carries). Unresolvable names are dropped silently here and show up in
    coverage as a pin the netlist never listed -- the same failure a Protel
    export with a bad pin gives."""
    if key.isdigit():
        return int(key)
    want = _pin_key(key)
    hits = [n for n, name in pins if _pin_key(name) == want]
    if len(hits) == 1:
        return int(hits[0]) if hits[0].isdigit() else hits[0]
    if any(n == key for n, _ in pins):
        return key                              # a lettered pin number: USB-C A5, B7 (keys-mini)
    return None


# ---------------------------------------------------------------- net classes

# Power and ground nets -- never interesting to a signal check, and they touch
# many pins. Deliberately loose: a false "this is power" only skips a net.
POWER = re.compile(r"^([+-]|V(DD|SS|BAT|REF|CC|EE)|GND|AGND|DGND)")


def is_power(net_name):
    """Does this net name look like a supply or a ground?"""
    return bool(POWER.match(net_name.upper()))


GROUNDS = {"GND", "GNDA", "GNDD", "AGND", "DGND", "VSS", "VSSA"}

# +3.3V, -12V, 24V  |  +3V3, 1V8
_DECIMAL = re.compile(r"^([+-]?)(\d+(?:\.\d+)?)V$", re.I)
_INFIX = re.compile(r"^([+-]?)(\d+)V(\d+)$", re.I)


def rail_voltage(net_name):
    """(volts, why) for a net whose NAME states its voltage, else (None, None).

    Name-shaped inference and nothing else -- it never reads a component. The
    caller prints `why` because a rail this got wrong silently would poison
    every limit resolved against it.
    """
    name = net_name.strip()
    if name.upper() in GROUNDS:
        return 0.0, "ground by name"

    m = _DECIMAL.match(name)
    if m:
        sign, digits = m.groups()
        return float(digits) * (-1 if sign == "-" else 1), "%s -> %s V" % (name, digits)

    m = _INFIX.match(name)
    if m:
        sign, whole, frac = m.groups()
        volts = float("%s.%s" % (whole, frac))
        return volts * (-1 if sign == "-" else 1), "%s -> %g V" % (name, volts)

    return None, None
