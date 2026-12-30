# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Nets from the drawing: what touches what.

A pin tip on a wire, a wire end on another wire, a net label or a power
port on a wire or a pin: one node; labels of one name are one net.
`connect` is shared by the sheet readers, and `_on_segment` and
`_on_wire` are the point-on-a-line tests under it.
"""
from __future__ import annotations

import math


TOL = 0.02          # mm; a coordinate fraction is 1/100000 unit


def _on_segment(a, b, p, tol: float = TOL) -> bool:
    (ax, ay), (bx, by), (px, py) = a, b, p
    if px < min(ax, bx) - tol or px > max(ax, bx) + tol or py < min(ay, by) - tol or py > max(ay, by) + tol:
        return False
    L = math.hypot(bx - ax, by - ay)
    if L < 1e-9:
        return abs(px - ax) <= tol and abs(py - ay) <= tol
    return abs((bx - ax) * (py - ay) - (by - ay) * (px - ax)) / L <= tol


def _on_wire(pts, p) -> bool:
    return any(_on_segment(a, b, p) for a, b in zip(pts, pts[1:]))


class _Grid:
    """Things by where they are, for connect: boxes filed under every grid
    cell they reach, a margin wider than TOL, and `near(p)` the ids filed
    under p's cell, in rising order. Everything within TOL of p is among
    them; the caller still makes its own test. A box that reaches more
    cells than MANY (a long diagonal) is kept aside and is near everything."""
    CELL, PAD, MANY = 5.08, 4 * TOL, 4096

    def __init__(self):
        self.cells: dict = {}
        self.wide: set = set()
        self.memo: dict = {}

    def add_box(self, ident, x0, y0, x1, y1):
        c, m = self.CELL, self.PAD
        i0, i1 = math.floor((x0 - m) / c), math.floor((x1 + m) / c)
        j0, j1 = math.floor((y0 - m) / c), math.floor((y1 + m) / c)
        if (i1 - i0 + 1) * (j1 - j0 + 1) > self.MANY:
            self.wide.add(ident)
            return
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                self.cells.setdefault((i, j), set()).add(ident)

    def near(self, p) -> list:
        key = (math.floor(p[0] / self.CELL), math.floor(p[1] / self.CELL))
        got = self.memo.get(key)
        if got is None:
            got = self.memo[key] = sorted(self.cells.get(key, set()) | self.wide)
        return got


class _UF:
    def __init__(self):
        self.p: dict = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def connect(sc, pin_tips, wires, labels, circuit=None, pin_mid: bool = True, junctions=None, findings=None):
    """Nets from geometry, the way a sheet editor finds them: a pin tip
    on a wire, a wire end on another wire, a label or power port on a
    wire or a pin: one node; labels of one name one net. `pin_tips` is
    [((ref, pin), (x, y))], `wires` a list of point lists, `labels`
    [(name, (x, y))], all in the scene's mm frame. Fills sc.wires and
    sc.trace; returns (nets, errors). Shared by the sheet readers. `pin_mid`: a pin tip in the middle of a wire joins
    it; a KiCad sheet joins a pin only at a wire's end, and its reader
    passes False -- a pin dropped on a passing wire read as a short the
    board did not have (a client board's R17 on K1.A1). `junctions`
    (KiCad): a wire's end in the middle of another wire joins it only where
    a junction dot is; None lets any T join. `findings`,
    a list, gets each error as a dict with its place (pull_report reads
    these; the strings stay what --verbose prints)."""
    # connectivity
    uf = _UF()
    wired = _UF()                       # the same joins less the by-name ones: what one drawn wire reaches
    def join(a, b):
        uf.union(a, b); wired.union(a, b)
    # Who can touch whom is looked up on a grid, and the tests and their order are the ones
    # that ran on every pair: each loop below visits its candidates in the index order the
    # all-pairs loops did, so every join, and so every net and its name, comes out the same.
    # All pairs was 27 s a call on a 564-part sheet, nine calls in one `sch pack`.
    wire_at = _Grid()
    for wi, pts in enumerate(wires):
        for a, b in zip(pts, pts[1:]):
            wire_at.add_box(wi, min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        for e in (pts[0], pts[-1]):
            wire_at.add_box(wi, e[0], e[1], e[0], e[1])
    pin_at = _Grid()
    for pi, (_key, tip) in enumerate(pin_tips):
        pin_at.add_box(pi, tip[0], tip[1], tip[0], tip[1])
    if junctions is not None:
        junction_at = _Grid()
        for ji, j in enumerate(junctions):
            junction_at.add_box(ji, j[0], j[1], j[0], j[1])
    wire_pins: list[list[int]] = [[] for _ in wires]       # each wire's pin tips that can touch it, in pin order
    for pi, (_key, tip) in enumerate(pin_tips):
        for wi in wire_at.near(tip):
            wire_pins[wi].append(pi)
    ends: list[list] = [[("open",), ("open",)] for _ in wires]
    for wi, pts in enumerate(wires):
        uf.find(("w", wi))
        for wj in sorted(set(wire_at.near(pts[0])) | set(wire_at.near(pts[-1]))):
            if wi == wj:
                continue
            other = wires[wj]
            for k, pt in ((0, pts[0]), (1, pts[-1])):
                if _on_wire(other, pt) and (junctions is None
                                            or any(abs(pt[0] - e[0]) <= TOL and abs(pt[1] - e[1]) <= TOL for e in (other[0], other[-1]))
                                            or any(abs(pt[0] - junctions[ji][0]) <= TOL and abs(pt[1] - junctions[ji][1]) <= TOL
                                                   for ji in junction_at.near(pt))):
                    join(("w", wi), ("w", wj))
                    if ends[wi][k][0] == "open":
                        ends[wi][k] = ("wire", wj)
        for pi in wire_pins[wi]:
            key, tip = pin_tips[pi]
            for k, pt in ((0, pts[0]), (1, pts[-1])):
                if abs(tip[0] - pt[0]) <= TOL and abs(tip[1] - pt[1]) <= TOL:
                    ends[wi][k] = ("pin", key[0], key[1], tip)
            if (pin_mid and _on_wire(pts, tip)) or any(abs(tip[0] - e[0]) <= TOL and abs(tip[1] - e[1]) <= TOL for e in (pts[0], pts[-1])):
                join(("w", wi), ("p", key))
    for a, ta in pin_tips:
        uf.find(("p", a))
        for pi in pin_at.near(ta):
            b, tb = pin_tips[pi]
            if a < b and abs(ta[0] - tb[0]) <= TOL and abs(ta[1] - tb[1]) <= TOL:
                join(("p", a), ("p", b))
    on_nothing = []
    for li, (name, pt) in enumerate(labels):
        uf.find(("l", li))
        touched = False
        for wi in wire_at.near(pt):
            pts = wires[wi]
            if _on_wire(pts, pt):
                touched = True
                join(("l", li), ("w", wi))
                for k, e in ((0, pts[0]), (1, pts[-1])):
                    if abs(e[0] - pt[0]) <= TOL and abs(e[1] - pt[1]) <= TOL and ends[wi][k][0] in ("open", "wire"):
                        ends[wi][k] = ("port", name)
        for pi in pin_at.near(pt):
            key, tip = pin_tips[pi]
            if abs(tip[0] - pt[0]) <= TOL and abs(tip[1] - pt[1]) <= TOL:
                touched = True
                join(("l", li), ("p", key))
        uf.union(("l", li), ("name", name))       # labels of one name are one net
        if not touched:
            on_nothing.append((name, pt))

    errors: list[str] = []
    found = findings if findings is not None else []
    wire_net: dict[int, str] = {}
    groups: dict = {}
    for x in list(uf.p):
        groups.setdefault(uf.find(x), []).append(x)
    nets: dict[str, set[tuple[str, str]]] = {}
    labelled = {m[1] for members in groups.values() for m in members if m[0] == "name"}
    unnamed = 0
    for members in groups.values():
        names = sorted({m[1] for m in members if m[0] == "name"})
        pins = {m[1] for m in members if m[0] == "p"}
        wids = [m[1] for m in members if m[0] == "w"]
        if not pins and not wids:
            continue
        if len(names) > 1:
            errors.append(f"nets {', '.join(names)} are joined by a wire")
            # the place: each drawn wire wearing two of the names, and the labels on it
            # that are not the name kept (one short through a by-name join is still one)
            spots: dict = {}
            for m in members:
                if m[0] == "l":
                    spots.setdefault(wired.find(m), []).append(labels[m[1]])
            placed = [s for s in spots.values() if len({n for n, _ in s}) > 1]
            for spot in placed:
                found.append({"kind": "short", "names": sorted({n for n, _ in spot}), "kept": names[0],
                              "labels": [(n, pt) for n, pt in spot if n != names[0]]})
            if not placed:
                found.append({"kind": "short", "names": names, "kept": names[0], "labels": []})
        if names:
            name = names[0]
        elif circuit is not None and pins:
            # An unlabelled net keeps the name the circuit file already had
            # for one of its pins, so a pull does not renumber every N$ on
            # the sheet. It may not take a name another group has taken:
            # two nets that answer to one name are unioned a few lines down
            # and the short is silent, which is how the expo block's summing
            # node, sense node and partner base became one net over three
            # pulls. A collision falls back to a fresh number.
            n = circuit.net_of(*sorted(pins)[0])
            kept = n.name if n is not None else ""
            # Nor a name a label of the sheet carries: a labelled group read
            # after this one was folded into it the same way (the
            # dock-mini-battery's F1.2 and D2.2 alone, read as VBUS_F)
            if kept and kept not in nets and kept not in labelled:
                name = kept
            else:
                while f"N${unnamed}" in nets:
                    unnamed += 1
                name = f"N${unnamed}"
                unnamed += 1
                if kept:
                    errors.append(f"{kept} already names another net here; this one is "
                                  f"{name} until the sheet labels it")
                    found.append({"kind": "collide", "kept": kept, "name": name, "pins": sorted(pins)})
        else:
            name = f"N${unnamed}"; unnamed += 1
        for wi in wids:
            wire_net[wi] = name
        if len(pins) < 2 and not names:
            continue                                   # a pin touching nothing is `bare`, reported by the build
        nets.setdefault(name, set()).update(pins)
        sc.trace.setdefault(name, [])
        for wi in wids:
            sc.wires.append((name, wires[wi]))
            sc.trace[name].append((wi, wires[wi], ends[wi][0], ends[wi][1]))
    for wi, (e1, e2) in enumerate(ends):
        for e, pt in ((e1, wires[wi][0]), (e2, wires[wi][-1])):
            if e[0] == "open":
                errors.append(f"wire {wi} end {tuple(round(v, 2) for v in pt)} touches nothing")
                found.append({"kind": "open", "pt": tuple(pt), "net": wire_net.get(wi, "")})
    for name, pt in on_nothing:
        found.append({"kind": "label", "name": name, "pt": tuple(pt)})
    return nets, errors
