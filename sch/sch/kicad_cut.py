# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""One block's parts out of a KiCad sheet and board, keeping the
drawing: the group's symbols, the wires among them, their labels and
power symbols stay where a person put them, and everything else goes.

    sch pluck node board.kicad_sch J1 R1 R2 U2 D1 -o ~/tools/library/blocks/usb-c-esd

The cut is subtraction, not a redraw: the file is someone's KiCad
geometry and the only safe edit is to drop nodes. What
stays is decided by connectivity, not by name: a wire is kept when its
run reaches a pin of the group, so the GND wire that served the MCU
goes and the GND wire under the connector stays. A net that also had
pins outside the group is the block's boundary, and the report names
it -- that is the terminal list the card wants.

The board's copper is kept by the same rule and one more: a trace is
kept when the flood from the group's pads reaches it, and the whole
cut is refused when any kept trace ends on a pad the board gives to
another net. Copper that lands on the wrong pad is what a bad CAD
round trip leaves behind, and a library block is the last place to
carry it. The footprints are copied either way, so a block whose
copper is refused still places its parts where they were placed once.

A footprint's pads turn by MINUS its angle: KiCad's Y is down and its
angle is counterclockwise on the screen, so the plain rotation matrix
mirrors every multi-row package about its own centre line, exactly
where a two-pad passive shows nothing wrong. Measured against node board:
the wrong sign puts 15 of 35 trace ends on a pad of another net
and the right one puts none.
"""
from __future__ import annotations

import math
from pathlib import Path

from . import sexpr
from .design_block import _top_level
from .sexpr import dump

TOL = 0.02          # mm: two sheet points that are the same point
PAD = 0.05          # mm: how far outside a pad a trace end may land


def _ref(node: list) -> str:
    for p in sexpr.find(node, "property"):
        if len(p) > 2 and str(p[1]) == "Reference":
            return str(p[2])
    return ""


def _same(a, b, tol=TOL) -> bool:
    return abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol


def _pts(node: list) -> list[tuple[float, float]]:
    return [(float(p[1]), float(p[2])) for p in sexpr.find(sexpr.get(node, "pts") or [], "xy")]


def _on(p, a, b) -> bool:
    """p lies on the segment a-b, ends included."""
    if p[0] < min(a[0], b[0]) - TOL or p[0] > max(a[0], b[0]) + TOL: return False
    if p[1] < min(a[1], b[1]) - TOL or p[1] > max(a[1], b[1]) + TOL: return False
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    return abs(cross) < TOL * max(1.0, abs(b[0] - a[0]) + abs(b[1] - a[1]))


def cut_sheet(path: Path, keep: list[str], title: str = "", block: str = "") -> list[str]:
    """Everything but `keep` off the sheet, in place. Returns the notes:
    the terminals it left, then what was dropped. `title` renames the
    sheet: a fragment that still says node board in its title block is a
    fragment someone will file under the design it came out of.
    `block` puts every kept part in one block. The parts arrive wearing
    the blocks of the design they came out of -- a USB-C front end whose
    diode still says POWER -- and a pull reads those back and splits the
    library block in two, every time."""
    from .kicad_in import contents
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0]
    c = contents(path)
    on_sheet = {s.ref for s in c.symbols}
    missing = [r for r in keep if r not in on_sheet]
    if missing:
        raise ValueError(f"not on {path.name}: {', '.join(missing)}")
    group = set(keep)
    # contents() keeps Y up; the file is Y down
    mine = {(r, n): (x, -y) for (r, n), (x, y) in c.pin_tips.items() if r in group}

    wires = [n for n in top if isinstance(n, list) and n and n[0] == "wire"]
    runs = [_pts(w) for w in wires]
    junctions = [tuple(sexpr.floats(n, "at", 2)) for n in top if isinstance(n, list) and n and n[0] == "junction"]

    # a run is kept when it reaches a pin of the group. Two runs join at a
    # shared end, or where one ends on the other with a junction drawn.
    def joined(a: list, b: list) -> bool:
        if any(_same(p, q) for p in (a[0], a[-1]) for q in (b[0], b[-1])):
            return True
        for p in (a[0], a[-1], b[0], b[-1]):
            if not any(_same(p, j) for j in junctions):
                continue
            if any(_on(p, a[i], a[i + 1]) for i in range(len(a) - 1)) and \
               any(_on(p, b[i], b[i + 1]) for i in range(len(b) - 1)):
                return True
        return False

    live = {i for i, r in enumerate(runs) if any(_same(p, t) for p in r for t in mine.values())}
    grew = True
    while grew:
        grew = False
        for i, r in enumerate(runs):
            if i in live:
                continue
            if any(joined(r, runs[j]) for j in live):
                live.add(i); grew = True

    kept_pts = [p for i in live for p in runs[i]] + list(mine.values())

    def held(pt) -> bool:
        if any(_same(pt, p) for p in kept_pts):
            return True
        return any(_on(pt, runs[i][k], runs[i][k + 1]) for i in live for k in range(len(runs[i]) - 1))

    out, dropped = [], {"symbol": 0, "wire": 0, "label": 0, "junction": 0, "other": 0}
    wire_i = 0
    for node in top:
        if not isinstance(node, list) or not node:
            out.append(node); continue
        head = node[0]
        if head == "symbol":
            ref = _ref(node)
            if ref in group:
                if block:
                    for pr in sexpr.find(node, "property"):
                        if len(pr) > 2 and str(pr[1]) == "Block":
                            pr[2] = sexpr.Str(block)
                out.append(node); continue
            if ref.startswith(("#PWR", "#FLG")):        # a rail symbol or a PWR_FLAG: keep it if it stands on kept copper
                at = sexpr.floats(node, "at", 3) or (*sexpr.floats(node, "at", 2), 0.0)
                if held((at[0], at[1])):
                    out.append(node)
                else:
                    dropped["symbol"] += 1
                continue
            dropped["symbol"] += 1
            continue
        if head == "wire":
            k = wire_i; wire_i += 1
            if k in live:
                out.append(node)
            else:
                dropped["wire"] += 1
            continue
        if head in ("label", "global_label", "hierarchical_label", "no_connect"):
            at = tuple(sexpr.floats(node, "at", 2))
            if head == "no_connect":
                keep_it = any(_same(at, p) for p in mine.values())
            else:
                keep_it = held(at)
            if keep_it:
                out.append(node)
            else:
                dropped["label"] += 1
            continue
        if head == "junction":
            at = tuple(sexpr.floats(node, "at", 2))
            if held(at):
                out.append(node)
            else:
                dropped["junction"] += 1
            continue
        if head in ("text", "text_box", "rectangle", "polyline", "bus", "bus_entry"):
            dropped["other"] += 1
            continue
        out.append(node)
    top[:] = out
    if title:
        tb = sexpr.get(top, "title_block")
        if tb is None:
            tb = ["title_block"]; top.insert(3, tb)
        t = sexpr.get(tb, "title")
        if t is None:
            tb.append(["title", sexpr.Str(title)])
        else:
            t[1] = sexpr.Str(title)

    # what the block's own pins now reach: a pin with no wire on it is a
    # terminal the placer will have to wire, and the report says so
    ends = [p for i in live for p in runs[i]]
    bare = [f"{r}.{n}" for (r, n), pt in sorted(mine.items())
            if not any(_same(pt, p) for p in ends)
            and not any(_on(pt, runs[i][k], runs[i][k + 1]) for i in live for k in range(len(runs[i]) - 1))]
    labels = sorted({str(n[1]) for n in top if isinstance(n, list) and n and n[0] in ("label", "global_label")})
    path.write_text(dump(doc[0]) + "\n", encoding="utf-8")
    _parts_lock(path)
    notes = [f"sheet: {len(group)} part(s) kept, {dropped['symbol']} symbol(s), {dropped['wire']} wire(s), "
             f"{dropped['label']} label(s) and {dropped['junction']} junction(s) dropped"]
    if labels:
        notes.append("terminals (the labels still on the sheet): " + ", ".join(labels))
    if bare:
        notes.append("pins with no wire on them: " + ", ".join(bare))
    return notes


SHAPE = {"in": "input", "out": "output", "inout": "bidirectional"}


def ports_from_labels(path: Path, terminals: dict[str, tuple[str, str]]) -> list[str]:
    """A sheet's plain labels on the block's terminals, made into the
    ports the tool draws: a global label carrying the flag's direction
    as its shape and the caption as a hidden Note, which is what
    `kicad_out` writes and what a pull reads back. A hand-drawn or
    pulled sheet has neither -- node board's terminals are text on a wire end,
    so a block cut out of it arrives with no direction on any terminal
    and KiCad's own arrows say nothing.

    Only what a `flag` line names, and never a power net: a rail is
    written as its symbol, and a global label on GND would be a second
    way of saying what the symbol already says. Nothing moves -- the
    label's own point and rotation are kept, so the port stands where
    the label stood."""
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0]
    done: list[str] = []
    for node in top:
        if not isinstance(node, list) or not node or node[0] not in ("label", "global_label"):
            continue
        net = str(node[1])
        if net not in terminals:
            continue
        kind, caption = terminals[net]
        shape = SHAPE.get(kind, "passive")
        was = node[0]
        node[0] = "global_label"
        # run again after a caption or a direction changes: the port that
        # is already there takes the new one rather than a second port
        # standing on the same point
        node[:] = [n for n in node if not (isinstance(n, list) and n and (
            n[0] == "shape" or (n[0] == "property" and len(n) > 1 and str(n[1]) == "Note")))]
        # a label is justified left-or-right AND bottom: its text sits
        # above the point it marks. A port is justified left or right
        # only, and KiCad hangs the whole tag body off the anchor when a
        # vertical token survives -- the ports stand off their wires and
        # the tag of one row overlaps the next (with a
        # picture). kicad_out writes `justify jst`; so does this.
        eff = sexpr.get(node, "effects")
        just = sexpr.get(eff, "justify") if eff is not None else None
        if just is not None:
            just[:] = [just[0]] + [t for t in just[1:] if str(t) in ("left", "right")]
        node.insert(2, ["shape", shape])
        if caption:
            node.insert(3, ["property", sexpr.Str("Note"), sexpr.Str(caption), ["at", 0, 0, 0],
                            ["effects", ["font", ["size", 1.27, 1.27]], ["hide", "yes"]]])
        done.append(f"{net} ({shape})" if was == "label" else f"{net} ({shape}, already a port)")
    if done:
        path.write_text(dump(doc[0]) + "\n", encoding="utf-8")
        _parts_lock(path)
    left = sorted({str(n[1]) for n in top if isinstance(n, list) and n and n[0] == "label"})
    notes = [f"ports: {len(done)} label(s) made into ports: " + ", ".join(sorted(set(done)))] if done else \
            ["ports: no label named by a flag line; nothing to make into a port"]
    if left:
        notes.append("still plain labels (no flag line, or a rail drawn as its symbol): " + ", ".join(left))
    return notes


BOTH = frozenset(("F.Cu", "B.Cu"))


def _copper(node) -> frozenset:
    """The copper layers a pad, track or via is on. A pad lists its layers
    (`*.Cu` for a through-hole one), a track names one, a via spans both."""
    lay = sexpr.get(node, "layers")
    if lay is not None:
        names = [str(v) for v in lay[1:]]
        return BOTH if "*.Cu" in names else (frozenset(n for n in names if n.endswith(".Cu")) or BOTH)
    one = sexpr.get(node, "layer")
    return frozenset((str(one[1]),)) if one is not None else BOTH


def _pads(text: str) -> dict[str, list[tuple[str, str, float, float, float, float, float, frozenset]]]:
    """ref -> [(pad number, net, x, y, w, h, angle, copper layers)] in board
    coordinates. The angle is the pad's own: a rectangular pad on a 0.5 mm
    pitch is only half a pitch wide, and a test that ignores which way it
    lies claims its neighbour too."""
    out: dict[str, list] = {}
    for kind, body in _top_level(text):
        if kind != "footprint":
            continue
        node = sexpr.parse(body)[0]
        ref = _ref(node)
        at = sexpr.floats(node, "at", 3) or (*sexpr.floats(node, "at", 2), 0.0)
        fx, fy, fa = at[0], at[1], at[2]
        a = math.radians(-fa)               # a footprint's angle turns its pads the other way in KiCad's Y-down frame
        cos, sin = math.cos(a), math.sin(a)
        pads = []
        for pad in sexpr.find(node, "pad"):
            lx, ly = sexpr.floats(pad, "at", 2) or (0.0, 0.0)
            w, h = sexpr.floats(pad, "size", 2) or (0.0, 0.0)
            net = sexpr.get(pad, "net")
            pa = (sexpr.floats(pad, "at", 3) or (lx, ly, fa))[2]
            pads.append((str(pad[1]), str(net[-1]) if net else "",
                         fx + lx * cos - ly * sin, fy + lx * sin + ly * cos, w, h, pa, _copper(pad)))
        out[ref] = pads
    return out


def cut_board(path: Path, keep: list[str], copper: bool = True) -> list[str]:
    """Everything but `keep` off the board, in place. Nothing is
    reformatted: whole top-level nodes are kept or dropped, so what
    survives is byte for byte what someone routed."""
    text = path.read_text(encoding="utf-8")
    pads = _pads(text)
    group = set(keep)
    missing = [r for r in keep if r not in pads]
    if missing:
        raise ValueError(f"not on {path.name}: {', '.join(missing)}")
    mine = [(r, *p) for r in group for p in pads[r]]
    theirs = [(r, *p) for r, ps in pads.items() if r not in group for p in ps]

    def hits(pt, pool, lays=BOTH):
        # a pad is hit only on its own copper: the stepper board's STEPPER_A2
        # runs on B.Cu under C2's top-side GND pad, and a flat test refused
        # every track of the hand routing for it
        for ref, num, net, x, y, w, h, pa, cu in pool:
            if not (cu & lays):
                continue
            a = math.radians(pa)
            u, v = pt[0] - x, pt[1] - y
            dx = u * math.cos(a) - v * math.sin(a)
            dy = u * math.sin(a) + v * math.cos(a)
            if abs(dx) <= w / 2 + PAD and abs(dy) <= h / 2 + PAD:
                return (ref, num, net)
        return None

    # the copper, if it is wanted: segments and vias in one graph, kept when
    # the flood from the group's pads reaches them
    tracks: list[tuple[int, tuple, tuple, str, frozenset]] = []       # (index, start, end, net, copper layers)
    nodes: list[tuple[str, str]] = []
    # a track may name its net by number, `(net 5)`, where the pads say
    # `(net 5 "CC1")`: the table turns the number into the pads' name, or
    # no track ever meets a pad (ch32x035g8u6-usb-3v3's board)
    names = {str(sexpr.parse(b)[0][1]): str(sexpr.parse(b)[0][-1])
             for k, b in _top_level(text) if k == "net" and len(sexpr.parse(b)[0]) > 2}

    def net_of(n):
        v = str(sexpr.get(n, "net")[-1])
        return names.get(v, v)

    for i, (kind, body) in enumerate(_top_level(text)):
        if kind in ("segment", "arc"):
            n = sexpr.parse(body)[0]
            s = sexpr.floats(n, "start", 2); e = sexpr.floats(n, "end", 2)
            tracks.append((i, s, e, net_of(n), _copper(n)))
        elif kind == "via":
            n = sexpr.parse(body)[0]
            at = sexpr.floats(n, "at", 2)
            tracks.append((i, at, at, net_of(n), BOTH))
        nodes.append((kind, body))

    live: set[int] = set()
    wrong: list[str] = []
    if copper:
        seed = {i for i, s, e, net, lays in tracks
                if any(hits(p, [m for m in mine if m[2] == net], lays) for p in (s, e))}
        live = set(seed)
        grew = True
        while grew:
            grew = False
            for i, s, e, net, _l in tracks:
                if i in live:
                    continue
                for j, s2, e2, net2, _l2 in tracks:
                    if j in live and net2 == net and any(_same(p, q, 0.01) for p in (s, e) for q in (s2, e2)):
                        live.add(i); grew = True; break
        # a flooded net does not stop at the block: GND reaches the whole
        # board. A track belongs to whichever pads it runs nearest, so the
        # run between two blocks is cut where it changes hands.
        def nearest(pt, pool):
            return min((math.hypot(x - pt[0], y - pt[1]) for _, _, _, x, y, _, _, _, _ in pool), default=float("inf"))
        far = {i for i, s, e, net, _l in tracks if i in live
               and nearest(((s[0] + e[0]) / 2, (s[1] + e[1]) / 2), mine)
               > nearest(((s[0] + e[0]) / 2, (s[1] + e[1]) / 2), theirs)}
        live -= far
        for i, s, e, net, lays in tracks:
            if i not in live:
                continue
            for p in (s, e):
                on = hits(p, mine + theirs, lays)
                if on and on[2] != net:
                    wrong.append(f"{net} ends on {on[0]}.{on[1]}, which the board calls {on[2] or 'nothing'}")
        if wrong:
            live = set()          # all of it or none: copper that lands on the wrong pad is not a library's to keep

    out, dropped = [], {"footprint": 0, "copper": 0, "zone": 0, "group": 0, "graphic": 0}
    for i, (kind, body) in enumerate(nodes):
        if kind == "footprint":
            if _ref(sexpr.parse(body)[0]) in group:
                out.append(body)
            else:
                dropped["footprint"] += 1
            continue
        if kind in ("segment", "arc", "via"):
            if i in live:
                out.append(body)
            else:
                dropped["copper"] += 1
            continue
        if kind == "zone":
            dropped["zone"] += 1; continue
        if kind == "group":
            dropped["group"] += 1; continue
        if kind.startswith("gr_") or kind.startswith("dimension"):
            dropped["graphic"] += 1; continue
        out.append(body)
    path.write_text("".join(out), encoding="utf-8")
    notes = [f"board: {len(group)} footprint(s) kept, {dropped['footprint']} dropped; "
             f"{len(live)} track(s) kept, {dropped['copper']} dropped"
             + (f" ({len(far)} of them nearer another block's pads)" if copper and far else "") + "; "
             f"{dropped['zone']} zone(s), {dropped['group']} group(s), {dropped['graphic']} graphic(s) dropped"]
    if not copper:
        notes.append("copper was not asked for: the block places its footprints and routes nothing")
    if wrong:
        notes.append(f"REFUSED the copper, {len(set(wrong))} trace end(s) on a pad of another net: "
                     + "; ".join(sorted(set(wrong))[:4]))
    return notes


def _parts_lock(sheet) -> None:
    """kicad/parts.lock beside a design's sheet: the parts repo commit, a record."""
    from .parts_repo import stamp
    stamp(sheet.parent)
