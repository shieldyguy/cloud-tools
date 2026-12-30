# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""What ngspice wrote, measured over the settled window."""
from __future__ import annotations

import math
from pathlib import Path

Series = list[tuple[float, float]]


def a_weight(f: float) -> float:
    """The A-weighting curve of IEC 61672 as a gain: 1 at 1 kHz."""
    def ra(f: float) -> float:
        q = f * f
        return 12194.217 ** 2 * q * q / ((q + 20.598997 ** 2) * math.sqrt((q + 107.65265 ** 2) * (q + 737.86223 ** 2)) * (q + 12194.217 ** 2))
    return ra(f) / ra(1000.0)


def band_rms(series: Series, weight=None) -> float | None:
    """A noise density (V/rtHz against Hz) summed to volts rms over its
    span. Between two points of the sweep the power follows the straight
    line they make on log axes, which is how a sweep in points a decade
    is drawn; `weight` is a gain against frequency (a_weight)."""
    pts = [(f, (v * (weight(f) if weight else 1.0)) ** 2) for f, v in series if f > 0]
    if len(pts) < 2:
        return None
    total = 0.0
    for (f1, p1), (f2, p2) in zip(pts, pts[1:]):
        if p1 <= 0 or p2 <= 0:
            total += (p1 + p2) / 2 * (f2 - f1)
            continue
        a = math.log(p2 / p1) / math.log(f2 / f1)
        total += p1 * f1 * math.log(f2 / f1) if abs(a + 1) < 1e-9 else p1 * f1 / (a + 1) * ((f2 / f1) ** (a + 1) - 1)
    return math.sqrt(total)


def at(series: Series, f: float) -> float | None:
    """The value at frequency f, between the sweep's points on log axes; None outside the sweep."""
    for (f1, v1), (f2, v2) in zip(series, series[1:]):
        if f1 <= f <= f2:
            if v1 <= 0 or v2 <= 0 or f1 == f2:
                return v1
            return v1 * (v2 / v1) ** (math.log(f / f1) / math.log(f2 / f1))
    return None


def sources(data: dict[str, Series]) -> dict[str, Series]:
    """ngspice's noise plot by device: `onoise_<device>` is a device's whole
    share at the output and `onoise_<device>_<kind>` (thermal, 1overf, id,
    rs...) the parts of it, so a vector that is another's name and one more
    word is left out. A device inside a subcircuit is <letter>.<x>.<name>."""
    names = [n[7:] for n in data if n.startswith("onoise_") and n != "onoise_spectrum"]
    have = set(names)
    whole = [n for n in names if not ("_" in n and n.rsplit("_", 1)[0] in have and "." not in n.rsplit("_", 1)[1])]
    return {n: data["onoise_" + n] for n in whole}


def read_wrdata(path: Path) -> dict[str, Series]:
    """wrdata with wr_vecnames and wr_singlescale: a header naming each
    column, time first, then one row per step. Vectors by their header
    name, lower case."""
    lines = path.read_text().splitlines()
    if not lines:
        return {}
    names = [n.lower() for n in lines[0].split()]
    out: dict[str, Series] = {n: [] for n in names[1:]}
    for line in lines[1:]:
        w = line.split()
        if len(w) != len(names):
            continue
        try:
            vals = [float(x) for x in w]
        except ValueError:
            continue
        for n, v in zip(names[1:], vals[1:]):
            out[n].append((vals[0], v))
    return out


def window(series: Series, t0: float, t1: float) -> Series:
    return [(t, v) for t, v in series if t0 <= t <= t1]


def measure(fn: str, series: Series) -> float | None:
    if not series:
        return None
    vs = [v for _, v in series]
    if fn == "max": return max(vs)
    if fn == "min": return min(vs)
    if fn == "vpp": return max(vs) - min(vs)
    if fn == "mean":
        # over time, not over samples: the simulator's steps crowd where the waveform moves fastest
        span = series[-1][0] - series[0][0]
        if span <= 0:
            return sum(vs) / len(vs)
        return sum(0.5 * (va + vb) * (tb - ta) for (ta, va), (tb, vb) in zip(series, series[1:])) / span
    # an ac sweep: (frequency, dB) pairs from the start of the sweep up
    if fn == "gain": return vs[0]
    if fn == "peak": return series[max(range(len(vs)), key=lambda k: vs[k])][0]
    if fn == "f3": return next((f for f, v in series if v < vs[0] - 3), None)
    if fn in ("freq", "duty"):
        mid = (max(vs) + min(vs)) / 2
        if max(vs) - min(vs) < 1e-3 * max(1.0, abs(mid)):    # a DC node: solver noise is not a frequency
            return 0.0 if fn == "freq" else None
        rises, highs, total = [], 0.0, 0.0
        prev_t, prev_v = series[0]
        for t, v in series[1:]:
            if prev_v < mid <= v:
                rises.append(t - (v - mid) * (t - prev_t) / (v - prev_v))
            if v >= mid:
                highs += t - prev_t
            total += t - prev_t
            prev_t, prev_v = t, v
        if fn == "duty":
            return highs / total if total else None
        if len(rises) < 2:
            return 0.0
        return (len(rises) - 1) / (rises[-1] - rises[0])
    raise SystemExit(f"unknown measure {fn!r}: freq vpp max min mean duty; ac: peak f3 gain max min")
