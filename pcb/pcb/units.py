# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Copper in mil: "I always think about trace widths and
clearance in terms of mil ... to me it's a 16 mil hole and a 32 mil pad."

Two kinds of number. In mil, wherever a person reads or types it: track
widths, clearances, gaps and standoffs (pad edge to pad edge), via
diameters and drills, rings, pour spacing, necks, lane room, DRC rules and
net class values. In mm, as ever: part and pad sizes, pitch, board
coordinates and outlines, distances between pads, a `move`, px/mm. The
board file is KiCad's and stays in mm: this module is the printing and the
flags, never the model.

    mil(0.2)        '7.9 mil'      whole where whole, one decimal where not
    mil(0.1778)     '7 mil'
    via(0.8128, 0.4064)  '32/16 mil'
    to_mm('32')     0.8128         a bare number is mil
    to_mm('0.8mm')  0.8            an `mm` suffix is still read, converted
    to_mm('3')      refused        a bare number under 4 is an old mm value; '3.5mil' reads
"""
from __future__ import annotations

import argparse
import re

MIL = 0.0254            # mm per mil, exactly
FLOOR = 4.0             # mil: a bare number under it is refused, an old mm value (every old class line was 3.0 mm or under); 3.5mil, said so, reads

_WORD = re.compile(r"^\s*(-?[0-9]*\.?[0-9]+)\s*(mil|mm)?\s*$", re.I)


def num(mm: float) -> str:
    """The mil figure alone: whole where it is whole (within 0.05), else one decimal."""
    v = mm / MIL
    r = round(v)
    return f"{r:d}" if abs(v - r) < 0.05 else f"{v:.1f}"


def exact(mm: float) -> str:
    """The mil figure to write so it reads back as this mm: whole where whole, else three
    decimals (0.15 -> 5.906, which snap() reads back as 0.15)."""
    v = mm / MIL
    return f"{round(v):d}" if abs(v - round(v)) < 0.0005 else f"{v:.3f}".rstrip("0")


def mil(mm: float) -> str:
    """'8 mil'."""
    return f"{num(mm)} mil"


def via(dia: float, drill: float) -> str:
    """'32/16 mil'."""
    return f"{num(dia)}/{num(drill)} mil"


def kicad(mm: float) -> str:
    """'7 mil (0.1778 mm)': where KiCad's own number is matched by eye."""
    return f"{mil(mm)} ({mm:.4g} mm)"


def to_mm(word: str | float, what: str = "value") -> float:
    """A typed copper size to mm: a bare number is mil, `NNmil` mil, `N.Nmm` mm.
    A bare number under 4 (FLOOR) is refused, 0 aside: an old script's 0.8128 or 1.5 (mm)
    read as mil would lay a via or track a fortieth the size, and every old class line's
    width was 3.0 mm or under. A finer size says its unit: 3.5mil."""
    if isinstance(word, (int, float)):
        word = repr(float(word))
    m = _WORD.match(str(word))
    if not m:
        raise ValueError(f"{what} {word!r}: a number in mil (32), or with mm (0.8128mm)")
    v, unit = float(m.group(1)), (m.group(2) or "").lower()
    if unit == "mm":
        return v
    if not unit and 0 < abs(v) < FLOOR:
        raise ValueError(f"{what} {word}: copper sizes are in mil; a bare number under "
                         f"{FLOOR:g} is read as an old mm value: {v:g} mm is {exact(v)} mil, write {exact(v)}, "
                         f"or {v:g}mm; {v:g}mil if mil is meant")
    return snap(v * MIL)


def snap(mm: float) -> float:
    """mm from mil, onto the 0.1 um grid where it lands within 20 nm of it: a mm-native
    size written as three-decimal mil (0.15 mm = 5.906 mil, 2.5 mm = 98.425) reads back as
    0.15 and 2.5, not 0.1500124, which KiCad's DRC (in nm) would hold copper routed at
    exactly 0.15 to. A whole mil is exact anyway (8 mil = 0.2032)."""
    r6 = round(mm, 6)
    r4 = round(mm, 4)
    return r4 if abs(r6 - r4) < 2e-5 else r6


def arg(what: str = "value"):
    """An argparse type: the flag's mil (or NNmm) as mm."""
    def conv(s: str) -> float:
        try:
            return to_mm(s, what)
        except ValueError as e:
            raise argparse.ArgumentTypeError(str(e))
    conv.__name__ = "mil"
    return conv


_KMM = re.compile(r"(-?\d+(?:\.\d+)?) mm\b")


def kicad_text(txt: str) -> str:
    """A KiCad DRC line with its rule numbers said in mil, KiCad's mm after once:
    'clearance 0.2000 mm; actual 0.1500 mm' -> 'clearance 7.9 mil (0.2 mm); actual 5.9 mil (0.15 mm)'.
    Only the description; the items after ' [' (lengths, places) are mm and stay."""
    head, sep, tail = txt.partition(" [")
    head = _KMM.sub(lambda m: f"{num(float(m.group(1)))} mil ({float(m.group(1)):g} mm)", head)
    return head + sep + tail
