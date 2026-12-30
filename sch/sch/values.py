# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A passive's value as a quantity, so `10k`, `10kΩ`, `10K` and `10000`
compare equal and `100k` against `1kΩ` does not.

The legacy sheet carried fifteen parts whose value text said one
thing and whose part number said another: every resistor was filed as
the 1 kΩ it was copied from. The number is what gets ordered, so the
two are compared wherever a passive is read.
"""
from __future__ import annotations

import re

_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}
_UNIT = {"ω": "R", "ohm": "R", "ohms": "R", "r": "R", "f": "F", "h": "H", "hz": "Hz", "v": "V", "a": "A", "w": "W", "": ""}
_RE = re.compile(r"^(\d+(?:\.\d+)?|\.\d+)\s*([pnuµμmkKMG]?)\s*(ω|ohms?|r|f|h|hz|v|a|w)?$", re.I)
_RE_INFIX = re.compile(r"^(\d+)([pnuµμmkKMGrR])(\d+)$")     # 4k7, 4R7, 2n2


def parse(text: str) -> tuple[float, str] | None:
    """(magnitude, unit) for a value that reads as a quantity, else None.
    The unit is R, F, H, Hz, V, A, W or '' when the text gives none."""
    t = (text or "").strip()
    if " " in t:                                    # `500k PITCH`: the quantity, then a label
        return parse(t.split()[0])
    m = _RE_INFIX.match(t)
    if m:
        whole, pfx, frac = m.groups()
        unit = "R" if pfx in "rR" else ""
        scale = 1.0 if pfx in "rR" else _PREFIX[pfx]
        return float(f"{whole}.{frac}") * scale, unit
    m = _RE.match(t)
    if not m:
        return None
    num, pfx, unit = m.groups()
    if pfx and pfx.lower() == "m" and unit and unit.lower() == "hz":
        pfx = "M"                                   # 100mHz is nobody's oscillator
    return float(num) * _PREFIX.get(pfx, _PREFIX.get(pfx.lower(), 1.0)), _UNIT[(unit or "").lower()]


def same(a: str, b: str) -> bool:
    """Equal as quantities; unit-less on one side matches any unit; text
    that is not a quantity compares as text, case and spaces ignored."""
    pa, pb = parse(a), parse(b)
    if pa is None or pb is None:
        norm = lambda s: re.sub(r"\s+", "", (s or "")).lower()
        return norm(a) == norm(b)
    (ma, ua), (mb, ub) = pa, pb
    if ua and ub and ua != ub:
        return False
    if ma == 0 or mb == 0:
        return ma == mb
    return abs(ma - mb) / max(abs(ma), abs(mb)) < 1e-6

