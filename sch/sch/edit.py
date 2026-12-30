# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch edit: change a placed drawing by command, on the claims map.

`sch build` writes build/sch/layout.json: every placement and wire,
plus any port the user has pinned. `sch edit` loads it, applies commands,
refuses any that would land on a claimed cell, keeps every wire whose two
ends still hold, routes only the rest, and writes the same outputs build
does. `sch build --rewire` or `--fresh` routes every net again. The file
is the drawing's source from then on; the circuit file is still the netlist.

Commands (grids are 2.54 mm; +y is up):

    move REF DX DY            shift by grids (REF may be R7,R8,J1 or a block name: one rigid group)
    move REF to X Y           place at sheet mm
    put REF X Y [DEG]         move and rotate in one step (what `sch where` prints)
    ... --shove               on move/put: push the parts in the way along their row
                              (never off it; a lane or a pinned port in the way is a refusal)
    rot REF DEG               stand at DEG: 0 | 90 | 180 | 270, counter-clockwise (absolute; at DEG already, nothing to apply)
    turn REF DEG              by DEG from where it stands, counter-clockwise
    flip REF                  mirror left-right
    text REF left|right       which side a part's labels sit, where its pins leave room; a part with no side to
                              switch (a relay) has them stood beside its body
    text REF above|below      its reference and value stacked over or under its body; on a lying two-pin part
                              that is its own side, text_side 2 or 3 (a bridge's labels over it)
    text REF [ref|value] DX DY   move its labels (or only the reference, or the value) by grids, +y up
    numbers REF [off]         show this part's pin numbers whatever its library symbol says (off: hide them)
    names REF [off]           the same for its pin names
    port REF.PIN DX DY [up|down|left|right]   pin this pin's port DX,DY grids from its tip;
                              a rail or reference symbol points the way given (default: its own); its wire is drawn again;
                              a symbol standing across its pin's run (+3V3 up off a header pin) at DY 0 stands a grid of lead off the run
    port REF.PIN to X Y [up|down|left|right]  the port at sheet mm, where it is said; a flag's box points the way given
    unport REF.PIN            let the router place it again (on a flagged net, only while another pin keeps its port)
    unwire REF.PIN | REF      drop the kept wire on this pin (on every pin of REF), and what joins it, so the router draws it fresh
    rewire REF | REF.PIN      lay the part's kept wires again from its pins as they stand to the same far ends,
                              straight or one L, else a lead along the pin and one jog (a Z);
                              one with none clear goes to the router (after a move or put)
    wire A [CORNER ...] B     the path of one wire, corner by corner. An end is REF.PIN (its tip), @REF.PIN (that
                              pin's pinned port) or a corner lying on another wire of the net (a tee); a corner is
                              X,Y in sheet mm, x=X (level to X) or y=Y (upright to Y), X or Y a number, REF.PIN or
                              @REF.PIN (its column or row). The wires that ended on a pin it names go, and a pin's
                              own port no wire reaches any more (wire U1.7 x=C4.1: U1.7 tees onto C4's column)
    join A.PIN B.PIN          a flag pair made a wire: B is wired to A's piece of the net however far (one block);
                              for good, `column NET after A.PIN B` in the circuit file holds it through a rebuild;
                              on a rail, a passive's pin tees onto a chip's top or bottom rail pin's run (join U1.6 C2.1)
    tap REF.PIN [DX [DY [stand]]]   a flag on a stub off the pin's drawn run, DX out and DY rows off (3, -2); `stand`: the box stands down the stub
    snap                      every part's first pin tip onto the grid (a sheet placed in raw mm)
    map [REF] [RADIUS]        print the cell map (around REF, RADIUS cells): parts as letters,
                              tips o, lanes ., loops , wires - | +, ports #
    why REF.PIN               every port spot tried for a bare pin and what refused it

`sch edit FILE.layout.json CMD; CMD; ...` or one command per `-c`.

On a sheet sch never built, or a page of an adopted design (`sch edit
PAGE.kicad_sch ...`), the verbs are kicad_edit's: move, rail, label,
unlabel, cut, tag, name, rot, wire, block, prune, and

    flip REF [lr|ud]          mirror an unwired part left-right (default) or top-bottom
    tag REF PIN NAME [GRIDS] [global|hier] [right|left|up|down]   a label on a stub; a way word turns the stub
    relabel OLD NEW           every label OLD on this page renamed NEW where it stands (--force: the netlist changes);
                              three swap two nets through a spare name

A command list is one edit: one refused command and nothing is written,
the commands that applied included. Exit 0 when the drawing was written,
whatever the verdict says is still owed; 1 when nothing was: a command
refused, or the guard. The last line of a refused edit starts `refused`.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

from .claims import CELL, Claims, cell_of
from .model import GRID, Circuit, Layout, Placement, Port, snap_pin
from .place import _align, _claim_part, _kind, _lane_len, _reserve_rects, _why_not_free, drop_room, place_ports, port_kind, served_pins, snap
from .ports import BODY_DIR

G = GRID


# --- the sidecar ----------------------------------------------------------

def sheet_offset(layout: Layout) -> tuple[float, float]:
    """The drawing's bounding-box centre, negated and snapped to the grid:
    worked out at the first save and kept in layout.json as
    `sheet_offset`, so every later save writes the same one."""
    off = getattr(layout, "sheet_offset", None)
    if off is not None:
        return tuple(off)
    xs, ys = [], []
    for pl in layout.placements.values():
        xs.append(pl.x); ys.append(pl.y)
    for po in layout.ports:
        xs.append(po.x); ys.append(po.y)
    for w in layout.wires:
        for x, y in w.points:
            xs.append(x); ys.append(y)
    if not xs:
        layout.sheet_offset = (0.0, 0.0)
        return (0.0, 0.0)
    g = GRID
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    layout.sheet_offset = (-round(cx / g) * g, -round(cy / g) * g)
    return layout.sheet_offset


def save(layout: Layout, circuit_path: Path, out: Path) -> None:
    if getattr(layout, "target", "kicad") == "kicad":
        from .kicad_out import settle_label_sides
        layout.warnings = list(getattr(layout, "warnings", []) or []) + settle_label_sides(layout)
    data = {
        "circuit": str(circuit_path.resolve()),
        "target": getattr(layout, "target", "kicad"),
        "sheet_offset": list(sheet_offset(layout)),
        "kicad_frame": [getattr(layout, "kicad_frame")[0], getattr(layout, "kicad_frame")[1], list(getattr(layout, "kicad_frame")[2])] if getattr(layout, "kicad_frame", None) else None,
        "placements": {ref: {"x": pl.x, "y": pl.y, "angle": pl.angle, "hflip": pl.hflip, "text_side": pl.text_side,
                             **({"texts": pl.texts} if getattr(pl, "texts", None) else {}),
                             **({"absorbed": pl.absorbed} if getattr(pl, "absorbed", None) else {})}
                       for ref, pl in layout.placements.items()},
        **({"pulled": layout.pulled} if getattr(layout, "pulled", None) else {}),
        # pull.sheet_folds: the last few sheets' folds, by hash
        **({"folds": dict(list(layout.folds.items())[-4:])} if getattr(layout, "folds", None) else {}),
        # every request, placed or not: a port that did not fit this time
        # stays pinned and is reported, not silently forgotten
        "blocks": getattr(layout, "blocks", {}) or {},
        "pinned_ports": [
            {"pin": list(pin), "net": po.net, "kind": po.kind, "x": po.x, "y": po.y, "angle": po.angle,
             "dx": getattr(po, "dx", None), "dy": getattr(po, "dy", None), "island": getattr(po, "island", False),
             **({"drawn": True} if getattr(po, "drawn", False) else {}),
             **({"said": True} if getattr(po, "said", False) else {})}
            for pin, po in getattr(layout, "pinned", []) if not getattr(po, "auto", False)
        ],
        # the wires as drawn, ends by pin so the file stays CAD-agnostic:
        # a port is the pin it hangs off. The next build keeps each one
        # whose ends still hold and routes only the rest 
        # (a rebuild redraws nothing it does not have to)
        "wires": _wires_out(layout),
        "flags": getattr(layout, "flags", []) or [],
        # which sheet's symbol each pasted part is drawn with (paste writes it)
        **({"adopted": layout.adopted} if getattr(layout, "adopted", None) else {}),
        # the ports the build placed itself, by the pin each hangs off: a
        # replay or a paste draws them as they are, where before they were
        # made again by the next placer and a pasted block's power stubs
        # ended in the air. The placer never reads this list.
        "ports": _ports_out(layout),
    }
    # who drew each block (drawn.py): a verb that placed sets layout.drawn;
    # every other save carries the file's records as they are
    drawn = getattr(layout, "drawn", None)
    if drawn is None and out.exists():
        try:
            drawn = json.loads(out.read_text()).get("drawn")
        except (OSError, ValueError):
            drawn = None
    if drawn:
        data["drawn"] = drawn
    # the draw lines the drawing honours (drawn.draw_lines_after_build): a
    # build sets them; every other save carries the file's as they are
    lines = getattr(layout, "draw_lines", None)
    if lines is None and out.exists():
        try:
            lines = json.loads(out.read_text()).get("draw_lines")
        except (OSError, ValueError):
            lines = None
    if lines is not None:
        data["draw_lines"] = lines
    # per-part pin text switches (`numbers J3`): an edit sets them; every
    # other save carries the file's, and hands them to the writer
    shown = getattr(layout, "pin_text", None)
    if shown is None and out.exists():
        try:
            shown = json.loads(out.read_text()).get("pin_text")
        except (OSError, ValueError):
            shown = None
        layout.pin_text = shown or {}
    if shown:
        data["pin_text"] = {r: v for r, v in shown.items() if r in layout.circuit.parts or any(
            getattr(p, "base_ref", None) == r for p in layout.circuit.parts.values())}
    out.write_text(json.dumps(data, indent=1))


# --- drawings seen before ---------------------------------------------------
# A move and its inverse were not an undo: `move R20 0 -1` made the router
# draw SVF_BP a new way, and `move R20 0 1` stretched that new wire back
# instead of restoring the old one (svf). Each drawing an edit starts
# from is kept by what decides it -- the circuit, every placement, every
# pinned port -- and a later edit that brings the parts back to one of them
# takes its wires and ports back too.

DRAWINGS = "drawings"
KEEP_DRAWINGS = 40
RESTORING = ("move", "put", "rot", "turn", "flip", "text")


def drawing_key(data: dict, circuit: Path) -> str:
    """What decides a drawing, hashed: the circuit file, each placement,
    each pinned port. Wires and free ports follow from these."""
    import hashlib
    r = lambda v: round(v, 3) if isinstance(v, float) else v
    pl = sorted((ref, r(d["x"]), r(d["y"]), r(d.get("angle", 0.0)), bool(d.get("hflip")), d.get("text_side", 1))
                for ref, d in (data.get("placements") or {}).items())
    pp = sorted(json.dumps([p["pin"], p["kind"], r(p["x"]), r(p["y"])])
                for p in data.get("pinned_ports") or [])
    try:
        circ = hashlib.sha256(circuit.read_bytes()).hexdigest()
    except OSError:
        circ = ""
    return hashlib.sha256(json.dumps([pl, pp, circ]).encode()).hexdigest()[:12]


def remember(layout_path: Path, circuit: Path) -> str | None:
    """Keep layout.json as it stands under its key; the oldest go past
    KEEP_DRAWINGS. Returns the key."""
    try:
        data = json.loads(layout_path.read_text())
    except (OSError, ValueError):
        return None
    key = drawing_key(data, circuit)
    d = layout_path.parent / DRAWINGS
    d.mkdir(exist_ok=True)
    (d / f"{key}.json").write_text(json.dumps(data, indent=1))
    old = sorted(d.glob("*.json"), key=lambda f: f.stat().st_mtime)
    for f in old[:-KEEP_DRAWINGS]:
        f.unlink(missing_ok=True)
    return key


def recall(layout: Layout, layout_path: Path, circuit: Path, now_key: str | None) -> dict | None:
    """The drawing kept for these placements and pinned ports, when it is
    not the one the edit started from; None when there is none."""
    key = drawing_key(_shape(layout), circuit)
    f = layout_path.parent / DRAWINGS / f"{key}.json"
    if key == now_key or not f.exists():
        return None
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return None


def restore(layout: Layout, data: dict, keep_texts: set | frozenset = frozenset()) -> None:
    """A kept drawing's wires, ports and markings onto the layout, whose
    placements are already that drawing's. `keep_texts`: parts whose labels
    this edit's own `text` commands set, which the kept drawing's do not
    overwrite (`text U1E right; text U1E -1 0` matched a drawing with U1E's
    labels right and computed, and the offset was wiped: lm2901 blocks)."""
    layout.kept_wires = data.get("wires", [])
    layout.saved_ports = data.get("ports", [])
    layout.pinned = [(tuple(p["pin"]), _pinned_port(p, layout, pulled=bool(data.get("pulled"))))
                     for p in data.get("pinned_ports", [])]
    for ref, d in (data.get("placements") or {}).items():
        pl = layout.placements.get(ref)
        if pl is not None and ref not in keep_texts:
            pl.texts = d.get("texts") or None


def _shape(layout: Layout) -> dict:
    """The placements and pinned ports as save writes them."""
    return {
        "placements": {ref: {"x": pl.x, "y": pl.y, "angle": pl.angle, "hflip": pl.hflip, "text_side": pl.text_side}
                       for ref, pl in layout.placements.items()},
        "pinned_ports": [
            {"pin": list(pin), "kind": po.kind, "x": po.x, "y": po.y, "angle": po.angle}
            for pin, po in getattr(layout, "pinned", []) if not getattr(po, "auto", False)
        ],
    }


def _ports_out(layout: Layout) -> list[dict]:
    pinned = {pid for _pin, po in getattr(layout, "pinned", []) for pid in [getattr(po, "id", None)] if pid}
    by_id = {po.id: po for po in layout.ports}
    out = []
    for pin, pid in layout.port_for.items():
        po = by_id.get(pid)
        if po is None or pid in pinned:
            continue
        out.append({"pin": list(pin), "net": po.net, "kind": po.kind, "x": po.x, "y": po.y, "angle": po.angle})
    return out


def _wires_out(layout: Layout) -> list[dict]:
    pin_of = {pid: pin for pin, pid in layout.port_for.items()}
    out = []
    for w in layout.wires:
        ends = []
        for e in (w.end1, w.end2):
            if e[0] == "port":
                if e[1] not in pin_of:
                    break
                ends.append(["port", *pin_of[e[1]]])
            else:
                ends.append(list(e))
        else:
            out.append({"net": w.net, "points": [list(p) for p in w.points], "end1": ends[0], "end2": ends[1],
                        **({"drawn": True} if getattr(w, "drawn", False) else {})})
    return out


def is_drawn(layout: Layout) -> bool:
    """Whether this layout carries a person's drawing: pulled from a sheet,
    or holding ports a paste brought in as drawn. Such a sheet is placed as
    it is and its collisions are told, not failed."""
    return bool(getattr(layout, "pulled", None)) or any(getattr(po, "drawn", False) for _p, po in getattr(layout, "pinned", []))


def install_wires(layout: Layout, phase: str = "all") -> list[str]:
    """Put back the wires layout.kept_wires remembers, each one whose
    ends still hold: a pin end on that pin's tip, a port end on the
    port that pin owns, a join onto a wire that was itself kept. The
    rest are left to the router. Returns what was dropped and why.

    Two phases: "pins" installs the wires between pins (and joins on
    them) before any port is claimed, so a symbol never lands on a
    kept wire (SW1's ground on R11's wire, flux); "ports" installs
    the wires ending on a port once the ports stand."""
    kept = getattr(layout, "kept_wires", None) or []
    if not kept or (phase in ("all", "pins") and layout.wires):
        return []
    from .route import _add_wire
    if phase != "ports":
        layout._kept_index = {}
        layout._kept_dropped = []
    index: dict[int, int] = layout._kept_index if phase == "ports" else {}
    layout._kept_index = index
    dropped = layout._kept_dropped if phase == "ports" else []
    # a wire that ends on a port waits for the "ports" phase, and so does
    # any wire that joins one: installed in the "pins" phase its target
    # is not there yet and it read as "joins wire N, not kept" -- four of
    # 84 on a no-op edit of motor-blocks
    late: set[int] = set()
    grew = True
    while grew:
        grew = False
        for i, d in enumerate(kept):
            if i in late:
                continue
            for e in (d["end1"], d["end2"]):
                if e[0] == "port" or (e[0] == "wire" and e[1] in late):
                    late.add(i); grew = True; break
    # a wire that joins another is installed after it, whatever their
    # order in the file: wire 4 joining wire 37 read "not kept" only
    # because 37 had not been reached yet (motor-blocks)
    todo = [i for i in range(len(kept)) if i not in index and not (phase == "pins" and i in late)]
    while todo:
        held = set(todo)
        ready = [i for i in todo
                 if not any(e[0] == "wire" and e[1] in held and e[1] != i for e in (kept[i]["end1"], kept[i]["end2"]))]
        if not ready:
            if _install_mutual(layout, kept, todo, index, dropped, phase):
                todo = [i for i in todo if i not in index]
                continue
            ready = todo[:1]                    # a cycle, or a join on itself: let it fall to its reason
        todo = [i for i in todo if i not in ready]
        for i in ready:
            _install_one(layout, kept, i, index, dropped, phase)
    if phase == "pins":
        layout._kept_dropped = dropped
        return dropped
    # a port place_ports made for a pin a kept wire already serves is
    # nobody's: no wire will reach it (the router leaves wired pins alone)
    from .route import _drop_port
    used = {e[1] for w in layout.wires for e in (w.end1, w.end2) if e[0] == "port"}
    ended = {(e[1], e[2]) for w in layout.wires for e in (w.end1, w.end2) if e[0] == "pin"}
    for pin in list(layout.port_for):
        pid = layout.port_for[pin]
        po = next((q for q in layout.ports if q.id == pid), None)
        if pin in ended and pid not in used and po is not None and not getattr(po, "pinned", False):
            _drop_port(layout, pid, pin)
    # settle's second pass installs again: said once
    layout.warnings += [w for w in dict.fromkeys(f"redrawn: {x}" for x in dropped) if w not in layout.warnings]
    return dropped



def follow_moved_pins(old: dict, net_of) -> list[str]:
    """A drawing whose pins all moved to one other net goes with them: each
    group of wires joined to each other, and the pinned ports on those pins,
    is relabelled in `old` (a layout.json's data) when every pin it ends on
    is now on one net it is not on. A group whose pins split across nets is
    left for the keep to drop. `net_of(ref, pin)` is the circuit's net name
    or None. Returns a note per net moved. Without it the test board's
    AP63203, its output moved from +5V to +3V3, lost every drawn record on
    the rail and left five pins bare."""
    wires = old.get("wires", [])
    parent = list(range(len(wires)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    for i, w in enumerate(wires):
        for k in ("end1", "end2"):
            e = w.get(k)
            if e and e[0] == "wire" and 0 <= e[1] < len(wires):
                parent[find(i)] = find(e[1])
    groups: dict[int, list[int]] = {}
    for i in range(len(wires)):
        groups.setdefault(find(i), []).append(i)
    moved: dict[tuple[str, str], int] = {}
    moved_pins: dict[tuple[str, str], str] = {}
    for members in groups.values():
        was = {wires[i].get("net") for i in members}
        if len(was) != 1 or None in was:
            continue
        was_net = was.pop()
        pins = {(e[1], e[2]) for i in members for e in (wires[i].get("end1"), wires[i].get("end2"))
                if e and e[0] in ("pin", "port") and len(e) > 2}
        now = {net_of(r, q) for r, q in pins}
        if not pins or len(now) != 1 or None in now:
            continue
        new_net = now.pop()
        if new_net == was_net:
            continue
        for i in members:
            wires[i]["net"] = new_net
        for pin in pins:
            moved_pins[pin] = new_net
        moved[(was_net, new_net)] = moved.get((was_net, new_net), 0) + len(members)
    for p in old.get("pinned_ports", []) + old.get("ports", []):
        pin = tuple(p.get("pin") or ())
        if len(pin) != 2:
            continue
        new_net = moved_pins.get(pin) or net_of(*pin)
        if new_net is not None and p.get("net") != new_net:
            moved[(p.get("net"), new_net)] = moved.get((p.get("net"), new_net), 0)
            p["net"] = new_net
    return [f"keep:    the drawing on {a} followed its pins to {b} ({n} wire(s) and their ports)" for (a, b), n in sorted(moved.items())]


def follow_moved_nets(layout) -> list[str]:
    """A net moved to another pin of the same part takes its drawing along.
    The port on the old pin, with the wires that run only between that pin
    and its port, lands on the new pin: shifted by the distance between the
    tips when the new pin faces the same way, or drawn as the nearest label
    on a pin facing the new pin's way is drawn when it faces another. A label
    with neither comes off with its wires, and the note names the pin to
    port by hand; a drawing that reaches past its port stays for the check.
    `sch pins --apply` moved 27 of the test board MCU's nets, ten of them
    across the chip; replayed as they lay, every label stayed on its
    old pin. Acts on a loaded layout's `pinned`, `saved_ports`, `kept_wires`."""
    circ = layout.circuit
    by_name = {n.name: n for n in circ.nets}

    def on(ref, num):
        n = circ.net_of(ref, num)
        return n.name if n is not None else None

    def ends(w):
        return [e for e in (w.get("end1"), w.get("end2")) if e]

    get = lambda o, k, default=None: o.get(k, default) if isinstance(o, dict) else getattr(o, k, default)
    ports = [(tuple(pin), po) for pin, po in getattr(layout, "pinned", [])]
    ports += [(tuple(d["pin"]), d) for d in (getattr(layout, "saved_ports", None) or []) if d.get("pin")]
    held = {pin for pin, o in ports if on(*pin) == get(o, "net")}
    wires = getattr(layout, "kept_wires", None) or []
    joined = {e[1] for w in wires for e in ends(w) if e[0] == "wire"}

    def stubs(pin):
        """(the wires on the pin, whether every one runs only between the pin and its port)"""
        mine = [i for i, w in enumerate(wires) if any(e[0] in ("pin", "port") and tuple(e[1:3]) == pin for e in ends(w))]
        only = all(i not in joined and all(e[0] in ("pin", "port") and tuple(e[1:3]) == pin for e in ends(wires[i])) for i in mine)
        return mine, only

    def facing(a, b):
        da, db = layout.pin_dir(*a), layout.pin_dir(*b)
        return abs(da[0] - db[0]) + abs(da[1] - db[1]) < 1e-6

    notes: list[str] = []
    carry: dict[tuple, tuple] = {}      # old pin -> (new pin, port, its wires, the port and wires it is drawn like, shift)
    drop: dict[tuple, tuple] = {}       # old pin -> (port, its wires)
    for pin, o in ports:
        ref, num = pin
        net = get(o, "net")
        if ref not in layout.placements or on(ref, num) == net or net not in by_name:
            continue
        dest = [q for r, q in by_name[net].pins if r == ref and (r, q) not in held]
        if len(dest) != 1:
            continue
        new = (ref, dest[0])
        mine, only = stubs(pin)
        if not only:
            notes.append(f"{ref}.{num}: {net} moved to {ref}.{new[1]}, but its drawing reaches past its port; left on the old pin")
            continue
        if facing(pin, new):
            model, om, mw = pin, o, mine
        else:
            like = []
            for q, oq in ports:
                if q[0] != ref or q not in held or not facing(q, new):
                    continue
                qw, qonly = stubs(q)
                if qonly and len(qw) == len(mine):
                    (qx, qy), (nx, ny) = layout.pin_tip(*q), layout.pin_tip(*new)
                    like.append((abs(qx - nx) + abs(qy - ny), q, oq, qw))
            if not like:
                drop[pin] = (o, mine)
                notes.append(f"{ref}.{num}: {net} moved to {ref}.{new[1]}, which faces another way and has no label to be drawn like; "
                             f"its label came off (sch edit DESIGN \"port {ref}.{new[1]} DX DY\")")
                continue
            _d, model, om, mw = min(like, key=lambda t: t[0])
        (mx, my), (nx, ny) = layout.pin_tip(*model), layout.pin_tip(*new)
        carry[pin] = (new, o, mine, om, mw, nx - mx, ny - my)
    for pin, (new, o, mine, om, mw, dx, dy) in carry.items():
        x, y, angle, pdx, pdy = get(om, "x") + dx, get(om, "y") + dy, get(om, "angle", 0.0), get(om, "dx"), get(om, "dy")
        drawn = [([[round(px + dx, 4), round(py + dy, 4)] for px, py in wires[i]["points"]],
                  (wires[i]["end1"][0], wires[i]["end2"][0])) for i in mw]
        if isinstance(o, dict):
            o.update(pin=list(new), x=round(x, 4), y=round(y, 4), angle=angle)
        else:
            o.x, o.y, o.angle, o.dx, o.dy = round(x, 4), round(y, 4), angle, pdx, pdy
        for i, (pts, (k1, k2)) in zip(mine, drawn):
            wires[i]["points"], wires[i]["end1"], wires[i]["end2"] = pts, [k1, *new], [k2, *new]
        notes.append(f"{pin[0]}.{pin[1]} -> {new[0]}.{new[1]}: {get(o, 'net')}'s label and {len(mine)} wire(s) "
                     + ("followed the net" if om is o else "moved across, drawn like its new neighbours"))
    gone = {id(o) for o, _ in drop.values()}
    if getattr(layout, "pinned", None) is not None:
        layout.pinned = [(carry[tuple(p)][0] if tuple(p) in carry else tuple(p), po) for p, po in layout.pinned if id(po) not in gone]
    if getattr(layout, "saved_ports", None):
        layout.saved_ports = [d for d in layout.saved_ports if id(d) not in gone]
    cut = {i for _o, mine in drop.values() for i in mine}
    if cut:
        # a stub is joined by nothing, so only the wires after it renumber
        at = {i: n for n, i in enumerate(i for i in range(len(wires)) if i not in cut)}
        kept = [w for i, w in enumerate(wires) if i not in cut]
        for w in kept:
            for k in ("end1", "end2"):
                if w.get(k) and w[k][0] == "wire":
                    w[k] = ["wire", at[w[k][1]], *w[k][2:]]
        layout.kept_wires = kept
    return notes


def placer_wires_for(built: list, settled: set, base: int, still: set = frozenset(), kept: list = ()) -> list:
    """The placer's wires that touch no part the old layout placed, renumbered
    to follow `base` kept wires. A wire joining one that is left out goes too.

    `still`: kept parts standing where this build's placer put them, in a
    block whose kept parts all do (a `sch rebuild --block` of one part named
    by a draw line). The placer drew the new part against that same picture,
    so its wires from the new part to them are its drawing too, and are taken;
    a join onto a placer wire among `still` parts alone goes onto the kept
    wire with that vertex (`kept`, numbered from 0). Left to the router, a
    bootstrap cap redrawn by `rebuild` stood a grid off where `build --fresh`
    stands it (tps563206-simplified's C2)."""
    def refs(w):
        return {e[1] for e in (w.get("end1"), w.get("end2")) if e and e[0] in ("pin", "port")}
    moved = settled - set(still)
    take = [not (refs(w) & moved) and not (refs(w) and refs(w) <= settled) for w in built]
    def kept_vertex(w, e):
        """The kept wire and its one-based vertex at the point `e` joins on `built`'s wire."""
        if not still or not (0 <= e[1] < len(built)) or len(e) < 3:
            return None
        src = built[e[1]]
        if not refs(src) or not refs(src) <= set(still):
            return None
        pts = src.get("points") or []
        if not 1 <= e[2] <= len(pts):
            return None
        p = pts[e[2] - 1]
        for j, kw in enumerate(kept):
            if kw.get("net") != w.get("net"):
                continue
            for v, kp in enumerate(kw.get("points") or []):
                if abs(kp[0] - p[0]) < 1e-6 and abs(kp[1] - p[1]) < 1e-6:
                    return ["wire", j, v + 1]
        return None
    grew = True
    while grew:
        grew = False
        for i, w in enumerate(built):
            if take[i] and any(e and e[0] == "wire" and not (0 <= e[1] < len(built) and take[e[1]])
                               and kept_vertex(w, e) is None
                               for e in (w.get("end1"), w.get("end2"))):
                take[i] = False; grew = True
    at = {}
    for i, t in enumerate(take):
        if t:
            at[i] = base + len(at)
    out = []
    for i, w in enumerate(built):
        if not take[i]:
            continue
        q = dict(w)
        for k in ("end1", "end2"):
            e = w.get(k)
            if e and e[0] == "wire":
                q[k] = ["wire", at[e[1]], *e[2:]] if e[1] in at else kept_vertex(w, e)
        out.append(q)
    return out


def keep_wires(old_wires: list, nets: set, drawn_only: bool = False) -> tuple[list, int]:
    """The wires a keep carries over: those on a net the circuit still has,
    with every join renumbered to the kept list, since a join names its
    wire by position. A wire joining one that was dropped goes too, and the
    router redraws it. Returns the kept wires and how many of them went for
    a join. Filtered without renumbering, the test board's two BUCK_SW wires
    shifted 32 joins onto other nets: GND onto TMC_RX and +3V3, USB D+ onto
    GND. `drawn_only`: --rewire, which keeps the wires marked
    `drawn` -- the placer's, a paste's, a pull's -- and drops the router's."""
    alive = [(("net" not in w) or (w.get("net") in nets)) and (not drawn_only or bool(w.get("drawn"))) for w in old_wires]
    joined_away = 0
    grew = True
    while grew:
        grew = False
        for i, w in enumerate(old_wires):
            if alive[i] and any(e[0] == "wire" and not (0 <= e[1] < len(old_wires) and alive[e[1]])
                                for e in (w.get("end1") or [""], w.get("end2") or [""]) if e):
                alive[i] = False; joined_away += 1; grew = True
    new_at = {}
    for i, keep in enumerate(alive):
        if keep:
            new_at[i] = len(new_at)
    kept = []
    for i, w in enumerate(old_wires):
        if not alive[i]:
            continue
        q = dict(w)
        for k in ("end1", "end2"):
            e = w.get(k)
            if e and e[0] == "wire":
                q[k] = ["wire", new_at[e[1]], *e[2:]]
        kept.append(q)
    return kept, joined_away


def wired_pins(old_wires: list, nets: set) -> set:
    """The pins a kept drawing reaches by wire alone: ends of wires on a net the
    circuit still has, where no end of that wire is a port. A flag the placer
    stands on one of these is a second drawing of the same connection."""
    out = set()
    for w in old_wires:
        ends = [e for e in (w.get("end1"), w.get("end2")) if e]
        if w.get("net") not in nets or any(e[0] == "port" for e in ends):
            continue
        out |= {(e[1], e[2]) for e in ends if e[0] == "pin" and len(e) > 2}
    return out


def _stretch(pts: list, target, at_start: bool) -> list | None:
    """A kept wire slid to meet an end that moved: the end segment moves with
    the end, and the segment before it grows or shrinks along its own axis,
    so every bend stays square and every vertex keeps its number (a join
    names its vertex by number). A two-point wire only lengthens along
    itself. None when a segment would slant or shrink to nothing. Before
    this, moving R77 and R78 three grids on the test board threw away the
    stepper's 35-grid BRB wire, and the router, which draws nothing longer
    than MAX_LEN, flagged both ends."""
    p = [tuple(q) for q in (reversed(pts) if at_start else pts)]
    horiz = lambda a, b: abs(a[1] - b[1]) < 1e-6
    vert = lambda a, b: abs(a[0] - b[0]) < 1e-6
    dx, dy = target[0] - p[-1][0], target[1] - p[-1][1]
    a = p[-2]
    if len(p) == 2:
        if not ((horiz(a, p[-1]) and abs(dy) < 1e-6) or (vert(a, p[-1]) and abs(dx) < 1e-6)):
            return None
    elif vert(a, p[-1]) and horiz(p[-3], a):
        p[-2] = (round(a[0] + dx, 4), a[1])
    elif horiz(a, p[-1]) and vert(p[-3], a):
        p[-2] = (a[0], round(a[1] + dy, 4))
    else:
        return None
    p[-1] = (round(target[0], 4), round(target[1], 4))
    if any((horiz(u, v) and vert(u, v)) or not (horiz(u, v) or vert(u, v)) for u, v in zip(p, p[1:])):
        return None
    return list(reversed(p)) if at_start else p


def _slide_clear(layout: Layout, net: str, old: list, new: list) -> bool:
    """The segments a stretch changed cross nothing the router would not:
    no part or port, no other pin's tip or the cell beside one of another
    net, a foreign wire only straight across and never at a bend."""
    from .claims import cell_of
    cl = layout.claims
    ends = {cell_of(*new[0]), cell_of(*new[-1])}
    for s in range(len(new) - 1):
        if tuple(new[s]) == tuple(old[s]) and tuple(new[s + 1]) == tuple(old[s + 1]):
            continue
        a, b = cell_of(*new[s]), cell_of(*new[s + 1])
        my = "h" if a[1] == b[1] else "v"
        step = (int(math.copysign(1, b[0] - a[0])) if b[0] != a[0] else 0,
                int(math.copysign(1, b[1] - a[1])) if b[1] != a[1] else 0)
        c = a
        while True:
            if c not in ends:
                if cl.owner.get(c) is not None or c in cl.tips:
                    return False
                for n in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)):
                    tn = cl.tip_net.get(n)
                    if tn is not None and tn != net:
                        return False
                foreign = {k: v for k, v in cl.wire.get(c, {}).items() if k != net}
                if foreign and (c in (a, b) or any(my in dirs for dirs in foreign.values())):
                    return False
            if c == b:
                break
            c = (c[0] + step[0], c[1] + step[1])
    return True


def _install_mutual(layout: Layout, kept: list, todo: list, index: dict, dropped: list, phase: str) -> bool:
    """Two kept wires that end on each other at one point: a pulled sheet
    writes a run broken at a bend that way (thermo's CS, wires 17 and 43).
    Taken as a cycle, the first fell as "joins wire 43, not kept", the
    router laid it again, and a rebuild of another block moved the TC tile's
    hash. The first goes in with that end held, its partner joins
    it, and the held end is pointed at the partner."""
    held = set(todo)
    for i in todo:
        for k, e in enumerate((kept[i]["end1"], kept[i]["end2"])):
            j = e[1] if e[0] == "wire" else None
            if j is None or j == i or j not in held:
                continue
            back = [m for m, f in enumerate((kept[j]["end1"], kept[j]["end2"])) if f[0] == "wire" and f[1] == i]
            if not back:
                continue
            others = [f for m, f in enumerate((kept[i]["end1"], kept[i]["end2"])) if m != k]
            if any(f[0] == "wire" and f[1] in held for f in others):
                continue                        # a longer cycle: left to its reason
            trial = dict(kept[i])
            trial["end1" if k == 0 else "end2"] = ["held"]
            work = list(kept)
            work[i] = trial
            _install_one(layout, work, i, index, dropped, phase)
            if i not in index:
                return False
            _install_one(layout, kept, j, index, dropped, phase)
            w = layout.wires[index[i]]
            if j in index:
                pt = w.points[0] if k == 0 else w.points[-1]
                pts = layout.wires[index[j]].points
                at = next((n + 1 for n, p in enumerate(pts) if abs(p[0] - pt[0]) < 1e-3 and abs(p[1] - pt[1]) < 1e-3), None)
                if at is not None:
                    end = ("wire", index[j], at)
                    if k == 0:
                        w.end1 = end
                    else:
                        w.end2 = end
                    return True
            # the partner did not hold: the first comes out again (it is the
            # last wire laid) and falls with it
            idx, net = index.pop(i), kept[i]["net"]
            if j not in index and idx == len(layout.wires) - 1:
                layout.wires.pop()
                cl = layout.claims
                for c in [c for c, v in cl.wire_of.items() if v.get(net) == idx]:
                    cl.wire_of[c].pop(net, None)
                    cl.wire.get(c, {}).pop(net, None)
                    if not cl.wire.get(c):
                        cl.wire.pop(c, None)
            return False                        # the cycle falls to its reason, as before
    return False


def _install_one(layout: Layout, kept: list, i: int, index: dict, dropped: list, phase: str) -> None:
    """One kept wire back on the map, or its reason onto `dropped`."""
    from .route import _add_wire
    d = kept[i]
    pts = [tuple(p) for p in d["points"]]
    slanted = any(abs(a[0] - b[0]) > 1e-6 and abs(a[1] - b[1]) > 1e-6 for a, b in zip(pts, pts[1:]))
    if slanted and not is_drawn(layout):
        dropped.append(f"{d['net']} wire {i}: a slanted segment"); return
    # on a drawn sheet a slanted wire is kept as drawn; it claims no cells
    # (the map is Manhattan) so what crosses it is told
    ends, why, slid = [], None, None

    def follow(target, k, pin=None):
        # an end that moved rigidly with its part pulls its wire after it
        got = None if slanted else _stretch(pts, target, at_start=(k == 0))
        # A stretch keeps the leg's old direction; after a turn (`put R1 x y 90`) that
        # leg left the tip across the pin and ran on to the old join, so the wire
        # stood sideways off the resistor (dock-mini's MCU_USB_DP at R1.1). A pin's
        # leg must leave along the pin, or the wire is "moved" and the router draws
        # it. A plain move keeps the leg along the pin and still stretches (R77/R78).
        # SCH_STRETCH_ALONG_PIN=0 stretches as before.
        if got is not None and pin is not None and os.environ.get("SCH_STRETCH_ALONG_PIN", "1") != "0":
            pd = layout.pin_dir(*pin)
            u, v = (got[0], got[1]) if k == 0 else (got[-1], got[-2])
            if (v[0] - u[0]) * pd[0] + (v[1] - u[1]) * pd[1] <= 1e-6:
                got = None
        return got if got is not None and _slide_clear(layout, d["net"], pts, got) else None

    for k, e in enumerate((d["end1"], d["end2"])):
        pt = pts[0] if k == 0 else pts[-1]
        if e[0] == "pin":
            if (e[1], e[2]) not in {(r, q.number) for r, part in layout.circuit.parts.items() if r in layout.placements for q in part.comp.symbol.pins}:
                why = f"{e[1]}.{e[2]} is gone"; break
            on = layout.circuit.net_of(e[1], e[2])
            if on is None or on.name != d["net"]:     # net_of returns a Net; compared to the name instead, every kept wire is redrawn
                why = f"{e[1]}.{e[2]} is not on {d['net']} any more"; break
            t = layout.pin_tip(e[1], e[2])
            if abs(t[0] - pt[0]) > 1e-3 or abs(t[1] - pt[1]) > 1e-3:
                got = follow(t, k, pin=(e[1], e[2]))
                if got is None:
                    why = f"{e[1]}.{e[2]} moved"; break
                pts, slid = got, f"{e[1]}.{e[2]}"
            # a stacked pad's wire is its stack's drawn pin's (sch/pinstack.py): a pull reads
            # the tip as whichever number KiCad names (TPS63020's L1 as 9), and the router
            # wires only the drawn pin (8), so it took 8 for bare and flagged it, and the
            # coil's span came back as two LX flags in every design the block was pasted into
            from . import pinstack
            ends.append(("pin", e[1], pinstack.drawn(layout.circuit.parts[e[1]], e[2])))
        elif e[0] == "port":
            pid = layout.port_for.get((e[1], e[2]))
            po = next((q for q in layout.ports if q.id == pid), None)
            if po is not None and (abs(po.x - pt[0]) > 1e-3 or abs(po.y - pt[1]) > 1e-3):
                got = follow((po.x, po.y), k)
                if got is not None:
                    pts, slid = got, f"the port of {e[1]}.{e[2]}"
            if po is None or abs(po.x - pts[k and -1][0]) > 1e-3 or abs(po.y - pts[k and -1][1]) > 1e-3:
                why = f"the port of {e[1]}.{e[2]} moved or is gone"; break
            ends.append(("port", pid))
        elif e[0] == "wire":
            if e[1] not in index:
                why = f"joins wire {e[1]}, not kept"; break
            if layout.wires[index[e[1]]].net != d["net"]:
                why = f"joins wire {e[1]}, which is on {layout.wires[index[e[1]]].net}"; break
            tgt = layout.wires[index[e[1]]].points
            if not (1 <= e[2] <= len(tgt)) or abs(tgt[e[2] - 1][0] - pt[0]) > 1e-3 or abs(tgt[e[2] - 1][1] - pt[1]) > 1e-3:
                why = f"its join on wire {e[1]} is off"; break
            ends.append(("wire", index[e[1]], e[2]))
        elif e[0] == "held":
            ends.append(("held",))              # _install_mutual points it at its partner
        elif e[0] == "flag":
            why = "ends on a PWR_FLAG; the build places its own"; break
        else:
            why = "an open end"; break
    if why:
        dropped.append(f"{d['net']} wire {i}: {why}"); return
    if slid:
        layout.warnings.append(f"stretched: {d['net']} wire {i} follows {slid}")
    if slanted:
        from .model import Wire
        layout.wires.append(Wire(d["net"], pts, ends[0], ends[1], bool(d.get("drawn"))))
        index[i] = len(layout.wires) - 1
        return
    index[i] = _add_wire(layout, d["net"], pts, ends[0], ends[1], drawn=bool(d.get("drawn")))


def load(path: Path, fetch) -> tuple[Layout, Path]:
    from . import circuit as cf
    data = json.loads(path.read_text())
    src = Path(data["circuit"])
    # the design's own circuit file first: layout.json names one by absolute
    # path, and a copied or moved folder would otherwise read another
    # folder's circuit (the legacy sheet copied to a scratchpad: its pasted
    # parts were not in the circuit the replay loaded). The recorded path is
    # the fallback for a layout outside any design folder.
    try:
        from .project import project
        own = project(path).circuit
        if own.exists():
            src = own
    except SystemExit:
        pass
    if not src.exists():
        from .project import project
        src = project(path).circuit
    circ = cf.load(src, fetch)
    # parts a paste brought in draw with their block's own symbols where
    # those differ from the filed ones, as a replay does inside the block
    adopted = data.get("adopted") or {}
    adopt_notes = []
    if adopted:
        from .paste import adopt_into, said_once
        # a load reads; the build that made this layout wrote adopt.txt
        adopt_notes = said_once(path.parent, adopt_into(circ, adopted, data.get("target", "kicad")), write=False)
    # every path that reads a layout says what a signal flag is drawn as
    # before the first port is made
    from . import place as _place
    _place.FLAG_KIND = "net"                    # a flag is a box, never a plain label
    layout = Layout(circuit=circ, placements={})
    layout.adopted = adopted
    layout.warnings += [f"adopt: {n}" for n in adopt_notes]
    for ref, d in data["placements"].items():
        if ref in circ.parts:
            layout.placements[ref] = Placement(ref, d["x"], d["y"], d.get("angle", 0.0), d.get("hflip", False), d.get("text_side", 1),
                                               d.get("texts") or None, d.get("absorbed"))
    layout.folds = data.get("folds") or {}
    layout.pulled = data.get("pulled")                   # a replay keeps it: the layout stays the person's until the circuit changes
    layout.pinned = [(tuple(p["pin"]), _pinned_port(p, layout, pulled=bool(data.get("pulled")))) for p in data.get("pinned_ports", [])]
    layout.kept_wires = data.get("wires", [])
    layout.saved_ports = data.get("ports", [])           # the build's own ports, for a replay; the placer ignores them
    layout.flags = data.get("flags", [])                 # PWR_FLAG places a pull kept, per net (kicad_out puts its flag there)
    layout.blocks = data.get("blocks") or dict(circ.blocks)
    layout.drawn = dict(data.get("drawn") or {})
    layout.pin_text = dict(data.get("pin_text") or {})
    layout.target = data.get("target", "kicad")
    if data.get("sheet_offset") is not None:
        layout.sheet_offset = tuple(data["sheet_offset"])
    if data.get("kicad_frame"):
        kf = data["kicad_frame"]
        layout.kicad_frame = (kf[0], kf[1], tuple(kf[2]))
    return layout, src


# --- claims from placements ----------------------------------------------

def reclaim(layout: Layout) -> None:
    """Rebuild the claims map from the placements alone: parts, tips,
    lanes, then pinned ports. Free ports come from place_ports, wires
    from install_wires and then the router."""
    circuit = layout.circuit
    layout.claims = Claims()
    layout.ports = []
    layout.wires = []
    layout.port_for = {}
    for ref in layout.placements:
        _claim_part(layout, ref)
    cl: Claims = layout.claims
    for part in circuit.parts.values():
        if part.kind in ("ic", "connector") and part.ref in layout.placements:
            # one lane a drawn pin: a stack's pads share the tip, and the last
            # of them took the lane in its own name, so the drawn pin's port
            # read as sitting on a stranger's lane (usb-c-input's A1)
            behind = {n for g in part.comp.symbol.stacks() for n in g[1:]}
            for q in part.comp.symbol.pins:
                n = circuit.net_of(part.ref, q.number)
                if n is not None and q.number not in behind:
                    cl.lane(layout.pin_tip(part.ref, q.number), layout.pin_dir(part.ref, q.number),
                            f"{part.ref}.{q.number}", max_len=_lane_len(n))
            drop_room(layout, part.ref)
    from .pinblocks import reserve_summing_buses, reserve_unit_loops
    reserve_unit_loops(layout)
    reserve_summing_buses(layout)
    unfit = []
    for pin, po in getattr(layout, "pinned", []):
        if pin[0] in layout.placements and _under_own_pin(layout, pin, po):
            continue                             # the pin grew under its port: placed again (place_ports)
        if pin[0] in layout.placements:          # a port is part of its part: lifted with it (where.fits)
            _face_its_wire(layout, pin, po)
            if _pin_port(layout, pin, po) is None and not _drawn_port(layout, po):
                unfit.append(tuple(pin))
        elif pin[0].startswith("#"):
            # a symbol standing on its own (KiCad's #FLG/#PWR pseudo-parts),
            # pulled as a port on no part's pin: it stands where the sheet
            # has it. Skipped here, the wire that ended on it was dropped
            # and redrawn on every edit -- motor-blocks' three rail
            # symbols. replay.py keeps them; edit does too now.
            po.dx = po.dy = None
            _pin_port(layout, pin, po)
    # a pinned spot the drawing cannot take: the edit does not keep it
    # (cli.cmd_edit), so layout.json holds only what is drawn
    layout.unfit = unfit


def _under_own_pin(layout: Layout, pin, po) -> bool:
    """A pinned port standing on its own pin's line, body end to tip: the
    symbol grew the pin out under it since the layout was saved (a
    triangle's top pin lengthened so its number clears the slope,
    circuit.end_stub_length). Kept, it sat on the tip and the pin was
    left bare (ad620-bridge-g100's +15V and -15V)."""
    if os.environ.get("SCH_REPIN_GROWN", "1") == "0" or getattr(layout, "pulled", None):
        return False
    try:
        tip = layout.pin_tip(*pin)
        d = layout.pin_dir(*pin)
        L = layout.pin(*pin).length * 0.254
    except (KeyError, StopIteration, AttributeError):
        return False
    ox, oy = po.x - tip[0], po.y - tip[1]
    along = -(ox * d[0] + oy * d[1])             # into the part from the tip
    across = abs(ox * d[1] - oy * d[0])
    if across > 1e-3 or along < -1e-3 or along > L - 1.27 + 1e-3:
        return False
    if along > 1e-3:
        return True
    # on the tip itself: a symbol drawn on its tip needs no wire, so one a
    # kept wire reaches stood off the old tip
    return any(e and e[0] == "port" and (e[1], e[2]) == tuple(pin)
               for w in getattr(layout, "kept_wires", None) or [] for e in (w.get("end1"), w.get("end2")))


def _face_its_wire(layout: Layout, pin, po) -> None:
    """A drawn flag faces the kept wire that ends on it: the body runs on
    in the wire's direction, as the writer draws it (kicad_out._port_anchor).
    The record's angle was the pin's -- the placer left `pin_request`'s
    default on a flag at the end of a horizontal run -- so on highside-out
    C1.1's ISENSE flag stood in the record and lay on the sheet; a redraw
    routed to the record, the flag stood, and hit the DIAG flag above.
    Every move of R6 was refused for it."""
    if po.kind != "net" or not getattr(po, "drawn", False):
        return
    for w in getattr(layout, "kept_wires", None) or []:
        for k, e in (("end1", w.get("end1")), ("end2", w.get("end2"))):
            if e and e[0] == "port" and (e[1], e[2]) == tuple(pin) and len(w["points"]) >= 2:
                a, b = (w["points"][1], w["points"][0]) if k == "end1" else (w["points"][-2], w["points"][-1])
                dx, dy = b[0] - a[0], b[1] - a[1]
                if abs(dx) > 1e-6 or abs(dy) > 1e-6:
                    po.angle = round(math.atan2(dy if abs(dy) > abs(dx) else 0.0, dx if abs(dx) >= abs(dy) else 0.0), 6)
                return


def _off_pin(v: float, g: float, t: float) -> float:
    """A port's coordinate `g` grids off its pin's tip coordinate `t`, onto the grid. A pin a half
    cell off the grid (MC34064's RESET# row) keeps its flag on its own row, or a whole number of
    grids off it: snapped to the full grid the box stood half a grid below the row, a jog with
    three dots (mc34064-low-voltage-reset)."""
    if os.environ.get("SCH_HALF_ROW_FLAG", "1") != "0" and abs(g - round(g)) < 1e-9 and snap_pin(t) != snap(t):
        return round(v, 4)
    return snap(v)


def pin_request(layout: Layout, pin, gdx: float, gdy: float, kind: str | None = None) -> Port:
    """A pinned port for `pin`, gdx/gdy grids from its tip. A net flag is
    a box the pin's wire arrives at from the pin's side; a power symbol
    stands up (VCC) or down (GND). The kind is the net's (port_kind):
    a power net is never a box."""
    net = layout.circuit.net_of(*pin)
    if net is None:
        raise EditError(f"{pin[0]}.{pin[1]} is on no net")
    tip = layout.pin_tip(*pin)
    dx, dy = gdx * G, gdy * G
    from .place import negative_rail
    # a negative rail asked for where a ground would stand (a part hanging down to it)
    # is its own rail symbol turned down there (place.negative_rail)
    down = kind == "gnd" and negative_rail(net)
    kind = port_kind(net, "vcc" if down else kind)
    d = layout.pin_dir(*pin)
    default = BODY_DIR[kind]
    body = (0.0, -1.0) if down else (d if kind in ("net", "label") else default)
    angle = math.atan2(body[1], body[0]) - math.atan2(default[1], default[0])
    po = Port("", net.name, kind, _off_pin(tip[0] + dx, gdx, tip[0]), _off_pin(tip[1] + dy, gdy, tip[1]), angle)
    po.dx, po.dy = gdx, gdy
    return po


def _pinned_port(p: dict, layout: Layout | None = None, pulled: bool = True) -> Port:
    """A port pinned in layout.json. With the layout given, its kind is
    checked against the net: a boxed rail a pull read from an old sheet
    comes back as the symbol, standing up or down, and the report says
    so; its spot is the box's, which the placer may refuse. A flag the
    build itself pinned (`pulled` False: the layout is the tool's, not a
    person's) takes the kind the build gives a flag today. A plain label
    is raised to today's flag whoever drew it: a sheet drawn before the
    rule fails the gate on every rebuild while its labels stand."""
    kind, angle = p["kind"], p.get("angle", 0.0)
    if layout is not None:
        net = layout.circuit.net_of(*p["pin"])
        # A pasted block's terminal flag is drawn, but no one drew it as a rail:
        # the paste wired it to one. The display board's LDO pasted IN=+5V and
        # OUT=+3V3, and its three flags stayed boxes on rails through every
        # build. Those take the symbol; a drawn rail keeps the form it was drawn in.
        if net is not None and net.power and kind != port_kind(net) and not (pulled or (p.get("drawn") and not p.get("terminal"))):
            # a build's own record only: a pulled or pasted drawing keeps the
            # rail in the form it was drawn (a node board draws
            # GND ten times as a box and seven as a symbol on one sheet, and
            # the symbol is bigger than the box it replaced -- 18 ports on
            # the stepper board landed on a neighbour's flag). The rule
            # keeps its force where the placer draws the sheet.
            want = port_kind(net)
            layout.warnings.append(f"{p['pin'][0]}.{p['pin'][1]}: the sheet drew {net.name} as a box; drawn as its symbol")
            kind, angle = want, 0.0
        elif net is not None and net.power and kind == "label":
            # a plain label is the one form no rule keeps. One run spared a
            # pulled rail because a box and a symbol are different sizes and
            # the swap moved its neighbours; a label is neither, and the
            # rule says a power net is its symbol. A sheet drawn before
            # either rule cannot pass the gate while its labels come back.
            layout.warnings.append(f"{p['pin'][0]}.{p['pin'][1]}: the sheet drew {net.name} as a plain label; drawn as its symbol")
            kind, angle = port_kind(net), 0.0
        elif net is not None and not net.power and kind == "label" and port_kind(net) != "label":
            # a flag is a box, never a plain label (a hard
            # rule). It binds a pulled drawing too: the anchor point is the
            # same, so nothing moves, and a design drawn would
            # otherwise fail its own gate on every rebuild forever.
            kind = port_kind(net)
        elif net is not None and not net.power and not pulled and kind == "net":
            kind = port_kind(net)
    po = Port("", p["net"], kind, p["x"], p["y"], angle)
    po.dx, po.dy = p.get("dx"), p.get("dy")      # grids from the pin tip; the part carries its flag
    po.island = p.get("island", False)
    po.drawn = p.get("drawn", False)             # a spot read off a sheet (paste marks it; a pull is one whole)
    po.said = p.get("said", False)               # a spot a `port` command of sch edit gave
    return po


def band_rect(po: Port, body) -> tuple[float, float, float, float]:
    """The cells a port claims: a flag's drawn box exactly (its name sits
    inside it), so boxes on pins one grid apart stack in one column; a
    power symbol's drawn extent with no pad."""
    from .route import port_rect_at
    if po.kind != "net":
        return port_rect_at(po.net, po.kind, (po.x, po.y), body, pad=0.0)
    from .ports import _flag_box
    from .model import S
    _, pts, _ = _flag_box(po.net, (int(round(body[0])), int(round(body[1]))))
    xs = [po.x + x * S for x, _ in pts]
    ys = [po.y - y * S for _, y in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _port_body(po: Port) -> tuple[float, float]:
    default = BODY_DIR[po.kind]
    c, s = math.cos(po.angle), math.sin(po.angle)
    return (default[0] * c - default[1] * s, default[0] * s + default[1] * c)


def _spot_taken(layout: Layout, pin, po: Port, body, ignore=frozenset()) -> tuple:
    """The cells `po` would claim, and what holds them (None when free)."""
    cl: Claims = layout.claims
    rect = band_rect(po, body)
    # cells are centred on the grid, so a box 0.8 grid tall centred on a
    # pin straddles three cells and shares an edge cell with a box on the
    # next row: flag boxes may share cells with flag boxes. A real overlap
    # is still caught, by the checker, on the drawn extents.
    own = {f"{pin[0]}.{pin[1]}"}
    boxes = {q.id for q in layout.ports if q.kind in ("net", "label")}
    # a pin whose wire is drawn owns no lane past it: the lane is the room
    # its port would take, and its port is where the wire ends. An out
    # rail's symbol, standing on its row at the column past the buses, sat
    # in the lane of the ground pin two rows up whose wire had ended at
    # the bus (sensor-supply-out U1.8)
    # A spot of the drawing's, or one a `port` command gave, is asked that way; the build's
    # own pins are placed as they were
    served = wired_lanes(layout) if getattr(po, "drawn", False) or getattr(po, "said", False) else set()
    # the pin's own tip is where the symbol's wire starts: a symbol a grid out along the pin's
    # line touches that cell and is not on it
    skip = {cell_of(*layout.pin_tip(*pin))} if pin[0] in layout.placements else set()
    if cl.free(rect, ignore=own | boxes | set(ignore), net=po.net, lanes_ok=own | served, skip=skip):
        return rect, None
    why = _why_not_free(cl, [rect], own | boxes | set(ignore) | served, net=po.net, skip=skip)
    # a port in the way is named by what it is, not its id
    for q in layout.ports:
        if q.id in why:
            whose = next((f"{p[0]}.{p[1]}" for p, pid in layout.port_for.items() if pid == q.id), "?")
            why = why.replace(q.id, f"{q.id} ({q.net} of {whose})")
    return rect, why


def _drawn_port(layout: Layout, po: Port) -> bool:
    """A port that stands where the sheet has it, fitting or not."""
    return bool(getattr(po, "drawn", False) or getattr(layout, "pulled", None))


def _land(layout: Layout, pin, po: Port) -> None:
    """Set a pinned port's spot from its offset off the pin tip."""
    if getattr(po, "dx", None) is None:
        return
    t = layout.pin_tip(*pin)
    want = (t[0] + po.dx * G, t[1] + po.dy * G)
    drawn = _drawn_port(layout, po)
    if drawn and abs(po.x - want[0]) < G and abs(po.y - want[1]) < G:
        pass                # the part is where it was: the port stays where the sheet has it
    elif drawn:
        po.x, po.y = round(want[0], 4), round(want[1], 4)   # the part moved: same offset, no snap
    else:
        # onto the grid, and a half grid the offset asks for kept: a symbol
        # standing across its run is joined half a grid from its pin (`port`)
        hx, hy = po.dx - round(po.dx), po.dy - round(po.dy)
        po.x, po.y = round(snap(want[0] - hx * G) + hx * G, 4), round(snap(want[1] - hy * G) + hy * G, 4)
        if not hx:
            po.x = _off_pin(want[0], po.dx, t[0])
        if not hy:
            po.y = _off_pin(want[1], po.dy, t[1])
    # Snapping is for the build's own ports. A drawn sheet's pin tips
    # can sit on the half grid (motor-blocks J1), and snapping
    # every pinned port onto the full grid moved 49 of 66 by 1.27 mm
    # on a no-op edit; each kept wire's end then missed its port and
    # 26 of 84 wires were redrawn with nothing moved.


def _neg_down(layout: Layout, pin, po: Port) -> None:
    """A negative rail's symbol the placer stood under its pin's tip points
    down, its bar under the stub and its name under the bar (place.negative_rail):
    the placer asks for it as a rail, standing up, at the spot a ground would
    take. A pulled sheet keeps the way it was drawn."""
    from .place import negative_rail
    if po.kind != "vcc" or getattr(layout, "pulled", None) or pin[0] not in layout.placements:
        return
    net = layout.circuit.net_of(*pin)
    if not negative_rail(net):
        return
    if po.y < layout.pin_tip(*pin)[1] - 1e-6:
        po.angle = round(math.pi, 6)


def _pin_port(layout: Layout, pin, po: Port) -> str | None:
    """Place a pinned port where it was asked, exactly. Its cells are the
    box as drawn, no padding, so flags on neighbouring pins one grid
    apart sit in one column. The spot is free by construction when the
    part's lanes were laid (place._lane_len); if it is not, say so."""
    cl: Claims = layout.claims
    _neg_down(layout, pin, po)
    body = _port_body(po)
    _land(layout, pin, po)
    rect, why = _spot_taken(layout, pin, po, body)
    if why is not None:
        layout.warnings.append(f"{pin[0]}.{pin[1]}: pinned {po.net} port sits on something ({why})")
        # a pulled or pasted layout is the drawing, not advice (replay.py):
        # the port stands where the sheet has it and the checker reports
        # what it touches. Refusing here dropped the kept wire on the pin
        # and left it bare -- node board's Type-C carries a rail on two adjacent
        # pins, and drawn as symbols their rects touch (stepper board).
        # .. and which ports are the drawing's is a matter of record, not
        # of shape: paste marks every record it copies `drawn`, and a layout
        # a pull wrote is the drawing whole. The build's own pins, made when
        # a wire could not reach, are still refused when they do not fit.
        if not _drawn_port(layout, po):
            layout.port_refused = getattr(layout, "port_refused", []) + [f"port {pin[0]}.{pin[1]}: {po.net} port at ({po.x:g}, {po.y:g}) sits on something ({why})"]
            return None
    pid = layout.new_port_id()
    new = Port(pid, po.net, po.kind, round(po.x, 4), round(po.y, 4), round(po.angle, 6))
    new.pinned = True
    new.drawn = getattr(po, "drawn", False)
    new.box = getattr(po, "box", False)
    new.island = getattr(po, "island", False)
    cl.claim(rect, pid)
    cl.open_tip((po.x, po.y), (-body[0], -body[1]), pid, po.net)
    layout.ports.append(new)
    layout.port_for[tuple(pin)] = pid
    return pid


def finish(layout: Layout) -> None:
    """Ports for every unpinned power pin, the wires kept from last
    time, then the router for what is left."""
    install_wires(layout, phase="pins")
    for part in layout.circuit.parts.values():
        if part.ref in layout.placements:
            place_ports(layout, part.ref)
    install_wires(layout, phase="ports")
    settle(layout)
    _unsay_redrawn_alike(layout)


def _unsay_redrawn_alike(layout: Layout) -> None:
    """A `redrawn:` line for a kept wire the router drew again exactly as it
    was is not news: two SVF_LP wires were "redrawn" on every svf edit,
    the same each time."""
    kept = getattr(layout, "kept_wires", None) or []
    now = {(w.net, tuple((round(p[0], 3), round(p[1], 3)) for p in w.points)) for w in layout.wires}

    def alike(line: str) -> bool:
        m = re.match(r"redrawn: (\S+) wire (\d+): ", line)
        if not m or int(m.group(2)) >= len(kept):
            return False
        d = kept[int(m.group(2))]
        pts = tuple((round(p[0], 3), round(p[1], 3)) for p in d["points"])
        return d.get("net") == m.group(1) and ((m.group(1), pts) in now or (m.group(1), pts[::-1]) in now)
    layout.warnings[:] = [w for w in layout.warnings if not alike(w)]


def _band_port(layout: Layout, pin) -> Port:
    """The port for a pin the router left bare: its band spot, or the
    first one past it that fits. Nothing is claimed here; reclaim lays
    the map again and installs what this returns."""
    from .place import flag_steps
    d = layout.pin_dir(*pin)
    cl: Claims = layout.claims
    own = {f"{pin[0]}.{pin[1]}"}
    boxes = {q.id for q in layout.ports if q.kind in ("net", "label")}
    for k in flag_steps():
        po = pin_request(layout, pin, k * round(d[0]), k * round(d[1]))
        body = BODY_DIR[po.kind] if po.kind not in ("net", "label") else d
        if cl.free(band_rect(po, body), ignore=own | boxes, net=po.net, lanes_ok=own):
            return po
    return pin_request(layout, pin, flag_steps()[0] * round(d[0]), flag_steps()[0] * round(d[1]))


def settle(layout: Layout) -> None:
    """Route; a pin left bare (its flag was wanted only after a wire had
    crossed its band) is pinned at its band spot and the sheet is routed
    again from the placements. One retry: the second pass knows every
    flag before any wire is drawn."""
    from . import route
    route.route(layout)          # ends with route.audit: layout.bare is current
    if not layout.bare:
        return
    from . import pinstack
    one = pinstack.folder(layout.circuit)
    for pin in list(layout.bare):
        if any(tuple(p) == pin for p, _ in getattr(layout, "pinned", [])):
            continue
        if one(pin) != pin:
            # a stacked pad is its stack's drawn pin (sch/pinstack.py): that pin's
            # flag is its flag. Each pad flagged on its own put three OUT flags on
            # one tip, and the sheet named two of them N$ (lt3092-remote-limiter)
            continue
        d = layout.pin_dir(*pin)
        po = _band_port(layout, pin)            # three grids out, then past what holds the row
        po.auto = True                      # the build's flag, not the user's: not saved, not carried
        po.island = True                    # it exists because wiring failed: nothing wires to it
        layout.pinned = getattr(layout, "pinned", []) + [(pin, po)]
        layout.warnings.append(f"{pin[0]}.{pin[1]}: {'its symbol pinned' if po.kind != 'net' else 'flagged'} on the second pass")
    reclaim(layout)
    install_wires(layout, phase="pins")
    for part in layout.circuit.parts.values():
        if part.ref in layout.placements:
            place_ports(layout, part.ref)
    install_wires(layout, phase="ports")
    route.route(layout)


# --- commands -------------------------------------------------------------

class EditError(Exception):
    pass


def _ref(layout: Layout, ref: str) -> Placement:
    if ref not in layout.placements:
        raise EditError(f"{ref}: not on the sheet")
    return layout.placements[ref]


def _pin(layout: Layout, word: str):
    if "." not in word:
        raise EditError(f"{word}: want REF.PIN")
    ref, pin = word.split(".", 1)
    _ref(layout, ref)
    from .circuit import _resolve_pin
    num = _resolve_pin(layout.circuit.parts[ref], pin)
    if num is None:
        raise EditError(f"{ref} has no pin {pin}")
    return (ref, num)


def _unclaim(layout: Layout, ref: str) -> None:
    cl: Claims = layout.claims
    cl.lift(ref)
    for c in [c for c, o in cl.lanes.items() if o.startswith(ref + ".")]:
        del cl.lanes[c]
    for c in [c for c, o in cl.loops.items() if o.startswith(ref + ".")]:
        del cl.loops[c]


def _own(layout: Layout, ref: str):
    """(ignore, lanes_ok) for judging this part's own cells. A part's own
    ports travel with it, so they are never in its way: J14's own +12V
    symbol refused every move of J14 toward its diode (test board)."""
    ignore = {ref} | {f"{ref}.{q.number}" for q in layout.circuit.parts[ref].comp.symbol.pins}
    ignore |= {pid for pin, pid in getattr(layout, "port_for", {}).items() if pin[0] == ref}
    return ignore, served_pins(layout.circuit, ref) | wired_lanes(layout)


# --- the drawn wires, as the commands see them ------------------------------
# A lane is the room a pin's flag or symbol would take. Once the pin's wire is drawn the
# lane keeps room for nothing: it holds no part and no port out, and the wire itself does,
# by the measure the written sheet is checked with (check.invariant).

def _stands(w: dict) -> bool:
    """A kept wire the next drawing still has: not handed to the router by a command."""
    return len(w.get("points") or []) >= 2 and not any(
        list(e)[:2] == ["pin", "(unwired)"] for e in (w.get("end1") or (), w.get("end2") or ()))


def _standing_wires(layout: Layout) -> set[int]:
    """The kept wires the next drawing still has, by index: not handed to the router, and
    joined onto no wire that was (install drops a tee whose wire is not kept)."""
    kept = getattr(layout, "kept_wires", None) or []
    up = {i for i, w in enumerate(kept) if _stands(w)}
    while True:
        down = {i for i in up for e in (kept[i].get("end1"), kept[i].get("end2")) if e and e[0] == "wire" and e[1] not in up}
        if not down:
            return up
        up -= down


def wired_later(layout: Layout) -> set[tuple]:
    """The pins a `wire` command later in this list names as an end. A list is one edit: the
    wire such a pin has now is replaced before anything is drawn, and its lane is the room
    of a flag it will not take. Read from the commands still to run (layout.later)."""
    memo = getattr(layout, "_later_memo", None)
    later = getattr(layout, "later", None) or []
    if memo is not None and memo[0] == len(later):
        return memo[1]
    out = set()
    for line in later:
        words = line.split()
        if len(words) < 3 or words[0].lower() != "wire":
            continue
        for word in (words[1], words[-1]):
            if "." in word and not word.startswith("@") and "=" not in word and "," not in word:
                try:
                    out.add(tuple(_pin(layout, word)))
                except EditError:
                    pass
    layout._later_memo = (len(later), out)
    return out


def ported_later(layout: Layout) -> set[str]:
    """The ports a `port`, `unport` or `tap` later in this list moves or takes off, by id: the
    spot each stands on now is not one it keeps."""
    out = set()
    for line in getattr(layout, "later", None) or []:
        words = line.split()
        if len(words) > 1 and words[0].lower() in ("port", "unport", "tap"):
            try:
                pid = getattr(layout, "port_for", {}).get(tuple(_pin(layout, words[1])))
            except EditError:
                continue
            if pid is not None:
                out.add(pid)
    return out


def _replaced_later(layout: Layout) -> set[int]:
    """The kept wires a later `wire` of this list replaces: each one ending on a pin it names,
    and what joins them."""
    later = wired_later(layout)
    kept = getattr(layout, "kept_wires", None) or []
    out = {i for i, w in enumerate(kept) for e in (w.get("end1"), w.get("end2")) if e and e[0] == "pin" and (e[1], e[2]) in later}
    grew = bool(out)
    while grew:
        grew = False
        for i, w in enumerate(kept):
            if i not in out and any(e and e[0] == "wire" and e[1] in out for e in (w.get("end1"), w.get("end2"))):
                out.add(i); grew = True
    return out


def wired_lanes(layout: Layout) -> set[str]:
    """`REF.PIN` of every pin a standing kept wire ends on, or a later `wire` of the list names."""
    up = _standing_wires(layout)
    return {f"{e[1]}.{e[2]}" for i, w in enumerate(getattr(layout, "kept_wires", None) or []) if i in up
            for e in (w.get("end1"), w.get("end2")) if e and e[0] == "pin"} | {f"{r}.{n}" for r, n in wired_later(layout)}


def _wires_of(layout: Layout, refs=(), pins=()) -> set[int]:
    """The kept wires that go with these parts (or these pins and their ports) when they are
    lifted: each one with an end on them, and every wire joined onto one of those."""
    kept = getattr(layout, "kept_wires", None) or []
    refs, pins = set(refs), {tuple(p) for p in pins}
    out = {i for i, w in enumerate(kept) for e in (w.get("end1"), w.get("end2"))
           if e and e[0] in ("pin", "port") and (e[1] in refs or (e[1], e[2]) in pins)}
    grew = bool(out)
    while grew:
        grew = False
        for i, w in enumerate(kept):
            if i not in out and any(e and e[0] == "wire" and e[1] in out for e in (w.get("end1"), w.get("end2"))):
                out.add(i); grew = True
    return out


def _wire_pin(layout: Layout, i: int, seen=None) -> str | None:
    """A pin `unwire` takes this kept wire by: one it ends on, else one the wire it joins ends on."""
    kept = getattr(layout, "kept_wires", None) or []
    seen = seen if seen is not None else set()
    if i in seen or not (0 <= i < len(kept)):
        return None
    seen.add(i)
    ends = [e for e in (kept[i].get("end1"), kept[i].get("end2")) if e]
    for e in ends:
        if e[0] == "pin":
            return f"{e[1]}.{e[2]}"
    for e in ends:
        if e[0] == "wire":
            got = _wire_pin(layout, e[1], seen)
            if got:
                return got
    return None


def _wire_said(layout: Layout, i: int) -> str:
    """A kept wire named by its net and ends, and the commands that move it out of the way."""
    w = (getattr(layout, "kept_wires", None) or [])[i]
    def end(e):
        if not e:
            return "an open end"
        if e[0] == "pin":
            return f"{e[1]}.{e[2]}"
        if e[0] == "port":
            return f"{e[1]}.{e[2]}'s port"
        return "a tee" if e[0] == "wire" else "an open end"
    pin = _wire_pin(layout, i)
    how = f"`unwire {pin}` hands it to the router, `wire {pin} ...` sets its path" if pin else "`wire` sets its path"
    return f"the {w.get('net')} wire from {end(w.get('end1'))} to {end(w.get('end2'))} ({how})"


def wires_through(layout: Layout, rects, tips=(), off=frozenset()) -> list[int]:
    """The standing kept wires, `off` aside, with a segment passing through one of these
    boxes: inside it and not along its edge, not ending on one of `tips`, longer than a jog.
    check.invariant's measure, so a command is refused for what the guard would refuse."""
    kept = getattr(layout, "kept_wires", None) or []
    if not rects:
        return []
    off = set(off) | _replaced_later(layout)
    bx0, by0 = min(r[0] for r in rects), min(r[1] for r in rects)
    bx1, by1 = max(r[2] for r in rects), max(r[3] for r in rects)
    e = 0.01
    hit = []
    up = _standing_wires(layout)
    for i, w in enumerate(kept):
        if i in off or i not in up:
            continue
        pts = w["points"]
        if max(p[0] for p in pts) < bx0 or min(p[0] for p in pts) > bx1 or max(p[1] for p in pts) < by0 or min(p[1] for p in pts) > by1:
            continue
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if abs(x1 - x2) + abs(y1 - y2) < 1.3:
                continue
            if any(abs(x - tx) < 1e-3 and abs(y - ty) < 1e-3 for (x, y) in ((x1, y1), (x2, y2)) for (tx, ty) in tips):
                continue
            for (rx0, ry0, rx1, ry1) in rects:
                if abs(y1 - y2) < 1e-6:
                    inside = ry0 + e < y1 < ry1 - e and min(x1, x2) < rx1 - e and max(x1, x2) > rx0 + e
                else:
                    inside = rx0 + e < x1 < rx1 - e and min(y1, y2) < ry1 - e and max(y1, y2) > ry0 + e
                if inside:
                    hit.append(i); break
            else:
                continue
            break
    return hit


def wire_map(layout: Layout, off=frozenset()) -> Claims:
    """The claims map with the standing kept wires on it, `off` aside: what a wire laid by
    command is judged on. A view: the parts, tips and lanes are the layout's own map, the
    wires are this one's, so a part or port judged after it is not refused for a wire's cell."""
    import copy
    view = copy.copy(layout.claims)
    view.wire, view.wire_of = {}, {}
    off = set(off) | _replaced_later(layout)
    up = _standing_wires(layout)
    for i, w in enumerate(getattr(layout, "kept_wires", None) or []):
        if i not in off and i in up and w.get("net"):
            view.add_wire(w["net"], [tuple(p) for p in w["points"]], -1 - i)
    return view


def _part_overlaps(layout: Layout, ref: str) -> set[tuple[str, bool]]:
    """What this part, where it stands now, is drawn over: (the part or port, whether it is
    only this part's labels that reach it). Drawn extents, box against box, as the written
    sheet is checked (check.invariant); only what the cell map has near it is measured."""
    from .claims import rect_cells
    from .place import part_item
    from .scene import item_rects, item_text_rects, port_item
    cl: Claims = layout.claims
    it = part_item(layout, ref)
    body, labels = item_rects(it, texts=False), item_text_rects(it)
    mine = {pid for pin, pid in getattr(layout, "port_for", {}).items() if pin[0] == ref}
    near = set()
    for r in body + labels:
        for c in rect_cells((r[0] - CELL, r[1] - CELL, r[2] + CELL, r[3] + CELL)):
            for o in (cl.owner.get(c), cl.tips.get(c)):
                if o is not None and o != ref and o not in mine:
                    near.add(o)
    ports = {q.id: q for q in layout.ports}
    out = set()
    hits = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
    for o in near:
        if o in layout.placements:
            theirs = item_rects(part_item(layout, o))
        elif o in ports:
            theirs = item_rects(port_item(ports[o]))
        else:
            continue
        if any(hits(a, b) for a in body for b in theirs):
            out.add((o, False))
        elif any(hits(a, b) for a in labels for b in theirs):
            out.add((o, True))
    return out


def _named(layout: Layout, o: str) -> str:
    """A part by its ref, a port by what it is."""
    if o in layout.placements:
        return o
    po = next((q for q in layout.ports if q.id == o), None)
    whose = next((f"{p[0]}.{p[1]}" for p, pid in layout.port_for.items() if pid == o), None)
    if po is None:
        return o
    return f"the {po.net} {'flag' if po.kind in ('net', 'label') else 'symbol'}" + (f" of {whose}" if whose else "")


def _standing(layout: Layout, ref: str) -> tuple[set, set]:
    """What `ref` was drawn through and over when this command list first touched it: the
    wires (kept-wire entries, by identity) and the parts and ports. A command is judged on what it adds to that, so
    `text R11 below; move R11 0 2` may pass through a stance that only the pair of them clears."""
    memo = layout.__dict__.setdefault("_standing", {})
    if ref not in memo:
        kept = getattr(layout, "kept_wires", None) or []
        memo[ref] = ({id(kept[i]) for i in _part_on_wires(layout, [ref])}, _part_overlaps(layout, ref))
    return memo[ref]


def _labels_first(ref: str) -> str:
    return f"`text {ref} above|below|left|right` or `text {ref} [ref|value] DX DY` moves them first"


def _part_on_wires(layout: Layout, refs) -> list[int]:
    """The standing wires these parts, where they stand now, are drawn through. Their own
    wires go with them and are not asked."""
    from .scene import item_rects
    from .place import part_item
    off = _wires_of(layout, refs=refs)
    hit: list[int] = []
    for r in refs:
        it = part_item(layout, r)
        hit += wires_through(layout, item_rects(it), [(tx, ty) for _, _, tx, ty in it.pins], off)
    return sorted(set(hit))


def turned(old: Placement, new: Placement) -> bool:
    """Whether the change from `old` to `new` turns or mirrors the part.
    Angles within a millionth of a radian are one angle: `put` rounds
    radians to six places and the build stores pi whole, so `put R5` at
    R5's own spot read as a turn and dropped its flag (highside-out)."""
    return abs(new.angle - old.angle) > 1e-6 or new.hflip != old.hflip


def carried_ports(pinned: list, ref: str, old: Placement, new: Placement) -> list:
    """The pinned list once `ref` stands at `new`: its ports ride along
    with a move; a turn or a mirror hands them back to place_ports, since
    their offsets no longer hold. `where` scores a spot through this too,
    so it ranks the drawing `edit` would make: scored with U1's ports left
    where they were, `where` ranked highside-out's chip on a sheet no edit
    could draw."""
    import copy
    dx, dy = new.x - old.x, new.y - old.y
    out = []
    for pin, po in pinned:
        if pin[0] != ref:
            out.append((pin, po)); continue
        if turned(old, new):
            continue
        if getattr(po, "x", None) is not None and getattr(po, "y", None) is not None:
            po = copy.copy(po)                 # a shared request object would carry the shift into every layout holding it
            po.x, po.y = round(po.x + dx, 4), round(po.y + dy, 4)
        out.append((pin, po))
    return out


def _carry_ports(layout: Layout, ref: str, old: Placement) -> None:
    new = layout.placements[ref]
    if turned(old, new):
        for pin, _po in getattr(layout, "pinned", []):
            if pin[0] == ref:
                pid = layout.port_for.pop(tuple(pin), None)
                if pid is not None:
                    layout.claims.lift(pid)
    layout.pinned = carried_ports(getattr(layout, "pinned", []), ref, old, new)
    if not turned(old, new) and os.environ.get("SCH_CARRY_OFFSET", "1") != "0":
        # carried whole, a port keeps where it stood off its pin, not the offset
        # it was once asked for: a record whose ask (a grid and a half under the
        # dock mini's C14) no longer matched where it stood landed by the ask
        # on the next move, a grid lower, and the block's tile went stale
        out = []
        for pin, po in layout.pinned:
            if pin[0] == ref and getattr(po, "dx", None) is not None and getattr(po, "x", None) is not None:
                t = layout.pin_tip(*pin)
                po.dx, po.dy = round((po.x - t[0]) / G, 4), round((po.y - t[1]) / G, 4)
            out.append((pin, po))
        layout.pinned = out
    if not turned(old, new) and os.environ.get("SCH_CARRY_CLAIMS", "1") != "0":
        # ... and its cells go with it. Left on the map where the part had
        # stood until the edit's last reclaim, a flag that had moved away
        # still refused whatever landed there later in the same list: pack
        # moves every block out and back, and dock-h503's line-in jack came
        # back onto the spot the charger's CC2 flag had left ('J4: free?
        # owner PORT467'), so the whole pack was refused
        import copy
        from .claims import rect_cells
        for pin, po in layout.pinned:
            pid = getattr(layout, "port_for", {}).get(tuple(pin)) if pin[0] == ref else None
            if pid is None or getattr(po, "x", None) is None:
                continue
            moved = copy.copy(po)
            _land(layout, pin, moved)
            layout.claims.lift(pid)
            for c in rect_cells(band_rect(moved, _port_body(moved))):
                layout.claims.owner.setdefault(c, pid)


def _in_the_way(layout: Layout, ref: str) -> tuple[set, set]:
    """What the part's cells, where it stands now, collide with: the
    parts, and everything else (a pin's lane, a pinned port)."""
    from .claims import rect_cells
    cl: Claims = layout.claims
    ignore, lanes_ok = _own(layout, ref)
    parts, other = set(), set()
    for r in _reserve_rects(layout, ref):
        for c in rect_cells(r):
            o = cl.owner.get(c)
            if o is not None and o not in ignore:
                (parts if o in layout.placements else other).add(o)
            t = cl.tips.get(c)
            if t is not None and t not in ignore:
                parts.add(t)
            lo = cl.lanes.get(c)
            if lo is not None and lo not in ignore and lo not in lanes_ok:
                other.add(f"lane {lo}")
            lo = cl.loops.get(c)
            if lo is not None and lo not in ignore and lo not in lanes_ok:
                other.add(f"loop {lo}")
    return parts, other


PART_GAP = 0.25     # mm two parts' pieces keep apart when they share a cell's edge


def _cells_shared_only(layout: Layout, ref: str, rects, cells, ignore, lanes_ok) -> bool:
    """Whether every new collision is only a cell two parts' outlines both
    reach into, their pieces themselves a gap apart. A cell is 1.27 mm and
    claimed by whatever touches it, so a lying resistor (body +-1.016 mm)
    claims a cell on each side of its row, and two of them lying on rows
    one grid apart claim the one cell between with 0.5 mm of paper
    between the bodies: `move R1 -6 0` under R2 on a differential pair
    (5p49v6965-hcsl-receiver, lvcmos-cmosd, lvpecl-33-y) was refused
    'free? owner R2' for a column the datasheet draws. Judged on the
    pieces, never the placer's own choice of spot. SCH_EDIT_SHARED_CELL=0
    keeps the cell test alone."""
    import os
    from .claims import center, rect_cells
    if os.environ.get("SCH_EDIT_SHARED_CELL", "1") == "0":
        return False
    cl: Claims = layout.claims
    others: dict[str, list] = {}

    def hits(a, b):
        return (a[0] < b[2] + PART_GAP and b[0] < a[2] + PART_GAP
                and a[1] < b[3] + PART_GAP and b[1] < a[3] + PART_GAP)

    def inside(r, k):
        x, y = center(k)
        return r[0] < x + CELL / 2 and x - CELL / 2 < r[2] and r[1] < y + CELL / 2 and y - CELL / 2 < r[3]

    def dot(k):
        x, y = center(k)
        return (x - 0.1, y - 0.1, x + 0.1, y + 0.1)

    # the cells themselves: a cell box's float edge also reaches the next
    # cell over, so each cell the trial refused is read with its neighbours
    found = {k for c in cells for k in rect_cells((center(c)[0] - CELL / 2, center(c)[1] - CELL / 2,
                                                   center(c)[0] + CELL / 2, center(c)[1] + CELL / 2))
             if not cl.free(dot(k), ignore=ignore, lanes_ok=lanes_ok)
             and any(inside(r, k) for r in rects)}
    if not found:
        return False
    for c in found:
        o = cl.owner.get(c)
        if o is None or o in ignore or o not in layout.placements:
            return False
        box = (center(c)[0] - CELL / 2, center(c)[1] - CELL / 2, center(c)[0] + CELL / 2, center(c)[1] + CELL / 2)
        if not cl.free(dot(c), ignore=ignore | {o}, lanes_ok=lanes_ok):
            return False                        # a wire, a lane or a tip as well: refused as before
        if o not in others:
            others[o] = _reserve_rects(layout, o)
        mine = [r for r in rects if hits(r, box)]
        theirs = [r for r in others[o] if hits(r, box)]
        if any(hits(a, b) for a in mine for b in theirs):
            return False
    return True


def _trial(layout: Layout, ref: str, change, shove: bool = False) -> list[str]:
    """Apply a placement change if the part's new cells are free of
    everything but its own claims; otherwise restore and say what is
    there. With `shove`, parts in the way are pushed along their row
    first (see _shove); returns what was pushed."""
    from .claims import center, rect_cells
    cl: Claims = layout.claims
    old = layout.placements[ref]
    held = {c for r in _reserve_rects(layout, ref) for c in rect_cells(r)}     # the cells it stands on now
    stood_on, over = _standing(layout, ref)                                     # ... and the wires and parts it is drawn over
    new = Placement(ref, old.x, old.y, old.angle, old.hflip, old.text_side,
                    getattr(old, "texts", None), getattr(old, "absorbed", None))
    change(new)
    if turned(old, new):
        new.texts = new.absorbed = None     # label spots and an adopted symbol's turn are the old stance's
    _unclaim(layout, ref)
    layout.placements[ref] = new
    _align(layout, ref)         # first pin tip onto the grid, as the placer does; a raw mm lands every pin off-cell
    ignore, lanes_ok = _own(layout, ref)
    rects = _reserve_rects(layout, ref)
    bad = [r for r in rects if not cl.free(r, ignore=ignore, lanes_ok=lanes_ok)]
    if bad:
        # judged on what it adds: a cell the part stood on before is not a
        # new collision. `rot D4 270` on powerin-12-24v, a turn in place,
        # was refused by U1.8's HGATE flag, which D4's text touched at 90
        # as well; the drawing's standing overlaps are the report's
        def one(c):
            x, y = center(c)
            return (x - CELL / 2, y - CELL / 2, x + CELL / 2, y + CELL / 2)
        new_cells = [c for r in bad for c in rect_cells(r)
                     if c not in held and not cl.free(one(c), ignore=ignore, lanes_ok=lanes_ok)]
        if not new_cells or _cells_shared_only(layout, ref, rects, new_cells, ignore, lanes_ok):
            bad = []
    if bad and shove:
        return _shove(layout, ref, old)
    if bad:
        from .place import part_item
        from .scene import item_text_rects
        labels = set(item_text_rects(part_item(layout, ref)))
        layout.placements[ref] = old
        why = _why_not_free(cl, bad, ignore | lanes_ok)
        _claim_part(layout, ref)
        if all(r in labels for r in bad):
            # the part fits and its labels do not: said so, with the command that moves them
            raise EditError(f"{ref}: no — its labels would stand on something ({why}); {_labels_first(ref)}")
        raise EditError(f"{ref}: no — {why}; `sch where ... {ref} --at {new.x:.2f} {new.y:.2f}` finds the closest spot that works, or --shove")
    kept = getattr(layout, "kept_wires", None) or []
    through = [i for i in _part_on_wires(layout, [ref]) if id(kept[i]) not in stood_on]
    fresh = sorted(_part_overlaps(layout, ref) - over)
    if through or fresh:
        layout.placements[ref] = old
        _claim_part(layout, ref)
        if through:
            raise EditError(f"{ref}: no — it would stand on " + "; ".join(_wire_said(layout, i) for i in through[:3]))
        on = ", ".join(_named(layout, o) for o, _l in fresh[:3])
        if all(l for _o, l in fresh):
            raise EditError(f"{ref}: no — its labels would be drawn over {on}; {_labels_first(ref)}")
        raise EditError(f"{ref}: no — it would be drawn over {on}; `sch where ... {ref} --at {new.x:.2f} {new.y:.2f}` finds the closest spot that works")
    _carry_ports(layout, ref, old)
    _claim_part(layout, ref)
    return []


def shift_kept_wires(layout, refs, dx: float, dy: float) -> int:
    """Move the drawn wires that belong to a group with it: every kept wire
    whose pin and port ends are all on the group's parts, and whose joins
    land only on wires that move too. A wire that reaches outside stays and
    the router draws it again. Returns how many moved. Without it a block
    move threw away every wire the block was drawn with -- 910 of them on
    the test board's repack, the stepper's buses among them."""
    kept = getattr(layout, "kept_wires", None) or []
    group = set(refs)
    ok = []
    for w in kept:
        ends = [e for e in (w.get("end1"), w.get("end2")) if e]
        pin_ends = [e for e in ends if e[0] in ("pin", "port")]
        ok.append(all(e[1] in group for e in pin_ends) and any(e[0] in ("pin", "port", "wire") for e in ends))
    changed = True
    while changed:
        changed = False
        for i, w in enumerate(kept):
            if not ok[i]:
                continue
            for e in (w.get("end1"), w.get("end2")):
                if e and e[0] == "wire" and not (0 <= e[1] < len(kept) and ok[e[1]]):
                    ok[i] = False; changed = True; break
    # a group of joins with no pin in the group at all is not the group's
    touches = [any(e and e[0] in ("pin", "port") and e[1] in group for e in (w.get("end1"), w.get("end2"))) for w in kept]
    grew = True
    reach = set(i for i, t in enumerate(touches) if t and ok[i])
    while grew:
        grew = False
        for i, w in enumerate(kept):
            if ok[i] and i not in reach and any(e and e[0] == "wire" and e[1] in reach for e in (w.get("end1"), w.get("end2"))):
                reach.add(i); grew = True
    for i in reach:
        kept[i]["points"] = [[round(x + dx, 4), round(y + dy, 4)] for x, y in kept[i]["points"]]
    return len(reach)


def _group_move(layout: Layout, refs: list[str], dx: float, dy: float) -> None:
    """Shift several parts as one rigid body. Each is judged only against
    what is not in the group, on the final state; a refusal restores all."""
    cl: Claims = layout.claims
    for r in refs:
        _ref(layout, r)
    olds = {r: layout.placements[r] for r in refs}
    stood_on = set().union(*(_standing(layout, r)[0] for r in refs))
    for r in refs:
        _unclaim(layout, r)
    ignore, lanes_ok = set(), set()
    for r in refs:
        i, l = _own(layout, r)
        ignore |= i; lanes_ok |= l
    for r in refs:
        o = olds[r]
        # the remembered markings and the adopted symbol's own turn move with
        # the part; rebuilt from x, y and angle alone, a block move printed the
        # stepper caps' values over their refdes again (test board repack)
        layout.placements[r] = Placement(r, round(o.x + dx, 4), round(o.y + dy, 4), o.angle, o.hflip, o.text_side,
                                         getattr(o, "texts", None), getattr(o, "absorbed", None))
    # one grid correction for the whole group, read off its first part: a
    # block drawn in KiCad sits on the 1.27 mm half grid, and aligning each
    # part on its own pushed the stepper's parts half a grid apart and threw
    # its wires away
    first = refs[0]
    before = (layout.placements[first].x, layout.placements[first].y)
    _align(layout, first)
    cx, cy = layout.placements[first].x - before[0], layout.placements[first].y - before[1]
    for r in refs[1:]:
        pl = layout.placements[r]
        pl.x, pl.y = round(pl.x + cx, 4), round(pl.y + cy, 4)
    dx, dy = dx + cx, dy + cy
    bad = {r: [x for x in _reserve_rects(layout, r) if not cl.free(x, ignore=ignore, lanes_ok=lanes_ok)] for r in refs}
    bad = {r: b for r, b in bad.items() if b}
    if bad:
        why = "; ".join(f"{r}: {_why_not_free(cl, b, ignore | lanes_ok)}" for r, b in bad.items())
        layout.placements.update(olds)
        for r in refs:
            _claim_part(layout, r)
        raise EditError(f"group: no — {why}")
    kept = getattr(layout, "kept_wires", None) or []
    through = [i for i in _part_on_wires(layout, refs) if id(kept[i]) not in stood_on]
    if through:
        layout.placements.update(olds)
        for r in refs:
            _claim_part(layout, r)
        raise EditError("group: no — it would stand on " + "; ".join(_wire_said(layout, i) for i in through[:3]))
    for r in refs:
        # a block's drawn ports ride along as a single part's do; left at their
        # sheet spot, a repack of the test board left every +3V3 and GND
        # symbol behind and 30 pins bare
        _carry_ports(layout, r, olds[r])
        _claim_part(layout, r)
    shift_kept_wires(layout, refs, dx, dy)


# --- shove ---------------------------------------------------------------

PUSH_MAX = 8        # grids a part is pushed along its row before giving up
PUSH_DEPTH = 2      # a pushed part may push another, that one another; no further


def _snapshot(layout: Layout):
    import copy
    return dict(layout.placements), copy.deepcopy(layout.claims)


def _restore(layout: Layout, snap) -> None:
    layout.placements, layout.claims = snap[0], snap[1]


def _shove(layout: Layout, ref: str, old: Placement) -> list[str]:
    """`ref` already stands at its new place, unclaimed. Push every part
    it collides with along that part's row (x only, away from ref), one
    grid at a time, a pushed part pushing the next up to PUSH_DEPTH.
    Anything that is not a part in the way — a pin's lane, a pinned
    port — is a refusal: sliding a part into a pin's way is not a
    solution. All or nothing: a failed shove leaves the sheet as it was."""
    parts, other = _in_the_way(layout, ref)
    # a port in the way comes back among the parts by its PORT name; it is not a placement and cannot be pushed (keys-mini R1: KeyError PORT10)
    other = sorted(set(other) | {b for b in parts if b not in layout.placements})
    parts = [b for b in parts if b in layout.placements]
    if other:
        layout.placements[ref] = old
        _claim_part(layout, ref)
        raise EditError(f"{ref}: in the way: {', '.join(sorted(other))} — shove moves parts only")
    snap = _snapshot(layout)
    _claim_part(layout, ref)                      # the pushed parts keep clear of it
    moved: list[str] = []
    x = layout.placements[ref].x
    for b in sorted(parts):
        d = 1 if layout.placements[b].x >= x else -1
        pushed = _push(layout, b, d, 0, frozen={ref})
        if pushed is None:
            _restore(layout, snap)
            layout.placements[ref] = old
            _claim_part(layout, ref)
            raise EditError(f"{ref}: {b} has no room on its row ({PUSH_MAX} grids {'right' if d > 0 else 'left'} tried)")
        moved += pushed
    return moved


def _push(layout: Layout, ref: str, d: int, depth: int, frozen: set) -> list[str] | None:
    """Slide `ref` along its row in direction d (+1 right) until its claim
    is free, pushing parts it meets when depth allows; `frozen` parts
    (the pusher and everything already pushed) stay put. Returns what
    moved ("C4 2 right" ...), or None with the sheet untouched."""
    cl: Claims = layout.claims
    start = layout.placements[ref]
    _unclaim(layout, ref)
    for k in range(1, PUSH_MAX + 1):
        layout.placements[ref] = Placement(ref, round(start.x + k * d * G, 4), start.y, start.angle, start.hflip, start.text_side)
        parts, other = _in_the_way(layout, ref)
        if other or parts & frozen:
            continue
        if not parts:
            _claim_part(layout, ref)
            return [f"{ref} {k} {'right' if d > 0 else 'left'}"]
        if depth >= PUSH_DEPTH:
            continue
        snap = _snapshot(layout)
        _claim_part(layout, ref)                  # what it pushes keeps clear of it
        moved: list[str] = []
        for b in sorted(parts):
            sub = _push(layout, b, d, depth + 1, frozen | {ref})
            if sub is None:
                moved = None
                break
            moved += sub
        if moved is None:
            _restore(layout, snap)                # ref unclaimed again, at k
            continue
        return moved + [f"{ref} {k} {'right' if d > 0 else 'left'}"]
    layout.placements[ref] = start
    _claim_part(layout, ref)
    return None


def _report(out, moved: list[str]) -> None:
    if moved:
        print("shoved: " + ", ".join(moved), file=out)


def _alone_in_block(layout: Layout, pin) -> bool:
    """A flag `port` pins is an island, nothing wiring to it, unless another
    pin of its net stands in its block; that pin joins the flag's wire rather
    than taking a flag of its own. As an island, `port R2.2 -2 -1` on the test
    board's divider sent R3.1 twelve grids up to a second VBUS_SENSE flag."""
    net = layout.circuit.net_of(*pin)
    if net is None:
        return True
    blocks = getattr(layout, "blocks", {}) or {}
    mates = next((set(refs) for refs in blocks.values() if pin[0] in refs), {pin[0]})
    return not any(tuple(q) != tuple(pin) and q[0] in mates for q in net.pins)


def _cut_kept(layout: Layout, cut: set) -> int:
    """Take these kept wires out, and every wire joined to one of them; the
    joins left are renumbered. Returns how many went."""
    wires = getattr(layout, "kept_wires", None) or []
    grew = bool(cut)
    while grew:
        grew = False
        for i, w in enumerate(wires):
            if i not in cut and any(e and e[0] == "wire" and e[1] in cut for e in (w.get("end1"), w.get("end2"))):
                cut.add(i); grew = True
    if not cut:
        return 0
    at = {i: n for n, i in enumerate(i for i in range(len(wires)) if i not in cut)}
    kept = [w for i, w in enumerate(wires) if i not in cut]
    for w in kept:
        for k in ("end1", "end2"):
            if w.get(k) and w[k][0] == "wire":
                w[k] = ["wire", at[w[k][1]], *w[k][2:]]
    layout.kept_wires = kept
    return len(cut)


def _move_terminal(layout: Layout, pin) -> int:
    """`port` on a flagged net moves its terminal to `pin`. The kept wires
    that ran to the old one go: those ending on a port the build hung off
    another pin, and those ending on `pin` short of its own port. Kept, the
    pin read as drawn, the router dropped its new port as unreached and hung
    the flag off the old pin again (vref-tlv9002-3v3's C2.1)."""
    net = layout.circuit.net_of(*pin)
    if net is None or not getattr(net, "terminal", False):
        return 0
    person = {tuple(p) for p, _po in getattr(layout, "pinned", [])}
    others = {tuple(q) for q in net.pins if tuple(q) != pin and tuple(q) not in person}
    cut = set()
    for i, w in enumerate(getattr(layout, "kept_wires", None) or []):
        ends = [tuple(e) for e in (w.get("end1"), w.get("end2")) if e]
        if w.get("net") != net.name:
            continue
        if any(e[0] == "port" and e[1:3] in others for e in ends):
            cut.add(i)
        elif ("pin", *pin) in ends and ("port", *pin) not in ends:
            cut.add(i)
    return _cut_kept(layout, cut)


def _holds_elsewhere(layout: Layout, net, pin) -> bool:
    """Whether a pin of `net` other than `pin` holds its port, or a later
    command in this edit gives it one."""
    others = {tuple(q) for q in net.pins if tuple(q) != tuple(pin)}
    if any(tuple(p) in others for p, _po in getattr(layout, "pinned", [])):
        return True
    if any(e and e[0] == "port" and tuple(e[1:3]) in others
           for w in getattr(layout, "kept_wires", None) or [] if w.get("net") == net.name
           for e in (w.get("end1"), w.get("end2"))):
        return True
    for line in getattr(layout, "later", []):
        words = line.split()
        if len(words) > 1 and words[0].lower() in ("port", "tap"):
            try:
                if tuple(_pin(layout, words[1])) in others:
                    return True
            except EditError:
                pass
    return False


def _aside_angle(d, gdx: float, gdy: float, angle: float) -> float:
    """A flag set off to the side of its pin reads out along that side. Boxed
    along the pin instead, `port R2.2 2 -1` stood the test board's VBUS_SENSE
    box down over R3, every spot beside the divider was refused as R3's, and
    the edit still printed ok. A flag straight out keeps its angle."""
    standing = abs(d[1]) > abs(d[0])
    if standing and abs(gdx) > abs(gdy):
        body = (math.copysign(1.0, gdx), 0.0)
    elif not standing and abs(gdy) > abs(gdx):
        body = (0.0, math.copysign(1.0, gdy))
    else:
        return angle
    default = BODY_DIR["net"]
    return math.atan2(body[1], body[0]) - math.atan2(default[1], default[0])


def commands_block() -> str:
    """The Commands section of this help, as `sch edit --help` prints it:
    what the drafter's packet ends with, so a move it asks for is one of
    these (sch review)."""
    doc = __doc__ or ""
    if "Commands" not in doc:
        return ""
    return doc[doc.index("Commands"):].split("\nExit ", 1)[0].rstrip()


def _rewire(layout: Layout, args: list, out) -> None:
    """`rewire REF` / `rewire REF.PIN`: each kept wire on the part's pins
    laid again from the pin as it stands to the same far end, straight or
    one L, its first leg leaving along the pin, on the claims map with every
    other wire in place. A moved part's wire kept its old bends (relay-2ch's
    D1), and `unwire` handed it to the router, which flagged
    it by three bends. Where no L is clear the wire goes to the router, said."""
    from .claims import cell_of
    kept = getattr(layout, "kept_wires", None) or []
    if not args:
        raise EditError("rewire REF | rewire REF.PIN")
    if "." not in args[0] and args[0] in layout.placements:
        mine = lambda e: list(e)[:2] == ["pin", args[0]]
    else:
        pin = _pin(layout, args[0])
        mine = lambda e: list(e)[:3] == ["pin", pin[0], pin[1]]
    hit = [i for i, w in enumerate(kept) if any(mine(w.get(k, ())) for k in ("end1", "end2"))]
    if not hit:
        raise EditError(f"{args[0]} has no kept wire to lay again")
    cl = layout.claims
    view = wire_map(layout, off=set(hit))
    pinned = {tuple(p): po for p, po in getattr(layout, "pinned", [])}
    for i in hit:
        w = kept[i]
        flip = not mine(w["end1"])
        near, far = (w["end2"], w["end1"]) if flip else (w["end1"], w["end2"])
        net_obj = layout.circuit.net_of(near[1], near[2])
        if far[0] == "port" and list(far[1:3]) == list(near[1:3]) and net_obj is not None and net_obj.power:
            # the pin's own rail symbol, left where the part was: it stands
            # again at the pin, where the router puts a symbol, wire and all
            own = (near[1], near[2])
            layout.pinned = [(p, q) for p, q in getattr(layout, "pinned", []) if tuple(p) != own]
            pid = layout.port_for.pop(own, None)
            if pid is not None:
                cl.lift(pid)
                layout.ports = [q for q in layout.ports if q.id != pid]
            w["end1"] = ["pin", "(unwired)", ""]
            # straight out along the pin when it points the symbol's way (a
            # rail up, ground down); the router alone stood D1's +12V three
            # grids aside on a three-bend run
            way = 1.0 if _kind(net_obj) != "gnd" else -1.0
            d = layout.pin_dir(near[1], near[2])
            stood = None
            if abs(d[0]) < 1e-6 and d[1] * way > 0:
                import io
                for k in (2, 3, 1, 4):
                    try:
                        apply(layout, f"port {near[1]}.{near[2]} 0 {int(k * d[1])}", io.StringIO())
                        stood = k
                        break
                    except EditError:
                        continue
            print(f"edit:    {near[1]}.{near[2]}: its {w['net']} symbol stands again at the pin"
                  + (f", {stood} grid(s) out" if stood else ", where the router puts it"), file=out)
            continue
        a = layout.pin_tip(near[1], near[2])
        d = layout.pin_dir(near[1], near[2])
        if far[0] == "pin" and far[1] in layout.placements:
            b = layout.pin_tip(far[1], far[2])
        elif far[0] == "port" and (far[1], far[2]) in pinned and getattr(pinned[(far[1], far[2])], "x", None) is not None:
            po = pinned[(far[1], far[2])]
            b = (po.x, po.y)
        elif far[0] == "wire" and 0 <= far[1] < len(kept) and far[1] not in hit:
            b = tuple(kept[far[1]]["points"][far[2] - 1])
        else:
            b = None
        path = _l_path(layout, w["net"], a, d, b, {near[1], far[1] if far[0] in ("pin", "port") else ""}, cl=view) if b else None
        if path is None:
            w["end1"] = ["pin", "(unwired)", ""]
            print(f"edit:    {near[1]}.{near[2]}: no straight run or L to its {w['net']} end is clear; the router lays it", file=out)
            continue
        w["points"] = [list(p) for p in (list(reversed(path)) if flip else path)]
        print(f"edit:    {near[1]}.{near[2]}: its {w['net']} wire laid again, {len(path) - 2} bend(s)", file=out)


def _port_stands(layout: Layout, pin):
    """The pinned port of `pin` as the next drawing has it: (port, x, y), or None. A port a
    command of this list moved is read where it lands."""
    import copy
    for p, po in getattr(layout, "pinned", []):
        if tuple(p) == tuple(pin) and getattr(po, "x", None) is not None:
            landed = copy.copy(po)
            _land(layout, pin, landed)
            landed.x, landed.y = round(landed.x, 4), round(landed.y, 4)
            return landed, landed.x, landed.y
    return None


def _why_not_enterable(layout: Layout, cl: Claims, c, net: str, d, allow: set, goal: bool) -> str:
    """What Claims._enterable found at this cell, in its order."""
    from .claims import center
    x, y = center(c)
    at = f"at ({x:g}, {y:g})"
    o = cl.owner.get(c)
    if o is not None and o not in allow and c not in cl.text:
        return f"{_named(layout, o)} is {at}"
    if (c in cl.text or (c[0] - d[0], c[1] - d[1]) in cl.text) and not cl._clears_text(c, d, allow):
        o = cl.owner.get(c) or cl.owner.get((c[0] - d[0], c[1] - d[1]))
        return f"it runs through {_named(layout, o) if o else 'a part'}'s text {at}"
    if c in cl.tips and not goal:
        return f"it runs over a pin tip of {_named(layout, cl.tips[c])} {at}"
    for n in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)):
        tn = cl.tip_net.get(n)
        if tn is not None and tn != net:
            return f"it runs beside a tip of {_named(layout, cl.tips.get(n, '?'))} on {tn} {at}"
    w = cl.wire.get(c) or {}
    other = sorted(n for n in w if n != net)
    if other and goal:
        return f"it ends on the {other[0]} wire {at}"
    if other:
        return f"it runs along the {other[0]} wire {at}: a wire of another net is crossed square, not followed"
    return f"its cell {at} is not free"


def _wire(layout: Layout, args: list, out) -> None:
    """`wire A [CORNER ...] B`: the path of one wire, as layout.json keeps a wire (net, points,
    two ends). The wires that ended on a pin it names go, and what joined them; a tee's
    vertex is put into the wire it lands on. Every cell is asked of Claims._enterable on the
    map with the other drawn wires on it, the measure the router routes by."""
    from .claims import cell_of
    kept = getattr(layout, "kept_wires", None)
    if kept is None:
        kept = layout.kept_wires = []
    usage = "wire A [CORNER ...] B: an end is REF.PIN, @REF.PIN (that pin's port) or a corner on another wire of the net; a corner is X,Y | x=X | y=Y"
    if len(args) < 2:
        raise EditError(usage)

    def spot(word):
        """A pin's tip or a pin's port: (point, end, pin), or None for a corner word."""
        at_port = word.startswith("@")
        name = word[1:] if at_port else word
        if "." not in name or re.fullmatch(r"-?\d+(\.\d+)?(,-?\d+(\.\d+)?)?", name):
            return None
        pin = _pin(layout, name)
        if not at_port:
            return tuple(round(v, 4) for v in layout.pin_tip(*pin)), ["pin", pin[0], pin[1]], pin
        got = _port_stands(layout, pin)
        if got is None:
            raise EditError(f"{name} has no pinned port for a wire to end on; `port {name} DX DY` or `port {name} to X Y` stands one first")
        return (got[1], got[2]), ["port", pin[0], pin[1]], pin

    pts, ends, named = [], [None, None], []
    for j, word in enumerate(args):
        m = re.fullmatch(r"([xy])=(.+)", word)
        got = None if m else spot(word)
        if got is not None:
            if j not in (0, len(args) - 1):
                raise EditError(f"wire: {word} in the middle; a wire has two ends, and a pin it passes is a second wire")
            p, ends[0 if j == 0 else 1] = got[0], got[1]
            named.append((got[1], got[2]))
        elif m:
            if not pts:
                raise EditError(f"wire: {word} runs from the point before it, and it is first; start at REF.PIN, @REF.PIN or X,Y")
            ref = spot(m.group(2))
            try:
                v = (ref[0][0] if m.group(1) == "x" else ref[0][1]) if ref else float(m.group(2))
            except ValueError:
                raise EditError(f"wire: {word}: {m.group(2)!r} is not sheet mm, REF.PIN or @REF.PIN")
            p = (v, pts[-1][1]) if m.group(1) == "x" else (pts[-1][0], v)
        else:
            try:
                x, y = (float(v) for v in word.split(","))
            except ValueError:
                raise EditError(f"wire: {word!r} is not REF.PIN, @REF.PIN, X,Y, x=X or y=Y")
            p = (x, y)
        p = (round(p[0], 4), round(p[1], 4))
        if pts and p == pts[-1]:
            continue
        if pts and abs(p[0] - pts[-1][0]) > 1e-6 and abs(p[1] - pts[-1][1]) > 1e-6:
            raise EditError(f"wire: ({pts[-1][0]:g}, {pts[-1][1]:g}) to ({p[0]:g}, {p[1]:g}) is not level or upright; "
                            f"put a corner between them (x={p[0]:g} or y={p[1]:g})")
        pts.append(p)
    if len(pts) < 2:
        raise EditError("wire: its two ends are one point")
    if not named:
        raise EditError("wire: neither end names a pin, so its net is not known; one end is REF.PIN or @REF.PIN")
    nets = {id(layout.circuit.net_of(*pin)): layout.circuit.net_of(*pin) for _e, pin in named}
    if None in nets.values():
        raise EditError(f"wire: {named[0][1][0]}.{named[0][1][1]} is on no net")
    if len(nets) > 1:
        raise EditError("wire: " + " and ".join(f"{pin[0]}.{pin[1]} is on {layout.circuit.net_of(*pin).name}" for _e, pin in named)
                        + "; a wire joins two points of one net")
    net = next(iter(nets.values()))
    # the wires that ended on a pin this one names are replaced, and what joined them
    mine = [e for e, _pin in named if e[0] == "pin"]
    cut = {i for i, w in enumerate(kept) if any(list(e or ()) in mine for e in (w.get("end1"), w.get("end2")))}
    gone = [dict(w) for i, w in enumerate(kept) if i in cut]
    snapshot = [dict(w, points=[list(q) for q in w["points"]], end1=list(w.get("end1") or ()), end2=list(w.get("end2") or ())) for w in kept]
    _cut_kept(layout, set(cut))
    kept = layout.kept_wires

    def undo(msg):
        layout.kept_wires = snapshot
        raise EditError(msg)

    # an end that names nothing is a tee: its point lies on another wire of the net
    for k in (0, 1):
        if ends[k] is not None:
            continue
        p = pts[0] if k == 0 else pts[-1]
        hit = None
        for i, w in enumerate(kept):
            if w.get("net") != net.name or i not in _standing_wires(layout):
                continue
            vp = w["points"]
            for sgm in range(len(vp) - 1):
                a, b = vp[sgm], vp[sgm + 1]
                if (abs(a[0] - b[0]) < 1e-6 and abs(p[0] - a[0]) < 1e-6 and min(a[1], b[1]) - 1e-6 <= p[1] <= max(a[1], b[1]) + 1e-6) or \
                        (abs(a[1] - b[1]) < 1e-6 and abs(p[1] - a[1]) < 1e-6 and min(a[0], b[0]) - 1e-6 <= p[0] <= max(a[0], b[0]) + 1e-6):
                    hit = (i, sgm); break
            if hit:
                break
        if hit is None:
            undo(f"wire: its end at ({p[0]:g}, {p[1]:g}) names no pin and lies on no {net.name} wire; "
                 f"end it on REF.PIN or @REF.PIN, or lay the wire it tees onto first")
        i, sgm = hit
        vp = kept[i]["points"]
        at = next((n for n in (sgm, sgm + 1) if abs(vp[n][0] - p[0]) < 1e-6 and abs(vp[n][1] - p[1]) < 1e-6), None)
        if at is None:
            vp.insert(sgm + 1, [p[0], p[1]])
            at = sgm + 1
            for w2 in kept:                  # joins counted past the new vertex move up one
                for key in ("end1", "end2"):
                    ee = w2.get(key)
                    if ee and ee[0] == "wire" and ee[1] == i and ee[2] >= at + 1:
                        w2[key] = ["wire", i, ee[2] + 1]
        ends[k] = ["wire", i, at + 1]
    # a pin's own port that no wire reaches any more goes with the wire that reached it
    new = {"net": net.name, "points": [list(q) for q in pts], "end1": ends[0], "end2": ends[1], "drawn": True}
    reached = {tuple(e[1:3]) for w in kept + [new] if _stands(w) for e in (w.get("end1"), w.get("end2")) if e and e[0] == "port"}
    going = sorted({tuple(e[1:3]) for w in gone for e in (w.get("end1"), w.get("end2"))
                    if e and e[0] == "port" and tuple(e[1:3]) not in reached})
    for pin in going:
        if getattr(net, "terminal", False) and not _holds_elsewhere(layout, net, pin):
            undo(f"wire: {pin[0]}.{pin[1]} carries {net.name}'s flag, and this wire leaves it on nothing; "
                 f"end the wire on it (@{pin[0]}.{pin[1]}), or `port` another pin of {net.name} first")
    # the path, cell by cell, on the map with the other wires drawn and those ports off it
    view = wire_map(layout)
    if going:
        view.owner, view.tips, view.tip_net, view.text = dict(view.owner), dict(view.tips), dict(view.tip_net), dict(view.text)
        for pin in going:
            if pin in layout.port_for:
                view.lift(layout.port_for[pin])
    allow = set()
    for e, pin in named:
        allow |= {pin[0]} | {f"{pin[0]}.{q.number}" for q in layout.circuit.parts[pin[0]].comp.symbol.pins}
        if e[0] == "port" and tuple(pin) in layout.port_for:
            allow.add(layout.port_for[tuple(pin)])
    # its own parts and ports are where it ends, and no more: a run over a body or through a
    # symbol's bars is the written sheet's `overlap: wire NET crosses REF` (scene.collisions)
    from types import SimpleNamespace
    from .place import part_item
    from .scene import _seg_hits_box, _touches_pin, body_groups, item_rects, port_item
    for e, pin in named:
        po = _port_stands(layout, pin)[0] if e[0] == "port" else None
        it = port_item(po) if po is not None else part_item(layout, pin[0])
        for a, b in zip(pts, pts[1:]):
            seg = (a[0], a[1], b[0], b[1])
            over = po is None and it.body and any(_seg_hits_box(seg, box) for box in body_groups(it)) \
                and not _touches_pin(seg, SimpleNamespace(items=[it]), it.ref)
            on_tip = any(abs(x - tx) < 1e-3 and abs(y - ty) < 1e-3 for x, y in (a, b) for _bx, _by, tx, ty in it.pins)
            # a part by check.invariant's measure; a port's piece that holds its point inside is the lead the wire ends on
            lead = lambda r: po is not None and (round(po.x, 4), round(po.y, 4)) in ((a[0], a[1]), (b[0], b[1])) and r[0] < po.x < r[2] and r[1] < po.y < r[3]
            through = (po is not None or not on_tip and abs(a[0] - b[0]) + abs(a[1] - b[1]) >= 1.3) and any(
                (ry0 + 0.01 < a[1] < ry1 - 0.01 and min(a[0], b[0]) < rx1 - 0.01 and max(a[0], b[0]) > rx0 + 0.01) if abs(a[1] - b[1]) < 1e-6
                else (rx0 + 0.01 < a[0] < rx1 - 0.01 and min(a[1], b[1]) < ry1 - 0.01 and max(a[1], b[1]) > ry0 + 0.01)
                for rx0, ry0, rx1, ry1 in [r for r in item_rects(it) if not lead(r)])
            if over or through:
                what = f"the {net.name} {'symbol' if net.power else 'flag'} of {pin[0]}.{pin[1]}" if po is not None else pin[0]
                undo(f"wire: no — ({a[0]:g}, {a[1]:g}) to ({b[0]:g}, {b[1]:g}) is drawn over {what}, where it ends; "
                     f"a wire leaves a pin along the pin and reaches a symbol at its point")
    cells = []
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        c1, c2 = cell_of(x1, y1), cell_of(x2, y2)
        step = ((c2[0] > c1[0]) - (c2[0] < c1[0]), (c2[1] > c1[1]) - (c2[1] < c1[1]))
        c = c1
        while c != c2:
            c = (c[0] + step[0], c[1] + step[1])
            cells.append((c, step))
    # A cell is half a grid and whatever touches it owns it, so a run a grid over a lying
    # capacitor is in a cell its body reaches into with half a millimetre of paper between
    # them. A part or port in the way is judged on its drawn pieces, as the written sheet is
    # (check.invariant); text, tips and other wires by the router's own rules
    inks: dict = {}

    def ink_clear(o, seg):
        if o not in inks:
            from .place import part_item
            from .scene import item_rects, port_item
            po = next((q for q in layout.ports if q.id == o), None)
            inks[o] = item_rects(part_item(layout, o)) if o in layout.placements else item_rects(port_item(po)) if po else None
        if inks[o] is None:
            return False
        (x1, y1), (x2, y2) = seg
        e = 0.01
        for rx0, ry0, rx1, ry1 in inks[o]:
            if abs(y1 - y2) < 1e-6:
                inside = ry0 + e < y1 < ry1 - e and min(x1, x2) < rx1 - e and max(x1, x2) > rx0 + e
            else:
                inside = rx0 + e < x1 < rx1 - e and min(y1, y2) < ry1 - e and max(y1, y2) > ry0 + e
            if inside:
                return False
        return True

    segs = [s2 for (a, b) in zip(pts, pts[1:]) for s2 in [(a, b)] * (abs(cell_of(*a)[0] - cell_of(*b)[0]) + abs(cell_of(*a)[1] - cell_of(*b)[1]))]
    for k, (c, step) in enumerate(cells):
        last = k == len(cells) - 1
        prev = (c[0] - step[0], c[1] - step[1])
        if (c in view.text or prev in view.text) and not view._clears_text(c, step, allow):
            undo(f"wire: no — {_why_not_enterable(layout, view, c, net.name, step, allow, last)}")
        o = view.owner.get(c)
        clear = {o} if o is not None and o not in allow and ink_clear(o, segs[k]) else set()
        if not view._enterable(c, net.name, step, allow | clear, goal=last):
            undo(f"wire: no — {_why_not_enterable(layout, view, c, net.name, step, allow | clear, last)}")
    kept.append(new)
    for pin in going:
        layout.pinned = [(q, po) for q, po in getattr(layout, "pinned", []) if tuple(q) != pin]
        pid = layout.port_for.pop(pin, None)
        if pid is not None:
            layout.claims.lift(pid)
            layout.ports = [q for q in layout.ports if q.id != pid]
        print(f"edit:    {pin[0]}.{pin[1]}: its {net.name} {'symbol' if net.power else 'flag'} goes with the wire that reached it", file=out)
    # what the guard is told this list asked for: a pin put on a sibling's ground wire
    if net.power:
        asked = layout.__dict__.setdefault("asked", {"joins": set(), "bars": {}})
        for e, pin in named:
            if e[0] == "pin" and ["port", pin[0], pin[1]] not in (ends[0], ends[1]):
                asked["joins"].add(pin[0])
    said = lambda e: f"{e[1]}.{e[2]}" if e[0] == "pin" else f"{e[1]}.{e[2]}'s port" if e[0] == "port" else "a tee"
    print(f"edit:    {net.name}: a wire from {said(ends[0])} to {said(ends[1])}, {len(pts) - 2} corner(s)"
          + (f"; {len(gone)} wire(s) it replaces go" if gone else ""), file=out)


def _l_path(layout: Layout, net: str, a, d, b, allow: set, cl=None):
    """The straight run or one-L path from a (a pin's tip, leaving along d)
    to b, every cell enterable on the claims map, or None."""
    from .claims import cell_of
    cl = cl if cl is not None else layout.claims
    ax, ay = a
    bx, by = b
    cands = []
    if abs(ax - bx) < 1e-6 or abs(ay - by) < 1e-6:
        cands.append([a, b])
    cands += [[a, (bx, ay), b], [a, (ax, by), b]]
    # no L clear: a lead along the pin, then one jog across to b's row or
    # column (a Z). The L up off a resistor's tip read as a stub squeezed
    # against its body (fod4216-hot-line R1 to HOT, round 3); the lead is two
    # grids where it fits, else as long as the span allows
    along = abs(d[0]) > abs(d[1])
    span = (bx - ax) * d[0] if along else (by - ay) * d[1]
    if abs(ax - bx) > 1e-6 and abs(ay - by) > 1e-6 and span > G + 1e-6:
        n = int(span / G + 1e-6)
        for k in [k for k in (2, 3, 1) if k < n] + list(range(4, n)):
            jx, jy = (ax + d[0] * k * G, ay) if along else (ax, ay + d[1] * k * G)
            cands.append([a, (jx, jy), (jx, by) if along else (bx, jy), b])
    allow = {x for x in allow if x} | {f"{r}.{q.number}" for r in allow if r in layout.circuit.parts
                                      for q in layout.circuit.parts[r].comp.symbol.pins}
    for pts in cands:
        pts = [p for k, p in enumerate(pts) if k == 0 or abs(p[0] - pts[k - 1][0]) + abs(p[1] - pts[k - 1][1]) > 1e-6]
        if len(pts) < 2:
            continue
        first = (pts[1][0] - ax, pts[1][1] - ay)
        if first[0] * d[0] + first[1] * d[1] <= 1e-6:
            continue                                  # the first leg must leave along the pin, not into the part
        ok = True
        cells = []
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            c1, c2 = cell_of(x1, y1), cell_of(x2, y2)
            step = ((c2[0] > c1[0]) - (c2[0] < c1[0]), (c2[1] > c1[1]) - (c2[1] < c1[1]))
            c = c1
            while c != c2:
                c = (c[0] + step[0], c[1] + step[1])
                cells.append((c, step))
        for k, (c, step) in enumerate(cells):
            if not cl._enterable(c, net, step, allow, goal=(k == len(cells) - 1)):
                ok = False
                break
        if ok:
            return [(round(x, 4), round(y, 4)) for x, y in pts]
    return None


def _text_spots(layout: Layout, args: list, out) -> None:
    """`text REF [ref|value] DX DY` shifts the part's labels by grids;
    `text REF above|below|left|right` stands them clear of its body, the
    reference first. Written as the part's remembered spots (Placement.texts,
    the shape a pull records), which the KiCad writer draws."""
    from .scene import item_rects, marking_positions
    from .place import part_item
    ref = args[0]
    pl = _ref(layout, ref)
    part = layout.circuit.parts[ref]
    keys = ["Reference", "Value"] + (["Voltage"] if part.line2 else [])
    deg = int(round(math.degrees(pl.angle))) % 360
    rot = 90 if deg % 180 == 90 else 0
    t = {k: list(v) for k, v in (getattr(pl, "texts", None) or {}).items()}
    # where the sheet has them now, read the way a pull reads them; the
    # computed spots only when there is no sheet (a turned part's label
    # rotation is the writer's, and guessed it overlapped a rail symbol)
    sheet = getattr(layout, "_sheet_path", None)
    sy = None
    # ... unless a `text REF left|right` before it in this list handed the side back to the
    # placer: the staged sheet still has the old side's spots, and `text U1E right; text U1E
    # -1 0` moved the labels a grid off where they stood left
    fresh = getattr(pl, "side_fresh", False) and os.environ.get("SCH_TEXT_KEEP_OWN", "1") != "0"
    if sheet is not None and Path(sheet).exists() and str(sheet).endswith(".kicad_sch") and not fresh:
        from .kicad_in import contents
        try:
            sy = next((y for y in contents(Path(sheet)).symbols if y.ref == ref), None)
        except Exception:
            sy = None
        for k, v in ((sy.texts if sy else None) or {}).items():
            t.setdefault(k, [v[0], v[1], v[2], list(v[3])])
    marks = marking_positions(part.comp, pl.angle, pl.hflip, pl.text_side)
    jmap = {"Left": ["left"], "Right": ["right"], "Center": []}
    for k, m in zip(("Reference", "Value"), marks):
        t.setdefault(k, [round(m[0], 4), round(m[1], 4), rot, jmap.get(m[2], [])])
    if "Voltage" in keys and "Voltage" not in t:
        v = t["Value"]
        t["Voltage"] = [v[0], round(v[1] - 1.3 * 1.27, 4), v[2], list(v[3])]
    words = [w.lower() for w in args[1:]]
    if words and words[0] in ("above", "below", "left", "right"):
        if len(words) != 1:
            raise EditError(f"text {ref} {words[0]}: no grids after a side; text REF DX DY moves by grids")
        rects = item_rects(part_item(layout, ref), pad=0.0, texts=False)
        x0, y0 = min(r[0] for r in rects) - pl.x, min(r[1] for r in rects) - pl.y
        x1, y1 = max(r[2] for r in rects) - pl.x, max(r[3] for r in rects) - pl.y
        step = 1.3 * 1.27
        for i, k in enumerate(keys):
            if words[0] == "above":
                t[k] = [round((x0 + x1) / 2, 4), round(y1 + G * 0.5 + step * (len(keys) - 1 - i), 4), 0, []]
            elif words[0] == "below":
                t[k] = [round((x0 + x1) / 2, 4), round(y0 - G * 0.5 - step * (i + 1), 4), 0, []]
            else:
                x = x0 - G * 0.5 if words[0] == "left" else x1 + G * 0.5
                t[k] = [round(x, 4), round((y0 + y1) / 2 + step * (len(keys) / 2 - i - 0.5), 4), 0,
                        ["right"] if words[0] == "left" else ["left"]]
        # the spots above are level, justified as they read; the writer
        # puts remembered spots in the file as they are, and KiCad turns a
        # field with its symbol and flips its justify at 90 and 180 (the
        # mirror swapping which), so on a turned part they are written
        # pre-undone as the computed ones are (kicad_out). Written level,
        # `text R4 above` on a lying R4 stood R4 and 33 Ω up on each other
        frot, fflip = _field_frame(pl, sy)
        other = {"left": "right", "right": "left"}
        for k in keys:
            t[k][2] = frot
            t[k][3] = [other[j] for j in t[k][3]] if fflip else t[k][3]
        said = words[0]
    else:
        which = keys
        if words and words[0] in ("ref", "value"):
            which = ["Reference"] if words[0] == "ref" else ["Value"] + (["Voltage"] if part.line2 else [])
            words = words[1:]
        try:
            dx, dy = float(words[0]), float(words[1])
        except (IndexError, ValueError):
            raise EditError("text REF [ref|value] DX DY: grids, +y up")
        if len(words) != 2:
            raise EditError("text REF [ref|value] DX DY: grids, +y up")
        for k in which:
            t[k][0], t[k][1] = round(t[k][0] + dx * G, 4), round(t[k][1] + dy * G, 4)
        said = f"{'/'.join(w.lower() for w in which)} by {dx:g}, {dy:g}"
    pl.texts = t
    print(f"edit:    {ref}: its labels {said}", file=out)


def _field_frame(pl, sy=None) -> tuple[int, bool]:
    """The (rotation, justify swapped) a level marking is written with for
    this placement, as kicad_out writes its computed markings: 90 on a
    symbol turned a quarter, justify swapped at 90 and 180 with the mirror
    swapping which. A placement the writer still pre-undoes (it stands at
    0, a filed turn absorbed, kicad_out's read_level) takes level spots."""
    absorbed = getattr(pl, "absorbed", None)
    read_level = (abs(float(absorbed[0])) % 360 < 1e-9 and not absorbed[1]) if absorbed else abs(pl.angle) < 1e-9
    if read_level and not pl.hflip:
        return 0, False
    if sy is not None:
        deg, flip = int(round(sy.angle)) % 360, bool(sy.mirror_x or sy.mirror_y)
    else:
        deg, flip = int(round(math.degrees(-pl.angle if pl.hflip else pl.angle))) % 360, bool(pl.hflip)
    return (90 if deg % 180 == 90 else 0), (deg in (90, 180)) != flip


def _labels_at(layout: Layout, ref: str, pl=None):
    """Where a part's reference and value are drawn, relative to it: the
    remembered spots when a pull kept them, else the computed ones."""
    from .scene import marking_positions
    pl = pl or layout.placements[ref]
    t = getattr(pl, "texts", None) or {}
    def spot(x, y, j):
        j = (j[0] if isinstance(j, list) and j else j) or "center"
        return (round(x, 2), round(y, 2), str(j).lower())
    marks = marking_positions(layout.circuit.parts[ref].comp, pl.angle, pl.hflip, pl.text_side)
    return (pl.angle, pl.hflip) + tuple(spot(v[0], v[1], v[3]) if v else spot(*m)
                                        for v, m in zip((t.get("Reference"), t.get("Value")), marks))


def apply(layout: Layout, line: str, out) -> None:
    words = line.split()
    if not words:
        return
    verb, args = words[0].lower(), words[1:]
    shove = "--shove" in args
    args = [a for a in args if a != "--shove"]
    if shove and verb not in ("move", "put"):
        raise EditError("--shove goes with move or put")
    blocks = getattr(layout, "blocks", {}) or {}
    if verb == "move" and args and args[0] in blocks and args[0] not in layout.placements:
        args = [",".join(blocks[args[0]])] + args[1:]
    if verb == "move" and "," in args[0]:
        refs = [r for r in args[0].split(",") if r]
        if shove:
            raise EditError("--shove moves one part; a group moves as a rigid body")
        if len(args) == 3:
            _group_move(layout, refs, float(args[1]) * G, float(args[2]) * G)
        else:
            raise EditError("move R1,R2,... DX DY (grids)")
    elif verb == "move":
        ref = args[0]
        pl = _ref(layout, ref)
        if len(args) == 4 and args[1].lower() == "to":
            x, y = float(args[2]), float(args[3])
        elif len(args) == 3:
            x, y = pl.x + float(args[1]) * G, pl.y + float(args[2]) * G
        else:
            raise EditError("move REF DX DY | move REF to X Y")
        def ch(p, x=x, y=y):
            p.x, p.y = round(x, 4), round(y, 4)
        _report(out, _trial(layout, ref, ch, shove))
    elif verb == "put":
        ref = args[0]
        _ref(layout, ref)
        x, y = float(args[1]), float(args[2])
        deg = float(args[3]) if len(args) > 3 else None
        def ch(p, x=x, y=y, deg=deg):
            p.x, p.y = round(x, 4), round(y, 4)
            if deg is not None:
                p.angle = round(math.radians(deg), 6)
        _report(out, _trial(layout, ref, ch, shove))
    elif verb in ("rot", "turn"):
        ref, deg = args[0], float(args[1])
        pl = _ref(layout, ref)
        now = round(math.degrees(pl.angle), 4) % 360
        want = (deg if verb == "rot" else now + deg) % 360
        if abs(want - now) < 1e-6:
            # `rot` is absolute and said nothing: `rot C2 180` on a part at
            # 180 counted as applied and wrote the drawing again
            print(f"edit:    {ref} already stands at {now:g}; nothing to apply", file=out)
            return False
        def ch(p, a=math.radians(want)):
            p.angle = round(a, 6)
        _trial(layout, ref, ch)
    elif verb == "flip":
        ref = args[0]
        _ref(layout, ref)
        def ch(p):
            p.hflip = not p.hflip
        _trial(layout, ref, ch)
    elif verb in ("numbers", "names"):
        ref = args[0] if args else ""
        off = len(args) > 1 and args[1].lower() == "off"
        if len(args) > 1 and not off:
            raise EditError(f"{verb} {ref}: {args[1]!r} is not off")
        part = layout.circuit.parts.get(ref) or next((p for p in layout.circuit.parts.values() if getattr(p, "base_ref", None) == ref), None)
        if part is None:
            raise EditError(f"{verb} {ref}: no part {ref}")
        key = part.base_ref or part.ref
        shown = dict(getattr(layout, "pin_text", None) or {})
        mine = dict(shown.get(key) or {})
        if mine.get(verb) == (not off):
            print(f"edit:    {key}'s pin {verb} are already {'hidden' if off else 'shown'}; nothing to apply", file=out)
            return False
        mine[verb] = not off
        shown[key] = mine
        layout.pin_text = shown
        print(f"edit:    {key}: pin {verb} {'hidden' if off else 'shown'}, whatever its library symbol says", file=out)
    elif verb == "text" and len(args) == 2 and args[1].lower() in ("above", "below") and _lies_two_pin(layout, args[0]) \
            and os.environ.get("SCH_TEXT_SIDE_OVER", "1") != "0":
        # a lying two-pin part's labels over (under) it are the placer's own side,
        # text_side 2 (3): written as remembered spots, the drawing showed them over
        # the body while the placement still said -1, and `sch rules` bridge failed
        # 'its labels do not both stand over the body' (lt1026-quadrupler's C2)
        pl = _ref(layout, args[0])
        pl.text_side = 2 if args[1].lower() == "above" else 3
        texts = {k: v for k, v in (getattr(pl, "texts", None) or {}).items() if k not in ("Reference", "Value", "Voltage")}
        pl.texts = texts or None
        pl.side_fresh = True
        _unclaim(layout, args[0])               # its labels' cells where they stand now, for the commands after
        _claim_part(layout, args[0])
        print(f"edit:    {args[0]}: its labels {args[1].lower()} (text_side {pl.text_side})", file=out)
    elif verb == "text" and (len(args) >= 3 or (len(args) == 2 and args[1].lower() in ("above", "below"))):
        _text_spots(layout, args, out)
        _unclaim(layout, args[0])
        _claim_part(layout, args[0])
    elif verb == "text":
        if len(args) < 2:
            raise EditError("text REF left|right|above|below, or text REF [ref|value] DX DY")
        ref, side = args[0], args[1].lower()
        if side not in ("left", "right"):
            raise EditError(f"text {ref}: {side!r} is not left, right, above or below")
        pl = _ref(layout, ref)
        was = _labels_at(layout, ref)
        texts = {k: v for k, v in (getattr(pl, "texts", None) or {}).items() if k not in ("Reference", "Value", "Voltage")}
        def ch(p, s=-1 if side == "left" else 1, texts=texts):
            # the side is the placer's to compute again: a pulled sheet's
            # remembered label spots outranked it, and the edit moved nothing
            p.text_side = s
            p.texts = texts or None
            p.side_fresh = True
        trial = Placement(pl.ref, pl.x, pl.y, pl.angle, pl.hflip, pl.text_side, getattr(pl, "texts", None), getattr(pl, "absorbed", None))
        ch(trial)
        if _labels_at(layout, ref, trial) == was:
            part = layout.circuit.parts[ref]
            from .scene import _placed_side
            sides = {_placed_side(q.orientation, pl.angle, pl.hflip) for q in part.comp.symbol.pins}
            free = [w for w in ("up", "down", "right", "left") if w not in sides]
            why = (f"{ref} has pins on its {side}" if side in sides else
                   f"{ref}'s labels sit on its free side ({', '.join(free)})" if free and len(part.comp.symbol.pins) > 2 else
                   f"{ref}'s labels already sit {side}")
            if len(part.comp.symbol.pins) > 2 and side not in sides:
                # a part with no side to switch (K1, a relay): the labels go
                # beside its body instead. `text K1 left` said "nothing to
                # apply" on every board of one run
                _text_spots(layout, [ref, side], out)
                return True
            print(f"edit:    text {ref} {side}: {why}; nothing to apply"
                  + (f" (`text {ref} above|below`, or `text {ref} DX DY`, moves them)" if side in sides else ""), file=out)
            return False
        _trial(layout, ref, ch)
    elif verb == "port":
        pin = _pin(layout, args[0])
        # `port REF.PIN to X Y [way]`: the spot in sheet mm, as `move REF to X Y` takes one, kept
        # where it is said (no snap, no half grid added), and a flag's box pointing the way given
        at = len(args) >= 4 and args[1].lower() == "to"
        if at:
            tip = layout.pin_tip(*pin)
            gdx, gdy = (float(args[2]) - tip[0]) / G, (float(args[3]) - tip[1]) / G
            way_word = args[4] if len(args) > 4 else None
        else:
            gdx, gdy = float(args[1]), float(args[2])
            way_word = args[3] if len(args) > 3 else None
        po = pin_request(layout, pin, gdx, gdy)
        if way_word is not None:
            # a symbol turned the way it is told: a PNP hung emitter up takes
            # its reference from above, and VREF's down triangle standing over
            # the resistor sat on its body and was pushed aside (expo-2t-3v3,
            # a PNP drawn like an NPN is amateur hour)
            way = {"up": (0.0, 1.0), "down": (0.0, -1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}.get(way_word)
            if way is None:
                raise EditError(f"port {args[0]}: {way_word!r} is not up, down, left or right")
            if po.kind in ("net", "label") and not at:
                raise EditError(f"port {args[0]}: a net flag DX DY from its pin points along its wire; "
                                f"`port {args[0]} to X Y {way_word}` stands the flag at a sheet spot pointing {way_word}")
            default = BODY_DIR[po.kind]
            po.angle = math.atan2(way[1], way[0]) - math.atan2(default[1], default[0])
        # a symbol standing across its pin's run stands a grid of its own lead off the
        # run (symbol-lead): DX, DY say where that lead leaves the run, so DY 0 stands
        # +3V3 a grid over J1.2's run, the run turning once into it. Read as the symbol's
        # pin, the run jogged to it (svf run 5); half a grid off, the symbol's stub and
        # the joint until 12/3, the router hooked half a grid down and back to arrive a
        # whole grid
        if po.kind not in ("net", "label") and not at:
            body, d = _port_body(po), layout.pin_dir(*pin)
            if abs(body[0] * d[0] + body[1] * d[1]) < 0.5:
                gdx, gdy = gdx + round(body[0]), gdy + round(body[1])
                po.dx, po.dy = gdx, gdy
        # from the tip, as the help says. Snapped to the sheet's grid instead, a
        # label on a pin half a grid off it (the test board's LQFP, pulled from
        # KiCad) stood half a grid out of its column
        tip = layout.pin_tip(*pin)
        po.x, po.y = round(tip[0] + gdx * G, 4), round(tip[1] + gdy * G, 4)
        if po.kind in ("net", "label") and way_word is None:
            po.angle = _aside_angle(layout.pin_dir(*pin), gdx, gdy, po.angle)
        po.island = _alone_in_block(layout, pin)    # "this pin leaves as a flag": nothing wires to it
        # refused here, before anything is recorded. Checked only at the
        # rebuild after the commands, `port U2.15 1 0 right` on microj said
        # refused and ok both, and the record stayed pinned on the lane it
        # was refused for, warned on every build after
        po.said = True
        if not _drawn_port(layout, po):
            import copy
            trial = copy.copy(po)
            _land(layout, pin, trial)
            _, why = _spot_taken(layout, pin, trial, _port_body(trial),
                                 ignore=({layout.port_for.get(pin)} - {None}) | ported_later(layout))
            if why is not None:
                raise EditError(f"{trial.net} port at ({trial.x:g}, {trial.y:g}) sits on something ({why})")
            through = wires_through(layout, [band_rect(trial, _port_body(trial))], [(trial.x, trial.y)], _wires_of(layout, pins=[pin]))
            if through:
                raise EditError(f"{trial.net} port at ({trial.x:g}, {trial.y:g}) would stand on "
                                + "; ".join(_wire_said(layout, i) for i in through[:3]))
        if at:
            po.dx = po.dy = None                # it stands at the spot, not an offset: a record of the drawing
            po.drawn = True
        had_port = pin in layout.port_for or any(
            list(e)[:1] == ["port"] and tuple(list(e)[1:3]) == tuple(pin)
            for w in getattr(layout, "kept_wires", None) or [] for e in (w.get("end1", ()), w.get("end2", ())))
        layout.pinned = [(p, q) for p, q in getattr(layout, "pinned", []) if tuple(p) != pin] + [(pin, po)]
        if not had_port and po.kind == "vcc":
            # the guard is told this rail symbol was asked for
            bars = layout.__dict__.setdefault("asked", {"joins": set(), "bars": {}})["bars"]
            bars[po.net] = bars.get(po.net, 0) + 1
        _move_terminal(layout, pin)
        # the port's cells go with it, so the next command of the list sees the spot it
        # left free and the one it took held: `port U1.4 2 2 up; port U1.5 0 2 up` refused
        # the second on PORT25, the +3V the first had just moved (max941-line-receiver)
        pid = layout.port_for.get(pin)
        if pid is not None and os.environ.get("SCH_PORT_LIST_CLAIMS", "1") != "0":
            import copy
            from .claims import rect_cells
            moved = copy.copy(po)
            _land(layout, pin, moved)
            layout.claims.lift(pid)
            for c in rect_cells(band_rect(moved, _port_body(moved))):
                layout.claims.owner.setdefault(c, pid)
        # the kept wire to the port it moved from is drawn again to the new
        # spot, the way `unwire` asks: stretched, it kept its old segments
        # and stood in a neighbour's lane (the svf header: seven ports
        # moved, then an unwire on each pin)
        for w in getattr(layout, "kept_wires", None) or []:
            for key in ("end1", "end2"):
                e = list(w.get(key, ()))
                if e[:1] == ["port"] and tuple(e[1:3]) == tuple(pin):
                    w[key] = ["pin", "(unwired)", ""]
        if not had_port:
            # the pin had no port: its kept wire ran somewhere else (a tee onto a sibling's ground),
            # and kept, both its ends still held and the new symbol stood on nothing. It goes as
            # `unwire` sends it, and the router runs the pin to its port
            for w in getattr(layout, "kept_wires", None) or []:
                if ["pin", pin[0], pin[1]] in (list(w.get("end1", ())), list(w.get("end2", ()))):
                    w["end1"] = ["pin", "(unwired)", ""]
    elif verb == "snap":
        # every part's first pin tip onto the grid; a sheet placed by hand in raw mm
        for r in list(layout.placements):
            _unclaim(layout, r)
            _align(layout, r)
            _claim_part(layout, r)
    elif verb == "unport":
        pin = _pin(layout, args[0])
        # A flagged net keeps its terminal whatever you do: `route._signal`
        # stopped suppressing the flag for a net wired wholly inside one
        # component, so unporting one only made the router hang it
        # off a pin again, late and somewhere worse -- mid-block on
        # gpio-out-lv, while its twin stood at the sheet edge. Say so
        # instead of doing it.
        # Another pin holding the port (or given one later in this edit)
        # keeps the terminal, and this one may go: a stale port on C2.1
        # replayed as a refusal on every edit and could not be taken off
        # while R3.2 carried VREF's flag.
        net = layout.circuit.net_of(*pin)
        if net is not None and getattr(net, "terminal", False) and not _holds_elsewhere(layout, net, pin):
            raise EditError(f"{args[0]} is on {net.name}, which the circuit flags: a terminal "
                            f"keeps a port. Move it with `port {args[0]} DX DY`.")
        layout.pinned = [(p, q) for p, q in getattr(layout, "pinned", []) if tuple(p) != pin]
        # and off the claims map, or the port keeps the cells it was given
        # at reclaim: `rot J1 90` after unporting J1.1 was still refused by
        # the +5V box that was no longer pinned to anything
        pid = layout.port_for.pop(pin, None)
        if pid is not None:
            layout.claims.lift(pid)
            layout.ports = [q for q in layout.ports if q.id != pid]
    elif verb == "unwire":
        # a kept wire stretches with its port and keeps its old shape: OUT_L
        # on the dock's 1/4" jack kept humping over a ground bus drawn after
        # it, through every re-pin. Its end is marked gone, not the
        # wire removed, so the indices other wires join by hold; install
        # then drops it and anything joined onto it, and the router redraws.
        # a bare REF is every pin of the part: after a move the svf's R20
        # wanted `unwire R20.1; unwire R20.2`, and `unwire R20` was refused
        kept = getattr(layout, "kept_wires", None) or []
        if args and "." not in args[0] and args[0] in layout.placements:
            ref = args[0]
            hit = [w for w in kept for e in (w.get("end1", ()), w.get("end2", ())) if list(e)[:2] == ["pin", ref]]
        else:
            pin = _pin(layout, args[0])
            hit = [w for w in kept if ["pin", pin[0], pin[1]] in (list(w.get("end1", ())), list(w.get("end2", ())))]
        if not hit:
            raise EditError(f"{args[0]} has no kept wire to drop")
        for w in hit:
            w["end1"] = ["pin", "(unwired)", ""]
    elif verb == "rewire":
        _rewire(layout, args, out)
    elif verb == "wire":
        _wire(layout, args, out)
    elif verb == "join":
        # join A.PIN B.PIN: a flag pair made a wire. The drafter asked for
        # svf's SVF_LP pair as a wire for six rounds and no command made one.
        # B's kept wires go, and every wire of the net that ends on
        # a flag; the router then runs B to A's piece however far, as a
        # `column` line's pins are run
        if len(args) != 2:
            raise EditError("join A.PIN B.PIN")
        a, b = _pin(layout, args[0]), _pin(layout, args[1])
        net = layout.circuit.net_of(*a)
        if net is None or net is not layout.circuit.net_of(*b):
            raise EditError(f"{args[0]} and {args[1]} are not on one net")
        rail_tee = False
        if net.power:
            # a part's rail pin teed onto a chip's top or bottom rail pin's own column (a
            # bypass cap off V-, as the placer draws a declared one); any other pair is
            # two pins that each take a symbol
            parts = layout.circuit.parts
            chip = next((p for p in (a, b) if parts[p[0]].kind != "passive"
                         and abs(layout.pin_dir(*p)[1]) > 1e-6), None)
            other = b if chip == a else a
            if chip is None or parts[other[0]].kind != "passive" or os.environ.get("SCH_RAIL_JOIN", "1") == "0":
                raise EditError(f"{net.name} is a rail: its pins take symbols, and the router joins only a passive's pin "
                                f"onto a chip's top or bottom rail pin (join U1.6 C2.1); "
                                f"`wire {args[0]} ... {args[1]}` draws any other run by hand")
            a, b, rail_tee = chip, other, True
        blocks = getattr(layout, "blocks", {}) or {}
        block_of = {r: n for n, refs in blocks.items() for r in refs}
        if blocks and block_of.get(a[0]) != block_of.get(b[0]):
            raise EditError(f"{a[0]} and {b[0]} are in different blocks; across blocks a net is a flag pair by rule")
        kept = getattr(layout, "kept_wires", None) or []
        if rail_tee:
            # only the passive's own wire and symbol go: the chip's column and every other
            # rail symbol stand
            for w in kept:
                if w.get("net") == net.name and ["pin", b[0], b[1]] in [list(w.get("end1", ())), list(w.get("end2", ()))]:
                    w["end1"] = ["pin", "(unwired)", ""]
            layout.pinned = [(p, q) for p, q in getattr(layout, "pinned", []) if tuple(p) != tuple(b)]
            pid = layout.port_for.pop(tuple(b), None)      # its symbol goes off the map with it
            if pid is not None:
                layout.claims.lift(pid)
                layout.ports = [q for q in layout.ports if q.id != pid]
            layout.joins = getattr(layout, "joins", []) + [(a, b)]
            return
        for w in kept:
            ends = [list(w.get("end1", ())), list(w.get("end2", ()))]
            if w.get("net") == net.name and (["pin", b[0], b[1]] in ends or any(e[:1] == ["port"] for e in ends)):
                w["end1"] = ["pin", "(unwired)", ""]
        if not getattr(net, "terminal", False):
            layout.pinned = [(p, q) for p, q in getattr(layout, "pinned", []) if tuple(p) not in net.pins]
        layout.joins = getattr(layout, "joins", []) + [(a, b)]
    elif verb == "tap":
        # tap REF.PIN [DX [DY]]: a flag on a stub off the pin's run, DX grids
        # out from the tip, DY rows off it (default 3, -2) -- the shape
        # pin-blocks draws for a flagged pin with a part on its run,
        # for a sheet drawn by hand that lacks it
        pin = _pin(layout, args[0])
        dx = float(args[1]) if len(args) > 1 else 3.0
        dy = float(args[2]) if len(args) > 2 else -2.0
        tip = layout.pin_tip(*pin)
        sgn = 1 if layout.pin_dir(*pin)[0] >= 0 else -1
        kept = getattr(layout, "kept_wires", None) or []
        run = None
        for i, w in enumerate(kept):
            ends = (tuple(w.get("end1", ())), tuple(w.get("end2", ())))
            if ("pin", pin[0], pin[1]) in ends and len(w["points"]) >= 2:
                run = i
                break
        if run is None:
            raise EditError(f"{args[0]} has no drawn run to tap; `port` puts a flag on a bare pin")
        w = kept[run]
        pts = [list(p) for p in w["points"]]
        at_start = abs(pts[0][0] - tip[0]) < 1e-6 and abs(pts[0][1] - tip[1]) < 1e-6
        jx, y = round(tip[0] + sgn * dx * GRID, 4), tip[1]
        # the run along the pin's row from the tip, however many vertices an earlier tap put on it
        # (a second tap past a first's stub was refused: only the first segment was read)
        order = list(range(len(pts))) if at_start else list(range(len(pts) - 1, -1, -1))
        vk = None                                # the 1-based vertex the stub tees off
        for a_, b_ in zip(order, order[1:]):
            pa, pb = pts[a_], pts[b_]
            if abs(pa[1] - y) > 1e-6 or abs(pb[1] - y) > 1e-6:
                break
            if abs(pb[0] - jx) < 1e-6 and b_ != order[-1]:
                vk = b_ + 1                      # a joint already stands there: the stub tees off it
                break
            if min(pa[0], pb[0]) - 1e-6 <= jx <= max(pa[0], pb[0]) + 1e-6:
                k = max(a_, b_)
                pts.insert(k, [jx, y])
                for w2 in kept:                  # joins counted past the new vertex move up one
                    for e in ("end1", "end2"):
                        ee = w2.get(e)
                        if ee and ee[0] == "wire" and ee[1] == run and ee[2] >= k + 1:
                            w2[e] = ["wire", run, ee[2] + 1]
                vk = k + 1
                break
        if vk is None:
            raise EditError(f"{args[0]}'s run does not reach {dx:g} grids out along its row; pick a smaller DX")
        w["points"] = pts
        fy = round(y + dy * GRID, 4)
        stand = len(args) > 3 and args[3] == "stand"    # the box stands down the stub, for a tight row
        po = pin_request(layout, pin, 0, 0, kind="net")
        if stand:
            po.x, po.y, po.dx, po.dy, po.drawn = jx, fy, None, None, True
            po.angle = math.pi / 2 if dy < 0 else -math.pi / 2      # the pin points back up the stub
            pts = [[jx, y], [jx, fy]]
        else:
            po.x, po.y, po.dx, po.dy, po.drawn = round(jx + sgn * GRID, 4), fy, None, None, True
            pts = [[jx, y], [jx, fy], [po.x, fy]]
        layout.pinned = [(p, q) for p, q in getattr(layout, "pinned", []) if tuple(p) != pin] + [(pin, po)]
        stub = {"net": layout.circuit.net_of(*pin).name, "points": pts,
                "end1": ["wire", run, vk], "end2": ["port", pin[0], pin[1]], "drawn": True}
        # a second tap on the pin takes the first's stub (left behind, it dangled off the run)
        old_i = next((i for i, w2 in enumerate(kept) if list(w2.get("end2", ())) == ["port", pin[0], pin[1]]
                      and list(w2.get("end1", ()))[:2] == ["wire", run]), None)
        if old_i is None:
            kept.append(stub)
        else:
            kept[old_i] = stub
        layout.kept_wires = kept
    elif verb == "why":
        pin = _pin(layout, args[0])
        layout.why_requests = getattr(layout, "why_requests", []) + [pin]
    elif verb == "map":
        ref = args[0] if args and args[0] in layout.placements else None
        radius = int(args[-1]) if args and args[-1].isdigit() else 14
        # drawn after routing, so the wires show
        layout.map_requests = getattr(layout, "map_requests", []) + [(ref, radius)]
    else:
        raise EditError(f"unknown command {verb}; see sch edit --help")


# --- the cell map ---------------------------------------------------------

def cell_map(layout: Layout, ref: str | None = None, radius: int = 14) -> str:
    """Claims as characters, one per 1.27 mm cell, Y up. Parts take a
    letter (legend below), pin tips `o`, lanes `.`, a feedback loop's
    path `:`, wires `-` `|` and `+` where two cross, ports `#`, nothing ` `."""
    cl: Claims = layout.claims
    if ref is not None:
        from .place import part_rect
        x0, y0, x1, y1 = part_rect(layout, ref)
        c0, c1 = cell_of(x0, y0), cell_of(x1, y1)
        bx0, by0, bx1, by1 = c0[0] - radius, c0[1] - radius, c1[0] + radius, c1[1] + radius
    else:
        cs = list(cl.owner) + list(cl.wire) + list(cl.tips)
        if not cs:
            return "(empty)"
        bx0, by0 = min(c[0] for c in cs) - 2, min(c[1] for c in cs) - 2
        bx1, by1 = max(c[0] for c in cs) + 2, max(c[1] for c in cs) + 2
    owners = sorted({o for o in cl.owner.values()} | {o for o in cl.tips.values()})
    glyph: dict[str, str] = {}
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    k = 0
    for o in owners:
        if o.startswith("PORT"):
            glyph[o] = "#"
        else:
            glyph[o] = letters[k % len(letters)]; k += 1
    rows = []
    for j in range(by1, by0 - 1, -1):
        row = []
        for i in range(bx0, bx1 + 1):
            c = (i, j)
            ch = " "
            if c in cl.tips:
                ch = "o"
            elif c in cl.owner:
                ch = glyph[cl.owner[c]]
            elif c in cl.wire:
                dirs = set().union(*cl.wire[c].values())
                ch = "+" if dirs == {"h", "v"} else ("-" if "h" in dirs else "|")
            elif c in cl.loops:
                ch = ":"
            elif c in cl.lanes:
                ch = "."
            row.append(ch)
        rows.append(f"{j:5d} " + "".join(row))
    # column ruler: a tick every 4 cells (one grid is 2 cells)
    ruler = "      " + "".join("|" if i % 4 == 0 else " " for i in range(bx0, bx1 + 1))
    num = [" "] * (bx1 - bx0 + 1)
    for i in range(bx0, bx1 + 1):
        if i % 4 == 0:
            for k, ch in enumerate(str(i)):
                if i - bx0 + k < len(num):
                    num[i - bx0 + k] = ch
    numline = "      " + "".join(num)
    shown = {cl.owner[c] for c in cl.owner if bx0 <= c[0] <= bx1 and by0 <= c[1] <= by1}
    shown |= {cl.tips[c] for c in cl.tips if bx0 <= c[0] <= bx1 and by0 <= c[1] <= by1}
    legend = "  ".join(f"{g}={o}" for o, g in sorted(glyph.items(), key=lambda kv: kv[1]) if g != "#" and o in shown)
    lines = rows + [ruler, numline, "cells of 1.27 mm; a grid is 2 cells. " + legend]
    if ref is not None:
        # the part's pins: number, name, tip cell, exit direction, net
        arrows = {(1, 0): "right", (-1, 0): "left", (0, 1): "up", (0, -1): "down"}
        for q in layout.circuit.parts[ref].comp.symbol.pins:
            t = cell_of(*layout.pin_tip(ref, q.number))
            d = layout.pin_dir(ref, q.number)
            n = layout.circuit.net_of(ref, q.number)
            lines.append(f"  {ref}.{q.number:<3} {q.name:<10} tip ({t[0]},{t[1]}) {arrows.get((int(round(d[0])), int(round(d[1]))), '?'):<5} {n.name if n else '-'}")
    return "\n".join(lines)


def why_pin(layout: Layout, pin) -> str:
    """After routing: where this pin's wire went, or every port spot tried
    and the claim that refused each."""
    from .route import _port_candidates, port_rect_at
    cl: Claims = layout.claims
    net = layout.circuit.net_of(*pin)
    if net is None:
        return f"{pin[0]}.{pin[1]}: on no net"
    lines = [f"{pin[0]}.{pin[1]} ({net.name}) tip {cell_of(*layout.pin_tip(*pin))}:"]
    for w in layout.wires:
        for e in (w.end1, w.end2):
            if e[0] == "pin" and (e[1], e[2]) == tuple(pin):
                other = w.end2 if e is w.end1 else w.end1
                lines.append(f"  wired, {len(w.points) - 1} segment(s) to {other[0]} {' '.join(str(v) for v in other[1:])}")
    kind = _kind(net) if net.power else "net"
    ignore = {pin[0]} | {f"{r}.{n}" for r, n in net.pins if r == pin[0]}
    own = layout.port_for.get(tuple(pin))
    if own:
        po = next(p for p in layout.ports if p.id == own)
        lines.append(f"  its port {own} is at {cell_of(po.x, po.y)}; spots tried, in order:")
        ignore.add(own)
    # judge the spots as the router saw them: without this pin's own wire
    saved = cl.wire
    mine = {c for c, w in cl.wire.items() if net.name in w and any(e[0] == "pin" and (e[1], e[2]) == tuple(pin)
                                                                   for i in {cl.wire_of[c][net.name]} for e in (layout.wires[i].end1, layout.wires[i].end2))}
    cl.wire = {c: w for c, w in saved.items() if c not in mine}
    for (x, y), body in _port_candidates(layout, pin, kind, net.name):
        rect = port_rect_at(net.name, kind, (x, y), body)
        c = cell_of(x, y)
        if own and c == cell_of(po.x, po.y):
            lines.append(f"  port at {c}: taken (this one)")
            break
        if cl.free(rect, ignore=ignore, net=net.name):
            path = cl.route(net.name, cell_of(*layout.pin_tip(*pin)), None, {c: (int(round(body[0])), int(round(body[1])))}, allow=set(), limit=2500,
                            start_dirs=[(int(round(layout.pin_dir(*pin)[0])), int(round(layout.pin_dir(*pin)[1])))])
            lines.append(f"  port at {c}: spot free, {'route found (%d cells)' % len(path) if path else 'no route'}")
        else:
            lines.append(f"  port at {c}: {_why_not_free(cl, [rect], ignore)}")
    cl.wire = saved
    return "\n".join(lines)


# --- entry ----------------------------------------------------------------

def run(layout: Layout, commands: list[str], out) -> tuple[list[str], list[str]]:
    """Apply commands in order. A refused command is reported and skipped;
    the rest still run, so every refusal of the list is said at once.
    Returns the commands applied and the refusals, each refusal as
    `COMMAND — why`; `sch edit` writes nothing when any was refused."""
    applied, refused = [], []
    lines = [ln.strip() for cmd in commands for ln in cmd.split(";") if ln.strip()]
    layout._standing = {}
    for n, line in enumerate(lines):
        layout.later = lines[n + 1:]        # `unport` asks whether a later `port` keeps the terminal
        for word in line.split()[1:2]:      # the part a command names is measured as it stood before the list touched it
            for r in word.split(","):
                r = r.split(".")[0]
                for one in (getattr(layout, "blocks", {}) or {}).get(r, [r]) if r not in layout.placements else [r]:
                    if one in layout.placements and getattr(layout, "claims", None) is not None:
                        _standing(layout, one)
        try:
            if apply(layout, line, out) is False:
                continue            # a no-op that said so; not applied, not refused
            applied.append(line)
            if not line.lower().startswith("map"):
                print(f"ok: {line}", file=out)
        except EditError as e:
            refused.append(f"{line} — {e}")
            print(f"refused: {line} — {e}", file=out)
        except (IndexError, ValueError) as e:
            refused.append(f"{line} — bad arguments ({e})")
            print(f"refused: {line} — bad arguments", file=out)
    return applied, refused


def _lies_two_pin(layout: Layout, ref: str) -> bool:
    """A two-pin part whose pins leave its body left and right as it stands."""
    from .scene import _placed_side
    pl = layout.placements.get(ref)
    part = layout.circuit.parts.get(ref)
    if pl is None or part is None or len(part.comp.symbol.pins) != 2:
        return False
    return {_placed_side(q.orientation, pl.angle, pl.hflip) for q in part.comp.symbol.pins} == {"left", "right"}
