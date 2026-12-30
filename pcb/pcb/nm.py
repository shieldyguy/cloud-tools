# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Copper coordinates to the nanometre, as KiCad writes them.

sx writes a float to 4 decimals. A pad centre on a rotated or off-grid
footprint often needs all 6 (99.240804), and a track end written 99.2408
sits 4 nm off it: KiCad does not count it attached. Every writer of
a segment, via or arc end goes through num() or xy(); they return strings,
which sx writes raw."""


def num(v: float) -> str:
    s = f"{float(v):.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def xy(x: float, y: float) -> list[str]:
    return [num(x), num(y)]
