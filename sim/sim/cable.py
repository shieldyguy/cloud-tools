# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sim cable FILE [--spice] [--json] [--proof] — the wires between two boards as resistance, inductance and capacitance, and a SPICE block of them

    sim cable H.cable             the table: each wire's ohms and nH, neighbouring pairs' nH and pF, what
                                  the wires of one net amount to together, where each figure stops holding
    sim cable H.cable --pairs     every pair of wires in the table
    sim cable H.cable --spice     also H.cable.lib beside the file: two .subckt blocks, NAME_close and
                                  NAME_wide, one pin per wire end, for a deck to .include
    sim cable H.cable --json      the same numbers as one JSON object
    sim cable --proof             the formulas against closed forms, each error as a number

The file, one statement a line, `#` comments:

    harness dock-dsp                 the name: the blocks are dock-dsp_close and dock-dsp_wide
    length 100mm                     every wire's length (mm, cm, m, in)
    wire 28awg od 0.9mm er 3.5       the conductor (28awg, 0.08mm2 or dia 0.32mm), the insulation's
                                     outer diameter, its permittivity (left out: 3.5, PVC, said as assumed)
    contact 20m                      ohms of one mated contact; a wire has one at each end
    spacing 0.9mm 4mm                neighbouring wires' centres inside a cable: closest, widest
    apart 3mm 40mm                   nearest wires of two neighbouring cables: closest, widest
    cable LINK +5V TX RX GND         a cable: its name, then one net a wire, in pin order
    cable AUDIO GND OUT_L OUT_R GND IN_R IN_L

What is solved. The wires are straight, parallel, the same length, side by side in one plane in
the order written. Loose wires have no fixed spacing, so everything is solved twice: `close`
(every spacing at its closest) and `wide` (every spacing at its widest), and each figure is
printed as that pair. A round bundle puts wires that are not neighbours closer than a plane does.

  R   copper at 20 C (1.724e-8 ohm m) over the conductor's area, plus two contacts. The DC
      figure: it holds up to the frequency where the skin depth equals the conductor's radius,
      printed, and rises as the root of frequency above it.
  L   partial inductance, each wire's own and every pair's mutual, from Neumann's integral for
      two parallel filaments of equal length; a wire's own takes the filament spacing as
      r x exp(-1/4), uniform current. A loop of two wires is L1 + L2 - 2M.
  C   Maxwell's capacitance matrix, the inverse of the potential coefficients of the same
      wires as lines of charge in free space, with nothing else near (the charge on the set
      sums to zero); the pair figure is the capacitor between two wires in the network of all
      of them. Printed bare and filled: bare is air everywhere;
      filled scales it by the insulation in the straight gap between the two (air and insulation
      in series), which reaches the full permittivity when the wires touch. The true figure lies
      between. There is no reference conductor: capacitance to a board or a chassis is not here.

The block. One lumped section per wire: contact, inductor (every pair coupled by K), the wire's
ohms, contact; each pair's filled capacitance half at each end. Pins are the wire ends in file
order, the `a` end then the `b` end: <cable><pin>a ... <cable><pin>b. One section holds while the
cable is under a twentieth of a wavelength, a frequency the table prints.

Not in the model: twist, a shield, a ferrite, the connector's own inductance and capacitance,
stranding, temperature, and anything the wires pass near.
"""
from __future__ import annotations

import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

MU0 = 4e-7 * math.pi
EPS0 = 8.8541878128e-12
RHO_CU = 1.724e-8          # ohm m, annealed copper at 20 C
C0 = 299792458.0
ER_ASSUMED = 3.5           # PVC


class CableError(Exception):
    pass


# ---------------------------------------------------------------- the file

def _length(tok: str, what: str) -> float:
    m = re.fullmatch(r"([0-9.]+)(mm|cm|m|in)", tok)
    if not m:
        raise CableError(f"{what}: `{tok}` is not a length (100mm, 10cm, 0.1m, 4in)")
    return float(m.group(1)) * {"mm": 1e-3, "cm": 1e-2, "m": 1.0, "in": 0.0254}[m.group(2)]


def _ohms(tok: str) -> float:
    m = re.fullmatch(r"([0-9.]+)(u|m|)(ohm)?", tok)
    if not m:
        raise CableError(f"contact: `{tok}` is not a resistance (20m, 0.02)")
    return float(m.group(1)) * {"u": 1e-6, "m": 1e-3, "": 1.0}[m.group(2)]


def awg_diameter(n: int) -> float:
    """A solid AWG conductor's diameter in metres."""
    return 0.127e-3 * 92 ** ((36 - n) / 39)


@dataclass
class Harness:
    name: str = "harness"
    length: float = 0.0
    radius: float = 0.0            # conductor, m (the solid wire of the same area)
    od: float = 0.0                # insulation outer diameter, m
    er: float = ER_ASSUMED
    er_assumed: bool = True
    contact: float = 0.0
    spacing: tuple[float, float] = (0.0, 0.0)
    apart: tuple[float, float] = (0.0, 0.0)
    cables: list[tuple[str, list[str]]] = field(default_factory=list)
    wire_text: str = ""

    @property
    def wires(self) -> list[tuple[str, int, str]]:
        """(cable, pin, net) for every wire, in file order."""
        return [(c, i + 1, net) for c, nets in self.cables for i, net in enumerate(nets)]

    def positions(self, case: int) -> list[float]:
        """Each wire's centre along the plane, metres; case 0 close, 1 wide."""
        xs, x = [], 0.0
        for k, (_, nets) in enumerate(self.cables):
            if k:
                x += self.apart[case]
            for i in range(len(nets)):
                if i:
                    x += self.spacing[case]
                xs.append(x)
        return xs


def parse(text: str) -> Harness:
    h = Harness()
    seen = set()
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].split()
        if not line:
            continue
        key, args = line[0], line[1:]
        try:
            if key == "harness":
                h.name = args[0]
            elif key == "length":
                h.length = _length(args[0], "length")
            elif key == "wire":
                h.wire_text = " ".join(args)
                a = list(args)
                if a[0] == "dia":
                    h.radius = _length(a[1], "wire dia") / 2; a = a[2:]
                elif re.fullmatch(r"[0-9]+awg", a[0]):
                    h.radius = awg_diameter(int(a[0][:-3])) / 2; a = a[1:]
                elif re.fullmatch(r"[0-9.]+mm2", a[0]):
                    h.radius = math.sqrt(float(a[0][:-3]) * 1e-6 / math.pi); a = a[1:]
                else:
                    raise CableError(f"wire: `{a[0]}` is not a conductor (28awg, 0.08mm2, dia 0.32mm)")
                while a:
                    if a[0] == "od":
                        h.od = _length(a[1], "wire od")
                    elif a[0] == "er":
                        h.er, h.er_assumed = float(a[1]), False
                    else:
                        raise CableError(f"wire: `{a[0]}` is not od or er")
                    a = a[2:]
            elif key == "contact":
                h.contact = _ohms(args[0])
            elif key in ("spacing", "apart"):
                lo, hi = _length(args[0], key), _length(args[1] if len(args) > 1 else args[0], key)
                if hi < lo:
                    raise CableError(f"{key}: the widest ({args[1]}) is under the closest ({args[0]})")
                setattr(h, key, (lo, hi))
            elif key == "cable":
                if len(args) < 2:
                    raise CableError("cable: a name, then one net a wire")
                h.cables.append((args[0], args[1:]))
            else:
                raise CableError(f"`{key}` is not a statement (harness length wire contact spacing apart cable)")
        except IndexError:
            raise CableError(f"line {n}: `{raw.strip()}` is short of a value") from None
        except CableError as e:
            raise CableError(f"line {n}: {e}") from None
        seen.add(key)
    for need in ("length", "wire", "spacing", "cable"):
        if need not in seen:
            raise CableError(f"the file has no `{need}` line")
    if not h.od:
        raise CableError("wire: no `od`, the insulation's outer diameter")
    if h.od < 2 * h.radius:
        raise CableError(f"wire: od {h.od*1e3:g} mm is under the conductor's {2*h.radius*1e3:.3g} mm")
    if h.spacing[0] < h.od:
        raise CableError(f"spacing: {h.spacing[0]*1e3:g} mm is closer than two wires of od {h.od*1e3:g} mm can sit")
    if len(h.cables) > 1:
        if "apart" not in seen:
            raise CableError("two cables and no `apart` line")
        if h.apart[0] < h.od:
            raise CableError(f"apart: {h.apart[0]*1e3:g} mm is closer than two wires of od {h.od*1e3:g} mm can sit")
    return h


# ---------------------------------------------------------------- the physics

def neumann(l: float, d: float) -> float:
    """asinh(l/d) - sqrt(1 + (d/l)^2) + d/l: two parallel filaments of length l, d apart."""
    return math.asinh(l / d) - math.sqrt(1.0 + (d / l) ** 2) + d / l


def mutual(l: float, d: float) -> float:
    """Mutual partial inductance of two parallel filaments, henries."""
    return MU0 * l / (2 * math.pi) * neumann(l, d)


def self_l(l: float, r: float) -> float:
    """A round wire's own partial inductance at low frequency (uniform current), henries."""
    return mutual(l, r * math.exp(-0.25))


def invert(a: list[list[float]]) -> list[list[float]]:
    """Gauss-Jordan with partial pivoting; the matrices here are a dozen wide."""
    n = len(a)
    m = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        d = m[c][c]
        m[c] = [v / d for v in m[c]]
        for r in range(n):
            if r != c and m[r][c]:
                f = m[r][c]
                m[r] = [v - f * w for v, w in zip(m[r], m[c])]
    return [row[n:] for row in m]


def l_matrix(l: float, r: float, xs: list[float]) -> list[list[float]]:
    n = len(xs)
    return [[self_l(l, r) if i == j else mutual(l, abs(xs[i] - xs[j])) for j in range(n)] for i in range(n)]


def c_pairs(l: float, r: float, xs: list[float]) -> list[list[float]]:
    """The capacitor between each two wires in the network of all of them, farads, bare (air
    everywhere): from the inverse of the potential coefficients."""
    n = len(xs)
    k = 1.0 / (2 * math.pi * EPS0 * l)
    p = [[k * neumann(l, r if i == j else abs(xs[i] - xs[j])) for j in range(n)] for i in range(n)]
    c = invert(p)
    # nothing else is near, so the set's charge sums to zero: the far reference is a floating
    # node, taken out of the network (its Schur complement)
    rows = [sum(row) for row in c]
    tot = sum(rows)
    return [[0.0 if i == j else -(c[i][j] - rows[i] * rows[j] / tot) for j in range(n)] for i in range(n)]


def fill(d: float, r: float, od: float, er: float) -> float:
    """What the insulation in the straight gap between two wires multiplies the bare figure by:
    air and insulation in series along the gap."""
    gap = d - 2 * r
    f = min(1.0, (od - 2 * r) / gap) if gap > 0 else 1.0
    return 1.0 / ((1.0 - f) + f / er)


def solve(h: Harness) -> dict:
    l, r = h.length, h.radius
    area = math.pi * r * r
    r_wire = RHO_CU * l / area
    r_total = r_wire + 2 * h.contact
    wires = h.wires
    n = len(wires)
    cases = []
    for case in (0, 1):
        xs = h.positions(case)
        L = l_matrix(l, r, xs)
        cb = c_pairs(l, r, xs)
        cf = [[cb[i][j] * fill(abs(xs[i] - xs[j]), r, h.od, h.er) if i != j else 0.0 for j in range(n)] for i in range(n)]
        cases.append({"x_mm": [x * 1e3 for x in xs], "L": L, "C_bare": cb, "C_filled": cf})
    f_skin = RHO_CU / (math.pi * MU0 * r * r)            # skin depth = radius
    f_lump = C0 / math.sqrt(h.er) / (20 * l)             # a twentieth of a wavelength in the insulation
    f_turn = r_total / (2 * math.pi * self_l(l, r))      # a wire's own reactance equals its resistance
    # the wires of one net together: ohms in parallel
    nets: dict[str, list[int]] = {}
    for i, (_, _, net) in enumerate(wires):
        nets.setdefault(net, []).append(i)
    together = {net: {"wires": len(ix), "ohms": r_total / len(ix)} for net, ix in nets.items() if len(ix) > 1}
    return {
        "harness": h.name, "length_mm": l * 1e3, "wire": h.wire_text, "radius_mm": r * 1e3,
        "od_mm": h.od * 1e3, "er": h.er, "er_assumed": h.er_assumed, "contact_ohm": h.contact,
        "wires": [{"id": f"{c}{p}", "cable": c, "pin": p, "net": net} for c, p, net in wires],
        "r_wire_ohm": r_wire, "r_total_ohm": r_total, "l_self_h": self_l(l, r),
        "cases": {"close": cases[0], "wide": cases[1]},
        "together": together,
        "holds": {"r_dc_to_hz": f_skin, "one_section_to_hz": f_lump, "resistive_below_hz": f_turn},
    }


# ---------------------------------------------------------------- the block

def _node(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", s)


def spice(h: Harness, sol: dict) -> str:
    ids = [w["id"] for w in sol["wires"]]
    n = len(ids)
    out = [f"* {h.name}: {n} wires, {sol['length_mm']:g} mm, {h.wire_text}, contact {h.contact*1e3:g} mohm each end",
           "* written by `sim cable`; one lumped section a wire, good to "
           f"{_eng(sol['holds']['one_section_to_hz'])}Hz; R is the DC figure, good to {_eng(sol['holds']['r_dc_to_hz'])}Hz",
           "* pins: " + " ".join(f"{i}a" for i in ids) + "  " + " ".join(f"{i}b" for i in ids),
           "* nets: " + " ".join(w["net"] for w in sol["wires"])]
    for case in ("close", "wide"):
        c = sol["cases"][case]
        sub = _node(f"{h.name}_{case}")
        out += ["", f".subckt {sub} " + " ".join(_node(f"{i}a") for i in ids) + " " + " ".join(_node(f"{i}b") for i in ids)]
        for k, i in enumerate(ids):
            a, b, w = _node(f"{i}a"), _node(f"{i}b"), _node(i)
            out += [f"Rca_{w} {a} {w}_1 {h.contact:.6g}",
                    f"L_{w} {w}_1 {w}_2 {c['L'][k][k]:.6g}",
                    f"Rw_{w} {w}_2 {w}_3 {sol['r_wire_ohm']:.6g}",
                    f"Rcb_{w} {w}_3 {b} {h.contact:.6g}"]
        for i in range(n):
            for j in range(i + 1, n):
                wi, wj = _node(ids[i]), _node(ids[j])
                kk = c["L"][i][j] / math.sqrt(c["L"][i][i] * c["L"][j][j])
                out.append(f"K_{wi}_{wj} L_{wi} L_{wj} {kk:.6g}")
                half = c["C_filled"][i][j] / 2
                out += [f"Ca_{wi}_{wj} {wi}_1 {wj}_1 {half:.6g}", f"Cb_{wi}_{wj} {wi}_3 {wj}_3 {half:.6g}"]
        out.append(f".ends {sub}")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the table

def _eng(v: float) -> str:
    for lim, mult, suf in ((1e9, 1e-9, "G"), (1e6, 1e-6, "M"), (1e3, 1e-3, "k"), (1, 1, ""), (1e-3, 1e3, "m"),
                           (1e-6, 1e6, "u"), (1e-9, 1e9, "n"), (1e-12, 1e12, "p")):
        if abs(v) >= lim:
            return f"{v * mult:.3g} {suf}"
    return f"{v:.3g} "


def _pair(a: float, b: float, mult: float, unit: str) -> str:
    return f"{a * mult:.3g} to {b * mult:.3g} {unit}" if abs(a - b) > 1e-3 * max(abs(a), abs(b)) else f"{a * mult:.3g} {unit}"


def report(h: Harness, sol: dict, every: bool = False) -> str:
    w = sol["wires"]
    n = len(w)
    cl, wd = sol["cases"]["close"], sol["cases"]["wide"]
    out = [f"sim cable {h.name}: {n} wires in {len(h.cables)} cable{'s' if len(h.cables) != 1 else ''}, "
           f"{sol['length_mm']:g} mm, {h.wire_text}" + (f" (er {h.er:g} assumed: PVC)" if h.er_assumed else ""),
           f"  each wire: {sol['r_wire_ohm']*1e3:.3g} mohm of copper + 2 x {h.contact*1e3:g} mohm of contact = "
           f"{sol['r_total_ohm']*1e3:.3g} mohm; its own inductance {sol['l_self_h']*1e9:.3g} nH",
           f"  figures are close to wide: spacing {h.spacing[0]*1e3:g} to {h.spacing[1]*1e3:g} mm"
           + (f", cables {h.apart[0]*1e3:g} to {h.apart[1]*1e3:g} mm apart" if len(h.cables) > 1 else "")]
    if sol["together"]:
        out.append("  the wires of one net together:")
        for net, t in sol["together"].items():
            out.append(f"    {net:<10} {t['wires']} wires, {t['ohms']*1e3:.3g} mohm")
    out.append(("  every pair" if every else "  neighbours, and the nearest wires of two cables")
               + ": mutual inductance, the loop the two make, capacitance bare to filled")
    for i in range(n):
        for j in range(i + 1, n):
            if not every and j != i + 1:
                continue
            loop = [c["L"][i][i] + c["L"][j][j] - 2 * c["L"][i][j] for c in (cl, wd)]
            out.append(f"    {w[i]['id']:<8} {w[i]['net']:<8} ~ {w[j]['id']:<8} {w[j]['net']:<8}  "
                       f"M {_pair(cl['L'][i][j], wd['L'][i][j], 1e9, 'nH'):<18}  "
                       f"loop {_pair(loop[0], loop[1], 1e9, 'nH'):<18}  "
                       f"C {_pair(min(wd['C_bare'][i][j], cl['C_bare'][i][j]), max(cl['C_filled'][i][j], wd['C_filled'][i][j]), 1e12, 'pF')}")
    hd = sol["holds"]
    out += [f"  a wire is resistive below {_eng(hd['resistive_below_hz'])}Hz and inductive above",
            f"  R is the DC figure up to {_eng(hd['r_dc_to_hz'])}Hz (skin depth = the conductor's radius)",
            f"  one lumped section holds to {_eng(hd['one_section_to_hz'])}Hz (a twentieth of a wavelength)"]
    return "\n".join(out)


# ---------------------------------------------------------------- the proofs

def proofs() -> list[dict]:
    """Each formula against a closed form it must meet, the error as a fraction."""
    out = []
    # 28 AWG is 212.9 ohm/km at 20 C (the wire tables)
    r = awg_diameter(28) / 2
    got = RHO_CU / (math.pi * r * r)
    out.append({"what": "28 AWG copper, ohm/m, against the wire table's 0.2129", "got": got, "want": 0.2129})
    # a long two-wire line's loop inductance: (mu0 l / pi)(ln(d/r) + 1/4)
    l, r, d = 10.0, 0.16e-3, 1.5e-3
    got = 2 * self_l(l, r) - 2 * mutual(l, d)
    out.append({"what": "loop inductance of a long pair (10 m, d/r 9.4), H, against (mu0 l/pi)(ln(d/r) + 1/4)",
                "got": got, "want": MU0 * l / math.pi * (math.log(d / r) + 0.25)})
    # the same pair's capacitance: pi eps l / acosh(d/2r); the line-charge model is thin-wire
    for d in (1.5e-3, 0.9e-3):
        got = c_pairs(l, r, [0.0, d])[0][1]
        out.append({"what": f"capacitance of a long bare pair (d/r {d/r:.3g}), F, against pi eps l / acosh(d/2r)",
                    "got": got, "want": math.pi * EPS0 * l / math.acosh(d / (2 * r))})
    # a short straight wire's own inductance: Rosa's (mu0 l/2pi)(ln(2l/r) - 3/4)
    l = 0.1
    out.append({"what": "a 100 mm wire's own inductance, H, against Rosa's (mu0 l/2pi)(ln(2l/r) - 3/4)",
                "got": self_l(l, r), "want": MU0 * l / (2 * math.pi) * (math.log(2 * l / r) - 0.75)})
    for p in out:
        p["error"] = p["got"] / p["want"] - 1.0
    return out


# ---------------------------------------------------------------- the command

def main(argv: list[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="sim cable", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", help="the harness file")
    ap.add_argument("--spice", action="store_true", help="write FILE.lib beside the file: the two blocks")
    ap.add_argument("--json", action="store_true", help="the numbers as one JSON object")
    ap.add_argument("--pairs", action="store_true", help="every pair of wires in the table, not only neighbours")
    ap.add_argument("--proof", action="store_true", help="the formulas against closed forms")
    a = ap.parse_args(argv)
    if a.proof:
        ps = proofs()
        if a.json:
            print(json.dumps(ps, indent=1))
        else:
            for p in ps:
                print(f"  {p['error']*100:+7.2f} %  {p['what']}: {p['got']:.5g} against {p['want']:.5g}")
        return 0
    if not a.file:
        ap.error("a harness file, or --proof")
    path = Path(a.file)
    try:
        h = parse(path.read_text())
    except OSError as e:
        print(f"sim cable: {e}", file=sys.stderr)
        return 1
    except CableError as e:
        print(f"sim cable: {path.name}: {e}", file=sys.stderr)
        return 1
    sol = solve(h)
    lib = None
    if a.spice:
        lib = path.with_name(path.name + ".lib")
        lib.write_text(spice(h, sol))
        sol["spice"] = str(lib)
    if a.json:
        print(json.dumps(sol, indent=1))
    else:
        print(report(h, sol, a.pairs))
        if lib:
            print(f"  the blocks: {lib} ({_node(h.name + '_close')}, {_node(h.name + '_wide')})")
            print(f"next: `.include {lib.name}` in a deck, then X1 <the a ends> <the b ends> {_node(h.name + '_close')}")
        else:
            print("next: `sim cable FILE --spice` writes the two blocks for a deck")
    return 0
