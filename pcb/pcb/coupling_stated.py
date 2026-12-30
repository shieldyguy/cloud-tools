# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb coupling's stated file, and the judging it allows: each listener against its limit, band by band.

The tool invents no current, no impedance and no limit. A file NAME.coupling beside the circuit file
(or --stated FILE) states them, one a line, `#` to the end of a line a comment, `placeholder` anywhere
on a line marking a number nobody has ruled on (it is carried onto every figure it touches):

  amps  PAD AMPS                       the current in the path that ends at PAD, at every frequency
                                       (the old form: taken as said, and flagged `unbanded`)
  amps  PAD AMPS band LO HI            that level anywhere from LO to HI, nothing outside
  amps  PAD AMPS at F                  one frequency
  amps  PAD F:AMPS F:AMPS ...          a spectrum: a line at each frequency
  limit PAD VOLTS [band LO HI]         what the path that ends at PAD tolerates, all its talkers summed;
  limit PAD NdB level VOLTS [band LO HI]   or as dB under a signal level. Several lines, several bands
  z     PAD OHMS [band LO HI]          the listener's impedance to the reference net at PAD: with it and
                                       --cap, the picofarads from a net with stated volts become volts
  volts NET VOLTS at F | band LO HI    the swing on a net (peak), at one frequency or anywhere in a band
  volts NET F:VOLTS F:VOLTS ...        its spectrum, a line at each frequency
  volts NET VOLTS edge T rate F        a square wave of that swing, edges T long, F a second: the envelope
                                       of its harmonics, (2 V / pi) (F / f), falling again above 1 / (pi T)
  source PAD OHMS HENRIES              a supply's source at PAD, R and L in series (a regulator's output;
                                       a connector, for what the cable and its far end are)
  source PAD OHMS HENRIES return PAD2  the same where the supply comes in at a pad of a part that has no
                                       pad on the reference net (a buck's inductor, a rectifier's diode):
                                       the source stands between PAD and PAD2, where its current returns
                                       (the output capacitor's ground pad, the regulator's)
  path  NAME FROM_PAD TO_PAD           a path given outright: 1 A in at FROM_PAD, out at TO_PAD, for a
                                       loop the board's parts do not show
  link  PAD PAD2                       two pads a part joins when it conducts, which its footprint does
                                       not show: a relay's closed contact, a switch, a transistor that
                                       is on. A plain link in the solve, as a series resistor is; the two
                                       nets are one circuit when both are signals or both supplies
  ohms  PAD PAD2 OHMS                  a series part's resistance between its two pads (a resistor in a
                                       signal, a ferrite's): its link carries that many ohms and not a
                                       plain link's none. What it does to a path that is only read shows
                                       where a capacitor stands behind it (a filter's corner)

A PAD is REF.PAD, the end of a path (`pcb coupling BOARD --paths` lists them), or a declared path's NAME.

The judging (listeners()). For each limit, band by band, only the solved frequencies inside the band
count (the run adds the band's two ends to the sweep when it has none there, and every stated single
frequency or spectral line that falls inside a band). Each stated talker's figure is its largest
contribution inside the band: |Z| between the two paths times the talker's amps there; a spectrum's
lines are added up (magnitudes for the worst case, in squares for the RSS). The listener's figure is
the sum over all talkers, twice: the worst case, every talker's magnitude added, on which the verdict
is taken, and the root sum of squares beside it. One current split over several pins therefore counts
whole. A capacitive talker is in the same table: V f(C) with C the picofarads between the talker's
net and the listener pad's net, V Z / (Z + 1 / (j w C_m)) with the listener's own copper capacitance
C_g across Z. A verdict is given only when the raster allows it: each figure carries how far the
raster can put it off (raster_band()), and a sum whose band straddles the limit is `too close to call`.

A run that drives only some paths (--only). A stated current or limit on a path that is only read is
kept (read_amps, read_limits) and judged from what was read: |Z| between a driven path and a read one
is the read path's volts per amp in the driven one (Solved.heard; the same number the other way round,
by reciprocity). Three things cannot be formed for such a pair and are said to be absent on its talker's
line: the raster's band (it needs the read path's own impedance, which is not solved), the supply
source's share, and where the shared copper is (both need the read path's currents). Two paths that are
both only read have no figure: that talker is named on the row as not summed. Every row says how many of
the stated currents with anything inside its band it sums. A row with a talker missing or a band absent
reads not judged, with its sum beside it and the reason: the verdict is the sum against the sum of its
talkers' bands, and one of them is not there."""
from __future__ import annotations

import math
from pathlib import Path


def _num(s: str) -> float:
    from .coupling import num
    return num(s)


def raster_band(d: float) -> dict:
    """How far a transfer impedance read on a d mm raster can be from the 0.1 mm one: |dZ| <= rel |Z| +
    k sqrt(|Z_aa Z_bb|), Z_aa a path's own impedance without its capacitors' reactance. The second term
    is why a weak term is the uncertain one: it is the small difference of two paths' ground
    potentials. Measured on a 2-layer audio board (46 paths, the 962 pairs of different circuits, at
    20 Hz and 20 kHz): every pair inside these bands (the worst needed k = 0.0016 at 0.2 mm with 25 %,
    0.00026 at 0.15 mm with 15 %)."""
    own = "the two paths' own impedance (their geometric mean, capacitors' reactance left out)"
    if d >= 0.175:
        return dict(raster_mm=d, coarse=True, rel=0.25, k=2e-3, note=f"coarse raster: a figure can be off by 25 % of itself plus 0.002 of {own}")
    if d >= 0.125:
        return dict(raster_mm=d, coarse=False, rel=0.15, k=4e-4, note=f"a figure can be off by 15 % of itself plus 0.0004 of {own}")
    return dict(raster_mm=d, coarse=False, rel=0.0, k=0.0, note="the finest raster the error was measured against: its own error is not measured, and no band is put on its figures")


# ---------------------------------------------------------------- reading

def _spectrum(w: list, where: str, unit: str) -> dict:
    """The words after the name: a level and where it lives in frequency."""
    if w and all(":" in x for x in w):
        pts = sorted((_num(x.split(":")[0]), _num(x.split(":")[1])) for x in w)
        return dict(kind="lines", points=pts)
    if not w:
        raise SystemExit(f"{where}: want a level in {unit}")
    lvl, rest = _num(w[0]), w[1:]
    if not rest:
        return dict(kind="all", level=lvl)
    if rest[0] == "band" and len(rest) == 3:
        lo, hi = _num(rest[1]), _num(rest[2])
        if not lo <= hi:
            raise SystemExit(f"{where}: band {rest[1]} {rest[2]} runs backwards")
        return dict(kind="band", level=lvl, band=(lo, hi))
    if rest[0] == "at" and len(rest) == 2:
        return dict(kind="tone", level=lvl, f=_num(rest[1]))
    if rest[0] == "edge" and len(rest) == 4 and rest[2] == "rate":
        return dict(kind="edge", level=lvl, edge=_num(rest[1].rstrip("s")), rate=_num(rest[3]))
    raise SystemExit(f"{where}: after the level want nothing, `band LO HI`, `at F`" + (", or `edge SECONDS rate HZ`" if unit == "volts" else "") + f"; got {' '.join(rest)}")


def level_at(e: dict, f: float) -> float:
    """A stated level at one frequency (0 where it has none). Lines are not levels: see lines_in()."""
    k = e["kind"]
    if k == "all":
        return e["level"]
    if k == "band":
        return e["level"] if e["band"][0] * (1 - 1e-9) <= f <= e["band"][1] * (1 + 1e-9) else 0.0
    if k == "tone":
        return e["level"] if abs(f / e["f"] - 1) < 1e-6 else 0.0
    if k == "edge":
        if f < e["rate"] * (1 - 1e-9):
            return 0.0
        return 2 * e["level"] / math.pi * (e["rate"] / f) * min(1.0, 1.0 / (math.pi * f * e["edge"]))
    return 0.0


def words(e: dict, unit: str) -> str:
    from .coupling import eng
    k = e["kind"]
    if k == "all":
        return f"{eng(e['level'], unit)} at every frequency (unbanded)"
    if k == "band":
        return f"{eng(e['level'], unit)} from {eng(e['band'][0], 'Hz')} to {eng(e['band'][1], 'Hz')}"
    if k == "tone":
        return f"{eng(e['level'], unit)} at {eng(e['f'], 'Hz')}"
    if k == "edge":
        return f"{eng(e['level'], unit)} square wave, {eng(e['edge'], 's')} edges, {eng(e['rate'], 'Hz')}"
    return "lines: " + ", ".join(f"{eng(a, unit)} at {eng(f, 'Hz')}" for f, a in e["points"])


def in_band(e: dict, lo: float, hi: float) -> bool:
    """Whether a stated current or swing has anything between lo and hi, by what the line says: whatever
    the run solved."""
    k = e["kind"]
    if k == "all":
        return True
    if k == "band":
        return e["band"][0] <= hi * (1 + 1e-9) and e["band"][1] >= lo * (1 - 1e-9)
    if k == "tone":
        return lo * (1 - 1e-9) <= e["f"] <= hi * (1 + 1e-9)
    if k == "edge":
        return e["rate"] <= hi * (1 + 1e-9)
    return any(lo <= f <= hi for f, _ in e["points"])


def pre_stated(path) -> dict:
    """What the paths' derivation needs from the stated file before any path is known: the pads said to
    be sources (a supply with one as an end is rooted there) and the paths declared outright."""
    out = dict(root_pads=set(), declared=[], feeds={}, links=[], ohms={})
    if not path or not Path(path).exists():
        return out
    for k, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        w = [x for x in line.split("#")[0].split() if x != "placeholder"]
        if w and w[0] == "source" and len(w) == 4:
            out["root_pads"].add(w[1])
        if w and w[0] == "source" and len(w) == 6:
            if w[4] != "return":
                raise SystemExit(f"{path}:{k}: want `source PAD OHMS HENRIES return PAD2`")
            out["root_pads"].add(w[1]); out["feeds"][w[1]] = w[5]
        if w and w[0] == "link":
            if len(w) != 3 or w[1] == w[2]:
                raise SystemExit(f"{path}:{k}: want `link PAD PAD2`, two pads")
            out["links"].append((w[1], w[2]))
        if w and w[0] == "ohms":
            try:
                assert len(w) == 4 and w[1] != w[2]
                out["ohms"][(w[1], w[2])] = _num(w[3])
            except (AssertionError, ValueError):
                raise SystemExit(f"{path}:{k}: want `ohms PAD PAD2 OHMS`, a series part's two pads and its resistance")
        if w and w[0] == "path":
            if len(w) != 4:
                raise SystemExit(f"{path}:{k}: want `path NAME FROM_PAD TO_PAD`")
            out["declared"].append((w[1], w[2], w[3]))
    return out


def read_stated(path: Path, T, on_board=(), nets=()) -> dict:
    """The stated file (the module's docstring), checked against the board's paths T. on_board: every pad
    of the board, so a line naming a pad that is no path's end on this run is skipped and said, not
    fatal; nets: the board's net names, for `volts`."""
    ids = {p.id for p in T.paths}
    read = {p.id for p in (getattr(T, "read", None) or ())}
    roots = {k for t in (getattr(T, "model", None) or T.trees) for _, k in t["links"]}
    out = dict(amps={}, limits={}, z={}, volts={}, sources={}, skipped=[], read_amps={}, read_limits={}, read_z={}, file=str(path), declared=[p.id for p in T.paths if p.how == "declared"])
    want = "want `amps PAD ...`, `limit PAD ...`, `z PAD OHMS`, `volts NET ...`, `source PAD OHMS HENRIES [return PAD2]`, `link PAD PAD2`, `ohms PAD PAD2 OHMS` or `path NAME FROM TO` (pcb coupling --help)"
    for k, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        w = line.split("#")[0].split()
        if not w:
            continue
        where = f"{path}:{k}"
        ph = "placeholder" in w
        w = [x for x in w if x != "placeholder"]
        if w[0] in ("path", "link", "ohms"):
            continue
        if w[0] == "source" and len(w) in (4, 6):
            if w[1] in roots:
                out["sources"][w[1]] = (_num(w[2]), _num(w[3]), ph)
            elif w[1] in on_board:
                out["skipped"].append(w[1])
            else:
                raise SystemExit(f"{where}: {w[1]} is not a circuit's root pad (`pcb coupling BOARD --paths` lists them)")
            continue
        if w[0] not in ("amps", "limit", "z", "volts") or len(w) < 3:
            raise SystemExit(f"{where}: {want}")
        if w[0] == "volts":
            if nets and w[1] not in nets:
                raise SystemExit(f"{where}: {w[1]} is not a net of this board")
            e = _spectrum(w[2:], where, "volts")
            if e["kind"] == "all":
                raise SystemExit(f"{where}: a swing needs its frequency content: `at F`, `band LO HI`, F:V lines, or `edge SECONDS rate HZ`")
            out["volts"].setdefault(w[1], []).append(dict(e, placeholder=ph))
            continue
        pre = "read_" if w[1] not in ids and w[1] in read else ""       # a path this run only reads (--only): kept apart, judged from what was read (listeners())
        if w[1] not in ids and not pre and w[1] in on_board:            # a pad that is no path's end on this run
            out["skipped"].append(w[1])
            continue
        if w[1] not in ids and not pre:
            near = sorted(i for i in ids if i.split(".")[0] == w[1].split(".")[0])
            raise SystemExit(f"{where}: {w[1]} is not the end of a path" + (f"; on that part: {' '.join(near)}" if near else "") + " (`pcb coupling BOARD --paths` lists them)")
        if w[0] == "amps":
            out[pre + "amps"].setdefault(w[1], []).append(dict(_spectrum(w[2:], where, "amps"), placeholder=ph))
            continue
        rest = w[3:]
        band = None
        if "band" in rest:
            q = rest.index("band")
            if len(rest) < q + 3:
                raise SystemExit(f"{where}: want `band LO HI`")
            band = (_num(rest[q + 1]), _num(rest[q + 2]))
            if not band[0] <= band[1]:
                raise SystemExit(f"{where}: band {rest[q + 1]} {rest[q + 2]} runs backwards")
            rest = rest[:q] + rest[q + 3:]
        if w[0] == "z":
            if rest:
                raise SystemExit(f"{where}: want `z PAD OHMS [band LO HI]`")
            out[pre + "z"].setdefault(w[1], []).append(dict(ohm=_num(w[2]), band=band, placeholder=ph))
            continue
        opt = dict(zip(rest[0::2], rest[1::2]))
        level = _num(opt["level"]) if "level" in opt else None
        if w[2].lower().endswith("db"):
            if level is None:
                raise SystemExit(f"{where}: a limit in dB needs `level VOLTS`, the signal it is under")
            volts = level * 10 ** (-abs(float(w[2][:-2])) / 20)
        else:
            volts = _num(w[2])
        out[pre + "limits"].setdefault(w[1], []).append(dict(volts=volts, level=level, said=w[2], band=band, placeholder=ph))
    return out


def extra_freqs(st: dict, freqs: list, most: int = 10) -> list:
    """The frequencies the stated file asks of the sweep beyond its own: the two ends of every limit's band
    (a coupling that rises with frequency is largest at the top end, so a sweep that stops short of it reads
    low); every stated single frequency and spectral line inside a limit's band, of a talker that is only
    read too (it is judged from what is read on it: listeners()). The bands are the driven listeners'. At
    most `most` are added, the lowest; a talker whose frequency is then not solved is named on its
    listener's row as not summed (listeners()), never left out of a row that says all talkers."""
    bands = [l["band"] for ls in st["limits"].values() for l in ls if l["band"]]
    add = []
    for lo, hi in bands:
        add += [lo, hi]
    for es in list(st["amps"].values()) + list(st.get("read_amps", {}).values()) + list(st["volts"].values()):
        for e in es:
            fs = [e["f"]] if e["kind"] == "tone" else ([f for f, _ in e["points"]] if e["kind"] == "lines" else ([e["rate"]] if e["kind"] == "edge" else []))
            add += [f for f in fs if any(lo <= f <= hi for lo, hi in bands)]
    new = []
    for f in add:
        if not any(abs(f / g - 1) < 1e-6 for g in list(freqs) + new):
            new.append(f)
    return sorted(new)[:most]


# ---------------------------------------------------------------- judging

def _interp(freqs: list, vals, f: float) -> float:
    """|Z| at f between the solved frequencies, straight on log-log; the nearest end outside them."""
    import numpy as np
    v = np.maximum(np.asarray(vals, float), 1e-30)
    return float(np.exp(np.interp(math.log(f), np.log(freqs), np.log(v))))


def cap_volts(v: float, w: float, cm: float, cg: float, z: float) -> float:
    """The capacitive divider: volts on a listener of impedance z (ohms, to the reference net) with its
    own capacitance cg across it, from v volts on a net cm farads away: |v jwCm z / (1 + jw (Cm + Cg) z)|."""
    return abs(v * 1j * w * cm * z / (1 + 1j * w * (cm + cg) * z))


def listeners(sv, st: dict, cap: dict = None, band: dict = None) -> list:
    """Each limit, band by band, against every stated talker (the module's docstring). cap: the
    capacitance solve's {nets, pF: [[..]]} (None: not solved). band: raster_band()'s. One row per
    (listener, band), the stated listeners in the file's order: the driven ones, then the ones only read.
    A row's `stated_in_band` counts the stated currents with anything inside its band by what their lines
    say, and `summed` the ones of them that are in the sum whole; `not_summed` names the rest with the
    reason (neither path driven; stated at a frequency this run did not solve). A row with any of them is
    not judged and never says all talkers; a talker's `read` names the path of its
    pair that was read and not driven (its err is None: no band)."""
    import numpy as np
    from .coupling import eng
    idx = {p.id: k for k, p in enumerate(sv.T.paths)}
    F = list(sv.freqs)
    band = band or dict(rel=0.0, k=0.0, coarse=False)
    Zm = np.abs(sv.Z + np.transpose(sv.Z, (0, 2, 1))) / 2
    Zc = (sv.Z + np.transpose(sv.Z, (0, 2, 1))) / 2
    Zs = (sv.Zsrc + np.transpose(sv.Zsrc, (0, 2, 1))) / 2 if sv.Zsrc is not None else np.zeros_like(Zc)
    dg = np.einsum("fii->fi", sv.Z)
    own = np.sqrt(np.abs(dg.real + 1j * np.maximum(dg.imag, 0)))        # each path's own copper: a capacitor's reactance is no part of it
    cnet = {n: k for k, n in enumerate(cap["nets"])} if cap else {}
    ridx = {p.id: k for k, p in enumerate(getattr(sv.T, "read", None) or [])}
    heard = sv.heard if getattr(sv, "heard", None) is not None else None      # [f, read path, driven path]
    all_amps = list(st["amps"].items()) + list(st.get("read_amps", {}).items())
    rows = []
    for v, lims in list(st["limits"].items()) + list(st.get("read_limits", {}).items()):
        i = idx.get(v)                                           # None: the listener is only read
        lnet = sv.T.paths[i].net if i is not None else sv.T.read[ridx[v]].net
        for lim in lims:
            lo, hi = lim["band"] or (0.0, math.inf)
            fin = [k for k, f in enumerate(F) if lo * (1 - 1e-9) <= f <= hi * (1 + 1e-9)]
            talkers, not_summed = [], []
            for a_, es in all_amps:
                if a_ == v:
                    continue
                j = idx.get(a_)
                if i is not None and j is not None:              # both driven: the matrix, with its band
                    zcol, ocol, rd = Zm[:, i, j], own[:, i] * own[:, j], None
                elif heard is not None and (i is not None or j is not None):       # one of the two only read: what was read on it
                    rd = a_ if j is None else v
                    zcol, ocol = np.abs(heard[:, ridx[rd], i if j is None else j]), None
                else:                                            # both only read: no figure on this run
                    if any(in_band(e, lo, hi) for e in es):
                        not_summed.append(dict(talker=a_, why=f"neither {a_} nor {v} was driven on this run: no figure between two paths that are both only read (--only {v},{a_} drives them)"))
                    continue
                best, lines_w, lines_q, lines_e = None, 0.0, 0.0, 0.0
                unsolved = []                                    # what the line states inside the band at no frequency this run can give a figure for
                for e in es:
                    if e["kind"] == "lines":
                        out_ = [f for f, _ in e["points"] if lo <= f <= hi and not F[0] * (1 - 1e-9) <= f <= F[-1] * (1 + 1e-9)]
                        if out_:
                            unsolved.append(f"its lines at {', '.join(eng(f, 'Hz') for f in out_)} are outside the frequencies solved ({eng(F[0], 'Hz')} to {eng(F[-1], 'Hz')})")
                        for f, amp in e["points"]:
                            if lo <= f <= hi and F[0] * (1 - 1e-9) <= f <= F[-1] * (1 + 1e-9):
                                zz = _interp(F, zcol, f)
                                er = band["rel"] * zz + band["k"] * _interp(F, ocol, f) if ocol is not None else None
                                lines_w += zz * amp; lines_q += (zz * amp) ** 2; lines_e += er * amp if er is not None else 0.0
                                if best is None or zz * amp > best["volts"]:
                                    best = dict(f=f, ohm=zz, amps=amp, volts=zz * amp, err=er * amp if er is not None else None, k=None, e=e)
                        continue
                    if in_band(e, lo, hi) and not any(level_at(e, F[k]) > 0 for k in fin):
                        unsolved.append(f"stated {words(e, 'A')}, and no frequency solved inside the band is one it has a level at" + (f" (--at {e['f']:g} solves it)" if e["kind"] == "tone" else ""))
                    for k in fin:
                        amp = level_at(e, F[k])
                        if amp > 0 and (best is None or zcol[k] * amp > best["volts"]):
                            best = dict(f=F[k], ohm=float(zcol[k]), amps=amp, volts=float(zcol[k] * amp),
                                        err=float((band["rel"] * zcol[k] + band["k"] * ocol[k]) * amp) if ocol is not None else None, k=k, e=e)
                if unsolved and fin:                             # with no frequency solved in the band the whole row says so
                    not_summed.append(dict(talker=a_, why="; ".join(unsolved) + (": the part of it that was solved is in the sum" if best is not None else "")))
                if best is None:
                    continue
                if lines_w:                                      # a spectrum's lines are all there at once: added up
                    best = dict(best, volts=lines_w, rss=math.sqrt(lines_q), err=lines_e if ocol is not None else None, lines=True)
                k = best["k"] if best["k"] is not None else min(range(len(F)), key=lambda q: abs(math.log(F[q] / best["f"])))
                if rd is None:
                    zc, zs = Zc[k, i, j] - Zs[k, i, j], Zs[k, i, j]
                    part = "source" if abs(zs) > 0.5 * abs(Zc[k, i, j]) else ("resistive" if abs(zc.real) >= abs(zc.imag) else "magnetic")
                    reg = sv.regions.get((k, min(i, j), max(i, j)))
                else:                                            # the source's share and the shared copper need the read path's currents: absent
                    zr = heard[k, ridx[rd], i if j is None else j]
                    part, reg = ("resistive" if abs(zr.real) >= abs(zr.imag) else "magnetic"), None
                talkers.append(dict(talker=a_, through="copper", part=part, f=best["f"], ohm=best["ohm"], amps=best["amps"], volts=best["volts"],
                                    rss=best.get("rss", best["volts"]), err=best["err"], placeholder=bool(best["e"]["placeholder"]),
                                    unbanded=best["e"]["kind"] == "all", said=words(best["e"], "A"), where=reg, read=rd))
            zl = next((z for z in (st["z"].get(v) or st.get("read_z", {}).get(v, [])) if not z["band"] or not lim["band"] or (z["band"][0] <= hi and z["band"][1] >= lo)), None)
            not_judged = []
            for net, es in st["volts"].items():
                if net == lnet:
                    continue
                if not cap or net not in cnet or lnet not in cnet:
                    not_judged.append(dict(talker=net, through="capacitance", why="the capacitance between nets is not solved on this run (--cap)" if not cap else "one of the two nets has no copper in the capacitance solve"))
                    continue
                cm = abs(cap["pF"][cnet[lnet]][cnet[net]]) * 1e-12
                if zl is None:
                    not_judged.append(dict(talker=net, through="capacitance", pF=float(f"{cm * 1e12:.3g}"), why=f"no impedance is stated for {v} (`z {v} OHMS`): it stays in pF"))
                    continue
                cg = max(0.0, sum(abs(x) for q, x in enumerate(cap["pF"][cnet[lnet]]) if q != cnet[lnet]) * 1e-12 - cm)
                best, lw, lq = None, 0.0, 0.0
                fs = [F[k] for k in fin] + [f for f in (lo, hi) if 0 < f < math.inf]
                for e in es:
                    if e["kind"] == "lines":
                        for f, amp in e["points"]:
                            if lo <= f <= hi:
                                x = cap_volts(amp, 2 * math.pi * f, cm, cg, zl["ohm"])
                                lw += x; lq += x * x
                                if best is None or x > best["volts"]:
                                    best = dict(f=f, swing=amp, volts=x, e=e)
                        continue
                    for f in fs + ([e["f"]] if e["kind"] == "tone" and lo <= e["f"] <= hi else []) + ([e["rate"]] if e["kind"] == "edge" and lo <= e["rate"] <= hi else []):
                        amp = level_at(e, f)
                        x = cap_volts(amp, 2 * math.pi * f, cm, cg, zl["ohm"]) if amp > 0 else 0.0
                        if x > 0 and (best is None or x > best["volts"]):
                            best = dict(f=f, swing=amp, volts=x, e=e)
                if best is None:
                    continue
                if lw:
                    best = dict(best, volts=lw, rss=math.sqrt(lq))
                talkers.append(dict(talker=net, through="capacitance", part="capacitive", f=best["f"], pF=float(f"{cm * 1e12:.3g}"), swing=best["swing"], z_ohm=zl["ohm"],
                                    volts=best["volts"], rss=best.get("rss", best["volts"]), err=0.0, placeholder=bool(best["e"]["placeholder"] or zl["placeholder"]),
                                    unbanded=False, said=words(best["e"], "V"), where=None, read=None))
            talkers.sort(key=lambda t: -t["volts"])
            noband = [t["talker"] for t in talkers if t["err"] is None]
            row = dict(listener=v, net=lnet, band=list(lim["band"]) if lim["band"] else None, limit=lim["volts"], level=lim["level"], limit_said=lim["said"],
                       limit_placeholder=bool(lim["placeholder"]), freqs_in_band=[F[k] for k in fin], talkers=talkers, not_judged=not_judged, flags=[],
                       listener_read=i is None, not_summed=not_summed, no_band=noband)
            row["stated_in_band"] = len({t["talker"] for t in talkers if t["through"] == "copper"} | {q["talker"] for q in not_summed})
            row["summed"] = row["stated_in_band"] - len({q["talker"] for q in not_summed})      # the stated currents inside the band that are in the sum whole
            if noband:
                row["flags"].append("read")
            if lim["placeholder"] or any(t["placeholder"] for t in talkers):
                row["flags"].append("placeholder")
            if not lim["band"] or any(t["unbanded"] for t in talkers):
                row["flags"].append("unbanded")
            if any(t["part"] == "source" for t in talkers) and any(s.get("assumed") for s in getattr(sv, "src", None) or []):
                row["flags"].append("assumed-default")
            if band.get("coarse"):
                row["flags"].append("coarse")
            if not fin:
                row.update(verdict=None, why="no solved frequency lies inside this band")
            elif not talkers and not not_summed:
                row.update(verdict=None, why="no stated talker has anything inside this band: nothing to judge against the limit")
            elif not talkers:
                row.update(verdict=None, why=f"none of the {len(not_summed)} stated currents inside this band is summed ({', '.join(q['talker'] for q in not_summed)}: each is named below with its reason)")
            else:
                sw = sum(t["volts"] for t in talkers)
                rss = math.sqrt(sum(t["rss"] ** 2 for t in talkers))
                er = sum(t["err"] for t in talkers if t["err"] is not None)
                row.update(worst=talkers[0], sum_worst=sw, sum_rss=rss, can_be_off_by=er, margin_db=20 * math.log10(lim["volts"] / max(sw, 1e-30)))
                if not not_summed and not noband:
                    row.update(verdict="pass" if sw + er <= lim["volts"] else ("over" if sw - er > lim["volts"] else "too close to call"), flags=row["flags"] + ["judged"])
                else:                                            # the verdict is the sum against its whole band: with a band absent or a talker missing there is none
                    why = []
                    if not_summed:
                        why.append(f"not every stated current inside this band is summed whole ({', '.join(q['talker'] for q in not_summed)}: each is named below with its reason), so the sum is a lower bound")
                    if noband:
                        why.append(f"the raster's band cannot be formed for {', '.join(noband)}: " + (f"{v} was read, not driven" if i is None else "read, not driven") +
                                   ", and the band needs both paths' own impedance" + ("" if i is None else f" (--only {v},{','.join(noband)} drives them)"))
                    row.update(verdict=None, why="; ".join(why), can_be_off_by=None)
            rows.append(row)
    return rows


def listener_lines(rows: list) -> list:
    """The listener table for the terminal."""
    from .coupling import eng
    out = []
    for r in rows:
        ph = " (placeholder)" if r["limit_placeholder"] else ""
        bd = f"{eng(r['band'][0], 'Hz')} to {eng(r['band'][1], 'Hz')}" if r["band"] else "every frequency (unbanded)"
        head = f"  {r['listener']:9} {bd}: "
        if r["verdict"] is None and "sum_worst" not in r:
            out.append(head + f"not judged against {eng(r['limit'], 'V')}{ph}: {r['why']}")
        else:
            db = lambda x: f" ({20 * math.log10(max(x, 1e-30) / r['level']):.0f} dB re {r['level']:g} V)" if r["level"] else ""
            word = {"pass": f"pass, {r['margin_db']:.0f} dB under", "over": f"OVER by {-r['margin_db']:.0f} dB", None: f"NOT JUDGED: {r.get('why')}",
                    "too close to call": f"TOO CLOSE TO CALL on this raster (the sum can be off by {eng(r['can_be_off_by'] or 0.0, 'V')})"}[r["verdict"]]
            who = "all talkers" if not r.get("not_summed") else f"{r['summed']} of the {r['stated_in_band']} stated currents inside the band whole"
            out.append(head + f"{who}, worst case {eng(r['sum_worst'], 'V')}{db(r['sum_worst'])}, RSS {eng(r['sum_rss'], 'V')}; limit {eng(r['limit'], 'V')}{ph}: {word}")
            for t in r["talkers"][:4]:
                what = (f"{eng(t['amps'], 'A')} x {eng(t['ohm'], 'ohm')} ({'the supply source' if t['part'] == 'source' else t['part']})" if t["through"] == "copper"
                        else f"{eng(t['swing'], 'V')} through {t['pF']:g} pF into {eng(t['z_ohm'], 'ohm')} (capacitive)")
                out.append(f"               {t['talker']:9} at {eng(t['f'], 'Hz'):>8}: {what} = {eng(t['volts'], 'V')}"
                           + (" (placeholder)" if t["placeholder"] else "") + (" (unbanded)" if t["unbanded"] else "")
                           + (f" ({t['read']} read, not driven: no band, no source share, no shared copper)" if t.get("read") else ""))
            if len(r["talkers"]) > 4:
                out.append(f"               and {len(r['talkers']) - 4} more, {eng(sum(t['volts'] for t in r['talkers'][4:]), 'V')} together")
            for q in r.get("not_summed", []):
                out.append(f"               {q['talker']:9} not summed: {q['why']}")
        for q in r["not_judged"]:
            out.append(f"               {q['talker']:9} " + (f"{q['pF']:g} pF, " if "pF" in q else "") + f"not judged: {q['why']}")
    return out


# ---------------------------------------------------------------- two runs side by side

def _load(path) -> tuple:
    import json
    p = Path(path)
    R = json.loads(p.read_text(encoding="utf-8"))
    if R.get("tool") != "pcb coupling":
        raise SystemExit(f"pcb coupling: {p} is not a run's data file (coupling-BOARD.json)")
    m = p.with_name(p.name[: -len(".json")] + ".matrix.json")
    M = json.loads(m.read_text(encoding="utf-8")) if m.exists() else None
    return R, M


def compare(pa, pb, top: int = 8) -> dict:
    """Two runs' data files side by side, B against A. Paths are matched by id and the ones on one side
    only are named. In order of what matters: the stated listeners (each band's worst-case sum, RSS and
    verdict), what talks into each listener (the pairs with a listener in them, at the solved
    frequencies inside that listener's stated bands when it has any), the ground between connectors,
    then the other pairs that changed most. A ratio is B over A; under 1 is quieter in B."""
    import numpy as np
    (A, MA), (B, MB) = _load(pa), _load(pb)
    ia, ib = [p["id"] for p in A["paths"]], [p["id"] for p in B["paths"]]
    both = [x for x in ia if x in set(ib)]
    out = dict(a=dict(file=str(pa), board=A["board"], raster_mm=A["settings"].get("raster_mm")), b=dict(file=str(pb), board=B["board"], raster_mm=B["settings"].get("raster_mm")),
               ratio="B over A; in dB, 20 log10; under 1 (negative dB) is quieter in B", paths_in_both=len(both),
               only_in_a=[x for x in ia if x not in set(ib)], only_in_b=[x for x in ib if x not in set(ia)], listeners=[], into_listeners=[], ground=[], pairs=[], notes=[])
    db = lambda r: round(20 * math.log10(r), 1) if r and r > 0 and math.isfinite(r) else None
    la = {(r["listener"], tuple(r["band_hz"] or ())): r for r in (A.get("listeners") or {}).get("stated", [])}
    lb = {(r["listener"], tuple(r["band_hz"] or ())): r for r in (B.get("listeners") or {}).get("stated", [])}
    for key in list(la) + [k for k in lb if k not in la]:
        ra, rb = la.get(key), lb.get(key)
        row = dict(listener=key[0], band=list(key[1]) or None)
        for side, r in (("a", ra), ("b", rb)):
            row[side] = None if r is None else dict(verdict=r.get("verdict"), sum_worst_V=r.get("sum_worst_V"), sum_rss_V=r.get("sum_rss_V"), limit_V=r.get("limit_V"),
                                                    worst_talker=(r.get("talkers") or [{}])[0].get("talker"))
        if ra and rb and ra.get("sum_worst_V") and rb.get("sum_worst_V"):
            row["ratio"] = float(f"{rb['sum_worst_V'] / ra['sum_worst_V']:.3g}"); row["dB"] = db(row["ratio"])
            row["change"] = "the same" if abs(row["dB"]) < 1 else ("quieter in B" if row["dB"] < 0 else "louder in B")
        out["listeners"].append(row)
    if MA and MB:
        fa, fb = MA["freqs_hz"], MB["freqs_hz"]
        fs = [f for f in fa if any(abs(f / g - 1) < 1e-6 for g in fb)]
        if len(fs) < len(fa) or len(fs) < len(fb):
            out["notes"].append("the two runs were solved at different frequencies: only those in both are compared (" + ", ".join(f"{f:g} Hz" for f in fs) + ")")
        za = np.array(MA["re"]) + 1j * np.array(MA["im"]); zb = np.array(MB["re"]) + 1j * np.array(MB["im"])
        ka, kb = [MA["ids"].index(x) for x in both], [MB["ids"].index(x) for x in both]
        tree = {p["id"]: p["circuit"] for p in A["paths"]}
        want = [r["listener"] for r in (A.get("listeners") or {}).get("stated", [])] or [r["listener"] for r in (A.get("listeners") or {}).get("analog", [])]
        want = list(dict.fromkeys(x for x in want if x in both))
        rows = []
        for f in fs:
            qa = za[min(range(len(fa)), key=lambda k: abs(fa[k] - f))][np.ix_(ka, ka)]; qb = zb[min(range(len(fb)), key=lambda k: abs(fb[k] - f))][np.ix_(kb, kb)]
            qa, qb = np.abs(qa + qa.T) / 2, np.abs(qb + qb.T) / 2
            for i in range(len(both)):
                for j in range(i + 1, len(both)):
                    if tree[both[i]] == tree[both[j]] and not (both[i] in want or both[j] in want):
                        continue
                    a_, b_ = float(qa[i, j]), float(qb[i, j])
                    lis = both[i] in want or both[j] in want
                    x, y = (both[j], both[i]) if both[j] in want and both[i] not in want else (both[i], both[j])
                    rows.append(dict(listener=lis, a=x, b=y, hz=f, ohm_a=float(f"{a_:.3g}"), ohm_b=float(f"{b_:.3g}"), ratio=float(f"{b_ / a_:.3g}") if a_ > 0 else None,
                                     dB=db(b_ / a_) if a_ > 0 else None, big=max(a_, b_)))
        key = lambda r: -r["big"] * abs(math.log(r["ratio"])) if r["ratio"] else 0.0       # what changed, weighed by how much there is of it
        strip = lambda r: {k: v for k, v in r.items() if k not in ("big", "listener")}
        bands = {}
        for r in (A.get("listeners") or {}).get("stated", []):
            bands.setdefault(r["listener"], []).append(r["band_hz"])
        def inside(wv, f):                                    # a banded listener hears only inside its bands
            bs = bands.get(wv)
            return not bs or any(b is None or b[0] * (1 - 1e-9) <= f <= b[1] * (1 + 1e-9) for b in bs)
        for wv in want:
            mine = [r for r in rows if r["listener"] and r["a"] == wv and inside(wv, r["hz"])]
            worse = sorted((r for r in mine if r["ratio"] and r["ratio"] > 1.12), key=key)[:2]
            better = sorted((r for r in mine if r["ratio"] and r["ratio"] < 0.89), key=key)[:2]
            strongest = sorted(mine, key=lambda r: -r["big"])[:2]
            out["into_listeners"].append(dict(listener=wv, strongest=[strip(r) for r in strongest], louder_in_b=[strip(r) for r in worse], quieter_in_b=[strip(r) for r in better]))
        rest = [r for r in rows if not r["listener"] and r["ratio"]]
        out["into_listeners_note"] = "a listener with stated bands is compared at the solved frequencies inside them; the others at every frequency"
        out["pairs"] = dict(louder_in_b=[strip(r) for r in sorted((r for r in rest if r["ratio"] > 1.12), key=key)[:top]],
                            quieter_in_b=[strip(r) for r in sorted((r for r in rest if r["ratio"] < 0.89), key=key)[:top]])
    else:
        out["notes"].append("a run's matrix file (….matrix.json) is not beside its data file: only the listeners are compared")
    ga = {(r["a"], r["b"]): r for r in (A.get("ground_between_connectors") or {}).get("rows", [])}
    gb = {(r["a"], r["b"]): r for r in (B.get("ground_between_connectors") or {}).get("rows", [])}
    for k in ga:
        if k in gb:
            for fk, ra in ga[k]["per_amp"].items():
                rb = gb[k]["per_amp"].get(fk)
                if rb and ra["ohm"] > 0:
                    out["ground"].append(dict(a=k[0], b=k[1], at=fk, ohm_a=ra["ohm"], from_a=ra["path"], ohm_b=rb["ohm"], from_b=rb["path"], ratio=float(f"{rb['ohm'] / ra['ohm']:.3g}"), dB=db(rb["ohm"] / ra["ohm"])))
    return out


def compare_lines(c: dict) -> list:
    from .coupling import eng
    out = [f"pcb coupling, two runs side by side: A {c['a']['board']} ({c['a']['file']})", f"                                     B {c['b']['board']} ({c['b']['file']})",
           f"  {c['paths_in_both']} paths in both; a ratio is B over A (under 1, negative dB: quieter in B)"]
    if c["a"].get("raster_mm") != c["b"].get("raster_mm"):
        out.append(f"  the rasters differ ({c['a'].get('raster_mm')} and {c['b'].get('raster_mm')} mm): part of any difference is the raster's")
    for side in ("a", "b"):
        if c[f"only_in_{side}"]:
            out.append(f"  only in {side.upper()}: {' '.join(c[f'only_in_{side}'])}")
    for n in c["notes"]:
        out.append(f"  note: {n}")
    if c["listeners"]:
        out.append("  the stated listeners (all talkers, worst case; RSS; verdict):")
        out.append(f"    {'listener':10} {'band':18} {'A':>32} {'B':>32} {'B/A':>8}")
        for r in c["listeners"]:
            bd = f"{eng(r['band'][0], 'Hz')}-{eng(r['band'][1], 'Hz')}" if r["band"] else "unbanded"
            cell = lambda x: "-" if not x else ("not judged" if x["verdict"] is None else f"{eng(x['sum_worst_V'], 'V')} / {eng(x['sum_rss_V'], 'V')} {x['verdict']}")
            out.append(f"    {r['listener']:10} {bd:18} {cell(r['a']):>32} {cell(r['b']):>32} " + (f"{r['dB']:+6.1f} dB  {r['change']}" if "dB" in r else ""))
    line = lambda r: f"      {r['a']:9} ~ {r['b']:9} {eng(r['hz'], 'Hz'):>8}: {eng(r['ohm_a'], 'ohm'):>10} -> {eng(r['ohm_b'], 'ohm'):>10}  {r['dB']:+6.1f} dB"
    if c["into_listeners"]:
        out.append("  into each listener (ohms: volts on it per amp in the other):")
        for l in c["into_listeners"]:
            out.append(f"    {l['listener']}")
            for name, k in (("strongest", "strongest"), ("louder in B", "louder_in_b"), ("quieter in B", "quieter_in_b")):
                for r in l[k]:
                    out.append(f"      {name:12}" + line(r)[5:])
    if c["ground"]:
        out.append("  ground between connectors (the strongest path's ohms):")
        for r in c["ground"]:
            out.append(f"    {r['a']:6} ~ {r['b']:6} {r['at']:>8}: {eng(r['ohm_a'], 'ohm'):>10} ({r['from_a']}) -> {eng(r['ohm_b'], 'ohm'):>10} ({r['from_b']})  {r['dB']:+6.1f} dB")
    if c["pairs"]:
        for name, k in (("the other pairs that got louder in B", "louder_in_b"), ("the other pairs that got quieter in B", "quieter_in_b")):
            out.append(f"  {name}:")
            out += [line(r) for r in c["pairs"][k][:8]] or ["      none"]
    return out
