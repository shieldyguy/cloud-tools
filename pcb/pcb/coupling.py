# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Every current path on a board against every other, across frequency, and a page to look at.

The question it answers: what on this board talks to what through the copper, where, and (once
someone states a current and a limit) whether a listener hears more than it tolerates. The path
whose current does the talking is the talker; the path that hears it is the listener.

  pcb coupling BOARD --only U3.5,J2.1 --at 20,20k   how much of one path shows on another: the two paths driven (each named by its
                                  end pad, a declared path by its name), at these frequencies. The lines before `next:` are the figure between
                                  them at each frequency: ohms (volts on one per amp in the other), +- the raster's band, and volts where the
                                  stated file gives one of them a current (a current stated as spectral lines gives none here, which
                                  is said). `named_pairs` in the data file. More pads: every two of them
  pcb coupling BOARD                 the page coupling-BOARD.html beside the board, and the numbers behind it (below)
  pcb coupling BOARD --quick         a coarse raster and three frequencies: under a minute, for a look
  pcb coupling BOARD --long          0.1 mm and two points a decade
  pcb coupling BOARD --band audio    20 Hz to 100 kHz (the audio band and the turn from resistive to
                                  inductive); `wide` 20 Hz to 10 MHz (the default); `emi` 100 kHz to 30 MHz
  pcb coupling BOARD --from 1k --to 1M [--points 4]   a band of one's own, points a decade (one when not said)
  pcb coupling BOARD --at 768k,1.536M   these frequencies and no others (a switcher's own frequency and its harmonics)
  pcb coupling BOARD --only U3.5,J2.1    only these paths driven (each named by its end pad; `stated`: the stated file's listeners
                                  and talkers), every other path read against them: what a board of hundreds of paths is asked
  pcb coupling BOARD --cap           also which nets are tied by capacitance, in pF, and where
  pcb coupling BOARD --against OTHER.json    this run beside another run's data file: the same listeners and pairs, ratios
  pcb coupling --compare A.json B.json       two runs' data files side by side, no solve
  pcb coupling BOARD --paths         the circuits and their paths, and every end left out with its reason
  pcb coupling --proof               the solver against closed forms, each error as a number

Two rules it holds. A shape (a slot, a gap) is never a finding; only what it causes is, and it
shows as where a current is seen to go round. And a number is judged only against a limit that
comes from the circuit: the tool invents no current, no impedance and no limit. Whatever is not
stated stays in ohms, pF or mm2 and is said to be not judged; a stated number marked
`placeholder` stays marked on everything it touches.

What a path is. The copper nets are grouped into trees: a supply tree is the supply nets a
two-pad part joins in series (VBUS - diode - +5V); a signal tree is the signal nets a two-pad part
joins (codec pin - 10 uF - 100 R - connector pin). A tree's ends are the pads of every part that
also has a pad on the reference net (a chip's pin beside the chip's ground pin; a two-pad part to
ground, its two pads). A part with no pad on the reference net (an op-amp on split rails, a
transistor) is an end too: its current leaves through its nearest pad on a supply, so its loop
closes through that rail and the rail's capacitors and source. One end is the root, joined to its
own return pad; every other end is a path: the loop from the root along the tree's copper to that
end, through the part, and back to the root. A signal tree's root is its end on the part with the
most pads. A part between a supply and a signal and nothing else (a pull-up, a switch to a rail)
is left open. Each path is a port of one network (pcb.current's system()). A loop the parts do
not show is declared: `path NAME FROM_PAD TO_PAD` in the stated file. The output says which paths
were found and which declared, and names every end that did not become a path, with its reason
(not routed; joined on the board but not on this raster; the only end on its net).

What a run costs. The copper is one network whatever is asked (every bar of every layer: 2.7 million on a
six-layer 108 x 118 mm board at 0.2 mm), built once in half a minute. Each frequency factors the nodes'
matrix once (every entry of it moves with frequency: a bar is R + j w L, a capacitor ESR + 1 / (j w C); 21 to
27 s at each frequency measured, 20 Hz to 3.072 MHz, on a four-layer 108 x 118 mm board at 0.15 mm, 1.8 million
nodes; not measured above that), the next frequency's beside the solve in progress and the first two
together, so the factors of a sweep take the time of one where the solves are longer than a factor. The
run counts the factors' memory with the currents' before it solves and says the figure. Two paths at two frequencies on that board: 94 s (reading the board 7 s, the network 37 s, the
two factors 27 s, the solves 21 s, the page and the files 2 s). A switcher's two loops at 100 kHz and
3.072 MHz: 227 s of solving, 140 block steps at 3.072 MHz at 1 s a step. Then every driven path is a right-hand side: one or two block steps in the audio band, tens
at 100 kHz, 70 to 200 from 768 kHz to 9 MHz on six layers (the preconditioner is each bar's own resistance
and inductance; the bars' mutual inductance, which it leaves out, is most of the system once w L passes R,
and the count then stops rising with frequency: it is set by the board's size in cells). A step keeps the
last two blocks and no more, so the count is not bounded by memory: a switcher's loops at its own
frequency are a few minutes (--at 768k,1.536M --only its loops).
A path that is only read costs nothing: its voltage is its pads' potentials and its filament's flux in the
driven path's currents, and by reciprocity that is also what the read path's amp puts on the driven one.
So --only PAD,PAD drives the paths the question is about and still gives each of them against every path
of the board (listeners.from_paths_not_driven in the data file; two paths that are both not driven have no
figure). With every path driven the currents and maps are 16 bytes a bar a path several times over: a run
that does not fit the machine says so, with the figure, before it solves anything. --limit MINUTES (default
10) is the time one frequency may take: one not solved by then is left out with every higher one, the run
says what its residual had reached, and the rest is written. Every line is printed as it happens.

Where a supply comes from. A supply tree is rooted where it is fed: at a regulator's output (the
part that bridges it to another supply, by its pin's name: VOUT, SW), else at a connector that
brings it onto the board. A source's impedance stands only there: --source-z OHMS,HENRIES is a
regulator's output where none is stated (default 5m,0.3u, a linear regulator's order, marked
assumed wherever it shows), `source PAD OHMS HENRIES` in the stated file states one; a connector
is a stiff source unless stated, what feeds it being off the board. What a source's impedance adds
to a coupling is known apart from the copper's and is never reported as magnetic coupling.

What is solved. Each port driven with 1 A at each frequency, the others open (all the ports of a
frequency at once, one block Krylov solve: ports()): the whole N x N impedance matrix, ohms. On
the diagonal a path's own resistance and reactance (an inductance where the path is inductive; where
capacitors carry it, the reactance and the capacitance it amounts to); off it the transfer
impedance between two paths, volts on the listener per amp in the talker: its real part the copper
the two share (resistive, flat down to DC), its imaginary part w M (magnetic). Each ranked pair
carries where its shared copper is at its own frequency: the layer or layers, the centre, the box,
each layer's share (shared_copper()). Pairs meant to run together (a differential pair, two nets
of one bus, by their names) are kept out of the ranking and listed apart.

The raster. Each track reads the resistance its width and length say whatever its angle to the
raster (stair_factor(): a 0.127 mm track at 45 degrees read 2.3 times its resistance at 0.15 mm
before). A weak transfer term is the small difference of two ground potentials and is what a
coarse raster gets wrong: every figure carries how far the raster can put it off (25 % plus 0.002
of the two paths' own impedance at 0.2 mm, 15 % plus 0.0004 at 0.15 mm, measured against 0.1 mm),
and no verdict is given inside that band of its limit: it reads `too close to call`.

Judged, when someone states it. A file NAME.coupling beside the circuit file (or --stated FILE):
  amps  U1.48 30m band 20 20k placeholder      a current: at every frequency (bare; flagged unbanded),
  amps  U1.48 30m at 1k    amps U1.48 1k:2m 3k:1m    in a band, at one frequency, or as spectral lines
  limit CN2.2 -90dB level 1 band 20 20k        what a listener tolerates in a band; several lines, several bands
  z     CN2.5 10k                              a listener's impedance to the reference net
  volts SAI_SCK 3.3 edge 2n rate 3M            a net's swing and its frequency content (also `at F`, `band LO HI`, lines)
  source U2.2 4.2m 0.3u                        a supply's source      path NAME U1.6 U1.2    a declared path
  source L1.2 30m 0.47u return C8.2            a supply that comes in through a part with no ground pad (a buck's inductor): the source stands between the two pads
  link K1.3 K1.4                               two pads a part joins when it conducts and its footprint does not show: a relay's closed contact, a transistor that is on
  ohms R12.1 R12.2 10                          a series part's resistance; without the line a series part is a plain link
Then each listener is judged band by band, from the solved frequencies inside the band (the band's
ends and every stated frequency inside it are added to the sweep when missing): every stated
talker's largest contribution inside the band, the worst single one, and the sum of all talkers
both as a worst case (magnitudes added) and as a root sum of squares. The verdict (pass, over, too
close to call) is on the worst-case sum, the RSS beside it, so a current split over several pins
counts whole. On a run that drives only some paths (--only), a stated talker or listener that is only
read is judged from what was read on it: its ohms are whole; the raster's band, the source's share and
the shared copper's place are absent for that pair, and the row then reads not judged, with its sum. Two
paths both only read have no figure, and the row names the talker as not summed. Every row says how
many of the stated currents inside its band it sums. With --cap, a stated swing on a net and a stated impedance at the listener turn the
pF between them into volts in the same table and the same verdict; without them it stays pF, not
judged. pcb.coupling_stated has the file's grammar and the judging.

Ground between connectors. For every pair of connectors (and mounting holes tied to the reference
net), the voltage between their reference pads per amp of each path, across frequency: what drives
current onto a cable. The pads are watched, never driven. With stated currents, in volts.

The page opens on the listeners: the stated ones with their verdicts, else the paths that read as
analog by a name, each with what talks into it. Then the board, top and bottom side by side, with
a talker's current in orange and a listener's in blue, at the lowest frequency, one inside the
audio band and the highest; every circuit at once, coloured by family; the copper most paths
share; the strongest pairs between circuits and inside one supply; the ground between connectors;
the nets tied by capacitance; the other run beside this one (--against); the matrix as a heatmap;
every path's R, reactance and loop area. Hover names a pad or a track; the wheel zooms.

The numbers behind the pictures, beside the page. coupling-BOARD.json is small enough to read
whole and is what an agent reads: how to read its flags (judged, not judged, placeholder, unbanded,
assumed-default, coarse), the settings and the raster's error band, every end left out, the
listeners (each stated band with its talkers, sums, verdict and flags; and into each listener, who
talks, at which frequency, how much, resistive or magnetic or the source's, the shared copper
where, the nearest nets by capacitance), the ground between connectors, the sources, every circuit
and path, the ranked pairs with their shared copper, the capacitance pairs, the largest loops as a
small-loop estimate (not judged, and valid only where its note says), the proofs. The full
matrices are in coupling-BOARD.matrix.json and the current maps in coupling-BOARD.maps.npz. An id on
the page (a path is its end pad, a coupling A~B) is the id in the file.

Capacitors. A capacitor from a net to the reference net (a part C<n> whose Value on the board
reads as a capacitance) is in the model as what it is: C, with --esr ohms in series (default
0.02) and the inductance of its own body's strip of copper. It is not an end; the current of
the net's other ends may return through it, as much as its impedance at that frequency allows.
A capacitor between two supplies is the same, a way back between them. A net with one end and
capacitors has that end's path, closed by the capacitors. --no-caps: every capacitor open and an
end. A capacitor in series in a net is a plain link.

Not in the model: capacitive coupling in the current solve (--cap gives it beside), skin effect
(R is the DC sheet's at every frequency), a part's own impedance other than a capacitor's, a
supply's source and a series part's stated ohms, a cable and what it radiates (the ground voltage between connectors is what
drives it).

Reads the board with pcb.current's reader; writes nothing to the board."""
from __future__ import annotations

import base64
import json
import math
import os
import re
import struct
import subprocess
import sys
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from . import current as C

BANDS = {"audio": (20.0, 1e5), "wide": (20.0, 1e7), "emi": (1e5, 3e7)}
K_FULL = 2.0           # 1/mm per amp: the map's full colour (1 A in a 0.5 mm track)
K_DECADES = 3.0        # the map's range below that
TOL = 1e-5             # GMRES true residual: an off-diagonal term is a small part of a solve
JOBS = 4               # threads the products of one block step run in (ports()); the maps too
STEPS = 32             # block steps a block of ports is given room for in memory
STEPS3 = 600           # block steps one cycle of the three-term recurrence may run: it keeps the last two blocks and no basis (ports())
FLOOR = 4.0            # a port's residual is held to the tolerance or to this many times its rounding floor, whichever is larger (ports())
FAC = 16.0             # the residual estimate's first target, over the tolerance: the true residual decides
AHEAD = 1              # frequencies whose nodes' matrix is factored ahead of the solve in progress: the next one and no more (solve())
FACTOR_BYTES = 1200.0  # a node's share of a factor, for the memory count before one exists: 16 bytes x 72 nonzeros, the larger factor measured (partial
                       # pivoting, 3.072 MHz, 1.78 million nodes on four layers; the one kept is 42 a node). An estimate: the fill a node grows with the board


def _ram() -> float:
    try:
        return float(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"))
    except (ValueError, OSError, AttributeError):
        return 16e9


def _gb(x: float) -> str:
    return f"{x / 1e9:.1f} GB" if x >= 1e8 else f"{x / 1e6:.1f} MB"


def _mem() -> float:
    """Bytes the block Krylov basis may take: a quarter of the machine's memory, 2 to 16 GB."""
    try:
        ram = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError, AttributeError):
        ram = 16e9
    return min(16e9, max(2e9, ram / 4))


# ---------------------------------------------------------------- numbers

_SI = {"k": 1e3, "M": 1e6, "G": 1e9, "m": 1e-3, "u": 1e-6, "n": 1e-9}


def num(s: str) -> float:
    """20k, 1M, 30m, 10u, 1e6: a number with an SI suffix; a trailing unit (Hz, A, V) is ignored."""
    m = re.fullmatch(r"([-+]?[0-9.]+(?:e[-+]?\d+)?)([kMGmun]?)(?:Hz|A|V)?", s.strip())
    if not m:
        raise ValueError(f"not a number: {s!r}")
    return float(m.group(1)) * _SI.get(m.group(2), 1.0)


def eng(v: float, unit: str) -> str:
    if v == 0 or not math.isfinite(v):
        return f"0 {unit}"
    for p, s in ((1e9, "G"), (1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n"), (1e-12, "p")):
        if abs(v) >= p:
            return f"{v / p:.3g} {s}{unit}"
    return f"{v:.2e} {unit}"


def freqs_of(lo: float, hi: float, per_decade: float) -> list:
    n = max(1, int(round(math.log10(hi / lo) * per_decade)))
    return [float(f"{lo * (hi / lo) ** (k / n):.3g}") for k in range(n + 1)] if hi > lo else [lo]


# ---------------------------------------------------------------- the paths, from the board

@dataclass
class Path_:
    id: str                 # the end's pad, REF.PAD: unique
    tree: int
    net: str
    pad: str                # the end: current goes into the copper here ...
    gnd: str                # ... and out at this pad of the same part, on the reference net
    root: str               # the tree's root pad
    kind: str               # supply | signal | declared
    shunt: bool             # the end is a two-pad part to the reference net
    how: str = "derived"    # derived from the board | declared in the stated file
    via: str = "ref"        # where its current leaves the part: a pad on the reference net, or on a supply (rail)


@dataclass
class Trees:
    ref: str
    supply: list
    how_supply: str
    trees: list = field(default_factory=list)      # {name, kind, nets, root, root_why, links, series}
    paths: list = field(default_factory=list)
    said: list = field(default_factory=list)
    left: list = field(default_factory=list)       # {id, net, why}: every end that did not become a path
    also: dict = field(default_factory=dict)       # {series, caps}: the series parts and capacitors of nets no circuit here keeps; in the solve all the same
    model: list = None                              # --only: every circuit of the board (trees is then the driven paths' own); their links, series parts and capacitors are in the solve
    read: list = field(default_factory=list)        # --only: the paths that are not driven: read against each driven one, never driven (their .tree indexes model)


def _key(p) -> str:
    return f"{p.ref}.{p.num}"


def _live(net: str) -> bool:
    return bool(net) and not net.startswith("unconnected-")


def _nice(nets) -> str:
    named = sorted(n for n in nets if not n.startswith("Net-("))
    return (named or sorted(nets))[0]


def power_line(board: Path):
    """The circuit file's `power` nets for this board, or None: read as text, so the sidecar parts of
    the file (lines sch does not know) never stop it."""
    try:
        from .cli import circuit_file
        circ = circuit_file(Path(board))
    except Exception:
        circ = None
    if circ is None:
        for d in (Path(board).resolve().parent, Path(board).resolve().parent.parent):
            c = sorted((d / "docs").glob("*.txt")) if (d / "docs").is_dir() else []
            if len(c) == 1:
                circ = c[0]
                break
    if circ is None:
        return None, None
    nets = []
    for line in Path(circ).read_text(encoding="utf-8").splitlines():
        w = line.split("#")[0].split()
        if w and w[0] == "power":
            nets += w[1:]
    return (nets or None), circ


def components(b: C.Board, L: dict, names: list, g: C.Grid, cells: dict) -> dict:
    """Which piece of copper each pad is on: {pad: component}, cells of one net joined to their
    neighbours, layers joined at vias and plated pads. Two pads conduct to each other when equal."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    lays = list(L)
    N = g.nx * g.ny
    base = {l: k * N for k, l in enumerate(lays)}
    r, c = [], []
    for l in lays:
        a = L[l]
        for dj, di in ((0, 1), (1, 0)):
            A, B = a[: g.ny - dj, : g.nx - di], a[dj:, di:]
            j, i = np.nonzero((A >= 0) & (A == B))
            r.append(base[l] + j * g.nx + i); c.append(base[l] + (j + dj) * g.nx + i + di)
    order = C.stack(b)
    for x, y, size, drill, net, *span in b.vias:
        sp = C.spanned(b, span[0] if span else ())
        for la, lb in zip(sp, sp[1:]):
            for j, i, _w in C.via_cells(g, L, names, x, y, net, la, lb):
                r.append(np.array([base[la] + j * g.nx + i])); c.append(np.array([base[lb] + j * g.nx + i]))
    for k, (p, jj, ii) in cells.items():
        if p.plated and len(p.layers) > 1:
            for la, lb in zip(order, order[1:]):
                r.append(base[la] + jj * g.nx + ii); c.append(base[lb] + jj * g.nx + ii)
    r, c = np.concatenate(r), np.concatenate(c)
    G = coo_matrix((np.ones(len(r)), (r, c)), shape=(len(lays) * N,) * 2)
    _, comp = connected_components(G, directed=False)
    out = {}
    for k, (p, jj, ii) in cells.items():
        if len(jj) and p.layers:
            out[k] = int(comp[base[p.layers[0]] + jj[0] * g.nx + ii[0]])
    return out


SOURCE_Z = (0.005, 0.3e-6)   # ohms, henries in series at a supply's root: a linear regulator's order (--source-z, or `source` in NAME.coupling)
ESR = 0.02             # ohms in series with every capacitor: a ceramic's order, not a datasheet's figure (--esr)


def cap_values(b: C.Board) -> dict:
    """{ref: farads} for the board's capacitors: a part named C<number> whose Value reads as a
    capacitance (100nF, 4.7u, 10 uF, 22p)."""
    out = {}
    for ref, v in b.value.items():
        m = re.match(r"\s*([0-9]*\.?[0-9]+)\s*([pnuµμm]?)F?\b", v or "")
        if re.fullmatch(r"C\d+", ref) and m:
            out[ref] = float(m.group(1)) * {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "": 1.0}[m.group(2)]
    return out


CONNECTOR = re.compile(r"^(J|CN|CON|P|X|USB|BT|BAT|TB|H|MH)\d")      # a part that can bring a supply onto the board, by its reference
OUT_PIN = re.compile(r"(^|[^A-Z])(V?OUT\d*|VO\d*|SW\d*|LX\d*)($|[^A-Z0-9])", re.I)      # a regulator's output, by its pin's name


def pin_names(path) -> dict:
    """{REF.PAD: the pin's name} as the board file carries it (pinfunction): how a regulator's output is told from its input."""
    out = {}
    try:
        doc = C.parse(Path(path).read_text(encoding="utf-8"))
    except OSError:
        return out
    for fp in C.find(doc, "footprint"):
        ref = next((p[2] for p in C.find(fp, "property") if p[1] == "Reference"), None)
        for p in C.find(fp, "pad"):
            fn = C.get(p, "pinfunction")
            if ref and fn and len(fn) > 1:
                out[f"{ref}.{p[1]}"] = str(fn[1])
    return out


def on_board(b: C.Board, ka: str, kb: str):
    """Do the board's own tracks join two pads of one net? True or False by geometry alone (a track's end on
    a pad, on another track, on a via), whatever the raster; None when the net has a pour (the raster is
    then the only judge) or the pads are on different nets."""
    pads = {_key(p): p for p in b.pads}
    pa, pb = pads.get(ka), pads.get(kb)
    if pa is None or pb is None or pa.net != pb.net or any(n == pa.net for _, _, n in b.polys):
        return None
    net = pa.net
    items = [("pad", p) for p in b.pads if p.net == net] + [("seg", s) for s in b.segs if s[6] == net] + [("via", v) for v in b.vias if v[4] == net]
    par = list(range(len(items)))
    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i
    def d_seg(px, py, s):
        dx, dy = s[2] - s[0], s[3] - s[1]
        l2 = dx * dx + dy * dy
        t = min(1.0, max(0.0, ((px - s[0]) * dx + (py - s[1]) * dy) / l2)) if l2 else 0.0
        return math.hypot(px - s[0] - t * dx, py - s[1] - t * dy)
    def in_pad(px, py, p, grow):
        a = math.radians(p.rot); c, s = math.cos(a), math.sin(a)
        lx, ly = (px - p.x) * c - (py - p.y) * s, (px - p.x) * s + (py - p.y) * c
        return abs(lx) <= p.w / 2 + grow and abs(ly) <= p.h / 2 + grow
    def touch(a, b_):
        (ka_, x), (kb_, y) = a, b_
        if ka_ > kb_:
            (ka_, x), (kb_, y) = (kb_, y), (ka_, x)
        if ka_ == "pad" and kb_ == "pad":
            return False
        if ka_ == "pad" and kb_ == "seg":
            return y[5] in x.layers and (in_pad(y[0], y[1], x, y[4] / 2) or in_pad(y[2], y[3], x, y[4] / 2) or d_seg(x.x, x.y, y) <= y[4] / 2)
        if ka_ == "pad" and kb_ == "via":
            return bool(set(x.layers) & set(C.spanned(b, y[5] if len(y) > 5 else ()))) and in_pad(y[0], y[1], x, y[2] / 2)
        if ka_ == "seg" and kb_ == "seg":
            r = (x[4] + y[4]) / 2
            return x[5] == y[5] and min(d_seg(x[0], x[1], y), d_seg(x[2], x[3], y), d_seg(y[0], y[1], x), d_seg(y[2], y[3], x)) <= r
        if ka_ == "seg" and kb_ == "via":
            return x[5] in C.spanned(b, y[5] if len(y) > 5 else ()) and d_seg(y[0], y[1], x) <= (x[4] + y[2]) / 2
        return math.hypot(x[0] - y[0], x[1] - y[1]) <= (x[2] + y[2]) / 2          # two vias
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if find(i) != find(j) and touch(items[i], items[j]):
                par[find(i)] = find(j)
    ia = next(i for i, (k, x) in enumerate(items) if k == "pad" and x is pa)
    ib = next(i for i, (k, x) in enumerate(items) if k == "pad" and x is pb)
    return find(ia) == find(ib)


def derive(b: C.Board, power=None, comp=None, roots=None, caps=None, root_pads=(), declared=(), feeds=None, links=()) -> Trees:
    """The board's current paths (the module's docstring: trees, ends, a root, one path per other end).
    power: the supply nets when a circuit file names them; comp: {pad: copper piece}, so a path whose
    copper is not whole (an unrouted net) is named and left out, not solved; roots: {net: REF.PAD};
    root_pads: pads the stated file says are sources (a tree with one as an end is rooted there).
    caps: {ref: farads} (cap_values()). A capacitor from a net to the reference net is then no end:
    it is a link the current may return through (tree["caps"]), its impedance set per frequency by
    solve(); so is a capacitor between two supplies. A net whose only end is one part's pad, with
    capacitors, has one path: that pad's, closed by the capacitors alone (no root link). Without caps
    every two-pad part to ground is an end. declared: [(name, from pad, to pad)], paths the stated file
    gives outright. feeds: {pad: return pad}, where the stated file says a supply comes in at a pad of a
    part with no pad on the reference net (`source PAD R L return PAD2`): that pad is then an end, its
    return the pad named, and the supply is rooted there. links: [(pad, pad)], pads the stated file says a
    part joins when it conducts (`link`: a relay's contact, a transistor that is on): a series part with
    no part. Every end that did not become a path is in
    T.left with its reason."""
    roots = roots or {}
    feeds = feeds or {}
    for a_, r_ in feeds.items():
        for k in (a_, r_):
            if not any(_key(p) == k for p in b.pads):
                raise SystemExit(f"pcb coupling: the stated file's source at {a_} (return {r_}) names {k}, which is not a pad of this board")
    caps = caps or {}
    pinfn = getattr(b, "pinfn", None) or {}
    area = {}
    for lay, pts, net in b.polys:
        a = 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
            a += x0 * y1 - x1 * y0
        area[net] = area.get(net, 0.0) + abs(a) / 2
    pads = [p for p in b.pads if _live(p.net) and p.layers]
    count = {}
    for p in pads:
        count[p.net] = count.get(p.net, 0) + 1
    ref = max(area, key=area.get) if area else max(count, key=count.get)
    by_ref = {}
    for p in b.pads:
        by_ref.setdefault(p.ref, []).append(p)
    npads = {r: len({q.num for q in ps}) for r, ps in by_ref.items()}
    two = {r: ps for r, ps in by_ref.items() if npads[r] == 2 and len(ps) == 2}
    if power:
        supply = [n for n in power if n != ref and n in count]
        how = "the circuit file's power line"
    else:
        shunts = {}
        for r, (p, q) in two.items():
            for u, v in ((p, q), (q, p)):
                if u.net == ref and _live(v.net) and v.net != ref:
                    shunts[v.net] = shunts.get(v.net, 0) + 1
        supply = sorted(n for n, k in shunts.items() if k >= 2)
        how = "no circuit file: a net with two or more two-pad parts to the reference net is taken as a supply"
    T = Trees(ref, supply, how)
    sup = set(supply)
    # union the nets a two-pad part joins in series, supply with supply and signal with signal
    parent = {n: n for n in count if n != ref}
    def find(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n
    series, pulls, railcaps = {}, 0, []
    series_net = {}                                # a series part's first net: which circuit it is listed with
    for r, (p, q) in sorted(two.items()):
        if not (_live(p.net) and _live(q.net)) or ref in (p.net, q.net) or p.net == q.net:
            continue
        if (p.net in sup) != (q.net in sup):
            pulls += 1
            continue
        if r in caps and p.net in sup:                 # a capacitor between two supplies: a way back for current, not one supply
            railcaps.append((_key(p), _key(q), caps[r]))
            continue
        parent[find(p.net)] = find(q.net)
        series.setdefault(r, (_key(p), _key(q))); series_net[r] = p.net
    bykey = {_key(p): p for p in b.pads}
    said_links = []                                # the stated file's links: every one in the solve; one circuit where both nets are of a kind
    for a_, b_ in links:
        for k in (a_, b_):
            if k not in bykey or not bykey[k].layers or not _live(bykey[k].net):
                raise SystemExit(f"pcb coupling: the stated file's `link {a_} {b_}` names {k}, which is not a pad with a net on this board")
        p, q = bykey[a_], bykey[b_]
        said_links.append((a_, b_))
        if ref not in (p.net, q.net) and p.net != q.net and (p.net in sup) == (q.net in sup):
            parent[find(p.net)] = find(q.net)
            series[f"link {a_} {b_}"] = (a_, b_); series_net[f"link {a_} {b_}"] = p.net
    groups = {}
    for n in parent:
        groups.setdefault(find(n), []).append(n)
    def back(ps, p):
        """Where an end's current leaves its part: the part's nearest pad on the reference net; a part with
        none (an op-amp on split rails, a transistor), its nearest pad on a supply other than the end's own."""
        for want in (lambda q: q.net == ref, lambda q: q.net in sup and q.net != p.net):
            g_ = [q for q in ps if want(q) and _key(q) != _key(p)]
            if g_:
                return min(g_, key=lambda q: math.hypot(q.x - p.x, q.y - p.y))
        return None
    netof = {_key(p): p.net for p in pads}
    cands, pulled = [], set()
    for rootnet in sorted(groups, key=lambda n: (_nice(groups[n]) not in sup, _nice(groups[n]))):
        nets = set(groups[rootnet])
        kind = "supply" if nets & sup else "signal"
        ends = {}                                   # pad -> (return pad, part, shunt, "ref" | "rail")
        tcaps = []                                  # (pad, ground pad, farads): the net's capacitors to the reference net
        for p in pads:
            if p.net not in nets or _key(p) in ends:
                continue
            ps = by_ref[p.ref]
            if _key(p) in feeds:                    # said to be where the supply comes in: an end, its return the pad named
                ends[_key(p)] = (feeds[_key(p)], p.ref, False, "ref")
            elif p.ref in two:
                other = next(q for q in ps if q is not p)
                if other.net == ref and p.ref in caps:
                    if comp is None or (_key(p) in comp and _key(other) in comp):
                        tcaps.append((_key(p), _key(other), caps[p.ref]))
                elif other.net == ref:
                    ends[_key(p)] = (_key(other), p.ref, True, "ref")
            elif npads[p.ref] >= 3:
                live_ = {q.net for q in ps if _live(q.net)}
                if ref not in live_ and len(live_) == 2 and len(live_ & sup) == 1:      # a switch or a network from a signal to a supply: a pull-up with more pads
                    if p.net not in sup:
                        pulled.add(p.ref)
                    continue
                gq = back(ps, p)
                if gq is not None:
                    ends[_key(p)] = (_key(gq), p.ref, False, "ref" if gq.net == ref else "rail")
        name = "/".join(sorted(nets & sup)) if kind == "supply" else _nice(nets)
        ser = [series[r] for r in sorted(series) if series_net[r] in nets]
        cands.append(dict(name=name, kind=kind, nets=nets, ends=ends, tcaps=tcaps, ser=ser))
    if pulls or pulled:
        T.said.append(f"{pulls + len(pulled)} parts between a supply and a signal net and nothing else (pull-ups, a switch to a rail) left open")
    for c in cands:                                 # each tree's root
        ends, kind, nets = c["ends"], c["kind"], c["nets"]
        c["root"] = None
        if not ends:
            continue
        chips = sorted({v[1] for v in ends.values() if not v[2]}) or sorted({v[1] for v in ends.values()})
        said = next((roots[n] for n in nets if n in roots), None) or next((k for k in sorted(ends) if k in root_pads), None)
        fed = ""
        if said and said in ends:
            rpart, why = ends[said][1], "said (--root, or a source line in the stated file)"
            fed = "stated"
        elif kind == "supply":
            bridge = [r for r in chips if not CONNECTOR.match(r) and any(q.net in sup and q.net not in nets for q in by_ref[r])]
            outs = [r for r in bridge if any(OUT_PIN.search(pinfn.get(k, "")) for k, v in ends.items() if v[1] == r)]
            ins = [r for r in bridge if r not in outs and any(pinfn.get(k) for k, v in ends.items() if v[1] == r)]
            conn = sorted((r for r in {v[1] for v in ends.values()} if CONNECTOR.match(r)), key=lambda r: (-sum(1 for v in ends.values() if v[1] == r), r))
            def other_side_has_connector(r):
                return any(CONNECTOR.match(v[1]) for c2 in cands if c2 is not c and c2["kind"] == "supply" and c2["nets"] & {q.net for q in by_ref[r]}
                           for v in c2["ends"].values())
            more = f" ({', '.join(conn[1:])} could as well: --root, or a source line in the stated file, says)" if len(conn) > 1 else ""
            if len(outs) == 1:
                rpart, why, fed = outs[0], "a regulator's output (its pin's name)", "regulator"
            elif conn and (not bridge or all(r in ins for r in bridge) or not any(other_side_has_connector(r) for r in bridge)):
                rpart, why, fed = conn[0], "a connector brings this supply onto the board" + more, "connector"
            elif len(bridge) == 1 and not conn:
                rpart, why, fed = bridge[0], "the part that bridges this supply to another, taken as its regulator", "regulator"
            else:
                rpart = bridge[0] if len(bridge) == 1 else max(chips, key=lambda r: (npads[r], r))
                why, fed = "nothing says where this supply comes from (--root, or a source line in the stated file, says): rooted at " + \
                           ("the part that bridges it to another supply" if len(bridge) == 1 else "the part with the most pads"), "unknown"
        else:
            rpart = max(chips, key=lambda r: (npads[r], r))
            why = "the end on the part with the most pads"
        c.update(root=rpart, why=why, fed=fed)
    # the copper pieces as the parts join them. A series part and a capacitor are on the board whatever
    # becomes of their circuit, so they join always and are always in the solve (T.also carries the ones
    # no circuit below keeps). A root's link is in the solve only when its circuit has a path, so it joins
    # only then: a circuit that ends with no path gives its link back, and the paths are found again
    # without it, until nothing changes (build(), below).
    link = {}
    def lfind(x):
        link.setdefault(x, x)
        while link[x] != x:
            link[x] = link[link[x]]; x = link[x]
        return x
    def join(a_, b_):
        if comp is not None and a_ in comp and b_ in comp:
            link[lfind(comp[a_])] = lfind(comp[b_])
    def rejoin(rooted):
        link.clear()
        for c in cands:
            for a_, b_ in c["ser"]:
                join(a_, b_)
            for a_, g_, _ in c["tcaps"]:
                join(a_, g_)
        for a_, b_, _ in railcaps:
            join(a_, b_)
        for a_, b_ in said_links:
            join(a_, b_)
        for ci in rooted:
            c = cands[ci]
            for k, v in c["ends"].items():
                if v[1] == c["root"]:
                    join(k, v[0])
    def closes(a_, b_):
        return comp is None or (a_ in comp and b_ in comp and lfind(comp[a_]) == lfind(comp[b_]))
    def reaches(k, r0, ser):
        return comp is None or (k in comp and r0 in comp and (comp[k] == comp[r0] or _chain_ok(comp, k, r0, ser)))
    def why_not(k, r0):
        if comp is not None and k not in comp:
            return "its pad is off the raster"
        ob = on_board(b, k, r0)
        d_ = getattr(b, "raster_d", None)
        if ob is True:
            return f"the board's tracks join it to {r0} but the raster does not" + (f" ({d_:g} mm)" if d_ else "") + ": two nets closer than a cell; a finer --grid"
        if ob is False:
            return f"not routed: no copper joins it to {r0} on the board"
        return f"its copper does not reach {r0} on this raster (not routed, or an island of the pour)"
    def not_closed(gk, g0):
        """Why an end's return pad is not joined to the root's: said by what its net has."""
        n_ = netof.get(gk, "")
        if n_ in sup and n_ != ref:
            return (f"its return pad {gk} is on {n_}, and nothing in the model joins {n_} to the root's return ({g0}): no capacitor from it to {ref} "
                    f"or to another supply, and no circuit with a path is rooted on it (a source: `source PAD OHMS HENRIES` in the stated file, or --root {n_}=REF.PAD)")
        return f"its return pad {gk} is not joined to the root's ({g0}) by copper or a part on this raster"
    def build(rooted):
        """The circuits and paths with these candidates' root links in the model: (trees, paths, left, the candidates that have a path)."""
        trees, paths, lefts, has = [], [], [], set()
        def left(k, why):
            lefts.append(dict(id=k, net=netof.get(k, ""), why=why))
        for ci, c in enumerate(cands):
            ends, kind, nets, tcaps, ser, name = c["ends"], c["kind"], c["nets"], c["tcaps"], c["ser"], c["name"]
            ti = len(trees)
            if len(ends) == 1 and tcaps:                # one end and capacitors: the end's own path, the capacitors its return
                k = next(iter(ends))
                near = [q for q in tcaps if reaches(q[0], k, ser) and closes(q[1], ends[k][0])]
                if not near:
                    left(k, "its net's capacitors are not joined to it in copper on this raster")
                    continue
                trees.append(dict(name=name, kind=kind, nets=sorted(nets), root=near[0][0], root_part=near[0][0].split(".")[0], fed="",
                                  root_why="one end only: its current returns through the net's capacitors", links=[], series=ser, caps=near, paths=[k]))
                paths.append(Path_(k, ti, netof[k], k, ends[k][0], near[0][0], kind, False, via=ends[k][3]))
                continue
            if len(ends) < 2:
                for k in ends:
                    left(k, "the only end on its net (no other part there has a pad on the reference net or a supply): no loop to close")
                continue
            rpart = c["root"]
            rpads = sorted(k for k, v in ends.items() if v[1] == rpart)
            if comp is not None:
                rpads = [k for k in rpads if k in comp and ends[k][0] in comp] or rpads
            links = [(ends[k][0], k) for k in rpads]
            r0, g0 = rpads[0], links[0][0]
            tree = dict(name=name, kind=kind, nets=sorted(nets), root=r0, root_part=rpart, root_why=c["why"], fed=c["fed"], links=links, series=ser, paths=[],
                        caps=[q for q in tcaps if reaches(q[0], r0, ser) and closes(q[1], g0)])
            for k in sorted(ends, key=lambda k: (ends[k][1], k)):
                if ends[k][1] == rpart:
                    continue
                if not reaches(k, r0, ser):
                    left(k, why_not(k, r0))
                    continue
                if ci not in rooted or not closes(ends[k][0], g0):
                    left(k, not_closed(ends[k][0], g0))
                    continue
                paths.append(Path_(k, ti, netof[k], k, ends[k][0], r0, kind, ends[k][2], via=ends[k][3]))
                tree["paths"].append(k)
            if tree["paths"]:
                trees.append(tree); has.add(ci)
        return trees, paths, lefts, has
    rooted = {ci for ci, c in enumerate(cands) if c["root"] and len(c["ends"]) >= 2}
    while True:
        rejoin(rooted)
        T.trees, T.paths, T.left, has = build(rooted)
        if rooted <= has:
            break
        rooted &= has
    on_tree = {frozenset(ab) for t in T.trees for ab in list(t["series"]) + [q[:2] for q in t["caps"]]}
    T.also = dict(series=[ab for ab in [ab for c in cands for ab in c["ser"]] + said_links if frozenset(ab) not in on_tree and (comp is None or (ab[0] in comp and ab[1] in comp))],
                  caps=[q for c in cands for q in c["tcaps"] if frozenset(q[:2]) not in on_tree])
    for a_, b_, f_ in railcaps:                    # a capacitor between two supplies rides on the first one's tree
        t = next((t for t in T.trees if netof.get(a_) in t["nets"]), None) or next((t for t in T.trees if netof.get(b_) in t["nets"]), None)
        if comp is not None and not (a_ in comp and b_ in comp):
            continue
        (t["caps"] if t is not None else T.also["caps"]).append((a_, b_, f_))
    allp = {_key(p): p for p in b.pads}
    for name, a_, b_ in declared:
        for k in (a_, b_):
            if k not in allp or (comp is not None and k not in comp):
                raise SystemExit(f"pcb coupling: the declared path {name} names {k}, which is not a pad with copper on this board")
        if any(p.id == name for p in T.paths):
            raise SystemExit(f"pcb coupling: the declared path {name} has the name of a path the board already gives")
        if not closes(a_, b_):
            raise SystemExit(f"pcb coupling: the declared path {name} does not close: no copper or part joins {a_} ({allp[a_].net}) to {b_} ({allp[b_].net})")
        ti = len(T.trees)
        T.trees.append(dict(name=name, kind="declared", nets=sorted({allp[a_].net, allp[b_].net}), root=a_, root_part=a_.split(".")[0], fed="",
                            root_why="declared in the stated file", links=[], series=[], caps=[], paths=[name]))
        T.paths.append(Path_(name, ti, allp[a_].net, a_, b_, a_, "declared", False, how="declared", via="ref" if allp[b_].net == ref else "rail"))
    if T.left:
        T.said.append(f"{len(T.left)} ends left out, each with its reason: " + "; ".join(f"{x['id']} ({x['net']}): {x['why']}" for x in T.left))
    return T


def narrowed(T: Trees, ids) -> Trees:
    """T with only the paths named driven (--only): its circuits are those paths' own, renumbered; every
    circuit of the board stays in the solve (model), and every other path is read against the driven
    ones (read), so a driven path's row of the matrix is whole."""
    from dataclasses import replace
    ids = set(ids)
    keep = [p for p in T.paths if p.id in ids]
    used = sorted({p.tree for p in keep})
    new = {old: k for k, old in enumerate(used)}
    N = Trees(T.ref, T.supply, T.how_supply, trees=[dict(T.trees[o], paths=[k for k in T.trees[o]["paths"] if k in ids]) for o in used],
              paths=[replace(p, tree=new[p.tree]) for p in keep], said=list(T.said), left=list(T.left), also=T.also)
    N.model = T.trees
    N.read = [p for p in T.paths if p.id not in ids]
    return N


def _chain_ok(comp: dict, a: str, b: str, series: list) -> bool:
    """a's copper reaches b's through the tree's series parts."""
    seen, todo = {comp[a]}, [comp[a]]
    while todo:
        c = todo.pop()
        for u, v in series:
            for s, t in ((u, v), (v, u)):
                if s in comp and t in comp and comp[s] == c and comp[t] not in seen:
                    seen.add(comp[t]); todo.append(comp[t])
    return comp[b] in seen


# ---------------------------------------------------------------- the solve

@dataclass
class Solved:
    T: Trees
    freqs: list
    Z: object                # [f, i, j] complex ohms: volts at port i per amp into port j
    K: dict                  # (f index, path index) -> {layer: |K| per cell, 1/mm per amp, float32}; the picture frequencies only
    pic_f: list              # indices into freqs that have maps
    area: object             # [f, i] |magnetic moment| per amp, mm^2: the loop's area as a far field sees it (moments())
    g: object
    L: dict
    names: list
    resid: float
    its: int
    seconds: float
    d: float
    skipped: list
    Zsrc: object = None      # [f, i, j]: the share of Z that is the supplies' source impedances, not copper
    regions: dict = field(default_factory=dict)     # (f index, i, j), i < j -> where the two paths share copper at that frequency
    watch: list = field(default_factory=list)       # [(name, pad a, pad b)]: pairs of pads whose voltage is read, never driven
    G: object = None         # [f, watch, path]: volts between a watched pair of pads per amp in each path
    unsolved: list = field(default_factory=list)    # [{hz, why, ...}]: the frequencies asked for and not solved inside --limit; they are in no array here
    heard: object = None     # --only: [f, read path, driven path] complex ohms: volts on a path that is not driven per amp in a driven one (and, by reciprocity, the other way)


class Unsolved(Exception):
    """A frequency the block solve did not finish inside its time: what it reached, for the run to say."""
    def __init__(self, f, resid, steps, seconds, tol):
        super().__init__(f"{C._fl(f)}: not solved in {seconds:.0f} s: the true residual is {resid:.1e} after {steps} block steps, wanted {tol:.0e}")
        self.f, self.resid, self.steps, self.seconds = f, resid, steps, seconds


def ports(S, fs, tol: float = TOL, jobs: int = None, mem: float = None, log=None, x0=None, three: bool = True, drive=None, until: float = None) -> dict:
    """The ports of the network S driven with 1 A at fs's frequency (fs = S.at(f)), all at once: Z, the
    matrix (volts at the row's port per amp into the column's); X[k], the bar currents of drive k;
    resid, the worst true residual; it, the operator products spent; steps, the block steps.

    drive: the ports that are driven, as indices into S.sources (default all of them). Every port is
    read, driven or not: Z has a row for each of S.sources and a column for each driven one, in
    `drive`'s order. A port that is only read costs no solve and no vector the size of the board: its
    voltage is its two pads' potentials and its filament's flux in the driven port's currents. By
    reciprocity the row of a driven port against every other is then known too (Z_ij = Z_ji), which is
    how a question about a few paths is answered without driving the rest.

    until: a time (time.time()'s clock) past which the solve stops where it is. A block that has not
    reached the tolerance by then raises Unsolved with what it reached; no number is given for it.

    The system, its preconditioner (Z cut to its diagonal fs.Dd, factored once: fs.lu), the
    single-precision M I product that steers and the double true residual that decides are
    pcb.current's own (_at()): a port's answer is the one its single solve there stops at, to the
    tolerance. What differs is the Krylov method. The N right-hand sides share the operator, so they
    are solved as one block: a step applies the operator to N vectors, one per port (in `jobs`
    threads), and every port's answer is taken from the space all of them built, which is why a
    block step count is under half a single solve's iteration count.

    And the block is not orthogonalised against its whole past. With x = c1 + z, z and every
    residual carry no net current into any node (A^T z = 0), and on those vectors the preconditioned
    operator T is symmetric in the bilinear form x^T Dd y (Z, Dd and the preconditioner are complex
    symmetric: reciprocity). So a new block needs clearing of the last two only, the share of the
    one before known from the step before (block Lanczos, three terms), and the dense work of a step
    does not grow with the step count. Nor does the memory: the least-squares problem's triangular factor
    is block banded (three blocks a column), so the answer is added up as the steps go from the last two
    direction blocks (the basis times the factor's inverse, as in QMR) and no older block is kept; a cycle
    runs STEPS3 steps before it restarts, not as many as fit the machine. (Kept whole, a block of five
    ports on 4.7 million bars had 38 steps a cycle in 16 GB; above 100 kHz a solve needs 70 to 200.)
    The basis is then not orthonormal, so the small least-squares
    problem gives a quasi-minimal residual and its estimate is only a guide: every candidate is put
    to the true residual in double, as in pcb.current, and a cycle that stalls goes on from the
    candidate's double residual. Should a block's own form Q Dd Q^T turn singular (the recurrence's
    breakdown) or a cycle make no headway, the block goes on as block GMRES (three=False: every
    block cleared of all the others, Hermitian, twice when a direction is nearly lost).

    A block's rows are made orthonormal among themselves by Cholesky of their Gram matrix, Householder
    when a port's vector falls into the others' span; the small least-squares problem is kept
    triangular by QR of each new block column. Block GMRES keeps its basis whole, in double, to add up the
    answer from (in single it left a floor on the true residual near 1e-6). `mem` bounds that basis (bytes; default _mem()): more ports than fit with room
    for STEPS steps go in several blocks. x0: currents to start from (any that carry each port's amp,
    such as the last frequency's); default c1, the diagonal's answer.

    A port's voltage is its pads' potentials plus j w times its filament's flux: b_src[j] . I from the
    bars (the product that gave the bars the filament's field, read the other way: M is symmetric)
    and E0 from the filaments."""
    import numpy as np
    from scipy.linalg import qr, lstsq, solve_triangular, cholesky, blas
    from concurrent.futures import ThreadPoolExecutor
    w, Dd, lu = fs.w, fs.Dd, fs.lu
    A, At, Lmul, Lcen = S.A, S.At, S.Lmul, S.Lcen
    dr = list(range(len(S.sources))) if drive is None else [int(k) for k in drive]
    n, ne = len(dr), S.ne
    c64 = np.complex64
    eps = np.finfo(float).eps
    ex = ThreadPoolExecutor(max(1, min(jobs or JOBS, n, os.cpu_count() or 1)))
    def each(fn, k):
        return list(ex.map(fn, range(k)))
    def pre(r1, r2=None):
        """The block solve with Z cut to its diagonal: (I, V) with Dd I - A V = r1, A^T I = r2 (None: 0)."""
        t = At @ (r1 / Dd)
        y = lu.solve(-t if r2 is None else r2 - t)
        return (r1 + A @ y) / Dd, y
    def emf(I):
        """j w (M - Lself) I: every bar's drop from the others' currents."""
        return 1j * w * (Lmul(I) - Lcen * I)
    def step(v):
        """T on one vector, the preconditioned system less the identity, its M I product in single."""
        return pre(1j * w * (Lmul(v.astype(c64)).astype(complex) - Lcen * v))[0]
    def orth(W, B, strict=False):
        """The rows of W made orthonormal: (Q, R, spare) with W.T = Q.T @ R, R upper triangular; B is a
        spare block the result may be written in, and the one not used comes back. Cholesky of the rows'
        Gram matrix; again when the first pass leaves more than 1e-11 of one row in another (always, when
        strict); Householder when the rows are dependent past what Cholesky takes."""
        Rs = None
        for _ in range(2):
            Gm = blas.zherk(1.0, W.T, trans=2)
            ev = np.linalg.eigvalsh(Gm, UPLO="U")
            ok = bool(np.isfinite(ev).all() and ev[0] > 1e-12 * ev[-1])
            if ok:
                try:
                    R1 = cholesky(Gm, lower=False)
                except np.linalg.LinAlgError:
                    ok = False
            if not ok:
                Qm, R1 = qr(W.T, mode="economic")
                return np.ascontiguousarray(Qm.T), (R1 if Rs is None else R1 @ Rs), B
            B = blas.zgemm(1.0, W.T, solve_triangular(R1, np.eye(len(R1)), lower=False), beta=0.0, c=B.T, overwrite_c=1).T
            W, B = B, W
            Rs = R1 if Rs is None else R1 @ Rs
            if not strict and ev[0] > 1e-5 * ev[-1]:
                break
        return W, Rs, B
    sqD = np.sqrt(Dd)
    def form(Qr, B):
        """Q Dd Q^T, a block's own bilinear form (complex symmetric), by way of the spare block."""
        np.multiply(Qr, sqD, out=B)
        U = blas.zsyrk(1.0, B.T, trans=1)
        return U + np.triu(U, 1).T
    if getattr(S, "absA", None) is None:
        S.absA, S.absAt = abs(A).tocsr(), abs(At).tocsr()
    absA, absAt, aDd = S.absA, S.absAt, np.abs(Dd)
    Bs = np.array(each(lambda c: S.b_src[dr[c]], n))               # the driven ports' fields on every bar; a read port has none
    E0 = np.array([S.e0_of(k) for k in dr]).T                      # [every source, driven]: filament in filament's field
    mem = mem or _mem()
    nb = max(1, math.ceil(n / max(1, int(mem // (16 * ne * (STEPS + 4))))))
    size = math.ceil(n / nb)
    Z = np.zeros((len(S.sources), n), complex)
    X = np.empty((n, ne), complex)
    worst, its, nsteps = 0.0, 0, 0
    pin = np.array([S.pos[S.pnode[a_]] for a_, _ in S.sources]); pout = np.array([S.pos[S.pnode[b_]] for _, b_ in S.sources])
    t_start = time.time()
    said, done = [time.time()], [0]                                # a line a minute while a block is solved; the steps of its cycles before this one

    def block(ks, three):
        p = len(ks)
        R2 = [S.rhs2_unit[dr[k]] for k in ks]
        C1 = np.empty((p, ne), complex); C2 = [None] * p
        bn = np.empty(p)
        def first(c):
            b1 = -1j * w * Bs[ks[c]]
            C1[c], C2[c] = pre(b1, R2[c])
            bn[c] = math.hypot(np.linalg.norm(b1), np.linalg.norm(R2[c]))
        each(first, p)
        cn = np.hypot(np.linalg.norm(C1, axis=1), [np.linalg.norm(c) for c in C2])
        mmax = max(2, int(mem // (16 * ne * p)) - 4)
        raw = {}
        def check(Xc):
            """Each port's true residual (double) at a candidate, its potentials, and the preconditioned
            residual a new cycle goes on from (A^T of it is 0: the candidate carries the port's amp).
            The residual is given against the larger of the tolerance and the port's own rounding floor
            (scaled so that the tolerance is still the mark): raw[c] keeps both as they are."""
            def one(c):
                xc = Xc[c]
                e = emf(xc)
                Ie, y = pre(e)
                V = C2[c] - y
                r1 = -1j * w * Bs[ks[c]] - (Dd * xc + e - A @ V); r2 = R2[c] - At @ xc
                res = float(math.hypot(np.linalg.norm(r1), np.linalg.norm(r2)) / bn[c])
                # what double precision resolves of this port: a bar's current is its two potentials' difference
                # over its impedance, and where the potentials are large against that difference (a loop that
                # closes only through a small capacitor at a low frequency stands its net at megavolts per amp)
                # the difference is rounded: eps (|V_a| + |V_b|) / |Z_bar| amps a bar, summed at the nodes
                fl = FLOOR * eps * float(np.linalg.norm(absAt @ ((absA @ np.abs(V)) / aDd))) / bn[c]
                raw[c] = (res, fl)
                return V, res * tol / max(tol, fl) if np.isfinite(res) else res, C1[c] - xc - Ie
            out = each(one, p)
            return [o[0] for o in out], np.array([o[1] for o in out]), np.array([o[2] for o in out])
        def cycle(X0, R0, ptol, three):
            """One cycle on (1 + T) X = C1 from X0 (its residual R0), until every port's true residual
            passes ("ok"), the true residual stops falling (the single product's floor: "stall"), the
            basis is full ("full") or the three-term recurrence breaks down ("broke").
            (X, potentials, residuals, R, steps, how it ended)."""
            Bf = np.empty((p, ne), complex)
            Qr, S0, Bf = orth(R0, Bf, strict=not three)
            Q = [Qr]                                              # the basis, a block a step (three terms: the last two blocks only)
            Dl = [None, form(Qr, Bf)] if three else None          # the last two blocks' own bilinear forms
            Rl = None
            cols, Om = [], []                                     # the triangular factor's block columns; the rotations
            mm = max(mmax, STEPS3) if three else mmax             # three terms keep no basis: a cycle is as long as it needs
            G = np.zeros(((mm + 1) * p, p), complex); G[:p] = S0
            last_over = math.inf
            Xr = X0.copy() if three else None                     # three terms: the answer, added to at every step
            P1 = P2 = None                                        # and the last two direction blocks it is added from
            for j in range(mm):
                K = (j + 1) * p
                W = np.empty((p, ne), complex)
                def one(c):
                    W[c] = step(Q[j][c])
                each(one, p)
                Hc = np.zeros((K, p), complex)                    # [basis vector, port]
                broke = False
                if three:
                    if j:                                         # the block before: its share is known, T being symmetric in the form
                        c_ = np.linalg.solve(Dl[0], Rl.T @ Dl[1])
                        W = blas.zgemm(-1.0, Q[j - 1].T, c_, beta=1.0, c=W.T, overwrite_c=1).T
                        Hc[(j - 1) * p: j * p] = c_
                    np.multiply(W, Dd, out=Bf)
                    c_ = np.linalg.solve(Dl[1], Q[j] @ Bf.T)
                    W = blas.zgemm(-1.0, Q[j].T, c_, beta=1.0, c=W.T, overwrite_c=1).T
                    Hc[j * p: K] = c_
                    Qr, R, Bf = orth(W, Bf)
                    Dl = [Dl[1], form(Qr, Bf)]
                    Rl = R
                    sv_ = np.linalg.svd(Dl[1], compute_uv=False)
                    big = float(sv_[0]) if p > 4 else float(((np.abs(Qr) ** 2) @ np.abs(Dd)).max())
                    broke = not np.isfinite(sv_).all() or sv_[-1] < 1e-8 * big
                else:
                    h0 = float(np.linalg.norm(W, axis=1).max())
                    for i, Qi in enumerate(Q):
                        Hc[i * p: (i + 1) * p] = np.conj(Qi @ np.conj(W).T)
                    for i, Qi in enumerate(Q):
                        W = blas.zgemm(-1.0, Qi.T, Hc[i * p: (i + 1) * p], beta=1.0, c=W.T, overwrite_c=1).T
                    Qr, R, Bf = orth(W, Bf, strict=True)
                    if float(np.abs(np.diag(R)).min()) < 1e-2 * max(h0, eps):       # a direction nearly all inside the basis: again
                        H2 = np.zeros((K, p), complex)
                        for i, Qi in enumerate(Q):
                            H2[i * p: (i + 1) * p] = np.conj(Qi @ np.conj(Qr).T)
                        for i, Qi in enumerate(Q):
                            Qr = blas.zgemm(-1.0, Qi.T, H2[i * p: (i + 1) * p], beta=1.0, c=Qr.T, overwrite_c=1).T
                        Qr, R2, Bf = orth(Qr, Bf, strict=True)
                        Hc += H2 @ R; R = R2 @ R
                Q.append(Qr)
                hb = np.zeros((K + p, p), complex)
                hb[:K] = Hc; hb[K:] = R
                hb[j * p: K] += np.eye(p)                         # the identity
                for i in range(max(0, j - 2) if three else 0, len(Om)):      # three terms: the column is empty above block j - 1, and so are the rotations' rows before j - 2
                    hb[i * p: (i + 2) * p] = Om[i] @ hb[i * p: (i + 2) * p]
                Qf, Rf = qr(hb[j * p:], mode="full")
                O = Qf.conj().T; Om.append(O)
                hb[j * p: K] = Rf[:p]
                G[j * p: K + p] = O @ G[j * p: K + p]
                est = np.linalg.norm(G[K: K + p], axis=0)
                if three:
                    # The triangular factor's column j holds blocks j - 2, j - 1 and j only (the Hessenberg matrix is
                    # block tridiagonal), so the basis times the factor's inverse, P, follows from its last two blocks:
                    # P_j R_jj = Q_j - P_j-1 R_j-1,j - P_j-2 R_j-2,j, and the answer gains P_j G_j, G_j final once this
                    # step's rotation is on it. No block older than two steps is read again, and none is kept.
                    Pn = Q[j].copy()
                    if P1 is not None:
                        Pn = blas.zgemm(-1.0, P1.T, hb[(j - 1) * p: j * p], beta=1.0, c=Pn.T, overwrite_c=1).T
                    if P2 is not None:
                        Pn = blas.zgemm(-1.0, P2.T, hb[(j - 2) * p: (j - 1) * p], beta=1.0, c=Pn.T, overwrite_c=1).T
                    dg = np.abs(np.diag(Rf[:p]))
                    if dg.min() > 1e-10 * dg.max():
                        Pn = blas.ztrsm(1.0, Rf[:p], Pn.T, side=1, lower=0, overwrite_b=1).T
                    else:                                         # a port's vector fell into the others' span
                        Pn = np.ascontiguousarray((Pn.T @ np.linalg.pinv(Rf[:p], rcond=1e-13)).T)
                    Xr = blas.zgemm(1.0, Pn.T, G[j * p: K], beta=1.0, c=Xr.T, overwrite_c=1).T
                    P2, P1 = P1, Pn
                    if j:
                        Q[j - 1] = None
                else:
                    cols.append(hb[:K])
                if log and time.time() - said[0] > 60:
                    said[0] = time.time()
                    log(f"    {C._fl(fs.f)}: block step {nsteps + done[0] + j + 1}, {time.time() - t_start:.0f} s in, the residual estimate {float((est / ptol).max()):.1f} times its target")
                end = "broke" if broke else ("time" if until and time.time() > until else ("full" if j == mm - 1 else ""))
                if (est <= ptol).all() or end:
                    if three:
                        Xc = Xr
                    else:
                        Rt = np.zeros((K, K), complex)
                        for i, hc in enumerate(cols):
                            Rt[: (i + 1) * p, i * p: (i + 1) * p] = hc
                        dg = np.abs(np.diag(Rt))
                        if dg.min() > 1e-10 * dg.max():
                            Y = solve_triangular(Rt, G[:K])
                        else:                                     # a port's vector fell into the others' span
                            Y = lstsq(Rt, G[:K], cond=1e-13, lapack_driver="gelsy")[0]
                        Xc = X0.copy()
                        for i in range(j + 1):
                            Xc = blas.zgemm(1.0, Q[i].T, Y[i * p: (i + 1) * p], beta=1.0, c=Xc.T, overwrite_c=1).T
                    V, resid, Rp = check(Xc)
                    over = float(resid.max() / tol) if np.isfinite(resid).all() else math.inf
                    if over <= 1:
                        return Xc, V, resid, Rp, j + 1, "ok"
                    if end or over > 0.9 * last_over:
                        return Xc, V, resid, Rp, j + 1, end or "stall"
                    last_over = over
                    ptol = np.where(resid > tol, ptol * tol / (1.5 * resid), ptol)
        # from x0 (c1 when none is given) every residual has A^T r = 0, what the three-term recurrence stands on
        Xc = C1.copy() if x0 is None else np.array(x0[ks], complex)
        V, resid, Rp = check(Xc)
        fac, steps, how = FAC, 0, ""
        for _ in range(20):
            if resid.max() <= tol or not np.isfinite(resid).all() or how == "time":
                break
            before = float(resid.max())
            done[0] = steps
            Xc, V, resid, Rp, k_, how = cycle(Xc, Rp, tol * fac * cn, three)
            steps += k_
            if how == "broke" or (how != "ok" and not resid.max() < 0.1 * before):
                three = False
            fac = max(eps, 0.25 * fac)
        return Xc, V, resid, steps, raw, how

    floored = []
    for lo in range(0, n, size):
        ks = list(range(lo, min(n, lo + size)))
        Xc, V, resid, k_, raw, how = block(ks, three)
        for c, (res, fl) in sorted(raw.items()):
            if res > tol and resid[c] <= tol:
                floored.append(dict(port=dr[ks[c]], pad=S.sources[dr[ks[c]]][0], resid=res, floor=fl))
        its += (k_ + 1) * len(ks); nsteps += k_
        bad = float(resid.max()) if np.isfinite(resid).all() else math.inf
        if how == "time" and bad > tol:
            ex.shutdown(wait=False)
            raise Unsolved(fs.f, bad, k_, time.time() - t_start, tol)
        if bad > C.RESID_FAIL:
            raise SystemExit(f"pcb coupling: the block solve did not converge at {C._fl(fs.f)}: the true residual is {bad:.1e} after {k_} "
                             f"block steps (wanted {tol:.0e}, refused above {C.RESID_FAIL:.0e}); no number is given for an unsolved system")
        if bad > tol:
            msg = f"pcb coupling: WARNING: the block solve stopped short at {C._fl(fs.f)}: true residual {bad:.1e} after {k_} block steps, wanted {tol:.0e}"
            print(msg, file=sys.stderr)
            if log:
                log("  " + msg)
        worst = max(worst, bad)
        Vk = np.zeros((len(ks), len(S.keep)), complex)
        Vk[:, S.free] = np.array(V)
        Fx = np.array(each(lambda c: S.flux(Xc[c]), len(ks))).T      # [every source, this block's ports]: each filament's flux in the bars' currents
        Z[:, ks] = (Vk[:, pin] - Vk[:, pout]).T + 1j * w * (Fx + E0[:, ks])
        X[ks] = Xc
        if log and size < n:
            log(f"    {C._fl(fs.f)}: ports {lo + 1} to {lo + len(ks)} of {n} in {k_} block steps, {time.time() - t_start:.0f} s so far")
    ex.shutdown(wait=False)
    for x in floored:
        msg = (f"  {C._fl(fs.f)}: {x['pad']}'s currents are solved to {x['resid']:.1e} of its amp, not {tol:.1e}: that is what double precision resolves there "
               f"(its own impedance is {eng(abs(Z[x['port'], dr.index(x['port'])]), 'ohm')} at this frequency: its loop closes through a capacitor, and an amp stands its net that many volts "
               f"above the board). Its row of the matrix is good to that fraction of itself and no better; the other paths' rows are not touched by it")
        if log:
            log(msg)
    return dict(Z=Z, X=X, resid=worst, it=its, steps=nsteps, floored=floored)


def fits(n: int, bars: int, npic: int, nlay: int, cells: int, about: bool = False, nodes: int = 0, nfreq: int = 1) -> tuple:
    """Stop a run that does not fit the machine, with the figure: each driven path's currents are 16 bytes
    a bar, held four times over in the solve (the answer, the last frequency's, the start, the candidate),
    its map is 4 bytes a cell a layer at each picture frequency, and the nodes' factor is FACTOR_BYTES a
    node (an estimate, said as one). Past half the machine's memory it would swap for hours; the board that
    showed this ran 71 minutes to one warning. Gives (how many factors may be made ahead of the solve in
    progress: AHEAD, or fewer where they do not fit or there is no second core or frequency; a factor's
    bytes)."""
    need = 16.0 * bars * n * 4 + 4.0 * n * npic * nlay * cells
    fac = FACTOR_BYTES * nodes
    ram = _ram()
    if need + fac > 0.5 * ram:
        raise SystemExit(f"pcb coupling: {n} driven paths on {'about ' if about else ''}{bars:,} bars do not fit this machine: their currents and maps take about {need / 1e9:.0f} GB "
                         f"(16 bytes a bar a path, four times over in the solve; a map a path a layer at {npic} frequencies)" +
                         (f" and the nodes' factor about {_gb(fac)} ({FACTOR_BYTES / 1e3:g} kB a node, estimated)" if fac else "") + f", and it has {ram / 1e9:.0f} GB. "
                         f"Name the paths the question is about: --only PAD,PAD (or --only stated: the stated file's listeners and talkers); they are driven, "
                         f"every other path is read against them, and the cost follows the paths named (`pcb coupling BOARD --paths` lists them). --grid coarser cuts the bars.")
    ahead = max(0, min(AHEAD, nfreq - 1, (os.cpu_count() or 1) - 1))
    while ahead and need + (1 + ahead) * fac > 0.5 * ram:
        ahead -= 1
    return ahead, fac


def source_z(T: Trees, default=SOURCE_Z, said=None) -> list:
    """Each supply circuit's source as the solve takes it: {circuit, pad, ohm, henry, said, assumed, fed}.
    `said`: {root pad: (ohm, henry, placeholder)} from the stated file. A source's impedance belongs at a
    pad that is a source: a regulator's output takes `default` when nothing is stated, and is marked
    assumed; a connector that brings the supply in is a stiff source (0 ohm) unless stated, what feeds it
    being off the board; a root nothing says is a source is a short."""
    said = said or {}
    out = []
    for t in (T.model or T.trees):
        if t["kind"] != "supply" or not t["links"]:
            continue
        hit = next((k for _, k in t["links"] if k in said), None)
        fed = t.get("fed", "")
        if hit:
            (r, l), how, assumed = said[hit][:2], "stated" + (", a placeholder" if said[hit][2] else ""), False
        elif fed == "regulator":
            (r, l), how, assumed = default, "assumed: the tool's default for a regulator's output, no part's figure", bool(default[0] or default[1])
        elif fed == "connector":
            (r, l), how, assumed = (0.0, 0.0), "a stiff source at the connector: what feeds it is off the board and not stated", False
        else:
            (r, l), how, assumed = (0.0, 0.0), "a short: nothing says this pad is a source", False
        out.append(dict(circuit=t["name"], pad=t["root"], ohm=r, henry=l, said=how, assumed=assumed, fed=fed or "unknown"))
    return out


def solve(b: C.Board, T: Trees, freqs: list, d: float, tol: float = TOL, log=None, pic=None, esr: float = ESR, src: list = None,
          watch: list = None, listen=(), talk=(), limit: float = None, ohms: dict = None) -> Solved:
    """ohms: {(pad, pad2): ohms}, series parts that stand at a stated resistance (the stated file's `ohms`
    lines); every other series part is a plain link. src: source_z()'s rows. A supply's root is then R + j w L to the reference net, not a short
    (the figure shared over the root part's pads on that net); None: a short, as a signal's root is.
    watch: [(name, pad a, pad b)], pairs of pads whose voltage is read and never driven (the ground
    between two connectors): ports of the same network with no current of their own. listen, talk:
    path indices whose pairs are wanted in `regions` beside the ranked ones. limit: seconds a frequency
    may take; one that is not solved by then is left out of the result, with every higher one (the step
    count rises with frequency: the preconditioner is the copper's own resistance and self-inductance,
    and above the frequency where w L passes R the bars' mutual inductance, which it leaves out, is most
    of the system), and Solved.unsolved says which and what was reached."""
    import numpy as np
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.time()
    watch = list(watch or [])
    n = len(T.paths)
    sources = [(p.pad, p.gnd) for p in T.paths] + [(a_, b_) for _, a_, b_ in watch] + [(p.pad, p.gnd) for p in T.read]
    mt = T.model or T.trees                                    # the circuits whose links, series parts and capacitors are in the solve: all of the board's
    through, seen = [], set()
    for t in mt:
        for ab in list(t["links"]) + list(t["series"]):
            if frozenset(ab) not in seen:
                seen.add(frozenset(ab)); through.append(tuple(ab))
    for ab in T.also.get("series", []):                        # the parts of nets no circuit keeps: on the board all the same
        if frozenset(ab) not in seen:
            seen.add(frozenset(ab)); through.append(tuple(ab))
    capz = {}
    for a_, g_, c_ in [q for t in mt for q in t.get("caps", [])] + list(T.also.get("caps", [])):
        if frozenset((a_, g_)) not in seen:
            seen.add(frozenset((a_, g_))); through.append((a_, g_)); capz[(a_, g_)] = c_
    err, sys.stderr = sys.stderr, open(os.devnull, "w")       # system() shouts per strip-less link; they are listed on the page
    try:
        with track_raster():
            S = C.system(b, d, sources, through)
    finally:
        sys.stderr.close(); sys.stderr = err
    se, sr, sl = [], [], []                                    # each supply root's links: its source's R + j w L, n links n times it
    by = {t["name"]: t for t in mt}
    for row in src or []:
        ls = [tuple(ab) for ab in by[row["circuit"]]["links"] if tuple(ab) in S.link_e]
        for ab in ls:
            se.append(S.link_e[ab]); sr.append(row["ohm"] * len(ls)); sl.append(row["henry"] * len(ls))
    se, sr, sl = np.array(se, int), np.array(sr), np.array(sl)
    oe, ov = [], []                                            # each stated series part's link and its ohms
    for (a_, b_), v in (ohms or {}).items():
        ab = (a_, b_) if (a_, b_) in S.link_e else (b_, a_)
        if ab not in S.link_e:
            raise SystemExit(f"pcb coupling: `ohms {a_} {b_}`: no series part or link of this board's circuits stands between those two pads (a series part is a two-pad part "
                             "between two signal nets or two supplies; `link PAD PAD2` says one the footprint does not show)")
        oe.append(S.link_e[ab]); ov.append(v)
    oe, ov = np.array(oe, int), np.array(ov)
    if capz or len(se) or len(oe):                                        # each capacitor's link: ESR + 1 / (j w C) at the frequency solved
        ce = np.array([S.link_e[ab] for ab in capz if ab in S.link_e], int)
        cc = np.array([c_ for ab, c_ in capz.items() if ab in S.link_e])
        def zadd(w):
            z = np.zeros(S.ne, complex)
            z[ce] = esr + 1.0 / (1j * w * cc)
            z[se] = sr + 1j * w * sl
            z[oe] = ov
            return z
        S.zadd = zadd
    nf = len(freqs)
    Z = np.zeros((nf, n, n), complex)
    Zs = np.zeros((nf, n, n), complex)
    G = np.zeros((nf, len(watch), n), complex)
    Hr = np.zeros((nf, len(T.read), n), complex)
    area = np.zeros((nf, n))
    pic = sorted(set(pic if pic is not None else pic_default(freqs)))
    if log:
        log(f"  the copper as one network: {S.ne:,} bars, {S.nf:,} nodes on {len(S.lays)} layers, {len(sources)} ports of which {n} are driven; built in {time.time() - t0:.0f} s")
    ahead_n, _ = fits(n, S.ne, len(pic), len(S.lays), S.g.nx * S.g.ny, nodes=S.nf, nfreq=len(freqs))
    K, regions = {}, {}
    worst, its = 0.0, 0
    mom = moments(S, b, through, sources)
    lays = list(S.lays)
    rs = {l: C.RHO / b.thick[l] for l in lays}
    last = None
    unsolved = []
    # The nodes' matrix is A^T diag(1 / Dd) A with Dd = R + j w Lself on every bar and a capacitor's, a source's or a
    # stated part's own impedance on its link: every entry of it moves with w, so each frequency has its own
    # factor (the ordering is the same for all of them and is 3 s of a factor on 1.8 million nodes). What the
    # frequencies do not share they need not wait for either: the next frequency's factor is made in a thread
    # (SuperLU runs outside the interpreter's lock) beside the solve in progress, and the first two together, so
    # a factor's time is spent beside the frequency before it and not after it. The factors are the same ones,
    # and so is every number. One ahead and no more: a frequency that --limit cuts off leaves at most one factor
    # begun and not used (25 s of one core, which the process waits out), one factorisation at most runs beside
    # the solve that --limit times, and two factors at most are held (fits() counts them; where two do not fit,
    # or there is one core, each is made when its turn comes). What that costs against making every factor at
    # the start: where a frequency's solve is shorter than a factor (two paths in the audio band, 5 to 16 s
    # against 25 s) the run waits for the factor, about 10 s a frequency from the third on.
    def factor(f):
        t = time.time()
        return S.at(f, tol), time.time() - t
    fex = ThreadPoolExecutor(1 + ahead_n)
    ahead = {}
    def factored(fi):
        for k in range(fi, min(len(freqs), fi + 1 + ahead_n)):
            if k not in ahead:
                ahead[k] = fex.submit(factor, freqs[k])
        return ahead.pop(fi).result()
    for fi, f in enumerate(freqs):
        t1 = time.time()
        if unsolved:
            unsolved.append(dict(hz=f, why=f"not tried: {eng(unsolved[0]['hz'], 'Hz')} below it was not solved in its time"))
            continue
        fs, tf = factored(fi)
        if log:
            log(f"  {eng(f, 'Hz'):>9}  the nodes' matrix factored in {tf:.0f} s" + (f", {tf - (time.time() - t1):.0f} s of it beside the frequencies before" if tf - (time.time() - t1) >= 1 else "") + f" ({_gb(16.0 * fs.lu.nnz)})" + (f", {fs.lu_how}" if getattr(fs, "lu_how", "") else ""))
        try:
            r = ports(S, fs, tol, log=log, x0=last, drive=range(n), until=(time.time() + limit) if limit else None)      # the paths are driven; a watched pair is only read. The limit is the solve's: the factor before it is one step that cannot be stopped, and its time is said
        except Unsolved as e:
            unsolved.append(dict(hz=f, why=f"not solved in {e.seconds:.0f} s (--limit): the true residual was {e.resid:.1e} after {e.steps} block steps, wanted {tol:.0e}",
                                 resid=e.resid, steps=e.steps, seconds=round(e.seconds)))
            if log:
                log(f"  {eng(f, 'Hz'):>9}  NOT SOLVED in {e.seconds:.0f} s: true residual {e.resid:.1e} after {e.steps} block steps, wanted {tol:.0e}. No figure is given at this "
                    "frequency or above it. The step count rises with frequency (the preconditioner leaves the bars' mutual inductance out); --limit MINUTES gives it longer, "
                    "--grid coarser and fewer --only paths make a step cheaper")
            for fu in ahead.values():                              # the higher frequencies are not tried: the one factor ahead, if begun, runs out and is dropped
                fu.cancel()
            continue
        last = r["X"]                                              # the next frequency starts from these currents
        Z[fi] = r["Z"][:n]
        G[fi] = r["Z"][n: n + len(watch)]
        Hr[fi] = r["Z"][n + len(watch):]
        if len(se):                                                # what of Z is the sources' own impedance: sum over their links of z I_i I_j
            xs = r["X"][:, se]
            Zs[fi] = (xs * (sr + 2j * math.pi * f * sl)) @ xs.T
        worst = max(worst, r["resid"]); its += r["it"]
        area[fi] = mom(r["X"])
        pairs = set()
        for rows in rank_pairs(T, Z[fi], f, 12, Zs[fi]).values():
            pairs |= {(x["i"], x["j"]) for x in rows}
        zm = np.abs(Z[fi] + Z[fi].T) / 2
        for i in listen:
            others = [j for j in np.argsort(-zm[i]) if j != i][:6]
            pairs |= {(min(i, j), max(i, j)) for j in list(others) + [j for j in talk if j != i]}
        need = sorted({k for ij in pairs for k in ij} | (set(range(n)) if fi in pic else set()))
        def one(k):
            Kx, Ky = S.sheet(r["X"][k])
            return {l: (Kx[l].astype(np.complex64), Ky[l].astype(np.complex64)) for l in lays}
        with ThreadPoolExecutor(max(1, min(JOBS, len(need) or 1))) as ex:
            vec = dict(zip(need, ex.map(one, need)))
        if fi in pic:
            for k in range(n):
                K[(fi, k)] = {l: np.sqrt(np.abs(vec[k][l][0]) ** 2 + np.abs(vec[k][l][1]) ** 2).astype(np.float32) for l in lays}
        for i, j in pairs:
            regions[(fi, i, j)] = shared_copper(S.g, lays, rs, vec[i], vec[j], f)
        del vec
        if log:
            log(f"  {eng(f, 'Hz'):>9}  {n} paths in {time.time() - t1:.1f} s ({r['steps']} block steps)")
        del fs
    fex.shutdown(wait=False, cancel_futures=True)
    S.close()
    if unsolved:
        ok = len(freqs) - len(unsolved)
        if not ok:
            raise SystemExit(f"pcb coupling: no frequency was solved: {eng(unsolved[0]['hz'], 'Hz')} {unsolved[0]['why']}")
        freqs, Z, Zs, G, Hr, area = freqs[:ok], Z[:ok], Zs[:ok], G[:ok], Hr[:ok], area[:ok]
        pic = [k for k in pic if k < ok]
    sv = Solved(T, list(freqs), Z, K, pic, area, S.g, S.L, S.names, worst, its, time.time() - t0, d, list(S.skipped), Zsrc=Zs, regions=regions, watch=watch, G=G, heard=Hr if len(T.read) else None)
    sv.unsolved = unsolved
    return sv


def pic_default(freqs: list) -> list:
    """The frequencies that get pictures: the lowest, the highest, and one inside the audio band (the
    nearest to 1 kHz between 20 Hz and 20 kHz) when the sweep has one."""
    out = {0, len(freqs) - 1}
    mid = [k for k, f in enumerate(freqs) if 20.0 < f <= 2e4 and k not in out]
    if mid:
        out.add(min(mid, key=lambda k: abs(math.log(freqs[k] / 1e3))))
    return sorted(out)


def shared_copper(g, lays: list, rs: dict, va: dict, vb: dict, f: float):
    """Where two paths' currents run in the same copper at one frequency. The copper's share of their
    transfer impedance is the sum over the sheet of Rs K_a . K_b (ohms per cell: the two sheet currents'
    dot product, so currents that cross at right angles share nothing); `share_on_layer` is each layer's
    part of that sum. The layer named is the one with six tenths of it or more, else both, so a pair
    made half on each side does not change its answer with the raster. The centre and the box are of the
    cells within a tenth of the densest, mm in the board's own frame."""
    import numpy as np
    dens = {l: rs[l] * g.d * g.d * np.real(va[l][0] * vb[l][0] + va[l][1] * vb[l][1]) for l in lays}
    tot = {l: float(dens[l].sum()) for l in lays}
    mag = sum(abs(v) for v in tot.values())
    if not mag > 0:
        return None
    sign = 1.0 if sum(tot.values()) >= 0 else -1.0
    order = sorted(lays, key=lambda l: -abs(tot[l]))
    top = [order[0]] if abs(tot[order[0]]) >= 0.6 * mag else sorted(order[:2], key=lays.index)
    m = sum(np.maximum(sign * dens[l], 0) for l in top)
    if not m.max() > 0:
        return None
    jj, ii = np.nonzero(m >= 0.1 * m.max())
    w = m[jj, ii]
    r3 = lambda v: round(float(v), 2)
    return dict(layer=" and ".join(top), at_hz=f, centre_mm=[r3((g.X[ii] * w).sum() / w.sum()), r3((g.Y[jj] * w).sum() / w.sum())],
                box_mm=[r3(g.X[ii.min()] - g.d / 2), r3(g.Y[jj.min()] - g.d / 2), r3(g.X[ii.max()] + g.d / 2), r3(g.Y[jj.max()] + g.d / 2)],
                share_on_layer={l: r3(abs(tot[l]) / mag) for l in lays}, ohm_in_the_sheet=float(f"{sum(tot.values()):.3g}"))


def region(sv: Solved, fi: int, i: int, j: int):
    """Where two paths share copper at this row's own frequency (shared_copper(), made during the solve)."""
    return sv.regions.get((fi, min(i, j), max(i, j)))


def moments(S, b: C.Board, through: list, sources: list):
    """X -> |m| per amp of each port's current, mm^2: the magnetic moment m = 1/2 sum I (r_a x r_b) over
    every bar (r_a, r_b its ends, in three dimensions: a layer's height is its z, so a track over its
    return in a plane counts by length x height as a loop in the board's plane does by its area), the
    port's own amp closing the loop straight from its OUT pad to its IN pad. m is a complex vector (the
    currents are not all in phase); |m| is over its three components, real and imaginary."""
    import numpy as np
    net = S.net(through, sources[0][0], sources[0][1], 1.0)
    z = C.zs(b)
    zl = np.array([z[l] for l in net.lays])
    P = np.zeros((len(net.xy), 3))
    P[:, :2] = net.xy
    P[:, 2] = np.where(net.nlay >= 0, zl[np.maximum(net.nlay, 0)], 0.0)
    for k, nd in net.pnode.items():
        P[nd, 2] = z[net.cells[k][0].layers[0]]
    lone = np.nonzero((net.nlay < 0) & ~np.isin(np.arange(len(P)), list(net.pnode.values())))[0]
    if len(lone):                                    # a node that is neither a cell nor a pad: at its neighbours' height
        for _ in range(2):
            for ea, eb in ((net.a, net.b), (net.b, net.a)):
                m = np.isin(ea, lone)
                P[ea[m], 2] = P[eb[m], 2]
    cr = 0.5 * np.cross(P[net.a], P[net.b])                               # [bar, 3]
    ps = np.array([P[net.pnode[s_in]] for s_in, _ in sources]); pt = np.array([P[net.pnode[s_out]] for _, s_out in sources])
    fil = 0.5 * np.cross(pt, ps)                                          # [port, 3]
    def of(X):
        m = X @ cr + fil[: len(X)]                                        # the driven ports come first
        return np.sqrt((np.abs(m) ** 2).sum(axis=1))
    return of


E_PER = 1.316e-14      # V/m per (Hz^2 A m^2) at 1 m: a small loop's far field in free space, its strongest direction (eta0 pi / c^2)
RAD_R = 3.0            # m: the distance the field is given at


def e_field(area_mm2, f: float, r: float = RAD_R):
    """V/m per amp at r metres from a small loop of this moment per amp (mm^2), free space, the loop's
    strongest direction: E = eta0 pi f^2 m / (c^2 r). Good while the loop is small against the
    wavelength (30 MHz: 10 m) and the point is in the far field (r over wavelength / 2 pi)."""
    return E_PER * f * f * area_mm2 * 1e-6 / r


ROLES = {"CLK", "DIO", "SCL", "SDA", "SCK", "SCLK", "FS", "LRCK", "WS", "BCLK", "MCLK", "SD", "SDI", "SDO", "DIN", "DOUT", "ADC", "DAC", "RX", "TX", "RXD", "TXD",
         "DP", "DM", "P", "N", "+", "-", "MOSI", "MISO", "CS", "NSS", "CK", "D", "CC1", "CC2", "RTS", "CTS", "IO", "SWO"}
SIDES = {"L", "R", "LEFT", "RIGHT"}


def intended(na: str, nb: str) -> str:
    """Two signal circuits that are meant to run together, by their names: a differential pair (X_P and
    X_N, XDP and XDM), or two nets of one bus (I2C_SCL and I2C_SDA, SWCLK and SWDIO). The reason, or "".
    A left and a right channel are not: their crosstalk is a finding."""
    a, b_ = na.upper(), nb.upper()
    k = 0
    while k < min(len(a), len(b_)) and a[k] == b_[k]:
        k += 1
    if k < 2 or a == b_:
        return ""
    cut = max(a.rfind("_", 0, k + 1), a.rfind("-", 0, k)) + 1 if "_" in a[: k + 1] else k
    cut = cut if cut >= 2 else k
    ra, rb = a[cut:].strip("_"), b_[cut:].strip("_")
    if not ra or not rb or (ra in SIDES and rb in SIDES):
        return ""
    strip_n = lambda x: re.sub(r"\d+$", "", x) or x
    if {ra, rb} in ({"P", "N"}, {"+", "-"}, {"DP", "DM"}, {"D+", "D-"}):
        return f"a differential pair ({a[:cut].rstrip('_')})"
    if cut and a[cut - 1] == "_" or (strip_n(ra) in ROLES and strip_n(rb) in ROLES):
        return f"two nets of one bus ({a[:cut].rstrip('_')})"
    return ""


def rank_pairs(T: Trees, Z, f: float, top: int = 12, Zs=None) -> dict:
    """The strongest couplings in one frequency's matrix, one row per pair of circuits (its worst pair of
    paths): `between` different circuits, `intended` the between pairs that are meant to run together
    (intended()), kept out of `between`; `within` one supply between two different parts. A row's M is
    copper's alone: what the supply's source impedance adds (Zs) is taken out and given beside."""
    paths = T.paths
    w = 2 * math.pi * f
    best = {}
    for i in range(len(paths)):
        for j in range(i + 1, len(paths)):
            a, b_ = paths[i], paths[j]
            z = (Z[i, j] + Z[j, i]) / 2
            if a.tree != b_.tree:
                key = ("between", a.tree, b_.tree)
            elif a.kind == "supply" and a.pad.split(".")[0] != b_.pad.split(".")[0]:
                key = ("within", a.tree, a.pad.split(".")[0], b_.pad.split(".")[0])
            else:
                continue
            if key not in best or abs(z) > abs(best[key][2]):
                best[key] = (i, j, z)
    out = {"between": [], "within": [], "intended": []}
    for key, (i, j, z) in best.items():
        kk = abs(z) / math.sqrt(abs(Z[i, i]) * abs(Z[j, j])) if abs(Z[i, i]) and abs(Z[j, j]) else 0.0
        zs = complex((Zs[i, j] + Zs[j, i]) / 2) if Zs is not None else 0j
        zc = z - zs
        why = intended(T.trees[paths[i].tree]["name"], T.trees[paths[j].tree]["name"]) if key[0] == "between" and paths[i].kind == paths[j].kind == "signal" else ""
        part = "source" if abs(zs) > 0.5 * abs(z) else ("resistive" if abs(zc.real) >= abs(zc.imag) else "magnetic")
        out["intended" if why else key[0]].append(dict(id=f"{paths[i].id}~{paths[j].id}", i=i, j=j, a=paths[i].id, b=paths[j].id, ohm=abs(z), r=zc.real, m=zc.imag / w, k=kk,
                                                       part=part, src=abs(zs), intended=why))
    for k in out:
        out[k] = sorted(out[k], key=lambda r: -r["ohm"])[:top]
    return out


def ranked(sv: Solved, fi: int, top: int = 12) -> dict:
    return rank_pairs(sv.T, sv.Z[fi], sv.freqs[fi], top, sv.Zsrc[fi] if sv.Zsrc is not None else None)


def asymmetry(sv: Solved) -> float:
    """The worst |Z_ij - Z_ji| against sqrt(|Z_ii Z_jj|): reciprocity, which the physics has and the
    solve only approaches. The matrix's own error bar."""
    import numpy as np
    w = 0.0
    for Z in sv.Z:
        dg = np.sqrt(np.abs(np.diag(Z)))
        sc = np.outer(dg, dg)
        w = max(w, float(np.max(np.abs(Z - Z.T) / np.maximum(sc, 1e-30))))
    return w


# ---------------------------------------------------------------- the page

class cut_raster:
    """While open, pcb.current's raster() gives the board with its pours removed inside the board's
    cut strips (b.cuts, polygons): in every cell whose centre is in a strip the copper is what the
    board has there without any pour, so a track or a pad crossing the cut keeps its copper and the
    pour around it is gone. The board is not changed; with no cuts nothing is."""
    def __enter__(self):
        import numpy as np
        self.orig = orig = C.raster
        def raster(b, d, box=None, ss=C.SS):
            L, names, g, cells = orig(b, d, box, ss)
            cuts = getattr(b, "cuts", None)
            if not cuts:
                return L, names, g, cells
            import copy
            bare = copy.copy(b)
            bare.polys = []
            L2, names2, g2, _ = orig(bare, d, (g.x0, g.y0, g.x0 + g.nx * d, g.y0 + g.ny * d), ss)
            to = np.array([names.index(n) for n in names2] + [-1], np.int32)       # -1 stays -1
            m = np.zeros((g.ny, g.nx), bool)
            for pts in cuts:
                m |= C._poly_mask(g.X[None, :], g.Y[:, None], pts)
            for l in L:
                L[l][m] = to[L2[l][m]]
                for a_, a2 in ((g.F, g2.F), (g.ox, g2.ox), (g.oy, g2.oy)):
                    a_[l][m] = a2[l][m]
            return L, names, g, cells
        C.raster = raster
        return self

    def __exit__(self, *exc):
        C.raster = self.orig


TRACK_CELLS = 8.0      # a track up to this many cells wide is given its own resistance (track_raster)
_STAIR = {}


def stair_factor(w: float, ang: float, sx: float, sy: float, d: float, raster=None) -> float:
    """What the raster makes of a long straight track, and the factor that puts it right: rho / (w t) per
    length over the raster's own figure. A track `w` wide at `ang` degrees whose start lies (sx, sy) past
    a cell corner is painted alone, on the raster's own rule, 40 cells long (10 widths if that is more);
    1 A is put through it and the fall of potential along its middle half is read. The raster counts a
    track's width in eighths of a cell (a 0.127 mm track on 0.15 mm is 6 or 7 eighths: 13 % narrow or
    3 % wide) and walks a slanted track as a staircase (a 0.127 mm track at 45 degrees read 2.3 times
    its resistance at 0.15 mm, 1.5 times at 0.1 mm); the factor takes both out."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve
    key = (round(w / d, 3), round(ang % 180.0, 1), round((sx % d) / d * 16), round((sy % d) / d * 16))
    if key in _STAIR:
        return _STAIR[key]
    Ls = max(40 * d, 10 * w)
    c, s_ = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    m_ = math.ceil((4 * d + w) / d) * d                                # whole cells, so the track lies on the raster as it does on the board
    ox, oy = m_ + math.ceil(max(0.0, -Ls * c) / d) * d + sx % d, m_ + math.ceil(max(0.0, -Ls * s_) / d) * d + sy % d
    bb = C.Board(thick={"F.Cu": C.T_GUESS})
    bb.segs = [(ox, oy, ox + Ls * c, oy + Ls * s_, w, "F.Cu", "N")]
    nx, ny = int(math.ceil((abs(Ls * c) + 2 * m_ + d) / d)), int(math.ceil((abs(Ls * s_) + 2 * m_ + d) / d))
    L, names, g, _ = (raster or C.raster)(bb, d, (0.0, 0.0, nx * d, ny * d))
    a, F = L["F.Cu"] >= 0, g.F["F.Cu"]
    idx = -np.ones(a.shape, int); idx[a] = np.arange(a.sum())
    r_, c_, v_ = [], [], []
    for dj, di in ((0, 1), (1, 0)):
        A, B = a[: g.ny - dj, : g.nx - di], a[dj:, di:]
        j, i = np.nonzero(A & B)
        fa, fb = F[j, i], F[j + dj, i + di]
        cond = 2 * fa * fb / np.maximum(fa + fb, 1e-12)              # pcb.current's edge_frac: a bar's width in cells
        p_, q_ = idx[j, i], idx[j + dj, i + di]
        r_ += [p_, q_, p_, q_]; c_ += [p_, q_, q_, p_]; v_ += [cond, cond, -cond, -cond]
    n = int(a.sum())
    jj, ii = np.nonzero(a)
    t = (g.X[ii] - ox) * c + (g.Y[jj] - oy) * s_
    lo, hi = t < 2 * d, t > Ls - 2 * d
    out = 1.0
    if n and lo.any() and hi.any():
        G = coo_matrix((np.concatenate(v_), (np.concatenate(r_), np.concatenate(c_))), shape=(n, n)).tocsr()
        rhs = np.zeros(n); rhs[lo] = 1.0 / lo.sum(); rhs[hi] = -1.0 / hi.sum()
        G = G + coo_matrix(([1e-9] * n, (range(n), range(n))), shape=(n, n))
        phi = spsolve(G.tocsc(), rhs)
        mid = (t > 0.25 * Ls) & (t < 0.75 * Ls)
        if mid.sum() >= 4 and np.isfinite(phi).all():
            slope = abs(np.polyfit(t[mid], phi[mid], 1)[0])            # ohms per square, per mm
            if slope > 0:
                out = float(min(4.0, max(0.25, (1.0 / w) / slope)))
    _STAIR[key] = out
    return out


class track_raster:
    """While open, pcb.current's raster() also gives g.rk: on each layer a factor per cell on the sheet's
    resistance, so that a track reads the resistance its width and length say whatever its angle to the
    raster (stair_factor()). Every track up to TRACK_CELLS cells wide gets one, a net's tracks on a
    layer where that net also has a pour excepted (the current there is the pour's); a cell under two
    tracks takes the nearer one's. pcb.current's system() reads g.rk; the board is not changed."""
    def __enter__(self):
        import numpy as np
        self.orig = orig = C.raster
        def raster(b, d, box=None, ss=C.SS):
            L, names, g, cells = orig(b, d, box, ss)
            if getattr(b, "no_track_factor", False) or not b.segs:
                return L, names, g, cells
            poured = {(lay, net) for lay, _, net in b.polys}
            rk = {l: np.ones((g.ny, g.nx)) for l in L}
            near = {l: np.full((g.ny, g.nx), np.inf) for l in L}
            idx = {n: k for k, n in enumerate(names)}
            for x0, y0, x1, y1, w, lay, net in b.segs:
                ln = math.hypot(x1 - x0, y1 - y0)
                if lay not in L or w > TRACK_CELLS * d or ln < 1e-6 or (lay, net) in poured:
                    continue
                m = stair_factor(w, math.degrees(math.atan2(y1 - y0, x1 - x0)), x0 - g.x0, y0 - g.y0, d, orig)
                r = w / 2 + d
                sl, XX, YY = g.window(min(x0, x1) - r, min(y0, y1) - r, max(x0, x1) + r, max(y0, y1) + r)
                tt = np.clip(((XX - x0) * (x1 - x0) + (YY - y0) * (y1 - y0)) / (ln * ln), 0, 1)
                dist = np.hypot(XX - x0 - tt * (x1 - x0), YY - y0 - tt * (y1 - y0))
                take = (L[lay][sl] == idx[net]) & (dist <= w / 2 + 0.71 * d) & (dist < near[lay][sl])
                rk[lay][sl][take] = m
                near[lay][sl][take] = dist[take]
            g.rk = rk
            return L, names, g, cells
        C.raster = raster
        return self

    def __exit__(self, *exc):
        C.raster = self.orig


def cut_poly(spec: str) -> list:
    """X0,Y0,X1,Y1[,W] -> the strip's four corners."""
    v = [float(x) for x in spec.split(",")]
    if len(v) not in (4, 5):
        raise SystemExit(f"pcb coupling --cut: want X0,Y0,X1,Y1[,W] in mm, got {spec!r}")
    x0, y0, x1, y1 = v[:4]
    w = v[4] if len(v) == 5 else 0.5
    n = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / n * w / 2, (y1 - y0) / n * w / 2
    return [(x0 - ux + uy, y0 - uy - ux), (x1 + ux + uy, y1 + uy - ux), (x1 + ux - uy, y1 + uy + ux), (x0 - ux - uy, y0 - uy + ux)]


def edge_arcs(path: Path) -> list:
    """The outline's arcs as short lines, point pairs like Board.edge (pcb.current's reader keeps the
    straight edges only; the picture wants the corners)."""
    doc = C.parse(Path(path).read_text(encoding="utf-8"))
    out = []
    for g_ in doc:
        if isinstance(g_, list) and g_ and g_[0] == "gr_arc" and C.get(g_, "layer") and C.get(g_, "layer")[1] == "Edge.Cuts":
            pts = C._arc(C.nums(g_, "start"), C.nums(g_, "mid"), C.nums(g_, "end"))
            for p0, p1 in zip(pts, pts[1:]):
                out += [tuple(p0), tuple(p1)]
    return out


def _png_gray(a) -> bytes:
    """An 8-bit greyscale PNG of a (h, w) uint8 array."""
    h, w = a.shape
    raw = b"".join(b"\x00" + a[j].tobytes() for j in range(h))
    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _level(K, full=K_FULL, decades=K_DECADES):
    """|K| per amp on the map's log scale, 0..255: 255 at `full`, 0 at `decades` below."""
    import numpy as np
    with np.errstate(divide="ignore"):
        t = 1 + np.log10(np.maximum(K, 1e-30) / full) / decades
    return (np.clip(t, 0, 1) * 255).astype(np.uint8)


def _b64(a) -> str:
    return base64.b64encode(_png_gray(a)).decode()


def _esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def board_svg(b: C.Board, layer: str, ref: str, supply) -> str:
    """One copper layer as SVG, mm: the pours, the tracks, the vias, the pads, and (for the parts on this
    layer) each part's courtyard and name. Every piece carries its net as a tooltip."""
    out = []
    sup = set(supply)
    for lay, pts, net in b.polys:
        if lay == layer:
            d_ = "M" + "L".join(f"{x:.3f} {y:.3f}" for x, y in pts) + "Z"
            out.append(f'<path class="{"zr" if net == ref else "zo"}" d="{d_}"><title>{_esc(net)} pour</title></path>')
    for pts in getattr(b, "cuts", None) or []:
        if True:
            out.append('<path class="cut" d="M' + "L".join(f"{x:.3f} {y:.3f}" for x, y in pts) + 'Z"><title>cut (what if)</title></path>')
    by = {}
    for x0, y0, x1, y1, w, lay, net in b.segs:
        if lay == layer:
            by.setdefault((net, round(w, 4)), []).append(f"M{x0:.3f} {y0:.3f}L{x1:.3f} {y1:.3f}")
    for (net, w), ds in sorted(by.items()):
        cls = "tr" if net == ref else ("ts" if net in sup else "tk")
        out.append(f'<path class="{cls}" stroke-width="{w}" d="{"".join(ds)}"><title>{_esc(net)}</title></path>')
    span = C.stack(b)
    for x, y, size, drill, net, *sp in b.vias:
        if layer in C.spanned(b, sp[0] if sp else ()):
            out.append(f'<circle class="via" cx="{x:.3f}" cy="{y:.3f}" r="{size / 2:.3f}"><title>via, {_esc(net)}</title></circle>'
                       f'<circle class="hole" cx="{x:.3f}" cy="{y:.3f}" r="{drill / 2:.3f}"/>')
    refs = {}
    for p in b.pads:
        if layer not in p.layers:
            continue
        refs.setdefault(p.ref, []).append(p)
        tip = f"{p.ref}.{p.num}  {p.net}" if p.net else f"{p.ref}.{p.num}"
        if p.shape == "circle":
            shape = f'<circle r="{p.w / 2:.3f}"/>'
        else:
            rx = min(p.w, p.h) / 2 if p.shape == "oval" else (min(p.w, p.h) * 0.2 if p.shape == "roundrect" else 0)
            shape = f'<rect x="{-p.w / 2:.3f}" y="{-p.h / 2:.3f}" width="{p.w:.3f}" height="{p.h:.3f}" rx="{rx:.3f}"/>'
        out.append(f'<g class="pad{" pr" if p.net == ref else ""}" transform="translate({p.x:.3f} {p.y:.3f}) rotate({-p.rot:.2f})"><title>{_esc(tip)}</title>{shape}</g>')
    for r, ps in sorted(refs.items()):
        if ps[0].layers[0] != layer or len(ps[0].layers) > 1 and layer != span[0]:
            continue
        ls = b.court.get(r, [])
        if ls:
            out.append('<path class="court" d="' + "".join(f"M{x0:.3f} {y0:.3f}L{x1:.3f} {y1:.3f}" for x0, y0, x1, y1 in ls) + '"/>')
        xs, ys = [p.x for p in ps], [p.y for p in ps]
        big = len(ps) > 2
        out.append(f'<text class="ref{" big" if big else ""}" x="{sum(xs) / len(xs):.3f}" y="{sum(ys) / len(ys):.3f}">{_esc(r)}</text>')
    e = list(b.edge) + list(getattr(b, "edge_arcs", []))
    if e:
        out.append('<path class="edge" d="' + "".join(f"M{a[0]:.3f} {a[1]:.3f}L{c[0]:.3f} {c[1]:.3f}" for a, c in zip(e[::2], e[1::2])) + '"/>')
    return "".join(out)


def groups_of(trees: list, paths_tree: list, most: int = 5) -> list:
    """The circuits in a few families for the everything-at-once picture: the supplies, then the signal
    circuits by the part they are rooted at (the MCU's, the codec's, a connector's), largest first; past
    `most` families the rest are one. [{name, kind, part, trees}]."""
    fam = {}
    for ti, t in enumerate(trees):
        part = t["root"].split(".")[0]
        key = ("supply", "") if t["kind"] == "supply" else ("signal", part)
        fam.setdefault(key, []).append(ti)
    order = sorted(fam, key=lambda k: (k[0] != "supply", -sum(paths_tree.count(ti) for ti in fam[k]), k[1]))
    out = []
    for k in order[:most - 1] if len(order) > most else order:
        out.append(dict(name="supplies" if k[0] == "supply" else f"{k[1]}'s signals", kind=k[0], part=k[1], trees=fam[k]))
    if len(order) > most:
        out.append(dict(name="the rest", kind="signal", part="", trees=[ti for k in order[most - 1:] for ti in fam[k]]))
    return out


def group_maps(groups: list, paths_tree: list, K: dict, pic: list, lays: list, small) -> dict:
    """{"f:group:layer": PNG}: each family's current, every circuit in it carrying its test current (a
    circuit's paths averaged, the circuits summed), on the map's log scale."""
    out = {}
    for fi in pic:
        for gi, g_ in enumerate(groups):
            for li, l in enumerate(lays):
                tot = None
                for ti in g_["trees"]:
                    ks = [k for k, t in enumerate(paths_tree) if t == ti]
                    m = sum(K[(fi, k)][l].astype(float) for k in ks) / len(ks)
                    tot = m if tot is None else tot + m
                out[f"{fi}:{gi}:{li}"] = _b64(small(_level(tot)))
    return out


def cap_data(b: C.Board, d: float, ref: str, supply: list, how_supply: str, out: Path, title: str, log=None) -> dict:
    """The capacitance view's content, from pcb.coupling_cap (the electrostatic solve): the strongest pairs of
    nets tied by capacitance, each with a map of the charge one puts on the other, and the solve's own
    files written beside the page (OUT.cap.json, .cap.matrix.json, .cap.maps.npz). `matrix` is every
    net against every other, pF (the mutual capacitance, positive), for the listeners' table."""
    import numpy as np
    from . import coupling_cap as NC
    sv = NC.capacitance(b, d, log=log)
    pairs = NC.ranked(sv, ref, supply, 12)
    NC.write(sv, out.with_suffix(".cap.json"), title, ref, supply, how_supply, 12)
    mp = NC.maps(sv, pairs)
    img = {}
    for n in range(len(pairs)):
        peak = max(float(mp[f"p{n}_{l}"].max()) for l in sv.layers) or 1e-30
        for li, l in enumerate(sv.layers):
            img[f"{n}:{li}"] = _b64(_level(mp[f"p{n}_{l}"], full=peak, decades=2.0))
    g = sv.g
    rows = [dict(id=p_["id"], a=p_["a"], b=p_["b"], pF=p_["pF"], at=p_["charge_on_b"], cells_apart=p_["cells_apart"]) for p_ in pairs]
    Cm = -(np.asarray(sv.C) + np.asarray(sv.C).T) / 2 * 1e12
    np.fill_diagonal(Cm, 0.0)
    return dict(pairs=rows, img=img, ibox=[g.x0, g.y0, g.nx * g.d, g.ny * g.d], d=d, er=sv.er, er_from=sv.er_from, seconds=round(sv.seconds, 1),
                to_ground=NC.to_ground(sv, ref), said=list(sv.said), matrix=dict(nets=list(sv.nets), pF=[[float(f"{v:.4g}") for v in row] for row in Cm]))


ANALOG = re.compile(r"(^|[^A-Z])(AUDIO|ANALOG|DAC|ADC|AUX\w*|MIC\w*|LINE|HP|SPK\w*|VREF\w?|VMID|VCM|AGND|AVDD|VDDA|[LR]?OUT_?[LR]|[LR]?IN_?[LR])($|[^A-Z])", re.I)


def analog_paths(b: C.Board, T: Trees) -> dict:
    """{path index: why}: the paths that read as analog by a name: their circuit's, their net's, or the
    pin's at either end. With nothing stated these are the listeners the page opens on."""
    pinfn = getattr(b, "pinfn", None) or {}
    out = {}
    for k, p in enumerate(T.paths):
        for what, name in (("its circuit", T.trees[p.tree]["name"]), ("its net", p.net), ("the pin at its end", pinfn.get(p.pad, "")), ("the pin at its root", pinfn.get(p.root, "") if p.kind != "supply" else "")):
            if name and ANALOG.search(name):
                out[k] = f"analog by {what}'s name ({name})"
                break
    return out


CABLE = re.compile(r"conn|hdr|header|usb|jack|socket|mountinghole|mounting_hole|terminal", re.I)


def connectors(b: C.Board, ref: str, comp: dict = None, most: int = 8) -> list:
    """[(part, its pad on the reference net)]: every connector and every mounting hole tied to the
    reference net: where a cable or a chassis meets the board's ground. A part counts by its reference
    (J, CN, P, X, H, MH ...) or its footprint's name; of several reference pads, the first by number."""
    by = {}
    for p in b.pads:
        if p.net == ref and p.layers and (comp is None or _key(p) in comp):
            by.setdefault(p.ref, []).append(p)
    nat = lambda s: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]
    out = []
    for r in sorted(by, key=nat):
        if CONNECTOR.match(r) or (CABLE.search(b.fpname.get(r, "")) and not re.match(r"(U|IC|Q|D|R|C|L|F|FB|SW|Y)\d", r)):
            out.append((r, _key(sorted(by[r], key=lambda p: nat(p.num))[0])))
    return out[:most]


def ground_rows(sv: Solved, conns: list, amps: dict = None, band: dict = None, read_amps: dict = None) -> list:
    """The voltage between two connectors' reference pads, for every pair: per amp of the path that puts
    most there, at each frequency; and with stated currents in volts, every stated current that has a
    level at that frequency added (worst case) and in RSS. A watched pair's voltage is its two pads'
    potentials plus the EMF along the straight line between them at the board (ports())."""
    import numpy as np
    from . import coupling_stated as ST
    if len(conns) < 2 or sv.G is None or not len(sv.watch):
        return []
    idx = {p.id: k for k, p in enumerate(sv.T.paths)}
    n = len(sv.T.paths)
    G0 = {conns[0][0]: np.zeros((len(sv.freqs), n), complex)}
    for w, (r, _) in enumerate(conns[1:]):
        G0[r] = sv.G[:, w, :]
    rows = []
    for x in range(len(conns)):
        for y in range(x + 1, len(conns)):
            (ra, pa), (rb, pb) = conns[x], conns[y]
            g = G0[ra] - G0[rb]
            per, volts = {}, {}
            for fi, f in enumerate(sv.freqs):
                k = int(np.argmax(np.abs(g[fi])))
                z = g[fi, k]
                per[eng(f, "Hz")] = dict(path=sv.T.paths[k].id, ohm=float(f"{abs(z):.3g}"), mostly="resistive" if abs(z.real) >= abs(z.imag) else "magnetic")
                tot, sq, top, ph = 0.0, 0.0, None, False
                for a_, es in (amps or {}).items():
                    lv = sum(ST.level_at(e, f) for e in es) + sum(amp for e in es if e["kind"] == "lines" for ff, amp in e["points"] if abs(ff / f - 1) < 1e-6)
                    v = abs(g[fi, idx[a_]]) * lv
                    if v > 0:
                        tot += v; sq += v * v; ph = ph or any(e["placeholder"] for e in es)
                        if top is None or v > top[1]:
                            top = (a_, v)
                level = lambda es: sum(ST.level_at(e, f) for e in es) + sum(amp for e in es if e["kind"] == "lines" for ff, amp in e["points"] if abs(ff / f - 1) < 1e-6)
                out_ = [a_ for a_, es in (read_amps or {}).items() if level(es) > 0]      # stated currents in paths that were only read: a watched pair has no figure for them
                if top:
                    volts[eng(f, "Hz")] = dict(worst_case_V=float(f"{tot:.3g}"), rss_V=float(f"{math.sqrt(sq):.3g}"), most_from=top[0], placeholder=ph,
                                               stated_currents_summed=sum(1 for a_, es in (amps or {}).items() if level(es) > 0), **(dict(not_summed_paths_not_driven=out_) if out_ else {}))
            rows.append(dict(a=ra, b=rb, pads=[pa, pb], per_amp=per, volts=volts or None))
    return rows


def page_data(b: C.Board, sv: Solved, title: str, notes: list) -> dict:
    """Everything the page shows, as one JSON object: the paths, the matrix at every frequency, the
    ranked couplings, each path's current map (a greyscale PNG per layer, log scale) and the shared map."""
    import numpy as np
    T, g = sv.T, sv.g
    lays = C.stack(b)
    pads = {_key(p): p for p in b.pads}
    step = max(1, int(round(0.15 / sv.d)))                       # maps no finer than 0.15 mm: the page's weight
    def small(a):
        if step == 1:
            return a
        ny, nx = a.shape[0] // step * step, a.shape[1] // step * step
        return a[:ny, :nx].reshape(ny // step, step, nx // step, step).max(axis=(1, 3))
    img, shared = {}, {}
    for fi in sv.pic_f:
        acc = {l: [np.zeros((g.ny, g.nx)), np.zeros((g.ny, g.nx))] for l in lays}
        for ti, t in enumerate(T.trees):
            ks = [k for k, p in enumerate(T.paths) if p.tree == ti]
            for l in lays:
                m = sum(sv.K[(fi, k)][l] for k in ks) / len(ks)
                acc[l][0] += m; acc[l][1] += m * m
        for k in range(len(T.paths)):
            for li, l in enumerate(lays):
                img[f"{fi}:{k}:{li}"] = _b64(small(_level(sv.K[(fi, k)][l])))
        for li, l in enumerate(lays):
            s = np.sqrt(np.maximum(acc[l][0] ** 2 - acc[l][1], 0) / 2)
            shared[f"{fi}:{li}"] = _b64(small(_level(s, full=max(float(s.max()), 1e-12), decades=2.0)))
    groups = groups_of(T.trees, [p.tree for p in T.paths])
    gimg = group_maps(groups, [p.tree for p in T.paths], sv.K, sv.pic_f, lays, small)
    def xy(k):
        p = pads[k]
        return [round(p.x, 3), round(p.y, 3), lays.index(p.layers[0])]
    paths = []
    for k, p in enumerate(T.paths):
        t = T.trees[p.tree]
        paths.append(dict(id=p.id, tree=p.tree, kind=p.kind, net=p.net, how=p.how,
                          name=f"{t['name']}: {p.pad} to {p.gnd}, declared" if p.how == "declared" else f"{t['name']}: {t['root_part']} to {p.id}",
                          pad=xy(p.pad), gnd=xy(p.gnd), root=xy(p.root), shunt=p.shunt))
    h, w = small(np.zeros((g.ny, g.nx))).shape
    meant = {}
    for i, a_ in enumerate(T.trees):
        for j in range(i + 1, len(T.trees)):
            why = intended(a_["name"], T.trees[j]["name"]) if a_["kind"] == T.trees[j]["kind"] == "signal" else ""
            if why:
                meant[f"{i}|{j}"] = why
    zs = sv.Zsrc if sv.Zsrc is not None else np.zeros_like(sv.Z)
    return dict(
        title=title, d=sv.d, freqs=sv.freqs, pic=sv.pic_f, layers=lays,
        box=[g.x0, g.y0, g.nx * g.d, g.ny * g.d], ibox=[g.x0, g.y0, w * step * g.d, h * step * g.d],
        paths=paths, trees=[dict(name=t["name"], kind=t["kind"], root=t["root"], why=t["root_why"], n=len(t["paths"]), nets=t["nets"]) for t in T.trees],
        zr=[np.round(Z.real, 12).ravel().tolist() for Z in sv.Z], zi=[np.round(Z.imag, 12).ravel().tolist() for Z in sv.Z],
        sr=[np.round(Z.real, 12).ravel().tolist() for Z in zs] if np.abs(zs).max() > 0 else None,
        si=[np.round(Z.imag, 12).ravel().tolist() for Z in zs] if np.abs(zs).max() > 0 else None,
        area=[np.round(a, 2).tolist() for a in sv.area], meant=meant,
        img=img, shared=shared, groups=groups, gimg=gimg, notes=notes, ref=T.ref, supply=T.supply, how_supply=T.how_supply,
        solve=dict(seconds=round(sv.seconds, 1), resid=sv.resid, asym=asymmetry(sv), n=len(T.paths)),
        kfull=K_FULL, kdec=K_DECADES)


def proof_cached() -> list:
    """`pcb coupling --proof`'s rows at 0.1 mm, kept in ~/.cache/pcb/coupling-proof.json under the solver's hash:
    solved once per version of the solver, so every run's data file can carry them."""
    import hashlib
    from . import coupling_proof, coupling_stated, coupling_cap
    key = hashlib.sha1(b"".join(Path(m.__file__).read_bytes() for m in (C, coupling_proof, coupling_stated, coupling_cap)) + Path(__file__).read_bytes()).hexdigest()[:16]
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pcb" / "coupling-proof.json"
    try:
        table = json.loads(cache.read_text())
    except (OSError, ValueError):
        table = {}
    if key not in table:
        table = {key: coupling_proof.proofs(0.1)}
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(table, indent=1))
        except OSError:
            pass
    return table[key]


def _sig(v: float, n: int = 4) -> float:
    return float(f"{v:.{n}g}")


def into_listeners(b: C.Board, sv: Solved, stated: list, cap: dict = None, top: int = 3) -> list:
    """Who talks into each listener, frequency by frequency, in ohms (volts on the listener per amp in
    the talker): the stated listeners first, then the paths that read as analog (analog_paths()). Nothing
    here is judged: it is the map of what reaches each listener, whatever currents are later stated. At the
    picture frequencies (the lowest, one in the audio band, the highest); the matrix file has every one."""
    import numpy as np
    T = sv.T
    idx = {p.id: k for k, p in enumerate(T.paths)}
    order = {}
    for r in stated:
        if r["listener"] in idx:                                 # a listener that was only read has no row of the matrix
            order.setdefault(idx[r["listener"]], "a limit is stated for it")
    for k, why in analog_paths(b, T).items():
        order.setdefault(k, why)
    Zc = (sv.Z + np.transpose(sv.Z, (0, 2, 1))) / 2
    Zs = (sv.Zsrc + np.transpose(sv.Zsrc, (0, 2, 1))) / 2 if sv.Zsrc is not None else np.zeros_like(Zc)
    cnet = {n: k for k, n in enumerate(cap["matrix"]["nets"])} if cap else {}
    out = []
    for i, why in order.items():
        p = T.paths[i]
        per = {}
        for fi in sv.pic_f:
            f = sv.freqs[fi]
            rows = []
            for j in sorted((j for j in range(len(T.paths)) if j != i), key=lambda j: -abs(Zc[fi, i, j]))[:top]:
                z, zs = Zc[fi, i, j], Zs[fi, i, j]
                zc = z - zs
                reg = region(sv, fi, i, j)
                rows.append(dict(talker=T.paths[j].id, circuit=T.trees[T.paths[j].tree]["name"], ohm=_sig(abs(z), 3),
                                 mostly="the supply's source impedance" if abs(zs) > 0.5 * abs(z) else ("resistive" if abs(zc.real) >= abs(zc.imag) else "magnetic"),
                                 shared_copper=dict(layer=reg["layer"], centre_mm=reg["centre_mm"]) if reg else None))
            per[eng(f, "Hz")] = rows
        row = dict(listener=p.id, circuit=T.trees[p.tree]["name"], net=p.net, listed_because=why, in_ohms_not_judged=per)
        if cap and p.net in cnet:
            cm = cap["matrix"]["pF"][cnet[p.net]]
            row["capacitance_pF_not_judged"] = [dict(net=cap["matrix"]["nets"][q], pF=_sig(cm[q], 3)) for q in sorted(range(len(cm)), key=lambda q: -cm[q])[:top]
                                                if cap["matrix"]["nets"][q] not in (p.net, T.ref) and cm[q] > 0]
        out.append(row)
    return out


def heard_rows(sv: Solved, top: int = 8) -> list:
    """--only: into each driven path, the paths that were not driven, strongest first, at every frequency:
    volts on the driven path per amp in the other (read the other way round in the solve, the same number
    by reciprocity). Not judged. The whole table is in the matrix file (`heard`)."""
    import numpy as np
    if sv.heard is None:
        return []
    T = sv.T
    out = []
    for i, p in enumerate(T.paths):
        per = {}
        for fi, f in enumerate(sv.freqs):
            z = sv.heard[fi, :, i]
            per[eng(f, "Hz")] = [dict(talker=T.read[j].id, circuit=T.model[T.read[j].tree]["name"], net=T.read[j].net, ohm=_sig(abs(z[j]), 3),
                                      mostly="resistive" if abs(z[j].real) >= abs(z[j].imag) else ("magnetic" if z[j].imag > 0 else "a capacitor both close through"))
                                 for j in np.argsort(-np.abs(z))[:top]]
        out.append(dict(listener=p.id, circuit=T.trees[p.tree]["name"], net=p.net, in_ohms_not_judged=per))
    return out


def named_pairs(sv: Solved, ids: list, st: dict = None, band: dict = None) -> list:
    """Every two of the paths named outright in --only, at every frequency solved: the transfer impedance
    between them (volts on one per amp in the other, the mean of the two directions solved), how far the
    raster can put it off (raster_band(): rel |Z| + k sqrt(|Z_aa Z_bb|)), whether it is resistive, magnetic
    or the supply's source, and, where the stated file gives one of the two a current at that frequency,
    the volts that current puts on the other (a current stated as spectral lines gives none, and the row
    says so in volts_absent). Not judged: a verdict is the listeners' table's."""
    import numpy as np
    from . import coupling_stated as ST
    band = band or dict(rel=0.0, k=0.0)
    idx = {p.id: k for k, p in enumerate(sv.T.paths)}
    Zc = (sv.Z + np.transpose(sv.Z, (0, 2, 1))) / 2
    Zs = (sv.Zsrc + np.transpose(sv.Zsrc, (0, 2, 1))) / 2 if sv.Zsrc is not None else np.zeros_like(Zc)
    amps = (st or {}).get("amps", {})
    out = []
    for q, a_ in enumerate(ids):
        for b_ in ids[q + 1:]:
            i, j = idx[a_], idx[b_]
            at = []
            for fi, f in enumerate(sv.freqs):
                z, zs = Zc[fi, i, j], Zs[fi, i, j]
                zc = z - zs
                own = [abs(complex(sv.Z[fi, k, k].real, max(sv.Z[fi, k, k].imag, 0.0))) for k in (i, j)]       # a path's own copper: no capacitor's reactance
                off = band["rel"] * abs(z) + band["k"] * math.sqrt(own[0] * own[1])
                row = dict(hz=f, ohm=_sig(abs(z)), can_be_off_by_ohm=_sig(off, 2), re_ohm=_sig(z.real), im_ohm=_sig(z.imag),
                           mostly="the supply's source impedance" if abs(zs) > 0.5 * abs(z) else ("resistive" if abs(zc.real) >= abs(zc.imag) else "magnetic"),
                           two_directions_differ_by_ohm=_sig(abs(sv.Z[fi, i, j] - sv.Z[fi, j, i]), 2))
                volts = []
                for t, l in ((a_, b_), (b_, a_)):
                    if any(e["kind"] == "lines" for e in amps.get(t, [])):
                        row.setdefault("volts_absent", []).append(f"{t}'s current is stated as spectral lines: no volts are formed from them here (the listeners' table adds them up)")
                    es = [e for e in amps.get(t, []) if e["kind"] != "lines" and ST.level_at(e, f) > 0]
                    if es:
                        e = max(es, key=lambda e: ST.level_at(e, f))
                        amp = ST.level_at(e, f)
                        volts.append(dict(talker=t, listener=l, amps=amp, said=ST.words(e, "A"), placeholder=bool(e["placeholder"]), volts=_sig(abs(z) * amp), can_be_off_by_V=_sig(off * amp, 2)))
                if volts:
                    row["volts"] = volts
                at.append(row)
            out.append(dict(a=a_, b=b_, circuits=[sv.T.trees[sv.T.paths[k].tree]["name"] for k in (i, j)], at=at))
    return out


def named_lines(rows: list) -> list:
    """named_pairs()'s rows for the terminal: a line a frequency."""
    out = []
    for r in rows:
        out.append(f"    {r['a']} ~ {r['b']}  ({r['circuits'][0]}, {r['circuits'][1]})")
        for x in r["at"]:
            out.append(f"      {eng(x['hz'], 'Hz'):>9}  {eng(x['ohm'], 'ohm'):>9} +-{eng(x['can_be_off_by_ohm'], 'ohm')}  {x['mostly']}" + "".join(
                f"   | {v['talker']} at {eng(v['amps'], 'A')}{' (placeholder)' if v['placeholder'] else ''}: {eng(v['volts'], 'V')} +-{eng(v['can_be_off_by_V'], 'V')} on {v['listener']}" for v in x.get("volts", [])) + "".join(f"   | {w}" for w in x.get("volts_absent", [])))
    return out


def stated_rows(rows: list) -> list:
    """listeners()'s rows as the data file carries them: every figure with its flags."""
    out = []
    for r in rows:
        o = dict(listener=r["listener"], net=r["net"], band_hz=r["band"], limit_V=_sig(r["limit"]), limit_said=r["limit_said"], level_V=r["level"],
                 verdict=r["verdict"], flags=r["flags"], solved_in_band_hz=r["freqs_in_band"])
        o.update(stated_currents_in_band=r.get("stated_in_band", 0), stated_currents_summed=r.get("summed", 0))
        if r.get("listener_read"):
            o["listener_read_not_driven"] = True
        if r.get("not_summed"):
            o["talkers_not_summed"] = r["not_summed"]
        if r["verdict"] is None:
            o["not_judged_because"] = r["why"]
        if "sum_worst" in r:
            o.update(sum_worst_V=_sig(r["sum_worst"]), sum_rss_V=_sig(r["sum_rss"]), margin_dB=round(r["margin_db"], 1),
                     can_be_off_by_V=_sig(r["can_be_off_by"], 2) if r["can_be_off_by"] is not None else None)
            if r["level"]:
                o.update(sum_worst_dB_re_level=round(20 * math.log10(max(r["sum_worst"], 1e-30) / r["level"]), 1), sum_rss_dB_re_level=round(20 * math.log10(max(r["sum_rss"], 1e-30) / r["level"]), 1))
        ts = []
        for t in r["talkers"][:6]:
            q = dict(talker=t["talker"], through=t["through"], mostly="the supply's source impedance" if t["part"] == "source" else t["part"], at_hz=t["f"], volts=_sig(t["volts"], 3),
                     share_of_sum=round(t["volts"] / max(r.get("sum_worst", 0), 1e-30), 3), said=t["said"],
                     flags=[x for x, on in (("placeholder", t["placeholder"]), ("unbanded", t["unbanded"]), ("read", bool(t.get("read")))) if on])
            if t["through"] == "copper":
                q.update(ohm=_sig(t["ohm"], 3), amps=t["amps"], shared_copper=dict(layer=t["where"]["layer"], centre_mm=t["where"]["centre_mm"]) if t["where"] else None)
                if t.get("read"):
                    q.update(read_not_driven=t["read"], absent="the raster's band, the supply source's share and the shared copper's place: they need this path's own solve")
            else:
                q.update(pF=t["pF"], swing_V=_sig(t["swing"], 3), listener_ohm=t["z_ohm"])
            ts.append(q)
        o["talkers"] = ts
        if len(r["talkers"]) > 6:
            o["more_talkers"] = dict(n=len(r["talkers"]) - 6, volts_together=_sig(sum(t["volts"] for t in r["talkers"][6:]), 3))
        if r["not_judged"]:
            o["talkers_not_judged"] = r["not_judged"]
        out.append(o)
    return out


def report(b: C.Board, sv: Solved, D: dict, settings: dict, files: dict) -> dict:
    """The run as numbers an agent can read whole: what reaches each listener, every left-out path, every
    path, the ranked couplings with the copper they are made in, the ground between connectors, the
    settings, the proofs. The full matrices and the maps are in the files it names. Every id here is the
    id the page uses (a path is its end pad; a coupling is A~B)."""
    from . import coupling_stated as ST
    T = sv.T
    out_cap = "the page's name with .cap.json (read whole), .cap.matrix.json, .cap.maps.npz"
    fk = [eng(f, "Hz") for f in sv.freqs]
    pads = {_key(p): p for p in b.pads}
    band = D["band"]
    def pd(k):
        p = pads[k]
        return dict(id=k, x_mm=round(p.x, 3), y_mm=round(p.y, 3), layer=p.layers[0])
    paths = []
    for k, p in enumerate(T.paths):
        a_, r_ = pads[p.pad], pads[p.root]
        X = [float(sv.Z[fi, k, k].imag) for fi in range(len(fk))]
        W = [2 * math.pi * f for f in sv.freqs]
        paths.append(dict(
            id=p.id, circuit=T.trees[p.tree]["name"], kind=p.kind, net=p.net, how=p.how, returns_through="the reference net" if p.via == "ref" else f"a supply ({pads[p.gnd].net})",
            end_is_a_part_to_ground=p.shunt,
            end_pad=pd(p.pad), return_pad=pd(p.gnd), root_pad=pd(p.root), span_mm=round(math.hypot(a_.x - r_.x, a_.y - r_.y), 2),
            R_ohm={fk[fi]: _sig(sv.Z[fi, k, k].real) for fi in range(len(fk))},
            X_ohm={fk[fi]: _sig(X[fi]) for fi in range(len(fk))},
            L_H={fk[fi]: _sig(X[fi] / W[fi]) for fi in range(len(fk)) if X[fi] > 0},
            C_F={fk[fi]: _sig(-1 / (W[fi] * X[fi])) for fi in range(len(fk)) if X[fi] < 0},
            loop_area_mm2={fk[fi]: round(float(sv.area[fi, k]), 1) for fi in range(len(fk))}))
    def rows(kind, fi, most):
        out = []
        for r in D["ranked"][fi][kind][:most]:
            cu = lambda k: abs(complex(sv.Z[fi, k, k].real, max(sv.Z[fi, k, k].imag, 0.0)))        # a path's own copper: no capacitor's reactance
            dg = math.sqrt(cu(r["i"]) * cu(r["j"]))
            row = dict(id=r["id"], a=r["a"], b=r["b"], circuits=[T.trees[T.paths[r["i"]].tree]["name"], T.trees[T.paths[r["j"]].tree]["name"]],
                       ohm_per_amp=_sig(r["ohm"]), can_be_off_by_ohm=_sig(band["rel"] * r["ohm"] + band["k"] * dg, 2), dB_re_1ohm=round(20 * math.log10(max(r["ohm"], 1e-30)), 1),
                       shared_R_ohm=_sig(r["r"]), M_H=_sig(r["m"]), k=round(r["k"], 4),
                       mostly="the supply's source impedance, not copper" if r["part"] == "source" else r["part"], shared_copper=region(sv, fi, r["i"], r["j"]))
            if r["src"] > 0:
                row["of_which_the_supply_source_ohm"] = _sig(r["src"], 3)
            if r["intended"]:
                row["intended"] = r["intended"]
            out.append(row)
        return out
    hi = len(fk) - 1
    big = sorted(range(len(T.paths)), key=lambda k: -sv.area[hi, k])[:6]
    src = getattr(b, "coupling_src", None) or []
    L = D.get("listen") or {}
    return dict(
        tool="pcb coupling", board=D["title"],
        what="every current path on the board, each driven with 1 A against every other: ohms (volts on one path per amp in the other); "
             "with stated currents and limits, each listener judged against its limit band by band",
        coordinates="mm, the board file's own frame (x right, y down); the page's pictures use the same numbers",
        ids="a path is named by its end pad (REF.PAD) or, declared, by its name; a coupling by A~B; the page uses the same ids (its URL #a=..&b=.. shows a pair)",
        how_to_read=dict(
            judged="a figure in volts set against a stated limit: only rows whose flags hold `judged`, in listeners.stated",
            not_judged="everything in ohms, pF or mm2: no current, impedance or limit was stated for it, and the tool invents none",
            placeholder="a stated number nobody has ruled on: any verdict resting on it is provisional",
            unbanded="a stated number with no frequency band: taken as said at every frequency",
            assumed_default="the tool's own default stood in for a figure nobody stated (a regulator's output impedance): see sources",
            coarse="solved on a coarse raster (--quick): see accuracy",
            read="a figure between a driven path and one that was only read (--only): the ohms are whole; its raster band, the source's share and the shared copper's place are absent, "
                 "and a row that needs them is not judged. stated_currents_summed of stated_currents_in_band says how many of the stated talkers a row adds up",
            too_close_to_call="the sum is within the raster's error of its limit: no pass or over is given"),
        settings=settings, files=files,
        **(dict(named_pairs=dict(note="--only: every two of the paths named outright there, at every frequency solved: ohms are volts on one per amp in the other (the mean of the "
                                      "two directions solved); can_be_off_by_ohm is the raster's band; volts where the stated file gives one of the two a current at that frequency. Not judged",
                                 rows=D["named"])) if D.get("named") else {}),
        accuracy=dict(band, model="|dZ| <= rel |Z| + k sqrt(|Z_aa Z_bb|); every coupling row carries its can_be_off_by_ohm, every judged sum its can_be_off_by_V",
                      thin_tracks="each track reads the resistance its width and length say, whatever its angle to the raster (stair_factor)"),
        solve=dict(paths=len(T.paths), driven_only=[p.id for p in T.paths] if T.model is not None else None, paths_read_not_driven=len(T.read), derived=sum(1 for p in T.paths if p.how == "derived"), declared=[p.id for p in T.paths if p.how == "declared"],
                   seconds=round(sv.seconds, 1), gmres_true_residual=sv.resid,
                   reciprocity_worst=asymmetry(sv), reference_net=T.ref, supplies=T.supply, supplies_from=T.how_supply, said=[s for s in T.said if "ends left out" not in s]),
        left_out=dict(note="every end that did not become a path, with its reason; an end is a pad of a part that also has a pad on the reference net or a supply",
                      rows=T.left),
        listeners=dict(
            note="stated: each limit of the stated file, band by band: every stated talker's largest contribution inside the band, their sum as worst case "
                 "(magnitudes added; the verdict is taken on it) and as root sum of squares. into_each: who talks into each listener at the lowest frequency, one in the audio band and the highest, in ohms, judged or not",
            stated_file=L.get("file"), stated=stated_rows(L.get("rows") or []), into_each=into_listeners(b, sv, L.get("rows") or [], D.get("cap")),
            **(dict(from_paths_not_driven=dict(
                note=f"--only: {len(T.paths)} paths were driven and the board's other {len(T.read)} were read against them, never driven. Volts on the driven path per amp in "
                     "the other, the strongest at each frequency; by reciprocity the same number as the driven path's amp puts on the other. Whatever the copper, the "
                     "capacitors and the sources carry is in it and not split out. A figure's raster band needs the other path's own impedance, which is not solved: "
                     "name it in --only to have its row, its band and its picture. Two paths that were both not driven have no figure on this run",
                rows=heard_rows(sv))) if sv.heard is not None else {})),
        ground_between_connectors=dict(
            note="the voltage between two connectors' (and reference-tied mounting holes') reference pads per amp in the path that puts most there: what drives "
                 "current onto a cable. Read along the straight line between the two pads at the board. In ohms it is not judged; `volts` appears with stated currents",
            connectors=[dict(part=r, pad=k) for r, k in D.get("conns") or []], rows=D.get("ground") or []),
        sources=dict(note="a supply's source impedance stands only at a pad that is a source: a regulator's output, a connector that brings the supply in. "
                          "What it adds to a coupling is given beside the copper's (of_which_the_supply_source_ohm) and is never in M_H", rows=src),
        circuits=[dict(name=t["name"], kind=t["kind"], nets=t["nets"], root=t["root"], root_why=t["root_why"], paths=t["paths"]) for t in T.trees],
        paths_note="R_ohm and X_ohm are the path's own impedance; L_H is given where the path is inductive (X > 0), C_F where capacitors carry it (X < 0): "
                   "the capacitance that reactance amounts to. loop_area_mm2 is |magnetic moment| per amp",
        paths=paths,
        couplings_between_circuits={fk[fi]: rows("between", fi, 6) for fi in range(len(fk))},
        intended_pairs=dict(note="pairs meant to run together (a differential pair, two nets of one bus), kept out of couplings_between_circuits",
                            **{fk[fi]: rows("intended", fi, 4) for fi in (0, hi)}),
        couplings_inside_one_supply={fk[fi]: rows("within", fi, 6) for fi in range(len(fk))},
        capacitance=(dict(note="net-to-net capacitance from an electrostatic solve (pcb.coupling_cap); a pair one raster cell apart or less is raster-limited. "
                               "In pF it is not judged; with `volts NET` and `z PAD` stated it is in volts in listeners.stated",
                          raster_mm=D["cap"]["d"], er=D["cap"]["er"], er_from=D["cap"]["er_from"],
                          pairs=[dict(id=r["id"], a=r["a"], b=r["b"], pF=r["pF"], where=r["at"], cells_apart=r["cells_apart"]) for r in D["cap"]["pairs"]],
                          files=out_cap) if D.get("cap") else dict(pairs=None, note="not solved on this run: pcb coupling BOARD --cap")),
        small_loop_estimate=dict(
            note=f"not judged, and not a prediction of an emissions test. Each path's loop area is in paths[].loop_area_mm2; here the largest at {fk[hi]}, with the far field "
                 f"of a small loop in free space at {RAD_R:g} m per amp, E = 1.316e-14 f^2 A / r. Valid only for the board's own loops (differential mode), small against "
                 "the wavelength, in free space: a cable driven by the ground voltage between connectors (above) is usually the larger source and is not in it",
            rows=[dict(path=T.paths[k].id, circuit=T.trees[T.paths[k].tree]["name"], area_mm2=round(float(sv.area[hi, k]), 1),
                       V_per_m_per_amp=_sig(e_field(float(sv.area[hi, k]), sv.freqs[hi]), 3)) for k in big]),
        compared_with=D.get("compare"),
        proofs=dict(note="pcb coupling --proof, 0.1 mm raster: the solver against closed forms", rows=D.get("proofs")),
        capacitors_in_model=[dict(pad=a_, ground_pad=g_, farads=c_, circuit=t["name"]) for t in T.trees for a_, g_, c_ in t.get("caps", [])],
        not_modelled=(["capacitors (--no-caps: open at every frequency, each an end of its own)"] if not any(t.get("caps") for t in T.trees) else []) +
                     ["capacitive coupling in the current solve (the capacitance block is beside it, not in it)", "skin effect (R is the DC sheet's at every frequency)",
                      "a part's own impedance other than a capacitor's and a supply's source (R + j w L at its root)",
                      "common-mode radiation from cables (the ground voltage between connectors is what drives it); a test site's ground plane; a case"])


def _dump(o, ind=0) -> str:
    """JSON with one row a line: a list of objects keeps each object on its own line, so the file stays
    short enough to read whole and a row can be found by grep."""
    pad = " " * ind
    if isinstance(o, dict) and ind < 3:
        return "{\n" + ",\n".join(f"{pad} {json.dumps(k)}: {_dump(v, ind + 1)}" for k, v in o.items()) + f"\n{pad}}}"
    if isinstance(o, list) and o and all(isinstance(x, dict) for x in o):
        return "[\n" + ",\n".join(f"{pad} {json.dumps(x)}" for x in o) + f"\n{pad}]"
    return json.dumps(o)


def write_page(b: C.Board, sv: Solved, out: Path, title: str, notes: list, settings: dict = None, extra: dict = None, against=None) -> dict:
    """The page, the data file an agent reads (OUT.json), the matrices and the maps. extra: what the run
    adds to the page's data: listen {file, rows}, conns, ground. against: another run's data file, set
    beside this one (coupling_stated.compare()) in the data file and on the page."""
    import numpy as np
    from . import coupling_stated as ST
    D = page_data(b, sv, title, notes)
    D["ranked"] = [ranked(sv, fi) for fi in range(len(sv.freqs))]
    D["proofs"] = proof_cached()
    D["cap"] = getattr(b, "coupling_cap", None)
    D["settings"] = settings or {}
    D["band"] = ST.raster_band(sv.d)
    D["left"] = sv.T.left
    D["src"] = getattr(b, "coupling_src", None) or []
    D.update(extra or {})
    lays = D["layers"]
    x0, y0, w, h = D["box"]
    panels = []
    for li, l in enumerate(lays):
        side = "top" if li == 0 else ("bottom, seen from the top" if li == len(lays) - 1 else "inner")
        panels.append(
            f'<figure class="panel"><figcaption>{_esc(l)} <span>{side}</span></figcaption>'
            f'<svg class="board" data-layer="{li}" viewBox="{x0:.3f} {y0:.3f} {w:.3f} {h:.3f}" xmlns="http://www.w3.org/2000/svg">'
            f'<g class="cu">{board_svg(b, l, sv.T.ref, sv.T.supply)}</g>'
            f'<image class="ov" x="{D["ibox"][0]:.3f}" y="{D["ibox"][1]:.3f}" width="{D["ibox"][2]:.3f}" height="{D["ibox"][3]:.3f}" preserveAspectRatio="none"/>'
            f'<g class="marks"></g></svg></figure>')
    css = Path(__file__).with_name("coupling_page.css").read_text(encoding="utf-8")
    js = Path(__file__).with_name("coupling_page.js").read_text(encoding="utf-8")
    mfile, zfile = out.with_suffix(".matrix.json"), out.with_suffix(".maps.npz")
    files = dict(page=out.name, matrix=mfile.name + ": ids, freqs_hz, re and im [frequency][row][column] ohms: volts at the row's path per amp into the column's",
                 maps=zfile.name + ": numpy; K_<f index>_<path index>_<layer> is |K| per amp (1/mm) per cell, half precision, zero under 2e-4; cell (j, i) is at x0 + (i + 0.5) d, y0 + (j + 0.5) d")
    slim = report(b, sv, D, settings or {}, files)
    slim["families"] = dict(note="the everything-at-once picture colours each circuit by its family", rows=[dict(name=g_["name"], circuits=[sv.T.trees[ti]["name"] for ti in g_["trees"]]) for g_ in D["groups"]])
    mfile.write_text(json.dumps(dict(ids=[p.id for p in sv.T.paths], freqs_hz=sv.freqs,
                                     re=[[[float(f"{v:.5g}") for v in row] for row in Z.real] for Z in sv.Z],
                                     im=[[[float(f"{v:.5g}") for v in row] for row in Z.imag] for Z in sv.Z],
                                     **(dict(heard=dict(note="[frequency][row: a path not driven][column: a driven path, in ids' order] ohms: volts on the row's path per amp in the column's",
                                                        rows=[p.id for p in sv.T.read],
                                                        re=[[[float(f"{v:.5g}") for v in row] for row in Z.real] for Z in sv.heard],
                                                        im=[[[float(f"{v:.5g}") for v in row] for row in Z.imag] for Z in sv.heard])) if sv.heard is not None else {}))), encoding="utf-8")
    np.savez_compressed(zfile, x0=sv.g.x0, y0=sv.g.y0, d=sv.g.d, freqs=np.array(sv.freqs), ids=np.array([p.id for p in sv.T.paths]),
                        **{f"K_{fi}_{k}_{l}": np.where(m < K_FULL * 1e-4, 0, m).astype(np.float16) for (fi, k), ms in sv.K.items() for l, m in ms.items()})
    if against:
        out.with_suffix(".json").write_text(_dump(slim), encoding="utf-8")
        D["compare"] = slim["compared_with"] = ST.compare(against, out.with_suffix(".json"))
    D["into"] = slim["listeners"]["into_each"]
    D["stated"] = slim["listeners"]["stated"]
    page = {k: v for k, v in D.items() if k not in ("proofs", "settings", "listen", "named")}
    if page.get("cap"):
        page["cap"] = {k: v for k, v in page["cap"].items() if k != "matrix"}
    html = PAGE.replace("@TITLE@", _esc(title)).replace("@CSS@", css).replace("@PANELS@", "".join(panels)) \
        .replace("@DATA@", json.dumps(page, separators=(",", ":")).replace("</", "<\\/")).replace("@JS@", js)
    out.write_text(html, encoding="utf-8")
    out.with_suffix(".json").write_text(_dump(slim), encoding="utf-8")
    return slim


# ---------------------------------------------------------------- the verb

WIDE = [20.0, 1e3, 2e4, 1e6, 1e7]
PRESET = {"wide": WIDE, "audio": [20.0, 200.0, 1e3, 5e3, 2e4, 1e5], "emi": [1e5, 1e6, 1e7, 3e7]}      # a band's own frequencies when none are asked for


def _only(a, T: Trees, stated, b, names) -> Trees:
    """--only: the paths named (and, for the word `stated`, the stated file's listeners and talkers) as
    the driven ones; narrowed()."""
    from . import coupling_stated as ST
    have = {p.id for p in T.paths}
    ids = []
    for w in [x for s_ in a.only for x in s_.replace(",", " ").split()]:
        if w == "stated":
            if not stated:
                raise SystemExit("pcb coupling --only stated: there is no stated file (NAME.coupling beside the circuit file, or --stated FILE)")
            st = ST.read_stated(stated, T, {_key(p) for p in b.pads}, set(names))
            got = list(st["limits"]) + list(st["amps"])
            if not got:
                raise SystemExit(f"pcb coupling --only stated: {stated} states no limit and no current on a path of this board")
            ids += got
        elif w in have:
            ids.append(w)
        else:
            why = next((x["why"] for x in T.left if x["id"] == w), None)
            near = sorted(k for k in have if k.split(".")[0] == w.split(".")[0])
            raise SystemExit(f"pcb coupling --only: {w} is not the end of a path" + (f": it was left out ({why})" if why else "") +
                             (f"; {w.split('.')[0]}'s paths end at {' '.join(near)}" if near else "") + ". `pcb coupling BOARD --paths` lists them")
    a.named = list(dict.fromkeys(w for s_ in a.only for w in s_.replace(",", " ").split() if w != "stated"))
    ids = list(dict.fromkeys(ids))
    N = narrowed(T, ids)
    print(f"  --only: {len(N.paths)} paths are driven ({' '.join(p.id for p in N.paths)}); the other {len(N.read)} are read against them, never driven. "
          "Each driven path's row of the matrix is whole (reciprocity); two paths that are both not driven have no figure on this run")
    return N


def _hz(f: float) -> str:
    """A frequency as --at reads it: 20, 20k, 1.536M."""
    return f"{f / 1e6:g}M" if f >= 1e6 else (f"{f / 1e3:g}k" if f >= 1e3 else f"{f:g}")


def one_pair(a, pa: str, pb: str, fr: list) -> str:
    """The command that asks this board, as this run models it, about two paths alone: this run's own
    options that change the model, --only the two, --at the run's lowest and highest frequency."""
    import shlex
    w = ["pcb", "coupling", shlex.quote(str(a.file))]
    if a.stated:
        w += ["--stated", shlex.quote(str(a.stated))]
    for r in a.root or []:
        w += ["--root", shlex.quote(r)]
    for c in a.cut or []:
        w += ["--cut", shlex.quote(c)]
    if a.grid:
        w += ["--grid", f"{a.grid:g}"]
    elif a.quick or a.long:
        w += ["--quick" if a.quick else "--long"]
    if a.no_caps:
        w += ["--no-caps"]
    if a.esr != ESR:
        w += ["--esr", f"{a.esr:g}"]
    if a.source_z != f"{SOURCE_Z[0]:g},{SOURCE_Z[1]:g}":
        w += ["--source-z", a.source_z]
    if a.no_circuit:
        w += ["--no-circuit"]
    return " ".join(w + ["--only", shlex.quote(f"{pa},{pb}"), "--at", ",".join(dict.fromkeys(_hz(f) for f in (fr[0], fr[-1])))])


def _say(*a_, **k_):
    """print, and out at once: a solve that takes minutes says where it is as it goes, into a pipe too."""
    print(*a_, **k_, flush=True)


def plan(a) -> tuple:
    """(frequencies, raster mm) from the options: a band's preset frequencies, or --from/--to/--points
    (one point a decade when --points is not given, two with --long); --quick is the band's two ends and
    its middle on a 0.2 mm raster, --long 0.1 mm; --at HZ,HZ is the frequencies themselves."""
    lo, hi = BANDS[a.band]
    if a.f_from:
        lo = num(a.f_from)
    if a.f_to:
        hi = num(a.f_to)
    if hi < lo:
        raise SystemExit(f"pcb coupling: --from {eng(lo, 'Hz')} is above --to {eng(hi, 'Hz')}")
    own = bool(a.f_from or a.f_to)
    if getattr(a, "at", None):
        if own or a.points:
            raise SystemExit("pcb coupling: --at names the frequencies outright; --from, --to and --points lay out a band. One or the other")
        fr = [num(x) for s_ in a.at for x in s_.replace(",", " ").split()]
    elif a.points:
        fr = freqs_of(lo, hi, a.points)
    elif a.quick:
        fr = [float(f"{f:.2g}") for f in (lo, math.sqrt(lo * hi), hi)]
    elif a.long:
        fr = freqs_of(lo, hi, 2)
    else:
        fr = freqs_of(lo, hi, 1) if own else list(PRESET[a.band])
    d = a.grid or (0.2 if a.quick else (0.1 if a.long else 0.15))
    return sorted(set(fr)), d


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>@TITLE@</title><style>@CSS@</style></head><body>
<header class="top"><div class="meta" id="meta"></div><h1 id="h1"></h1><p class="lead" id="lead"></p></header>
<main>
<section class="listen" id="listen">
 <h2 id="lh2">The listeners</h2><p class="note" id="lnote"></p>
 <div class="cards" id="lcards"></div>
 <details id="intowrap"><summary>What reaches each listener, in ohms (not judged)</summary><p class="note">Volts on the listener for each amp in the talker, whoever the talker is: the three strongest at each frequency. Not judged: no current is stated for these. Tap a talker to see the two on the board.</p><div class="seg" id="lf"></div><div class="cards" id="icards"></div></details>
</section>
<section class="view">
 <div class="bar">
  <div class="seg" id="viewsel"></div>
  <div class="seg" id="fsel"></div>
  <div class="legend" id="legend"></div>
  <div class="seg zoom"><button id="zin" title="zoom in">+</button><button id="zout" title="zoom out">&minus;</button><button id="reset" title="back to the whole board">whole board</button></div>
 </div>
 <div class="pickbar"><label class="pa" for="pickA">Orange</label><select id="pickA"></select><label class="pb" for="pickB" id="pickBl">Blue</label><select id="pickB"></select><button id="swap" title="swap orange and blue">swap</button></div>
 <div class="panels">@PANELS@</div>
 <p class="note zhint">Pinch or scroll to zoom, drag to move; both pictures move together.</p>
 <div class="cap"><div id="cap"></div><div id="capnum"></div></div>
 <div class="how">
  <div><b>The colour is current.</b> Dark copper carries a lot of it, pale copper a little, grey copper none. The left picture is the top of the board, the right one is the bottom, seen from above.</div>
  <div><b>Orange talks, blue listens.</b> Each carries a 1 A test current out along its track and back through ground. Where the two run through the same copper it goes dark: that is where one is heard by the other.</div>
  <div><b>The number is how much.</b> Ohms here means volts on the listener for each amp in the talker; smaller is quieter. At low frequency circuits couple through copper they share. At high frequency they couple magnetically, just by running side by side.</div>
 </div>
</section>
<section class="focusbar"><label for="focus">Show the strongest pairs on</label> <select id="focus"></select> <span class="note">Pick a part to see only what couples into or out of it: the codec for an audio question, a connector for what leaves the board.</span></section>
<section class="lists">
 <div class="list"><h2>Which circuits talk to each other most</h2><p class="note">In ohms, not judged. Tap a row to see the pair on the board. The bar is how strong, on a log scale.</p><div class="seg" id="rf1"></div><label class="chk"><input type="checkbox" id="meant"> <span id="meantl"></span></label><ol id="between"></ol></div>
 <div class="list" id="gndlist" hidden><h2>Ground between connectors</h2><p class="note">The voltage between two connectors' ground pads for each amp in the path that puts most there: what pushes current onto a cable. Tap a row to see that path's current.</p><div class="seg" id="rf3"></div><ol id="gndol"></ol></div>
 <div class="list" id="caplist" hidden><h2>Nets tied by capacitance</h2><p class="note">Copper of two nets lying close: a fast edge on one pushes charge onto the other. In picofarads, not judged unless a swing and the listener's impedance are stated; tap a row to see where.</p><ol id="capol"></ol></div>
 <div class="list"><h2>Parts that share one supply's copper</h2><p class="note">Two parts fed by the same supply: what one draws shows up at the other through the copper they both use.</p><div class="seg" id="rf2"></div><ol id="within"></ol></div>
</section>
<section class="more">
 <details id="cmp" hidden open><summary id="cmps">Against the other layout</summary><p class="note" id="cmpnote"></p><div class="tablebox"><table id="cmptab"></table></div><div class="tablebox"><table id="cmptab2"></table></div></details>
 <details><summary>Every pair at once, as a heatmap</summary><p class="note">Each square is one pair of paths; darker is stronger. Hover or tap a square, click it for the picture. Grouped by circuit; the diagonal is each path against itself.</p><div class="seg" id="mf"></div><div id="mwrap"><canvas id="matrix"></canvas><div id="tip"></div></div><p class="note">White is 3 micro-ohm or less; the darkest, 3 ohm or more.</p></details>
 <details><summary>Every path, as a table</summary><p class="note">Click a row for its current. R at the lowest frequency solved, the reactance and the loop area at the highest. A path that capacitors carry reads as a capacitance, not an inductance.</p><div class="tablebox"><table id="ptab"></table></div></details>
 <details id="leftd" hidden><summary id="lefts">Paths left out</summary><div id="left"></div></details>
 <details><summary>What is and is not in the model</summary><div id="notes"></div></details>
</section>
</main>
<script id="data" type="application/json">@DATA@</script><script>@JS@</script></body></html>
"""


def notes_for(T: Trees, sv: Solved, esr: float = ESR, src: list = None, judged: int = 0) -> list:
    from . import coupling_stated as ST
    ncap = sum(len(t.get("caps", [])) for t in (T.model or T.trees)) + len(T.also.get("caps", []))
    dec = [p.id for p in T.paths if p.how == "declared"]
    rail = [p.id for p in T.paths if p.via == "rail" and p.how != "declared"]
    band = ST.raster_band(sv.d)
    out = [
        "<span class='tag'>what a path is</span>A loop: from a root pad along its net to an end pad, through the part there to that part's ground pad, and back to the root through "
        f"<b>{_esc(T.ref)}</b>. " + (f"{len(T.paths) - len(dec)} paths were found on the board" + (f"; {len(dec)} declared in the stated file ({_esc(', '.join(dec))})." if dec else "; none was declared.")) +
        (f" {len(rail)} close through a supply pad, their part having no pad on {_esc(T.ref)} ({_esc(', '.join(rail[:8]))}{' …' if len(rail) > 8 else ''})." if rail else "") +
        f" Supplies: {_esc(', '.join(T.supply) or 'none')} ({_esc(T.how_supply)}).",
        "<span class='tag'>what the numbers are</span>Each path driven with 1 A, the others open: the impedance matrix in ohms. Off the diagonal, the volts one path puts on another per amp: "
        "the real part is copper the two share (flat down to DC), the imaginary part is w M (magnetic, rising with frequency). k is |Z| against the two paths' own |Z|: 1 would be the same loop.",
        ("<span class='tag'>what is judged</span>" + (f"{judged} listener bands are set against stated limits: every stated talker's largest contribution inside the band, added up as a worst case "
         "(the verdict) and as a root sum of squares. " if judged else "Nothing is judged on this run: no current and no limit is stated. ") +
         "Everything in ohms, picofarads or mm² is not judged, and the tool invents no current, impedance or limit to judge it by. "
         "A slot or a gap is never a finding; it shows only as where a current is seen to go round."),
        "<span class='tag'>proven</span>The solver against closed forms, each error a number: <code>pcb coupling --proof</code> (a strip's resistance, a thin track's at an angle, the four-point voltage on a sheet, "
        "the ground voltage between two connectors, the mutual inductance of two loops, reciprocity, a capacitor in a loop and two sharing a current, a capacitance in volts, a loop's moment against its area, and pcb current's trace over a plane).",
        "<span class='tag'>the raster</span>" + _esc(f"{sv.d:g} mm. Each track reads the resistance its width and length say, whatever its angle to the raster. {band['note'][0].upper() + band['note'][1:]}: "
                                                     "a weak term is the small difference of two paths' ground potentials, and that is what a raster gets wrong. No verdict is given inside that band of its limit."),
        ("<span class='tag'>capacitors</span>" + _esc(f"{ncap} capacitors are in the model: each its value from the board, {esr * 1e3:g} mOhm in series (a ceramic's order, "
         "not a datasheet's figure: --esr), the inductance of its own body. A circuit's current returns through them as far as their impedance at that frequency allows, "
         "so a supply pin's high-frequency current closes in its bypass capacitor and not at the regulator. A capacitor in series in a signal is a plain link. "
         "A path that capacitors carry reads as a capacitance, not as a negative inductance.")
         if ncap else "<span class='tag red'>capacitors open</span>--no-caps: every capacitor is open at every frequency and an end of its own, so above the frequency where a bypass "
         "capacitor takes over, a supply path's current is not the real one."),
        "<span class='tag'>loop area</span>" + _esc("Each path's magnetic moment per amp, in mm² (a track over its return in a plane counts by length x height), is in the path table. "
        f"The data file also gives the far field of the largest as small loops in free space at {RAD_R:g} m; that is an estimate for the board's own loops only and nothing is judged by it. "
        "What drives a cable is the ground voltage between connectors."),
        "<span class='tag red'>not modelled</span>Capacitive coupling inside the current solve (the Capacitance view is solved beside it). Skin effect: R is the DC sheet's at every frequency. "
        "A part's own impedance, other than a capacitor's and a supply's source.",
        "<span class='tag'>sources</span>" + (_esc("A source's impedance stands only at a pad that is a source. " + "; ".join(
            f"{r['circuit']} at {r['pad']}: {eng(r['ohm'], 'Ω')} and {eng(r['henry'], 'H')} in series ({r['said']})" if r["ohm"] or r["henry"] else f"{r['circuit']} at {r['pad']}: {r['said']}" for r in src)
            + ". What a source's impedance adds to a coupling is shown apart from the copper's and is never counted as magnetic coupling. A signal's root is a plain link.") if src
            else "Every root is a short to the reference net at every frequency."),
        "<span class='tag'>roots</span>" + "; ".join(f"{_esc(t['name'])}: {_esc(t['root'])} ({_esc(t['root_why'])})" for t in T.trees if t["kind"] == "supply") +
        ". A signal circuit's root is its end on the part with the most pads.",
        "<span class='tag'>one ground pin</span>Each end closes through its part's nearest ground pad. Two signals of one chip that close through the same ground pin share that pin's "
        "escape copper: the few milliohms that many pairs of one chip's signals show at low frequency is that pin, and it is real.",
    ]
    if any("left open" in s for s in T.said):
        out.append("<span class='tag'>left open</span>" + _esc("; ".join(s for s in T.said if "ends left out" not in s)) + ".")
    if sv.skipped:
        out.append("<span class='tag'>links without a strip</span>" + _esc(", ".join(f"{a_}:{b_} ({why})" for a_, b_, why in sv.skipped)) + ": joined, with no inductance of their own.")
    out.append(f"<span class='tag'>this solve</span>{len(T.paths)} paths, {sv.d:g} mm raster, GMRES to a true residual of {sv.resid:.0e}, {sv.seconds:.0f} s. "
               f"Reciprocity (Z<sub>ij</sub> = Z<sub>ji</sub>, which the physics has and a solve only approaches): worst difference {asymmetry(sv):.1e} of the two paths' own impedance.")
    return out


def run(a) -> int:
    from . import coupling_stated as ST
    C.lines_out()
    if a.proof:
        from . import coupling_proof
        return coupling_proof.run(a)
    if a.compare:
        c = ST.compare(a.compare[0], a.compare[1])
        print("\n".join(ST.compare_lines(c)))
        if a.o:
            Path(a.o).write_text(_dump(c), encoding="utf-8")
            print(f"  the numbers: {a.o}")
        return 0
    if not a.file:
        raise SystemExit("pcb coupling: which board? pcb coupling BOARD.kicad_pcb  (pcb coupling --help)")
    if a.against and not Path(a.against).exists():
        raise SystemExit(f"pcb coupling --against: no file {a.against} (another run's coupling-BOARD.json)")
    bp = Path(a.file)
    b = C.read(bp)
    b.pinfn = pin_names(bp)
    b.edge_arcs = edge_arcs(bp)
    cuts = [cut_poly(c) for c in (a.cut or [])]
    b.cuts = cuts
    fr, d = plan(a)
    power, circ = (None, None) if a.no_circuit else power_line(bp)
    with cut_raster():
        return _run(a, bp, b, fr, d, power, circ, cuts)


def _run(a, bp, b, fr, d, power, circ, cuts) -> int:
    import numpy as np
    from . import coupling_stated as ST
    L, names, g, cells = C.raster(b, d)
    comp = components(b, L, names, g, cells)
    roots = dict(r.split("=", 1) for r in (a.root or []))
    stated = Path(a.stated) if a.stated else (Path(circ).with_suffix(".coupling") if circ else None)
    if a.stated and not stated.exists():
        raise SystemExit(f"pcb coupling --stated: no file {stated}")
    stated = stated if stated and stated.exists() else None
    pre = ST.pre_stated(stated)
    b.raster_d = d
    T = derive(b, power, comp, roots, {} if a.no_caps else cap_values(b), pre["root_pads"], pre["declared"], pre["feeds"], pre["links"])
    if pre["ohms"]:
        print(f"  {len(pre['ohms'])} series parts stand at a stated resistance ({stated.name}: `ohms`): " + ", ".join(f"{a_}-{b_} {eng(v, 'ohm')}" for (a_, b_), v in pre["ohms"].items())
              + "; every other series part is a plain link")
    if pre["links"]:
        print(f"  {len(pre['links'])} links said in {stated.name} (a part that conducts between two pads its footprint does not join): " + ", ".join(f"{a_}-{b_}" for a_, b_ in pre["links"]))
    stem = bp.stem + (f" with {len(cuts)} cut{'s' if len(cuts) > 1 else ''}" if cuts else "")
    out = Path(a.o) if a.o else bp.with_name(f"coupling-{bp.stem}.html")
    dec = [p.id for p in T.paths if p.how == "declared"]
    print(f"pcb coupling {bp.name}: {len(T.paths)} paths in {len(T.trees)} circuits ({len(T.paths) - len(dec)} found on the board, {len(dec)} declared"
          + (": " + ", ".join(dec) if dec else "") + f"), reference {T.ref}; supplies {', '.join(T.supply) or 'none'} ({T.how_supply}" + (f", {circ}" if circ else "") + ")")
    for s in T.said:
        if "ends left out" not in s:
            print(f"  {s}")
    if T.left:
        print(f"  {len(T.left)} ends left out:")
        for x in T.left:
            print(f"    {x['id']} ({x['net']}): {x['why']}")
    rail = [p.id for p in T.paths if p.via == "rail" and p.how != "declared"]
    if rail:
        print(f"  {len(rail)} paths close through a supply pad (their part has no pad on {T.ref}): {' '.join(rail)}")
    ncap = sum(len(t.get("caps", [])) for t in (T.model or T.trees)) + len(T.also.get("caps", []))
    if ncap:
        print(f"  {ncap} capacitors are in the model (C, {a.esr * 1e3:g} mOhm in series, the body's own inductance): the current returns through them, they are not ends")
    if a.paths:
        for t in T.trees:
            print(f"  {t['kind']:8} {t['name']:22} root {t['root']:9} ({t['root_why']}): " + " ".join(t["paths"]))
        return 0
    if a.only:
        T = _only(a, T, stated, b, names)
    out.parent.mkdir(parents=True, exist_ok=True)                              # before the solve: a page with nowhere to go is found out now, not after it
    if len(T.paths) < (1 if T.read else 2):
        print("  fewer than two paths: nothing to solve. A path needs a net with two ends, each a part that also has a pad on the reference net or a supply; "
              "`path NAME FROM_PAD TO_PAD` in the stated file declares one.")
        return 2
    st = ST.read_stated(stated, T, {_key(p) for p in b.pads}, set(names)) if stated else None        # before the solve: a wrong pad stops it here
    if st and st["skipped"]:
        print(f"  {stated.name}: no path ends at {', '.join(dict.fromkeys(st['skipped']))} on this run; those lines are skipped")
    if st and (st["read_amps"] or st["read_limits"]):
        print(f"  {stated.name}: stated on paths this run only reads: currents {', '.join(st['read_amps']) or 'none'}; limits {', '.join(st['read_limits']) or 'none'}. A row with one of them carries its sum and no verdict: "
              "the ohms between a driven path and a read one are whole, the raster's band, the source's share and the shared copper's place are absent, and two paths both only read have no figure")
    if st:
        more = ST.extra_freqs(st, fr)
        if more:
            fr = sorted(set(fr) | set(more))
            print(f"  {stated.name} asks for {', '.join(eng(f, 'Hz') for f in more)} as well: inside a limit's band")
    cu = int(sum((L[l] >= 0).sum() for l in L))                # before any solve: a node a copper cell, two bars a node
    ahead_n, fac = fits(len(T.paths), 2 * cu, len(pic_default(fr)), len(L), g.nx * g.ny, about=True, nodes=cu, nfreq=len(fr))
    band = ST.raster_band(d)
    print(f"  this run: {len(T.paths)} paths driven at {len(fr)} frequencies ({', '.join(eng(f, 'Hz') for f in fr)}): {len(T.paths) * len(fr)} solves and {len(fr)} factorisations "
          f"of the nodes' matrix, {d:g} mm raster; a factor takes about {_gb(fac)} at most (estimated from {cu:,} copper cells, {FACTOR_BYTES / 1e3:g} kB a node), " +
          ("the next frequency's is made beside the solve in progress, two held at most" if ahead_n else
           ("one frequency: one factor" if len(fr) == 1 else f"one at a time: two do not fit beside the currents in half of this machine's {_ram() / 1e9:.0f} GB, or it has one core")) + f"; {band['note']}")
    try:
        zdef = tuple(num(x) for x in a.source_z.split(","))
        assert len(zdef) == 2
    except (ValueError, AssertionError):
        raise SystemExit(f"pcb coupling --source-z: want OHMS,HENRIES (5m,0.3u), got {a.source_z!r}")
    src = source_z(T, zdef, st["sources"] if st else None)
    for r in src:
        print(f"  {r['circuit']} is fed at {r['pad']}: " + (f"{eng(r['ohm'], 'ohm')} and {eng(r['henry'], 'H')} in series, " if r["ohm"] or r["henry"] else "") + r["said"])
    b.coupling_src = src
    conns = connectors(b, T.ref, comp)
    watch = [(f"{r}~{conns[0][0]}", k, conns[0][1]) for r, k in conns[1:] if k != conns[0][1]]
    conns = conns[:1] + [c for c in conns[1:] if c[1] != conns[0][1]] if conns else []
    idx = {p.id: k for k, p in enumerate(T.paths)}
    listen = list(dict.fromkeys([idx[v] for v in (st["limits"] if st else {})] + list(analog_paths(b, T))))
    sv = solve(b, T, fr, d, log=_say, esr=a.esr, src=src, watch=watch, listen=listen, talk=[idx[v] for v in (st["amps"] if st else {})],
               limit=a.limit * 60 if a.limit else None, ohms=pre["ohms"])
    sv.src = src
    if cuts:
        cutnote = ("<span class='tag red'>what if</span>This is not the board as it is: the pour was cut on every layer along " +
                   "; ".join(_esc(c) for c in a.cut) + " (--cut, mm), tracks and pads left in place. A what-if, to see what a slot there would do.")
    settings = dict(mode="quick" if a.quick else ("long" if a.long else "default"), band=a.band, freqs_hz=sv.freqs, raster_mm=d, cuts=list(a.cut or []),
                    not_solved=dict(note="frequencies asked for that are in no table here: no figure is given for an unsolved system", limit_minutes=a.limit, rows=sv.unsolved) if sv.unsolved else None,
                    series_ohms=[dict(pads=[a_, b_], ohm=v) for (a_, b_), v in pre["ohms"].items()] or None,
                    circuit_file=str(circ) if circ else None, stated_file=str(stated) if stated else None, python=sys.executable)
    if a.cap:
        print(f"  capacitance between nets, {a.cap_grid:g} mm raster ...")
        b.coupling_cap = cap_data(b, a.cap_grid, T.ref, T.supply, T.how_supply, out, stem)
    cap = getattr(b, "coupling_cap", None)
    rows = ST.listeners(sv, st, cap["matrix"] if cap else None, band) if st else []
    ground = ground_rows(sv, conns, st["amps"] if st else None, band, st.get("read_amps") if st else None)
    notes = notes_for(T, sv, a.esr, src, sum(1 for r in rows if r["verdict"]))
    if sv.unsolved:
        notes.insert(0, "<span class='tag red'>not solved</span>" + _esc("; ".join(f"{eng(u['hz'], 'Hz')}: {u['why']}" for u in sv.unsolved)) + ". Nothing on this page is at those frequencies.")
    if T.model is not None:
        notes.insert(0, "<span class='tag'>--only</span>" + _esc(f"{len(T.paths)} paths were driven ({', '.join(p.id for p in T.paths)}); the board's other {len(T.read)} were read against them, "
                     "never driven, and are in the data file (listeners.from_paths_not_driven), not on this page."))
    if cuts:
        notes.insert(0, cutnote)
    named = named_pairs(sv, getattr(a, "named", None) or [], st, band) if a.only else []
    extra = dict(listen=dict(file=str(stated) if stated else None, rows=rows), conns=conns, ground=ground, named=named)
    D = write_page(b, sv, out, stem, notes, settings, extra, a.against)
    fks = list(D["couplings_between_circuits"])
    if rows:
        print(f"  the listeners, from the currents and limits stated in {stated} (every stated talker's largest contribution inside the band; the verdict on their worst-case sum):")
        for line in ST.listener_lines(rows):
            print(line)
    into = D["listeners"]["into_each"]
    if into:
        show = [fks[k] for k in sv.pic_f[:2]] if len(sv.pic_f) > 2 else [fks[0]]
        print(f"  what reaches each listener, in ohms (volts on it per amp in the talker; not judged), at {' and '.join(show)}:")
        for x in into:
            print(f"    {x['listener']:9} {x['circuit']:10} " + "   |   ".join(", ".join(f"{t['talker']} {eng(t['ohm'], 'ohm')} {t['mostly'].split(',')[0][:9]}" for t in x["in_ohms_not_judged"][fk][:2]) for fk in show)
                  + f"   ({x['listed_because']})")
    hr = (D["listeners"].get("from_paths_not_driven") or {}).get("rows") or []
    if hr:
        show = [fks[k] for k in sv.pic_f]
        print(f"  into each driven path from the {len(T.read)} paths not driven, in ohms (volts on it per amp in the other; not judged), the three strongest at {', '.join(show)}:")
        for x in hr:
            for fk in show:
                print(f"    {x['listener']:9} {fk:>8}  " + "   ".join(f"{t['talker']} ({t['circuit']}) {eng(t['ohm'], 'ohm')} {'capacitor' if t['mostly'].startswith('a cap') else t['mostly']}" for t in x["in_ohms_not_judged"][fk][:3]))
    if ground:
        fk_ = fks[sv.pic_f[1]] if len(sv.pic_f) > 2 else fks[0]
        print(f"  ground between connectors ({', '.join(r for r, _ in conns)}): volts between two connectors' reference pads per amp in the path that puts most there, at {fk_} and {fks[-1]}:")
        for r in sorted(ground, key=lambda r: -r["per_amp"][fks[-1]]["ohm"])[:5]:
            lo_, hi_ = r["per_amp"][fk_], r["per_amp"][fks[-1]]
            v = (r["volts"] or {}).get(fk_)
            print(f"    {r['a']:5} ~ {r['b']:5} {eng(lo_['ohm'], 'ohm'):>10} from {lo_['path']:9} | {eng(hi_['ohm'], 'ohm'):>10} from {hi_['path']:9}"
                  + (f" | with {('the ' + str(v['stated_currents_summed']) + ' stated currents in driven paths (' + str(len(v['not_summed_paths_not_driven'])) + ' more are in paths not driven)') if v.get('not_summed_paths_not_driven') else 'the stated currents'} "
                     f"at {fk_}: {eng(v['worst_case_V'], 'V')} worst case, {eng(v['rss_V'], 'V')} RSS" + (" (placeholder)" if v["placeholder"] else "") if v else ""))
    if cap:
        print("  nets tied by capacitance (pF; not judged unless a swing and the listener's impedance are stated):")
        for r in cap["pairs"][:4]:
            print(f"    {r['a']}  ~  {r['b']}:  {r['pF']:g} pF" + (f", on {r['at']['layer']} near ({r['at']['centre_mm'][0]}, {r['at']['centre_mm'][1]}) mm" if r["at"] else "")
                  + (" (raster-limited: the two are a cell apart or less)" if r["cells_apart"] is not None and r["cells_apart"] <= 1 else ""))
    nm = len(D["intended_pairs"].get(fks[0], []))
    for kind, head in (("couplings_between_circuits", "between circuits"), ("couplings_inside_one_supply", "inside one supply")):
        for fk in (fks[0], fks[-1]):
            print(f"  strongest {head} at {fk} (ohms, not judged" + ("; pairs meant to run together are kept aside, in the data file's intended_pairs" if nm and kind.startswith("couplings_b") else "") + "):")
            for x in D[kind][fk][:4]:
                sc = x["shared_copper"]
                at = f", on {sc['layer']} near ({sc['centre_mm'][0]}, {sc['centre_mm'][1]}) mm" if sc else ""
                print(f"    {x['circuits'][0]} {x['a']}  x  {x['circuits'][1]} {x['b']}:  {eng(x['ohm_per_amp'], 'ohm')} (+-{eng(x['can_be_off_by_ohm'], 'ohm')})  {x['mostly']}, k {x['k']:.3f}{at}")
    if a.against:
        print("\n".join("  " + s for s in ST.compare_lines(D["compared_with"])))
    for u in sv.unsolved:
        print(f"  NOT SOLVED: {eng(u['hz'], 'Hz')}: {u['why']}")
    print(f"  solved in {sv.seconds:.0f} s; reciprocity {asymmetry(sv):.1e}")
    print(f"  the page: {out}\n  the numbers behind it: {out.with_suffix('.json')} (read this one), {out.with_suffix('.matrix.json').name}, {out.with_suffix('.maps.npz').name}")
    if named:
        print("  between the paths named in --only: ohms (volts on one per amp in the other), +- how far this raster can put the figure off; volts where the stated file "
              "gives one of the two a current at that frequency. Not judged (the data file's named_pairs):")
        for line in named_lines(named):
            print(line)
    first = [D["couplings_between_circuits"][fk][0] for fk in fks if D["couplings_between_circuits"][fk]] or [D["couplings_inside_one_supply"][fk][0] for fk in fks if D["couplings_inside_one_supply"][fk]]
    top = max(first, key=lambda x: x["ohm_per_amp"], default=None)       # the strongest pair between circuits at any frequency solved; inside one supply when no two circuits were driven
    pair = (f"one pair: {one_pair(a, top['a'], top['b'], sv.freqs)} (the strongest pair {'between circuits' if any(D['couplings_between_circuits'].values()) else 'inside one supply'} "
            "at any frequency solved); ") if top and len(T.paths) > 2 else ""
    print(f"next: {pair}open the page; `pcb coupling --proof` is the solver against closed forms; `pcb coupling --compare A.json B.json` sets two runs side by side")
    return 0


def add_args(p) -> None:
    p.add_argument("file", nargs="?")
    p.add_argument("--quick", action="store_true", help="0.2 mm raster, three frequencies: a look, in a minute or two. Every figure carries how far that raster can put it off, "
                   "and no verdict is given inside that band of its limit")
    p.add_argument("--long", action="store_true", help="0.1 mm raster, two points a decade")
    p.add_argument("--band", choices=sorted(BANDS), default="wide", help="audio 20 Hz-100 kHz, wide 20 Hz-10 MHz (default), emi 100 kHz-30 MHz")
    p.add_argument("--from", dest="f_from", metavar="HZ", help="the lowest frequency (20, 1k, 1M)")
    p.add_argument("--to", dest="f_to", metavar="HZ", help="the highest frequency")
    p.add_argument("--points", type=float, metavar="N", help="frequencies a decade between them (default one, two with --long)")
    p.add_argument("--at", action="append", metavar="HZ[,HZ]", help="these frequencies and no others (768k,1.536M: a switcher's own frequency and its harmonics); repeatable; not with --from, --to or --points")
    p.add_argument("--grid", type=float, metavar="MM", help="the raster's cell; default 0.15 (0.2 --quick, 0.1 --long)")
    p.add_argument("--root", action="append", metavar="NET=REF.PAD", help="this circuit's root, instead of the one the tool takes; repeatable")
    p.add_argument("--cut", action="append", metavar="X0,Y0,X1,Y1[,W]", help="what if: the pour cut along this line on every layer (mm, the board's own "
                   "coordinates; W wide, default 0.5), tracks and pads kept; the board file is not touched; repeatable")
    p.add_argument("--stated", metavar="FILE", help="stated currents, limits, impedances, swings, sources and declared paths (the lines are in --help): each listener judged "
                   "against its limit band by band; default NAME.coupling beside the circuit file, when it is there")
    p.add_argument("--against", metavar="OTHER.json", help="another run's data file: this run beside it, the same listeners and pairs, ratios, what got quieter and louder; "
                   "in the terminal, the data file and the page")
    p.add_argument("--compare", nargs=2, metavar=("A.json", "B.json"), help="no board, no solve: two runs' data files side by side (-o FILE keeps the numbers)")
    p.add_argument("--cap", action="store_true", help="also the capacitance between every two nets (an electrostatic solve): the pairs tied by capacitance, in pF, drawn on the board; "
                   "in volts on a listener where the stated file gives the talker's swing (`volts`) and the listener's impedance (`z`)")
    p.add_argument("--cap-grid", type=float, default=0.1, metavar="MM", help="the capacitance solve's raster (default 0.1: tracks a cell apart need it)")
    p.add_argument("--no-caps", action="store_true", help="every capacitor open at every frequency and an end of its own (as before capacitors were modelled)")
    p.add_argument("--source-z", default=f"{SOURCE_Z[0]:g},{SOURCE_Z[1]:g}", metavar="OHMS,HENRIES", help="a regulator's output impedance where none is stated, R and L in series "
                   "(default 5m,0.3u: a linear regulator's order, marked assumed wherever it shows; 0,0 a short); `source PAD OHMS HENRIES` in the stated file says one supply's")
    p.add_argument("--esr", type=float, default=ESR, metavar="OHM", help=f"the resistance in series with every capacitor (default {ESR:g})")
    p.add_argument("--only", action="append", metavar="PAD[,PAD]", help="drive only these paths (each by its end pad; `stated`: the stated file's listeners and talkers); "
                   "every other path is read against them, not driven, so the run costs what the paths named cost and not the board's whole matrix; repeatable. "
                   "Every two of the paths named outright are printed last, at each frequency: ohms, the raster's band, volts where a current is stated")
    p.add_argument("--limit", type=float, default=10.0, metavar="MINUTES", help="the time one frequency's solve may take after its matrix is factored (default 10; 0: no limit). A frequency not solved by then is "
                   "left out, with every higher one, and the run says what its residual had reached; the rest of the run is written")
    p.add_argument("--paths", action="store_true", help="list the circuits and their paths, and every end left out with its reason; solve nothing")
    p.add_argument("--no-circuit", action="store_true", help="do not read the circuit file's power line")
    p.add_argument("--proof", action="store_true", help="no board: the solver against closed forms, each error a number")
    p.add_argument("-o", metavar="PAGE", help="the page; default coupling-BOARD.html beside the board (+ .json)")


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="pcb coupling", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_args(p)
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
