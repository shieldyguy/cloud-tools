# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Where a drawing lands one net on another, read off the layout itself.

KiCad joins a wire end (every vertex: the writer cuts a run at each
bend), a pin's tip or a port's anchor that lies on another net's wire,
tip or port. The netlist guard (connectivity.py) finds that by writing
the sheet and reading it back, after the fact; this reads the same thing
off the placer's layout in the grid's own terms, so the placer and the
router can move what landed before anything is written.
"""
from __future__ import annotations

TOL = 1e-3


def _same(a, b) -> bool:
    return abs(a[0] - b[0]) <= TOL and abs(a[1] - b[1]) <= TOL


def _on_seg(p, a, b) -> bool:
    if abs(a[0] - b[0]) <= TOL:
        return abs(p[0] - a[0]) <= TOL and min(a[1], b[1]) - TOL <= p[1] <= max(a[1], b[1]) + TOL
    if abs(a[1] - b[1]) <= TOL:
        return abs(p[1] - a[1]) <= TOL and min(a[0], b[0]) - TOL <= p[0] <= max(a[0], b[0]) + TOL
    # a slanted wire: on the line between its ends
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    if abs(cross) > TOL * max(1.0, abs(b[0] - a[0]) + abs(b[1] - a[1])):
        return False
    return min(a[0], b[0]) - TOL <= p[0] <= max(a[0], b[0]) + TOL and min(a[1], b[1]) - TOL <= p[1] <= max(a[1], b[1]) + TOL


def points(layout) -> list[tuple]:
    """Every spot a connection is made at: (point, net, what) for each
    wire vertex, each placed pin's tip on a net, each port's anchor."""
    out = []
    for i, w in enumerate(layout.wires):
        for j, p in enumerate(w.points):
            out.append(((p[0], p[1]), w.net, ("wire", i, j)))
    circ = layout.circuit
    for ref, part in circ.parts.items():
        if ref not in layout.placements:
            continue
        for q in part.comp.symbol.pins:
            n = circ.net_of(ref, q.number)
            if n is None:
                continue
            out.append((layout.pin_tip(ref, q.number), n.name, ("pin", ref, q.number)))
    for po in layout.ports:
        out.append(((po.x, po.y), po.net, ("port", po.id)))
    return out


def landings(layout) -> list[dict]:
    """Each spot where one net's end lands on another net:
    {"at": point, "net": the net of what landed, "what": its end,
    "on": the other net, "onto": ("wire", index) or the other end}."""
    from .sheet import net_name
    nm = lambda n: net_name(n) if n else n
    pts = points(layout)
    found, seen = [], set()
    def add(at, net, what, on, onto):
        k = (round(at[0], 3), round(at[1], 3), nm(net), nm(on))
        if k in seen:
            return
        seen.add(k)
        found.append({"at": at, "net": net, "what": what, "on": on, "onto": onto})
    for p, net, what in pts:
        for i, w in enumerate(layout.wires):
            if nm(w.net) == nm(net):
                continue
            ps = w.points
            if any(_on_seg(p, a, b) for a, b in zip(ps, ps[1:])):
                add(p, net, what, w.net, ("wire", i))
    for k, (p, net, what) in enumerate(pts):
        if what[0] == "wire":
            continue
        for p2, net2, what2 in pts[k + 1:]:
            if what2[0] != "wire" and nm(net2) != nm(net) and _same(p, p2):
                add(p, net, what, net2, what2)
    return found


# ---------------------------------------------------------------- mending

ROUNDS = 4


def _key(net, pts) -> tuple:
    from .sheet import net_name
    return (net_name(net), tuple((round(p[0], 3), round(p[1], 3)) for p in pts))


def _closure(ends: list[tuple], drop: set[int]) -> set[int]:
    """The dropped indices and every item whose end tees onto one of them."""
    drop = set(drop)
    grew = True
    while grew:
        grew = False
        for i, es in enumerate(ends):
            if i not in drop and any(e and e[0] == "wire" and e[1] in drop for e in es):
                drop.add(i)
                grew = True
    return drop


def _reindex(items, drop: set[int], get, put) -> list:
    """items less the dropped ones, each kept item's ("wire", i, k) ends
    renumbered to the list it is now in."""
    new = {}
    for i in range(len(items)):
        if i not in drop:
            new[i] = len(new)
    out = []
    for i, it in enumerate(items):
        if i in drop:
            continue
        es = []
        for e in get(it):
            if e and e[0] == "wire":
                e = type(e)([e[0], new[e[1]], *e[2:]]) if isinstance(e, list) else ("wire", new[e[1]], *e[2:])
            es.append(e)
        put(it, es)
        out.append(it)
    return out


def drop(layout, keys: set) -> int:
    """Take the placer's wires with these keys off the drawing, with every
    wire that tees onto them and a port nothing else then reaches, so the
    router draws those pins again on its own map (claims.py: a wire keeps
    off another net's tips and ports). The kept record goes too, so a
    second routing pass does not put them back. Returns how many went."""
    wires = layout.wires
    gone = _closure([(w.end1, w.end2) for w in wires], {i for i, w in enumerate(wires) if _key(w.net, w.points) in keys})
    if not gone:
        return 0
    gone_keys = {_key(wires[i].net, wires[i].points) for i in gone}
    ports = {e[1] for i in gone for e in (wires[i].end1, wires[i].end2) if e[0] == "port"}
    still = {e[1] for i, w in enumerate(wires) if i not in gone for e in (w.end1, w.end2) if e[0] == "port"}
    def put(w, es):
        w.end1, w.end2 = tuple(es[0]), tuple(es[1])
    layout.wires[:] = _reindex(wires, gone, lambda w: (w.end1, w.end2), put)
    cl = layout.claims
    cl.wire, cl.wire_of = {}, {}
    for i, w in enumerate(layout.wires):
        cl.add_wire(w.net, w.points, i)
    pin_of = {pid: pin for pin, pid in layout.port_for.items()}
    from .claims import cell_of
    for pid in ports - still:
        po = next((p for p in layout.ports if p.id == pid), None)
        cl.release(pid)
        if po is not None:
            c = cell_of(po.x, po.y)
            if cl.tips.get(c) is None:
                cl.tip_net.pop(c, None)
        layout.ports[:] = [p for p in layout.ports if p.id != pid]
        pin = pin_of.get(pid)
        if pin is not None:
            layout.port_for.pop(pin, None)
            layout.pinned = [(p, q) for p, q in getattr(layout, "pinned", []) if tuple(p) != tuple(pin)]
    kept = getattr(layout, "kept_wires", None)
    if kept:
        kgone = _closure([(d.get("end1"), d.get("end2")) for d in kept],
                         {i for i, d in enumerate(kept) if _key(d["net"], d["points"]) in gone_keys})
        def kput(d, es):
            d["end1"], d["end2"] = list(es[0]), list(es[1])
        layout.kept_wires = _reindex(kept, kgone, lambda d: (d.get("end1"), d.get("end2")), kput)
    return len(gone)


def _culprit(layout, f) -> tuple | None:
    """The wire to draw again for one landing: the one landed on (a part's
    pin or another net's end sits on it, and the router goes round it),
    else the landing wire."""
    for side in ("onto", "what"):
        if f[side][0] == "wire":
            w = layout.wires[f[side][1]]
            return _key(w.net, w.points)
    return None


def joins(f) -> bool:
    """Whether KiCad joins this landing as the writer leaves it: a wire's
    end or bend, or a port's anchor, on another net's wire or port. A pin
    tip on a run of another net is not mended here: the writer steps the
    run aside round it (kicad_out._dodge), and a corner on a pin it moves
    off (_keep_off_pins); the house drawings that have one (can-port's R1.2
    on CANH, boost-ap3012-oled's R1.1 on FB) are drawn that way."""
    return f["what"][0] in ("wire", "port") and f["onto"][0] in ("wire", "port")


def mend(layout, tips: bool = False) -> list:
    """Before the router runs on what the placer drew: where the drawing
    lands one net on another, those wires come off (`drop`) and the router
    draws their pins on its own map, which keeps a wire off another net's
    tips and ports. Again while taking them off shows more, up to ROUNDS.
    Returns the keys of the wires taken off."""
    import os
    if os.environ.get("SCH_MEND_LANDINGS", "1") == "0":
        return []
    keys: set = set()
    for _round in range(ROUNDS):
        more = {k for k in (_culprit(layout, f) for f in landings(layout) if tips or joins(f)) if k is not None} - keys
        if not more:
            break
        keys |= more
        drop(layout, more)
    return sorted(keys)


def probe(layout) -> int:
    """What the KiCad sheet of this layout gets wrong: each pin it puts on
    a net the circuit does not (connectivity.invented, read back the way
    the guard reads it) and each wire the writer leaves out because no
    step aside clears another net's pin. A wire's end on another net's
    run joins the two here with or without a dot: the writer dots a point
    by its own net's ways out (geom.junctions), so a wire end of B
    on A's run carries none, and the sheet still reads as a tee to anyone
    looking and to KiCad once an edit there breaks the run. Nothing is
    kept; 0 when the sheet cannot be written or read here (the guard
    still runs)."""
    import shutil
    import tempfile
    from pathlib import Path
    from . import connectivity, kicad_in, kicad_out
    circ = layout.circuit
    tmp = Path(tempfile.mkdtemp(prefix="sch-probe-"))
    said = list(getattr(layout, "warnings", []))
    dropped = getattr(layout, "texts_dropped", None)
    try:
        sheet = tmp / "probe.kicad_sch"
        layout.texts_dropped = []
        kicad_out.write(layout, sheet)
        left = [w for w in layout.warnings[len(said):] if "left out" in w]
        _sc, nets, _e = kicad_in.read(sheet, kinds={r: p.kind for r, p in circ.parts.items()}, circuit=circ, joins={}, tees=True)
        return len(connectivity.invented(nets, circ)) + len(left)
    except Exception:
        return 0
    finally:
        layout.warnings[:] = said
        layout.texts_dropped = dropped if dropped is not None else []
        shutil.rmtree(tmp, ignore_errors=True)
