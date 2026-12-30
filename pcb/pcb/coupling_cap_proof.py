# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""python -m pcb.coupling_cap --proof: the capacitance solver against closed forms, each error a number.

Each case is a small board in memory, solved by coupling_cap.capacitance() as a real board is:

  plate        a 10 mm square patch on top inside a guard, 0.4 mm gap, over a plate on the bottom,
               1.6 mm of er 4.5: the patch-to-plate capacitance against e (a + B g)^2 / h. The guard
               makes the field under the patch uniform, so there is no fringe to correct, only the
               gap: B = 1 - (4h / pi g) ln cosh(pi g / 4h) of the gap's width counts as patch (the
               guard-gap correction for thin electrodes, ASTM D150's; derived for one dielectric,
               here air is above the gap)
  plate, 4     the same on JLC's 4-layer stack, the plate on In1.Cu 0.2104 mm under the patch
  strips       two coplanar strips 1 mm wide, 0.6 mm apart, on the slab and nothing else: the
               capacitance between them per length (the two floating, so capacitance to infinity
               drops out; 40 mm less 20 mm, so the ends drop out) against conformal mapping:
               e0 K(k')/K(k) + e0 (er - 1)/2 K(k1')/K(k1), k = s/(s + 2w), k1 = tanh(pi s / 4h) /
               tanh(pi (s + 2w) / 4h). On a 20 mm slab the form is exact to 1e-3 (it is the
               half-space's, er_eff = (er + 1)/2). On 1.6 mm it is the partial-capacitance
               approximation (magnetic walls on the dielectric's faces; the map w = cosh(pi z / h)),
               exact at h = 0 and infinity and a few percent off between: that row measures the
               formula as much as the solver
  microstrip   a 3 mm trace 1.6 mm over a 24 mm wide plane, er 4.5: capacitance per length (40 mm
               less 20 mm) against Hammerstad and Jensen 1980, sqrt(er_eff) / (c Z0); their stated
               accuracy 0.2 % on er_eff, 0.01 % on Z0, for a plane of infinite width
  microstrip L the same in air, as inductance 1 / (c^2 C): against pcb current's microstrip_L, the
               closed form its own proof uses
  one cell     a trace one cell wide over the plane, against the same closed form: what a track as
               narrow as the raster is worth
  strips, one  the strips on the 20 mm slab one cell apart: what a gap as narrow as the raster is
  cell         worth
  symmetry     C[i][j] against C[j][i] on a small board of five nets, the pair that differs most
  to infinity  the same board: the smallest column sum against that net's whole capacitance; the
               physics has it at or above zero. Its error column is the number itself"""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import current as C
from . import coupling_cap as NC

ER = 4.5


def _board(h: float = 1.6, four: bool = False) -> C.Board:
    if four:
        return C.Board(thick=dict(C.JLC4_T), board_t=C.JLC4["F.Cu"], z=dict(C.JLC4))
    return C.Board(thick={"F.Cu": C.T_GUESS, "B.Cu": C.T_GUESS}, board_t=h)


def _rect(layer: str, x0: float, y0: float, x1: float, y1: float, net: str) -> tuple:
    return (layer, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], net)


def _mutual(sv, a: str, b: str) -> float:
    i, j = sv.nets.index(a), sv.nets.index(b)
    return -(sv.C[i, j] + sv.C[j, i]) / 2


def plate(d: float = 0.1, four: bool = False) -> dict:
    a, g, m = 10.0, 0.4, 6.0
    b = _board(four=four)
    pl = "In1.Cu" if four else "B.Cu"
    h = C.zs(b)["F.Cu"] - C.zs(b)[pl]
    S, i = a / 2 + g + m, a / 2 + g
    b.polys = [_rect("F.Cu", -a / 2, -a / 2, a / 2, a / 2, "A"), _rect("F.Cu", -S, -S, S, -i, "G"), _rect("F.Cu", -S, i, S, S, "G"),
               _rect("F.Cu", -S, -i, -i, i, "G"), _rect("F.Cu", i, -i, S, i, "G"), _rect(pl, -S, -S, S, S, "B")]
    sv = NC.capacitance(b, d, er=ER, box=(-S - 1, -S - 1, S + 1, S + 1))
    B = 1 - 4 * h / (math.pi * g) * math.log(math.cosh(math.pi * g / (4 * h)))
    want = ER * NC.E0 * (a + B * g) ** 2 / h
    return dict(case="plate, 4 layers" if four else "plate", what=f"guarded 10 mm patch over a plate {h:g} mm under it, er {ER:g}: e (a + {B:.3f} g)^2 / h",
                unit="pF", got=_mutual(sv, "A", "B") * 1e12, want=want * 1e12, bound=0.015, iters=max(sv.iters))


def _strips(d: float, h: float, length: float, w: float, s: float):
    b = _board(h)
    b.polys = [_rect("F.Cu", 0, s / 2, length, s / 2 + w, "P"), _rect("F.Cu", 0, -s / 2 - w, length, -s / 2, "N")]
    sv = NC.capacitance(b, d, er=ER, box=(-2, -s / 2 - w - 2, length + 2, s / 2 + w + 2))
    return _two(sv), max(sv.iters)


def _two(sv) -> float:
    """The capacitance between two conductors alone in space, both floating: what a line's two
    conductors have per length, capacitance to infinity dropped out."""
    c = sv.C
    return (c[0, 0] * c[1, 1] - c[0, 1] * c[1, 0]) / (c[0, 0] + c[1, 1] + c[0, 1] + c[1, 0])


def strips_form(w: float, s: float, h: float, er: float) -> float:
    """Two coplanar strips w wide, s apart, on a slab h thick: F/mm between them (the docstring's form)."""
    from scipy.special import ellipk
    k = s / (s + 2 * w)
    k1 = math.tanh(math.pi * s / (4 * h)) / math.tanh(math.pi * (s + 2 * w) / (4 * h))
    return NC.E0 * (ellipk(1 - k * k) / ellipk(k * k) + (er - 1) / 2 * ellipk(1 - k1 * k1) / ellipk(k1 * k1))


def strips(d: float = 0.1, h: float = 1.6, s: float = 0.6) -> dict:
    w = 1.0
    (c1, _), (c2, it) = _strips(d, h, 20.0, w, s), _strips(d, h, 40.0, w, s)
    thick = h > 10
    return dict(case=("strips, thick slab" if s > d else "strips, one cell") if thick else "strips, 1.6 mm", unit="pF/mm",
                got=(c2 - c1) / 20.0 * 1e12, want=strips_form(w, s, h, ER) * 1e12,
                what=f"two coplanar strips 1 mm wide {s:g} mm apart on {h:g} mm of er {ER:g}, per length: conformal mapping"
                     + (" (exact here)" if thick else " (partial capacitance: approximate)"),
                bound=(0.03 if s > d else 0.1) if thick else 0.06, iters=it)


def hj(u: float, er: float) -> tuple:
    """Hammerstad and Jensen 1980, a microstrip of zero thickness, u = w / h: (Z0 ohm, er_eff)."""
    f = 6 + (2 * math.pi - 6) * math.exp(-(30.666 / u) ** 0.7528)
    z1 = 376.730313668 / (2 * math.pi) * math.log(f / u + math.sqrt(1 + (2 / u) ** 2))
    a = 1 + math.log((u ** 4 + (u / 52) ** 2) / (u ** 4 + 0.432)) / 49 + math.log(1 + (u / 18.1) ** 3) / 18.7
    bb = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    ee = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * bb)
    return z1 / math.sqrt(ee), ee


def _micro(d: float, length: float, w: float, er: float, h: float = 1.6, half: float = 12.0, margin: float = 8.0):
    b = _board(h)
    b.polys = [_rect("F.Cu", 0, -w / 2, length, w / 2, "T"), _rect("B.Cu", -margin, -half, length + margin, half, "P")]
    sv = NC.capacitance(b, d, er=er, box=(-margin - 1, -half - 1 + (d / 2 if round(w / d) % 2 else 0), length + margin + 1, half + 1 + (d / 2 if round(w / d) % 2 else 0)))
    return _two(sv), max(sv.iters)


def _per_length(d: float, w: float, er: float) -> tuple:
    (c1, _), (c2, it) = _micro(d, 20.0, w, er), _micro(d, 40.0, w, er)
    return (c2 - c1) / 20.0, it


def microstrip(d: float = 0.1) -> list:
    w, h = 3.0, 1.6
    z0, ee = hj(w / h, ER)
    c, it = _per_length(d, w, ER)
    ca, ita = _per_length(d, w, 1.0)
    return [dict(case="microstrip", what=f"3 mm trace 1.6 mm over a plane, er {ER:g}, per length: Hammerstad-Jensen (Z0 {z0:.1f} ohm, er_eff {ee:.2f})",
                 unit="pF/mm", got=c * 1e12, want=math.sqrt(ee) / (NC.C0 * z0) * 1e12, bound=0.015, iters=it),
            dict(case="microstrip L", what="the same in air, 1 / (c^2 C): pcb current's microstrip_L", unit="nH/mm",
                 got=1 / (NC.C0 ** 2 * ca) * 1e9, want=C.microstrip_L(w, h, 0.0), bound=0.015, iters=ita)]


def one_cell(d: float = 0.1) -> dict:
    z0, ee = hj(d / 1.6, ER)
    c, it = _per_length(d, d, ER)
    return dict(case="one cell", what=f"a trace one cell ({d:g} mm) wide 1.6 mm over a plane, er {ER:g}, per length: Hammerstad-Jensen",
                unit="pF/mm", got=c * 1e12, want=math.sqrt(ee) / (NC.C0 * z0) * 1e12, bound=0.1, iters=it)


def little() -> C.Board:
    """Five nets on two layers: a ground pour on the bottom with a window, track A on top over the pour,
    track B on the bottom in the window under A's far half, tracks S and T side by side on top, a pad
    of each on the pour's side."""
    b = _board()
    b.polys = [_rect("B.Cu", 0, 0, 30, 9, "GND"), _rect("B.Cu", 0, 11, 14, 20, "GND"), _rect("B.Cu", 0, 9, 14, 11, "GND")]
    b.segs = [(2, 10, 28, 10, 0.4, "F.Cu", "A"), (16, 10, 28, 10, 0.4, "B.Cu", "B"), (16, 10, 16, 18, 0.4, "B.Cu", "B"),
              (2, 3, 28, 3, 0.4, "F.Cu", "S"), (2, 3.8, 28, 3.8, 0.4, "F.Cu", "T")]
    b.pads = [C.Pad("J1", "1", 2, 10, 0, "rect", 1.0, 1.0, ["F.Cu"], "A", False), C.Pad("J1", "2", 2, 14, 0, "rect", 1.0, 1.0, ["F.Cu"], "GND", False)]
    return b


def matrix(d: float = 0.1) -> list:
    import numpy as np
    sv = NC.capacitance(little(), d, er=ER)
    dg = np.sqrt(np.outer(np.diag(sv.C), np.diag(sv.C)))
    i, j = np.unravel_index(np.argmax(np.abs(sv.C - sv.C.T) / dg), sv.C.shape)
    inf = sv.infinity() / np.diag(sv.C)
    k = int(inf.argmin())
    return [dict(case="symmetry", what=f"C[{sv.nets[i]}][{sv.nets[j]}] against C[{sv.nets[j]}][{sv.nets[i]}], five nets, the pair that differs most",
                 unit="pF", got=sv.C[i, j] * 1e12, want=sv.C[j, i] * 1e12, bound=1e-4, iters=max(sv.iters)),
            dict(case="to infinity", what=f"the smallest column sum against the net's whole capacitance ({sv.nets[k]}): zero or more",
                 unit="ratio", got=float(inf[k]), want=0.0, bound=1e-4, iters=max(sv.iters), least=True)]


def proofs(d: float = 0.1, slow: bool = True) -> list:
    """Every case's row: case, what, unit, got, want, error (got / want - 1; for `to infinity` the number
    itself), bound, ok. slow: the 20 mm slab, the 4-layer plate and the one-cell trace too."""
    rows = [plate(d)] + ([plate(d, four=True)] if slow else []) + ([strips(d, 20.0)] if slow else []) + [strips(d)] + microstrip(d)
    rows += ([one_cell(d), strips(d, 20.0, d)] if slow else []) + matrix(d)
    for r in rows:
        r["got"], r["want"] = float(r["got"]), float(r["want"])
        if r.get("least"):
            r["error"] = r["got"]
            r["ok"] = bool(r["got"] >= -r["bound"])
        else:
            r["error"] = float(r["got"] / r["want"] - 1)
            r["ok"] = bool(abs(r["error"]) <= r["bound"])
    return rows


def run(a) -> int:
    d = a.grid or 0.1
    rows = proofs(d)
    print(f"pcb.coupling_cap --proof: the solver against closed forms, {d:g} mm raster")
    for r in rows:
        verdict = ("at or above 0" if r["ok"] else "BELOW 0") if r.get("least") else f"{'within' if r['ok'] else 'OUTSIDE'} {r['bound'] * 100:g} %"
        print(f"  {r['case']:19} solved {r['got']:10.5f} {r['unit']:6} closed form {r['want']:10.5f}   error {r['error'] * 100:+7.3f} %   "
              f"{verdict:14}  {r['iters']:3d} it   {r['what']}")
    if a.o:
        Path(a.o).write_text(json.dumps(rows, indent=1), encoding="utf-8")
        print(f"  the numbers: {a.o}")
    return 0 if all(r["ok"] for r in rows) else 1
