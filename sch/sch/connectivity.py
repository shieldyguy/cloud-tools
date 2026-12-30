# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A drawing never changes the netlist.

The circuit file is the netlist; the sheet is a picture of it. Whatever
draws a tile (the placer on a build or a rebuild, a wire, a move, a
gather, a replay) writes the sheet it would make into a folder thrown
away, reads its connectivity back the way KiCad does, and refuses the
write when a pin lands on a net the circuit file does not put it on.
Nothing is saved: not the sheet, not layout.json.

Why (faders-b): `sch rebuild --block MCU` routed ENVB_LED from
U1.19 down a grid and east along U1.20's row, and its corner landed on
the end of U1.20's no-connect stub. KiCad joins two wire ends, so U1.20
(PB9, no net in the circuit) went onto ENVB_LED. sch's own reader drops
a wire that ends on a no-connect X as the mark's stub, so it saw a split
and not a short; KiCad's netlist said `ENVB_LED: R8.1 U1.19 U1.20` two
lines further down the report, and the sheet was staged anyway. The
check caught it later; the drawing step should never have been able to.

A missing connection (a bare pin, a net in two pieces) is not refused
here: the build's FAIL lines say those, and a drawing in progress has
them. What is refused is a connection the circuit file does not have.
"""
from __future__ import annotations

from collections import Counter, deque
from pathlib import Path


def _fold(circuit):
    """(ref, pin) under the base ref of a split part, and under the one pin
    a stack draws: KiCad's netlist names U1, the circuit and sch's reader
    U1A. Pin numbers are unique across a part's units, so nothing
    collapses. A stack (sch/pinstack.py) is several numbers at one place
    and one node, so the three VDDs on one wire are not a connection the
    drawing made -- the symbol has them joined."""
    from . import pinstack
    base = {p.ref: p.base_ref for p in circuit.parts.values() if getattr(p, "unit", None)}
    stack = pinstack.folder(circuit)
    return lambda k: stack((base.get(k[0], k[0]), k[1]))


def invented(file_nets: dict, circuit) -> list[dict]:
    """Every pin the sheet puts on a net the circuit file does not give it:
    [{"pin": (ref, num), "net": the net it would join, "was": its circuit
    net or None}]. A sheet net is the circuit net most of its pins are on
    (its label's, when the label is one of those); a pin on any other
    circuit net, or on none, is the one the drawing moved."""
    from .sheet import net_name
    fold = _fold(circuit)
    of: dict = {}
    for n in circuit.nets:
        for r, num in n.pins:
            of[fold((r, num))] = net_name(n.name)
    out = []
    for name, pins in file_nets.items():
        pins = {fold(p) for p in pins if not p[0].startswith("#")}
        if len(pins) < 2:
            continue
        on = {p: of.get(p) for p in pins}
        named = [v for v in on.values() if v is not None]
        if len(set(on.values())) == 1 and named:
            continue                                   # every pin on one circuit net: at most an open
        if not named:
            # pins the circuit puts on no net, joined to each other: the
            # first is taken as the net, the rest are the change
            out += [{"pin": p, "net": net_name(name), "was": None} for p in sorted(on)[1:]]
            continue
        label = net_name(name)
        count = Counter(named)
        want = label if label in count else sorted(count, key=lambda k: (-count[k], k))[0]
        out += [{"pin": p, "net": want, "was": on[p]} for p in sorted(on) if on[p] != want]
    seen, uniq = set(), []
    for f in out:
        k = (f["pin"], f["net"])
        if k not in seen:
            seen.add(k); uniq.append(f)
    return uniq


# ---------------------------------------------------------------- where it touches

def _graph(raw: dict):
    """KiCad's joins on a read sheet as a graph: nodes ("p", (ref, num)) and
    ("w", index); an edge carries the point the two meet. A wire end on a
    pin tip or another wire's end joins; a wire end mid-wire joins at a
    junction; two pin tips on one spot join. No-connect stubs are wires
    here, as they are to KiCad."""
    from .touching import TOL, _on_wire
    tips = raw["pin_tips"]
    wires = raw["wires"]
    junctions = raw["junctions"]
    same = lambda a, b: abs(a[0] - b[0]) <= TOL and abs(a[1] - b[1]) <= TOL
    adj: dict = {}
    def edge(a, b, pt):
        adj.setdefault(a, []).append((b, pt)); adj.setdefault(b, []).append((a, pt))
    for wi, pts in enumerate(wires):
        for key, tip in tips:
            for e in (pts[0], pts[-1]):
                if same(tip, e):
                    edge(("w", wi), ("p", key), tip)
        for wj, other in enumerate(wires):
            if wj <= wi:
                continue
            for e in (pts[0], pts[-1]):
                if any(same(e, f) for f in (other[0], other[-1])) or (_on_wire(other, e) and any(same(e, j) for j in junctions)):
                    edge(("w", wi), ("w", wj), e)
            for f in (other[0], other[-1]):
                if _on_wire(pts, f) and any(same(f, j) for j in junctions) and not any(same(f, e) for e in (pts[0], pts[-1])):
                    edge(("w", wi), ("w", wj), f)
    for i, (a, ta) in enumerate(tips):
        for b, tb in tips[i + 1:]:
            if same(ta, tb):
                edge(("p", a), ("p", b), ta)
    return adj


def _labelled(raw: dict, net: str):
    """The wires and pins a label or power symbol of this net sits on."""
    from .touching import TOL, _on_wire
    from .sheet import net_name
    at = [pt for name, pt in raw["labels"] if net_name(name) == net]
    hit = set()
    for wi, pts in enumerate(raw["wires"]):
        if any(_on_wire(pts, pt) for pt in at):
            hit.add(("w", wi))
    for key, tip in raw["pin_tips"]:
        if any(abs(tip[0] - pt[0]) <= TOL and abs(tip[1] - pt[1]) <= TOL for pt in at):
            hit.add(("p", key))
    return hit


def where(raw: dict, pin, net: str, circuit) -> str:
    """Where `pin` meets `net` on the sheet, said as the drafter would look
    for it: the thing that touches it, the point (KiCad's coordinates, y
    down), and the pin of the net that wire comes from. The shortest path
    from the pin to a pin or a label of the net; the place named is its
    first join off the pin's own tip, the pin's tip when there is none."""
    from .sheet import net_name
    fold = _fold(circuit)
    of = {}
    for n in circuit.nets:
        for r, num in n.pins:
            of[fold((r, num))] = net_name(n.name)
    adj = _graph(raw)
    start = next((("p", k) for k, _t in raw["pin_tips"] if fold(k) == tuple(pin)), None)
    if start is None or start not in adj:
        return ""
    labelled = _labelled(raw, net)
    def search(hit):
        back = {start: None}
        q = deque([start])
        while q:
            u = q.popleft()
            if u != start and hit(u):
                return u, back
            for v, pt in adj.get(u, []):
                if v not in back:
                    back[v] = (u, pt)
                    q.append(v)
        return None, back
    # a pin of the net first, so the wire is named by where it comes from;
    # a label of the net when no pin of it is reached by wire
    end, back = search(lambda u: u[0] == "p" and of.get(fold(u[1])) == net)
    if end is None:
        end, back = search(lambda u: u in labelled)
    if end is None:
        return ""
    path = []                                   # [(from, to, point)] from the pin outwards
    v = end
    while back[v] is not None:
        u, pt = back[v]
        path.append((u, v, pt))
        v = u
    path.reverse()
    tip = path[0][2]
    far = next(((u, v, pt) for u, v, pt in path if abs(pt[0] - tip[0]) > 1e-6 or abs(pt[1] - tip[1]) > 1e-6), None)
    u, v, pt = far or path[0]
    xy = f"({pt[0]:.2f}, {-pt[1]:.2f})"
    ref = f"{pin[0]}.{pin[1]}"
    origin = next((f"{x[1][0]}.{x[1][1]}" for _a, x, _p in path if x[0] == "p" and of.get(fold(x[1])) == net), None)
    if v[0] == "p":
        toucher = f"{v[1][0]}.{v[1][1]}'s end"
    else:
        toucher = f"the {net} wire" + (f" from {origin}" if origin else "")
    if far is None:
        return f"{toucher} lands on {ref}'s tip at {xy}"
    return f"{toucher} lands on {ref}'s {'no-connect stub' if _is_stub(raw, u) else 'wire'} at {xy}"


def _is_stub(raw: dict, node) -> bool:
    from .touching import TOL
    if node[0] != "w":
        return False
    pts = raw["wires"][node[1]]
    return len(pts) == 2 and any(abs(p[0] - n[0]) <= TOL and abs(p[1] - n[1]) <= TOL for p in pts for n in raw["ncs"])


# ---------------------------------------------------------------- the guard

def refusals(layout, name: str) -> list[str]:
    """The lines a write is refused with: one per pin the sheet it would
    write puts on a net the circuit file does not. The sheet is written
    into a folder thrown away and read twice, by KiCad's netlist when
    kicad-cli is here and by sch's reader; either one finding a new
    connection refuses."""
    import shutil
    import tempfile
    from . import kicad_cli, kicad_out
    from .cli import _read, _sheet_path
    circ = layout.circuit
    tmp = Path(tempfile.mkdtemp(prefix="sch-nets-"))
    said = list(getattr(layout, "warnings", []))
    dropped = getattr(layout, "texts_dropped", None)
    try:
        sheet = _sheet_path(layout, tmp, name)
        layout.texts_dropped = []
        kicad_out.write(layout, sheet)
        found = {}
        raw: dict = {}
        if sheet.suffix == ".kicad_sch":
            from . import kicad_in
            _sc, nets, _e = kicad_in.read(sheet, kinds={r: p.kind for r, p in circ.parts.items()}, circuit=circ, joins=raw)
            knets, _why = kicad_cli.netlist(sheet, circ)
            for f in invented(knets or {}, circ):
                found[(f["pin"], f["net"])] = f
        else:
            _sc, nets, _e = _read(sheet, kinds={r: p.kind for r, p in circ.parts.items()}, circuit=circ)
        for f in invented(nets, circ):
            found.setdefault((f["pin"], f["net"]), f)
        out = []
        for f in found.values():
            ref = f"{f['pin'][0]}.{f['pin'][1]}"
            was = f"the circuit has it on {f['was']}" if f["was"] else "the circuit has it on no net"
            how = where(raw, f["pin"], f["net"], circ) if raw else ""
            out.append(f"{ref} would join {f['net']}" + (f": {how}" if how else "") + f"; {was}")
        return sorted(out)
    finally:
        layout.warnings[:] = said
        layout.texts_dropped = dropped if dropped is not None else []
        shutil.rmtree(tmp, ignore_errors=True)
