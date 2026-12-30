# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A library block's routed board, taken from a design that routed it and
put onto a pasted copy of the block (the stepper board's
TMC2209 routed once, not again on the test board).

tuck works on any group of parts from the circuit file's `near` lines, a
stamped block included, when it needs to change after.

    pcb harvest DONOR.kicad_pcb BLOCK --block STEPPER   the donor's copy, cut, as BLOCK/kicad/NAME.kicad_pcb
    pcb stamp BOARD.kicad_pcb BLOCK --block STEPPER     that board onto BOARD's copy of the block
    pcb stamp BOARD.kicad_pcb DONOR.kicad_pcb --map U1=U1,R1=R3   any routed board's parts onto these, paired by name
    pcb stamp BOARD.kicad_pcb --from OUT1 --to OUT2 OUT3 OUT4    one placed block's copper onto its siblings here

A copy's parts pair with the block's by order: `sch paste` writes the
block line in the library's part order, so a link board's `block STEPPER U2
C1 ... J4` and the test board's `block STEPPER U16 C63 ... J30` both line
up with the library's part lines. Nets pair through the pads.

harvest is `sch pluck`'s board cut (the copper the block's pads reach,
cut where a run is nearer another part), then every ref, pad net, track
net and symbol path renamed to the library block's own. A footprint that
differs from the block's refuses: the library's board is drawn with the
library's parts.

stamp turns the block's arrangement about its largest part, which keeps
its spot on the board, moves the copy's other parts into it, and lays the
block's copper renamed to the board's nets. A part filed with another
footprint (the test board's top-entry J30 against the block's side-entry
J1) is placed by its pads, and the miss is reported. Nothing else moves;
DRC says what the arrangement lands on.

With a board in the block's place, `--map` pairs the parts by name, this
board's ref = the donor's, and the donor may be any design 
(two CH32X035 blocks laid out from node board, where one block lost a part and
the other gained a fuse, so no order lines up). The donor is cut to the
mapped parts first, as harvest cuts. A donor net whose mapped pads land
on two nets here, or on a pad with no net, is left off and named: node board's
VBUS once the fuse split it, its LED run to a pin the new block moved.
The anchor is the mapped part with the most pads whose footprint matches
the donor's; put it where it belongs first, and the rest land around it.
The rest of stamp holds as above: the arrangement turns about the anchor,
a part filed with another footprint is placed by its pads, a map with no
footprint in common refuses, and a part left out of the map stays put.

A copied track end that sat on a block pad is put on the copy's matching
pad, wherever that part landed; the segment keeps its angle, its other
end sliding along the segment it joins, which keeps its own. A joint at
a via or a branch can't slide: the pad end moves alone and the output
says the segment turned. An end on no pad stays where the turn put it.

--from and --to copy between blocks already placed on the same board
(build/pcb/blocks.json or KiCad groups): the client test board's four
DRV8876 ports, OUT1 hand-laid, OUT2-OUT4 wanting the same leads. Nothing
moves. Each sibling's part pairs with the donor's of the same footprint
nearest where the donor's would land about the chip; nets pair through
the paired pads, and the donor's own nets are copied whole. A net the
blocks share, GND or +12V, is not copied, nor a net the sibling has
copper on already (its charge pump, tucked); --net names the nets to
copy, those too. A lead to a part outside the block (the port's
connector J31) goes to the pad of the same number, on a part of the
same footprint, on the paired net: J32.1 for OUT2_A, 0.109 mm off OUT1's pitch. The lead's last run
lands on the pin still level, the diagonal above it still 45 deg, the
joint between them slid; the output names each pad and how far.

A block whose circuit file has put lines (the record of placing it,
pcb/pcb/putlines.py) is stamped by replaying them: the lines' refs
mapped to the copy's, the root left where the board put it, each line as
`pcb put` takes it, the first refused one stopping it. Its harvested
copper, when it has a board, is laid after about the root, the parts where
the lines left them; with no board, placement only.

Every stamp keeps the board as build/pcb/BOARD.before-stamp.kicad_pcb
first; `pcb back BOARD before-stamp` undoes it.
"""
from __future__ import annotations

import copy
import math
import shutil
import tempfile
import uuid
from pathlib import Path

from lcsc2kicad import sx
from lcsc2kicad.sx import Str, dump

from .nm import xy as nm_xy

def _fp_at(fp):
    """A footprint's (x, y, rot) in either file form (kicad.fp_at): 10.0's
    (at ...) or 10.99's (transform ...). Imported late: kicad imports this module."""
    from .kicad import fp_at
    return fp_at(fp)


COPPER = ("segment", "arc", "via")


def _load(path: Path) -> list:
    return sx.parse(path.read_text(encoding="utf-8"))[0]


def _prop(node: list, key: str) -> str:
    for c in node:
        if isinstance(c, list) and c and c[0] == "property" and len(c) > 2 and str(c[1]) == key:
            return str(c[2])
    return ""


def _fps(doc: list) -> dict[str, list]:
    return {_prop(n, "Reference"): n for n in doc if isinstance(n, list) and n and n[0] == "footprint"}


def _pads(fp: list) -> list[list]:
    return [p for p in fp if isinstance(p, list) and p and p[0] == "pad" and str(p[1])]


def _table(doc: list) -> dict[int, str]:
    """The board's own net table, empty on a file KiCad 10 saved (nets by name)."""
    return {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}


def _net(node: list, table: dict[int, str]) -> str:
    n = sx.get(node, "net")
    if n is None or len(n) < 2:
        return ""
    if len(n) > 2:
        return str(n[2])
    return str(n[1]) if isinstance(n[1], Str) else table.get(int(n[1]), "")


def _at(fp: list) -> tuple[float, float, float]:
    x, y, r = _fp_at(fp)
    return x, y, r


def _page(x: float, y: float, rot: float, lx: float, ly: float) -> tuple[float, float]:
    """A point in a footprint's own frame onto the page (KiCad's Y down,
    rotation counter-clockwise on screen), as pcb.kicad.load places pads."""
    a = math.radians(rot)
    return x + lx * math.cos(a) + ly * math.sin(a), y - lx * math.sin(a) + ly * math.cos(a)


def pair(copy_refs: list[str], copy_lcsc: dict[str, str], block_parts: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """copy ref -> block ref, by order; a pair whose LCSC ids differ is kept
    and named (a part swapped on purpose, the test board's J30)."""
    brefs = list(block_parts)
    if len(copy_refs) != len(brefs):
        raise SystemExit(f"the copy has {len(copy_refs)} parts ({' '.join(copy_refs)}), the block {len(brefs)} ({' '.join(brefs)})")
    out = dict(zip(copy_refs, brefs))
    notes = [f"{c} is {copy_lcsc.get(c) or '?'} where the block's {b} is {block_parts[b]}"
             for c, b in out.items() if copy_lcsc.get(c) != block_parts[b]]
    return out, notes


def harvest(donor: Path, refs: list[str], ref_map: dict[str, str], block_nets: dict[tuple[str, str], str],
            block_paths: dict[str, str], block_footprints: dict[str, str], sheet_name: str, out: Path) -> list[str]:
    """The donor's copy of a block, cut from `donor`, renamed to the block
    and written to `out`. `block_nets` is (block ref, pad) -> net from the
    block's own netlist, `block_paths` its symbol uuids, `block_footprints`
    its footprint per ref. Returns notes; refuses by SystemExit."""
    from sch import kicad_cut
    work = Path(tempfile.mkdtemp()) / donor.name
    shutil.copy2(donor, work)
    notes = kicad_cut.cut_board(work, refs)
    if any("REFUSED" in n for n in notes):
        raise SystemExit("harvest refused: " + "; ".join(notes))
    doc = _load(work)
    table = _table(doc)
    fps = _fps(doc)
    net_map: dict[str, str] = {}
    for dref in refs:
        fp, bref = fps[dref], ref_map[dref]
        if str(fp[1]) != block_footprints.get(bref, str(fp[1])):
            raise SystemExit(f"{dref} is {fp[1]} on {donor.name}; the block draws {bref} with {block_footprints[bref]}")
        for p in _pads(fp):
            dn, bn = _net(p, table), block_nets.get((bref, str(p[1])), "")
            if dn and bn and net_map.setdefault(dn, bn) != bn:
                raise SystemExit(f"{dref}.{p[1]}: {dn} is {net_map[dn]} on another pad and {bn} on this one")
    for dref in refs:
        fp, bref = fps[dref], ref_map[dref]
        for c in fp:
            if not (isinstance(c, list) and c):
                continue
            if (c[0] == "property" and len(c) > 2 and str(c[1]) == "Reference") or (c[0] == "fp_text" and len(c) > 2 and str(c[1]) == "reference"):
                c[2] = Str(bref)
            elif c[0] == "path" and bref in block_paths:
                c[1] = Str(f"/{block_paths[bref]}")
            elif c[0] == "sheetfile":
                c[1] = Str(sheet_name)
    renamed, dropped = 0, []
    keep = []
    for n in doc:
        if isinstance(n, list) and n and n[0] in COPPER:
            name = _net(n, table)
            if name not in net_map:
                dropped.append(name)
                continue
        keep.append(n)
    doc[:] = keep

    def rename(node):
        nonlocal renamed
        if not isinstance(node, list) or not node:
            return
        if node[0] == "net" and len(node) > 1:
            if len(node) > 2 and str(node[2]) in net_map:
                node[2] = Str(net_map[str(node[2])]); renamed += 1
            elif len(node) == 2 and isinstance(node[1], Str) and str(node[1]) in net_map:
                node[1] = Str(net_map[str(node[1])]); renamed += 1
            return
        for c in node:
            rename(c)
    rename(doc)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    notes.append(f"renamed: {len(refs)} part(s) to the block's refs, {len(net_map)} net(s) to its names"
                 + (f"; {len(dropped)} copper item(s) on nets no block pad has, dropped" if dropped else ""))
    return notes


def stamp(board: Path, ref_map: dict[str, str], block_board: Path, strict: bool = True,
          anchor: str | None = None, move_parts: bool = True) -> list[str]:
    """The block's arrangement and copper onto `board`'s copy, in place.
    `ref_map` is board ref -> block ref. `strict` refuses a block net whose
    pads land on two of the board's nets; otherwise that net's copper is
    left off and named, and a pad with no net here counts as another net.
    `anchor` names the part the copper turns about (default the largest of
    the block's footprint); `move_parts=False` lays the copper only, the parts
    where they stand (stamp by put lines placed them first)."""
    from . import kicad
    bdoc, tdoc = _load(block_board), _load(board)
    bf, tf = _fps(bdoc), _fps(tdoc)
    missing = [t for t in ref_map if t not in tf] + [b for b in ref_map.values() if b not in bf]
    if missing:
        raise SystemExit(f"not on the boards: {' '.join(missing)}")
    btable, ttable = _table(bdoc), _table(tdoc)
    same = [t for t, b in ref_map.items() if str(tf[t][1]) == str(bf[b][1])]
    if not same:
        raise SystemExit("no part of the copy has the block's footprint to anchor on: "
                         "the saved layout does not fit these parts; pcb propose BOARD --block NAME places a block from the circuit file's near lines")
    if anchor is None or anchor not in same:
        anchor = max(same, key=lambda t: len(_pads(tf[t])))
    xb, yb, rb = _at(bf[ref_map[anchor]])
    xt, yt, rt = _at(tf[anchor])
    d = rt - rb

    def P(x: float, y: float) -> tuple[float, float]:
        # a point of the block's board, turned d about the block's anchor and set on the copy's
        return _page(xt, yt, d, x - xb, y - yb)

    net_map: dict[str, str] = {}
    lands: dict[str, dict[str, list[str]]] = {}          # block net -> board net -> the pads that say so
    for t, b in ref_map.items():
        tnets = {str(p[1]): _net(p, ttable) for p in _pads(tf[t])}
        for p in _pads(bf[b]):
            bn, tn = _net(p, btable), tnets.get(str(p[1]), "")
            if not bn or bn.startswith("unconnected-"):
                continue
            if strict:
                if tn and net_map.setdefault(bn, tn) != tn:
                    raise SystemExit(f"{t}.{p[1]}: the block's {bn} is {net_map[bn]} on another pad and {tn} on this one")
                continue
            lands.setdefault(bn, {}).setdefault(tn, []).append(f"{t}.{p[1]}")
    split = []
    for bn, by in lands.items():
        if len(by) == 1 and "" not in by:
            net_map[bn] = next(iter(by))
        else:
            split.append(f"{bn} left off, its pads land on more than one net here: "
                         + "; ".join(f"{' '.join(ps)} on {tn or 'no net'}" for tn, ps in sorted(by.items())))
    # the board frame put prints (Y up), not KiCad's page Y
    notes = [f"anchor: {anchor} stays at ({xt:g}, {-yt + 0.0:g}) {rt:g} deg; the block turned {d % 360:g} deg about it"]
    notes += split
    for t, b in ref_map.items():
        if t == anchor or not move_parts:
            continue
        bx, by, br = _at(bf[b])
        x, y = P(bx, by)
        rot = (br + d) % 360
        if str(tf[t][1]) == str(bf[b][1]):
            kicad._turn(tf[t], x, y, rot)
            continue
        target = {n: P(*_page(bx, by, br, lx, ly)) for n, (lx, ly) in kicad._local_pads(bf[b]).items()}
        best = min((kicad._fit(kicad._local_pads(tf[t]), target, (rot + q) % 360) + ((rot + q) % 360,) for q in (0, 90, 180, 270)),
                   key=lambda f: f[2])
        kicad._turn(tf[t], best[0], best[1], best[3])
        notes.append(f"{t}: {tf[t][1]} is not the block's {bf[b][1]}; placed by its pads at {best[3]:g} deg, "
                     f"worst pad {best[2]:.2f} mm off where the block's lands")
    ids = {v: k for k, v in ttable.items()}
    new, new_of, skipped = [], {}, 0
    for n in bdoc:
        if not (isinstance(n, list) and n and n[0] in COPPER):
            continue
        tn = net_map.get(_net(n, btable))
        if tn is None or (ttable and tn not in ids):
            skipped += 1
            continue
        c = copy.deepcopy(n)
        for key in ("start", "mid", "end", "at"):
            node = sx.get(c, key)
            if node is not None:
                x, y = P(float(node[1]), float(node[2]))
                node[1:3] = nm_xy(x, y)
        nn = sx.get(c, "net")
        nn[1:] = [ids[tn]] if ttable else [Str(tn)]
        u = sx.get(c, "uuid")
        if u is not None:
            u[1] = Str(str(uuid.uuid4()))
        new.append(c)
        new_of[id(n)] = (n, c, _net(n, btable))
    # a copied end on a block pad goes on the copy's pad: a part placed by its pads lands off the block's spot
    back = {b: t for t, b in ref_map.items()}

    def place(row, x, y):
        t = back.get(row[0])
        got = _moved_end(bf[row[0]], tf[t], row[1], x, y) if t else None
        return (got, f"{t}.{row[1]}") if got else None
    ends, lost = _ends_on(new_of, _pad_rows(bf, btable, set(back)), place)
    if lost:
        # a track end on a pad the copy's part does not have: that part is not the block's (the vertical USB-C
        # against the library's horizontal one, Micro J); laid anyway, its copper shorts the copy's pads
        pads = sorted({str(p) for p in lost})
        parts = sorted({back.get(str(p).split(".")[0], str(p).split(".")[0]) for p in lost})
        raise SystemExit(f"nothing written: {len(lost)} track end(s) on the block's {' '.join(pads)} have no pad of that "
                         f"number on the copy's {' '.join(parts)}, whose footprint is not the block's. The library board "
                         f"is drawn with another {' '.join(parts)}: route this block by ~/tools/pcb/docs/routing.md, or harvest a board "
                         f"from a design that routed this part")
    notes += snap(new, ends)
    widths = sorted({float(sx.get(n, "width")[1]) for n in new if n[0] == "segment" and sx.get(n, "width")})
    if widths:
        notes.append("the block's tracks come at their own widths, " + ", ".join(f"{w:g}" for w in widths)
                     + " mm, under its own rules: pcb drc names what the board's rules refuse")
    had = sum(1 for n in tdoc if isinstance(n, list) and n and n[0] in COPPER and _net(n, ttable) in set(net_map.values())
              and not n[0] == "via")
    last = max((i for i, n in enumerate(tdoc) if isinstance(n, list) and n and n[0] in ("footprint",) + COPPER), default=len(tdoc) - 1)
    tdoc[last + 1:last + 1] = new
    board.write_text(dump(tdoc) + "\n", encoding="utf-8")
    notes.append((f"placed {len(ref_map) - 1} part(s) around {anchor}; " if move_parts else f"copper turned about {anchor}, the parts where they stand; ") + f"laid {len(new)} track(s) and via(s)"
                 + (f"; {skipped} on nets the copy does not have, left off" if skipped else "")
                 + (f"; the board already had {had} track(s) on these nets, left where they were" if had else ""))
    return notes


def stamp_board(board: Path, donor: Path, ref_map: dict[str, str]) -> list[str]:
    """Any routed board's arrangement and copper for the parts `ref_map`
    names (board ref -> donor ref) onto `board`, in place: the donor is cut
    to those parts first, as harvest cuts, then stamped without `strict`."""
    from sch import kicad_cut
    work = Path(tempfile.mkdtemp()) / donor.name
    shutil.copy2(donor, work)
    try:
        cut = kicad_cut.cut_board(work, list(ref_map.values()))
    except ValueError as e:
        raise SystemExit(str(e))
    return [f"donor {n}" for n in cut] + stamp(board, ref_map, work, strict=False)


# -- pad ends: a copied track that sat on a donor pad lands on the matching pad

def _unpage(x: float, y: float, rot: float, px: float, py: float) -> tuple[float, float]:
    """_page's inverse: a page point into a footprint's own frame."""
    a = math.radians(rot)
    dx, dy = px - x, py - y
    return dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a)


def _pad_rows(fps: dict[str, list], table: dict[int, str], refs=None) -> list[tuple]:
    """(ref, pad, net, page x, page y, page angle, half w, half h, copper layers)
    for every pad of `refs` (all when None)."""
    rows = []
    for ref, fp in fps.items():
        if refs is not None and ref not in refs:
            continue
        fx, fy, fr = _at(fp)
        for p in _pads(fp):
            at = sx.floats(p, "at", 3)
            size = sx.floats(p, "size", 2)
            lay = sx.get(p, "layers")
            if not at or not size:
                continue
            px, py = _page(fx, fy, fr, at[0], at[1])
            rows.append((ref, str(p[1]), _net(p, table), px, py, at[2] if len(at) > 2 else fr,
                         size[0] / 2, size[1] / 2, [str(v) for v in (lay[1:] if lay else [])]))
    return rows


def _pad_under(rows: list[tuple], x: float, y: float, layer: str, net: str):
    """The pad on `net` whose copper on `layer` covers (x, y), or None."""
    for r in rows:
        ref, num, pnet, px, py, pa, hw, hh, lays = r
        if pnet != net or not (layer in lays or "*.Cu" in lays):
            continue
        lx, ly = _unpage(px, py, pa, x, y)
        if abs(lx) <= hw + 1e-4 and abs(ly) <= hh + 1e-4:
            return r
    return None


def _moved_end(dfp: list, tfp: list, pad: str, x: float, y: float) -> tuple[float, float] | None:
    """Where a track end at (x, y) on the donor part's `pad` lands on the
    target part's pad of the same number: the same spot in the pad."""
    from . import kicad
    dl, tl = kicad._local_pads(dfp), kicad._local_pads(tfp)
    if pad not in dl or pad not in tl:
        return None
    dx, dy, dr = _at(dfp)
    tx, ty, tr = _at(tfp)
    lx, ly = _unpage(dx, dy, dr, x, y)
    return _page(tx, ty, tr, lx - dl[pad][0] + tl[pad][0], ly - dl[pad][1] + tl[pad][1])


def _xy(node: list, key: str) -> tuple[float, float]:
    n = sx.get(node, key)
    return float(n[1]), float(n[2])


def _set(node: list, key: str, x: float, y: float) -> None:
    sx.get(node, key)[1:3] = nm_xy(x, y)


def _cross(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[1] - a[1] * b[0]


def snap(new: list[list], ends: list[tuple[list, str, tuple[float, float], str]]) -> list[str]:
    """Put each copied segment end on its pad. `ends` is (segment, "start"
    or "end", where the matching pad puts it, the pad's name). The
    segment keeps its direction: its other end slides along the one
    segment it joins there, which keeps its own. A joint with a via, a
    branch, or a slide that would fold the neighbour back moves the pad
    end alone and says so."""
    notes, dust = [], 0
    segs = [n for n in new if n[0] == "segment"]
    vias = [n for n in new if n[0] == "via"]
    near = lambda p, q: math.hypot(p[0] - q[0], p[1] - q[1]) < 1e-3
    for s0, key, want, name in ends:
        cur = _xy(s0, key)
        dx, dy = want[0] - cur[0], want[1] - cur[1]
        miss = math.hypot(dx, dy)
        if miss < 1e-4:
            continue
        other = "end" if key == "start" else "start"
        J = _xy(s0, other)
        lay, net = str(sx.get(s0, "layer")[1]), sx.get(s0, "net")[1:]
        at_j = [(s, k) for s in segs if s is not s0 and str(sx.get(s, "layer")[1]) == lay and sx.get(s, "net")[1:] == net
                for k in ("start", "end") if near(_xy(s, k), J)]
        via = any(near(_xy(v, "at"), J) for v in vias if sx.get(v, "net")[1:] == net)
        how = None
        if len(at_j) == 1 and not via:
            s1, k1 = at_j[0]
            K = _xy(s1, "end" if k1 == "start" else "start")
            d0 = (J[0] - cur[0], J[1] - cur[1])
            d1 = (K[0] - J[0], K[1] - J[1])
            den = _cross(d1, d0)
            if abs(den) > 1e-9:
                t = _cross((dx, dy), d0) / den
                Jn = (J[0] + t * d1[0], J[1] + t * d1[1])
                if t < 1 - 1e-6 and (Jn[0] - want[0]) * d0[0] + (Jn[1] - want[1]) * d0[1] > 0:
                    _set(s0, key, *want); _set(s0, other, *Jn); _set(s1, k1, *Jn)
                    how = f"the joint slid {abs(t) * math.hypot(*d1):.3f} mm along the next segment, both angles kept"
        if how is None:
            _set(s0, key, *want)
            how = ("the pad end moved alone: " + ("a via at the joint" if via else
                   "no segment beyond it" if not at_j else f"{len(at_j)} segments meet at the joint" if len(at_j) > 1
                   else "the next segment runs the same way or is too short to take it") + "; the segment turned")
        if miss < 0.005 and how.startswith("the joint slid"):
            dust += 1                                 # rounding in the turn, not a part off its spot
        else:
            notes.append(f"{name}: {net[-1]} end {miss:.3f} mm off, put on the pad; {how}")
    if dust:
        notes.append(f"{dust} end(s) under 0.005 mm off their pads, put on them")
    return notes


def _ends_on(new_of: dict[int, list], rows: list[tuple], place) -> list[tuple]:
    """The snap list for copied segments: `new_of` maps id(donor segment)
    -> (donor segment, its copy); `place(row, x, y)` says where a donor
    end on that donor pad row goes, or None when there is no matching pad."""
    ends, lost = [], []
    for dseg, cseg, dnet in new_of.values():
        if dseg[0] != "segment":
            continue
        lay = str(sx.get(dseg, "layer")[1])
        for key in ("start", "end"):
            x, y = _xy(dseg, key)
            r = _pad_under(rows, x, y, lay, dnet)
            if r is None:
                continue
            got = place(r, x, y)
            if got is None:
                lost.append(f"{r[0]}.{r[1]}")
                continue
            ends.append((cseg, key, got[0], got[1]))
    return ends, lost


def siblings(board: Path, blocks: dict[str, list[str]], donor: str, targets: list[str],
             nets: list[str] | None = None) -> tuple[list[str], list[str]]:
    """One placed block's copper copied onto its siblings on the same board,
    in place. Parts pair by footprint and by where each sits about the
    block's chip; nets pair through their pads. A copied end on a pad lands
    on the matching pad (snap), so a sibling whose connector sits on its
    own pitch still gets its leads on the pins. Returns the notes and each
    sibling's chip."""
    doc = _load(board)
    table, fps = _table(doc), _fps(doc)
    ids = {v: k for k, v in table.items()}
    for n in [donor] + targets:
        if n not in blocks:
            raise SystemExit(f"no block {n} on this board (build/pcb/blocks.json, or a KiCad group): {' '.join(sorted(blocks))}")
    drefs = [r for r in blocks[donor] if r in fps]
    danchor = max(drefs, key=lambda r: len(_pads(fps[r])))
    rows = _pad_rows(fps, table)
    dcopper = [n for n in doc if isinstance(n, list) and n and n[0] in COPPER]
    notes, chips = [], []
    for tname in targets:
        trefs = [r for r in blocks[tname] if r in fps]
        cands = [r for r in trefs if str(fps[r][1]) == str(fps[danchor][1])]
        if not cands:
            raise SystemExit(f"{tname} has no {fps[danchor][1]} to pair with {danchor}")
        tanchor = max(cands, key=lambda r: len(_pads(fps[r])))
        chips.append(tanchor)
        xb, yb, rb = _at(fps[danchor])
        xt, yt, rt = _at(fps[tanchor])
        d = rt - rb
        P = lambda x, y: _page(xt, yt, d, x - xb, y - yb)
        # parts: the same footprint, nearest where the donor's would land
        pairs, free, worst = {danchor: tanchor}, [r for r in trefs if r != tanchor], (0.0, "")
        for r in drefs:
            if r == danchor:
                continue
            want = P(*_at(fps[r])[:2])
            same = [t for t in free if str(fps[t][1]) == str(fps[r][1])]
            if not same:
                notes.append(f"{tname}: nothing pairs with {r} ({fps[r][1]}); its copper goes as translated")
                continue
            t = min(same, key=lambda t: math.hypot(_at(fps[t])[0] - want[0], _at(fps[t])[1] - want[1]))
            free.remove(t)
            pairs[r] = t
            off = math.hypot(_at(fps[t])[0] - want[0], _at(fps[t])[1] - want[1])
            if off > worst[0]:
                worst = (off, t)
        # nets: through the paired pads; one the blocks share is not the block's to copy
        lands: dict[str, set[str]] = {}
        for r, t in pairs.items():
            tn = {str(p[1]): _net(p, table) for p in _pads(fps[t])}
            for p in _pads(fps[r]):
                dn = _net(p, table)
                if dn and not dn.startswith("unconnected-") and tn.get(str(p[1])):
                    lands.setdefault(dn, set()).add(tn[str(p[1])])
        net_map = {dn: next(iter(ts)) for dn, ts in lands.items() if len(ts) == 1 and next(iter(ts)) != dn}
        split = sorted(dn for dn, ts in lands.items() if len(ts) > 1)
        if nets:
            bad = [n for n in nets if n not in net_map]
            if bad:
                raise SystemExit(f"--net {','.join(bad)}: not a net of {donor}'s own that pairs with one of {tname}'s "
                                 f"({' '.join(sorted(net_map)) or 'none'})")
            net_map = {n: net_map[n] for n in nets}
        # a net the sibling has copper on already is its own work, left alone unless --net names it
        routed = {_net(n, table) for n in doc if isinstance(n, list) and n and n[0] in COPPER}
        own = sorted(tn for dn, tn in net_map.items() if tn in routed)
        if not nets:
            net_map = {dn: tn for dn, tn in net_map.items() if tn not in routed}
        # copy, skipping a piece the sibling already has
        have = {(n[0], _net(n, table), tuple(sorted(tuple(round(v, 3) for v in _xy(n, k)) for k in ("start", "end", "at") if sx.get(n, k) is not None)),
                 str((sx.get(n, "layer") or [0, ""])[1])) for n in doc if isinstance(n, list) and n and n[0] in COPPER}
        new, new_of, dup = [], {}, 0
        for n in dcopper:
            dn = _net(n, table)
            tn = net_map.get(dn)
            if tn is None or (table and tn not in ids):
                continue
            c = copy.deepcopy(n)
            for key in ("start", "mid", "end", "at"):
                node = sx.get(c, key)
                if node is not None:
                    x, y = P(float(node[1]), float(node[2]))
                    node[1:3] = nm_xy(x, y)
            nn = sx.get(c, "net")
            nn[1:] = [ids[tn]] if table else [Str(tn)]
            u = sx.get(c, "uuid")
            if u is not None:
                u[1] = Str(str(uuid.uuid4()))
            new.append(c)
            new_of[id(n)] = (n, c, dn)

        def place(row, x, y):
            ref, num, dnet = row[0], row[1], row[2]
            if ref in pairs:
                got = _moved_end(fps[ref], fps[pairs[ref]], num, x, y)
                return (got, f"{pairs[ref]}.{num}") if got else None
            # a part outside the block: the pad of the same number on a part of the same footprint, on the paired net
            tn, px = net_map.get(dnet), P(x, y)
            best = [(math.hypot(r[3] - px[0], r[4] - px[1]), r) for r in rows
                    if r[2] == tn and r[1] == num and str(fps[r[0]][1]) == str(fps[ref][1])]
            if not best:
                return None
            r = min(best, key=lambda b: b[0])[1]
            got = _moved_end(fps[ref], fps[r[0]], num, x, y)
            return (got, f"{r[0]}.{num}") if got else None

        ends, lost = _ends_on(new_of, rows, place)
        moved = snap(new, ends)
        kept = []
        for c in new:
            k = (c[0], _net(c, table), tuple(sorted(tuple(round(v, 3) for v in _xy(c, key)) for key in ("start", "end", "at") if sx.get(c, key) is not None)),
                 str((sx.get(c, "layer") or [0, ""])[1]))
            if k in have:
                dup += 1
            else:
                kept.append(c)
        last = max((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] in ("footprint",) + COPPER), default=len(doc) - 1)
        doc[last + 1:last + 1] = kept
        per = {}
        for c in kept:
            per[_net(c, table)] = per.get(_net(c, table), 0) + 1
        notes.append(f"{tname}: {donor}'s {danchor} is {tanchor}, turned {d % 360:g} deg; {len(pairs)} part(s) paired"
                     + (f", worst {worst[0]:.3f} mm off the donor's arrangement ({worst[1]})" if worst[0] > 1e-3 else ""))
        notes.append(f"{tname}: laid {len(kept)} track(s) and via(s): " + (", ".join(f"{n} {k}" for n, k in sorted(per.items())) or "none")
                     + (f"; {dup} already there, left" if dup else ""))
        notes += [f"{tname}: {m}" for m in moved]
        notes += [f"{tname}: an end on {p} has no matching pad here; left as translated" for p in lost]
        if split:
            notes.append(f"{tname}: left off, pads land on more than one net: {' '.join(split)}")
        shared = sorted(dn for dn, ts in lands.items() if ts == {dn})
        if own and not nets:
            notes.append(f"{tname}: copper there already, left alone (--net copies onto it anyway): {' '.join(own)}")
        if shared and not nets:
            notes.append(f"{tname}: nets the blocks share, not copied: {' '.join(shared)}")
    board.write_text(dump(doc) + "\n", encoding="utf-8")
    return notes, chips
