# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Geometry on a claims map, shared by the placer (pinblocks.py), edit and
route: a part's extent and claims, its lanes and ports, the rail tests. A
spot is free only if the part's whole extent -- symbol, pins, text, and
the room its port will need -- is unclaimed (claims.py).
"""
from __future__ import annotations

import math
import os
import re

from .claims import CELL, Claims
from .model import GRID, S, Circuit, Layout, Net, Part, Placement, snap, snap_pin

G = GRID
FLAG_OUT = (3, 5, 7)   # grids out for a flag: three, then past whatever holds the row
FLAG_MAX = 14      # ...and when all of those are held, the nearest spot that is free at all
WHY: set = set()    # refs to explain: every rejected slot and the rule that rejected it
_CONNECTOR = {"J", "P", "CN", "X", "CON", "JP"}
_PASSIVE = {"R", "C", "L", "D", "F", "FB", "Z"}


def flag_steps() -> tuple:
    """Grids out to try for a flag: three, then past whatever holds the
    row, then the nearest spot free at all. A flag with nowhere to stand
    leaves its pin bare, and a bare pin is a FAIL -- prog-stdc14's
    VCP_RX has three ground drops across its row and the first spot clear
    of them is eight grids out. Rare enough that no other sheet on
    the shelf or in ~/tools/designs reaches past seven."""
    return FLAG_OUT + tuple(k for k in range(4, FLAG_MAX + 1) if k not in FLAG_OUT)


def two_pins(part: Part, circuit: Circuit):
    """The two pins a passive is placed by: its pins, or for a two-net pot
    one pin from each net."""
    pins = part.comp.symbol.pins
    if len(pins) == 2:
        return pins[0], pins[1]
    if len(pins) == 3 and os.environ.get("SCH_RHEOSTAT_ENDS", "1") != "0":
        # a pot wired as a rheostat (its wiper on one end's net): placed by its two
        # ends, so it stands along its track and the wiper ties to its end beside it
        # (pinblocks._end_tie). Read in pin order, the wiper was an end and the pot
        # lay across its column, each tied pin on a ground of its own (ht7533-raise-resistor)
        nets = [circuit.net_of(part.ref, q.number) for q in pins]
        if all(n is not None for n in nets) and len({id(n) for n in nets}) == 2:
            for i, j in ((0, 1), (0, 2), (1, 2)):
                a, b, w = pins[i], pins[j], pins[3 - i - j]
                if nets[i] is not nets[j] and {a.orientation, b.orientation} in ({"up", "down"}, {"left", "right"}) \
                        and w.orientation not in (a.orientation, b.orientation):
                    return a, b
    if len(pins) == 3 and getattr(part, "kind", "") == "passive" and os.environ.get("SCH_POT_WIPER", "1") != "0":
        # a pot on three nets, one end on a supply (a trimmer from a reference's output to ground,
        # its wiper on TRIM): placed by its wiper and that end, so it hangs from the wiper's pin
        # (Templates: A pot on its wiper). Read in pin order, the output end and the wiper made
        # it a bridge across the chip's two sides (ad586-fine-trim's RV1)
        from .templates import pot_by_wiper
        for q in pins:
            pw = pot_by_wiper(circuit, part, circuit.net_of(part.ref, q.number))
            if pw is not None:
                w, far, _other = pw
                return (w, far) if pins.index(w) < pins.index(far) else (far, w)
    seen, power = {}, set()
    for q in pins:
        n = circuit.net_of(part.ref, q.number)
        if n is not None and n.name not in seen:
            seen[n.name] = q
            if n.power:
                power.add(n.name)
    if len(pins) >= 4 and os.environ.get("SCH_CASE_PINS", "1") != "0":
        # a crystal's case pins on ground (Crystal_GND24: 1 and 3 the
        # crystal, 2 and 4 the can) are not what it is placed by: read in
        # pin order, XIN and GND made the crystal a hang to ground
        # (5p49v6965-crystal's Y1). Its two signal nets, when it has
        # exactly two, are its ends; the case pins take their own symbols
        sig = {k: q for k, q in seen.items() if k not in power}
        if len(sig) == 2 and len(seen) > 2:
            a, b = sig.values()
            return a, b
    ends = list(seen.values())[:2]
    if len(ends) < 2:
        # a standoff or a test point filed as a passive: one pin, nothing to stand between
        raise ValueError(f"{part.ref}: kind=passive is a part with two ends, and {part.ref} has {len(pins)} pin(s) on "
                         f"{len(seen)} net(s); a one-pin part (a standoff, a test point) is kind=connector")
    a, b = ends
    return a, b


def body_extent(part: Part) -> tuple[float, float, float, float]:
    """Local bbox (xmin, ymin, xmax, ymax) in mm, Y up, pins included."""
    xs, ys = [], []
    sym = part.comp.symbol
    for r in sym.rectangles:
        xs += [r.x, r.x + r.width]; ys += [r.y, r.y + r.height]
    for ln in sym.lines:
        xs += [ln.x1, ln.x2]; ys += [ln.y1, ln.y2]
    for pl in sym.polylines:
        for x, y in pl.points:
            xs.append(x); ys.append(y)
    for c in sym.circles:
        xs += [c.cx - c.radius, c.cx + c.radius]; ys += [c.cy - c.radius, c.cy + c.radius]
    for p in sym.pins:
        xs.append(p.x); ys.append(p.y)
    if not xs:
        return -G, -G, G, G
    return min(xs) * S, -max(ys) * S, max(xs) * S, -min(ys) * S


# --- claims for parts -----------------------------------------------------

def part_item(layout: Layout, ref: str):
    """The part as drawn, for claiming. `part.text` is what the writers
    put in the value field -- the value, else the label -- and claiming
    `part.value` instead left a labelled part's text unclaimed: H1's
    STDC14 hung three millimetres under its body and landed on whatever
    was there, which is the one FAIL between prog-stdc14 and its gate.
"""
    from .scene import item_from_symbol, part_pin_text
    part, pl = layout.circuit.parts[ref], layout.placements[ref]
    it = item_from_symbol(ref, part.kind, part.comp, pl.x, pl.y, pl.angle, pl.hflip, part.text,
                          text_side=pl.text_side, rating=part.line2, lift=bool(part.pn_line),
                          pin_text=part_pin_text(layout, ref))
    _remembered_marks(it, part, pl)
    return it


def _remembered_marks(it, part, pl) -> None:
    """A placement that remembers where its Reference and Value sat (a pull,
    an edit) is drawn there by kicad_out, not at marking_positions' spot;
    the item claimed the computed spot. gali-s66's L1 drew its two-line
    NO PART value a grid higher than the item said, so the writer's clear
    side moved C2's labels off a line nothing printed on, and C1 and C2
    read unlike. Only markings that print level are moved here; a standing
    remembered marking keeps the computed claim."""
    import math
    t = getattr(pl, "texts", None) or {}
    rtxt, vtxt, gtxt = t.get("Reference"), t.get("Value"), t.get("Voltage")
    if not (rtxt and vtxt) or part.unit:
        return
    from .scene import Text, MARK_H
    from . import kicad_out
    if kicad_out._markings_collide(part.base_ref or part.ref, rtxt, part.text or "", vtxt):
        return                                   # the writer drops them and computes its own
    deg = int(round(math.degrees(pl.angle))) % 360
    absorbed = getattr(pl, "absorbed", None)
    read_level = (abs(float(absorbed[0])) % 360 < 1e-9 and not absorbed[1]) if absorbed else abs(pl.angle) < 1e-9
    mrot = 90 if deg % 180 == 90 else 0
    mflip = (deg in (90, 180)) != bool(pl.hflip)
    other = {"left": "right", "right": "left"}
    if read_level and not pl.hflip and deg:
        def _undo(txt):
            if not txt:
                return txt
            js = txt[3] if isinstance(txt[3], list) else ([txt[3]] if txt[3] else [])
            return [txt[0], txt[1], (int(txt[2]) + mrot) % 180, [other[j] if (mflip and j in other) else j for j in js] or None]
        rtxt, vtxt, gtxt = _undo(rtxt), _undo(vtxt), _undo(gtxt)
    if vtxt and not gtxt and part.line2:
        rtxt, vtxt, gtxt = kicad_out._stack_rating(vtxt, rtxt, deg)

    def text(s, txt):
        if not s or not txt or (int(txt[2] or 0) + deg) % 180:
            return None
        js = txt[3] if isinstance(txt[3], list) else ([txt[3]] if txt[3] else [])
        js = [other[j] if (mflip and j in other) else j for j in js]
        anchor = "start" if "left" in js else "end" if "right" in js else "middle"
        return Text(s, pl.x + txt[0], pl.y + txt[1], MARK_H, anchor, part.ref)

    want = {s: text(s, txt) for s, txt in ((part.base_ref or part.ref, rtxt), (part.text, vtxt), (part.line2, gtxt)) if s}
    for i, tx in enumerate(it.texts):
        new = want.get(tx.s)
        if new is not None and tx.h == MARK_H and not tx.angle:
            it.texts[i] = new


def part_rect(layout: Layout, ref: str, margin: float = 0.0):
    from .scene import item_bbox
    return item_bbox(part_item(layout, ref), pad=margin)


def drop_room(layout: Layout, ref: str) -> None:
    """Hold the L a sideways power pin's symbol needs, before a flag or a
    passive can take it: the run out, the drop down the port's column,
    and the symbol's rect at this pin's rank among its siblings. A lane
    is a row; the drop is what the row misses, and nothing
    reserved it — H1's third ground walked to the sheet's left edge."""
    from .route import _port_candidates, port_rect_at
    cl: Claims = layout.claims
    circuit = layout.circuit
    part = circuit.parts[ref]
    if part.kind == "passive":
        return
    done: set[str] = set()
    for q in part.comp.symbol.pins:
        n = circuit.net_of(ref, q.number)
        if n is None or not n.power:
            continue
        kind = port_kind(n)
        if kind == "vcc":
            if n.name in done:              # one rail symbol per part and net
                continue
            done.add(n.name)
        tip, d = layout.pin_tip(ref, q.number), layout.pin_dir(ref, q.number)
        if abs(d[1]) > 1e-6:
            continue                        # only a sideways pin drops
        spots = _port_candidates(layout, (ref, q.number), kind, n.name)
        if not spots:
            continue
        (x, y), body = spots[0]
        owner = f"{ref}.{q.number}"
        cl.hold((min(tip[0], x), tip[1], max(tip[0], x), tip[1]), owner)
        cl.hold((x, min(tip[1], y), x, max(tip[1], y)), owner)
        cl.hold(port_rect_at(n.name, kind, (x, y), body), owner)


def _reserve_rects(layout: Layout, ref: str) -> list:
    """A part's claim, piece by piece: body outlines, pins, text. ICs and
    connectors get a one-cell pad on the body; passives none."""
    from .scene import item_rects
    part = layout.circuit.parts[ref]
    return item_rects(part_item(layout, ref), pad=0.0 if part.kind == "passive" else CELL)


def place_ports(layout: Layout, ref: str) -> None:
    """Ports for a just-placed part's power pins. On an IC or connector
    every rail pin gets a box three grids out in its own row (a standing
    bar would cross the next pin's row); a passive's symbol stands one
    grid past the pin, found by claim_port among its few spots."""
    from .route import claim_port
    from .edit import pin_request, _pin_port
    circuit = layout.circuit
    part = circuit.parts[ref]
    # the part's flags out of its block, pinned the moment it lands:
    # straight out, or aside when a passive holds the pin's line
    for pin in getattr(circuit, "flag_pins", ()):
        # a pin joined to another of this part's pins on the same net asks for no box of
        # its own (pinblocks._join_named_twice)
        if tuple(pin) in getattr(layout, "named_once", ()):
            continue
        if pin[0] == ref and pin not in layout.port_for:
            d = layout.pin_dir(*pin)
            dx, dy = round(d[0]), round(d[1])
            spots = [(k * dx, k * dy) for k in flag_steps()]
            # a part already lying on the pin's own line, on its net (a series part off an
            # output, its own flag past it): the line goes on through that part, and a box
            # straight out stands past it on the same row as the part's own flag, the run
            # routed up over the part to reach it (mcp6001-test-circuit's VOUT past R5 and
            # VL, two flags on one row: no one column holds both). The flag taps its node
            # aside instead. SCH_FLAG_PAST_LINE=1 lets it stand past
            line = _line_past(circuit, layout, pin) if os.environ.get("SCH_FLAG_PAST_LINE", "0") != "1" else None
            if line is not None:
                spots = [(k * dx, k * dy) for k in flag_steps() if k * G < line - 1e-6]
                spots += [(out * dx + side * dy, out * dy + side * dx)
                          for out in (1, 2, 3, 4) for side in (2, -2, 3, -3, 4, -4)]
            elif _continued(circuit, layout, pin):
                spots += [(out * dx + side * dy, out * dy + side * dx)
                          for out in (1, 2, 3, 4) for side in (3, -3, 2, -2, 4, -4)]
            away = rail_down_beside(layout, pin)
            if away is not None and line is None:
                # a bottom pin a grid beside a rail turned down on its own column (an
                # OPA690's DIS by -VS, an INA105's REF by V-): the flag steps aside on its
                # own branch, away from the rail, which keeps the column. Straight down,
                # the rail doglegged across the flag's run to an upright symbol
                spots = [(away * side, -out) for side in (2, 3) for out in (2, 3, 4)] + spots
            # a spot whose last grid of approach another part holds first: its wire came in
            # round that part and stepped into the box half a grid off it (adsr-ld-3v3's B
            # past Q2A's name; `symbol-lead`). Then any spot, as before
            from .route import lead_walled
            placed_ = False
            for strict in ((True, False) if os.environ.get("SCH_FLAG_LEAD_ROOM", "1") != "0" else (False,)):
                for gdx, gdy in spots:
                    po = pin_request(layout, pin, gdx, gdy)
                    if line is not None and (gdx * dy - gdy * dx):
                        # aside: the box stands on a stub straight off the line, its tail back
                        # down the stub (the tapped shape, pinblocks._inner_far_tee)
                        s = (gdx * dy * dy, gdy * dx * dx)
                        s = (math.copysign(1.0, s[0]) if s[0] else 0.0, math.copysign(1.0, s[1]) if s[1] else 0.0)
                        po.angle = math.atan2(s[1], s[0])
                        if not _stub_clear(layout, pin, gdx * dx * dx, gdy * dy * dy, s):
                            continue
                    if strict and lead_walled(layout, pin, po):
                        continue
                    nw, nr = len(layout.warnings), len(getattr(layout, "port_refused", []))
                    if _pin_port(layout, pin, po) is not None:
                        layout.pinned = getattr(layout, "pinned", []) + [(pin, po)]
                        placed_ = True
                        break
                    del layout.warnings[nw:]                # a spot that was tried, not a finding
                    if hasattr(layout, "port_refused"):
                        del layout.port_refused[nr:]
                if placed_:
                    break
            if not placed_:
                layout.warnings.append(f"{ref}.{pin[1]}: no spot for its flag, straight or aside")
    # A power pin gets its symbol, claimed now so nothing lands where it
    # stands: ground is a symbol per pin (joining two pins
    # to one ground is rare, never the drawing's first choice); a rail
    # is one symbol per part and net, the bus the sibling pins join.
    # A rail pin already holding its port (a pinned one kept through
    # --rewire) is the part's bar for that net: a sibling claiming a
    # second bar left it wired to nothing (highside U5, Q1)
    done: set[str] = set()
    for q in part.comp.symbol.pins:
        n = circuit.net_of(ref, q.number)
        if n is not None and n.power and (ref, q.number) in layout.port_for:
            done.add(n.name)
    behind = {n for g in part.comp.symbol.stacks() for n in g[1:]}
    for q in part.comp.symbol.pins:
        n = circuit.net_of(ref, q.number)
        if ref in layout.bus_caps and _kind(n) == "vcc" if n is not None else False:
            continue
        if n is None or not n.power or (ref, q.number) in layout.port_for:
            continue
        if q.number in behind:
            # one drawn pin, one symbol: a chip's three GND pins drawn on
            # top of each other are one node, and three ground symbols
            # stood on the one tip (sch/pinstack.py)
            continue
        kind = kind_at_pin(circuit, ref, q.number, n)
        if kind == "vcc":
            if n.name in done:
                continue
            done.add(n.name)
        pid = claim_port(layout, n, kind, (ref, q.number))
        if pid is None:
            layout.warnings.append(f"{ref}.{q.number}: no room for a {n.name} {'symbol' if kind == 'gnd' else 'port'} near the pin")


def rail_pins(circuit, ref: str) -> list | None:
    """A two-pin passive's pins that sit on a power net, as (pin, net).
    None when the part is not a two-pin passive at all, which is a
    different answer from "none of its pins is on a rail"."""
    part = circuit.parts.get(ref)
    if part is None or part.kind != "passive" or len(part.comp.symbol.pins) != 2:
        return None
    rails = [(q.number, circuit.net_of(ref, q.number)) for q in part.comp.symbol.pins]
    return [(num, n) for num, n in rails if n is not None and n.power]


def rail_pin(circuit, ref: str):
    """The pin that must point at its rail and the way it points, +1 up
    to a supply or -1 down to ground. None when the rule does not decide:
    two rail pins want a `face` line and the ranking has no standing to
    guess (node-board), and no rail pin has nothing to say.

    One definition, two readers: `place.faces_rail` asks it of a
    placement and `check.rail_faces` of a drawn sheet. They were written
    twice and agreed by accident for a day."""
    rails = rail_pins(circuit, ref)
    if not rails or len(rails) != 1:
        return None
    num, net = rails[0]
    return num, (1.0 if kind_at_pin(circuit, ref, num, net) == "vcc" else -1.0)


def is_bypass(circuit, ref: str) -> bool:
    """A two-pin passive with BOTH pins on power nets: a decoupling cap.

    Its whole job is to be near the pin it decouples, which is the one
    thing `where`'s ranking cannot see -- it ranks wire, and a bypass cap
    parked in a corner with its own rail pair draws less wire than one
    sitting under the pin. isense's C10 went to the upper-right corner
    that way and the drafter named it twice. The README has said
    it since the 556 block: the cap on the bus column at the IC's VCC pin.
    """
    part = circuit.parts.get(ref)
    if part is None or part.kind != "passive" or len(part.comp.symbol.pins) != 2:
        return False
    nets = [circuit.net_of(ref, q.number) for q in part.comp.symbol.pins]
    return all(n is not None and n.power for n in nets)


def faces_rail(layout: Layout, ref: str):
    """Does this part's rail pin point at its rail? True, False, or None
    when `rail_pin` does not decide.

    The question `check.rail_faces` asks of a drawn sheet, asked of a
    placement instead, so a spot can be ranked on it before anything is
    written."""
    got = rail_pin(layout.circuit, ref)
    if got is None:
        return None
    num, want = got
    try:
        d = layout.pin_dir(ref, num)
    except Exception:
        return None
    if d is None or abs(d[1]) < 0.5:
        return False                      # sideways: pointing at neither
    return (d[1] > 0) == (want > 0)


def _claim_part(layout: Layout, ref: str, rect=None, anchored_pin: str | None = None) -> None:
    """Claim a part's cells, leaving its pin tips unclaimed so wires can
    end there. A passive's free pin gets a short lane; the pin its wire
    arrives at does not (the wire comes along the row, not the pin)."""
    from .scene import item_rects, item_text_rects
    cl: Claims = layout.claims
    part = layout.circuit.parts[ref]
    it = part_item(layout, ref)
    # text is claimed apart from the body: a wire that clears a label may
    # pass a cell the label touches (highside-out's CS row)
    for r in item_rects(it, pad=0.0 if part.kind == "passive" else CELL, texts=False):
        cl.claim(r, ref)
    for r in item_text_rects(it):
        cl.claim_text(r, ref)
    for q in part.comp.symbol.pins:
        n = layout.circuit.net_of(ref, q.number)
        cl.open_tip(layout.pin_tip(ref, q.number), layout.pin_dir(ref, q.number), ref, n.name if n else None)
        if part.kind == "passive" and n is not None and not n.power and q.number != anchored_pin:
            cl.lane(layout.pin_tip(ref, q.number), layout.pin_dir(ref, q.number), f"{ref}.{q.number}", max_len=6)
    from .pinblocks import _loop_lanes
    _loop_lanes(layout, ref)


class _SlotState:
    def __init__(self, spare_x: float, ranks: dict | None = None):
        self.spare_x = spare_x
        self.ranks = ranks or {}
        self.side_count = getattr(ranks, "side_count", {})


def rail_turns_down(layout: Layout, pin) -> bool:
    """Does a supply on this chip pin stand turned down on the pin's column (a rail
    on a chip's bottom pin: an op amp's V- on -15V)? The test `route._port_candidates`
    stands the symbol by."""
    part = layout.circuit.parts[pin[0]]
    net = layout.circuit.net_of(*pin)
    if net is None or not net.power or part.kind != "ic" or layout.pin_dir(*pin)[1] > -0.5:
        return False
    if kind_at_pin(layout.circuit, pin[0], pin[1], net) != "vcc" or os.environ.get("SCH_RAIL_DOWN", "1") == "0":
        return False
    return len(part.comp.symbol.pins) > 3 or bool(getattr(part, "unit", None)
                                                  and os.environ.get("SCH_RAIL_DOWN_UNIT", "1") != "0")


def rail_down_beside(layout: Layout, pin) -> float | None:
    """For a chip's bottom pin a grid beside another bottom pin whose rail stands
    turned down on its column: the way away from that rail (+1 right, -1 left).
    None otherwise. SCH_RAIL_DOWN_BESIDE=0 reads none."""
    if os.environ.get("SCH_RAIL_DOWN_BESIDE", "1") == "0" or pin[0] not in layout.placements:
        return None
    part = layout.circuit.parts[pin[0]]
    if part.kind != "ic" or layout.pin_dir(*pin)[1] > -0.5:
        return None
    tip = layout.pin_tip(*pin)
    for q in part.comp.symbol.pins:
        if q.number == pin[1] or layout.pin_dir(pin[0], q.number)[1] > -0.5:
            continue
        t = layout.pin_tip(pin[0], q.number)
        if abs(abs(t[0] - tip[0]) - G) < 1e-6 and abs(t[1] - tip[1]) < 1e-6 \
                and rail_turns_down(layout, (pin[0], q.number)):
            return 1.0 if tip[0] > t[0] else -1.0
    return None


def _continued(circuit: Circuit, layout: Layout, pin) -> bool:
    """Does a passive continue this pin's line? A vertical pin's passives
    stack straight along it (the shunt under a source), so the passive is
    the line and the flag taps the node. A sideways IC pin keeps its flag
    band first: its passives are taps and feedback, not the line (the
    LFO's TRI output with C1 across it)."""
    net = circuit.net_of(*pin)
    if net is None or pin[0] not in layout.placements or layout.pin_dir(*pin)[1] == 0:
        return False
    return any(circuit.parts[r].kind == "passive" for r, _ in net.pins if r != pin[0])


def _line_past(circuit: Circuit, layout: Layout, pin) -> float | None:
    """How far out along a pin's line the nearest other part already placed on the
    pin's net lies, a pin of it on the line and the part's far pin on further out:
    the line goes on through that part (a series resistor off an output). None when
    no such part stands there."""
    net = circuit.net_of(*pin)
    if net is None or pin[0] not in layout.placements:
        return None
    tip, d = layout.pin_tip(*pin), layout.pin_dir(*pin)
    best = None
    for r, num in net.pins:
        if r == pin[0] or r not in layout.placements or circuit.parts[r].kind != "passive":
            continue
        t = layout.pin_tip(r, num)
        along = (t[0] - tip[0]) * d[0] + (t[1] - tip[1]) * d[1]
        aside = abs((t[0] - tip[0]) * d[1] - (t[1] - tip[1]) * d[0])
        if along < G / 2 or aside > 1e-6:
            continue
        far = [q.number for q in circuit.parts[r].comp.symbol.pins if q.number != num
               for o in [layout.pin_tip(r, q.number)]
               if abs((o[0] - tip[0]) * d[1] - (o[1] - tip[1]) * d[0]) < 1e-6
               and (o[0] - tip[0]) * d[0] + (o[1] - tip[1]) * d[1] > along + 1e-6]
        if not far:
            continue
        # the line goes on to that part's own flag (pin-blocks.md: a chip pin's own flag
        # whose line goes on through a series part to that part's flag). A part whose far
        # pin is on a net with no flag or rail symbol of its own is no line going on but a
        # loop coming back (a follower's feedback cap out on its output row, back to MID):
        # the output's flag stands on its own row past it. A rail is the part's own
        # symbol (highside-50ma's OUT between D2 and D1 up to ground taps aside)
        flagged = {m.name for p_ in getattr(circuit, "flag_pins", ()) for m in [circuit.net_of(*p_)] if m is not None}
        if not any(m is not None and m is not net and (m.name in flagged or m.power or getattr(m, "terminal", False))
                   for n_ in far for m in [circuit.net_of(r, n_)]):
            continue
        best = along if best is None else min(best, along)
    return best


def _stub_clear(layout: Layout, pin, ox: float, oy: float, s: tuple) -> bool:
    """A stub off a pin's line, (ox, oy) grids out along it, two grids toward s:
    clear of every part's body and text, and of every pin tip at its foot or
    across the line from it (a hang's drop there, the stub on top made a cross)."""
    tip = layout.pin_tip(*pin)
    fx, fy = tip[0] + ox * G, tip[1] + oy * G
    ex, ey = fx + s[0] * 2 * G, fy + s[1] * 2 * G
    lo_x, hi_x = min(fx, ex), max(fx, ex)
    lo_y, hi_y = min(fy, ey), max(fy, ey)
    for r in layout.placements:
        rect = part_rect(layout, r)
        if rect[0] < hi_x + 1e-6 and rect[2] > lo_x - 1e-6 and rect[1] < hi_y - G / 4 and rect[3] > lo_y + G / 4 \
                if s[1] else rect[1] < hi_y + 1e-6 and rect[3] > lo_y - 1e-6 and rect[0] < hi_x - G / 4 and rect[2] > lo_x + G / 4:
            return False
        for q in layout.circuit.parts[r].comp.symbol.pins:
            t = layout.pin_tip(r, q.number)
            # on the stub's own column (or row), anywhere a grid either side of the line
            if (abs(t[0] - fx) < G / 2 and abs(t[1] - fy) < 2 * G + 1e-6) if s[1] else \
                    (abs(t[1] - fy) < G / 2 and abs(t[0] - fx) < 2 * G + 1e-6):
                if (r, q.number) != tuple(pin):
                    return False
            # a hang off the same node on the stub's column, however far down: its drop
            # meets the line where the stub leaves it
            n = layout.circuit.net_of(r, q.number)
            if n is not None and n is layout.circuit.net_of(*pin) and (r, q.number) != tuple(pin) and \
                    (abs(t[0] - fx) < G / 2 if s[1] else abs(t[1] - fy) < G / 2):
                return False
    return True


def served_pins(circuit, ref: str) -> set[str]:
    """Every pin on a signal net this part is on. A lane keeps foreign
    parts out of a pin's way; a part wired to that pin is not foreign --
    a feedback cap belongs across the two pins it joins. Power nets are
    excluded: their lanes are the pin's run to its symbol.

    A decoupling cap is the exception, and it is the whole exception. Its
    job is to stand ON that run at the IC's own feed pin -- `bus_caps`
    says so: "its VCC pin joins the feed wire". Excluded from its own
    rails it is foreign to every lane it needs, so all three bus slots
    lose and it lands in the row above the body, alone in a corner with a
    rail pair of its own. Four drafter looks named that shape in one day
    (isense C10, node-board C1 and C3, expo-rail C1), and the one
    block a drafter called beautiful was the one whose caps sat on their
    pins."""
    out: set[str] = set()
    bypass = is_bypass(circuit, ref)
    for q in circuit.parts[ref].comp.symbol.pins:
        net = circuit.net_of(ref, q.number)
        if net is None or (net.power and not bypass):
            continue
        out |= {f"{r}.{n}" for r, n in net.pins}
    return out


def _ports_fit(layout: Layout, ref: str) -> bool:
    """Would this part's power pins each get a port one grid out? Checked
    before committing so a part never lands where its port cannot."""
    from .route import port_rect_at
    circuit = layout.circuit
    cl: Claims = layout.claims
    for q in circuit.parts[ref].comp.symbol.pins:
        n = circuit.net_of(ref, q.number)
        if n is None or not n.power or (ref in layout.bus_caps and _kind(n) == "vcc"):
            continue
        tip, d = layout.pin_tip(ref, q.number), layout.pin_dir(ref, q.number)
        rect = port_rect_at(n.name, _kind(n), (tip[0] + d[0] * G, tip[1] + d[1] * G), d)
        # a part standing in a pin's lane (it continues that pin) may put
        # its port there too: the shunt under a source, its ground below
        if not cl.free(rect, ignore={ref}, lanes_ok=served_pins(circuit, ref)):
            return False
    # and its flags out of the block (circuit.flag_pins), at their band spot
    from .edit import pin_request, band_rect
    from .ports import BODY_DIR
    import math as _m
    for pin in getattr(circuit, "flag_pins", ()):
        if pin[0] != ref:
            continue
        d = layout.pin_dir(*pin)
        po = pin_request(layout, pin, 3 * round(d[0]), 3 * round(d[1]))
        dd = BODY_DIR[po.kind]; c, sn = _m.cos(po.angle), _m.sin(po.angle)
        body = (dd[0] * c - dd[1] * sn, dd[0] * sn + dd[1] * c)
        boxes = {q.id for q in layout.ports if q.kind == "net"}
        if not cl.free(band_rect(po, body), ignore={ref, f"{ref}.{pin[1]}"} | boxes, net=po.net, lanes_ok={f"{ref}.{pin[1]}"}):
            return False
    return True


def _why_not_free(cl: Claims, rects, ignore, net: str | None = None, skip: set = frozenset()) -> str:
    """What Claims.free found in the way, the same tests in the same
    order; `net` as free was given it, for a tip of another net beside
    the spot (U1C.8's SVF_LP read "free? " with nothing named, svf run 5)."""
    from .claims import rect_cells
    seen = []
    for r in rects:
        for c in rect_cells(r):
            if c in skip:
                continue
            o = cl.owner.get(c)
            if o and o not in ignore:
                seen.append(f"owner {o}")
            elif c in cl.wire:
                seen.append("wire " + ",".join(cl.wire[c]))
            elif cl.lanes.get(c) and cl.lanes[c] not in ignore:
                seen.append(f"lane {cl.lanes[c]}")
            elif cl.loops.get(c) and cl.loops[c] not in ignore:
                seen.append(f"loop {cl.loops[c]}")
            elif c in cl.tips and cl.tips[c] not in ignore:
                seen.append(f"tip {cl.tips[c]}")
            elif net is not None:
                for n in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)):
                    tn = cl.tip_net.get(n)
                    if tn is not None and tn != net and cl.tips.get(n) not in ignore:
                        seen.append(f"beside tip {cl.tips.get(n)} ({tn})")
    return "free? " + ", ".join(sorted(set(seen))[:4])


# --- helpers -------------------------------------------------------------

def _lane_len(net: Net) -> int:
    """Cells an IC or connector pin owns in front of it: three grids of
    stub and the box its port stands in (ports.py: 10 + 6 per letter,
    in tenths of a grid). Every connected pin gets this, whether or not
    a port is drawn: the room is the pin's, so nothing lands where its
    port would go."""
    import math as _m
    if net.power:
        # a rail symbol is a glyph, not a box sized by the net's name: it
        # stands one grid out and is as deep as port_rect_at draws it.
        # Sized by the name it was thirteen cells in front of a ground pin
        from .route import port_rect_at
        r = port_rect_at(net.name, port_kind(net), (0.0, 0.0), (0, 1))
        return 2 + _m.ceil(max(abs(r[1]), abs(r[3])) / CELL) + 1
    box = (10 + 6 * max(len(net.name), 2)) / 10.0        # grids
    return 6 + _m.ceil(box * 2) + 1


def _chain_end(circuit: Circuit, net: Net, seen: set, depth: int = 0) -> str | None:
    """Follow a net through two-pin passives until it hits a rail: "gnd",
    "vcc", or None when it reaches an IC/connector or branches out."""
    if net.power:
        return _kind(net)
    if depth > 6:
        return None
    ends = set()
    for ref, num in net.pins:
        if ref in seen:
            continue
        part = circuit.parts[ref]
        if part.kind != "passive":
            return None
        a, b = two_pins(part, circuit)
        other = b if a.number == num else a
        nxt = circuit.net_of(ref, other.number)
        if nxt is None:
            return None
        ends.add(_chain_end(circuit, nxt, seen | {ref}, depth + 1))
    return ends.pop() if len(ends) == 1 else None


_POWER_PIN = re.compile(r"^(A?V(CC|DD|IN|BAT|S|\+)|V\+|VP|\+?\d+(\.\d+)?V\d*|VSUP)", re.I)   # a pin name that says supply; 3.3V too


def _rail_rank(circuit: Circuit, net: Net) -> int:
    """0 ground, 1 a reference standing down, 2 a declared power net, 3 one
    that feeds a pin named like a supply on an IC (VCC, VDD, V+, AVDD...)."""
    if _kind(net) == "gnd":
        return 1 if getattr(net, "reference", "") else 0
    for ref, num in net.pins:
        part = circuit.parts[ref]
        if part.kind == "ic":
            q = next((q for q in part.comp.symbol.pins if q.number == num), None)
            if q is not None and _POWER_PIN.match(q.name.replace(" ", "")):
                return 3
    return 2


def _kind(net: Net) -> str:
    """A `reference` line says which way its net stands, whatever the name."""
    ref = getattr(net, "reference", "")
    if ref:
        return "gnd" if ref == "down" else "vcc"
    return kind_of_name(net.name)


def kind_at_pin(circuit, ref: str, num: str, net: Net) -> str:
    """A power net's kind at one pin: the net's, except a reference the file
    faces the other way at this pin (`templates.kind_at`)."""
    from .templates import kind_at
    return kind_at(circuit, ref, num, net)


def kind_of_name(name: str) -> str:
    """gnd or vcc, from the net's name alone (a power net's only two kinds)."""
    n = name.upper()
    # an earth or chassis net is a ground too: EARTH on the power line drew as an
    # upward rail symbol, a ground only renamed GND_EARTH (nxe1-ripple-noise-test).
    # SCH_EARTH_GND=0 reads only the GND names
    earth = os.environ.get("SCH_EARTH_GND", "1") != "0" and (
        n in ("EARTH", "CHASSIS", "PE", "FG") or n.startswith(("EARTH", "CHASSIS")) or n.endswith("GND"))
    return "gnd" if n.startswith("GND") or n in ("VSS", "AGND", "DGND", "PGND", "0V") or earth else "vcc"


def negative_name(name: str) -> bool:
    """A rail below ground, by its name: -12V, -5V, -VS, -15V_A (a leading
    minus), V- or VS- (a trailing one), VEE, VNEG and NEG12 (a word for
    it). A name with the minus in its middle (A-B) says nothing. VSS is a
    ground already (`kind_of_name`). The name is the test because the
    `power` line carries no voltage, and every negative rail in the
    library and the fixtures is named this way."""
    n = name.upper()
    return n.startswith("-") or n.endswith("-") or n in ("VEE", "V-") or n.startswith(("VEE", "VNEG", "NEG"))


def negative_rail(net) -> bool:
    """A rail on the `power` line below ground, drawn turned down: its
    symbol points down wherever it stands, and a part from a node to it
    hangs down to it (pin-blocks.md, Every block). A `reference` line says
    its own way and wins; SCH_NEG_DOWN=0 stands every rail up again."""
    if net is None or not getattr(net, "power", False) or getattr(net, "reference", ""):
        return False
    if os.environ.get("SCH_NEG_DOWN", "1") == "0":
        return False
    return kind_of_name(net.name) == "vcc" and negative_name(net.name)


def ground_name_hidden(name: str) -> bool:
    """A ground symbol drops its name only on the net called GND: the shape is
    that name. Any other ground (GND1, GND2, AGND, PGND, 0V) is a net of its
    own and says which: hidden on every name starting GND, an isolator's
    GND1 and GND2 drew as one ground (ACPL-C79A, AMC1300)."""
    return name.upper() == "GND"


FLAG_KIND = "net"       # a signal net's flag is a box (a global label), never a plain label, a hard rule (cli sets it)


def port_kind(net: Net, kind: str | None = None) -> str:
    """The kind a port on this net can be: its symbol on a power net
    (ground standing down, a rail standing up); on a signal net a label,
    or a port (a boxed flag with a direction) when the net is one of the
    block's terminals or the caller drew a port. A power net asked for
    as a flag, or a signal net asked for as a symbol, is refused here,
    so no path draws a rail as a box: every IC and connector
    power pin got a boxed GND or +5V three grids out."""
    if net.power:
        want = _kind(net)
        if kind is not None and kind != want:
            raise ValueError(f"{net.name}: a power net's port is a {want}, never a {kind}")
        return want
    if kind in ("net", "label"):
        return kind
    if kind is not None:
        raise ValueError(f"{net.name}: a signal net's port is a label or a net port, never a {kind}")
    return "net" if getattr(net, "terminal", False) else FLAG_KIND


def _other(p: Part, pin, circuit: Circuit):
    a, b = two_pins(p, circuit)
    return b if pin is a else a


def _axis(p: Part, circuit: Circuit):
    a, b = two_pins(p, circuit)
    if abs(a.x - b.x) >= abs(a.y - b.y):
        lo, hi = (a, b) if a.x < b.x else (b, a)
        return lo, hi, abs(a.x - b.x) * S, "x"
    lo, hi = (a, b) if a.y > b.y else (b, a)
    return lo, hi, abs(a.y - b.y) * S, "y"


def _place_vertical(layout, p, x, y, *, up_pin, centered, anchor_up=False, text_side=1, offset=CELL):
    circuit = layout.circuit
    """Stand the part at column x. Centered: middle at y. Otherwise its
    anchored pin sits one cell off the row y (a stub joins it to the
    row), so the row stays a through-line for whatever continues past."""
    lo, hi, length, axis = _axis(p, circuit)
    if axis == "x":
        angle = math.pi / 2 if up_pin is hi else -math.pi / 2
    else:
        angle = 0.0 if up_pin is hi else math.pi
    if centered:
        cy = y
    elif anchor_up:
        cy = y - offset - length / 2      # anchored at its top: hangs below the row
    else:
        cy = y + offset + length / 2      # anchored at its bottom: stands above the row
    layout.placements[p.ref] = Placement(p.ref, round(x, 4), round(cy, 4), angle, text_side=text_side)
    _to_mid(layout, p, lo, hi, 1, cy)
    _align(layout, p.ref)               # JLC pots sit a tenth of a grid off; every tip lands on a cell


def _to_mid(layout, p, lo, hi, k: int, want: float) -> None:
    """The part moved so the middle of its two pins' tips is at `want` along axis k
    (0 x, 1 y). The placement is the symbol's origin, and a symbol whose origin is
    not midway between its pins (BPW34's K at -2 grids and A at +1) stood its tips
    half a grid off the cells, where _align's snap_pin leaves a half cell: its rail
    symbol stood half a grid off the row of its net's others (mcp4728-set-point's D1).
    SCH_PIN_MID=0 leaves the origin where it was."""
    import os
    if os.environ.get("SCH_PIN_MID", "1") == "0" or len(p.comp.symbol.pins) != 2:
        return                          # a switch's four pins or a three-pin part keep their spot
    from .model import snap
    pl = layout.placements[p.ref]
    t0 = layout.pin_tip(p.ref, lo.number)[k]
    mid = (t0 + layout.pin_tip(p.ref, hi.number)[k]) / 2
    off = lambda t: abs(snap(t) - t) > 1e-6
    # only a part the origin left off the cells, moved onto them: a part whose tips
    # already stand on the grid keeps its spot
    if abs(mid - want) > 1e-6 and off(t0) and not off(t0 + (want - mid)):
        if k:
            pl.y = round(pl.y + (want - mid), 4)
        else:
            pl.x = round(pl.x + (want - mid), 4)


def _place_horizontal(layout, p, x, y, *, right_pin, anchor_right=False):
    circuit = layout.circuit
    lo, hi, length, axis = _axis(p, circuit)
    if axis == "x":
        angle = 0.0 if right_pin is hi else math.pi
    else:
        angle = -math.pi / 2 if right_pin is hi else math.pi / 2
    cx = x - length / 2 if anchor_right else x + length / 2
    layout.placements[p.ref] = Placement(p.ref, round(cx, 4), round(y, 4), angle)
    _to_mid(layout, p, lo, hi, 0, cx)
    _align(layout, p.ref)


def _align(layout: Layout, ref: str) -> None:
    """The part moved so its first pin's tip stands on the grid. snap_pin,
    not snap: a part placed on a half-cell row -- the series resistor on a
    potentiometer's wiper -- is not to be rounded off it (model.snap_pin)."""
    pl = layout.placements[ref]
    pins = layout.circuit.parts[ref].comp.symbol.pins
    if not pins:
        return
    tx, ty = layout.pin_tip(ref, pins[0].number)
    pl.x = round(pl.x + (snap_pin(tx) - tx), 4)
    pl.y = round(pl.y + (snap_pin(ty) - ty), 4)


def _spare(layout: Layout, p: Part, st: _SlotState, why: str) -> None:
    """Spare row below everything, walking right until a spot is free."""
    cl: Claims = layout.claims
    bx0, by0, bx1, by1 = cl.bounds()
    y = snap(by0 * CELL + 8 * G)
    for k in range(60):
        layout.placements[p.ref] = Placement(p.ref, snap(st.spare_x + k * 4 * G), y)
        _align(layout, p.ref)
        if all(cl.free(r, ignore={p.ref}) for r in _reserve_rects(layout, p.ref)) and _ports_fit(layout, p.ref):
            _claim_part(layout, p.ref)
            place_ports(layout, p.ref)
            st.spare_x = layout.placements[p.ref].x + 4 * G
            break
    layout.spare.append(p.ref)
    layout.warnings.append(f"{p.ref}: {why}; placed in the spare row")
