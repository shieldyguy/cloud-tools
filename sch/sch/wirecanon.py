# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A tile's wires as the picture draws them, for its hash.

The same ink comes back from a round trip cut into other pieces: a KiCad
resave and a pull split thermo's CS run at its junction (one wire became
two end to end), turned a TC_N stub end for end, and left a run drawn twice
over a shorter one. The picture is the same, the SVG lines are not, and
the TC tile's hash moved on a drawing nobody touched. So each net's
straight runs are merged here into the longest runs they draw, every piece
written from its lower end, before review hashes the tile.
"""
from __future__ import annotations

import re

WIRE = re.compile(r'^<polyline points="([^"]+)"(.*?)><title>(.*?)</title></polyline>$')
EPS = 1e-6


def _pt(s: str) -> tuple[float, float]:
    x, y = s.split(",")
    return round(float(x), 1), round(float(y), 1)


def canon(lines: list[str]) -> list[str]:
    """`lines` with every wire polyline replaced by its net's merged runs:
    one two-point polyline per maximal straight horizontal or vertical run,
    lower end first; a slanted piece stays a piece, lower end first, once.
    Every other line passes through as it is."""
    out, runs, slants = [], {}, {}
    for line in lines:
        m = WIRE.match(line.strip())
        if not m:
            out.append(line)
            continue
        style = (m.group(2), m.group(3))
        pts = [_pt(p) for p in m.group(1).split()]
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            if a[1] == b[1]:
                runs.setdefault((style, "h", a[1]), []).append(tuple(sorted((a[0], b[0]))))
            elif a[0] == b[0]:
                runs.setdefault((style, "v", a[0]), []).append(tuple(sorted((a[1], b[1]))))
            else:
                slants.setdefault(style, set()).add(tuple(sorted((a, b))))
    f = lambda v: f"{v:.1f}"
    for (style, axis, at), spans in runs.items():
        spans.sort()
        merged = [list(spans[0])]
        for lo, hi in spans[1:]:
            if lo <= merged[-1][1] + EPS:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        for lo, hi in merged:
            pts = f"{f(lo)},{f(at)} {f(hi)},{f(at)}" if axis == "h" else f"{f(at)},{f(lo)} {f(at)},{f(hi)}"
            out.append(f'<polyline points="{pts}"{style[0]}><title>{style[1]}</title></polyline>')
    for style, segs in slants.items():
        for a, b in segs:
            out.append(f'<polyline points="{f(a[0])},{f(a[1])} {f(b[0])},{f(b[1])}"{style[0]}><title>{style[1]}</title></polyline>')
    return out
