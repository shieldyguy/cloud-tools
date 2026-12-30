# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Write a Layout as a KiCad schematic, one .kicad_sch with every symbol
embedded in its lib_symbols.

The form is copied from sheets KiCad 9 and 10 write (the demos shipped
with KiCad 10.0.6, symbols from its Device and power libraries), never
composed from the format document. Orientation is geometry: every
rotation or flip a part is used in is its own library symbol and the
placed part sits at angle 0, so what KiCad shows is what sch drew. Net flags are local labels at the wire end; supply ports are
power symbols with the net's name, one library symbol per net.

Units: KiCad symbols are mm, Y up; a sheet is mm, Y down. The layout
is mm, Y up, so a sheet point is (ox + x, oy - y) with the offset
chosen once per write so the drawing sits inside the page on the
2.54 mm grid. Symbol units are 10 mil, Y down: (u*S, -v*S).
"""
from __future__ import annotations

import math
import os
import random
import re
import uuid as _uuid
from pathlib import Path

from lcsc2kicad.writers.kicad import LIB, symbol_library, symbol_name, symbol_node

from .pinspace import JUNCTION_DOT
from . import parts_repo
from .geom import arc_centre, junctions
from .model import GRID, RATING_FIELDS, Layout, S, _ORIENT
from .ports import flag_body, name_offset_mm
from .scene import marking_positions, rating_placed
from .sexpr import Str, dump
from .variants import transform, variant_key

VERSION = 20250114                          # the form KiCad 9 and 10 write
MARGIN = 10 * GRID                          # 25.4 mm of page kept clear around the drawing
PAPERS = (("A4", 297.0, 210.0), ("A3", 420.0, 297.0), ("A2", 594.0, 420.0), ("A1", 841.0, 594.0), ("A0", 1189.0, 841.0))
FONT = ["effects", ["font", ["size", 1.27, 1.27]]]
_ELEC = {"input": "input", "output": "output", "bidirectional": "bidirectional", "passive": "passive",
         "power": "power_in", "unspecified": "passive"}
# the pin's angle is the direction from its tip into the body; the part
# record's orientation is body -> tip, so each is the other turned round
_PIN_ANGLE = {"right": 180, "left": 0, "up": 270, "down": 90}


def _font(hide: bool = False) -> list:
    e = ["effects", ["font", ["size", 1.27, 1.27]]]
    if hide:
        e.append(["hide", "yes"])
    return e


def _stroke(w: float = 0.254) -> list:
    return ["stroke", ["width", w], ["type", "default"]]


def _fill() -> list:
    return ["fill", ["type", "none"]]


class _Ids:
    """Stable uuids: a rebuild of the same sheet writes the same file."""

    def __init__(self, seed: str):
        self.rng = random.Random(seed)

    def __call__(self) -> Str:
        return Str(str(_uuid.UUID(int=self.rng.getrandbits(128), version=4)))


def sheet_frame(layout: Layout) -> tuple[float, float, tuple]:
    """(ox, oy, paper): sheet x = ox + x, sheet y = oy - y, both offsets
    whole grids so pins stay on KiCad's 1.27 mm grid; the paper is the
    smallest ISO size the drawing and its margin fit on, landscape. Once
    written the frame is kept in layout.json (`kicad_frame`) and reused,
    as edit.sheet_offset is, so a rebuild never moves the page
    under a sheet edited by hand; it is fitted again when the drawing
    leaves it or fits a smaller ISO page."""
    kept = getattr(layout, "kicad_frame", None)
    xs, ys = [], []
    for pl in layout.placements.values():
        comp = layout.circuit.parts[pl.ref].comp
        # each axis its own reach: one reach for both, a 64-pin chip's width
        # stood as tall over it and the page kept 40 mm of nothing over the top
        rx = max((abs(q.x) for q in comp.symbol.pins), default=20) * S + 4 * GRID
        ry = max((abs(q.y) for q in comp.symbol.pins), default=20) * S + 4 * GRID
        if round(math.degrees(getattr(pl, "angle", 0.0))) % 180 == 90:
            rx, ry = ry, rx
        xs += [pl.x - rx, pl.x + rx]; ys += [pl.y - ry, pl.y + ry]
    for po in layout.ports:
        xs += [po.x - 4 * GRID, po.x + 4 * GRID]; ys += [po.y - 3 * GRID, po.y + 3 * GRID]
    for w in layout.wires:
        for x, y in w.points:
            xs.append(x); ys.append(y)
    # the blocks' names stand over their windows; the page holds them too
    from .blocks import title_spots, TITLE_SIZE
    for tname, tx, ty in title_spots(layout):
        xs += [tx, tx + len(tname) * TITLE_SIZE]; ys += [ty, ty + 2 * TITLE_SIZE]
    if kept:
        kx, ky, kp = float(kept[0]), float(kept[1]), tuple(kept[2])
        # the kept page stands while the drawing is on it; a sheet whose
        # parts around on inside the page never has its frame shifted
        fits = not xs or (min(xs) + kx >= 0 and max(xs) + kx <= kp[1] and ky - max(ys) >= 0 and ky - min(ys) <= kp[2])
        # ...unless a smaller page holds it now: a page only ever grew, and the
        # INA226 breakout, its blocks packed back up by hand, stayed on A0
        smaller = False
        if fits and xs and kp[0] in [p[0] for p in PAPERS]:
            nw = (math.ceil(max(xs) / GRID) - math.floor(min(xs) / GRID)) * GRID + 2 * MARGIN
            nh = (math.ceil(max(ys) / GRID) - math.floor(min(ys) / GRID)) * GRID + 2 * MARGIN
            first = next((p for p in PAPERS if p[1] >= nw and p[2] >= nh), None)
            smaller = first is not None and PAPERS.index(first) < [p[0] for p in PAPERS].index(kp[0])
        if fits and not smaller:
            return kx, ky, kp
    if not xs:
        return MARGIN, MARGIN, PAPERS[0]
    ox = MARGIN - math.floor(min(xs) / GRID) * GRID
    oy = MARGIN + math.ceil(max(ys) / GRID) * GRID
    need_w, need_h = max(xs) + ox + MARGIN, oy - min(ys) + MARGIN
    paper = next((p for p in PAPERS if p[1] >= need_w and p[2] >= need_h), None)
    if paper is None:
        paper = ("User", math.ceil(need_w / GRID) * GRID, math.ceil(need_h / GRID) * GRID)
    if kept:
        # the drawing left the kept page (a repack moved every block): drawn
        # on the old frame, KiCad's PDF of the test board came out blank;
        # or it fits a smaller page now
        why = "fits a smaller page than its kept" if fits else "left its kept"
        getattr(layout, "warnings", []).append(
            f"kicad:   the drawing {why} {kept[2][0]} page; the page is fitted again as {paper[0]}")
    return ox, oy, paper


GROUP_FACE = "monospace"     # fontconfig's generic fixed-width family, in KiCad on every platform


def flag_groups(layout: Layout, global_nets: set, shown: dict) -> set:
    """The ports written in one width (the author, 3 December 2026: "connector:
    match the widths to the longest of a group"). A group is the flags of
    one part's side on adjacent rows (one grid apart, in a run), the same
    kind of flag facing the same way; a group of two or more whose names
    are all one length is written in a fixed-width face, so its boxes come
    out identical. KiCad sizes a global label's box from its text and gives
    it no width of its own, and a name padded is another net: in KiCad's
    own font U1RX's box is 7.47 mm and U1TX's 7.16; in a fixed-width face
    both are 6.49. Names of different lengths stay as wide as their letters.
    Returns the port ids. SCH_FLAG_GROUP_FACE=0 writes none."""
    if os.environ.get("SCH_FLAG_GROUP_FACE", "1") == "0":
        return set()
    port_for = getattr(layout, "port_for", None) or {}
    owner = {pid: tuple(pn) for pn, pid in port_for.items()}
    from .templates import flag_shape
    runs: dict = {}
    for po in layout.ports:
        if po.kind in ("vcc", "gnd") or not (po.kind == "net" or po.net in global_nets):
            continue
        pin = owner.get(po.id)
        if pin is None or pin[0] not in layout.placements:
            continue
        net_ports = {q.id for q in layout.ports if q.net == po.net and q.kind == po.kind}
        flagged = [pn for pid, pn in owner.items() if pid in net_ports]
        shape = flag_shape(layout.circuit, po.net, pin, flagged)
        body = flag_body(po.angle)
        tx, ty = layout.pin_tip(*pin)
        across, along = (ty, tx) if body[1] == 0 else (tx, ty)      # a side's run steps across the flags
        runs.setdefault((pin[0], body, shape, round(along, 3)), []).append((across, po))
    out = set()
    for flags in runs.values():
        flags.sort(key=lambda t: t[0])
        group = [flags[0]]
        for prev, cur in zip(flags, flags[1:]):
            if abs(abs(cur[0] - prev[0]) - GRID) < 1e-3:
                group.append(cur)
                continue
            out |= _one_width(group, shown)
            group = [cur]
        out |= _one_width(group, shown)
    return out


def _one_width(group, shown) -> set:
    names = [shown.get(po.net, po.net) for _a, po in group]
    if len(group) < 2 or len({len(n) for n in names}) != 1:
        return set()
    return {po.id for _a, po in group}


def _sym_name(comp) -> str:
    """The lib_symbols entry this placement uses. Two parts of one part
    number can be drawn differently on a hand sheet -- legacy sheet's J1 and J2
    are both B4B-XH-A and the file mirrors J1 -- and a replay gives each
    the symbol its own file has. Naming both from the part number alone
    wrote one entry and drew the other part with it, 18.542 mm off its
    own wires, so a symbol that is not the filed one is named for
    its shape as well.
    """
    return symbol_name(comp) + _shape_key(comp)


def _shape_key(comp) -> str:
    """"" for the part as filed; a short digest of the pins for a symbol
    that differs, so two shapes never share one entry."""
    return _shape_key_of([comp])


def _shape_key_of(comps: list) -> str:
    """The digest over every unit of a split part together. Keyed per
    unit, U1A and U1B hashed their own pins and got two entries, and
    KiCad read one reference drawn from two symbols as two parts: the
    expo-rail block placed on the legacy sheet made two footprints for its
    pair. One entry per part, whatever its units."""
    import hashlib
    own = [c for c in comps if getattr(c, "symbol", None) is not None and getattr(c, "own_shape", False)]
    if not own:
        return ""
    pins = "|".join(";".join(f"{q.number},{q.x:.3f},{q.y:.3f},{q.orientation}" for q in c.symbol.pins) for c in comps
                    if getattr(c, "symbol", None) is not None)
    return "_s" + hashlib.sha1(pins.encode()).hexdigest()[:6]


def _multi_unit_node(comps: list, name: str, kind: str, value: str, lib: str) -> list:
    """One lib_symbols entry for a split part: NAME_1_1, NAME_2_1, one
    body per unit. symbol_node writes a whole part as geometry in
    NAME_0_1 (which KiCad reads as common to every unit) and pins in
    NAME_1_1; a unit's geometry belongs to that unit alone, so the two
    children are folded into one numbered body per unit."""
    first = symbol_node(comps[0], name, kind, value, lib=lib)
    head = [e for e in first if not (isinstance(e, list) and e and e[0] == "symbol")]
    out = list(head)
    for i, comp in enumerate(comps, 1):
        n = symbol_node(comp, name, kind, value, lib=lib)
        kids = [e for e in n if isinstance(e, list) and e and e[0] == "symbol"]
        shapes: list = []
        for k in kids:
            shapes += k[2:]
        out.append(["symbol", Str(f"{name}_{i}_1")] + shapes)
    return out


def _property(key: str, value: str, x: float, y: float, hide: bool = False, just=None, rot: int = 0) -> list:
    e = _font(hide)
    if not hide and key not in ("Reference", "Value"):
        # a shown field of our own (a rating, a part number) wears the value's teal: KiCad's
        # theme draws every other field purple, and purple is no house colour (the author, 12/13)
        font = next(n for n in e if isinstance(n, list) and n and n[0] == "font")
        font.append(["color", 0, 132, 132, 1])
    if just:
        e.append(["justify", *(just if isinstance(just, list) else [just])])
    return ["property", Str(key), Str(value), ["at", x, y, rot], e]


def _power_symbol(name: str, kind: str, net: str, angle: float, lib: str = "sch", reference: str = "") -> list:
    """A power symbol for one net, turned the way the port stands: the
    form of power.kicad_sym's +5V and GND (`(power global)`, a hidden
    #PWR reference, the net as the value, one power_in pin of length 0
    at the origin), drawn as sch's own bar or ground."""
    from .ports import port_symbol
    comp = transform(port_symbol(kind, net, reference=reference), angle, False)
    sym = comp.symbol
    node = ["symbol", Str(f"{lib}:{name}"), ["power", "global"], ["pin_numbers", ["hide", "yes"]],
            ["pin_names", ["offset", 0], ["hide", "yes"]], ["exclude_from_sim", "no"], ["in_bom", "yes"], ["on_board", "yes"],
            _property("Reference", "#PWR", 0, 0, hide=True), _property("Value", net, 0, 0),
            _property("Footprint", "", 0, 0, hide=True), _property("Datasheet", "", 0, 0, hide=True),
            _property("Description", f"Power symbol creates a global label with name \"{net}\"", 0, 0, hide=True)]
    g = ["symbol", Str(f"{name}_0_1")]
    p = sym.pins[0]
    dx, dy = _ORIENT[p.orientation]
    tip, body = (p.x * S, -p.y * S), ((p.x - p.length * dx) * S, -(p.y - p.length * dy) * S)
    g.append(["polyline", ["pts", ["xy", tip[0], tip[1]], ["xy", body[0], body[1]]], ["stroke", ["width", 0], ["type", "default"]], _fill()])
    for ln in sym.lines:
        g.append(["polyline", ["pts", ["xy", ln.x1 * S, -ln.y1 * S], ["xy", ln.x2 * S, -ln.y2 * S]],
                  ["stroke", ["width", 0], ["type", "default"]], _fill()])
    node.append(g)
    node.append(["symbol", Str(f"{name}_1_1"),
                 ["pin", "power_in", "line", ["at", 0, 0, _PIN_ANGLE[p.orientation]], ["length", 0],
                  ["name", Str(""), _font()], ["number", Str("1"), _font()]]])
    return node


def _wire_dirs_at(layout: Layout, x: float, y: float) -> set[tuple[int, int]]:
    """Unit directions in which a wire leaves the point (x, y): one for a
    free end, two for a point inside a straight run, more at a junction."""
    out: set[tuple[int, int]] = set()
    for w in layout.wires:
        pts = list(w.points)
        for i, end in ((0, w.end1), (-1, w.end2)):
            if end and end[0] == "pin" and end[1] in layout.placements:
                pts[i] = layout.pin_tip(end[1], end[2])
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            for (px, py), (qx, qy) in (((x1, y1), (x2, y2)), ((x2, y2), (x1, y1))):
                if abs(px - x) < 1e-3 and abs(py - y) < 1e-3 and (abs(qx - px) > 1e-6 or abs(qy - py) > 1e-6):
                    out.add((int(round((qx - px) / max(abs(qx - px), 1e-9))) if abs(qx - px) > 1e-6 else 0,
                             int(round((qy - py) / max(abs(qy - py), 1e-9))) if abs(qy - py) > 1e-6 else 0))
            horizontal = abs(y1 - y2) < 1e-6 and abs(y - y1) < 1e-3 and min(x1, x2) + 1e-3 < x < max(x1, x2) - 1e-3
            vertical = abs(x1 - x2) < 1e-6 and abs(x - x1) < 1e-3 and min(y1, y2) + 1e-3 < y < max(y1, y2) - 1e-3
            if horizontal:
                out |= {(1, 0), (-1, 0)}
            if vertical:
                out |= {(0, 1), (0, -1)}
    return out


def _port_anchor(layout: Layout, po, stubs: list) -> tuple[float, float, tuple[int, int]]:
    """Where a port (a global label) stands and which way its body points:
    at a free wire end, away from the wire. On a junction or mid-wire the
    free side gets a two-grid stub and the port stands at its end."""
    from .model import GRID
    taken = _wire_dirs_at(layout, po.x, po.y)
    if len(taken) == 1:
        from .ports import axis
        d = axis(*next(iter(taken)))
        return po.x, po.y, (-d[0], -d[1])
    if not taken:
        return po.x, po.y, flag_body(po.angle)
    order = [d for d in ((-1, 0), (1, 0), (0, 1), (0, -1)) if d not in taken]
    # continue a line before turning off it: the direction whose opposite is a wire
    order.sort(key=lambda d: ((-d[0], -d[1]) not in taken, d[1] != 0))
    if not order:
        return po.x, po.y, flag_body(po.angle)
    # the flag's spot is held like a part's: a stub and box that land on
    # another net's wire or flag join the two nets. Two flags mid-wire on
    # adjacent rows both stood up, the lower one's stub through the upper
    # one's spot: TC_N and TC_P on thermo's C4 bridge, shorted
    d = next((d for d in order if _stub_clear(layout, po, d, stubs)), order[0])
    q = (round(po.x + d[0] * 2 * GRID, 4), round(po.y + d[1] * 2 * GRID, 4))
    stubs.append(((po.x, po.y), q))
    return q[0], q[1], d


def pin_text_suffix(said: dict) -> str:
    """The entry-name suffix for a part's pin text switch: _pins-n1 numbers
    shown, n0 hidden, p1/p0 the same for names. A pull reads it back
    (pin_text_of)."""
    return "_pins-" + "".join(f"{k}{int(bool(said[w]))}" for w, k in (("numbers", "n"), ("names", "p")) if w in said)


_PIN_TEXT = re.compile(r"_pins-(n[01])?(p[01])?$")


def pin_text_of(lib_name: str) -> dict:
    """The switch a sheet's entry name carries, {} when none."""
    m = _PIN_TEXT.search(lib_name)
    if not m or not (m.group(1) or m.group(2)):
        return {}
    out = {}
    for g in (m.group(1), m.group(2)):
        if g:
            out["numbers" if g[0] == "n" else "names"] = g[1] == "1"
    return out


def _pin_text_variant(node: list, name: str, vname: str, said: dict) -> list:
    """A copy of a lib_symbols entry renamed vname, its pin_numbers and
    pin_names hidden or shown as said; the unit bodies renamed with it."""
    import copy
    v = copy.deepcopy(node)
    lib = str(v[1]).rsplit(":", 1)[0] if ":" in str(v[1]) else ""
    v[1] = Str(f"{lib}:{vname}" if lib else vname)
    for c in v:
        if isinstance(c, list) and c and c[0] == "symbol" and str(c[1]).startswith(name + "_"):
            c[1] = Str(vname + str(c[1])[len(name):])
    for key, word in (("pin_numbers", "numbers"), ("pin_names", "names")):
        if word not in said:
            continue
        at = next((i for i, c in enumerate(v) if isinstance(c, list) and c and c[0] == key), None)
        if at is None:
            if not said[word]:
                v.insert(2, [key, ["hide", "yes"]])
            continue
        v[at] = [c for c in v[at] if not (isinstance(c, list) and c and c[0] == "hide")]
        if not said[word]:
            v[at].append(["hide", "yes"])
        elif len(v[at]) == 1:
            del v[at]                       # an empty (pin_numbers): KiCad's default, shown
    return v


NC_STUB_BELOW = 3.81    # mm: a pin shorter than this carries its number where the X would stand


def _nc_stub_clear(tip, end, points, runs) -> bool:
    """Whether a no-connect stub from `tip` to `end` touches nothing but its
    own pin: no wire point or other pin tip on it, no wire through its end.
    KiCad joins whatever ends on the stub, and the router never saw it.

    The stubs already drawn are in `points` and `runs` too: two pins facing
    each other two grids apart each put a stub a grid out, the two ends met
    in the middle, and KiCad read one net across them -- a dual
    potentiometer's two wipers' outer pins, which the netlist guard then
    refused as N$0. The second of such a pair keeps its X on the tip.
    """
    from .touching import _on_segment
    far = lambda pt: abs(pt[0] - tip[0]) > 1e-3 or abs(pt[1] - tip[1]) > 1e-3
    return (not any(far(pt) and _on_segment(tip, end, pt) for pt in points)
            and not any(_on_segment(a, b, end) for a, b in runs))


def _numbers_shown(node) -> bool:
    """Does this lib_symbols entry draw its pin numbers?"""
    if not node:
        return False
    for c in node:
        if isinstance(c, list) and c and c[0] == "pin_numbers":
            return not any(isinstance(h, list) and h and h[0] == "hide" and str(h[1]) == "yes" for h in c[1:])
    return True


NAME_LABEL = "sch: net name"     # the hidden label's marker; readers skip a label carrying it
NAME_SIZE = 0.01                 # mm: KiCad 10 draws a label's text whatever its `hide`, so it is drawn too small to see
                                 # (a 0.3 mm speck all the same: the tiles strip it, kicad_cli.drop_name_specks)


def _name_labels(layout: Layout, ids, SX, SY) -> list:
    """A hidden global label on each signal net the sheet draws as plain
    wire, at a wire's pin end, so KiCad names the net as the circuit does.
    Unlabelled, KiCad called thermo's NTC1_NTC_NODE Net-(C5-Pad1) and the
    board's parity check read 26 name conflicts. Hidden, the
    drawing looks as it did (net names are kept, not shown); a
    reader skips it by its Note, so a pull does not take it for a flag."""
    named = {po.net for po in layout.ports}
    out = []
    for net in layout.circuit.nets:
        if net.power or net.name in named:
            continue
        at = None
        for w in layout.wires:
            if w.net != net.name:
                continue
            for end in (w.end1, w.end2):
                if end and end[0] == "pin" and end[1] in layout.placements:
                    at = layout.pin_tip(end[1], end[2])
                    break
            if at:
                break
        if at is None:
            continue
        # global: a local label names the net /NAME, and the board's NAME read
        # as a conflict on every pad
        out.append(["global_label", Str(net.name), ["shape", "passive"], ["at", SX(at[0]), SY(at[1]), 0],
                    ["property", Str("Note"), Str(NAME_LABEL), ["at", SX(at[0]), SY(at[1]), 0],
                     ["effects", ["font", ["size", 1.27, 1.27]], ["hide", "yes"]]],
                    ["effects", ["font", ["size", NAME_SIZE, NAME_SIZE]], ["justify", "left", "bottom"], ["hide", "yes"]],
                    ["uuid", ids()]])
    return out


def _stub_clear(layout: Layout, po, d: tuple[int, int], stubs: list) -> bool:
    """Does a two-grid stub from the port out along d, and the flag's box at
    its end, keep off every other net's wires and flags?"""
    from .model import GRID
    from .route import port_rect_at
    from .scene import _seg_hits_box
    q = (po.x + d[0] * 2 * GRID, po.y + d[1] * 2 * GRID)
    stub = (po.x, po.y, q[0], q[1])
    box = port_rect_at(po.net, "net", q, d, pad=0.0)

    def touches(a, b) -> bool:
        """Two Manhattan segments share a point."""
        ax0, ax1 = sorted((a[0], a[2]))
        ay0, ay1 = sorted((a[1], a[3]))
        bx0, bx1 = sorted((b[0], b[2]))
        by0, by1 = sorted((b[1], b[3]))
        e = 1e-3
        return ax0 <= bx1 + e and bx0 <= ax1 + e and ay0 <= by1 + e and by0 <= ay1 + e

    for w in layout.wires:
        if w.net == po.net:
            continue
        pts = list(w.points)
        for i, end in ((0, w.end1), (-1, w.end2)):
            if end and end[0] == "pin" and end[1] in layout.placements:
                pts[i] = layout.pin_tip(end[1], end[2])
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            seg = (x1, y1, x2, y2)
            if touches(stub, seg) or _seg_hits_box(seg, box, pad=0.0):
                return False
    by_xy = {(round(o.x, 3), round(o.y, 3)): o for o in layout.ports}
    for a, b in stubs:
        other = by_xy.get((round(a[0], 3), round(a[1], 3)))
        if other is None or other.net == po.net:
            continue
        dd = (int(round((b[0] - a[0]) / (2 * GRID))), int(round((b[1] - a[1]) / (2 * GRID))))
        obox = port_rect_at(other.net, "net", b, dd, pad=0.0)
        if touches(stub, (a[0], a[1], b[0], b[1])) or _seg_hits_box((a[0], a[1], b[0], b[1]), box, pad=0.0) \
                or _seg_hits_box(stub, obox, pad=0.0) or _boxes_meet(box, obox):
            return False
    for o in layout.ports:
        if o is po or o.net == po.net:
            continue
        if _seg_hits_box(stub, (o.x, o.y, o.x, o.y), pad=0.1) or _seg_hits_box((o.x, o.y, o.x, o.y + 1e-4), box, pad=0.0):
            return False                     # the stub or box over another flag's anchor
    return True


def _boxes_meet(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _marks(layout, part, pl, side: int):
    """Where the markings go when the writer places them itself: reference
    and value, and the rating under them when the part shows one."""
    if part.line2:
        return rating_placed(layout, part, pl, side)
    return marking_positions(part.comp, pl.angle, pl.hflip, side) + ((0.0, 0.0, "Center"),)


def _rating_spot(vtxt, rtxt, deg: int = 0):
    """A remembered value spot's next line, away from its remembered
    reference: where the rating goes when a pull kept the value's place
    and not the rating's own. The value reads at its own angle plus the
    symbol's; across a value that reads upward the line steps in x.
    Spots are [dx, dy, rot, justify], Y up, from the instance origin."""
    return _stack_rating(vtxt, rtxt, deg)[2]


BODY_CLEAR = 2.54     # mm from the origin a marking line keeps: a two-pin body's half-width and a little


def _stack_rating(vtxt, rtxt, deg: int = 0):
    """(reference, value, rating) spots for a remembered value whose rating
    has no spot of its own: the rating is the value's next line, away from
    the reference. When that line steps in toward the body -- the reference
    outermost, the value under it -- the reference and the value move out a
    line each and the rating takes the value's place: svf's C3 and C4,
    lying, printed "100V" across their plates."""
    from .scene import MARK_H
    ax = 1 if round(((vtxt[2] or 0) + deg) / 90) % 2 == 0 else 0
    step = MARK_H * 1.3
    away = (vtxt[ax] - rtxt[ax]) if rtxt else -1.0
    spot = list(vtxt)
    spot[ax] = vtxt[ax] + math.copysign(step, away or -1.0)
    inward = abs(spot[ax]) < abs(vtxt[ax]) and abs(spot[ax]) < BODY_CLEAR
    if not (rtxt and inward and vtxt[ax] and (rtxt[ax] > 0) == (vtxt[ax] > 0)):
        return rtxt, vtxt, spot
    out = math.copysign(step, vtxt[ax])
    r, v = list(rtxt), list(vtxt)
    r[ax], v[ax] = rtxt[ax] + out, vtxt[ax] + out
    return r, v, list(vtxt)


def _clear_side(layout, part, pl, ref_s: str, val_s: str, choices=None) -> int:
    """Which side a part's markings go when the writer is placing them
    itself: the placement's own side, unless a wire runs through a label
    there and not on the other. Only a two-pin part has a second side to
    offer; for anything else `marking_positions` ignores the argument and
    this returns what it was given."""
    from .scene import MARK_H, _seg_hits_box, item_rects, text_span
    from .place import part_item
    segs = [(a[0], a[1], b[0], b[1]) for w in layout.wires for a, b in zip(w.points, w.points[1:])]
    # other parts' bodies and labels count as a wire does: flipped over,
    # powerin-12-24v's C10 printed its value on C2's
    rects = [q for r in layout.placements if r != part.ref for q in item_rects(part_item(layout, r), pad=0.0)]

    # every line where it stands on that side before any dodge: the writer's third line steps
    # over the reference when a wire crosses it under the value (rating_placed), so a side was
    # read clear that drew 'need' over 'R2' over the body over 'NO PART', and the rules read
    # the need on the wire (sn65hvd1781-protected-node's R2); a side whose lines all stand
    # where they belong is taken first, as `sch rules` reads them, with its margin
    natural = os.environ.get("SCH_LABEL_BLOCK", "1") != "0" and bool(part.line2)
    margin = 0.15 if natural else 0.0

    def placed(side: int, plain: bool):
        if plain:
            from .scene import rating_positions
            need = bool(getattr(part, "note", "")) and not getattr(part, "rating", "")
            return rating_positions(part.comp, pl.angle, pl.hflip, side,
                                    lift=bool(getattr(part, "pn_line", "")) or (need and part.kind == "ic"))
        return _marks(layout, part, pl, side)

    def hits(side: int, plain: bool = False) -> int:
        (rx, ry, rh), (vx, vy, vh), (gx, gy, gh) = placed(side, plain)
        n = 0
        for s, dx, dy, horz in ((ref_s, rx, ry, rh), (val_s, vx, vy, vh), (part.line2, gx, gy, gh)):
            if not s:
                continue
            # the anchor marking_positions hands back, the way scene.Text
            # boxes it: measuring a left-anchored label as if it were
            # centred put it half a name off and found no wire
            x0, x1 = text_span(s, pl.x + dx, horz)
            box = (x0, pl.y + dy - MARK_H / 2, x1, pl.y + dy + MARK_H / 2)
            # the gap between a label and its part is the label's too: a wire
            # through it cuts the label off without touching a letter (codec C7)
            if horz == "Center":
                box = (box[0], min(box[1], pl.y + 0.3 * GRID), box[2], max(box[3], pl.y - 0.3 * GRID))
            n += sum(1 for sg in segs if _seg_hits_box(sg, box, pad=margin if plain else 0.0))
            n += sum(1 for q in rects if q[0] < box[2] and box[0] < q[2] and q[1] < box[3] and box[1] < q[3])
        return n

    # a lying two-pin part has three: split (1), both over (2), both under (3)
    from .scene import _placed_side
    pins = part.comp.symbol.pins
    lying = len(pins) == 2 and {_placed_side(q.orientation, pl.angle, pl.hflip) for q in pins} == {"left", "right"}
    others = list(choices) if choices else [3, 2] if lying and pl.text_side == 1 else [-pl.text_side]
    if natural and hits(pl.text_side, True):
        clear = [s for s in others if hits(s, True) == 0]
        if clear:
            return clear[0]
    here = hits(pl.text_side)
    if here == 0:
        return pl.text_side
    best = min(others, key=hits)
    return best if hits(best) < here else pl.text_side


def settle_label_sides(layout) -> list[str]:
    """Put a lying two-pin part's labels on the side the writer draws them,
    in the placement itself, so layout.json and `sch rules` read the
    drawing. The writer moved them at write time only, after layout.json
    was saved: gali-s66's C2 drew its refdes under it while the rules read
    it over, on L1's two-line NO PART value, and failed `no-overlap` on a
    drawing where nothing touched. The words are the writer's."""
    from .scene import _placed_side
    said = []
    circuit = layout.circuit
    if not getattr(layout, "wires", None):
        return said
    for ref, pl in layout.placements.items():
        part = circuit.parts.get(ref)
        if part is None or part.unit or pl.text_side != 1 or getattr(pl, "texts", None):
            continue
        pins = part.comp.symbol.pins
        if len(pins) != 2 or {_placed_side(q.orientation, pl.angle, pl.hflip) for q in pins} != {"left", "right"}:
            continue
        side = _clear_side(layout, part, pl, part.base_ref or ref, part.text)
        if side != pl.text_side:
            pl.text_side = side
            said.append(f"draw:    {ref}: its labels {'over' if side == 2 else 'under'} it; "
                        "a wire ran between them and the part")
    if os.environ.get("SCH_CHIP_TEXT_CLEAR", "1") != "0":
        said += _settle_chip_text(layout)
    return said


def _settle_chip_text(layout) -> list[str]:
    """A boxed chip with pins on all four sides prints its reference and part
    number over the body beside the top pin (scene.marking_positions); where a
    wire runs through them there (every LM3880 block's FLAG3 up to its pull-up
    through 'LM3880MF-1AA/NOPB', every TPS3702 block's UV), they go to the
    other side of the top pin, else under the body beside the bottom pin: the
    first spot that no wire, part, rail symbol or flag, nor the chip's own pin
    text, crosses. Labels a drafter put (`texts`) stay."""
    from .scene import _placed_side, _seg_hits_box, item_rects, item_text_rects, port_item
    from .place import part_item
    said = []
    circuit = layout.circuit
    segs = [(a[0], a[1], b[0], b[1]) for w in layout.wires for a, b in zip(w.points, w.points[1:])]
    syms = [q for po in layout.ports for q in item_rects(port_item(po), pad=0.0)]
    if os.environ.get("SCH_CHIP_TEXT_PINNED", "1") != "0":
        # the rail symbols and flags the placer stood are pinned, not yet ports, when the
        # sheet is saved: unseen, lt3465a-two-led's 'LT3465AES6#TRPBF' stayed on VOUT's symbol
        syms += [q for _pin, po in getattr(layout, "pinned", []) or []
                 if getattr(po, "drawn", False) and po.x is not None and po.y is not None
                 for q in item_rects(port_item(po), pad=0.0)]
    hit = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
    for ref, pl in layout.placements.items():
        part = circuit.parts.get(ref)
        if part is None or part.kind != "ic" or pl.text_side not in (1, -1) or getattr(pl, "texts", None):
            continue
        pins = part.comp.symbol.pins
        if {_placed_side(q.orientation, pl.angle, pl.hflip) for q in pins} != {"left", "right", "up", "down"}:
            continue
        others = [q for r in layout.placements if r != ref for q in item_rects(part_item(layout, r), pad=0.0)]
        marks = {part.base_ref or ref, part.text, getattr(part, "line2", "") or ""} - {""}
        def hits(side: int) -> int:
            was = pl.text_side
            pl.text_side = side
            try:
                it = part_item(layout, ref)
            finally:
                pl.text_side = was
            mine = [t for t in it.texts if t.s in marks]
            own = [t.bbox() for t in it.texts if t.s not in marks]
            boxes = [t.bbox() for t in mine]
            # against a symbol or flag, the text's box with its margin, as `sch rules`
            # symbol-clear reads it (scene.item_text_rects): bare, a part number's line
            # 0.08 mm off the SCL flag was clear here and on it there (ch455-seven-segment-4-keys)
            m = 0.2 if os.environ.get("SCH_CHIP_TEXT_PINNED", "1") != "0" else 0.0
            padded = [(b[0] - m, b[1] - m, b[2] + m, b[3] + m) for b in boxes]
            # a wire as `sch rules` wire-clear reads it too: through the margin, less a hair
            w = 0.15 if os.environ.get("SCH_LABEL_BLOCK", "1") != "0" else 0.0
            return (sum(1 for b in boxes for sg in segs if _seg_hits_box(sg, b, pad=w))
                    + sum(1 for b in boxes for q in others + own if hit(b, q))
                    + sum(1 for b in padded for q in syms if hit(b, q)))
        here = hits(pl.text_side)
        if here == 0:
            continue
        # under the body left of the bottom pin last (SCH_CHIP_TEXT_UNDER_LEFT=0 leaves it out)
        tries = (-pl.text_side, 3, -3) if os.environ.get("SCH_CHIP_TEXT_UNDER_LEFT", "1") != "0" else (-pl.text_side, 3)
        for side in tries:
            if hits(side) == 0:
                pl.text_side = side
                said.append(f"draw:    {ref}: its labels {'under the body' if side == 3 else 'under the body, left of the bottom pin' if side == -3 else 'left of the top pin' if side < 0 else 'right of the top pin'}; "
                            "a wire ran through them")
                break
    return said

def _markings_collide(ref_s: str, rtxt, val_s: str, vtxt) -> bool:
    """Do two remembered marking positions print on each other? Boxes the
    way scene.Text draws them: the anchor from the stored justification,
    width by character, transposed when the text is stood on end."""
    from .scene import MARK_H, text_span

    def box(s, spot):
        dx, dy, rot, just = (list(spot) + [0, ""])[:4]
        if isinstance(just, (list, tuple)):      # KiCad files it as a list of words
            just = next((w for w in just if w in ("left", "right")), "")
        if round((rot or 0) / 90) % 2:
            y0, y1 = text_span(s, dy, just)
            return (dx - MARK_H / 2, y0, dx + MARK_H / 2, y1)
        x0, x1 = text_span(s, dx, just)
        return (x0, dy - MARK_H / 2, x1, dy + MARK_H / 2)

    a, b = box(ref_s, rtxt), box(val_s, vtxt)
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _orientations(layout) -> dict:
    """Per part: the library symbol it shares, and the turn and mirror its
    instance carries.

    variants.py bakes every orientation into its own symbol, so one part
    number arrives as several drawings -- J1 and J2 are one jack with J1
    mirrored, R4 and R8 one resistor drawn across and down. KiCad keeps
    orientation on the placement, so the entry is shared and the instance
    says (at x y 90) or (mirror y). The writer's business
    only: the layout keeps the drawing as the person's file has it, and
    folding it there compounded on every rebuild -- RV3 reached 810
    degrees before this moved out.
    """
    import math

    from lcsc2kicad.writers.kicad import symbol_name

    def shape(sym):
        return tuple((q.number, round(q.x, 3), round(q.y, 3), q.orientation) for q in sym.pins)

    canon: dict = {}
    out = {}
    for ref in sorted(layout.placements):
        part = layout.circuit.parts.get(ref)
        pl = layout.placements[ref]
        if part is None or part.comp is None or part.comp.symbol is None:
            continue
        # the unit is part of the key: the units of one split part share a
        # symbol name but are different drawings, and folding unit B onto
        # unit A expressed the difference as a turn -- the op amp came out
        # rotated 90 degrees with its inputs facing down
        key, mine = (symbol_name(part.comp), part.unit or 0), shape(part.comp.symbol)
        hit = None
        for known, comp in canon.get(key, []):
            if known == mine:
                hit = (comp, 0.0, False)
                break
            for k in range(4):
                for m in (False, True):
                    if not k and not m:
                        continue
                    if shape(transform(comp, k * math.pi / 2, m).symbol) == mine:
                        hit = (comp, k * math.pi / 2, m)
                        break
                if hit:
                    break
            if hit:
                break
        if hit is None:
            canon.setdefault(key, []).append((mine, part.comp))
            out[ref] = (part.comp, pl.angle, pl.hflip, None)
            continue
        comp, turn, mirrored = hit
        angle = pl.angle - turn if pl.hflip else pl.angle + turn
        out[ref] = (comp, angle, mirrored != pl.hflip, (turn, mirrored) if (turn or mirrored) else None)
    return out


def fold_text(turn: float, mirrored: bool) -> str:
    """The Fold property: how this part's own symbol is drawn from the
    shared entry its instance names (`_orientations`), as `DEG M` -- the
    part is the entry turned DEG and, with M = 1, mirrored first. A reader
    of the sheet (pull.sheet_symbols, kicad_pull) needs it to get the
    part back: without it C80, the filed cap written as C67's adopted cap
    turned 180, read back as C67's cap and CPL's wire ran into CPH on the
    client test board."""
    return f"{int(round(math.degrees(turn))) % 360} {int(bool(mirrored))}"


def parse_fold(text: str) -> tuple[float, bool] | None:
    """(turn in radians, mirrored) from a Fold property; None for none."""
    bits = (text or "").split()
    if len(bits) != 2:
        return None
    try:
        return math.radians(float(bits[0])), bits[1] == "1"
    except ValueError:
        return None


def _pin_nets(layout: Layout) -> dict:
    """Every placed pin tip and the nets it belongs to. A set, because a
    hand sheet can rest two pins on one point, and empty for a pin on no
    net at all -- a pot's case pin is on nothing and KiCad still joins a
    wire that crosses it (legacy sheet's RV1 pin 4)."""
    of: dict = {}
    for ref, part in layout.circuit.parts.items():
        if ref not in layout.placements or part.comp is None:
            continue
        for q in part.comp.symbol.pins:
            try:
                of.setdefault(_key(layout.pin_tip(ref, q.number)), set())
            except Exception:
                pass
    for n in layout.circuit.nets:
        for ref, num in n.pins:
            if ref in layout.placements:
                try:
                    of.setdefault(_key(layout.pin_tip(ref, num)), set()).add(n.name)
                except Exception:
                    pass
    return of


def _key(pt) -> tuple:
    return (round(pt[0], 3), round(pt[1], 3))


def _dodge(pts: list, net: str, pin_nets: dict, foreign_wires: list = (), refused: list | None = None) -> list:
    """A wire routed around any pin it crosses but does not join.

    KiCad has no net list in the file and reads every touch as a
    connection. legacy sheet's VCC_556 rail ports stand 10.16 mm above each
    transistor's emitter, and emitter and collector share a column, so
    the straight drop to the emitter ran through the collector and
    shorted it. The segment steps aside and back, one grid at
    first, further when the side it steps to has a pin or a wire of
    another net on it: one grid over, powerin-protected-rail's SRC run
    lay along R6's gate pin and joined SRC to GATE.

    `foreign_wires` is [(net, points)] of the other wires. A segment no
    offset clears is left out and named in `refused`, with None in the
    points where it was: an open the checks name, never a short.
    """
    from .model import GRID

    def touches(path: list) -> bool:
        """The detour a, a2, b2, b meets another net anywhere but at a and
        b, which the wire already held before it stepped."""
        ends = (path[0], path[-1])
        new = lambda q: all(abs(q[0] - e[0]) > 1e-3 or abs(q[1] - e[1]) > 1e-3 for e in ends)
        for a, b in zip(path, path[1:]):
            for (px, py), pn in pin_nets.items():
                if net not in pn and new((px, py)) and _on_seg(a, b, (px, py)):
                    return True
            for onet, opts in foreign_wires:
                if onet == net or not opts:
                    continue
                if any(q is not None and new(q) and _on_seg(a, b, q) for q in opts):   # KiCad gets one wire per segment: every vertex joins
                    return True
                if any(new(e) and _on_seg(c, d, e) for c, d in zip(opts, opts[1:]) for e in (a, b)):
                    return True
        return False

    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        vert = abs(a[0] - b[0]) < 1e-6
        horiz = abs(a[1] - b[1]) < 1e-6
        hits = []
        if vert or horiz:
            lo, hi = (min(a[1], b[1]), max(a[1], b[1])) if vert else (min(a[0], b[0]), max(a[0], b[0]))
            for (px, py), pn in pin_nets.items():
                if net in pn:
                    continue
                on = abs(px - a[0]) < 1e-3 if vert else abs(py - a[1]) < 1e-3
                v = py if vert else px
                if on and lo + 1e-3 < v < hi - 1e-3:
                    hits.append((px, py))
        if hits:
            dx, dy = (GRID, 0.0) if vert else (0.0, GRID)
            step = None
            for n in (1, 2, 3, 4):
                for sign in (1, -1):
                    ox, oy = dx * sign * n, dy * sign * n
                    a2, b2 = (a[0] + ox, a[1] + oy), (b[0] + ox, b[1] + oy)
                    if not touches([a, a2, b2, b]):
                        step = (a2, b2)
                        break
                if step:
                    break
            if step is None:
                if refused is not None:
                    refused.append(f"{net} from {a[0]:.2f},{a[1]:.2f} to {b[0]:.2f},{b[1]:.2f} crosses "
                                   f"{len(hits)} pin(s) of another net and no step aside clears them; left out")
                out += [None, b]
                continue
            out += list(step)
        out.append(b)
    return out


def _on_seg(a, b, p, tol: float = 1e-3) -> bool:
    """p lies on the axis-aligned segment a-b, ends included."""
    if a is None or b is None:
        return False
    if abs(a[0] - b[0]) < 1e-6:
        return abs(p[0] - a[0]) <= tol and min(a[1], b[1]) - tol <= p[1] <= max(a[1], b[1]) + tol
    if abs(a[1] - b[1]) < 1e-6:
        return abs(p[1] - a[1]) <= tol and min(a[0], b[0]) - tol <= p[0] <= max(a[0], b[0]) + tol
    return False


def _keep_off_pins(routes: list, wires: list, pin_nets: dict) -> None:
    """No wire left resting on a pin of another net.

    A corner where two wires meet is one point in two lists, so this runs
    over every route at once: the point moves a grid aside in the wires
    that have no business on that pin, and stays put in the wires that do.
    legacy sheet's PITCH_TOP turns its corner on RV1 pin 4, the pot's case -- a
    join in KiCad, which reads every touch as one.
    """
    from .model import GRID
    for pts, w in zip(routes, wires):
        # an end the wire declares on a pin or a port belongs there, whatever
        # else shares the point: two pin tips can coincide on a hand sheet,
        # and moving a terminus is how eleven wires came loose
        fixed = {i for i, e in ((0, w.end1), (len(pts) - 1, w.end2)) if e and e[0] in ("pin", "port")}
        for i, v in enumerate(pts):
            if v is None:
                continue
            key = _key(v)
            if i in fixed or key not in pin_nets or w.net in pin_nets[key]:
                continue
            for ox, oy in ((0.0, GRID), (0.0, -GRID), (GRID, 0.0), (-GRID, 0.0)):
                if _key((v[0] + ox, v[1] + oy)) not in pin_nets:
                    pts[i] = (v[0] + ox, v[1] + oy)
                    break


def _pwr_flag(lib: str = "sch") -> list:
    """power.kicad_sym's PWR_FLAG: a power_out pin of length 0 and a small
    flag, "for telling ERC where power comes from"."""
    return ["symbol", Str(f"{lib}:PWR_FLAG"), ["power", "global"], ["pin_numbers", ["hide", "yes"]],
            ["pin_names", ["offset", 0], ["hide", "yes"]], ["exclude_from_sim", "no"], ["in_bom", "yes"], ["on_board", "yes"],
            _property("Reference", "#FLG", 0, 1.905, hide=True), _property("Value", "PWR_FLAG", 0, 3.81),
            _property("Footprint", "", 0, 0, hide=True), _property("Datasheet", "", 0, 0, hide=True),
            _property("Description", "Special symbol for telling ERC where power comes from", 0, 0, hide=True),
            ["symbol", Str("PWR_FLAG_0_0"),
             ["pin", "power_out", "line", ["at", 0, 0, 90], ["length", 0], ["name", Str(""), _font()], ["number", Str("1"), _font()]]],
            ["symbol", Str("PWR_FLAG_0_1"),
             ["polyline", ["pts", ["xy", 0, 0], ["xy", 0, 1.27], ["xy", -1.016, 1.905], ["xy", 0, 2.54], ["xy", 1.016, 1.905], ["xy", 0, 1.27]],
              ["stroke", ["width", 0], ["type", "default"]], _fill()]]]


def write(layout: Layout, out: Path) -> None:
    """NAME.kicad_sch. Every part's Footprint is PARTS:<the part's own
    footprint> (parts_repo.own_footprint: one footprint per part
    ), in the shared library the design's fp-lib-table and KiCad's
    global table both name PARTS, ${PARTS_LIB}/PARTS.pretty. No design carries a
    copy, so a sheet with its folder and a bare sheet find the
    same footprints."""
    circuit = layout.circuit
    ox, oy, paper = sheet_frame(layout)
    layout.kicad_frame = (ox, oy, tuple(paper))          # kept in layout.json: the sheet never drifts between builds
    ids = _Ids(out.stem)
    root = ids()
    project = out.stem
    SX = lambda x: round(ox + x, 4)
    SY = lambda y: round(oy - y, 4)
    libs: dict[str, list] = {}
    body: list[list] = []
    # Every symbol is placed from the design's own library beside the sheet
    # (write_library files each one the sheet embeds), under the nickname
    # the design's sym-lib-table gives it (decided).
    # Named PARTS, the per-net power symbols and the rotated or pasted shapes
    # pointed at the main library, which has none of them: KiCad's ERC said
    # lib_symbol_issues 30 times on thermo (run 2), 34 on svf
    nick = lambda name: project

    def instance(lib_name: str, ref: str, x: float, y: float, props: list, npins: int,
                 deg: int = 0, mirror: str = "", unit: int = 1) -> list:
        # a holes part: its footprint is on the board, nothing is fitted, so it is off the BOM and not DNP
        holes = bool({ref, re.sub(r"(?<=\d)[A-Z]$", "", ref)} & set(getattr(circuit, "holes", None) or ()))
        node = ["symbol", ["lib_id", Str(f"{nick(lib_name)}:{lib_name}")], ["at", SX(x), SY(y), deg], ["unit", unit],
                ["exclude_from_sim", "no"], ["in_bom", "yes" if not ref.startswith("#") and not holes else "no"],
                ["on_board", "yes" if not ref.startswith("#") else "no"],
                ["dnp", "yes" if re.sub(r"(?<=\d)[A-Z]$", "", ref) in (getattr(circuit, "dnp", None) or ()) else "no"], ["uuid", ids()]]
        if mirror:
            node.insert(3, ["mirror", mirror])
        node += props
        node += [["pin", Str(str(k)), ["uuid", ids()]] for k in range(1, npins + 1)]
        node.append(["instances", ["project", Str(project), ["path", Str(f"/{root}"), ["reference", Str(ref)], ["unit", unit]]]])
        return node

    # the units of one split part, in unit order: U1A and U1B are two
    # placements of the component U1, and share one lib_symbols entry
    unit_refs: dict[str, list[str]] = {}
    for r, p in circuit.parts.items():
        if p.unit and r in layout.placements:
            unit_refs.setdefault(p.base_ref, []).append(r)
    for r in unit_refs:
        unit_refs[r].sort(key=lambda k: circuit.parts[k].unit)
    # One reference, one set of fields: KiCad reads two units of U1 that
    # disagree about Value as an annotation error and then exports a
    # netlist with the part's pins scattered. `label=` on any one
    # unit speaks for the component.
    shared_field: dict[str, tuple[str, str]] = {}
    for b, refs in unit_refs.items():
        parts_ = [circuit.parts[r] for r in refs]
        shared_field[b] = (next((p.text for p in parts_ if p.text), ""),
                           next((p.label for p in parts_ if p.label), ""))

    orient = _orientations(layout)
    just = {"Left": "left", "Right": "right", "Center": None}

    # every unit of a split part, in unit number order, placed or not: the
    # body for unit n must be NAME_n_1, and an instance names its unit by
    # number. Numbered by placement instead, a VCA that placed only U1B, U1D
    # and U1E (units 2, 4, 5) got bodies 1, 2, 3 and KiCad put its pins on
    # the wrong units (vca-lm13700-3v3). An unplaced unit is fetched.
    from . import library as _library
    _all_units: dict[str, list] = {}

    def all_unit_comps(base: str) -> list:
        if base not in _all_units:
            refs = unit_refs[base]
            first = circuit.parts[refs[0]]
            placed = {circuit.parts[r].unit: orient.get(r, (circuit.parts[r].comp,))[0] for r in refs}
            order = _library.unit_order(first.ident)
            if order:
                _all_units[base] = [placed.get(i) or _library.fetch(first.ident, suf) for i, suf in enumerate(order, 1)]
            else:
                _all_units[base] = [placed[k] for k in sorted(placed)]
        return _all_units[base]
    block_of = {r: name for name, refs in (layout.blocks or {}).items() for r in refs}
    entry_of: dict[str, str] = {}               # ref -> the lib_symbols entry its instance names
    for ref, pl in layout.placements.items():
        part = circuit.parts[ref]
        mpn = part.comp.mpn or part.ident
        # KiCad keeps orientation on the placement, not in the library: one
        # entry per symbol, turned by the instance's own angle. sch used to
        # bake the turn in and write a _r1/_r2/_r3 entry per orientation
        # (variants.py), where KiCad has a better model. kicad_in already
        # reads instance angle and mirror.
        comp, oang, oflip, fold = orient.get(ref, (part.comp, pl.angle, pl.hflip, None))
        if part.unit:                             # every unit of U1 names the one entry
            sib_comps = all_unit_comps(part.base_ref)
            name = symbol_name(comp) + _shape_key_of(sib_comps)
        else:
            name = _sym_name(comp)
        shown_ref = part.base_ref or ref          # both units of U1 are called U1
        if name not in libs:
            if part.unit:
                libs[name] = _multi_unit_node(sib_comps, name, part.kind, part.value, nick(name))
            else:
                libs[name] = symbol_node(comp, name, part.kind, part.value, lib=nick(name))
        key_ = part.base_ref or ref               # the circuit file's `numbers REF off`, the edit's over it
        said = {**((getattr(circuit, "pin_text", None) or {}).get(key_) or {}),
                **((getattr(layout, "pin_text", None) or {}).get(key_) or {})}
        if said:
            # `sch edit "numbers J3"`: this part's own entry, its pin numbers
            # (or names) shown or hidden whatever the library symbol says
            vname = name + pin_text_suffix(said)
            if vname not in libs:
                libs[vname] = _pin_text_variant(libs[name], name, vname, said)
            name = vname
        entry_of[ref] = name
        # sch mirrors then turns; KiCad turns then mirrors, and
        # mirror . rot(t) == rot(-t) . mirror, so a mirrored instance
        # carries the turn negated
        deg = int(round(math.degrees(-oang if oflip else oang))) % 360
        (rx, ry, rh), (vx, vy, vh), (gx, gy, gh) = _marks(layout, part, pl, pl.text_side)
        # KiCad turns a field with its symbol and flips the field's justify with
        # it. marking_positions already works in the placed frame: it hands back
        # the spot the marking is to sit at, level, justified away from the body.
        # So both are written pre-undone. Measured against kicad-cli over all
        # sixteen (angle, mirror) cases:
        #   the turn swaps horizontal for vertical at 90 and 270, either mirror
        #   -- written at 0 a standing R's refdes and value drew one on top of
        #   the other ("4 7R02" for R2/470Ω, "1kR4" on the stepper board)
        #   left and right swap at 90 and 180, and the mirror swaps which angles
        #   -- written straight, D1's refdes sat on the LED body
        mrot = 90 if deg % 180 == 90 else 0
        mflip = (deg in (90, 180)) != bool(oflip)
        other = {"left": "right", "right": "left"}
        _mj = lambda j: other[j] if (mflip and j) else j
        # a pull remembers where the person dragged Reference and Value; the placer's spot otherwise
        t = getattr(pl, "texts", None) or {}
        rtxt, vtxt, gtxt = t.get("Reference"), t.get("Value"), t.get("Voltage")
        shown_text, shown_label = shared_field.get(part.base_ref, (part.text, part.label)) if part.unit \
            else (part.text, part.label)
        # A pull remembers where the markings sat, and on three blocks it
        # remembered them on top of each other: `L1` printed through
        # `100uH` renders as "1D0uH", and `Q1A` sits on `PAIR` on both
        # expo blocks. A refdes on its own value is never what anyone
        # meant -- the rule rail_orientation runs on -- so the remembered
        # spots are dropped and the computed ones used.
        # the collision is judged as KiCad prints them: a remembered spot
        # still to be pre-undone below (read_level) is level already; any
        # other is in the file's frame, which KiCad turns with the symbol and
        # whose justify it flips. Read as level, `text R4 above` on a lying
        # R4 (two level lines, filed at 90) was two standing texts on one
        # column, and both were thrown back (moc3023m-noisy)
        _absorbed = getattr(pl, "absorbed", None)
        _level = ((abs(float(_absorbed[0])) % 360 < 1e-9 and not _absorbed[1]) if _absorbed else abs(pl.angle) < 1e-9) \
            and not pl.hflip and bool(deg or oflip)
        def _shown(txt):
            if not txt or _level or not (mrot or mflip):
                return txt
            js = txt[3] if isinstance(txt[3], list) else ([txt[3]] if txt[3] else [])
            return [txt[0], txt[1], (int(txt[2] or 0) + mrot) % 180, [other.get(j, j) if mflip else j for j in js]]
        if rtxt and vtxt and shown_text and _markings_collide(shown_ref, _shown(rtxt), shown_text, _shown(vtxt)):
            layout.warnings.append(f"{ref}: its refdes and value were filed on top of each other; "
                                   "both put back where the placer puts them")
            rtxt = vtxt = gtxt = None
            # and forgotten, so the next build neither finds them nor says it
            # again: 28 of these lines came back on every svf build
            layout.texts_dropped = getattr(layout, "texts_dropped", []) + [ref]
            # putting a marking back must not put it somewhere worse:
            # expo-single-supply's R13 value landed on a wire there. A
            # two-pin part's labels have a side, so take the clear one
            side = _clear_side(layout, part, pl, shown_ref, shown_text)
            if side != pl.text_side:
                (rx, ry, rh), (vx, vy, vh), (gx, gy, gh) = _marks(layout, part, pl, side)
        # remembered markings were read off a sheet where the part stood
        # unturned; when `orient` writes it as the filed symbol turned, KiCad
        # turns the fields with it, so they take the same pre-undo the
        # computed ones do. Written straight, the stepper block's 100 nF caps
        # printed their value across their refdes on the test board.
        # A pull records the instance's own turn in `absorbed` (degrees); the
        # markings were read level there, whatever angle the placement carries
        # now: the USB block's 5.1k resistors, a turned symbol variant at 0 on
        # their sheet and placed at 270 on the board, stood both markings up
        # across each other
        absorbed = getattr(pl, "absorbed", None)
        read_level = (abs(float(absorbed[0])) % 360 < 1e-9 and not absorbed[1]) if absorbed else abs(pl.angle) < 1e-9
        if (rtxt or vtxt) and read_level and not pl.hflip and (deg or oflip):
            def _undo(txt):
                if not txt:
                    return txt
                js = txt[3] if isinstance(txt[3], list) else ([txt[3]] if txt[3] else [])
                return [txt[0], txt[1], (int(txt[2]) + mrot) % 180, [_mj(j) if j in other else j for j in js] or None]
            rtxt, vtxt, gtxt = _undo(rtxt), _undo(vtxt), _undo(gtxt)
        # a lying two-pin part's labels go to whichever side no wire runs
        # through: a row a grid above a part lying in series cut between its
        # refdes and its body (codec C7 under AUXOUT2's run)
        if not rtxt and not vtxt and len(part.comp.symbol.pins) == 2 and pl.text_side == 1:
            from .scene import _placed_side
            if {_placed_side(q.orientation, pl.angle, pl.hflip) for q in part.comp.symbol.pins} == {"left", "right"}:
                side = _clear_side(layout, part, pl, shown_ref, shown_text)
                if side != pl.text_side:
                    (rx, ry, rh), (vx, vy, vh), (gx, gy, gh) = _marks(layout, part, pl, side)
                    layout.warnings.append(f"draw:    {ref}: its labels {'over' if side == 2 else 'under'} it; "
                                           "a wire ran between them and the part")
        if vtxt and not gtxt and part.line2:
            rtxt, vtxt, gtxt = _stack_rating(vtxt, rtxt, deg)
        props = [_property("Reference", shown_ref, SX(pl.x + rtxt[0]), SY(pl.y + rtxt[1]), just=rtxt[3] or None, rot=rtxt[2]) if rtxt else
                 _property("Reference", shown_ref, SX(pl.x + rx), SY(pl.y + ry), just=_mj(just[rh]), rot=mrot),
                 _property("Value", shown_text or mpn, SX(pl.x + vtxt[0]), SY(pl.y + vtxt[1]), hide=not shown_text, just=vtxt[3] or None, rot=vtxt[2]) if vtxt else
                 _property("Value", shown_text or mpn, SX(pl.x + vx), SY(pl.y + vy), hide=not shown_text, just=_mj(just[vh]), rot=mrot),
                 _property("Footprint", f"{LIB}:{parts_repo.own_footprint(part.comp)}" if part.comp.footprint.pads else "", SX(pl.x), SY(pl.y), hide=True),
                 _property("Datasheet", part.comp.datasheet_url or "", SX(pl.x), SY(pl.y), hide=True),
                 _property("Description", part.comp.description or "", SX(pl.x), SY(pl.y), hide=True),
                 _property("LCSC", part.lcsc_id, SX(pl.x), SY(pl.y), hide=True),
                 _property("MPN", mpn, SX(pl.x), SY(pl.y), hide=True),
                 # the block, as a property: what a pull reads back, and what a person sets in KiCad's
                 # symbol properties for a part they added there (the circuit file is not edited in KiCad)
                 _property("Block", block_of.get(ref, "") or block_of.get(part.base_ref, ""), SX(pl.x), SY(pl.y), hide=True),
                 _property("Label", shown_label or "", SX(pl.x), SY(pl.y), hide=True)]
        # the filed ratings (`parts ratings`): Voltage printed one line past
        # the value on a passive that shows one, the rest hidden
        for key, field_name in RATING_FIELDS:
            v = part.ratings.get(key, "")
            if not v:
                continue
            if key == "voltage" and part.rating:
                props.append(_property(field_name, v, SX(pl.x + gtxt[0]), SY(pl.y + gtxt[1]), just=gtxt[3] or None, rot=gtxt[2]) if gtxt else
                             _property(field_name, v, SX(pl.x + gx), SY(pl.y + gy), just=_mj(just[gh]), rot=mrot))
            else:
                props.append(_property(field_name, v, SX(pl.x), SY(pl.y), hide=True))
        # a NO PART position's need, on the line under its "NO PART"
        if part.line2 and not part.rating:
            props.append(_property(part.line2_field, part.line2, SX(pl.x + gtxt[0]), SY(pl.y + gtxt[1]), just=gtxt[3] or None, rot=gtxt[2]) if gtxt else
                         _property(part.line2_field, part.line2, SX(pl.x + gx), SY(pl.y + gy), just=_mj(just[gh]), rot=mrot))
        if fold is not None:
            props.append(_property("Fold", fold_text(*fold), SX(pl.x), SY(pl.y), hide=True))
        node = instance(name, shown_ref, pl.x, pl.y, props, 0, deg=deg,
                        mirror="y" if oflip else "", unit=part.unit or 1)
        # pin uuids by the symbol's own numbers, not 1..n. Every unit of a
        # split part lists the whole component's pins, which is what KiCad
        # writes for a multi-unit symbol of its own.
        pin_comps = all_unit_comps(part.base_ref) if part.unit else [comp]
        node[-1:-1] = [["pin", Str(p.number), ["uuid", ids()]]
                       for c in pin_comps for p in c.symbol.pins]
        body.append(node)

    npwr = 0
    stubs: list[tuple[tuple[float, float], tuple[float, float]]] = []     # wires added for ports that needed a free end
    # no PWR_FLAG: KiCad's marker that a rail is driven is a wart under
    # the first symbol of every rail, and a block's rails
    # are driven by the design around it, not by the block. The project
    # file rates power_pin_not_driven a warning instead (write_library).
    # a net wears one kind of label. A block's terminal is a global label
    # and the design's own flag on the same net is a local one, and to
    # KiCad those are two nets: the stepper board's STEP was the block's
    # global label on U2.16 and a local label at the MCU, and the netlist
    # came back with U2.16 on unconnected-(U2-STEP-Pad16). Every
    # label on a net that carries a global one is written global.
    global_nets = {p.net for p in layout.ports if p.kind == "net"}
    from .place import ground_name_hidden
    refs = {n.name: getattr(n, "reference", "") for n in layout.circuit.nets}
    # a label reads what the circuit file's `label` line says, else the net:
    # a pasted block's LP on the copy's SVF_LP. KiCad names the net by the
    # text, and every reader maps it back (Circuit.label_net)
    shown = getattr(layout.circuit, "labels", None) or {}
    one_width = flag_groups(layout, global_nets, shown)
    from .ports import as_flag
    flag_rails = getattr(layout.circuit, "flag_rails", None) or set()
    for po in layout.ports:
        po = as_flag(po, layout.circuit)         # a flagged terminal drawn as a rail: its flag, not a symbol
        if po.kind in ("vcc", "gnd"):
            # one entry per rail, turned by the instance like any other symbol.
            # GND's shape is its name; a reference is not GND and shows what
            # it is, and its entry says so (PWR_REF_DOWN_VREF) for the reader
            q = int(round(po.angle / (math.pi / 2))) % 4
            ref = refs.get(po.net, "")
            if ref:
                ref = "up" if po.kind == "vcc" else "down"      # the port's own way: a reference faced up at one pin
            name = f"PWR_{('REF_' + ref.upper()) if ref else po.kind.upper()}_{re.sub(r'[^A-Za-z0-9_+.-]', '_', po.net)}"
            if name not in libs:
                libs[name] = _power_symbol(name, po.kind, po.net, 0.0, project, ref)
            npwr += 1
            nx, ny, _ = name_offset_mm(po.kind, po.net, reference=ref)
            if q == 2:
                # turned over, the name goes beyond the body the way the scene
                # draws it; left where it was, VREF pointed up over a PNP's
                # emitter resistor wrote its name on the wire (expo-2t-3v3)
                from .scene import port_name_pos
                nx, ny, _ = port_name_pos(po, ref)
            props = [_property("Reference", f"#PWR{npwr:02d}", SX(po.x), SY(po.y), hide=True),
                     _property("Value", po.net, SX(po.x + nx), SY(po.y + ny), hide=(po.kind == "gnd" and ground_name_hidden(po.net))),
                     _property("Footprint", "", SX(po.x), SY(po.y), hide=True),
                     _property("Datasheet", "", SX(po.x), SY(po.y), hide=True),
                     _property("Description", "", SX(po.x), SY(po.y), hide=True)]
            body.append(instance(name, f"#PWR{npwr:02d}", po.x, po.y, props, 1, deg=q * 90))
        else:
            if any(n.name == po.net and n.power for n in layout.circuit.nets) and po.net not in flag_rails \
                    and not (getattr(po, "drawn", False) or getattr(layout, "pulled", None)):
                # a drawn port keeps its form (edit._pinned_port); the rule holds for the placer's own
                raise ValueError(f"{po.net}: a power net is written as its symbol, never as a label (port {po.id})")
            bx, by = flag_body(po.angle)
            rot, jst = {(1, 0): (0, "left"), (-1, 0): (180, "right"), (0, 1): (90, "left"), (0, -1): (270, "right")}[(bx, by)]
            terminals = getattr(layout.circuit, "terminals", None) or {}
            if po.kind == "net" or po.net in global_nets:
                # a block's terminal is a global label with the shape its
                # `flag` line gives it: the port drawn as an import draws one.
                # Its body points away from the wire it ends, so it stands
                # at a free wire end: a label put by hand on a junction or
                # mid-wire gets a two-grid stub out the free side first
                # (the LDO's IN label, lay along the wire to pin 1).
                # .. and at each end the shape follows the signal there (templates.flag_shape)
                from .templates import flag_shape
                port_for = getattr(layout, "port_for", None) or {}
                owner_pin = next((tuple(pn) for pn, pid in port_for.items() if pid == po.id), None)
                net_ports = {q.id for q in layout.ports if q.net == po.net and q.kind == po.kind}
                flagged = [tuple(pn) for pn, pid in port_for.items() if pid in net_ports]
                shape = flag_shape(layout.circuit, po.net, owner_pin, flagged)
                ax, ay, (bx, by) = _port_anchor(layout, po, stubs)
                rot, jst = {(1, 0): (0, "left"), (-1, 0): (180, "right"), (0, 1): (90, "left"), (0, -1): (270, "right")}[(bx, by)]
                font = ["font", ["face", Str(GROUP_FACE)], ["size", 1.27, 1.27]] if po.id in one_width \
                    else ["font", ["size", 1.27, 1.27]]
                node = ["global_label", Str(shown.get(po.net, po.net)), ["shape", shape], ["at", SX(ax), SY(ay), rot],
                        ["effects", font, ["justify", jst]], ["uuid", ids()]]
                # the flag's caption, on every label of the net. A caption
                # belongs to the net and a net can wear several labels, so
                # writing it on all of them keeps them from disagreeing and
                # means deleting any one label does not lose it. Hidden:
                # the card is where a caption is read, this is for whoever
                # is standing at the flag
                cap = terminals.get(po.net, ("", ""))[1]
                if cap:
                    node.insert(3, ["property", Str("Note"), Str(cap), ["at", 0, 0, 0],
                                    ["effects", ["font", ["size", 1.27, 1.27]], ["hide", "yes"]]])
                body.append(node)
            else:
                body.append(["label", Str(shown.get(po.net, po.net)), ["at", SX(po.x), SY(po.y), rot],
                             ["effects", ["font", ["size", 1.27, 1.27]], ["justify", jst, "bottom"]], ["uuid", ids()]])

    body += _name_labels(layout, ids, SX, SY)

    for a, b in stubs:
        body.append(["wire", ["pts", ["xy", SX(a[0]), SY(a[1])], ["xy", SX(b[0]), SY(b[1])]],
                     ["stroke", ["width", 0], ["type", "default"]], ["uuid", ids()]])
    foreign = _pin_nets(layout)
    port_at = {po.id: (po.x, po.y) for po in layout.ports}
    reached: list[str] = []
    routes = []
    for w in layout.wires:
        pts = list(w.points)
        # a wire end that is a pin lies on that pin, by identity: a pulled
        # sheet can carry the tip 0.0001 mm off (node board's R1) and KiCad
        # connects by exact coordinate
        for i, end in ((0, w.end1), (-1, w.end2)):
            if end and end[0] == "pin" and end[1] in layout.placements:
                pts[i] = layout.pin_tip(end[1], end[2])
            # a wire that names a port ends on it. A pulled rail symbol may
            # float clear of the wire it terminates (legacy sheet's VCC over C13,
            # two grids off); KiCad connects by touch, so the wire is run
            # out to meet it
            elif end and end[0] == "port" and end[1] in port_at:
                q = port_at[end[1]]
                if abs(q[0] - pts[i][0]) > 1e-3 or abs(q[1] - pts[i][1]) > 1e-3:
                    reached.append(f"{w.net} at {q[0]:.2f},{q[1]:.2f}")
                pts[i] = q
        routes.append(pts)
    refused: list[str] = []
    drawn = [(w.net, r) for w, r in zip(layout.wires, routes)]
    for i, w in enumerate(layout.wires):
        routes[i] = _dodge(routes[i], w.net, foreign, [d for j, d in enumerate(drawn) if j != i], refused)
        drawn[i] = (w.net, [p for p in routes[i] if p is not None])
    for r in refused:
        layout.warnings.append(f"kicad:   refused: {r}")
    _keep_off_pins(routes, layout.wires, foreign)
    for w, pts in zip(layout.wires, routes):
        for a, b in zip(pts, pts[1:]):
            if a is None or b is None:
                continue
            (x1, y1), (x2, y2) = a, b
            if abs(x1 - x2) < 1e-6 and abs(y1 - y2) < 1e-6:
                continue
            body.append(["wire", ["pts", ["xy", SX(x1), SY(y1)], ["xy", SX(x2), SY(y2)]],
                         ["stroke", ["width", 0], ["type", "default"]], ["uuid", ids()]])
    for x, y in junctions(layout):
        body.append(["junction", ["at", SX(x), SY(y)], ["diameter", JUNCTION_DOT], ["color", 0, 0, 0, 0], ["uuid", ids()]])
    # a pin the circuit puts on no net wears KiCad's no-connect mark, so
    # ERC's "pin not connected" is left for a pin that should have been
    on_net = {pin for n in circuit.nets for pin in n.pins}
    # ... and the stub is drawn only where nothing else is: the router never
    # sees it, and KiCad joins whatever ends on it. faders-b's ENVB_LED
    # turned a corner on the end of U1.20's stub and put PB9 on the net;
    # where the stub's grid is taken, the X stays on the tip
    ink = [p for pts in routes for p in pts if p is not None]
    runs = [(a, b) for pts in routes for a, b in zip(pts, pts[1:]) if a is not None and b is not None]
    tips = [layout.pin_tip(r, q.number) for r in layout.placements for q in circuit.parts[r].comp.symbol.pins]
    # a stub already drawn in this pass is one of the things the next one
    # must keep off: two short pins facing each other two grids apart (a
    # pot's two halves, RK09L1220's 3 and 4) each put its X a grid out, the
    # two stubs met in the middle, and KiCad read one net across the part
    stubs: list = []
    for ref, pl in layout.placements.items():
        numbered = _numbers_shown(libs.get(entry_of.get(ref, "")))
        # a stack is one drawn pin over several pads (sch/pinstack.py), and
        # KiCad's X marks a node, not a pin: an X on a node that carries
        # more than one pin is "a pin with a no connection flag is
        # connected", so a stack left on no net carries no mark
        behind = {n for g in circuit.parts[ref].comp.symbol.stacks() for n in g}
        for p in circuit.parts[ref].comp.symbol.pins:
            if (ref, p.number) not in on_net:
                if getattr(p, "is_hidden", False) or p.number in behind:
                    continue                     # a hidden pin is not drawn, so it carries no mark (a pot's frame)
                x, y = layout.pin_tip(ref, p.number)
                dx, dy = layout.pin_dir(ref, p.number)
                end = (round(x + dx * GRID, 4), round(y + dy * GRID, 4))
                # the X stands on the pin's tip, as KiCad's own: a grid out on
                # a stub it held the column two grids past the tips for itself
                # and read as a wire end on the pin's row (ad8264's VOL2,
                # mic5219's BP). SCH_NC_STUB=1: a short numbered pin's X on
                # a stub a grid out, off its number, as it was
                if os.environ.get("SCH_NC_STUB", "0") == "1" and numbered and p.length * S < NC_STUB_BELOW \
                        and _nc_stub_clear((x, y), end, ink + tips + [e for _s, e in stubs], runs + stubs):
                    qx, qy = end
                    body.append(["wire", ["pts", ["xy", SX(x), SY(y)], ["xy", SX(qx), SY(qy)]],
                                 ["stroke", ["width", 0], ["type", "default"]], ["uuid", ids()]])
                    stubs.append(((x, y), (qx, qy)))
                    x, y = qx, qy
                body.append(["no_connect", ["at", SX(x), SY(y)], ["uuid", ids()]])

    # each block's name over it, as a sheet's section titles stand; last, so every
    # uuid before them is the one an untitled sheet had (blocks.title_spots)
    from .blocks import title_spots, TITLE_SIZE
    for tname, tx, ty in title_spots(layout):
        body.append(["text", Str(tname), ["exclude_from_sim", "no"], ["at", SX(tx), SY(ty), 0],
                     ["effects", ["font", ["size", TITLE_SIZE, TITLE_SIZE], ["thickness", 0.4], ["bold", "yes"]],
                      ["justify", "left", "bottom"]], ["uuid", ids()]])
    paper_node = ["paper", Str(paper[0])] + ([paper[1], paper[2]] if paper[0] == "User" else [])
    layout._kicad_symbols = {k: v for k, v in libs.items()}      # what the sheet embeds; write_library files the same
    doc = ["kicad_sch", ["version", VERSION], ["generator", Str("sch")], ["generator_version", Str("0.1")],
           ["uuid", root], paper_node, ["title_block", ["title", Str(circuit.title or out.stem)]],
           ["lib_symbols"] + [libs[k] for k in sorted(libs)]]
    doc += body
    doc += [["sheet_instances", ["path", Str("/"), ["page", Str("1")]]], ["embedded_fonts", "no"]]
    out.write_text(dump(doc) + "\n", encoding="utf-8")


def _lib_tables(folder: Path, lib: str, project: str) -> None:
    """The sym-lib-table carries two rows: the design's own copy under the
    design's name, which every symbol on the sheet is placed from (its
    rotated _rN and pin-shape _s<hash> entries live only there), and the
    main library as PARTS through ${PARTS_LIB}, so any PARTS part can be placed in
    any project. The own copy is never named PARTS: a project
    row called PARTS on the copy hid the main, and a design could reach only
    the dozen symbols it already had.
    A table that already has the design's own row is
    kept as it is (kicad_out.nickname finds the nickname by that row) and
    only gains the PARTS row if it lacks one.

    The fp-lib-table has the one row, PARTS on ${PARTS_LIB}/PARTS.pretty: since
    A design carries no PARTS.pretty of its own, and every Footprint
    field names the part's own footprint in the shared library. A packaged
    design (parts.lock says so, `pcb package`) keeps both tables as they are.
    """
    parts_row = lambda kind, main: (f'  (lib (name "PARTS")(type "KiCad")(uri "${{PARTS_LIB}}/{main}")(options "")'
                                 f'(descr "Parts library: every part filed by `parts get`"))\n')
    own_row = (f'  (lib (name "{project}")(type "KiCad")(uri "${{KIPRJMOD}}/{lib}.kicad_sym")(options "")'
               f'(descr "this design, as built"))\n')
    sym, fp = folder / "sym-lib-table", folder / "fp-lib-table"
    if parts_repo.packaged(folder) and sym.is_file() and fp.is_file():
        return
    text = sym.read_text(encoding="utf-8") if sym.is_file() else ""
    if text and nickname(folder, "") == project:
        if not re.search(r'\(lib\s*\(name\s*"PARTS"\)', text):
            at = text.rstrip().rfind(")")
            text = text[:at].rstrip("\n") + "\n" + parts_row("sym", "PARTS.kicad_sym") + text[at:]
            sym.write_text(text, encoding="utf-8")
    else:
        sym.write_text("(sym_lib_table\n  (version 7)\n" + own_row + parts_row("sym", "PARTS.kicad_sym") + ")\n", encoding="utf-8")
    fp.write_text("(fp_lib_table\n  (version 7)\n" + parts_row("fp", "PARTS.pretty") + ")\n", encoding="utf-8")


def nickname(folder: Path, default: str = LIB) -> str:
    """The design's own row in the sym-lib-table beside a sheet (the one on
    ${KIPRJMOD}/PARTS.kicad_sym): the nickname its symbols are placed under.
    `default` where no table names the copy beside the sheet; the writer
    names it after the sheet."""
    table = folder / "sym-lib-table"
    if table.is_file():
        for m in re.finditer(r'\(lib\s*\(name\s*"([^"]+)"\)\s*\(type\s*"[^"]*"\)\s*\(uri\s*"\$\{KIPRJMOD\}/' + re.escape(LIB) + r'\.kicad_sym"',
                             table.read_text(encoding="utf-8")):
            return m.group(1)
    return default


_GS_ROW = re.compile(r'(\(lib\s*\(name\s*")PARTS("\)\s*\(type\s*"KiCad"\)\s*\(uri\s*"\$\{KIPRJMOD\}/[^"]*"\)'
                     r'\s*\(options\s*"[^"]*"\)\s*\(descr\s*")([^"]*)(")')


def parts_shadows(folder: Path) -> list[str]:
    """The library tables beside a sheet whose own-copy row is named PARTS:
    that row hides the main library (KiCad's global PARTS) from the design,
    the pre-9/8 form `_lib_tables` no longer writes."""
    return [t for t in ("sym-lib-table", "fp-lib-table")
            if (folder / t).is_file() and _GS_ROW.search((folder / t).read_text(encoding="utf-8"))]


def unshadow_parts(folder: Path, project: str) -> list[str]:
    """Each such row renamed to the design's name, as `_lib_tables` writes
    it, so PARTS is the main library again. The sheet's PARTS: lib_ids then resolve
    there; every symbol and footprint is embedded, so nothing redraws.
    Returns the tables changed."""
    done = []
    for t in parts_shadows(folder):
        p = folder / t
        p.write_text(_GS_ROW.sub(lambda m: m.group(1) + project + m.group(2) + "this design, as built" + m.group(4),
                                 p.read_text(encoding="utf-8")), encoding="utf-8")
        done.append(t)
    return done


def merge_project(pro: Path, patch: dict) -> Path:
    """`patch` into NAME.kicad_pro key by key, everything else in the
    file kept. The project beside a KiCad sheet is the board's project
    too: `pcb rules` writes the fab floors and the net classes into this
    same file. Writing it from a fixed skeleton dropped them, KiCad fell
    back to its own 0.2 mm floors, and a rebuilt sheet turned thirty
    already routed 0.1778 mm tracks into DRC errors."""
    import json
    try:
        d = json.loads(pro.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    for key, empty in (("libraries", {"pinned_footprint_libs": [], "pinned_symbol_libs": []}), ("text_variables", {})):
        d.setdefault(key, empty)                 # KiCad's to keep once the folder has been opened
    def into(have: dict, want: dict) -> None:
        for k, v in want.items():
            if isinstance(v, dict) and isinstance(have.get(k), dict):
                into(have[k], v)
            else:
                have[k] = v
    into(d, patch)
    pro.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
    return pro


def write_library(layout: Layout, out: Path) -> list[str]:
    """Beside NAME.kicad_sch: PARTS.kicad_sym (every symbol the sheet embeds,
    the design's own library), fp-lib-table and sym-lib-table naming it
    and the shared library, the sheet's keys merged into NAME.kicad_pro so
    the folder opens as a project with nothing to add, and, in a design's
    kicad/ folder, parts.lock (the parts repo commit, a record).

    No PARTS.pretty and no PARTS.3dshapes: every footprint and STEP is
    the shared library's, ${PARTS_LIB} = the parts repo's kicad/. What the
    shared library lacks is said: a part whose own footprint is not filed
    there, a footprint whose model does not resolve (a STEP is first
    class), a model never seated. Returns the writer's guesses."""
    lib = LIB
    folder = out.parent
    guesses: list[str] = []
    shared = parts_repo.kicad_dir()
    # the library holds exactly the symbols the sheet embeds (rotated
    # variants, power symbols, the flag), under their bare names, so KiCad
    # finds every lib_id and finds it identical
    embedded = getattr(layout, "_kicad_symbols", None) or {}
    syms: dict[str, list] = {}
    for name, node in embedded.items():
        bare = list(node)
        bare[1] = Str(str(node[1]).split(":", 1)[-1])
        syms[name] = bare
    seen: set[str] = set()
    unfiled: set[str] = set()
    stepless: set[str] = set()
    unseated: set[str] = set()
    for part in layout.circuit.parts.values():
        comp = part.comp
        if not embedded:
            sn = symbol_name(comp)
            if sn not in syms:
                syms[sn] = symbol_node(comp, sn, part.kind, "")
        if not comp.footprint.pads:
            continue
        fn = parts_repo.own_footprint(comp)
        if fn in seen:
            continue
        seen.add(fn)
        mpn = comp.mpn or part.ref
        mod = shared / f"{lib}.pretty" / f"{fn}.kicad_mod"
        if not mod.is_file():
            unfiled.add(f"{mpn}" + (f" ({lib}:{fn})" if fn != mpn else ""))
            continue
        models = parts_repo.cache().board_models(str(mod), parts_lib=str(shared))
        if not models or any(path is None for _raw, path in models):
            stepless.add(mpn)
        elif not getattr(comp.model_3d, "seated", False):
            unseated.add(mpn)
    if unfiled:
        guesses.append(f"not in the shared library {shared / (lib + '.pretty')}, Update PCB finds no footprint: "
                       f"{', '.join(sorted(unfiled))} (`parts library add` each)")
    if stepless:
        guesses.append(f"no STEP on disk, the footprint names one anyway: {', '.join(sorted(stepless))}")
    if unseated:
        guesses.append(f"3D model at the offset filed, never seated: {', '.join(sorted(unseated))}")
    (folder / f"{lib}.kicad_sym").write_text(symbol_library([syms[k] for k in sorted(syms)]), encoding="utf-8")
    _lib_tables(folder, lib, out.stem)
    root = _Ids(out.stem)()
    # A library block's terminals are inputs with nothing inside the block
    # driving them -- a USB block's clamp outputs -- so
    # pin_not_driven joins power_pin_not_driven as a warning there, for the
    # same reason: what drives it is whatever design places the block. A
    # whole design keeps it an error, where an undriven input is a real
    # finding. The marker is the card, which is what makes a folder a
    # library block (`sch card`, and what `sch blocks` lists).
    block = any((p / "docs" / "card.json").is_file() for p in list(out.parents)[:4])
    erc = {"power_pin_not_driven": "warning"} | ({"pin_not_driven": "warning"} if block else {})
    # the project file shares the sheet's stem (KiCad opens NAME.kicad_pro with NAME.kicad_sch); the library is PARTS
    # power_pin_not_driven is a warning here, not an error: the sheets carry
    # no PWR_FLAG (a rail is driven by whatever the design puts on it).
    # courtyards_overlap is off: a block is a dozen parts packed as tight as
    # they will go and their courtyards touch, which is the point rather than
    # a fault. `warning` instead of `ignore` puts it back on the
    # report without failing a build.
    merge_project(folder / f"{out.stem}.kicad_pro", {
        "meta": {"filename": f"{out.stem}.kicad_pro", "version": 3},
        "sheets": [[root, "Root"]],
        "erc": {"rule_severities": erc},
        "board": {"design_settings": {"rule_severities": {"courtyards_overlap": "ignore"}}}})
    parts_repo.stamp(folder)
    return sorted(set(guesses))


def companions(sheet: Path) -> list[Path]:
    """What `write_library` put beside this sheet, for the gate to move
    with it: the design's own symbol library, the tables, and the sheet's
    own project file. No PARTS.pretty or PARTS.3dshapes: a design carries none,
and a stale one left in build/sch is not promoted."""
    return ([sheet.parent / f"{LIB}.kicad_sym"]
            + [sheet.parent / t for t in ("fp-lib-table", "sym-lib-table")] + [sheet.with_suffix(".kicad_pro")])
