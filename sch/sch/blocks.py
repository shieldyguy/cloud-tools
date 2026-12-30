# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Blocks: the sheet as a few small drawings.

A circuit file names its blocks (`block POWER U2 D1 D2 C7 C8 C9`). Each
block is placed and routed on its own by the ordinary placer, which is
good at a drawing that size. A net that leaves a block gets a pinned
flag on the block's IC or connector pin; blocks connect through flags
only. The blocks are then set out on the sheet as objects, in the
circuit file's order on the smallest landscape page (pack; pin-blocks.md,
The page), and routed once more with the whole netlist so every flag
name is honest. `move NAME DX DY` moves a block, `sch pack` all of them;
nothing inside one changes.
"""
from __future__ import annotations

import os
import re

from .claims import CELL
from .model import Circuit, Layout, Net, Placement, GRID as G

MARGIN = 6      # grids between blocks


def blocks_of(circ: Circuit) -> dict[str, list[str]]:
    """The circuit's blocks, plus one block per part nobody named."""
    named = dict(getattr(circ, "blocks", {}) or {})
    taken = {r for refs in named.values() for r in refs}
    for ref in circ.parts:
        if ref not in taken:
            named[ref] = [ref]
    return named


def sub_circuit(circ: Circuit, refs: list[str], name: str = "block") -> tuple[Circuit, list]:
    """The block alone: its parts, its nets cut down to the pins inside,
    and the pins where a net leaves (one per net, the IC or connector pin
    first) — those get flags."""
    inside = set(refs)
    nets, boundary = [], []
    rank = {"ic": 0, "connector": 1, "passive": 2}
    # the terminals this tile reads: the file's own, and a pasted block's (`flag NET ... block=NAME`)
    # on its own tile, so the copy is drawn and judged with the flags its library drawing was signed on
    terms = dict(getattr(circ, "terminals", None) or {})
    terms.update((getattr(circ, "block_flags", None) or {}).get(name, {}))
    for n in circ.nets:
        pins = [p for p in n.pins if p[0] in inside]
        if not pins:
            continue
        leaves = len(pins) < len(n.pins)
        sub_net = Net(name=n.name, pins=pins, power=n.power, reference=getattr(n, "reference", ""))
        terminal = n.name in terms     # a `flag` line: the block's own terminal
        sub_net.terminal = terminal
        nets.append(sub_net)
        if (leaves or terminal) and not n.power:
            # an amplifier's output before its inputs: a follower's net is on both, and by pin
            # number alone the flag stood on the input side of a unit whose output is pin 7
            from .templates import amp_role
            # a hang's pin last among the passives: its flag would stand up the hang's own
            # column, past whatever the node's row already carries, and the node's run is the
            # one that ends in a box ("a flag on the far node of a lying part whose
            # hang stands off that node runs on from the hang's join to the flag column on its
            # own row"). The Hall sensor's SENSE went to C2.1 by name alone, stood on end seven
            # grids up C2's column and came back round R1 in four bends, a junction on C2's tip
            def hangs(p):
                return any(m.power for q in circ.parts[p[0]].comp.symbol.pins if q.number != p[1]
                           for m in [circ.net_of(p[0], q.number)] if m is not None)
            # a stack's drawn pin: the flag is the node's, and named by a pad behind it
            # (an MC78L's GND on 2, 3, 6 and 7, drawn as 7) the flag on pin 2 stood once
            # more off the row the drawn pin's column tees onto (mc78l-current-source's IO
            # twice). SCH_FLAG_DRAWN_PIN=0 keeps the lowest number
            from . import pinstack
            drawn_ = (lambda p: (p[0], pinstack.drawn(circ.parts[p[0]], p[1]))) \
                if os.environ.get("SCH_FLAG_DRAWN_PIN", "1") != "0" else (lambda p: p)
            pins_ = list(dict.fromkeys(tuple(drawn_(p)) for p in pins))
            boundary.append(sorted(pins_, key=lambda p: (rank[circ.parts[p[0]].kind], hangs(p),
                                                         amp_role(circ, tuple(p)) == "in", p))[0])
    sub = Circuit(title=circ.title, parts={r: circ.parts[r] for r in refs}, nets=nets)
    sub.terminals = terms
    sub.flag_rails = {n for n in (getattr(circ, "flag_rails", None) or ()) if n in terms}   # drawn as rails, flags for symbols
    sub.bypass_apart = getattr(circ, "bypass_apart", False)
    sub.bypass_near = getattr(circ, "bypass_near", False)
    sub.ground_level = getattr(circ, "ground_level", False)
    sub.pin_text = {r: v for r, v in (getattr(circ, "pin_text", None) or {}).items() if r in refs}
    sub.open_pins = {(r, n) for r, n in (getattr(circ, "open_pins", None) or set()) if r in refs}
    # the placement lines that name a part inside: `face D1.2 left` is the
    # block's to honour, and cut away here it was silently not
    sub.rules = [r for r in getattr(circ, "rules", ()) or ()
                 if not r.refs or any((x if isinstance(x, str) else x[0]).split(".")[0] in inside for x in r.refs)]
    sub.flag_pins = list(boundary)      # the placer claims these flags before any passive lands
    sub.blocks = {name: list(refs)}     # one block: its pins join the flag's stub, not islands
    return sub, boundary


def extent(layout: Layout) -> tuple[float, float, float, float]:
    """Sheet mm covered by parts, ports and wires."""
    cl = layout.claims
    cells = list(cl.owner) + list(cl.wire)
    if not cells:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(c[0] for c in cells) * CELL, min(c[1] for c in cells) * CELL,
            (max(c[0] for c in cells) + 1) * CELL, (max(c[1] for c in cells) + 1) * CELL)


def kept_extents(old: dict, groups: dict[str, list[str]], pad: float = 4 * G) -> dict[str, tuple[float, float, float, float]]:
    """Sheet mm around each block the keep will put back whole: every part
    has a placement in the old layout.json, so the drawing that lands is
    that one, wherever this build's shelves would have put it. Read from
    placements, pinned ports and the wires on the block's pins."""
    placed = old.get("placements") or {}
    out = {}
    for name, refs in groups.items():
        if not refs or any(r not in placed for r in refs):
            continue
        inside = set(refs)
        xs = [placed[r]["x"] for r in refs]; ys = [placed[r]["y"] for r in refs]
        for p in old.get("pinned_ports") or []:
            if p["pin"][0] in inside and p.get("x") is not None:
                xs.append(p["x"]); ys.append(p["y"])
        for w in old.get("wires") or []:
            if any(e and e[0] == "pin" and e[1] in inside for e in (w.get("end1"), w.get("end2"))):
                xs += [q[0] for q in w["points"]]; ys += [q[1] for q in w["points"]]
        out[name] = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad + (TITLE_BAND if titled(refs, name) else 0.0))
    return out


def build(circ: Circuit, place, route, search, edit, fixed: dict | None = None, hint: dict | None = None) -> Layout:
    """`fixed`: sheet extents of the blocks the keep will put back whole
    (kept_extents). They are not shelved; the rest are set out clear of them."""
    from .edit import pin_request
    groups = blocks_of(circ)
    subs: dict[str, tuple[Layout, tuple]] = {}
    readings: list[str] = []                     # the placer's reading of every passive, for the report
    spares: list[str] = []                       # parts a block's placer put in its spare row
    faces: list[str] = []                        # face lines the placer could not draw, and why
    for name, refs in groups.items():
        sub, boundary = sub_circuit(circ, refs, name)
        lay = search(sub, place, route)          # the placer pins the flags out (circuit.flag_pins)
        if not getattr(lay, "pinned", None):
            lay.pinned = []
            for pin in boundary:
                d = lay.pin_dir(*pin)
                lay.pinned.append((pin, pin_request(lay, pin, 3 * round(d[0]), 3 * round(d[1]))))
            edit.reclaim(lay)
            edit.finish(lay)
        subs[name] = (lay, extent(lay))
        e = subs[name][1]
        if name in (fixed or {}):
            # put back whole by the keep: what the placer would have drawn is
            # not news. A pasted svf block said R8, C6 and R18 sat in the
            # spare row while the build kept the block's own drawing
            continue
        readings += [w for w in getattr(lay, "warnings", ()) if w.startswith("draw:")]
        faces += [w for w in getattr(lay, "warnings", ()) if w.startswith("face:")]
        # a part the block's placer could not draw is the build's failure, not
        # a warning left behind with the block's layout: the ten hall resistors
        # sat in their blocks' spare rows and the build said DONE
        spares += [r for r in getattr(lay, "spare", []) if r not in spares]
        circ.warnings += [f"block {name}: {w}" for w in getattr(lay, "warnings", ()) if "spare row" in w]
        circ.warnings.append(f"block {name}: {len(refs)} parts, {len(boundary)} flags out, "
                             f"{len(lay.bare)} bare, {(e[2] - e[0]) / G:.0f} x {(e[3] - e[1]) / G:.0f} grids")
    boxes = {name: window(subs[name][0], groups[name], name) for name in groups}
    # a block `sch rebuild` drew again: its window where its first part stood
    back = {}
    for name, (ref, x, y) in (hint or {}).items():
        lay = subs.get(name, (None,))[0]
        if lay is not None and ref in lay.placements:
            dx, dy = snap(x - lay.placements[ref].x), snap(y - lay.placements[ref].y)
            b = boxes[name]
            back[name] = (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
    frame = None
    if not {n for n in (fixed or {}) if n in boxes}:
        # nothing kept: the page is set fresh, at the tightest honest gutters, then glued
        offsets, paper, notes = lay_page([record(subs[n][0], groups[n], n) for n in groups])
        frame = (0.0, 0.0, tuple(paper))
        circ.warnings += notes
    else:
        offsets = sheet_offsets(boxes, fixed or {}, back)
    for name, (ox, oy) in offsets.items():
        circ.warnings.append(f"block {name} at ({ox / G:.0f}, {oy / G:.0f}) grids")
    full = Layout(circuit=circ, placements={})
    full.pinned = []
    full.kept_wires = []
    for name, (lay, _) in subs.items():
        ox, oy = offsets[name]
        for ref, pl in lay.placements.items():
            full.placements[ref] = Placement(ref, round(pl.x + ox, 4), round(pl.y + oy, 4), pl.angle, pl.hflip, pl.text_side)
        if getattr(lay, "as_drawing", False):
            # a block the placer drew whole (pinblocks): every port and every
            # wire carries over as a drawing, the way a pull's does, and the
            # router draws nothing of it again. Assembled from placements and
            # pinned ports alone, the buses it drew were lost and every ground
            # pin bought its own symbol.
            from .edit import _wires_out
            from .model import Port
            base = len(full.kept_wires)
            for po in lay.ports:
                pin = next((pn for pn, pid in lay.port_for.items() if pid == po.id), None)
                if pin is None:
                    continue
                q = Port("", po.net, po.kind, round(po.x + ox, 4), round(po.y + oy, 4), po.angle)
                q.dx = q.dy = None
                q.drawn = True
                q.island = getattr(po, "island", False)
                full.pinned.append((tuple(pin), q))
            for w in _wires_out(lay):
                w = dict(w)
                w["drawn"] = True               # the placer's: a --rewire keeps it, the router's it draws again
                w["points"] = [[round(x + ox, 4), round(y + oy, 4)] for x, y in w["points"]]
                for key in ("end1", "end2"):
                    e = list(w[key])
                    if e[0] == "wire":
                        e[1] += base
                    w[key] = e
                full.kept_wires.append(w)
            continue
        full.pinned.extend((pin, po) for pin, po in lay.pinned if not getattr(po, "auto", False))
    full.blocks = {name: list(refs) for name, refs in groups.items()}
    if frame is not None:
        full.kicad_frame = frame                # the page lay_page set: the drawing stands where it centred it
    mark = len(full.warnings)
    edit.reclaim(full)
    edit.finish(full)
    if fixed:
        # a block the keep puts back whole sits here as its placer drew it,
        # at offset zero, on top of every other kept block: what its pins'
        # ports sit on now is not on the sheet. The build checks the kept
        # drawing again after the keep (svf run 5: R11.2's port "on J1")
        held = {r for n in fixed if n in groups for r in groups[n]}
        full.warnings[mark:] = [w for w in full.warnings[mark:]
                                if not (re.match(r"([A-Za-z0-9_]+)\.\S+: pinned ", w) and
                                        re.match(r"([A-Za-z0-9_]+)\.", w).group(1) in held)]
    full.readings = readings
    full.warnings += faces
    full.spare += [r for r in spares if r not in full.spare]
    return full


def arrange(subs: dict[str, tuple[Layout, tuple]], fixed: dict | None = None, square: bool = True) -> dict[str, tuple[float, float]]:
    """Shelves: the largest first, by height into rows no wider than about
    2.4x the widest, so the set comes out roughly square. The figures of
    one block are set out by these (pinblocks); a sheet's blocks are set
    out by `pack`, in the circuit file's order, on a landscape page.
    A block in `fixed` (sheet mm, kept_extents) keeps its own spot, which
    the keep restores: it gets a zero offset and no shelf, and the shelves
    start one margin below the lowest of them, at their left edge."""
    fixed = {n: e for n, e in (fixed or {}).items() if n in subs}
    def size(e):
        return e[2] - e[0], e[3] - e[1]
    free = {n: subs[n] for n in subs if n not in fixed}
    if not free:
        return {n: (0.0, 0.0) for n in subs}
    if fixed:
        return _fill(free, fixed)
    subs = free
    order = sorted(subs, key=lambda n: (-size(subs[n][1])[1], -size(subs[n][1])[0]))
    area = sum(size(subs[n][1])[0] * size(subs[n][1])[1] for n in subs)
    widest = max(size(subs[n][1])[0] for n in subs)
    limit = max(widest, (area * 1.6) ** 0.5)      # rows about as wide as the sheet is tall
    m = MARGIN * G
    offsets, (W, H) = _shelve(subs, order, limit, m)
    # `square`: False on a tile with a housekeeping row (a supply unit, an
    # unused section), which stands under the rest by its own rule (pin-blocks.md,
    # Last): squared, summer-tlv9002's U1C stood beside its path
    if square and H > W and os.environ.get("SCH_FIGURES_SQUARE", "1") != "0":
        # a set that came out taller than wide (three figures of like size one
        # over another: the dock's OTG, its USB-C, its clamp and its switch)
        # takes the row width that sits best on a landscape page, when that is
        # clearly so: the measure is the page's, max(width / 1.41, height)
        fit = lambda w, h: max(w / 2 ** 0.5, h)
        best = (fit(W, H), offsets)
        sizes = [size(subs[n][1])[0] for n in order]
        for i in range(len(order)):
            for j in range(i + 1, len(order) + 1):
                L = sum(sizes[i:j]) + m * (j - i - 1)
                if L <= limit or L < widest:
                    continue
                o, (w, h) = _shelve(subs, order, L, m)
                if fit(w, h) < best[0] - 1e-6:
                    best = (fit(w, h), o)
        if best[0] < 0.85 * fit(W, H):
            offsets = best[1]
    return offsets


def _shelve(subs, order, limit, m):
    """Shelves at one row width: the offsets, and the set's (width, height)."""
    offsets: dict[str, tuple[float, float]] = {}
    x, y_top, row_h, right = 0.0, 0.0, 0.0, 0.0
    for name in order:
        x0, y0, x1, y1 = subs[name][1]
        w, h = x1 - x0, y1 - y0
        if x > 0 and x + w > limit + 1e-6:
            x, y_top, row_h = 0.0, y_top - row_h - m, 0.0
        offsets[name] = (snap(x - x0), snap(y_top - y1))
        right = max(right, x + w)
        x += w + m
        row_h = max(row_h, h)
    return offsets, (right, -(y_top - row_h))


def _fill(free: dict, fixed: dict, order: list[str] | None = None, hint: dict | None = None) -> dict[str, tuple[float, float]]:
    """Blocks drawn again beside the ones the keep puts back: each, in the
    circuit file's order, at the spot beside (right of, tops level) or below
    (left edges level) a block already down, clear of every block by a
    gutter. Of those spots: the one on the smallest landscape page, then
    one beside or below the block it follows in the file (reading order),
    then the one that fills a landscape page's proportion best, then the
    smaller box, then up and left. The shelves used to start below the
    lowest kept block, so each `sch rebuild --block` moved its block further
    down the sheet (the INA226 breakout's LOAD went 77 to 196 grids down
    in three rebuilds and the page grew to A0), and largest-first strung
    the blocks a design gained later (the dock's MIDI in and out) along
    the bottom in no order."""
    m = GUTTER + 2 * G                            # the kept boxes are the keep's guess at a window
    offsets: dict[str, tuple[float, float]] = {n: (0.0, 0.0) for n in fixed}
    down = dict(fixed)                            # name -> sheet mm box (x0, y0, x1, y1), y up
    order = [n for n in (order or []) if n in free or n in fixed] or list(fixed) + list(free)
    order += [n for n in list(fixed) + list(free) if n not in order]
    def clear(r):
        e = 1e-6                                  # a spot exactly one gutter off, as the candidates are
        return all(r[2] + m <= d[0] + e or d[2] + m <= r[0] + e or r[3] + m <= d[1] + e or d[3] + m <= r[1] + e
                   for d in down.values())
    def flip(b):                                  # y up -> the page's y down
        return (b[0], -b[3], b[2], -b[1])
    for k, name in enumerate(order):
        if name not in free:
            continue
        x0, y0, x1, y1 = free[name][1]
        w, h = x1 - x0, y1 - y0
        prev = next((order[q] for q in range(k - 1, -1, -1) if order[q] in down), None)
        best = None
        if name in (hint or {}):
            # a block `sch rebuild` drew again goes back where it stood (its first
            # part where it was) when it still clears its neighbours there; the
            # kept boxes are the keep's guess, read a grid apart
            hx0, hy0, _hx1, _hy1 = hint[name]
            r = (hx0, hy0, hx0 + w, hy0 + h)
            if all(r[2] + G <= d[0] or d[2] + G <= r[0] or r[3] + G <= d[1] or d[3] + G <= r[1] for d in down.values()):
                best = ((-1,), r)
        for dn, d in ([] if best else down.items()):
            for left, top in ((d[2] + m, d[3]), (d[0], d[1] - m)):
                left, top = snap(left), snap(top)
                r = (left, top - h, left + w, top)
                if not clear(r):
                    continue
                boxes = [flip(b) for b in list(down.values()) + [r]]
                uw = max(b[2] for b in boxes) - min(b[0] for b in boxes)
                uh = max(b[3] for b in boxes) - min(b[1] for b in boxes)
                key = (page_index(boxes), dn != prev, round(max(uw / 2 ** 0.5, uh), 1), round(uw * uh, 1), -top, left)
                if best is None or key < best[0]:
                    best = (key, r)
        if best is None:                         # nothing beside or below clears: under everything
            left = snap(min(e[0] for e in down.values())); top = snap(min(e[1] for e in down.values()) - m)
            r = (left, top - h, left + w, top)
        else:
            r = best[1]
        offsets[name] = (snap(r[0] - x0), snap(r[3] - y1))
        down[name] = r
    return offsets


def sheet_offsets(boxes: dict[str, tuple[float, float, float, float]], fixed: dict | None = None,
                  hint: dict | None = None) -> dict[str, tuple[float, float]]:
    """Every block's move on the sheet. `boxes` (window(), in the circuit
    file's order); `fixed`, the blocks the keep puts back whole, which stay
    (zero) while the rest are set beside them (_fill). With none kept, the
    page is laid fresh (pack)."""
    fixed = {n: e for n, e in (fixed or {}).items() if n in boxes}
    if not fixed:
        return page_offsets(boxes)
    free = {n: (None, boxes[n]) for n in boxes if n not in fixed}
    if not free:
        return {n: (0.0, 0.0) for n in boxes}
    return _fill(free, fixed, list(boxes), hint)


def snap(v: float) -> float:
    return round(round(v / G) * G, 4)



# --- the page: blocks in reading order on a landscape sheet ------------------

GUTTER = 2 * G          # between two blocks' windows; each window pads its ink by four grids already
TITLE_BAND = 4 * G      # the block's name over its window (title_spot)
TITLE_SIZE = 2.54       # mm, the name's letters: twice a pin's
# KiCad's own title block, bottom right inside the 10 mm border, and a little air round it
CORNER_W, CORNER_H = 125.0, 47.0


def _page_margin() -> float:
    from .kicad_out import MARGIN as M
    return M


def papers() -> list[tuple[str, float, float]]:
    from .kicad_out import PAPERS
    return list(PAPERS)


def page_fits(paper, boxes: list[tuple[float, float, float, float]], margin: float | None = None) -> bool:
    """Boxes (x0, y0, x1, y1), mm, y down from the drawing's top-left corner,
    which the page sets one margin in from its own (kicad_out.sheet_frame;
    `margin`, lay_page's own): inside the margins, and clear of the title
    block's corner."""
    M = _page_margin() if margin is None else margin
    _, pw, ph = paper
    if not boxes:
        return True
    w = max(b[2] for b in boxes) - min(b[0] for b in boxes)
    h = max(b[3] for b in boxes) - min(b[1] for b in boxes)
    if w > pw - 2 * M + 1e-6 or h > ph - 2 * M + 1e-6:
        return False
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    cx, cy = pw - CORNER_W, ph - CORNER_H
    return all(not (M + b[2] - x0 > cx and M + b[3] - y0 > cy) for b in boxes)


def page_index(boxes, margin: float | None = None) -> int:
    """The smallest ISO page (0 = A4) the boxes fit; len(papers()) when none does."""
    ps = papers()
    return next((i for i, p in enumerate(ps) if page_fits(p, boxes, margin)), len(ps))


def _row(sizes: list[tuple[float, float]], i: int, j: int, gx: float, gy: float):
    """Blocks i..j-1 as one row, tops level. The tallest sets the row's
    height; a run of up to three that follow one another stack as a column
    where they fit under it. Returns (width, height, columns), columns as
    lists of indices, the fewest-wide way."""
    hr = max(sizes[k][1] for k in range(i, j))
    best = {i: (0.0, [])}
    for k in range(i + 1, j + 1):
        cand = None
        for c in (1, 2, 3):
            s = k - c
            if s < i or s not in best:
                continue
            col = range(s, k)
            ch = sum(sizes[q][1] for q in col) + gy * (c - 1)
            if c > 1 and ch > hr + 1e-6:
                continue
            w = best[s][0] + (gx if s > i else 0.0) + max(sizes[q][0] for q in col)
            if cand is None or w < cand[0] - 1e-6:
                cand = (w, best[s][1] + [list(col)])
        if cand is not None:
            best[k] = cand
    w, cols = best[j]
    return w, hr, cols


def pack(sizes: list[tuple[float, float]], gx: float = GUTTER, gy: float = GUTTER) -> list[tuple[float, float]]:
    """Top-left corners (mm, y down) for boxes of these (w, h), in this
    order: left to right, top to bottom, like words in a paragraph. The
    rows are broken as a typesetter breaks lines: for every row width
    worth trying, the breaks that give the shortest page (then the least
    ragged right edge); of those layouts, the one on the smallest landscape
    ISO page, then the one that fills that page's proportion best, then
    the fewest holes."""
    n = len(sizes)
    if n == 0:
        return []
    rows = {(i, j): _row(sizes, i, j, gx, gy) for i in range(n) for j in range(i + 1, n + 1)}
    widths = sorted({r[0] for r in rows.values()})       # unrounded: a width rounded down shut its own row out
    area = sum(w * h for w, h in sizes)
    best = None
    for L in widths:
        # best[i]: (height, ragged, breaks) for blocks i.. at most L wide
        f: dict[int, tuple] = {n: (0.0, 0.0, [])}
        for i in range(n - 1, -1, -1):
            cand = None
            for j in range(i + 1, n + 1):
                w, h, _ = rows[(i, j)]
                if w > L + 1e-6 or j not in f:
                    continue
                th, rg, br = f[j]
                th = th + h + (gy if j < n else 0.0)
                rg = rg + (0.0 if j == n else ((L - w) / G) ** 2)
                c = (round(th, 3), round(rg, 3), [(i, j)] + br)
                if cand is None or c[:2] < cand[:2]:
                    cand = c
            if cand is not None:
                f[i] = cand
        if 0 not in f:
            continue
        spots = _place(sizes, [rows[b] for b in f[0][2]], gx, gy)
        boxes = [(x, y, x + sizes[k][0], y + sizes[k][1]) for k, (x, y) in enumerate(spots)]
        W = max(b[2] for b in boxes); H = max(b[3] for b in boxes)
        holes = (W * H - area) / (G * G)
        key = (page_index(boxes), round(max(W / 2 ** 0.5, H) / G), round(f[0][1] + holes))
        if best is None or key < best[0]:
            best = (key, spots)
    return best[1]


def _place(sizes, rows, gx, gy) -> list[tuple[float, float]]:
    out: dict[int, tuple[float, float]] = {}
    y = 0.0
    for w, hr, cols in rows:
        x = 0.0
        for col in cols:
            cy = y
            for q in col:
                out[q] = (x, cy)
                cy += sizes[q][1] + gy
            x += max(sizes[q][0] for q in col) + gx
        y += hr + gy
    return [out[k] for k in range(len(sizes))]


def window(lay: Layout, refs: list[str], name: str | None = None) -> tuple[float, float, float, float]:
    """Sheet mm a block takes on the page: its tile's window (block_extent),
    and its name's band over the top. Two windows apart, no tile shows a
    neighbour's ink, so a block moved whole keeps the picture its tile was
    signed on; and the names of a row stand level, as its windows' tops do."""
    try:
        e = block_extent(lay, refs)
    except Exception:
        e = (0, 0, 0, 0)
    if e == (0, 0, 0, 0):
        x0, y0, x1, y1 = extent(lay)
        e = (x0 - 4 * G, y0 - 4 * G, x1 + 4 * G, y1 + 4 * G)
    return (e[0], e[1], e[2], e[3] + (TITLE_BAND if titled(refs, name) else 0.0))


def titled(refs: list[str], name: str | None) -> bool:
    """A block of one part named for it (a part no `block` line names) has its
    reference for a name already; every other block carries its name."""
    return not (len(refs) == 1 and (name is None or name == refs[0]))


def page_offsets(boxes: dict[str, tuple[float, float, float, float]]) -> dict[str, tuple[float, float]]:
    """Each block's move (sheet mm, y up as the layout has it) to set the
    boxes out by `pack` in the dict's order, the first at the origin."""
    names = list(boxes)
    sizes = [(boxes[n][2] - boxes[n][0], boxes[n][3] - boxes[n][1]) for n in names]
    spots = pack(sizes)
    return {n: (snap(x - boxes[n][0]), snap(-y - boxes[n][3])) for n, (x, y) in zip(names, spots)}


# --- the page, set as type: minimum gutters, then glue ----------------------

# a set page's margin: eight grids, 8 mm inside KiCad's drawn frame. The writer
# keeps ten round a drawing it fits itself (kicad_out.MARGIN); a page set here
# is set to the paper, and two grids each side were the dock mini's A2
PACK_MARGIN = 8 * G
EPS = G                 # air past what a tile's window may reach: no neighbour's ink inside it
GLUE_H = 10 * G         # the most a gutter in a row stretches; past it the row is centred
GLUE_V = 8 * G          # the most a gutter between rows stretches; past it the drawing is centred


def ink_extent(layout: Layout, refs: list[str], text: bool = True):
    """Sheet mm (y up) of what the block draws, as a tile would show it: its
    parts whole (body, pins, text), its flags and the labels on its wires,
    and its wires. None when nothing is placed. `text=False`: the parts'
    bodies and pins without their reference and value."""
    from .place import part_item
    from .scene import item_bbox, port_item
    xs, ys = [], []
    inside = set(refs)
    for ref in refs:
        if ref in layout.placements:
            it = part_item(layout, ref)
            if not text:
                it.texts = []
            b = item_bbox(it)
            xs += [b[0], b[2]]; ys += [b[1], b[3]]
    spots = set()
    for w in getattr(layout, "wires", None) or []:
        ends = (getattr(w, "end1", None), getattr(w, "end2", None))
        if any(e and e[0] == "pin" and e[1] in inside for e in ends):
            for x, y in w.points:
                xs.append(x); ys.append(y)
                spots.add((round(x, 3), round(y, 3)))
    ports = {p.id: p for p in layout.ports}
    mine = {pid for pin, pid in layout.port_for.items() if pin[0] in inside}
    for po in layout.ports:
        if po.id in mine or (round(po.x, 3), round(po.y, 3)) in spots:
            b = item_bbox(port_item(po))
            xs += [b[0], b[2]]; ys += [b[1], b[3]]
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def title_box(win, name: str):
    """Where title_spots writes the name (y up): a grid over the window, four
    grids in from its left edge."""
    x = win[0] + 4 * G
    y = win[3] + G
    return (x, y, x + len(name) * TITLE_SIZE * 0.85, y + TITLE_SIZE * 1.3)


def record(lay: Layout, refs: list[str], name: str, figs=None) -> dict:
    """What the page needs of a block (sheet mm, y up): `win`, its tile's
    window; `core`, its ink and its name, which nothing else may touch.
    `figs` (refigure's): the block as it will stand once its figures move."""
    if figs is not None:
        return _record_moved(lay, refs, name, *figs)
    try:
        win = block_extent(lay, refs)
    except Exception:
        win = (0, 0, 0, 0)
    ink = None
    try:
        ink = ink_extent(lay, refs)
    except Exception:
        ink = None
    if win == (0, 0, 0, 0):
        x0, y0, x1, y1 = extent(lay)
        win = (x0 - 4 * G, y0 - 4 * G, x1 + 4 * G, y1 + 4 * G)
    if ink is None:
        ink = (win[0] + 4 * G, win[1] + 4 * G, win[2] - 4 * G, win[3] - 4 * G)
    core = ink
    if titled(refs, name):
        t = title_box(win, name)
        core = (min(core[0], t[0]), min(core[1], t[1]), max(core[2], t[2]), max(core[3], t[3]))
    return {"name": name, "win": win, "core": core}


def _record_moved(lay, refs, name, figs, moves) -> dict:
    """record() of a block whose figures stand moved by `moves`: its window is
    the union of its figures' windows, moved (a window is the box round its
    points, so the union is the whole's), its ink the union of theirs."""
    wins, inks = [], []
    for k, f in enumerate(figs):
        dx, dy = moves.get(k, (0.0, 0.0))
        w = block_extent(lay, f); i = ink_extent(lay, f) or w
        wins.append((w[0] + dx, w[1] + dy, w[2] + dx, w[3] + dy))
        inks.append((i[0] + dx, i[1] + dy, i[2] + dx, i[3] + dy))
    u = lambda bs: (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))
    win, core = u(wins), u(inks)
    if titled(refs, name):
        t = title_box(win, name)
        core = u([core, t])
    return {"name": name, "win": win, "core": core}


def _item(r: dict):
    """(w, h, pad left, right, top, bottom), y down: the core's size and how far
    the window runs past it on each side (never under nothing)."""
    c, w = r["core"], r["win"]
    return (c[2] - c[0], c[3] - c[1], max(0.0, c[0] - w[0]), max(0.0, w[2] - c[2]),
            max(0.0, w[3] - c[3]), max(0.0, c[1] - w[1]))


def _gap(a_pad: float, b_pad: float) -> float:
    """Two cores apart by the further-reaching window between them, and a
    grid: each window stops short of the other block's ink."""
    return max(a_pad, b_pad) + EPS


def _row2(items, i, j):
    """Blocks i..j-1 as a row, tops level, the tallest setting its height; a
    run of up to four that follow one another stack as a column where they
    fit under it. Returns (width, height, columns, pad top, pad bottom)."""
    hr = max(items[k][1] for k in range(i, j))
    best = {i: (0.0, [], 0.0)}
    for k in range(i + 1, j + 1):
        cand = None
        for c in (1, 2, 3, 4):
            s = k - c
            if s < i or s not in best:
                continue
            col = list(range(s, k))
            ch = items[col[0]][1]
            for u, v in zip(col, col[1:]):
                ch += _gap(items[u][5], items[v][4]) + items[v][1]
            if c > 1 and ch > hr + 1e-6:
                continue
            pl = max(items[q][2] for q in col); pr = max(items[q][3] for q in col)
            w0, cols, last_pr = best[s]
            w = w0 + (_gap(last_pr, pl) if s > i else 0.0) + max(items[q][0] for q in col)
            if cand is None or w < cand[0] - 1e-6:
                cand = (w, cols + [col], pr)
        if cand is not None:
            best[k] = cand
    w, cols, _ = best[j]
    return (w, hr, cols, max(items[q][4] for q in range(i, j)), max(items[q][5] for q in range(i, j)))


def _layouts(items):
    """For every row width worth trying, the row breaks that make the
    drawing shortest, then least ragged. Yields (rows, width, height)."""
    n = len(items)
    rows = {(i, j): _row2(items, i, j) for i in range(n) for j in range(i + 1, n + 1)}
    for L in sorted({r[0] for r in rows.values()}):
        f: dict[int, tuple] = {n: (0.0, 0.0, [], 0.0)}
        for i in range(n - 1, -1, -1):
            cand = None
            for j in range(i + 1, n + 1):
                w, h, _c, pt, pb = rows[(i, j)]
                if w > L + 1e-6 or j not in f:
                    continue
                th, rg, br, pt_next = f[j]
                th = h + (th + _gap(pb, pt_next) if j < n else 0.0)
                rg = rg + (0.0 if j == n else ((L - w) / G) ** 2)
                c = (round(th, 3), round(rg, 3), [(i, j)] + br, pt)
                if cand is None or c[:2] < cand[:2]:
                    cand = c
            if cand is not None:
                f[i] = cand
        if 0 in f:
            got = [rows[b] + (b,) for b in f[0][2]]
            yield got, max(r[0] for r in got), f[0][0], f[0][1]


def _usable(paper):
    M = PACK_MARGIN
    return paper[1] - 2 * M, paper[2] - 2 * M


def _min_boxes(items, rows):
    """The layout at its minimum gutters from (0, 0), y down: one box per item."""
    out = {}
    y = 0.0
    prev_pb = None
    for w, hr, cols, pt, pb, _b in rows:
        if prev_pb is not None:
            y += _gap(prev_pb, pt)
        x, last_pr = 0.0, None
        for col in cols:
            pl = max(items[q][2] for q in col)
            if last_pr is not None:
                x += _gap(last_pr, pl)
            cy = y
            for u, q in enumerate(col):
                if u:
                    cy += _gap(items[col[u - 1]][5], items[q][4])
                out[q] = (x, cy, x + items[q][0], cy + items[q][1])
                cy += items[q][1]
            x += max(items[q][0] for q in col)
            last_pr = max(items[q][3] for q in col)
        y += hr
        prev_pb = pb
    return [out[k] for k in range(len(items))]


def _set(items, rows, paper):
    """The rows on the page with glue (sheet mm from the paper's top-left, y
    down): the gutters between rows stretch evenly, up to GLUE_V each, and
    what is left centres the drawing; each row's gutters stretch to fill the
    width, up to GLUE_H each, and what is left centres the row. A row that
    comes down beside the title block fills only the width left of it.
    Returns one box per item."""
    M = PACK_MARGIN
    _, pw, ph = paper
    uw, uh = _usable(paper)
    heights = [r[1] for r in rows]
    gaps = [_gap(a[4], b[3]) for a, b in zip(rows, rows[1:])]
    hmin = sum(heights) + sum(gaps)

    def tops(extra_each, top):
        ys, y = [], top
        for k, h in enumerate(heights):
            ys.append(y)
            y += h + (gaps[k] + extra_each if k < len(gaps) else 0.0)
        return ys

    def limit(top_y, h):
        return (pw - CORNER_W - M) if top_y + h > ph - CORNER_H else (pw - M)

    def fits(ys):
        return all(rows[k][0] <= limit(ys[k], heights[k]) - M + 1e-6 for k in range(len(rows)))

    extra = min(GLUE_V, (uh - hmin) / max(1, len(gaps))) if gaps else 0.0
    extra = max(0.0, extra)
    spare = uh - hmin - extra * len(gaps)
    ys = tops(extra, M + spare / 2)
    if not fits(ys):
        # the bottom row stretched into the title block: from the top margin, the
        # rows' glue let out a grid at a time until it clears
        e = extra
        while e > 0 and not fits(tops(e, M)):
            e = max(0.0, e - G)
        ys = tops(e, M)
    out = {}
    for k, (w, hr, cols, _pt, _pb, _b) in enumerate(rows):
        room = limit(ys[k], heights[k]) - M
        cgaps = []
        for a, b in zip(cols, cols[1:]):
            cgaps.append(_gap(max(items[q][3] for q in a), max(items[q][2] for q in b)))
        stretch = min(GLUE_H, (room - w) / len(cgaps)) if cgaps else 0.0
        stretch = max(0.0, stretch)
        x = M + max(0.0, room - w - stretch * len(cgaps)) / 2
        for c, col in enumerate(cols):
            cy = ys[k]
            for u, q in enumerate(col):
                if u:
                    cy += _gap(items[col[u - 1]][5], items[q][4])
                out[q] = (x, cy, x + items[q][0], cy + items[q][1])
                cy += items[q][1]
            x += max(items[q][0] for q in col)
            if c < len(cgaps):
                x += cgaps[c] + stretch
    return [out[k] for k in range(len(items))]


def lay_page(recs: list[dict]) -> tuple[dict, tuple, list[str]]:
    """The page for these blocks, in this order (the circuit file's):
    ({name: (dx, dy) move, y up}, paper, notes). Rows are broken at the
    smallest gutter that keeps every tile honest (no neighbour's ink inside
    its window); the smallest landscape ISO page that holds them clear of
    the title block is the page, and of the breaks that fit it, the one that
    fills its proportion best; then the gutters stretch as a typesetter's
    glue and the drawing is centred. The move puts each block where the
    page sets it in a frame whose origin is the paper's corner
    (kicad_frame (0, 0, paper)). The notes say when the next smaller page
    was missed narrowly, and when one block alone forces the size."""
    items = [_item(r) for r in recs]
    ps = papers()
    cands = []
    for rows, W, H, rg in _layouts(items):
        boxes = _min_boxes(items, rows)
        cands.append((page_index(boxes, PACK_MARGIN), W, H, rg, rows))
    best_page = min(c[0] for c in cands)
    notes = []
    if best_page >= len(ps):
        paper = ("User", 0.0, 0.0)
        rows = min(cands, key=lambda c: (max(c[1] / 2 ** 0.5, c[2]), c[3]))[4]
        boxes = _min_boxes(items, rows)
        M = PACK_MARGIN
        paper = ("User", snap(max(b[2] for b in boxes) + 2 * M + CORNER_W), snap(max(b[3] for b in boxes) + 2 * M))
        boxes = [(b[0] + M, b[1] + M, b[2] + M, b[3] + M) for b in boxes]
    else:
        paper = ps[best_page]
        uw, uh = _usable(paper)
        on = [c for c in cands if c[0] == best_page]
        # the breaks whose rows are all near full first (no row but the last under
        # 70 % of the widest: dsp-g474's LDO stood alone over three
        # full rows), then the one shaped most like the page, so the glue spreads evenly
        def ragged(c):
            ws = [r[0] for r in c[4][:-1]]
            return round(max([(c[1] - w) / c[1] for w in ws] or [0.0]), 1)
        rows = min(on, key=lambda c: (ragged(c) > 0.3, round(abs(c[1] / uw - c[2] / uh), 2), c[3]))[4]
        boxes = _set(items, rows, paper)
        if best_page > 0:
            sw, sh = _usable(ps[best_page - 1])
            miss = min(max(c[1] / sw, c[2] / sh) for c in cands) - 1.0
            alone = [r["name"] for r, it in zip(recs, items) if it[0] > sw or it[1] > sh]
            if alone:
                notes.append(f"page:    {paper[0]}: {', '.join(alone)} alone does not fit {ps[best_page - 1][0]}")
            elif miss < 0.10:
                notes.append(f"page:    {paper[0]}: the blocks miss {ps[best_page - 1][0]} by {max(miss, 0) * 100:.0f}% "
                             f"at the tightest gutters (or by its title block)")
    moves = {}
    for r, b in zip(recs, boxes):
        c = r["core"]
        moves[r["name"]] = (snap(b[0] - c[0]), snap(-b[1] - c[3]))
    return moves, paper, notes


# --- a block's pieces, set out again inside it (sch pack --figures) -----------

FIGURE_GAP = 6 * G      # two figures of one block apart, as the shelves set them (pin-blocks.md, Last)


def pieces(layout: Layout, refs: list[str]) -> list[list[str]]:
    """The block's figures: its parts joined by drawn wire (through other
    wires, junctions and a symbol two of them run to), each a list of refs in
    the block's order. A part no wire joins to another is a figure alone."""
    inside = [r for r in refs if r in layout.placements]
    par: dict = {}

    def find(a):
        par.setdefault(a, a)
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    def join(a, b):
        par[find(a)] = find(b)

    for r in inside:
        find(("ref", r))
    for i, w in enumerate(getattr(layout, "wires", None) or []):
        me = ("wire", i)
        find(me)
        for e in (getattr(w, "end1", None), getattr(w, "end2", None)):
            if not e:
                continue
            if e[0] == "pin" and e[1] in inside:
                join(me, ("ref", e[1]))
            elif e[0] == "wire":
                join(me, ("wire", e[1]))
            elif e[0] == "port":
                join(me, ("port", e[1]))
    groups: dict = {}
    for r in inside:
        groups.setdefault(find(("ref", r)), []).append(r)
    return list(groups.values())


def _supply_unit(circ, ref: str) -> bool:
    nets = [circ.net_of(ref, q.number) for q in circ.parts[ref].comp.symbol.pins]
    return any(n is not None for n in nets) and all(n is None or n.power for n in nets)


def figures(layout: Layout, refs: list[str], text: bool = True):
    """The block's figures as they stand: pieces() whose ink boxes overlap or
    stand closer than two grids are one figure (a bypass cap standing over
    its own symbols inside its chip's drawing is the chip's). Returns
    (figures, their ink boxes). `text=False` judges nearness by the parts'
    bodies alone: CHARGE's cell connector, its long value running back
    toward the charger, read as the charger's own."""
    figs = [list(f) for f in pieces(layout, refs)]
    inks = [ink_extent(layout, f) for f in figs]
    keep = [(f, e, ink_extent(layout, f, text=text)) for f, e in zip(figs, inks) if e is not None]
    figs, inks, near_ = [f for f, _, _ in keep], [e for _, e, _ in keep], [n for _, _, n in keep]
    near = lambda a, b: not (a[2] + 2 * G <= b[0] or b[2] + 2 * G <= a[0] or a[3] + 2 * G <= b[1] or b[3] + 2 * G <= a[1])
    merged = True
    while merged:
        merged = False
        for i in range(len(figs)):
            for j in range(i + 1, len(figs)):
                if near(near_[i], near_[j]):
                    u = lambda a, b: (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                    figs[i] += figs[j]
                    inks[i] = u(inks[i], inks[j]); near_[i] = u(near_[i], near_[j])
                    del figs[j]; del inks[j]; del near_[j]
                    merged = True
                    break
            if merged:
                break
    order = {r: k for k, r in enumerate(refs)}
    figs = [sorted(f, key=lambda r: order.get(r, 0)) for f in figs]
    return figs, inks


def refigure(layout: Layout, refs: list[str]) -> list:
    """Other ways to set a block's figures out inside it, each figure whole,
    six grids apart by their ink (the shelves' spacing): for every row width
    the shelves can take, the layout, deduplicated, and of those the
    shortest and the one that sits best on a landscape page. A pasted block
    keeps its own arrangement until asked: the dock mini's MCU stood its
    USB-C socket under its controller, the block half air. Returns
    [(figures, {figure: (dx, dy)}), ...], empty when the block has one
    figure or a supply unit (its row stands under by its own rule)."""
    figs, inks = figures(layout, refs)
    if len(figs) < 2:
        return []
    circ = layout.circuit
    if any(_supply_unit(circ, r) for f in figs for r in f if circ.parts[r].kind == "ic"):
        return []
    fit = lambda w, h: max(w / 2 ** 0.5, h)
    ux0 = min(e[0] for e in inks); uy1 = max(e[3] for e in inks)
    was = (max(e[2] for e in inks) - ux0, uy1 - min(e[1] for e in inks))
    subs = {k: (None, e) for k, e in enumerate(inks)}
    order = sorted(subs, key=lambda k: (-(inks[k][3] - inks[k][1]), -(inks[k][2] - inks[k][0])))
    widest = max(e[2] - e[0] for e in inks)
    sizes = [inks[k][2] - inks[k][0] for k in order]
    seen, outs = set(), []
    for i in range(len(order)):
        for j in range(i + 1, len(order) + 1):
            L = sum(sizes[i:j]) + FIGURE_GAP * (j - i - 1)
            if L < widest - 1e-6:
                continue
            o, (w, h) = _shelve(subs, order, L, FIGURE_GAP)
            key = tuple(sorted(o.items()))
            if key in seen:
                continue
            seen.add(key)
            outs.append((w, h, o))
    picks = []
    for pick in (min(outs, key=lambda t: (t[1], t[0])), min(outs, key=lambda t: (fit(t[0], t[1]), t[1]))):
        w, h, o = pick
        if (w, h) == was or any(p is o for p in picks) or w * h > 1.15 * was[0] * was[1]:
            continue
        picks.append(o)
    res = []
    for o in picks:
        # the set where the block's top-left corner was
        nx0 = min(inks[k][0] + o[k][0] for k in o); ny1 = max(inks[k][3] + o[k][1] for k in o)
        sx, sy = snap(ux0 - nx0), snap(uy1 - ny1)
        res.append((figs, {k: (snap(o[k][0] + sx), snap(o[k][1] + sy)) for k in o}))
    return res

def wired_across(layout: Layout, groups: dict[str, list[str]]) -> list[tuple[str, list[str]]]:
    """Drawn runs that join pins of two blocks: (net, the blocks), one per run.
    Blocks meet through flags and symbols; a run the router laid from a part
    no block line names onto another block's rail (sc3's R7 onto TC's +3V3)
    is cut when the blocks move apart, and that pin then takes a symbol of its own."""
    of = {r: n for n, rs in groups.items() for r in rs}
    ws = getattr(layout, "wires", None) or []
    par = list(range(len(ws)))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i, w in enumerate(ws):
        for e in (getattr(w, "end1", None), getattr(w, "end2", None)):
            if e and e[0] == "wire" and 0 <= e[1] < len(ws):
                par[find(i)] = find(e[1])
    runs: dict = {}
    for i, w in enumerate(ws):
        for e in (getattr(w, "end1", None), getattr(w, "end2", None)):
            if e and e[0] == "pin" and e[1] in of:
                runs.setdefault(find(i), (w.net, set()))[1].add(of[e[1]])
    return [(net, sorted(bs)) for net, bs in runs.values() if len(bs) > 1]


def satellites(layout: Layout, refs: list[str]):
    """A block's small figure that meets a bigger one only through flags or
    rail symbols, set beside the pins it meets: on that side of the bigger
    figure, six grids off its ink, its own pins on those nets level with
    theirs. A pasted block keeps its library's arrangement, and the dock
    mini's HP had its output jack parked far under the amplifier whose
    OUT_L and OUT_R it carries, CHARGE its cell connector off in a corner
    joined by a BAT symbol. Ground is no meeting: everything meets on it.
    Returns (figures, {figure: (dx, dy)}) or None when no figure moves."""
    figs, inks = figures(layout, refs, text=False)
    if len(figs) < 2:
        return None
    circ = layout.circuit
    area = lambda e: (e[2] - e[0]) * (e[3] - e[1])
    order = sorted(range(len(figs)), key=lambda k: -area(inks[k]))
    moves: dict = {}
    boxes = list(inks)

    def nets_of(f):
        out = {}
        for r in f:
            for q in circ.parts[r].comp.symbol.pins:
                n = circ.net_of(r, q.number)
                if n is None:
                    continue
                if n.power and _kind_of(n) == "gnd":
                    continue
                out.setdefault(n.name, []).append((r, q.number))
        return out

    for k in order[1:]:
        f = figs[k]
        # a connector and at most two parts of its own: a bypass cap standing on
        # its own symbols is its chip's, and stays where its chip's drawing has it
        if len(f) > 3 or area(inks[k]) * 2 > area(inks[order[0]]) \
                or not any(circ.parts[r].kind == "connector" for r in f):
            continue
        mine = nets_of(f)
        best = None
        for g in [j for j in order if j != k and area(inks[j]) > area(inks[k])]:
            theirs = nets_of(figs[g])
            shared = [n for n in mine if n in theirs]
            if not shared:
                continue
            pins = [p for n in shared for p in theirs[n]]
            sides = [round(layout.pin_dir(*p)[0]) for p in pins]
            side = 1 if sides.count(1) >= sides.count(-1) else -1
            if not any(sides):
                continue
            # the pins on that side: a feedback resistor's far end on the other is not where it meets
            pins = [p for p, s_ in zip(pins, sides) if s_ == side]
            gy = sum(layout.pin_tip(*p)[1] for p in pins) / len(pins)
            fy = sum(layout.pin_tip(*p)[1] for n in shared for p in mine[n]) / len([p for n in shared for p in mine[n]])
            gb, fb = boxes[g], inks[k]
            dx = (gb[2] + FIGURE_GAP - fb[0]) if side > 0 else (gb[0] - FIGURE_GAP - fb[2])
            dy = gy - fy
            dx, dy = snap(dx), snap(dy)
            nb = (fb[0] + dx, fb[1] + dy, fb[2] + dx, fb[3] + dy)
            m = FIGURE_GAP - G                    # the grid snap above may take up to half a grid off
            clear = all(j == k or nb[2] + m <= b[0] or b[2] + m <= nb[0]
                        or nb[3] + m <= b[1] or b[3] + m <= nb[1] for j, b in enumerate(boxes))
            if clear:
                fx = sum(layout.pin_tip(*p)[0] for n in shared for p in mine[n]) / len([p for n in shared for p in mine[n]])
                gx = sum(layout.pin_tip(*p)[0] for p in pins) / len(pins)
                best = (dx, dy, nb, abs(fx - gx) + abs(fy - gy), abs(fx + dx - gx) + abs(fy + dy - gy))
                break
        if best is None:
            continue
        dx, dy, nb, was, now = best
        # only where it brings the pins it meets nearer theirs, by more than a few grids
        if now >= was - 4 * G:
            continue
        moves[k] = (dx, dy)
        boxes[k] = nb
    if not moves:
        return None
    return figs, moves


def _kind_of(net) -> str:
    from .templates import kind
    try:
        return kind(net)
    except Exception:
        return ""


def block_extent(layout: Layout, refs: list[str], pad: float = 4 * G) -> tuple[float, float, float, float]:
    """Sheet mm around a block's parts and their flags, for a tile."""
    xs, ys = [], []
    marks = []      # the other parts' text: counted only where it runs past the window
    for ref in refs:
        if ref not in layout.placements:
            continue
        part = layout.circuit.parts[ref]
        for q in part.comp.symbol.pins:
            x, y = layout.pin_tip(ref, q.number)
            xs.append(x); ys.append(y)
        pl = layout.placements[ref]
        xs.append(pl.x); ys.append(pl.y)
        # and its markings, once a part prints its part number: one beside
        # a connector ran off the tile's edge and the drafter failed a clean
        # part. Only there, so a tile drawn before keeps its hash;
        # a printed rating is a third line under the value and counts too
        if not (part.show_pn or getattr(part, "line2", getattr(part, "rating", ""))):
            # a long value with neither (a NO PART position's "NO PART RF
            # choke 10 MHz to 6 GHz, 100 mA") ran off the tile's edge and
            # the drafter failed it: its text widens the window, only past it
            if getattr(part, "text", ""):
                from .place import part_item
                from .scene import item_bbox
                marks.append(item_bbox(part_item(layout, ref)))
            continue
        from .place import part_item
        from .scene import item_bbox, text_w
        bx0, by0, bx1, by1 = item_bbox(part_item(layout, ref))
        xs += [bx0, bx1]; ys += [by0, by1]
        for key, s_ in (("Reference", ref), ("Value", part.text), ("Voltage", getattr(part, "line2", getattr(part, "rating", "")))):
            t = (getattr(pl, "texts", None) or {}).get(key)
            if t and s_:                                # where a pull remembered it, either way along
                w = text_w(s_)
                # a level centred text on an unturned part that prints its part number reads
                # half its width each way, as the build before the pull measured it: a chip's
                # part number read back by hang-to-rail's pull widened its tile and changed its
                # hash. Only there, so a pulled tile of passives keeps its hash
                level = part.show_pn and abs(pl.angle) < 1e-9 and not pl.hflip and not int(t[2] or 0) % 180 and not t[3]
                h = w / 2 if level else w
                xs += [pl.x + t[0] - h, pl.x + t[0] + h]; ys.append(pl.y + t[1])
    ports = {p.id: p for p in layout.ports}
    flags = [ports[pid] for pin, pid in layout.port_for.items() if pin[0] in refs and pid in ports]
    for po in flags:
        xs.append(po.x); ys.append(po.y)
    # and the wires on its pins: a run over the top of the chip (the
    # buck's feedback to its node) left the tile at the top edge
    spots = set()
    for w in getattr(layout, "wires", None) or []:
        ends = (getattr(w, "end1", None), getattr(w, "end2", None))
        if any(e and e[0] == "pin" and e[1] in refs for e in ends):
            for x, y in w.points:
                xs.append(x); ys.append(y)
                spots.add((round(x, 3), round(y, 3)))
    if not xs:
        return (0, 0, 0, 0)
    box = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
    # two grids past the estimate: MARK_W runs a few percent short of the
    # drawn font, and the 40 characters of gva63-typical's L1 still lost "mA"
    for bx0, by0, bx1, by1 in marks:
        box = (min(box[0], bx0 - 2 * G), min(box[1], by0 - 2 * G), max(box[2], bx1 + 2 * G), max(box[3], by1 + 2 * G))
    # and every label whole: the block's flags, and a label standing on
    # one of its wires. Counted by the anchor alone, CH32's USB and SWD
    # labels off pins 24-27 ran 30 mm past the window and read
    # "CH32X035" in both tiles (thermo). Only past the window, so
    # a tile whose labels already fit keeps its hash
    taken = {po.id for po in flags}
    flags += [po for po in layout.ports if po.id not in taken and (round(po.x, 3), round(po.y, 3)) in spots]
    if not flags:
        return box
    from .scene import item_bbox, port_item
    lx0, ly0, lx1, ly1 = box
    for po in flags:
        bx0, by0, bx1, by1 = item_bbox(port_item(po))
        lx0, ly0 = min(lx0, bx0 - G), min(ly0, by0 - G)
        lx1, ly1 = max(lx1, bx1 + G), max(ly1, by1 + G)
    return (lx0, ly0, lx1, ly1)


def title_spots(layout: Layout) -> list[tuple[str, float, float]]:
    """(name, x, y) in sheet mm, y up: each block's name, left-aligned with
    its ink and standing a grid over its tile's window, so no tile and no
    look shows it and the drafter judges the drawing it judged before.
    Written by the sheet writer from the blocks the layout names, never
    stored: a pull, an edit or a rebuild draws it again where its block now
    stands. SCH_BLOCK_TITLES=0 writes none."""
    if os.environ.get("SCH_BLOCK_TITLES", "1") == "0":
        return []
    out = []
    for name, refs in (getattr(layout, "blocks", None) or {}).items():
        refs = [r for r in refs if r in layout.placements]
        if not refs or not titled(refs, name):
            continue
        x0, _y0, _x1, y1 = block_extent(layout, refs)
        out.append((name, snap(x0 + 4 * G), snap(y1 + G)))
    # a row's names level: a window a grid short of its row's top (a flag drawn
    # again on the whole sheet) left one name a grid under the others
    for i, (n, x, y) in enumerate(out):
        near = [q[2] for q in out if abs(q[2] - y) <= 2 * G + 1e-6]
        out[i] = (n, x, max(near))
    return out


def page_fill(recs: list[dict], paper) -> float:
    """How much of the paper's usable area the blocks take at their tightest
    gutters, as the larger of the two proportions (1.0: one way full)."""
    items = [_item(r) for r in recs]
    uw, uh = _usable(paper)
    if uw <= 0 or uh <= 0:
        return 99.0
    return min(max(W / uw, H / uh) for _rows, W, H, _rg in _layouts(items))
