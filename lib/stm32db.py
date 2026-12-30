#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""MCU pin-database reading — shared by netlist-check and netlist-resolve.

Not a tool; nothing here prints. Import it:

    import os, sys
    sys.path.insert(0, os.path.expanduser("~/tools/lib"))
    from stm32db import find_db, build_index, normalize, load_pins, load_af

A vendor install's own copy is preferred over any checkout of the same data,
because the local one is what actually generates the firmware's init code.
"""

import glob
import os
import re


def find_db():
    """Locate the MCU pin database: $STM32_DB, else a vendor install's own
    copy under $STM32_TOOLS, else one unpacked beside the tools."""
    patterns = [
        os.environ.get("STM32_DB", ""),
        os.path.join(os.environ.get("STM32_TOOLS", "/opt/st"), "*/plugins/*mx_*/db/mcu"),
        os.path.expanduser("~/tools/data/stm32-db"),
    ]
    for pat in patterns:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]          # newest install wins
    return None


def find_embassy():
    """Fallback: an unpacked copy of the same data, for a machine with no
    vendor install. $STM32_CHIPS, else ~/tools/data/stm32-chips."""
    for pat in [os.environ.get("STM32_CHIPS", ""),
                os.path.expanduser("~/tools/data/stm32-chips"),
                os.path.expanduser("~/stm32-data-generated/data/chips")]:
        if pat and os.path.isdir(pat):
            return pat
    return None


def build_index(db):
    """Map concrete part names (STM32H750VBTx) to their db file.

    The database groups flash variants into one file, e.g.
    STM32G071C(6-8-B)Tx.xml covers ...C6Tx, ...C8Tx, ...CBTx.
    """
    index = {}
    for path in glob.glob(os.path.join(db, "STM32*.xml")):
        stem = os.path.basename(path)[:-4]
        m = re.match(r"^([^(]+)\(([^)]+)\)(.*)$", stem)
        if m:
            head, group, tail = m.groups()
            for variant in group.split("-"):
                index[head + variant + tail] = path
        else:
            index[stem] = path
    return index


def normalize(part):
    """STM32H750VBT6 -> STM32H750VBTx (temperature grade becomes 'x')."""
    part = part.strip().upper()
    return re.sub(r"[0-9]$", "x", part) if re.search(r"[0-9]$", part) else part


def load_pin_sets(xml_path):
    """pin position -> every (name, type, [signal names]) listed there, plus
    the package name. A remappable position lists more than one: the G0B1's
    LQFP-64 pin 43 is PA11 or PA9, pin 37 is PA9 or UCPD1_DBCC1.

    Pin elements come in two shapes and a single regex gets them wrong:
        <Pin Name="NRST" Position="14" Type="Reset"/>
        <Pin Name="PC0" Position="15" Type="I/O"> <Signal .../> ... </Pin>
    So split on the tag and look at each chunk.
    """
    text = open(xml_path, encoding="utf-8", errors="replace").read()
    pins = {}
    for chunk in text.split("<Pin ")[1:]:
        head, _, rest = chunk.partition(">")
        pos = re.search(r'Position="(\d+)"', head)
        name = re.search(r'Name="([^"]+)"', head)
        kind = re.search(r'Type="([^"]+)"', head)
        if not (pos and name):
            continue
        body = "" if head.rstrip().endswith("/") else rest.split("</Pin>")[0]
        pins.setdefault(int(pos.group(1)), []).append(
            (name.group(1), kind.group(1) if kind else "",
             re.findall(r'<Signal Name="([^"]+)"', body)))
    package = re.search(r'<Mcu\s[^>]*Package="([^"]+)"', text)
    return pins, (package.group(1) if package else "?")


def load_pins(xml_path):
    """pin position -> (name, type, [signal names]), plus the package name:
    the last pin listed at a position, as this has always answered. A caller
    that checks what a pin can do wants load_pin_sets (pin 43's USB_DM is on
    the first of its two listings)."""
    sets, package = load_pin_sets(xml_path)
    return {pos: listed[-1] for pos, listed in sets.items()}, package


def load_af(db, xml_path):
    """(pin name, signal) -> GPIO_AFn_PERIPH macro, if the AF file is present."""
    text = open(xml_path, encoding="utf-8", errors="replace").read()
    m = re.search(r'Name="GPIO"[^>]*Version="([^"]+)"', text)
    if not m:
        return {}
    af_path = os.path.join(db, "IP", "GPIO-%s_Modes.xml" % m.group(1))
    if not os.path.exists(af_path):
        return {}
    af_text = open(af_path, encoding="utf-8", errors="replace").read()
    table = {}
    for pin_m in re.finditer(r'<GPIO_Pin\s[^>]*Name="([^"]+)"(.*?)</GPIO_Pin>',
                             af_text, re.S):
        pin_name, body = pin_m.group(1), pin_m.group(2)
        for sig_m in re.finditer(
                r'<PinSignal Name="([^"]+)".*?<PossibleValue>'
                r'(GPIO_AF[^<]+)</PossibleValue>', body, re.S):
            table[(pin_name, sig_m.group(1))] = sig_m.group(2)
    return table


def lookup(part):
    """part number -> {pin position: (name, type, [signals])}, or {} if unknown.

    Convenience for callers that only want pin names and don't care which
    database answered.
    """
    db = find_db()
    if db is None:
        return {}
    index = build_index(db)
    key = normalize(part)
    if key not in index:
        return {}
    pins, _package = load_pins(index[key])
    return pins
