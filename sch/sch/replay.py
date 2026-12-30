# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch build after a pull: the layout written back as it is.

A pull copies the sheet into layout.json: every placement, every port
pinned to its pin, every wire with its ends. The build used to feed
that to the placer, which checked each port against its own map of
lanes and margins and refused what KiCad had allowed, then routed
again around the refusals (flux module: ten pins left bare on a
sheet that was already fully wired, and the gate moved it aside). A
pulled layout is not advice; it is the drawing. So a build whose
layout was pulled, and whose circuit file has not changed since, is a
replay: symbols from placements, ports from the pinned ports, wires
verbatim, no placer, no router, no claims map. The checks then run on
the written sheet as on any other, and a finding is a report line,
never a redraw. The placer runs only when the layout lacks a part; a
circuit file that changed since the pull (a paste, an edited line) is
still replayed for every part that has a placement, and the checks say
what the change left unjoined. `sch build --replay` forces a
replay regardless.
"""
from __future__ import annotations

import json
from pathlib import Path

from .model import Layout, Wire


def eligible(layout_path: Path, circuit: Path) -> tuple[bool, str]:
    """Whether this build replays, and the line the report carries."""
    if not layout_path.exists():
        return False, "no layout.json"
    data = json.loads(layout_path.read_text())
    pulled = data.get("pulled")
    if not pulled:
        return False, "layout.json was written by a build, not a pull"
    # the circuit file may have changed since the pull: a paste, a part line
    # edited by hand. The drawing is still the person's for every part that
    # has a placement, so the only thing that sends a build to the placer is
    # a part with no placement (an edit never rebuilds a sheet
    # someone has been massaging)
    try:
        from .circuit import parse
        _title, parts, *_ = parse(circuit)
        refs = [p[0] for p in parts]
    except Exception:
        refs = []
    placed = data.get("placements") or {}
    missing = [r for r in refs if r not in placed]
    if missing:
        return False, f"{len(missing)} part(s) have no placement ({', '.join(missing[:6])}): the placer's job"
    # The NETLIST, not the file. A `flag`, `plan`, title, comment or
    # placement-vocabulary line leaves `netlist_sha` alone by design, and
    # comparing the plain file hash made every one of them announce that the
    # circuit had changed and every part would be placed -- so writing down a
    # `column` line, whose whole purpose is to be carried by a drawing, read
    # as throwing that drawing away (an agent on powerin).
    from .circuit import netlist_sha
    from .sync import sha
    synced = data.get("synced") or {}
    stored = synced.get("netlist")
    changed = (stored != netlist_sha(circuit)) if stored else (synced.get("circuit") != sha(circuit))
    if changed:
        return True, f"replayed from layout.json (pulled {pulled['when']} from {pulled['sheet']}; {circuit.name}'s netlist changed since, every part placed)"
    return True, f"replayed from layout.json (pulled {pulled['when']} from {pulled['sheet']})"


def _sheet(layout, layout_path: Path) -> Path | None:
    """The sheet this layout was pulled from, beside the design."""
    pulled = getattr(layout, "pulled", None) or {}
    name = pulled.get("sheet")
    if not name:
        return None
    target = {".kicad_sch": "kicad"}.get(Path(name).suffix)
    from .project import project
    try:
        pj = project(layout_path)
    except SystemExit:
        return None
    if target:
        s = pj.sheet(target)
        if s.name == name and s.exists():
            return s
    found = [q for q in pj.root.rglob(name) if q.is_file()]
    return found[0] if found else None


def _adopt(layout, layout_path: Path) -> list[str]:
    """The sheet's own symbols in place of the parts library's, where the
    two draw the part differently. The wires being replayed were drawn to
    the sheet's symbols; snapping them onto another set of pins is how
    legacy sheet's four transistors came back shorted."""
    from .pull import adopt_symbols, derive_folds, sheet_folds, sheet_idents, sheet_symbols, swapped
    sheet = _sheet(layout, layout_path)
    if sheet is None:
        pulled = getattr(layout, "pulled", None) or {}
        if pulled.get("sheet"):
            return [f"{pulled['sheet']} is not beside the design; the parts library's symbols are used"]
        return []
    try:
        gone = swapped(layout.circuit, sheet_idents(sheet))
        folds = sheet_folds(sheet, layout_path)
        found = {r: f for r, f in derive_folds(sheet, layout_path).items() if r not in folds}
        if found:
            # kept under the sheet's hash: the next build may no longer be
            # able to work them out (its placements moved on), and the
            # promoted sheet stays as it is until a build promotes again
            from .kicad_out import fold_text
            from .sync import sha
            layout.folds = {**(getattr(layout, "folds", None) or {}),
                            sha(sheet): {r: fold_text(*f) for r, f in sorted(found.items())}}
            folds = {**folds, **found}
        changed = adopt_symbols(layout.circuit, sheet_symbols(sheet, folds), skip=set(gone))
    except Exception as e:                      # a sheet the reader refuses is not worth failing the replay for
        return [f"{sheet.name}: its own symbols could not be read ({e}); the parts library's are used"]
    notes = []
    if gone:
        notes.append(f"{len(gone)} part(s) the circuit file names another part for than {sheet.name} draws; "
                     f"the filed symbol lands and their wires are drawn again: " + ", ".join(sorted(gone)))
    if not changed:
        return notes
    return notes + [f"{len(changed)} part(s) drawn with {sheet.name}'s own symbol, which differs from the filed one: "
                    + ", ".join(sorted(changed))]


def load(layout_path: Path, fetch) -> tuple[Layout, list[str]]:
    """The layout as pulled, ready for a writer. Refuses when a part of
    the circuit has no placement: that is the placer's job."""
    from . import edit
    layout, _src = edit.load(layout_path, fetch)
    notes: list[str] = []
    notes += _adopt(layout, layout_path)
    missing = [r for r in layout.circuit.parts if r not in layout.placements]
    if missing:
        raise SystemExit(f"replay: {len(missing)} part(s) have no placement in {layout_path.name} ({', '.join(missing[:6])}); "
                         "the placer has to run: sch build without --replay")
    # only when the circuit file moved the net since the pull: a sheet that
    # swapped two pins itself (R1 mirrored in KiCad) is replayed as drawn and
    # the check names it. After _adopt: the tips are the sheet's own symbol's
    from .circuit import netlist_sha
    synced = json.loads(layout_path.read_text()).get("synced") or {}
    if synced.get("netlist") and synced["netlist"] != netlist_sha(_src):
        notes += edit.follow_moved_nets(layout)
    # A record outlives what it draws two ways, both on the test board:
    # the part leaves the circuit file (D4, R112 and R113 on the review's
    # dev-board rulings), or the part stays and the net moves off the pin
    # (HALL2_IN to PD4, FLOW to PC6, their old labels left hanging at pins 52
    # and 25). Both lists below can hold the same stale pin: pinned_ports and
    # the build's own `ports` each carried U1.52 on HALL2_IN, and while the
    # pinned one drew, the saved one was skipped for being in `port_for`
    # already. Dropping the pinned copy alone unmasked the other and the sheet
    # did not change at all, so one predicate serves both lists.
    # Two are never stale. A port a wire still reaches is the person's drawing
    # disagreeing with the circuit file about which pin (R1 mirrored in KiCad
    # puts TRI on pin 2), and that is the check's to name, not this function's
    # to delete (test_replay_is_the_sheet). And a `#` ref is the build's own
    # PWR_FLAG, which no circuit file lists (#FLG9, test_receive).
    on_net = {(ref, num, n.name) for n in layout.circuit.nets for ref, num in n.pins}
    # reached by a wire OF ITS NET. A pin the circuit moved to another net
    # carries two records after the edit that drew it: the pull's pinned port
    # on the old net and the new one, and the new net's wire reaches the pin's
    # port. Counted for any net, that wire kept the old record alive, and the
    # new wire was drawn into the old rail symbol: the test board's J31-J34,
    # +12V to OUTn_A, came back on +12V at every build
    reached = {(e[1], e[2], d.get("net")) for d in (getattr(layout, "kept_wires", None) or [])
               for e in (d["end1"], d["end2"]) if e and e[0] == "port" and len(e) > 2}
    said: set = set()

    def stale(ref: str, num: str, net: str) -> bool:
        """Whether this port has nothing left to draw, said once per pin."""
        why = ""
        if ref.startswith("#"):
            return False                        # the build's own flag, not a part
        if ref not in layout.circuit.parts:
            why = (f"{ref}.{num}: its {net} port outlived the part; the circuit file no longer "
                   f"has {ref}, so the record goes with it")
        elif (ref, num, net) not in on_net and (ref, num, net) not in reached:
            why = (f"{ref}.{num}: its {net} port is not on that net any more and no wire reaches "
                   f"it, so the record goes (a net renamed by hand looks like this; "
                   f"`sch paste ... OLD=NEW` renames it instead)")
        if why and (ref, num) not in said:
            said.add((ref, num))
            notes.append(why)
        return bool(why)

    # ports: every pinned port the circuit still stands behind, as pinned.
    # edit._pinned_port already turned a boxed rail into its symbol and said so.
    # The drop is written back to `layout.pinned`, which is what edit.save
    # serialises: filtered into `layout.ports` alone it stopped the symbol being
    # drawn and left the record, so `sch edit` -- which does not replay -- read
    # all six back out and drew them again.
    layout.pinned = [(pin, po) for pin, po in getattr(layout, "pinned", [])
                     if not stale(pin[0], pin[1], po.net)]
    layout.ports, layout.port_for = [], {}
    for pin, po in layout.pinned:
        layout.port_seq += 1
        po.id = f"PORT{layout.port_seq}"
        layout.ports.append(po)
        layout.port_for[tuple(pin)] = po.id
    # the ports a build drew itself (edit.save "ports"): a pasted block's labels
    # and rail symbols come from here, as drawn. edit._ports_out writes this
    # list from what was drawn this run, not by carrying the old one forward, so
    # a stale one skipped here is gone from the next save without a prune.
    from .model import Port
    for d in getattr(layout, "saved_ports", None) or []:
        pin = tuple(d["pin"])
        if pin in layout.port_for or pin[0] not in layout.placements:
            continue                        # a port on a part that is not here is nobody's
        if stale(pin[0], pin[1], d["net"]):
            continue
        layout.port_seq += 1
        po = Port(f"PORT{layout.port_seq}", d["net"], d["kind"], d["x"], d["y"], d.get("angle", 0.0))
        layout.ports.append(po)
        layout.port_for[pin] = po.id
    # wires: verbatim. An end names a pin, the port of a pin, or a vertex of
    # another wire by its index in this same list; an end whose pin or port
    # is gone is written as it lies and the readback reports it
    layout.wires = []
    pins = {(r, q.number) for r, part in layout.circuit.parts.items() for q in part.comp.symbol.pins}
    for i, d in enumerate(getattr(layout, "kept_wires", None) or []):
        ends = []
        for e in (d["end1"], d["end2"]):
            if e[0] == "pin" and (e[1], e[2]) in pins:
                ends.append(("pin", e[1], e[2]))
            elif e[0] == "port" and (e[1], e[2]) in layout.port_for:
                ends.append(("port", layout.port_for[(e[1], e[2])]))
            elif e[0] == "wire":
                ends.append(("wire", int(e[1]), int(e[2])))
            elif e[0] == "flag":
                ends.append(("flag", e[1]))
            elif e[0] == "open":
                ends.append(("open",))                      # left hanging on the sheet; written as drawn, the readback names it
            else:
                ends.append(("open",))
                notes.append(f"{d.get('net', '?')} wire {i}: its end at {tuple(round(v, 2) for v in (d['points'][0] if e is d['end1'] else d['points'][-1]))} names {e[1:]}, which the layout does not have")
        layout.wires.append(Wire(d.get("net", "?"), [tuple(p) for p in d["points"]], ends[0], ends[1]))
    layout.kept_wires = []
    return layout, notes
