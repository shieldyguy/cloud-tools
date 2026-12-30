# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""pcb coupling --proof: the solver behind `pcb coupling` against closed forms, each error a number.

Each case is built as a small board in memory and solved through the same port network
(pcb.current's system()) and the same raster (each track its own resistance) the verb uses:

  strip       a 20 x 1 mm strip's resistance at 20 Hz against rho L / (w t)
  thin track  a 0.127 mm track, 20 mm long, along the raster and at 45 degrees to it, against
              rho L / (w t): the raster counts widths in eighths of a cell and walks a slant as a
              staircase, and the track's own factor takes both out
  spreading   two round pads 12 mm apart on a 60 x 40 mm sheet: the resistance between them against
              (Rs / pi) acosh(D / 2a), the sheet's edges by images
  four-point  the same sheet, current in at two pads, the voltage read at two others: the transfer
              resistance against (Rs / 2 pi) ln(r_AD r_BC / r_AC r_BD), edges by images. This is
              the shared-copper number the page ranks
  connector   the ground voltage between two connectors, as the verb reads it: a signal on the top
  ground      layer returns through a 60 x 40 mm sheet between its two parts' ground pads, and two
              connectors' ground pads elsewhere on the sheet are watched, never driven: volts
              between them per amp in the path against the same four-point form
  mutual      two 20 x 10 mm loops of 0.3 mm track side by side, 3 mm apart: M at 1 MHz against
              Neumann's sum over the loops' straight sides (filaments on the centre lines)
  capacitor   a 20 x 10 mm loop closed by a 100 nF capacitor: what the capacitor adds to the loop's
              impedance at 1 MHz against ESR + 1 / (j w C); and a ladder with 100 nF on one rung and
              10 nF on the other at 20 kHz: the larger one's share of the current against
              C1 / (C1 + C2), the port's capacitance against C1 + C2
  capacitance a guarded 10 mm patch over a plate (pcb.coupling_cap's own case): the volts 1 V of
  in volts    1 kHz on the plate puts on the patch across 1 kohm, against w R e (a + B g)^2 / h; and
              with nothing across it, the divider C_m / (C_m + C_g) against the same solve's charges
  moment      the magnetic moment per amp, which a loop's area is read from: a 20 x 10 mm loop
              of track against its area, and a 10 mm trace 1.5 mm over a plane against length x height
  microstrip  pcb current's own proof, unchanged: a trace over a plane against Hammerstad

and reciprocity (Z12 against Z21) on the four-point and mutual cases; and the four-point and mutual
cases again with the second port only read, never driven, as `pcb coupling --only` reads the paths it
does not drive."""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import current as C

MU0_4PI = 1e-10        # H/mm


def _z(b: C.Board, d: float, sources: list, f: float, tol: float = 1e-6, drive=None):
    """The port matrix of a small board at one frequency: Z[i][j], volts at i per amp into j. drive: only
    these ports driven (a column each), every port read (pcb coupling --only)."""
    from . import coupling
    with coupling.track_raster():                             # the verb's own raster: each track its own resistance
        S = C.system(b, d, sources, [])
    Z = coupling.ports(S, S.at(f, tol), tol, drive=drive)["Z"]      # the verb's own block solve
    S.close()
    return Z


def strip(d: float = 0.1) -> dict:
    L, w = 20.0, 1.0
    b = C.Board(thick={"F.Cu": C.T_GUESS})
    b.pads = [C.Pad("P", "1", 0.0, 0.0, 0, "rect", w, w, ["F.Cu"], "N", False),
              C.Pad("P", "2", L, 0.0, 0, "rect", w, w, ["F.Cu"], "N", False)]
    b.segs = [(0.0, 0.0, L, 0.0, w, "F.Cu", "N")]
    got = _z(b, d, [("P.1", "P.2")], 20.0)[0, 0].real
    want = C.RHO * (L - w) / (w * C.T_GUESS)          # a pad is a perfect conductor: pad edge to pad edge
    return dict(case="strip", what="20 x 1 mm strip, R at 20 Hz", unit="mOhm", got=got * 1e3, want=want * 1e3, bound=0.02)


def _sheet(pads: list, W=60.0, H=40.0) -> C.Board:
    b = C.Board(thick={"F.Cu": C.T_GUESS})
    b.polys = [("F.Cu", [(0.0, 0.0), (W, 0.0), (W, H), (0.0, H)], "G")]
    b.pads = [C.Pad("P", str(k + 1), x, y, 0, "circle", 2 * a, 2 * a, ["F.Cu"], "G", False) for k, (x, y, a) in enumerate(pads)]
    return b


def _images(src, at, W, H, M=60, skip_self=False) -> float:
    """sum of -ln|at - image| over the images of a point source at `src` in a W x H sheet with
    insulating edges (the source itself included unless skip_self): the potential at `at`, in units
    of I Rs / 2 pi. Summed over whole shells, which is what makes a source and a sink converge."""
    import numpy as np
    m = np.arange(-M, M + 1)
    out = 0.0
    for sx in (1, -1):
        for sy in (1, -1):
            X = sx * src[0] + 2 * W * m[:, None]
            Y = sy * src[1] + 2 * H * m[None, :]
            r2 = (at[0] - X) ** 2 + (at[1] - Y) ** 2
            if skip_self and sx == 1 and sy == 1:
                r2[M, M] = 1.0
            out += float(np.sum(-0.5 * np.log(r2)))
    return out


def sheet(d: float = 0.1) -> list:
    """The spreading and four-point cases, one sheet and one solve."""
    W, H, a = 60.0, 40.0, 0.5
    A, B, Cc, Dd = (24.0, 20.0), (36.0, 20.0), (27.0, 12.0), (40.0, 26.0)
    b = _sheet([(A[0], A[1], a), (B[0], B[1], a), (Cc[0], Cc[1], 0.3), (Dd[0], Dd[1], 0.3)], W, H)
    Z = _z(b, d, [("P.1", "P.2"), ("P.3", "P.4")], 20.0)
    Rs = C.RHO / C.T_GUESS
    k = Rs / (2 * math.pi)
    def phi(at, skip=None):                          # potential at a point for +1 A at A, -1 A at B
        return k * (_images(A, at, W, H, skip_self=skip == "A") - _images(B, at, W, H, skip_self=skip == "B"))
    t_want = phi(Cc) - phi(Dd)
    Dab = math.hypot(B[0] - A[0], B[1] - A[1])
    # two discs on an infinite sheet, plus what the edges add at each disc's centre
    inf = Rs / math.pi * math.acosh(Dab / (2 * a))
    edges = (phi(A, "A") - phi(B, "B")) - k * 2 * math.log(Dab)      # less the two direct terms, which acosh holds
    s_want = inf + edges
    t_got = (Z[1, 0].real + Z[0, 1].real) / 2
    return [
        dict(case="spreading", what="two 1 mm pads 12 mm apart on a 60 x 40 mm sheet, R at 20 Hz", unit="mOhm", got=Z[0, 0].real * 1e3, want=s_want * 1e3, bound=0.03),
        dict(case="four-point", what="the same sheet: volts between two other pads per amp (shared copper)", unit="uOhm", got=t_got * 1e6, want=t_want * 1e6, bound=0.02),
        dict(case="reciprocity (resistive)", what="Z12 against Z21 on the sheet", unit="uOhm", got=Z[0, 1].real * 1e6, want=Z[1, 0].real * 1e6, bound=0.001),
        dict(case="read, not driven (resistive)", what="the four-point case with the second pair of pads only read, never driven (--only)", unit="uOhm",
             got=_z(b, d, [("P.1", "P.2"), ("P.3", "P.4")], 20.0, drive=[0])[1, 0].real * 1e6, want=t_want * 1e6, bound=0.02),
    ]


def thin(d: float = 0.1) -> list:
    """A track at the fab's floor, along the raster and across it."""
    w, L, pw = 0.127, 20.0, 0.3
    out = []
    for ang, name in ((0.0, "thin track"), (45.0, "thin track, 45 deg")):
        c, s_ = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        b = C.Board(thick={"F.Cu": C.T_GUESS})
        b.pads = [C.Pad("P", "1", 0.037, 0.037, 0, "circle", pw, pw, ["F.Cu"], "N", False), C.Pad("P", "2", 0.037 + L * c, 0.037 + L * s_, 0, "circle", pw, pw, ["F.Cu"], "N", False)]
        b.segs = [(0.037, 0.037, 0.037 + L * c, 0.037 + L * s_, w, "F.Cu", "N")]
        got = _z(b, d, [("P.1", "P.2")], 20.0)[0, 0].real
        out.append(dict(case=name, what=f"0.127 x 20 mm track{' at 45 degrees to the raster' if ang else ''}, R at 20 Hz", unit="mOhm", got=got * 1e3,
                        want=C.RHO * (L - pw) / (w * C.T_GUESS) * 1e3, bound=0.02))
    return out


def connector_ground(d: float = 0.1) -> dict:
    """The ground voltage between two connectors through the verb's own chain: the paths found on the
    board, the watched pair of pads, ground_rows()."""
    from . import coupling
    W, H = 60.0, 40.0
    A, B, Cc, Dd = (24.0, 20.0), (36.0, 20.0), (27.0, 12.0), (40.0, 26.0)
    b = C.Board(thick={"F.Cu": C.T_GUESS, "B.Cu": C.T_GUESS})
    b.polys = [("B.Cu", [(0.0, 0.0), (W, 0.0), (W, H), (0.0, H)], "GND")]
    pad = lambda ref, num, xy, lay, net, a: C.Pad(ref, num, xy[0], xy[1], 0, "circle", 2 * a, 2 * a, [lay], net, False)
    b.pads = [pad("R1", "1", (A[0], A[1] - 1.5), "F.Cu", "SIG", 0.3), pad("R1", "2", A, "B.Cu", "GND", 0.5),
              pad("R2", "1", (B[0], B[1] - 1.5), "F.Cu", "SIG", 0.3), pad("R2", "2", B, "B.Cu", "GND", 0.5),
              pad("J1", "1", Cc, "B.Cu", "GND", 0.3), pad("J2", "1", Dd, "B.Cu", "GND", 0.3)]
    b.segs = [(A[0], A[1] - 1.5, B[0], B[1] - 1.5, 0.5, "F.Cu", "SIG")]
    L, names, g, cells = C.raster(b, d)
    T = coupling.derive(b, None, coupling.components(b, L, names, g, cells))
    conns = coupling.connectors(b, T.ref)
    sv = coupling.solve(b, T, [20.0], d, watch=[(f"{r}~{conns[0][0]}", k, conns[0][1]) for r, k in conns[1:]])
    row = coupling.ground_rows(sv, conns)[0]
    k = C.RHO / C.T_GUESS / (2 * math.pi)
    phi = lambda at: k * (_images(A, at, W, H) - _images(B, at, W, H))
    return dict(case="connector ground", what="volts between two connectors' ground pads on a sheet per amp in a path returning through it", unit="uOhm",
                got=row["per_amp"]["20 Hz"]["ohm"] * 1e6, want=abs(phi(Cc) - phi(Dd)) * 1e6, bound=0.02)


def cap_in_volts(d: float = 0.1) -> list:
    """Picofarads turned into volts on a listener (coupling_stated.cap_volts) on a geometry whose capacitance is known."""
    from . import coupling_cap as NC, coupling_cap_proof as NCP, coupling_stated as ST
    a, g, m = 10.0, 0.4, 6.0
    b = NCP._board()
    h = C.zs(b)["F.Cu"] - C.zs(b)["B.Cu"]
    S, i = a / 2 + g + m, a / 2 + g
    R = NCP._rect
    b.polys = [R("F.Cu", -a / 2, -a / 2, a / 2, a / 2, "A"), R("F.Cu", -S, -S, S, -i, "G"), R("F.Cu", -S, i, S, S, "G"),
               R("F.Cu", -S, -i, -i, i, "G"), R("F.Cu", i, -i, S, i, "G"), R("B.Cu", -S, -S, S, S, "B")]
    sv = NC.capacitance(b, d, er=NCP.ER, box=(-S - 1, -S - 1, S + 1, S + 1))
    cm, cg = NCP._mutual(sv, "A", "B"), NCP._mutual(sv, "A", "G")
    Bf = 1 - 4 * h / (math.pi * g) * math.log(math.cosh(math.pi * g / (4 * h)))
    want = NCP.ER * NC.E0 * (a + Bf * g) ** 2 / h
    w, z = 2 * math.pi * 1e3, 1e3
    ia, ib = sv.nets.index("A"), sv.nets.index("B")
    return [dict(case="capacitance in volts", what="1 V at 1 kHz on a plate, on a guarded patch over it across 1 kohm: w R e (a + B g)^2 / h", unit="uV",
                 got=ST.cap_volts(1.0, w, cm, cg, z) * 1e6, want=w * z * want * 1e6, bound=0.015),
            dict(case="capacitive divider", what="the same patch with nothing across it: C_m / (C_m + C_g) against the patch's own charge, -C_AB / C_AA", unit="",
                 got=ST.cap_volts(1.0, w, cm, cg, 1e15), want=float(-sv.C[ia, ib] / sv.C[ia, ia]), bound=0.02)]


def _f(u: float, r: float) -> float:
    return u * math.asinh(u / r) - math.hypot(u, r)


def m_filaments(a1, a2, b1, b2, r) -> float:
    """Two parallel filaments, one from a1 to a2 and one from b1 to b2 along the same axis, r apart, H
    (lengths mm): Neumann's integral in closed form."""
    return MU0_4PI * (_f(a2 - b1, r) - _f(a2 - b2, r) - _f(a1 - b1, r) + _f(a1 - b2, r))


def m_loops(p: list, q: list) -> float:
    """Mutual inductance of two closed polygons of axis-parallel sides (filaments), H."""
    tot = 0.0
    for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1]):
        for (u0, v0), (u1, v1) in zip(q, q[1:] + q[:1]):
            if y0 == y1 and v0 == v1 and x0 != x1 and u0 != u1:
                tot += m_filaments(x0, x1, u0, u1, abs(y0 - v0))
            elif x0 == x1 and u0 == u1 and y0 != y1 and v0 != v1:
                tot += m_filaments(y0, y1, v0, v1, abs(x0 - u0))
    return tot


def loops(d: float = 0.1, f: float = 1e6) -> list:
    w = 0.3
    def loop(ref, net, ox, oy, flip):
        # a 20 x 10 rectangle, its gap (the port) in the middle of the side away from the other loop
        gx = ox + (20.0 if flip else 0.0)
        far = ox + (0.0 if flip else 20.0)
        pts = [(gx, oy + 5.5), (gx, oy + 10.0), (far, oy + 10.0), (far, oy), (gx, oy), (gx, oy + 4.5)]
        segs = [(a[0], a[1], c[0], c[1], w, "F.Cu", net) for a, c in zip(pts, pts[1:])]
        pads = [C.Pad(ref, "1", gx, oy + 4.5, 0, "rect", w, w, ["F.Cu"], net, False), C.Pad(ref, "2", gx, oy + 5.5, 0, "rect", w, w, ["F.Cu"], net, False)]
        return pads, segs, [(gx, oy + 10.0), (far, oy + 10.0), (far, oy), (gx, oy)]
    b = C.Board(thick={"F.Cu": C.T_GUESS})
    p1, s1, r1 = loop("P", "A", 0.0, 0.0, False)
    p2, s2, r2 = loop("Q", "B", 23.0, 2.0, True)
    b.pads, b.segs = p1 + p2, s1 + s2
    Z = _z(b, d, [("P.1", "P.2"), ("Q.1", "Q.2")], f)
    wv = 2 * math.pi * f
    got = (Z[1, 0].imag + Z[0, 1].imag) / 2 / wv
    want = abs(m_loops(r1, r2))
    return [
        dict(case="mutual", what=f"two 20 x 10 mm loops 3 mm apart, M at {f / 1e6:g} MHz", unit="nH", got=abs(got) * 1e9, want=want * 1e9, bound=0.03),
        dict(case="reciprocity (magnetic)", what="Z12 against Z21 on the loops", unit="mOhm", got=abs(Z[0, 1]) * 1e3, want=abs(Z[1, 0]) * 1e3, bound=0.001),
        dict(case="read, not driven (magnetic)", what="the two loops with the second only read, never driven (--only): M", unit="nH",
             got=abs(_z(b, d, [("P.1", "P.2"), ("Q.1", "Q.2")], f, drive=[0])[1, 0].imag) / wv * 1e9, want=want * 1e9, bound=0.03),
    ]


def capacitor(d: float = 0.1) -> list:
    """A capacitor as pcb coupling models one: a link whose impedance is ESR + 1 / (j w C) at the frequency solved."""
    import numpy as np
    from . import coupling
    w, esr = 0.3, 0.02
    def ladder(rungs):
        """Two rails 10 mm apart, the port in the left side, each rung (x) cut in the middle for a part."""
        b = C.Board(thick={"F.Cu": C.T_GUESS})
        b.pads = [C.Pad("P", "1", 0.0, 5.5, 0, "rect", w, w, ["F.Cu"], "A", False), C.Pad("P", "2", 0.0, 4.5, 0, "rect", w, w, ["F.Cu"], "B", False)]
        b.segs = [(0.0, 5.5, 0.0, 10.0, w, "F.Cu", "A"), (0.0, 10.0, max(rungs), 10.0, w, "F.Cu", "A"),
                  (0.0, 4.5, 0.0, 0.0, w, "F.Cu", "B"), (0.0, 0.0, max(rungs), 0.0, w, "F.Cu", "B")]
        for k, x in enumerate(rungs):
            b.pads += [C.Pad(f"C{k + 1}", "1", x, 5.5, 0, "rect", w, w, ["F.Cu"], "A", False), C.Pad(f"C{k + 1}", "2", x, 4.5, 0, "rect", w, w, ["F.Cu"], "B", False)]
            b.segs += [(x, 10.0, x, 5.5, w, "F.Cu", "A"), (x, 0.0, x, 4.5, w, "F.Cu", "B")]
        return b
    def z(b, caps, f):
        thr = [(f"C{k + 1}.1", f"C{k + 1}.2") for k in range(len(caps))]
        S = C.system(b, d, [("P.1", "P.2")], thr)
        ce = np.array([S.link_e[ab] for ab in thr]); cc = np.array(caps, float)
        if cc.all():
            def zadd(wv):
                out = np.zeros(S.ne, complex); out[ce] = esr + 1.0 / (1j * wv * cc)
                return out
            S.zadd = zadd
        r = coupling.ports(S, S.at(f, 1e-6), 1e-6)
        S.close()
        return r["Z"][0, 0], r["X"][0][ce]
    f = 1e6
    wv = 2 * math.pi * f
    one = ladder([20.0])
    added = z(one, [100e-9], f)[0] - z(one, [0], f)[0]
    want = esr + 1.0 / (1j * wv * 100e-9)
    f2 = 2e4
    Z2, I2 = z(ladder([10.0, 20.0]), [10e-9, 100e-9], f2)
    return [
        dict(case="capacitor (series)", what="what 100 nF adds to a loop's impedance at 1 MHz, against ESR + 1 / (j w C)", unit="ohm", got=abs(added), want=abs(want), bound=0.001),
        dict(case="capacitor (divider)", what="100 nF and 10 nF on two rungs at 20 kHz: the larger one's share of the current", unit="", got=abs(I2[1]), want=100 / 110, bound=0.002),
        dict(case="capacitor (sum)", what="the same ladder: the port's capacitance, -1 / (w Im Z)", unit="nF", got=-1e9 / (2 * math.pi * f2 * Z2.imag), want=110.0, bound=0.002),
    ]


def moment(d: float = 0.1) -> list:
    """|m| per amp (coupling.moments()) against two loops whose area is known."""
    from . import coupling
    def area(b, src, f, box=None):
        S = C.system(b, d, [src], [], box=box)
        X = coupling.ports(S, S.at(f, 1e-6), 1e-6)["X"]
        a = float(coupling.moments(S, b, [], [src])(X)[0])
        S.close()
        return a
    w = 0.3
    b = C.Board(thick={"F.Cu": C.T_GUESS})
    pts = [(0.0, 5.5), (0.0, 10.0), (20.0, 10.0), (20.0, 0.0), (0.0, 0.0), (0.0, 4.5)]
    b.segs = [(p[0], p[1], q[0], q[1], w, "F.Cu", "A") for p, q in zip(pts, pts[1:])]
    b.pads = [C.Pad("P", "1", 0.0, 4.5, 0, "rect", w, w, ["F.Cu"], "A", False), C.Pad("P", "2", 0.0, 5.5, 0, "rect", w, w, ["F.Cu"], "A", False)]
    flat = area(b, ("P.1", "P.2"), 1e3)
    pb = C.plane_board(10.0, margin=6, half=8)
    up = area(pb, ("P.1", "Q.1"), 1e6, box=C.plane_box(10.0, d, 6, 8))
    return [
        dict(case="moment (flat loop)", what="a 20 x 10 mm loop of track at 1 kHz: |m| per amp against its area", unit="mm2", got=flat, want=200.0, bound=0.01),
        dict(case="moment (over a plane)", what="a 10 mm trace 1.5 mm over a plane at 1 MHz: |m| per amp against length x height", unit="mm2", got=up, want=15.0, bound=0.02),
    ]


def microstrip(d: float = 0.1) -> dict:
    got, want, _ = C.plane_check(d, 1e7)
    return dict(case="microstrip", what=f"pcb current's proof: 0.5 mm trace 1.5 mm over a plane, L at 10 MHz ({C.check_note(d)})", unit="nH/mm", got=got, want=want, bound=0.05)


def proofs(d: float = 0.1, micro: bool = True) -> list:
    rows = [strip(d)] + sheet(d) + thin(d) + [connector_ground(d)] + loops(d) + capacitor(d) + cap_in_volts(d) + moment(d)
    if micro:
        rows.append(microstrip(d))
    for r in rows:
        r["error"] = float(r["got"] / r["want"] - 1); r["got"], r["want"] = float(r["got"]), float(r["want"])
        r["ok"] = bool(abs(r["error"]) <= r["bound"])
    return rows


def run(a) -> int:
    d = a.grid or 0.1
    rows = proofs(d)
    print(f"pcb coupling --proof: the solver against closed forms, {d:g} mm raster")
    for r in rows:
        print(f"  {r['case']:24} solved {r['got']:10.4f} {r['unit']:7} closed form {r['want']:10.4f}   error {r['error'] * 100:+6.2f} %   "
              f"{'within' if r['ok'] else 'OUTSIDE'} {r['bound'] * 100:g} %   {r['what']}")
    if a.o:
        Path(a.o).write_text(json.dumps(rows, indent=1), encoding="utf-8")
        print(f"  the numbers: {a.o}")
    return 0 if all(r["ok"] for r in rows) else 1
