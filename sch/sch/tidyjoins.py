# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""One junction per join, none on a tip: the last pass over a routed sheet.

Two pieces of a drawing can be laid by different hands -- a section's own
sub-drawing, the placer's join between sections, the router -- and each is
right alone. Put together, two wires of one net can run over the same
stretch from a shared end (two runs out of one tip: a dot on the pin), or
a section's flag can stand on the run another section brought to its pin
(the run goes on through the flag, and the flag's own stub doubles it back
to the tip: a dot on the pin). The drawing rules hold one tee per join, a
grid of wire between any pin and any join (`junction-clear`), and no wire
through a flag (`wire-clear`); this pass brings the two cases to that.

- *A doubled run.* A wire whose first stretch lies on another wire of its
  net, from an end the two share, starts where it leaves that wire
  instead, teed on there: one run out of the tip, one dot where the
  branch turns off.
- *A flag on a run.* A flag whose spot is the middle of a stretch of a run
  of its own net (the run goes on through it; a corner of the run is the
  flag's own end, and stays) stands off it: teed onto the run at that spot (or the nearest spot
  a grid clear of tips and two of other joins) and two grids up, or down
  where up is taken -- the node flag's drawing (pin-blocks.md, Flags). A
  flag the run's piece already carries elsewhere, under the same name, is
  the same terminal twice: that one goes.

An unfolding is kept only when it takes a junction off a tip, or out of a
grid of one, or two junctions out of two grids of each other on a line,
and makes no such fault elsewhere (`_defects`, the checker's own measure):
two wires over one stretch that make no such junction draw the same
picture, and are left as routed.

`SCH_TIDY_JOINS=0` leaves the routed sheet as it was.
"""
from __future__ import annotations

import math
import os

from .claims import CELL, cell_of, rect_cells
from .model import GRID

G = GRID
EPS = 1e-3


def _same(p, q) -> bool:
    return abs(p[0] - q[0]) < EPS and abs(p[1] - q[1]) < EPS


def _on_seg(a, b, p) -> bool:
    if abs(a[0] - b[0]) < 1e-6 and abs(p[0] - a[0]) < EPS:
        return min(a[1], b[1]) - EPS <= p[1] <= max(a[1], b[1]) + EPS
    if abs(a[1] - b[1]) < 1e-6 and abs(p[1] - a[1]) < EPS:
        return min(a[0], b[0]) - EPS <= p[0] <= max(a[0], b[0]) + EPS
    return False


def _on(w, p) -> bool:
    return any(_on_seg(a, b, p) for a, b in zip(w.points, w.points[1:]))


def _interior(w, p) -> bool:
    """p lies on w and is not one of its two ends."""
    return _on(w, p) and not _same(p, w.points[0]) and not _same(p, w.points[-1])


def _through(w, p) -> bool:
    """p lies inside one of w's stretches, off its ends: the wire runs on
    through p rather than ending or turning there."""
    return any(_on_seg(a, b, p) and not _same(p, a) and not _same(p, b)
               for a, b in zip(w.points, w.points[1:]))


def _near_tip(layout, net, p) -> bool:
    """p within a grid of a tip of the net (on it included)."""
    n = next((x for x in layout.circuit.nets if x.name == net), None)
    if n is None:
        return False
    for r, num in n.pins:
        if r in layout.placements:
            t = layout.pin_tip(r, num)
            if abs(t[0] - p[0]) + abs(t[1] - p[1]) < G - EPS:
                return True
    return False


def _covered(w, a, b) -> bool:
    n = max(1, int(round(math.hypot(b[0] - a[0], b[1] - a[1]) / (CELL / 2))))
    return all(_on(w, (a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)) for i in range(n + 1))


def _norm(layout) -> None:
    for w in layout.wires:
        w.points = [(round(float(p[0]), 4), round(float(p[1]), 4)) for p in w.points]
        w.end1, w.end2 = tuple(w.end1), tuple(w.end2)


def _refs(layout, wi):
    """(wire index, attr, point index) of every end teed onto wire wi."""
    out = []
    for j, o in enumerate(layout.wires):
        for attr in ("end1", "end2"):
            e = getattr(o, attr)
            if e[0] == "wire" and e[1] == wi:
                out.append((j, attr, e[2]))
    return out


def _vertex(layout, wi, p):
    """Make p a vertex of wire wi; its 1-based index, or None when p is one
    of the wire's ends (a tee there is not a tee) or off the wire."""
    w = layout.wires[wi]
    if _same(p, w.points[0]) or _same(p, w.points[-1]):
        return None
    for i, (a, b) in enumerate(zip(w.points, w.points[1:])):
        if _same(b, p):
            return i + 2
        if _on_seg(a, b, p):
            w.points.insert(i + 1, (round(p[0], 4), round(p[1], 4)))
            for j, attr, k in _refs(layout, wi):
                if k > i + 1:
                    setattr(layout.wires[j], attr, ("wire", wi, k + 1))
            return i + 2
    return None


def _end_at(layout, wi, p):
    """The end a wire ending at p carries there, for a wire that is to end
    there too; a tee when p is its middle. None when nothing fits."""
    w = layout.wires[wi]
    if _same(p, w.points[0]):
        return w.end1
    if _same(p, w.points[-1]):
        return w.end2
    k = _vertex(layout, wi, p)
    return ("wire", wi, k) if k is not None else None


def _drop_idle(layout, wi) -> None:
    """A wire's middle vertex that is neither a corner nor a tee goes."""
    w = layout.wires[wi]
    teed = {k for _j, _a, k in _refs(layout, wi)}
    k = 1
    while k < len(w.points) - 1:
        a, p, b = w.points[k - 1], w.points[k], w.points[k + 1]
        straight = (abs(a[0] - p[0]) < 1e-6 and abs(p[0] - b[0]) < 1e-6) or \
                   (abs(a[1] - p[1]) < 1e-6 and abs(p[1] - b[1]) < 1e-6)
        if straight and (k + 1) not in teed:
            del w.points[k]
            for j, attr, kk in _refs(layout, wi):
                if kk > k + 1:
                    setattr(layout.wires[j], attr, ("wire", wi, kk - 1))
            teed = {x for _j, _a, x in _refs(layout, wi)}
            continue
        k += 1


def _delete(layout, wi) -> bool:
    """Take wire wi out, its tees moved onto the wire of its net they also
    lie on; False (and nothing changed) when one has nowhere to go."""
    w = layout.wires[wi]
    moves = []
    for j, attr, k in _refs(layout, wi):
        p = w.points[k - 1]
        host = next((i for i, o in enumerate(layout.wires)
                     if i not in (wi, j) and o.net == w.net and _interior(o, p)), None)
        if host is None:
            return False
        moves.append((j, attr, p, host))
    for j, attr, p, host in moves:
        setattr(layout.wires[j], attr, ("wire", host, _vertex(layout, host, p)))
    del layout.wires[wi]
    for o in layout.wires:
        for attr in ("end1", "end2"):
            e = getattr(o, attr)
            if e[0] == "wire" and e[1] > wi:
                setattr(o, attr, ("wire", e[1] - 1, e[2]))
    return True


# --- a doubled run -----------------------------------------------------

def _unfold_once(layout, tried=frozenset()):
    """Unfold the first doubled run not in `tried`; its key, or None."""
    ws = layout.wires
    for i2, w2 in enumerate(ws):
        for side in (0, 1):
            pts = list(w2.points) if side == 0 else list(w2.points)[::-1]
            if len(pts) < 2:
                continue
            e = pts[0]
            for i1, w1 in enumerate(ws):
                if i1 == i2 or w1.net != w2.net or not _on(w1, e):
                    continue
                key = (w2.net, tuple(w2.points), tuple(w1.points), side)
                if key in tried:
                    continue
                q, nxt = e, 1
                while nxt < len(pts):
                    a, b = pts[nxt - 1], pts[nxt]
                    if _covered(w1, a, b):
                        q, nxt = b, nxt + 1
                        continue
                    L = math.hypot(b[0] - a[0], b[1] - a[1])
                    steps = int(round(L / CELL))
                    for s in range(1, steps):
                        c = (a[0] + (b[0] - a[0]) * s / steps, a[1] + (b[1] - a[1]) * s / steps)
                        if not _covered(w1, a, c):
                            break
                        q = c
                    break
                if _same(q, e) or _near_tip(layout, w2.net, q):
                    continue                     # a branch off at a tip only moves the dot onto that pin
                if nxt >= len(pts):
                    continue                     # the whole wire lies on the other: a flag's, below
                rest = [q] + [p for p in pts[nxt:] if not _same(p, q)]
                if len(rest) < 2:
                    continue
                # tees onto w2 from the stretch that goes: onto w1, where they also lie
                keep_idx = {}
                orig = list(w2.points)
                for k, p in enumerate(orig):
                    for r, p2 in enumerate(rest if side == 0 else rest[::-1]):
                        if _same(p, p2):
                            keep_idx[k + 1] = r + 1
                refs = _refs(layout, i2)
                if any(k not in keep_idx and not _interior(w1, orig[k - 1]) for _j, _a, k in refs):
                    continue
                new_end = _end_at(layout, i1, q)
                if new_end is None or (new_end[0] == "wire" and new_end[1] == i2):
                    continue
                for j, attr, k in _refs(layout, i2):
                    if k in keep_idx:
                        setattr(ws[j], attr, ("wire", i2, keep_idx[k]))
                    else:
                        setattr(ws[j], attr, ("wire", i1, _vertex(layout, i1, orig[k - 1])))
                if side == 0:
                    w2.points, w2.end1 = rest, new_end
                else:
                    w2.points, w2.end2 = rest[::-1], new_end
                for wi in (i1, i2):
                    _drop_idle(layout, wi)
                layout.warnings.append(f"tidy: {w2.net} ran twice from {_at(e)}; it leaves the run at {_at(q)}")
                return key
    return None


def _unfold_kept(layout, tried: set) -> bool:
    """One unfolding that takes a junction fault away and makes none in its
    place (can-port's doubled row out of L1's pins only moved the dot onto
    R3's); each one tried that does not is put back and not tried again."""
    import copy
    while True:
        before = _defects(layout)
        if not before:
            return False
        saved = (copy.deepcopy(layout.wires), len(layout.warnings))
        key = _unfold_once(layout, tried)
        if key is None:
            return False
        tried.add(key)
        after = _defects(layout)
        if set(after) < set(before):         # one taken away, none moved elsewhere
            return True
        layout.wires[:] = saved[0]
        del layout.warnings[saved[1]:]


def _defects(layout) -> list:
    """The junction faults of the sheet, as `junction-clear` counts them: a
    junction on a tip of its net, one within a grid of a tip on its line,
    two of one net closer than two grids on one line but on the rows or
    columns of the net's own pins (their pitch)."""
    tips: dict = {}
    for n in layout.circuit.nets:
        for r, num in n.pins:
            if r in layout.placements:
                t = layout.pin_tip(r, num)
                tips[(round(t[0], 2), round(t[1], 2))] = n.name
    by_net: dict = {}
    for w in layout.wires:
        by_net.setdefault(w.net, []).extend(
            ((round(a[0], 2), round(a[1], 2)), (round(b[0], 2), round(b[1], 2)))
            for a, b in zip(w.points, w.points[1:]))
    bad = []
    for net, segs in by_net.items():
        pts = {p for a, b in segs for p in (a, b)}

        def arms(p):
            k = 0
            for a, b in segs:
                if p in (a, b):
                    k += 1
                elif _on_seg(a, b, p):
                    k += 2
            return k
        mine = [t for t, tn in tips.items() if tn == net]
        js = []
        for p in sorted(pts):
            k = arms(p)
            if p in tips and tips[p] == net:
                if k >= 2:
                    bad.append(("tip", net, p))
            elif k >= 3:
                js.append(p)
        for p in js:
            for t in mine:
                d = abs(t[0] - p[0]) + abs(t[1] - p[1])
                if (abs(t[0] - p[0]) < EPS or abs(t[1] - p[1]) < EPS) and d < G - EPS:
                    bad.append(("near", net, p, t))
        xs, ys = [t[0] for t in mine], [t[1] for t in mine]
        near = lambda v, vs: any(abs(v - u) < EPS for u in vs)
        for i, p in enumerate(js):
            for q in js[i + 1:]:
                d = abs(q[0] - p[0]) + abs(q[1] - p[1])
                if not ((abs(q[0] - p[0]) < EPS or abs(q[1] - p[1]) < EPS) and d < 2 * G - EPS):
                    continue
                if abs(q[0] - p[0]) < EPS and near(p[1], ys) and near(q[1], ys):
                    continue
                if abs(q[1] - p[1]) < EPS and near(p[0], xs) and near(q[0], xs):
                    continue
                bad.append(("apart", net, p, q))
    return bad


# --- a flag on a run ---------------------------------------------------

def _piece(layout, wi) -> set:
    ws = layout.wires
    got, grew = {wi}, True
    pins = lambda w: {(e[1], e[2]) for e in (w.end1, w.end2) if e[0] == "pin"}
    while grew:
        grew = False
        for i, w in enumerate(ws):
            if i in got or w.net != ws[wi].net:
                continue
            if any(e[0] == "wire" and e[1] in got for e in (w.end1, w.end2)) or \
                    any(e[0] == "wire" and e[1] == i for j in got for e in (ws[j].end1, ws[j].end2)) or \
                    any(pins(w) & pins(ws[j]) for j in got):
                got.add(i)
                grew = True
    return got


def _spots(layout, run, pt, net):
    """Tee points along the run's straight stretch through pt, nearest
    first: a grid clear of every tip of the net and two of any other join."""
    seg = next(((a, b) for a, b in zip(run.points, run.points[1:]) if _on_seg(a, b, pt)), None)
    if seg is None:
        return [], None
    a, b = seg
    horiz = abs(a[1] - b[1]) < 1e-6
    tips = [layout.pin_tip(r, n) for n_ in [next((x for x in layout.circuit.nets if x.name == net), None)] if n_
            for r, n in n_.pins if r in layout.placements]
    joins = [p for w in layout.wires if w.net == net for e, p in ((w.end1, w.points[0]), (w.end2, w.points[-1]))
             if e[0] == "wire"]
    joins += [p for w in layout.wires if w.net == net for p in w.points[1:-1]
              if any(_same(p, q) for o in layout.wires if o.net == net and o is not w for q in (o.points[0], o.points[-1]))]
    out = []
    for k in (0, 1, -1, 2, -2, 3, -3, 4, -4):
        t = (pt[0] + k * G, pt[1]) if horiz else (pt[0], pt[1] + k * G)
        if not _on_seg(a, b, t) or _same(t, a) or _same(t, b):
            continue
        if any(abs(t[0] - p[0]) + abs(t[1] - p[1]) < G - EPS for p in tips + [a, b]):
            continue
        if any(abs(t[0] - p[0]) + abs(t[1] - p[1]) < 2 * G - EPS for p in joins):
            continue
        out.append(t)
    return out, horiz


def _stand_off(layout, po, wi, run_i) -> bool:
    from .route import port_rect_at
    from .ports import BODY_DIR
    cl = layout.claims
    run = layout.wires[run_i]
    spots, horiz = _spots(layout, run, (po.x, po.y), po.net)
    dirs = [(0.0, 1.0), (0.0, -1.0)] if horiz else [(1.0, 0.0), (-1.0, 0.0)]
    pin = next((p for p, pid in layout.port_for.items() if pid == po.id), None)
    ignore = {po.id} | ({f"{pin[0]}.{pin[1]}"} if pin else set())
    old_rect = port_rect_at(po.net, po.kind, (po.x, po.y), _body(po))
    cl.release(po.id)
    for t in spots:
        for d in dirs:
            p = (round(t[0] + d[0] * 2 * G, 4), round(t[1] + d[1] * 2 * G, 4))
            rect = port_rect_at(po.net, po.kind, p, d)
            if not cl.free(rect, ignore=ignore, net=po.net):
                continue
            c0, c1 = cell_of(*t), cell_of(*p)
            stub = [(c0[0], j) for j in range(min(c0[1], c1[1]), max(c0[1], c1[1]) + 1)] if horiz else \
                   [(i, c0[1]) for i in range(min(c0[0], c1[0]), max(c0[0], c1[0]) + 1)]
            if any(c != c0 and (c in cl.wire or (cl.owner.get(c) not in (None, *ignore)) or c in cl.tips)
                   for c in stub):
                continue
            k = _vertex(layout, run_i, t)
            if k is None:
                continue
            w = layout.wires[wi]
            far = w.end1 if w.end2 == ("port", po.id) else w.end2
            w.points = [t, p]
            w.end1, w.end2 = ("wire", run_i, k), ("port", po.id)
            del far
            default = BODY_DIR[po.kind]
            po.x, po.y = p
            po.angle = round(math.atan2(d[1], d[0]) - math.atan2(default[1], default[0]), 6)
            cl.claim(rect, po.id)
            cl.open_tip(p, (-d[0], -d[1]), po.id, po.net)
            for q, req in getattr(layout, "pinned", []):
                if pin is not None and tuple(q) == tuple(pin) and req.net == po.net:
                    req.x, req.y, req.angle = po.x, po.y, po.angle
                    req.dx = req.dy = None
            layout.warnings.append(f"tidy: the {po.net} flag stood on its own run; it stands off it at {_at(t)}")
            return True
    cl.claim(old_rect, po.id)
    return False


def _body(po):
    from .ports import BODY_DIR
    dflt = BODY_DIR[po.kind]
    ca, sa = math.cos(po.angle), math.sin(po.angle)
    return (round(dflt[0] * ca - dflt[1] * sa, 6), round(dflt[0] * sa + dflt[1] * ca, 6))


def _flags_once(layout) -> bool:
    ws = layout.wires
    for po in list(layout.ports):
        if po.kind not in ("net", "label"):
            continue
        pt = (po.x, po.y)
        own = [i for i, w in enumerate(ws) if w.net == po.net and ("port", po.id) in (w.end1, w.end2)]
        if len(own) != 1:
            continue
        wi = own[0]
        # a run through the flag: pt inside one of its stretches, not at a
        # corner or end, where both arms end on the flag and pass by its body
        run_i = next((i for i, w in enumerate(ws) if i != wi and w.net == po.net and _through(w, pt)), None)
        if run_i is None:
            continue
        piece = _piece(layout, run_i) - {wi}
        twin = [q for q in layout.ports if q.id != po.id and q.net == po.net and q.kind in ("net", "label")
                and any(("port", q.id) in (ws[j].end1, ws[j].end2) for j in piece)]
        if twin:
            if _delete(layout, wi):
                pin = next((p for p, pid in layout.port_for.items() if pid == po.id), None)
                layout.claims.release(po.id)
                layout.ports[:] = [q for q in layout.ports if q.id != po.id]
                if pin is not None:
                    layout.port_for.pop(pin, None)
                    layout.pinned = [(p, r) for p, r in getattr(layout, "pinned", [])
                                     if not (tuple(p) == tuple(pin) and r.net == po.net)]
                layout.warnings.append(f"tidy: a second {po.net} flag stood on the run that carries one; it goes")
                return True
            continue
        if _stand_off(layout, po, wi, run_i):
            return True
    return False


def _at(p) -> str:
    return f"({p[0] / G:g}, {p[1] / G:g})"


def tidy(layout) -> None:
    if os.environ.get("SCH_TIDY_JOINS", "1") == "0" or not layout.wires:
        return
    _norm(layout)
    changed = False
    tried: set = set()
    for _ in range(64):
        if _flags_once(layout):
            changed = True
            continue
        if not _unfold_kept(layout, tried):
            break
        changed = True
    if changed:
        cl = layout.claims
        cl.wire, cl.wire_of = {}, {}
        for i, w in enumerate(layout.wires):
            cl.add_wire(w.net, w.points, i)
