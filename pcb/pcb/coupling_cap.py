# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The capacitance between every two copper nets of a board, and where on the board each one is made.

The question it answers: which nets are tied together capacitively, by how many pF, and where?

  python -m pcb.coupling_cap BOARD                  one line per strongest pair; coupling-cap-BOARD.json beside the board
  python -m pcb.coupling_cap BOARD --grid 0.1       the raster's cell, mm (default 0.2)
  python -m pcb.coupling_cap BOARD -o OUT.json      the numbers there (+ OUT.matrix.json, OUT.maps.npz)
  python -m pcb.coupling_cap --proof [--grid MM]    the solver against closed forms, each error a number

What is solved. Electrostatics: every net is one conductor, the ground pour included. One net is held
at 1 V with every other at 0 V and the charge on every copper cell is solved; the charge summed per
net is one column of the Maxwell capacitance matrix, farads. C[i][i] is net i's whole capacitance,
-C[i][j] the mutual capacitance between i and j, and a column's sum the net's capacitance to
infinity. The charge the driven net puts on another net is the map of where the two are tied.

The model. The copper is pcb.current's raster: per layer a net per cell, d mm square, zero thick,
at the layer's height. The dielectric is a slab from the bottom copper to the top copper, infinite
in the plane, air above and below; each gap between two copper layers has its own er, the
stackup's epsilon_r when the board file has one, else 4.5 (the output says which). A board with
one copper layer gets the slab under it. Any number of layers, inner layers inside the slab.

How. Method of moments, a constant charge per cell and the potential averaged over each cell
(Galerkin), the slab's Green's function applied by FFT. With one er the Green's function between
two heights in the slab is a series of images, each 1/sqrt(r^2 + zeta^2) (the two faces reflect
by (er - 1)/(er + 1); the series is summed to 1e-10), and each image's cell-to-cell integral has a
closed form. That kernel, in real space, is convolved on a grid twice the raster box, so the copper
sees no periodic image of itself and nothing is chosen at k = 0: the field is the open-space one,
and a net's capacitance to infinity is a real number. When the gaps' er differ, the slab is solved
with their series mean that way and the difference is added in k (the layers as a ladder, per k
each gap the two-port k e [[coth kh, -1/sinh kh], [-1/sinh kh, coth kh]], each air half-space k e0
on its face); that part is finite at k = 0 and periodic at twice the box, which shows in the fF
couplings that go round a plane. The charge is solved by conjugate gradients, preconditioned by
the inverse of the periodic kernel on the whole grid (some tens of iterations).

How good. The error falls as the cell: a track of five cells is 1 to 3 % low, one of one cell
about 3 % (--proof). Two tracks side by side closer than two cells are as far apart as the raster
puts them: their mutual capacitance is the raster's, not the board's; a finer --grid settles it.

Not in the model: the board's edge (the slab is infinite), soldermask, copper thickness, via
barrels, the parts' bodies and their own capacitance. Copper with no net and unconnected pads are
conductors held at 0 V, lumped as "other copper". A track narrower than a cell is one cell wide.

Reads the board with pcb.current's reader; writes nothing to the board."""
from __future__ import annotations

import json
import math
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import current as C

E0 = 8.8541878128e-15      # F/mm
C0 = 299792458.0e3         # mm/s
ER_GUESS = 4.5
IMAGE_TOL = 1e-10          # the image series stops when its weight is under this
NEAR = 24                  # cells: inside, the cell-to-cell integral of 1/r is the closed form; outside, its expansion
Z_NEAR = 8.0               # cells: an image this far off the plane or more is the expansion everywhere
A_CELLS = 4.0              # the length a of the part kept in real space when the gaps' er differ, in cells
ALIAS = 1                  # a kernel in k is summed over this many aliases each way
TOL = 1e-6                 # conjugate gradients: the residual against the right-hand side
MAXIT = 500
WORKERS = 2                # FFT threads
KEEP_MAX = 2 << 30         # bytes of solved charge kept for the maps


# ---------------------------------------------------------------- the dielectric

def dielectric(path, b: C.Board) -> tuple:
    """([er of each gap between two adjacent copper layers, top to bottom], where it came from): the board
    file's stackup when it gives epsilon_r, several dielectrics in one gap in series; else ER_GUESS."""
    n = max(1, len(C.stack(b)) - 1)
    if path is None:
        return [ER_GUESS] * n, f"er {ER_GUESS:g} guessed: no board file"
    doc = C.parse(Path(path).read_text(encoding="utf-8"))
    st = C.get(C.get(doc, "setup") or [], "stackup")
    if st is None:
        return [ER_GUESS] * n, f"er {ER_GUESS:g} guessed: the board file has no stackup"
    gaps, cur, missing = [], None, 0
    for l in C.find(st, "layer"):
        ty, t, e = C.get(l, "type"), C.get(l, "thickness"), C.get(l, "epsilon_r")
        if ty and ty[1] == "copper":
            if cur:
                gaps.append(cur)
            cur = []
        elif cur is not None and ty and ty[1] in ("core", "prepreg") and t is not None:
            missing += e is None
            cur.append((float(t[1]), float(e[1]) if e is not None else ER_GUESS))
    er = [sum(t for t, _ in g) / sum(t / e for t, e in g) for g in gaps]
    if len(er) != n:
        return [ER_GUESS] * n, f"er {ER_GUESS:g} guessed: the stackup's dielectrics do not match the copper layers"
    return er, "the stackup's epsilon_r" + (f" ({missing} without one taken as {ER_GUESS:g})" if missing else "")


# ---------------------------------------------------------------- the kernel

def ladder(k, h: list, e: list):
    """The layered Green's function at in-plane wavenumbers k (1/mm, > 0): an array k.shape + (n, n),
    the potential on node i per charge density on node j, with e0 = 1 (mm). The nodes are the
    interfaces top to bottom, h[m] and e[m] the thickness and relative permittivity between node m
    and m + 1, air outside."""
    import numpy as np
    n = len(h) + 1
    Y = np.zeros(k.shape + (n, n))
    Y[..., 0, 0] += k
    Y[..., n - 1, n - 1] += k
    for m in range(n - 1):
        x = k * h[m]
        ex = np.exp(-x)
        coth = k * e[m] / np.tanh(x)
        csch = k * e[m] * 2 * ex / (1 - ex * ex)
        Y[..., m, m] += coth
        Y[..., m + 1, m + 1] += coth
        Y[..., m, m + 1] -= csch
        Y[..., m + 1, m] -= csch
    return np.linalg.inv(Y)


def images(zi: float, zj: float, H: float, er: float, tol: float = IMAGE_TOL) -> list:
    """A slab of one er (bottom face at 0, top at H, air outside), between heights zi and zj inside it or
    on its faces, as images: [(c, zeta)] with G(k) = sum c exp(-k zeta) / (2 er k), which in the plane
    is sum c / (4 pi e0 er sqrt(r^2 + zeta^2)). The faces reflect by beta = (er - 1)/(er + 1); the
    series stops when beta^2n is under tol."""
    beta = (er - 1) / (er + 1)
    out = {round(abs(zi - zj), 9): 1.0}
    n, w = 0, 1.0
    while beta > 0 and w > tol:
        for c, zeta in ((beta, zi + zj), (beta, 2 * H - zi - zj), (beta * beta, 2 * H + zi - zj), (beta * beta, 2 * H - zi + zj)):
            key = round(zeta + 2 * n * H, 9)
            out[key] = out.get(key, 0.0) + c * w
        n += 1
        w = beta ** (2 * n)
    return sorted((zeta, c) for zeta, c in out.items())


def _F(x, y, z: float):
    """A function whose d4/dx2dy2 is 1/sqrt(x^2 + y^2 + z^2) (Ruehli and Brennan's, for two parallel
    rectangles, less the terms a second difference removes)."""
    import numpy as np
    a, b, R = np.sqrt(y * y + z * z), np.sqrt(x * x + z * z), np.sqrt(x * x + y * y + z * z)
    with np.errstate(divide="ignore", invalid="ignore"):
        t1 = np.where(a > 0, 0.5 * (y * y - z * z) * x * np.arcsinh(x / a), 0.0)
        t2 = np.where(b > 0, 0.5 * (x * x - z * z) * y * np.arcsinh(y / b), 0.0)
        t4 = x * y * z * np.arctan(x * y / (z * R)) if z > 0 else 0.0
    return t1 + t2 - (x * x + y * y - 2 * z * z) * R / 6 - t4


def cell_inv_r(X, Y, zeta: float = 0.0):
    """1/sqrt(r^2 + zeta^2) averaged over two unit squares whose centres are (X, Y) apart in the plane and
    zeta apart in height (cells): within NEAR cells and for zeta under Z_NEAR the closed form, the fourth
    difference of _F; else the point value and its d^2/12 Laplacian."""
    import numpy as np
    X, Y = np.broadcast_arrays(np.atleast_1d(np.asarray(X, float)), np.atleast_1d(np.asarray(Y, float)))
    r2 = X * X + Y * Y
    s2 = r2 + zeta * zeta
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 1 / np.sqrt(s2) + (r2 - 2 * zeta * zeta) / (12 * s2 ** 2.5)
    if zeta >= Z_NEAR:
        return out
    near = (np.abs(X) <= NEAR) & (np.abs(Y) <= NEAR)
    xn, yn = X[near], Y[near]
    s = np.zeros(xn.shape)
    for i, wi in ((-1, 1.0), (0, -2.0), (1, 1.0)):
        for j, wj in ((-1, 1.0), (0, -2.0), (1, 1.0)):
            s += wi * wj * _F(xn + i, yn + j, zeta)
    out[near] = s
    return out


@dataclass
class Kernel:
    """The operator on the padded grid: G[ky, kx, i, j] (real, e0 = 1, mm) takes the FFT of the cell
    charges on layer j to the FFT of the cell-averaged potential on layer i. Minv: the preconditioner,
    the inverse per k of the same slab with periodic images."""
    G: object
    Minv: object
    shape: tuple           # (Py, Px), the padded grid
    n: int                 # copper layers
    images: int            # image terms in the longest series
    in_k: bool             # a part of the kernel is applied in k (the gaps' er differ)
    er_slab: float         # the one er of the real-space part


def kernel(ny: int, nx: int, d: float, z: list, er: list, H: float, er_slab=None) -> Kernel:
    """The kernel for copper layers at heights z (top to bottom, mm above the slab's bottom face), er[m]
    between layer m and m + 1, the slab H thick, on a grid at least twice (ny, nx).

    The real-space part is the slab with one er (er_slab; default the gaps' in series): its image
    series, each image cell-averaged, on the doubled grid, so no periodic image. When the gaps' er
    differ from er_slab the rest is added in k: the ladder less the one-er ladder, less a near part
    kept in real space ((c - c_slab)(1/r - 1/sqrt(r^2 + a^2))/2 pi on one layer, a = A_CELLS cells),
    which leaves it finite at k = 0 and gone before the raster's Nyquist; it is summed over its
    nearest aliases and is periodic at the doubled grid."""
    import numpy as np
    from scipy import fft
    n = len(z)
    h = [z[m] - z[m + 1] for m in range(n - 1)]
    Py, Px = fft.next_fast_len(2 * ny, real=True), fft.next_fast_len(2 * nx, real=True)
    if er_slab is None:
        er_slab = sum(h) / sum(x / e for x, e in zip(h, er)) if h else er[0]
    iy = np.rint(fft.fftfreq(Py) * Py)[:, None]
    ix = np.rint(fft.fftfreq(Px) * Px)[None, :]
    kx = 2 * math.pi * fft.rfftfreq(Px, d)
    ky = 2 * math.pi * fft.fftfreq(Py, d)
    G = np.zeros((Py, len(kx), n, n))
    terms = 0
    for i in range(n):
        for j in range(i, n):
            im = images(z[i], z[j], H, er_slab)
            terms = max(terms, len(im))
            Ks = np.zeros((Py, Px))
            for zeta, c in im:
                Ks += c * cell_inv_r(ix, iy, zeta / d)
            G[..., i, j] = G[..., j, i] = fft.rfft2(Ks).real / (4 * math.pi * er_slab * d)
    in_k = n > 1 and any(abs(e - er_slab) > 1e-9 * er_slab for e in er)
    hl, el = (h, list(er)) if n > 1 else ([H], [er_slab])        # one layer: the slab's far face is the ladder's second node
    eye = np.eye(n)
    a = A_CELLS * d
    if in_k:
        cc = lambda ee: np.array([1 / (([1.0] + ee)[m] + (ee + [1.0])[m]) for m in range(n)])
        dc = cc(el) - cc([er_slab] * len(el))

        def rest(k):
            return ladder(k, hl, el) - ladder(k, hl, [er_slab] * len(el)) - ((1 - np.exp(-k * a)) / k)[..., None, None] * (dc * eye)
        Ka = cell_inv_r(ix, iy, A_CELLS)
        G += (fft.rfft2(cell_inv_r(ix, iy) - Ka).real / (2 * math.pi * d))[..., None, None] * (dc * eye)
    Mk = np.zeros((Py, len(kx), n, n))
    k_floor = 0.5 * 2 * math.pi / (max(Py, Px) * d)
    for my in range(-ALIAS, ALIAS + 1):
        for mx in range(-ALIAS, ALIAS + 1):
            KX = kx[None, :] + 2 * math.pi * mx / d
            KY = ky[:, None] + 2 * math.pi * my / d
            k = np.hypot(KX, KY)
            zero = k == 0
            k[zero] = k_floor                 # the preconditioner's k = 0: half the first k, so it has an inverse
            S = ((np.sinc(KX * d / (2 * math.pi)) * np.sinc(KY * d / (2 * math.pi))) ** 2 / (d * d))[..., None, None]
            Mk += ladder(k, hl, el)[..., :n, :n] * S
            if in_k:
                R = rest(k)
                if zero.any():                # the rest at k = 0: its limit, by two small k (the part linear in k cancelled)
                    eps = 1e-3 * k_floor
                    R[zero] = 2 * rest(np.array([eps]))[0] - rest(np.array([2 * eps]))[0]
                G += R * S
    G = 0.5 * (G + np.swapaxes(G, -1, -2))
    return Kernel(G, np.linalg.inv(Mk), (Py, Px), n, terms, in_k, er_slab)


# ---------------------------------------------------------------- the solve

@dataclass
class Solved:
    """capacitance()'s answer. nets: the driven nets; C[j][i]: farads, the charge on net j with net i at
    1 V and all else at 0 V; other[i]: the charge on the copper that is no driven net (held at 0 V);
    q[i]: the charge on every copper cell with net i at 1 V, coulombs, float32 (None when too large to
    keep), the cells being (lay, jj, ii) with net cnet (an index into names)."""
    nets: list
    C: object
    other: object
    L: dict
    names: list
    g: object
    layers: list           # top to bottom
    z: dict
    er: list
    er_from: str
    d: float
    lay: object
    jj: object
    ii: object
    cnet: object
    q: object
    iters: list = field(default_factory=list)
    resid: float = 0.0
    seconds: float = 0.0
    kernel_seconds: float = 0.0
    padded: tuple = ()
    images: int = 0
    said: list = field(default_factory=list)

    def infinity(self):
        """Each driven net's capacitance to infinity, farads: its column's sum over all the copper."""
        return self.C.sum(axis=0) + self.other


def live(net: str) -> bool:
    """A net with a name that is not KiCad's name for an unconnected pad."""
    return bool(net) and not net.startswith("unconnected-") and net != "(cut)"


def _pcg(A, M, B, tol: float, maxit: int):
    """Conjugate gradients on several right-hand sides at once (rows of B), preconditioner M: the
    solutions, the iterations each took, the worst residual against its right-hand side."""
    import numpy as np
    X = np.zeros_like(B)
    R = B.copy()
    Z = M(R)
    P = Z.copy()
    rz = (R * Z).sum(axis=1)
    bn = np.linalg.norm(B, axis=1)
    bn[bn == 0] = 1.0
    its = np.zeros(len(B), int)
    rn = np.ones(len(B))
    for it in range(1, maxit + 1):
        AP = A(P)
        den = (P * AP).sum(axis=1)
        alpha = np.where(den > 0, rz / np.where(den > 0, den, 1.0), 0.0)
        X += alpha[:, None] * P
        R -= alpha[:, None] * AP
        rn = np.linalg.norm(R, axis=1) / bn
        its[(its == 0) & (rn < tol)] = it
        if (rn < tol).all():
            break
        Z = M(R)
        rz2 = (R * Z).sum(axis=1)
        beta = np.where(rz > 0, rz2 / np.where(rz > 0, rz, 1.0), 0.0)
        P = Z + beta[:, None] * P
        rz = rz2
    its[its == 0] = it
    return X, its, float(rn.max())


def capacitance(b: C.Board, d: float, nets=None, log=None, er=None, er_from=None, box=None, tol: float = TOL, keep: bool = True,
                er_slab=None) -> Solved:
    """The Maxwell capacitance matrix between the board's nets on the raster pcb.current.raster(b, d)
    gives (the module's docstring: what is solved, the model, how). nets: the nets to drive, default
    every named net; every other piece of copper is a conductor at 0 V. er: the relative permittivity
    of each gap between copper layers top to bottom, or one number for all; default ER_GUESS.
    er_slab: kernel()'s, for its test."""
    import numpy as np
    from scipy import fft
    t0 = time.time()
    say = log or (lambda s: None)
    L, names, g, _ = C.raster(b, d, box)
    z = C.zs(b)
    layers = [l for l in C.stack(b) if l in L]
    if not layers:
        raise ValueError("no copper layer on this board")
    zl = [z[l] - min(z.values()) for l in layers]
    H = max(zl)
    said = []
    if len(layers) == 1:                      # one copper layer: the slab under it
        H, zl = b.board_t, [b.board_t]
        said.append(f"one copper layer: the dielectric is taken as {b.board_t:g} mm under it")
    gaps = max(1, len(layers) - 1)
    if any(zl[m] <= zl[m + 1] for m in range(len(layers) - 1)):
        raise ValueError(f"copper layers at the same height: {dict(zip(layers, zl))}")
    if er is None:
        er, er_from = [ER_GUESS] * gaps, er_from or f"er {ER_GUESS:g} guessed"
    elif isinstance(er, (int, float)):
        er = [float(er)] * gaps
    er = list(er)
    if len(er) != gaps:
        raise ValueError(f"{len(er)} er for {gaps} gaps between copper layers")
    er_from = er_from or "given"
    K = kernel(g.ny, g.nx, d, zl, er, H, er_slab)
    Py, Px = K.shape
    n = K.n
    tk = time.time() - t0
    if K.in_k:
        said.append(f"the gaps' er differ: the slab is solved with er {K.er_slab:.3g} in open space and the difference in k, periodic at twice the raster box")
    lay, jj, ii, cnet = [], [], [], []
    for m, l in enumerate(layers):
        j, i = np.nonzero(L[l] >= 0)
        lay.append(np.full(len(j), m)); jj.append(j); ii.append(i); cnet.append(L[l][j, i])
    lay, jj, ii, cnet = (np.concatenate(v) for v in (lay, jj, ii, cnet))
    flat = (lay * Py + jj) * Px + ii
    nc = len(flat)
    on = set(names[k] for k in np.unique(cnet))
    drive = [x for x in (nets if nets is not None else names) if x in on and (nets is not None or live(x))]
    if not drive:
        raise ValueError("no net with copper to drive")
    idx = {x: k for k, x in enumerate(names)}
    col = np.full(len(names), -1)
    for k, x in enumerate(drive):
        col[idx[x]] = k
    crow = col[cnet]                          # each cell's row in the matrix, -1 other copper

    def through(Kh, Q):
        Z = np.zeros((len(Q), n, Py, Px))
        Z.reshape(len(Q), -1)[:, flat] = Q
        H = fft.rfft2(Z, axes=(-2, -1), workers=WORKERS)
        if n == 1:
            H *= Kh[None, None, :, :, 0, 0]
        else:
            H = np.einsum("yxlm,bmyx->blyx", Kh, H)
        return fft.irfft2(H, s=(Py, Px), axes=(-2, -1), workers=WORKERS).reshape(len(Q), -1)[:, flat]

    A = lambda Q: through(K.G, Q)
    M = lambda Q: through(K.Minv, Q)
    nd = len(drive)
    Cm = np.zeros((nd, nd))
    other = np.zeros(nd)
    q = np.zeros((nd, nc), np.float32) if keep and nd * nc * 4 <= KEEP_MAX else None
    if keep and q is None:
        said.append(f"the solved charge ({nd} nets x {nc} cells) is over {KEEP_MAX >> 30} GB and is not kept: no maps or regions")
    batch = int(max(1, min(16, 150e6 // (n * Py * Px * 8))))
    iters, resid = [], 0.0
    say(f"  {nd} nets, {nc} copper cells on {len(layers)} layers, {d:g} mm; grid {g.nx} x {g.ny} padded to {Px} x {Py}; kernel {tk:.1f} s")
    for s in range(0, nd, batch):
        ks = list(range(s, min(nd, s + batch)))
        B = np.zeros((len(ks), nc))
        for r, k in enumerate(ks):
            B[r, crow == k] = 1.0
        X, its, rn = _pcg(A, M, B, tol, MAXIT)
        resid = max(resid, rn)
        if rn >= tol and not any("did not converge" in s for s in said):
            said.append(f"conjugate gradients did not converge in {MAXIT} iterations (residual {rn:.1e}): the numbers are not to be used")
        iters += [int(v) for v in its]
        for r, k in enumerate(ks):
            x = X[r] * E0
            Cm[:, k] = np.bincount(crow[crow >= 0], weights=x[crow >= 0], minlength=nd)
            other[k] = x[crow < 0].sum()
            if q is not None:
                q[k] = x
        say(f"  solved {ks[-1] + 1} of {nd} nets, {int(its.max())} iterations at most, {time.time() - t0:.0f} s")
    return Solved(drive, Cm, other, L, names, g, layers, z, er, er_from, d, lay, jj, ii, cnet, q, iters, resid,
                  time.time() - t0, tk, (Py, Px), K.images, said)


# ---------------------------------------------------------------- where, and the ranking

def region(sv: Solved, i: int, j: int) -> dict:
    """Where net j's charge is with net i at 1 V (i, j index sv.nets): on the layer that holds most of
    it, the box of the densest cells that hold half of that layer's charge and their centroid, mm in
    the board's own frame; share_on_layer is that layer's part of the whole. None when nothing is there."""
    import numpy as np
    if sv.q is None:
        return None
    sel = sv.cnet == sv.names.index(sv.nets[j])
    m = np.maximum(-sv.q[i][sel].astype(float), 0.0)
    if not len(m) or m.max() <= 0:
        return None
    lay, jj, ii = sv.lay[sel], sv.jj[sel], sv.ii[sel]
    per = np.bincount(lay, weights=m, minlength=len(sv.layers))
    l = int(per.argmax())
    on = np.nonzero(lay == l)[0]
    on = on[np.argsort(-m[on])]
    k = on[:int(np.searchsorted(np.cumsum(m[on]), 0.5 * per[l])) + 1]
    w, jj, ii, g = m[k], jj[k], ii[k], sv.g
    r3 = lambda v: round(float(v), 2)
    return dict(layer=sv.layers[l], centre_mm=[r3((g.X[ii] * w).sum() / w.sum()), r3((g.Y[jj] * w).sum() / w.sum())],
                box_mm=[r3(g.X[ii.min()] - g.d / 2), r3(g.Y[jj.min()] - g.d / 2), r3(g.X[ii.max()] + g.d / 2), r3(g.Y[jj.max()] + g.d / 2)],
                share_on_layer=r3(per[l] / per.sum()))


def cells_apart(sv: Solved, i: int, j: int, where: dict):
    """How many empty cells lie between nets i and j on where's layer inside where's box: 0 (their cells
    touch), 1, or None for two or more. At 0 or 1 the pair's capacitance is the raster's."""
    import numpy as np
    from scipy import ndimage
    g, x = sv.g, where["box_mm"]
    sl = (slice(max(0, int((x[1] - g.y0) / g.d) - 2), int((x[3] - g.y0) / g.d) + 3), slice(max(0, int((x[0] - g.x0) / g.d) - 2), int((x[2] - g.x0) / g.d) + 3))
    a = sv.L[where["layer"]][sl]
    A, B = a == sv.names.index(sv.nets[i]), a == sv.names.index(sv.nets[j])
    for r in (1, 2):
        if (ndimage.binary_dilation(A, structure=np.ones((3, 3), bool), iterations=r) & B).any():
            return r - 1
    return None


def ranked(sv: Solved, ref: str, supplies=(), top: int = 12) -> list:
    """The strongest mutual capacitances between two nets, largest first: neither the reference net, not
    both supplies. Each row: the two nets, pF (the mean of C[a][b] and C[b][a]), that against each net's
    whole capacitance, where the charge sits on each (region()), and cells_apart() there."""
    sup = set(supplies)
    rows = []
    for i, a in enumerate(sv.nets):
        for j in range(i + 1, len(sv.nets)):
            c = sv.nets[j]
            if ref in (a, c) or (a in sup and c in sup):
                continue
            rows.append((-(sv.C[i, j] + sv.C[j, i]) / 2, i, j))
    rows.sort(key=lambda r: -r[0])
    out = []
    for cm, i, j in rows[:top]:
        on_b, on_a = region(sv, i, j), region(sv, j, i)
        out.append(dict(id=f"{sv.nets[i]}~{sv.nets[j]}", a=sv.nets[i], b=sv.nets[j], i=i, j=j, pF=float(f"{cm * 1e12:.4g}"),
                        of_a_whole=round(float(cm / sv.C[i, i]), 4), of_b_whole=round(float(cm / sv.C[j, j]), 4),
                        charge_on_b=on_b, charge_on_a=on_a,
                        cells_apart=cells_apart(sv, i, j, on_b) if on_b and on_a and on_b["layer"] == on_a["layer"] else None))
    return out


def to_ground(sv: Solved, ref: str) -> dict:
    """{net: its mutual capacitance to the reference net, pF}."""
    if ref not in sv.nets:
        return {}
    r = sv.nets.index(ref)
    return {x: float(f"{-(sv.C[r, k] + sv.C[k, r]) / 2 * 1e12:.4g}") for k, x in enumerate(sv.nets) if k != r}


def asymmetry(sv: Solved) -> float:
    """The worst |C[i][j] - C[j][i]| against sqrt(C[i][i] C[j][j]): zero in the physics."""
    import numpy as np
    dg = np.sqrt(np.outer(np.diag(sv.C), np.diag(sv.C)))
    return float((np.abs(sv.C - sv.C.T) / dg).max())


def maps(sv: Solved, pairs: list) -> dict:
    """For each ranked pair, per layer, the charge that 1 V on one net puts on the other, both ways on one
    map (the two nets' cells are different cells): pF per mm2, float32, cell (j, i) at x0 + (i + 0.5) d,
    y0 + (j + 0.5) d. Keys p{n}_{layer}, n the pair's place in `pairs`."""
    import numpy as np
    out = {}
    if sv.q is None:
        return out
    for n, p in enumerate(pairs):
        for a, c in ((p["i"], p["j"]), (p["j"], p["i"])):
            sel = sv.cnet == sv.names.index(sv.nets[c])
            m = np.maximum(-sv.q[a][sel], 0.0) * (1e12 / sv.d ** 2)
            for l, name in enumerate(sv.layers):
                k = sv.lay[sel] == l
                arr = out.setdefault(f"p{n}_{name}", np.zeros((sv.g.ny, sv.g.nx), np.float32))
                arr[sv.jj[sel][k], sv.ii[sel][k]] = m[k]
    return out


# ---------------------------------------------------------------- the report

def _dump(o, ind=0) -> str:
    """JSON with one row a line (coupling.py's): a list of objects keeps each object on its own line."""
    pad = " " * ind
    if isinstance(o, dict) and ind < 3:
        return "{\n" + ",\n".join(f"{pad} {json.dumps(k)}: {_dump(v, ind + 1)}" for k, v in o.items()) + f"\n{pad}}}"
    if isinstance(o, list) and o and all(isinstance(x, dict) for x in o):
        return "[\n" + ",\n".join(f"{pad} {json.dumps(x)}" for x in o) + f"\n{pad}]"
    return json.dumps(o)


def report(sv: Solved, title: str, ref: str, supplies: list, how_supply: str, pairs: list, settings: dict, files: dict) -> dict:
    """The run as numbers an agent can read whole: the settings, every net with its capacitance to the
    reference net and to infinity, the ranked pairs with where they are. The matrix and the maps are in
    the files it names."""
    import numpy as np
    tg, inf = to_ground(sv, ref), sv.infinity()
    cells = np.bincount(sv.cnet, minlength=len(sv.names))
    nets = [dict(net=x, to_ground_pF=tg.get(x), whole_pF=float(f"{sv.C[k, k] * 1e12:.4g}"), to_infinity_pF=float(f"{inf[k] * 1e12:.3g}"),
                 cells=int(cells[sv.names.index(x)]), supply=x in supplies) for k, x in enumerate(sv.nets)]
    return dict(
        tool="pcb.coupling_cap", board=title,
        what="the capacitance between every two copper nets (one net at 1 V, all else at 0 V, the charge solved), and where each is made",
        coordinates="mm, the board file's own frame (x right, y down)",
        units=dict(capacitance="pF", maps="pF per mm2: the charge 1 V on one net puts on the other", lengths="mm"),
        ids="a pair is A~B, the two nets' names",
        settings=settings, files=files,
        solve=dict(nets=len(sv.nets), copper_cells=int(len(sv.cnet)), layers=sv.layers, seconds=round(sv.seconds, 1), kernel_seconds=round(sv.kernel_seconds, 1),
                   cg_tolerance=TOL, cg_worst_residual=float(f"{sv.resid:.2g}"), cg_iterations=dict(most=max(sv.iters), mean=round(sum(sv.iters) / len(sv.iters), 1)),
                   symmetry_worst=float(f"{asymmetry(sv):.2g}"), image_terms=sv.images,
                   reference_net=ref, supplies=supplies, supplies_from=how_supply, said=sv.said),
        pairs=[{k: v for k, v in p.items() if k not in ("i", "j")} for p in pairs],
        pairs_note="mutual capacitance between two nets, neither the reference net, not both supplies; of_a_whole is it against net a's whole "
                   "capacitance (the part of b's voltage a floating a would take); charge_on_b is where a at 1 V puts charge on b: the layer "
                   "with most of it, the box of the densest cells holding half of that, their centroid; cells_apart: 0 or 1 when the two nets' "
                   "copper is that many empty cells apart there, and the pF is then the raster's (a finer raster settles it), null for more",
        nets=nets,
        nets_note="to_ground_pF: mutual capacitance to the reference net; whole_pF: C[i][i]; to_infinity_pF: the column's sum, what is left when "
                  "every conductor is at the same voltage",
        not_modelled=["the board's edge (the dielectric is an infinite slab)", "soldermask", "copper thickness and via barrels",
                      "the parts: their bodies, and the capacitance inside them", "a track narrower than a cell is one cell wide",
                      "copper with no net and unconnected pads are held at 0 V"])


def write(sv: Solved, out: Path, title: str, ref: str, supplies: list, how_supply: str, top: int = 12, more: dict = None) -> dict:
    """The run's three files: out (the report(), read whole), out's .matrix.json (the whole matrix,
    farads) and .maps.npz (maps() of the ranked pairs, with x0, y0, d, ids, layers, unit). Returns the
    report."""
    import numpy as np
    pairs = ranked(sv, ref, supplies, top)
    mfile, zfile = out.with_suffix(".matrix.json"), out.with_suffix(".maps.npz")
    settings = dict(raster_mm=sv.d, er=sv.er, er_from=sv.er_from, layer_heights_mm={l: round(sv.z[l], 4) for l in sv.layers}, above_and_below="air",
                    raster_cells=[sv.g.nx, sv.g.ny], raster_origin_mm=[sv.g.x0, sv.g.y0], padded_cells=[sv.padded[1], sv.padded[0]],
                    padding="the kernel is convolved on the padded grid, at least twice the raster box, so the copper sees no periodic image of itself"
                            + ("" if not any("in k" in s for s in sv.said) else "; the part in k (the gaps' er differ) is periodic at the padded size"),
                    python=sys.executable, **(more or {}))
    D = report(sv, title, ref, supplies, how_supply, pairs, settings, dict(matrix=mfile.name, maps=zfile.name))
    out.write_text(_dump(D) + "\n", encoding="utf-8")
    mfile.write_text(json.dumps(dict(unit="F", what="C[j][i]: the charge on net j with net i at 1 V, all else at 0 V", nets=sv.nets,
                                     C=[[float(f"{v:.6g}") for v in row] for row in sv.C],
                                     other_copper=[float(f"{v:.6g}") for v in sv.other])) + "\n", encoding="utf-8")
    np.savez_compressed(zfile, x0=sv.g.x0, y0=sv.g.y0, d=sv.g.d, ids=np.array([p["id"] for p in pairs]), layers=np.array(sv.layers),
                        unit=np.array("pF/mm2"), **maps(sv, pairs))
    return D


def run(a) -> int:
    if a.proof:
        from . import coupling_cap_proof
        return coupling_cap_proof.run(a)
    if not a.file:
        raise SystemExit("pcb.coupling_cap: which board? python -m pcb.coupling_cap BOARD.kicad_pcb  (--help)")
    bp = Path(a.file)
    b = C.read(bp)
    d = a.grid or 0.2
    er, er_from = dielectric(bp, b)
    from . import coupling as N
    power, circ = (None, None) if a.no_circuit else N.power_line(bp)
    T = N.derive(b, power)
    z = C.zs(b)
    out = Path(a.o) if a.o else bp.with_name(f"coupling-cap-{bp.stem}.json")
    print(f"pcb.coupling_cap {bp.name}: reference {T.ref}; supplies {', '.join(T.supply) or 'none'} ({T.how_supply})")
    print(f"  layers {', '.join(f'{l} {z[l]:.3f}' for l in C.stack(b))} mm above the bottom copper; er {', '.join(f'{x:.3g}' for x in er)} ({er_from}); air above and below")
    sv = capacitance(b, d, log=print, er=er, er_from=er_from)
    for s in sv.said:
        print(f"  {s}")
    D = write(sv, out, bp.stem, T.ref, T.supply, T.how_supply, a.top, dict(circuit_file=str(circ) if circ else None))
    print("  strongest mutual capacitances (neither net the reference, not both supplies):")
    for p in D["pairs"]:
        w = p["charge_on_b"] or p["charge_on_a"]
        at = f"  on {w['layer']} near ({w['centre_mm'][0]}, {w['centre_mm'][1]}) mm" if w else ""
        close = "" if p["cells_apart"] is None else f"   {p['cells_apart']} empty cell{'' if p['cells_apart'] == 1 else 's'} between them: the raster's number"
        print(f"    {p['a']}  x  {p['b']}:  {p['pF']:.3g} pF{at}   ({p['of_a_whole'] * 100:.1f} % of {p['a']}'s whole, {p['of_b_whole'] * 100:.1f} % of {p['b']}'s){close}")
    if any(p["cells_apart"] is not None for p in D["pairs"]):
        print(f"  a pair marked so is closer than two {sv.d:g} mm cells: its pF moves with the raster; --grid {sv.d / 2:g} brings it nearer the board's")
    print(f"  solved in {sv.seconds:.0f} s: {max(sv.iters)} iterations at most, residual {sv.resid:.1e}; symmetry {asymmetry(sv):.1e}")
    print(f"  the numbers: {out} (read this one), {out.with_suffix('.matrix.json').name}, {out.with_suffix('.maps.npz').name}")
    print("next: `python -m pcb.coupling_cap --proof` is the solver against closed forms")
    return 0


def add_args(p) -> None:
    p.add_argument("file", nargs="?")
    p.add_argument("--grid", type=float, metavar="MM", help="the raster's cell; default 0.2 (0.1 for --proof)")
    p.add_argument("--top", type=int, default=12, metavar="N", help="how many pairs to rank; default 12")
    p.add_argument("--no-circuit", action="store_true", help="do not read the circuit file's power line")
    p.add_argument("--proof", action="store_true", help="no board: the solver against closed forms, each error a number")
    p.add_argument("-o", metavar="OUT.json", help="the numbers; default coupling-cap-BOARD.json beside the board (+ .matrix.json, .maps.npz)")


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="python -m pcb.coupling_cap", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_args(p)
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
