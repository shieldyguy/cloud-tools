# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Routing on the claims map.

Power nets never become wires: every pin on one gets a port in the
nearest unclaimed spot along its pin, and a short route to it. Signal
nets are routed pin by pin with A* through unclaimed cells: the first
pin to the second, each further pin to the wire already drawn (a
junction) or to another pin. A pin carries at most one wire. When no
path exists within reach, the pin gets a named port instead, and the
report says so.
"""
from __future__ import annotations

import math
import os

from . import pinstack
from .claims import CELL, MAX_LEN, REACH, SEARCH_LIMIT, Claims, bends as _bends, cell_of, center, path_to_points, wire_ok
from .model import GRID, Layout, Net, PinRef, Port, Wire, snap
from .place import _kind, negative_rail, port_kind
from .ports import BODY_DIR
from .pinspace import FLAG_FIRST, GND_OUT, lead_out

G = GRID
SIBLING_JOIN = 16   # cells: a second pin of one part on a power net joins the first's wire within this
BUS_JOIN = 24       # cells: a decoupling cap's VCC pin joins the feed wire within this, one bend at most


PORT_PAD = 0.3


def port_rect_at(net: str, kind: str, xy, body, pad: float = PORT_PAD):
    from .scene import item_bbox, port_item
    default = BODY_DIR[kind]
    angle = math.atan2(body[1], body[0]) - math.atan2(default[1], default[0])
    return item_bbox(port_item(Port("tmp", net, kind, xy[0], xy[1], angle)), pad=pad)


def claim_port(layout: Layout, net: Net, kind: str, pin: PinRef, skip: set | None = None,
               spots: list | None = None) -> str | None:
    """Claim the nearest free port spot for this pin (no wire yet). The
    kind is the net's (port_kind); asking for another is refused. `skip`
    holds spots already tried and found unreachable; `spots` replaces the
    walk out along the pin with these ((x, y), body) candidates."""
    from .place import _reserve_rects
    # a power net has one kind, and asking for another is refused. A reference is one symbol
    # everywhere (turned up at a PNP's emitter resistor it read as another net):
    # where the file faces a pin on it the other way (`templates.kind_at`) the part still hangs
    # that way, and the symbol stands the net's own way on a jog beside the pin, two grids over
    # at the tip's height, the side toward the block first
    asked = kind
    faced = bool(net.power and getattr(net, "reference", "") and kind in ("vcc", "gnd") and kind != _kind(net))
    if kind == "gnd" and negative_rail(net):
        kind = "vcc"            # a part hanging down to a negative rail: its symbol, turned down (place.negative_rail)
    kind = _kind(net) if faced else port_kind(net, kind)
    if spots is None and faced:
        tip, d = layout.pin_tip(*pin), layout.pin_dir(*pin)
        if d[0] == 0:
            spots = [((tip[0] + sx * k * G, tip[1] + d[1] * G), BODY_DIR[kind]) for k in (2, 3) for sx in (-1.0, 1.0)]
    cl: Claims = layout.claims
    default = BODY_DIR[kind]
    # the owner's pieces, not its bounding box: a stacked dual op amp has
    # room for a port between its units
    body_boxes = _reserve_rects(layout, pin[0])
    owner = layout.circuit.parts[pin[0]]
    if kind == "gnd" and layout.pin_dir(*pin)[1] > 0.5 and _triangle(owner) \
            and os.environ.get("SCH_TOP_GROUND_SHORT", "1") != "0":
        # a triangle's top ground: the chip's reference and part number settle
        # off whatever stands on them as the sheet is saved (kicad_out._settle_chip_text),
        # so they do not hold the symbol off its short branch
        from .place import part_item
        from .scene import item_rects
        from .claims import CELL as _CELL
        it = part_item(layout, pin[0])
        marks = {owner.base_ref or pin[0], owner.text, getattr(owner, "line2", "") or ""} - {""}
        body_boxes = item_rects(it, pad=_CELL, texts=False) + [
            (b[0] - 0.2, b[1] - 0.2, b[2] + 0.2, b[3] + 0.2) for b in (t.bbox() for t in it.texts if t.s not in marks)]
    pid = layout.new_port_id()
    ignore = {pin[0]} | {f"{r}.{n}" for r, n in net.pins if r == pin[0]}
    # a rail turned down on a chip's bottom pin stands on its column though the
    # next bottom pin a grid over, tied to ground, holds the lane beside it: that
    # pin's ground steps aside on its own branch (`_port_candidates`), clear of the
    # supply. Held off the column, the rail doglegged round under the chip and
    # stood turned up (lt1711-hysteresis-inverting-output's -5V beside GND)
    tip0, d0 = layout.pin_tip(*pin), layout.pin_dir(*pin)
    beside = frozenset()
    if kind == "vcc" and d0[1] < -0.5 and owner.kind == "ic" and os.environ.get("SCH_RAIL_DOWN_BESIDE", "1") != "0":
        beside = frozenset(
            f"{pin[0]}.{q.number}" for q in owner.comp.symbol.pins
            if layout.pin_dir(pin[0], q.number)[1] < -0.5
            and abs(abs(layout.pin_tip(pin[0], q.number)[0] - tip0[0]) - G) < 1e-6
            and layout.circuit.net_of(pin[0], q.number) is not None
            and (_kind(layout.circuit.net_of(pin[0], q.number)) == "gnd"
                 # ... or a flag, which steps aside the same way (place.rail_down_beside)
                 or not layout.circuit.net_of(pin[0], q.number).power))
    for (x, y), body in (spots if spots is not None else _port_candidates(layout, pin, kind, net.name)):
        if skip and (round(x, 3), round(y, 3)) in skip:
            continue
        rect = port_rect_at(net.name, kind, (x, y), body)
        ok = beside if abs(x - tip0[0]) < 1e-6 and body == (0.0, -1.0) else frozenset()
        if ok and abs(y - tip0[1]) < 2 * G - 1e-6:
            continue        # a grid down leaves the ground pin beside it its row to step aside on
        if not cl.free(rect, ignore=ignore | ok | {f"{pin[0]}.ends"}, net=net.name, lanes_ok=ok):
            continue
        if any(rect[0] < b[2] and b[0] < rect[2] and rect[1] < b[3] and b[1] < rect[3] for b in body_boxes):
            continue        # never on the owner's own symbol
        angle = math.atan2(body[1], body[0]) - math.atan2(default[1], default[0])
        po = Port(pid, net.name, kind, round(x, 4), round(y, 4), round(angle, 6))
        cl.claim(rect, pid)
        cl.open_tip((x, y), (-body[0], -body[1]), pid, net.name)
        layout.ports.append(po)
        layout.port_for[pin] = pid
        return pid
    return None


def route(layout: Layout) -> None:
    circuit = layout.circuit
    # the pins a stack draws behind its one drawn pin (sch/pinstack.py)
    behind = {(ref, n) for ref, p in circuit.parts.items() for g in p.comp.symbol.stacks() for n in g[1:]}
    # pinned flags draw their stubs first, before any power wire can
    # cross the row between a pin and its flag
    pinned_ids = {po.id for po in layout.ports if getattr(po, "pinned", False)}
    # a pin already ending a wire (kept from last time) is drawn; nothing here touches it
    ended = {(e[1], e[2]) for w in layout.wires for e in (w.end1, w.end2) if e[0] == "pin"}
    for net in circuit.nets:
        if net.power:
            continue
        for pin in net.pins:
            if layout.port_for.get(pin) in pinned_ids and pin not in ended:
                _net_port(layout, net, pin)
    for net in circuit.nets:
        if net.power:
            # `sch edit "join U1.3 C2.1"` on a rail: C2.1 tees onto U1.3's own run (a bypass
            # cap off a bottom rail pin's column), once U1.3 has its symbol
            joined = [(a, b) for a, b in getattr(layout, "joins", ()) if tuple(a) in net.pins and tuple(b) in net.pins
                      and tuple(b) not in ended and os.environ.get("SCH_RAIL_JOIN", "1") != "0"]
            later = {tuple(b) for _a, b in joined}
            by_part: dict[str, list] = {}
            for ref, num in net.pins:
                # a stack is one drawn pin (sch/pinstack.py): its other
                # numbers sit on that tip and need no symbol of their own,
                # and three ground symbols once stood on the one pin
                if (ref, num) not in ended and (ref, num) not in behind and (ref, num) not in later:
                    by_part.setdefault(ref, []).append((ref, num))
            # ICs and connectors first: their ports and stubs are the bus
            # a passive on a VCC net joins; ground is always its own symbol.
            # Among passives, one with a pinned port first: its wire is the
            # rail the others join (D1 onto D2's, keys-mini)
            pinned_ids = {po.id for po in layout.ports if getattr(po, "pinned", False)}
            order = sorted(by_part, key=lambda r: (circuit.parts[r].kind == "passive",
                                                   not any(layout.port_for.get(p) in pinned_ids for p in by_part[r])))
            for ref in order:
                pins = by_part[ref]
                passive = circuit.parts[ref].kind == "passive"
                if _kind(net) == "gnd":
                    # ground: a symbol per pin; a sibling joins another's
                    # wire only when no symbol fits
                    for p in pins:
                        _symbol_or_join(layout, net, p)
                    continue
                # a rail: one symbol, the bus the part's other pins join;
                # a passive's rail pin joins the feed wire when it is near
                if passive:
                    _bus_or_port(layout, net, pins[0])
                else:
                    # the pin place_ports gave the part's one symbol carries it: another
                    # first claimed a second beside it and left that one wired to nothing
                    # (buf634a's V- on pins 1 and 4). SCH_RAIL_JOIN_TEE=0 keeps net order
                    held = [p for p in pins if p in layout.port_for]
                    if held and pins[0] not in layout.port_for and os.environ.get("SCH_RAIL_JOIN_TEE", "1") != "0":
                        pins = [held[0]] + [p for p in pins if p != held[0]]
                    _power_port(layout, net, pins[0])
                for p in pins[1:]:
                    _join_or_port(layout, net, p, pins[0])
            for a, b in joined:
                pid = layout.port_for.get(tuple(b))          # place_ports gave it a symbol of its own
                if pid is not None:
                    _drop_port(layout, pid, tuple(b))
                _join_or_port(layout, net, tuple(b), tuple(a), only=True)
    for net in sorted((n for n in circuit.nets if not n.power), key=lambda n: _span(layout, n)):
        _signal(layout, net)
    from .tidyjoins import tidy
    tidy(layout)                     # one tee per join, none on a tip, no flag on its own run
    audit(layout)


def audit(layout: Layout) -> None:
    """The typed outcome: every pin of every net must end a wire or own a
    port. What does not is bare, whatever the warnings say. A net with one
    pin has no wire to end, so it must own a flag; those were
    exempt here, and a DRV8870's IN2 whose flag found no room shipped as
    "0 bare" with nothing on it (client dc-motor-driver)."""
    wired = {(e[1], e[2]) for w in layout.wires for e in (w.end1, w.end2) if e[0] == "pin"}
    have = wired | set(layout.port_for)
    # a stacked pin is on its stack's tip, so what the drawn pin ends, it ends
    one = pinstack.folder(layout.circuit)
    layout.bare = [p for n in layout.circuit.nets for p in n.pins if p not in have and one(p) not in have]


def _span(layout: Layout, net: Net) -> float:
    tips = [layout.pin_tip(*p) for p in net.pins]
    return (max(t[0] for t in tips) - min(t[0] for t in tips)) + (max(t[1] for t in tips) - min(t[1] for t in tips))


# --- ports --------------------------------------------------------------

def rail_down_at_chip(layout: Layout, net: str) -> bool:
    """A supply a chip's bottom pin stands on, its symbol turned down there
    (an op amp's V- on -VS): a part hanging down to it from another bottom
    pin takes its own symbol turned down as well."""
    n = next((x for x in layout.circuit.nets if x.name == net), None)
    if n is None or not n.power:
        return False
    for r, q in n.pins:
        p = layout.circuit.parts.get(r)
        if p is None or p.kind != "ic" or r not in layout.placements or len(p.comp.symbol.pins) <= 3:
            continue
        try:
            if layout.pin_dir(r, q)[1] < -0.5:
                return True
        except Exception:
            continue
    return False


def _port_candidates(layout: Layout, pin: PinRef, kind: str, net: str = "__probe__"):
    """Port positions to try, nearest first, each with its body direction.
    Along the pin first; the walk stops at the first cell something owns,
    since a port past an obstacle cannot be reached in a straight run.
    A net flag on an IC pin may also stand turned, two to four grids out
    and up or down, when the row itself is blocked."""
    cl: Claims = layout.claims
    tip, d = layout.pin_tip(*pin), layout.pin_dir(*pin)
    part = layout.circuit.parts[pin[0]]
    out = []
    ignore = {pin[0]} | {f"{pin[0]}.{q.number}" for q in part.comp.symbol.pins}
    def blocked(k):
        c = cell_of(tip[0] + d[0] * k * G, tip[1] + d[1] * k * G)
        o = cl.owner.get(c)
        return o is not None and o not in ignore
    up = 1.0 if kind == "vcc" else -1.0
    if kind == "vcc" and negative_rail(next((n for n in layout.circuit.nets if n.name == net), None)):
        up = -1.0               # a negative rail's symbol points down wherever it stands (place.negative_rail)
    if kind in ("net", "label"):
        for k in (1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14):
            if any(blocked(j) for j in range(1, k + 1)):
                break
            out.append(((tip[0] + d[0] * k * G, tip[1] + d[1] * k * G), d))
        if part.kind != "passive" and d[1] == 0:
            # turned: the box lies flat above or below the row (it never
            # rotates), so it wants a row of its own: two to four grids
            # aside, and on a side with a bus out from the column past the
            # first, which is the bus's. A literal two out was one
            # past the bus while it stood at one; with the bus at two the
            # buck's SW flag stood in the ground bus's column, its stem
            # jogged in and crossed the EP wire. On a side the placer drew
            # with no bus the first column is whoever's the count gives it
            # to, a flag's too; a side
            # it never read keeps the bus's step
            bus_k = getattr(layout, "bus_edge", {}).get((pin[0], int(round(d[0]))))
            k0 = int(math.ceil((GND_OUT if bus_k == 0 else FLAG_FIRST) - 1e-6))
            for h in (2, 3, 4):
                for k in range(k0, k0 + 5):
                    for side in (1.0, -1.0):
                        out.append(((tip[0] + d[0] * k * G, tip[1] + side * h * G), (0.0, side)))
        return out
    # power: the symbol stands its way up — VCC bar up, ground down —
    # whichever way the pin exits, except a rail on a chip's bottom pin
    # (an op amp's V- on -15V): that symbol stands turned down on the
    # pin's column, a supply still, as the datasheet draws it. Up, it
    # doglegged beside the pin (jfe150-noise-test's U2.2) or found no room.
    # A chip's power unit (LM339's unit E: two pins, V+ and V-) is a chip's
    # bottom pin too; read by pin count alone it was a two-pin part, and with
    # its caps drawn apart V- dropped, turned and climbed into an upright
    # symbol (lm339-zero-cross-split)
    if (kind == "vcc" and d[1] == -1.0 and part.kind == "ic"
            and (len(part.comp.symbol.pins) > 3
                 or (getattr(part, "unit", None) and os.environ.get("SCH_RAIL_DOWN_UNIT", "1") != "0"))
            and os.environ.get("SCH_RAIL_DOWN", "1") != "0"):
        for k in (1, 2, 3, 4, 5, 6):
            if any(blocked(j) for j in range(1, k + 1)):
                break
            out.append(((tip[0], tip[1] - k * G), (0.0, -1.0)))
    elif (kind == "vcc" and d[1] == -1.0 and part.kind == "passive"
          and os.environ.get("SCH_RAIL_DOWN_HANG", "1") != "0" and rail_down_at_chip(layout, net)):
        # ... and a part hanging down to that same rail (an AD8021's CCOMP from bottom pin 5
        # to -VS, the rail its pin 4 draws turned down): its symbol stands turned down under it
        # too. Up, it wound round the cap's foot with four bends to an upright -VS
        for k in (1, 2, 3, 4):
            if any(blocked(j) for j in range(1, k + 1)):
                break
            out.append(((tip[0], tip[1] - k * G), (0.0, -1.0)))
    if d[1] == up:
        from .place import rail_down_beside
        away = rail_down_beside(layout, pin) if kind == "gnd" else None
        if away is not None:
            # a ground (or a reference turned down: an INA128's VREF) on a bottom pin a grid
            # beside a rail turned down steps aside two grids on its own branch, away from
            # the rail, first. Straight down it stood past the rail's name, a long drop
            for h in (2, 3, 4):
                out.append(((tip[0] + away * 2 * G, tip[1] + up * h * G), (0.0, up)))
        for k in (1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14):
            if any(blocked(j) for j in range(1, k + 1)):
                break
            out.append(((tip[0], tip[1] + up * k * G), (0.0, up)))
        # the straight run taken (a ground symbol of the chip above, now
        # that every chip pin stands one): up what is free, then aside,
        # the symbol standing on the next column over (one L)
        for k in (1, 2, 3):
            if any(blocked(j) for j in range(1, k + 1)):
                break
            for side in (1.0, -1.0):
                for h in (1, 2, 3):
                    out.append(((tip[0] + side * (k + 1) * G, tip[1] + up * (k + h) * G), (0.0, up)))
    elif d[1] == 0:
        if part.kind != "passive":
            # a part lying in series on the pin's row with its far pin on
            # this net (softpower's R6 into Q2's source, SYS): the symbol
            # stands straight up from the join a grid out, one vertical.
            # Three out it stood past the join and the wire jogged to it
            #
            n_obj = next((n for n in layout.circuit.nets if n.name == net), None)
            for r, num in (n_obj.pins if n_obj is not None else ()):
                if r == pin[0] or r not in layout.placements or layout.circuit.parts[r].kind != "passive":
                    continue
                t2 = layout.pin_tip(r, num)
                jx = tip[0] + d[0] * G
                if abs(t2[1] - tip[1]) < 1e-6 and G - 1e-6 <= (t2[0] - jx) * d[0] <= 3 * G + 1e-6:
                    for h in (2, 3, 4):
                        out.append(((jx, tip[1] + up * h * G), (0.0, up)))
                    break
            # a chip's power pin: three out and two its way (the
            # model, the 556 block), so the column under the pin stays
            # the bus column a decoupling cap climbs. Sibling pins of
            # the same net stacked on one side stand in one row of
            # symbols, columns two apart by rank, so the drops nest and
            # never cross (Q2's three source pins, U1's four grounds)
            r = _rank_among_siblings(layout, pin, net, up)
            h0 = _drop_depth(layout, pin, net, up)
            for k in (3 + 2 * r, 2 + 2 * r):
                for h in (h0, h0 + 1):
                    out.append(((tip[0] + d[0] * k * G, tip[1] + up * h * G), (0.0, up)))
        if kind == "gnd" and part.kind != "passive":
            # then an IC's GND pin with nothing under it drops straight to its symbol
            for h in (4, 5, 6, 3):
                cells = [cell_of(tip[0], tip[1] + up * j * CELL) for j in range(1, 2 * h)]
                if all(cl._enterable(c, net, (0, int(up)), set()) for c in cells):
                    out.append(((tip[0], tip[1] + up * h * G), (0.0, up)))
        # out k, then toward the symbol's side, nearer before farther
        for k in (3, 2, 4, 5, 6, 8):
            for h in (2, 3, 4):
                out.append(((tip[0] + d[0] * k * G, tip[1] + up * h * G), (0.0, up)))
        # the other way: out, then away from it, the symbol still standing
        # its way (a ground beside a connector's top pin, where every row
        # below is spoken for: keys' USB-C); then far out
        for k in (3, 4, 5, 6):
            for h in (2, 3, 4):
                out.append(((tip[0] + d[0] * k * G, tip[1] - up * h * G), (0.0, up)))
        for k in (10, 12, 14, 16):
            for h in (2, 3, 4):
                out.append(((tip[0] + d[0] * k * G, tip[1] + up * h * G), (0.0, up)))
    else:
        # the pin points away from its rail: out along it, then aside and
        # back toward the rail (the placer should have stood it the other
        # way; this keeps the symbol honest when it did not)
        if kind == "gnd" and d[1] == 1.0 and _triangle(part) and os.environ.get("SCH_TOP_GROUND_SHORT", "1") != "0":
            # a triangle's top pin tied to ground (a comparator's LATCH): two grids up and
            # two over, away from the chip's middle, its own symbol down at the turn:
            # one bend. Three up and three over, the run climbed past the symbol and
            # dropped into it, a loop over the chip (lt1711-hysteresis-inverting-output)
            mid = layout.placements[pin[0]].x if pin[0] in layout.placements else tip[0]
            away = 1.0 if tip[0] >= mid - 1e-6 else -1.0
            for side in (away, -away):
                out.append(((tip[0] + side * 2 * G, tip[1] + 2 * G), (0.0, up)))
        for k in (2, 3, 4):
            for side in (1.0, -1.0):
                for h in (0, 1, 2):
                    out.append(((tip[0] + side * 3 * G, tip[1] + d[1] * k * G + up * h * G), (0.0, up)))
    return _onto_grid(out, tip)


def _onto_grid(out: list, tip) -> list:
    """A symbol standing off its pin's own line is reached by a corner, and the corner's
    row is on the grid: a symbol half a grid off it, kept level with a pin that stands
    half a grid off (an exposed pad, a connector's odd pitch), had half a grid of lead
    (hbridge-drv8876's U1.17 ground; `symbol-lead`). Such a spot steps the half grid on
    the way the symbol points, away from the run. On the pin's line it keeps the pin's
    half cell, which `whole-segments` allows. SCH_SYMBOL_ONTO_GRID=0 keeps the half."""
    if os.environ.get("SCH_SYMBOL_ONTO_GRID", "1") == "0":
        return out
    res = []
    for (x, y), body in out:
        if abs(body[0]) < 1e-6 and abs(x - tip[0]) > 1e-6 and abs(y / G - round(y / G)) > 0.02:
            y = (math.ceil(y / G - 1e-6) if body[1] > 0 else math.floor(y / G + 1e-6)) * G
            y = round(y, 4)
        res.append(((x, y), body))
    return res



def _triangle(part) -> bool:
    """An amplifier or a comparator drawn as a triangle (amp_shape, or two
    outputs on its tip side)."""
    from .networks import two_outputs
    from .templates import amp_shape
    return amp_shape(part) is not None or two_outputs(part) is not None


def _rank_among_siblings(layout: Layout, pin: PinRef, net: str, up: float) -> int:
    """How many pins of this part on the same net exit the same side and
    lie between this pin and the symbol's side (below it for ground,
    above for a rail): 0 for the nearest, so its symbol stands first."""
    ref = pin[0]
    tip, d = layout.pin_tip(*pin), layout.pin_dir(*pin)
    n = 0
    for r, num in layout.circuit.net_of(*pin).pins:
        if r != ref or (r, num) == tuple(pin):
            continue
        t, dd = layout.pin_tip(r, num), layout.pin_dir(r, num)
        if dd == d and (t[1] - tip[1]) * up > 1e-6:
            n += 1
    return n


def _drop_depth(layout: Layout, pin: PinRef, net: str, up: float) -> int:
    """Grids from this pin to the row its symbol stands in: two past the
    last sibling pin of the same net on the same side. Siblings on
    consecutive rows nest at 2, 3, 4 as they always did; a gap between
    them (H1's grounds on 5, 7 and 11, with 9 unconnected) no longer
    stands one symbol in the row of the pin below it."""
    tip, d = layout.pin_tip(*pin), layout.pin_dir(*pin)
    last = tip[1]
    for r, num in layout.circuit.net_of(*pin).pins:
        if r != pin[0]:
            continue
        t, dd = layout.pin_tip(r, num), layout.pin_dir(r, num)
        if dd == d and (t[1] - last) * up > 1e-6:
            last = t[1]
    return round((last - tip[1]) / (up * G)) + 2


def _snap_ends(pts, start, end):
    """Wire ends must sit exactly on the pin tips. A tip that is off the
    cell grid gets a short orthogonal jog rather than a slanted segment."""
    def fix(pts, want, at_start):
        idx = 0 if at_start else -1
        nxt = 1 if at_start else -2
        cx, cy = pts[idx]
        wx, wy = round(want[0], 4), round(want[1], 4)
        if abs(cx - wx) < 1e-6 and abs(cy - wy) < 1e-6:
            return pts
        if len(pts) >= 2:
            nx, ny = pts[nxt]
            horizontal = abs(ny - cy) < 1e-6
            jog = (wx, cy) if horizontal else (cx, wy)
            # keep the existing segment orthogonal, then step to the tip
            if abs(jog[0] - (wx, wy)[0]) < 1e-6 and abs(jog[1] - (wx, wy)[1]) < 1e-6:
                pts[idx] = (wx, wy)
            elif at_start:
                pts[0:1] = [(wx, wy), jog]
            else:
                pts[-1:] = [jog, (wx, wy)]
        else:
            pts[idx] = (wx, wy)
        return pts
    pts = list(pts)
    pts = fix(pts, start, True)
    pts = fix(pts, end, False)
    # a jog that lands on an existing vertex leaves a zero-length segment,
    # and a wire with a repeated point is drawn somewhere else (THR_A)
    out = [pts[0]]
    for q in pts[1:]:
        if abs(q[0] - out[-1][0]) > 1e-6 or abs(q[1] - out[-1][1]) > 1e-6:
            out.append(q)
    return out


def _through_arrival(layout: Layout, net: str, q: PinRef):
    """The way a run must arrive on wired pin q's tip to pass straight through
    it (a cell direction), or None when no run can: the tip carries other than
    one wire of the net, or that wire leaves along the pin, so a run arriving
    from the pin's other side would come out of the body (lead-straight: a tee
    on a tip is a corner on it; a run split on the tip into two legs leaving
    opposite ways is the through it allows)."""
    t = layout.pin_tip(*q)
    legs = []
    for w in layout.wires:
        for end, pts in ((w.end1, w.points), (w.end2, w.points[::-1])):
            if end[0] == "pin" and (end[1], end[2]) == tuple(q):
                if w.net != net:
                    return None
                b = next((pt for pt in pts[1:] if abs(pt[0] - t[0]) + abs(pt[1] - t[1]) > 1e-6), None)
                if b is None:
                    return None
                legs.append((b[0] - t[0], b[1] - t[1]))
    if len(legs) != 1:
        return None
    ex, ey = legs[0]
    if abs(ex) > 1e-6 and abs(ey) > 1e-6:
        return None
    e = (int(math.copysign(1, ex)) if abs(ex) > 1e-6 else 0, int(math.copysign(1, ey)) if abs(ey) > 1e-6 else 0)
    d = layout.pin_dir(*q)
    if abs(e[0] * d[0] + e[1] * d[1]) > 1e-6:
        return None                        # the wire leaves along the pin: the far side is the body
    return e


def _start_dirs(layout: Layout, pin: PinRef, toward=None, loose: bool = False):
    """Where a wire may leave this tip: along the pin for ICs and
    connectors (or straight toward a port that sits in line above or
    below the tip); anywhere but back into the body for passives and ports."""
    d = layout.pin_dir(*pin)
    dc = (int(round(d[0])), int(round(d[1])))
    if lead_out() and not loose and layout.circuit.parts[pin[0]].kind not in ("ic", "connector"):
        return [dc]                       # a passive's too: a corner on its tip is no lead (Every block)
    if layout.circuit.parts[pin[0]].kind in ("ic", "connector"):
        if toward is not None:
            tip = layout.pin_tip(*pin)
            if abs(toward[0] - tip[0]) < 1e-3 and abs(toward[1] - tip[1]) > 1e-3:
                return [dc, (0, 1 if toward[1] > tip[1] else -1)]
        return [dc]
    return [x for x in ((1, 0), (-1, 0), (0, 1), (0, -1)) if x != (-dc[0], -dc[1])]


def _lead(layout: Layout, pin: PinRef) -> int:
    """Cells a wire runs straight off this tip before it may turn: a grid (two cells), or the half
    cell onto the grid a pin standing off it asks for (whole-segments)."""
    if not lead_out() or layout.circuit.parts[pin[0]].kind in ("ic", "connector"):
        return 1                          # a chip's pin already leaves along itself (_start_dirs)
    t, d = layout.pin_tip(*pin), layout.pin_dir(*pin)
    c = t[0] if abs(d[0]) > 0.5 else t[1]
    return 2 if abs(c / G - round(c / G)) < 0.02 else 1


def lead_walled(layout: Layout, pin: PinRef, po) -> bool:
    """The grid of wire a port's own lead needs, straight behind its anchor, is held by
    another part (its body, a pin, its text): no wire can come in straight for a grid,
    and it steps in half a grid off whatever holds it (`symbol-lead`)."""
    cl: Claims = layout.claims
    body = _port_body(po)
    mine = (pin[0], f"{pin[0]}.")
    for k in (1, 2):
        c = cell_of(po.x - body[0] * k * CELL, po.y - body[1] * k * CELL)
        o = cl.owner.get(c)
        if o is None or o == pin[0] or o.startswith(mine[1]) or o.startswith("PORT"):
            continue
        return True
    return False


def _arrive_lead() -> int:
    """Cells a wire runs straight into a symbol or a flag before its last corner: a grid
    (two cells), so the symbol stands a grid of its own wire off the run it ends, never
    half a grid (`symbol-lead`). SCH_ARRIVE_LEAD=0 lets the last corner stand a cell off."""
    return 1 if os.environ.get("SCH_ARRIVE_LEAD", "1") == "0" else 2


def _power_port(layout: Layout, net: Net, pin: PinRef) -> bool:
    """A power pin's symbol, wired. False when no spot or no path: the
    pin is left bare and the warning says so."""
    cl: Claims = layout.claims
    pid = layout.port_for.get(pin)
    if pid is None:
        pid = claim_port(layout, net, _kind(net), pin)
    tip = layout.pin_tip(*pin)
    def wire_to(pid):
        po = next(p for p in layout.ports if p.id == pid)
        default = BODY_DIR[po.kind]
        body = (math.cos(po.angle) * default[0] - math.sin(po.angle) * default[1],
                math.sin(po.angle) * default[0] + math.cos(po.angle) * default[1])
        arrive = (int(round(body[0])), int(round(body[1])))
        path = cl.route(net.name, cell_of(*tip), None, {cell_of(po.x, po.y): arrive}, allow=set(),
                        start_dirs=_start_dirs(layout, pin, toward=(po.x, po.y)), lead=_lead(layout, pin),
                        loose_dirs=_start_dirs(layout, pin, toward=(po.x, po.y), loose=True), arrive_lead=_arrive_lead())
        if path is None:
            _drop_port(layout, pid, pin)
            return False
        pts = _snap_ends(path_to_points(path), tip, (po.x, po.y))
        _add_wire(layout, net.name, pts, ("pin", *pin), ("port", pid))
        return True
    def spot_of(pid):
        po = next(p for p in layout.ports if p.id == pid)
        return (round(po.x, 3), round(po.y, 3)), getattr(po, "pinned", False)
    tried: set = set()
    if pid is not None:
        spot, pinned = spot_of(pid)
        if wire_to(pid):
            return True
        if pinned:          # a person's spot stands or is refused; it is never searched for
            layout.warnings.append(f"{pin[0]}.{pin[1]}: could not reach its pinned {net.name} port; pin left bare")
            return False
        tried.add(spot)
    # a spot free of claims may still be out of the wire's reach (a
    # connector's top ground pin, every row below spoken for): the next
    # spots, nearest first, until one both fits and routes
    for _ in range(12):
        pid = claim_port(layout, net, _kind(net), pin, skip=tried)
        if pid is None:
            break
        spot, _ = spot_of(pid)
        if wire_to(pid):
            return True
        tried.add(spot)
    layout.warnings.append(f"{pin[0]}.{pin[1]}: could not reach a {net.name} port; pin left bare")
    return False


def _symbol_or_join(layout: Layout, net: Net, pin: PinRef) -> None:
    """A ground pin: its own symbol first, every spot the candidates
    offer; only when none fits, a short join to a sibling's ground wire.
    The join is counted (layout.sibling_joins) so the score shows it: it
    is allowed, and it should be rare. The count is its own name because
    `layout.joins` is the edit verb's list of pin pairs (edit.py `join`),
    which _wire_group reads to build its trunk: counting into that name
    left the next net to be wired as a group iterating an int (a USB-C
    receptacle with four ground pins)."""
    nw = len(layout.warnings)
    if _power_port(layout, net, pin):
        return
    del layout.warnings[nw:]                            # the symbol's failure is not the finding yet
    cl: Claims = layout.claims
    tip = layout.pin_tip(*pin)
    goals = {c: None for c in cl.net_cells(net.name) if c not in cl.tip_net}
    if goals:
        path = cl.route(net.name, cell_of(*tip), None, goals, allow=set(), start_dirs=_start_dirs(layout, pin), lead=_lead(layout, pin), loose_dirs=_start_dirs(layout, pin, loose=True))
        if path is not None and len(path) <= SIBLING_JOIN:
            end_cell = path[-1]
            jpt = center(end_cell)
            widx = _wire_at(layout, net.name, jpt, cl.wire_of[end_cell][net.name])
            pidx = _insert_vertex(layout, widx, jpt)
            if pidx is not None:
                jpt = layout.wires[widx].points[pidx - 1]
                pts = _snap_ends(path_to_points(path), tip, jpt)
                _add_wire(layout, net.name, pts, ("pin", *pin), ("wire", widx, pidx))
                layout.sibling_joins = getattr(layout, "sibling_joins", 0) + 1
                layout.warnings.append(f"{pin[0]}.{pin[1]}: no room for its {net.name} symbol; joined a sibling's ground wire")
                return
    layout.warnings.append(f"{pin[0]}.{pin[1]}: no room for its {net.name} symbol and no sibling wire to join; pin left bare")


def _join_or_port(layout: Layout, net: Net, pin: PinRef, sibling: PinRef, only: bool = False) -> None:
    """A second pin of the same part on a power net: wire it to the
    sibling's port wire (a junction) when a short path exists, else its
    own port. `only`: the edit's join, onto the sibling's own wires alone
    and however far."""
    cl: Claims = layout.claims
    tip = layout.pin_tip(*pin)
    goals = {c: None for c in cl.net_cells(net.name) if c not in cl.tip_net}
    if only:
        mine = _wires_from(layout, sibling)
        goals = {c: None for c in goals if cl.wire_of.get(c, {}).get(net.name) in mine}
    if goals and not only and os.environ.get("SCH_RAIL_JOIN_TEE", "1") != "0":
        # the join a grid clear of every tip (a grid of wire between a pin and any
        # join, `junction-clear`): the sibling's stub one grid long has no such cell,
        # so its symbol steps a grid further out first and the tee is a grid out
        clear = _clear_of_tips(layout, net, goals)
        if not clear and _lengthen_stub(layout, net, sibling):
            goals = {c: None for c in cl.net_cells(net.name) if c not in cl.tip_net}
            clear = _clear_of_tips(layout, net, goals)
        if clear:
            goals = clear
    if goals:
        path = cl.route(net.name, cell_of(*tip), None, goals, allow=set(),
                        start_dirs=_start_dirs(layout, pin), lead=_lead(layout, pin), loose_dirs=_start_dirs(layout, pin, loose=True))
        if path is not None and (only or len(path) <= SIBLING_JOIN):
            end_cell = path[-1]
            jpt = center(end_cell)
            widx = _wire_at(layout, net.name, jpt, cl.wire_of[end_cell][net.name])
            pidx = _insert_vertex(layout, widx, jpt)
            if pidx is not None:
                jpt = layout.wires[widx].points[pidx - 1]     # the vertex as inserted (may be projected)
                pts = _snap_ends(path_to_points(path), tip, jpt)
                _add_wire(layout, net.name, pts, ("pin", *pin), ("wire", widx, pidx))
                return
            layout.warnings.append(f"{pin[0]}.{pin[1]}: join point {jpt} is off wire {widx}; ported instead")
    _power_port(layout, net, pin)


def _clear_of_tips(layout: Layout, net: Net, goals: dict) -> dict:
    """The goal cells a grid or more from every tip of the net, those on the
    grid when there are any (a tee on a half-grid row ends a half-grid stub)."""
    tips = [cell_of(*layout.pin_tip(*q)) for q in net.pins if q[0] in layout.placements]
    clear = {c: v for c, v in goals.items() if not any(abs(c[0] - t[0]) + abs(c[1] - t[1]) < 2 for t in tips)}
    on = {c: v for c, v in clear.items() if c[0] % 2 == 0 and c[1] % 2 == 0}
    return on or clear


def _lengthen_stub(layout: Layout, net: Net, pin: PinRef) -> bool:
    """A grid more of the straight stub from this pin to its own symbol, the
    symbol stepped out with it, when that spot is free: the tee a neighbouring
    pin on the rail makes then stands a grid out, off both tips. False, and
    nothing moved, when the stub is not straight or the spot is taken."""
    cl: Claims = layout.claims
    pid = layout.port_for.get(pin)
    po = next((p for p in layout.ports if p.id == pid), None)
    if po is None or getattr(layout, "pulled", None):
        return False                             # a pulled sheet's symbol stands where it was drawn
    wi = next((i for i, w in enumerate(layout.wires) if w.net == net.name and
               tuple(w.end1) == ("pin", *pin) and tuple(w.end2) == ("port", pid)), None)
    if wi is None or any(e[0] == "wire" and e[1] == wi for w in layout.wires for e in (w.end1, w.end2)):
        return False
    pts = layout.wires[wi].points
    a, b = pts[0], pts[-1]
    if not (all(abs(p[0] - a[0]) < 1e-6 for p in pts) or all(abs(p[1] - a[1]) < 1e-6 for p in pts)):
        return False
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    if L < 1e-6 or L > 1.5 * G:
        return False
    d = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
    nb = (round(b[0] + d[0] * G, 4), round(b[1] + d[1] * G, 4))
    body = _port_body(po)
    rect = port_rect_at(po.net, po.kind, nb, body)
    old = port_rect_at(po.net, po.kind, (po.x, po.y), body)
    cl.release(pid)
    gap = [cell_of(b[0] + d[0] * CELL * k, b[1] + d[1] * CELL * k) for k in (1, 2)]
    if not cl.free(rect, ignore={pid, f"{pin[0]}.{pin[1]}"}, net=net.name) or \
            any(c in cl.wire or cl.owner.get(c) not in (None, pid) for c in gap):
        cl.claim(old, pid)
        cl.open_tip((po.x, po.y), (-body[0], -body[1]), pid, po.net)
        return False
    cl.tip_net.pop(cell_of(po.x, po.y), None)    # the old spot is a run through now, not a symbol's tip
    po.x, po.y = nb
    for q, req in getattr(layout, "pinned", []):
        if tuple(q) == tuple(pin) and req.net == po.net:
            req.x, req.y = nb
            req.dx = req.dy = None
    cl.claim(rect, pid)
    cl.open_tip(nb, (-body[0], -body[1]), pid, po.net)
    layout.wires[wi].points = [a, nb]
    cl.add_wire(net.name, [a, nb], wi)
    return True


def _wires_from(layout: Layout, pin: PinRef) -> set:
    """The wires of the piece a pin's own wire belongs to: its wire and
    every wire teed onto one of them, or one of them tees onto."""
    ws = layout.wires
    got = {i for i, w in enumerate(ws) if any(e[0] == "pin" and (e[1], e[2]) == tuple(pin) for e in (w.end1, w.end2))}
    grew = True
    while grew:
        grew = False
        for i, w in enumerate(ws):
            if i in got:
                continue
            if any(e[0] == "wire" and e[1] in got for e in (w.end1, w.end2)) or \
                    any(e[0] == "wire" and e[1] == i for j in got for e in (ws[j].end1, ws[j].end2)):
                got.add(i)
                grew = True
    return got


def _bus_or_port(layout: Layout, net: Net, pin: PinRef) -> None:
    """A passive's VCC pin joins a nearby feed wire of the same net when a
    short, nearly straight run reaches it (the decoupling cap under the
    VCC line); otherwise its own port."""
    cl: Claims = layout.claims
    tip = layout.pin_tip(*pin)
    pid = layout.port_for.get(pin)
    if pid is not None and any(p.id == pid and getattr(p, "pinned", False) for p in layout.ports):
        _power_port(layout, net, pin)           # a person put that port there; no bus join undoes it
        return
    goals = {c: None for c in cl.net_cells(net.name) if c not in cl.tip_net}
    if goals:
        path = cl.route(net.name, cell_of(*tip), None, goals, allow=set(),
                        start_dirs=_start_dirs(layout, pin), lead=_lead(layout, pin), loose_dirs=_start_dirs(layout, pin, loose=True))
        # the run leaves out the pin's own end: the cap under the VCC line.
        # A hang-to-rail's pin that has to go sideways to find the feed keeps
        # its symbol; with the grid-lane cost, bench's R2 joined U2's +5V
        # wire sideways and one bend
        d = layout.pin_dir(*pin)
        out_the_end = path is not None and len(path) > 1 and \
            (path[1][0] - path[0][0], path[1][1] - path[0][1]) == (round(d[0]), round(d[1]))
        if out_the_end and len(path) <= BUS_JOIN and _bends(path) <= 1 and \
                _join_keeps_symbol(layout, net, pin, path):
            if pid is not None:
                _drop_port(layout, pid, pin)
            end_cell = path[-1]
            jpt = center(end_cell)
            widx = _wire_at(layout, net.name, jpt, cl.wire_of[end_cell][net.name])
            pidx = _insert_vertex(layout, widx, jpt)
            if pidx is not None:
                jpt = layout.wires[widx].points[pidx - 1]     # the vertex as inserted (may be projected)
                pts = _snap_ends(path_to_points(path), tip, jpt)
                _add_wire(layout, net.name, pts, ("pin", *pin), ("wire", widx, pidx))
                return
            layout.warnings.append(f"{pin[0]}.{pin[1]}: join point {jpt} is off wire {widx}; ported instead")
    _power_port(layout, net, pin)


def _join_keeps_symbol(layout: Layout, net: Net, pin: PinRef, path) -> bool:
    """Whether a passive's rail pin may tee onto the wire `path` reaches rather than
    stand on its own symbol (pin-blocks.md: every hang to a rail ends in its own
    symbol). Only the joins `own-symbol` reads as the pin's: a rail the block makes
    (its one symbol over the row's last cap, or a made rail's node), a straight run
    up the pin's own column onto a column wire that ends on a symbol on that x (a
    bypass column), or a declared cap teeing onto the run of the pin its `bypass`
    line names. Anything else -- a pull-up's head onto a neighbour's rail stub, a
    cap's rail end onto a chip pin's run it is not declared on -- keeps its own
    symbol: lm2596-uvlo-buck's R2, Q1's collector pull-up, ran onto R1's VIN stub
    (every LM259x UVLO network). SCH_HANG_OWN_SYMBOL=0 joins as before."""
    if os.environ.get("SCH_HANG_OWN_SYMBOL", "1") == "0":
        return True
    from . import templates as T
    circuit = layout.circuit
    try:
        if net.name in T.out_rails(circuit) or net.name in T.made_rails(circuit):
            return True
    except Exception:
        return True
    cl: Claims = layout.claims
    end_cell = path[-1]
    hint = cl.wire_of.get(end_cell, {}).get(net.name)
    if hint is None:
        return True
    widx = _wire_at(layout, net.name, center(end_cell), hint)
    if widx is None or not 0 <= widx < len(layout.wires):
        return True
    j = layout.wires[widx]
    tip = layout.pin_tip(*pin)
    near = lambda a, b: abs(a - b) < 1e-6
    ports = {po.id: po for po in layout.ports}
    port_end = next((e for e in (j.end1, j.end2) if e[0] == "port"), None)
    sym = ports.get(port_end[1]) if port_end is not None else None
    run = path_to_points(path)
    if sym is not None and near(sym.x, tip[0]) and all(near(x, tip[0]) for x, _y in run) \
            and all(near(x, tip[0]) for x, _y in j.points):
        return True                                   # the bypass column
    said = T.bypass_rules(circuit).get(pin[0])
    if isinstance(said, list):
        drawn = lambda r, n: pinstack.drawn(circuit.parts[r], n) if r in circuit.parts else n
        on = {(r, drawn(r, n)) for r, n in said}
        ends = [e for e in (j.end1, j.end2) if e[0] == "pin"]
        if sym is not None:
            owner = next((tuple(q) for q, p_id in layout.port_for.items() if p_id == sym.id), None)
            if owner is not None:
                ends.append(("pin", *owner))
        if any((e[1], drawn(e[1], e[2])) in on for e in ends):
            return True                               # the declared cap on its pin's run
    return False


def _wire_to_own_port(layout: Layout, net: Net, pin: PinRef, po) -> int | None:
    """A wire from the pin to the port pinned for it; None when none fits.
    It leaves the run the pin already carries where that run turns off the line
    to the port, not the tip: a second wire from the tip doubles the first grids
    of the run and puts a junction on the pin itself (a grid of wire
    between a pin and any join; `clear`, `junction-clear`). The shunt reference's
    VREF box ran back over the wire to its own cap for it."""
    tip = layout.pin_tip(*pin)
    start, end1 = tip, ("pin", *pin)
    tee = _run_tee(layout, net, pin, po)
    if tee is not None:
        start, end1 = tee
    body = (math.cos(po.angle), math.sin(po.angle))
    arrive = (int(round(body[0])), int(round(body[1])))
    if tee is None:
        dirs = _start_dirs(layout, pin)
    else:                                        # off the run, the way the port lies
        dx, dy = po.x - start[0], po.y - start[1]
        dirs = [(1 if dx > 0 else -1, 0)] if abs(dx) > abs(dy) else [(0, 1 if dy > 0 else -1)]
    path = layout.claims.route(net.name, cell_of(*start), None, {cell_of(po.x, po.y): arrive}, allow=set(),
                               start_dirs=dirs, lead=_lead(layout, pin) if tee is None else 1,
                               loose_dirs=_start_dirs(layout, pin, loose=True) if tee is None else None, arrive_lead=_arrive_lead())
    if path is None:
        return None
    if tee is None:
        joined = _join_own_run(layout, net, path, po)
        if joined is not None:
            return joined
    pts = _snap_ends(path_to_points(path), start, (po.x, po.y))
    return _add_wire(layout, net.name, pts, end1, ("port", po.id))


def _join_own_run(layout: Layout, net: Net, path, po) -> int | None:
    """The flag's wire from the last cell of the path, walking back from the
    port, where it meets a wire of its own net: there it is joined already, and
    the run from the tip beside that wire closes a loop (lmv331's VO, a second
    riser off pin 4 beside the pull-up's, two dots on one node). None when the
    path meets no wire of its net short of the start, or the join cannot be a
    tee (a wire's own end, a pin's tip). SCH_FLAG_JOINS_RUN=0 leaves the path."""
    if os.environ.get("SCH_FLAG_JOINS_RUN", "1") == "0":
        return None
    cl = layout.claims
    for k in range(len(path) - 2, 0, -1):
        c = path[k]
        if net.name not in cl.wire.get(c, {}):
            continue
        if c in cl.tip_net:
            return None
        jpt = center(c)
        widx = _wire_at(layout, net.name, jpt, cl.wire_of[c][net.name])
        pidx = _insert_vertex(layout, widx, jpt)
        if pidx is None:
            return None
        jpt = layout.wires[widx].points[pidx - 1]
        pts = _snap_ends(path_to_points(path[k:]), jpt, (po.x, po.y))
        return _add_wire(layout, net.name, pts, ("wire", widx, pidx), ("port", po.id))
    return None


def _run_tee(layout: Layout, net: Net, pin: PinRef, po):
    """((x, y), end) where the flag's own wire leaves the run already drawn from this
    pin: the furthest vertex of that run still on the straight line from the tip to
    the port, a grid clear of the port and off every pin tip. None when the port is
    not straight out from the pin, or no drawn run shares the line."""
    tip = layout.pin_tip(*pin)
    horiz = abs(po.y - tip[1]) < 1e-6
    if not horiz and abs(po.x - tip[0]) > 1e-6:
        return None
    out = (po.x - tip[0]) if horiz else (po.y - tip[1])
    if abs(out) < 2 * G - 1e-6:
        return None                              # the port is next to the pin: nothing to share
    tips = {(round(layout.pin_tip(r, n)[0], 2), round(layout.pin_tip(r, n)[1], 2))
            for r, n in net.pins if r in layout.placements}
    best = None
    for wi, w in enumerate(layout.wires):
        if w.net != net.name:
            continue
        if tuple(w.end1) == ("pin", *pin):
            seq = list(enumerate(w.points))
        elif tuple(w.end2) == ("pin", *pin):
            seq = list(enumerate(w.points))[::-1]
        else:
            continue
        for k, p in seq[1:]:
            along = (p[0] - tip[0]) if horiz else (p[1] - tip[1])
            off = (p[1] - tip[1]) if horiz else (p[0] - tip[0])
            if abs(off) > 1e-6 or along * out <= 0 or abs(along) > abs(out) - G + 1e-6:
                break                            # off the line, the wrong way, or too near the port
            if (round(p[0], 2), round(p[1], 2)) in tips:
                break                            # another pin of the net sits there: its own tip, not a tee
            if best is None or abs(along) > abs(best[0]):
                best = (along, (p[0], p[1]), ("wire", wi, k + 1))
    return (best[1], best[2]) if best is not None else None


def _straight_out(layout: Layout, pin: PinRef, po) -> bool:
    """The port stands on the pin's own line, the way the pin points: the flag
    `place_ports` puts three grids out on a terminal, which ends the pin's row."""
    tip, d = layout.pin_tip(*pin), layout.pin_dir(*pin)
    dx, dy = round(d[0]), round(d[1])
    if dx and abs(po.y - tip[1]) < 1e-6:
        return dx * (po.x - tip[0]) > 0
    if dy and abs(po.x - tip[0]) < 1e-6:
        return dy * (po.y - tip[1]) > 0
    return False


def _port_body(po) -> tuple:
    """Which way the box's body runs from its pin end, as claim_port takes it."""
    dflt = BODY_DIR[po.kind]
    ca, sa = math.cos(po.angle), math.sin(po.angle)
    return (round(dflt[0] * ca - dflt[1] * sa, 6), round(dflt[0] * sa + dflt[1] * ca, 6))


def _wire_through(layout: Layout, po) -> bool:
    """A wire runs through the box as drawn (`wire-clear`): the spot is mid-run, and
    a flag there reads as a name on a wire going on past it (opamp-quad's U1B output)."""
    r = port_rect_at(po.net, po.kind, (po.x, po.y), _port_body(po))
    for w in layout.wires:
        for (x1, y1), (x2, y2) in zip(w.points, w.points[1:]):
            lo, hi = (min(x1, x2), max(x1, x2)), (min(y1, y2), max(y1, y2))
            if lo[0] < r[2] - 1e-6 and hi[0] > r[0] + 1e-6 and lo[1] < r[3] - 1e-6 and hi[1] > r[1] + 1e-6:
                return True
    return False


def _unpin(layout: Layout, net: Net, pin: PinRef, po, why: str) -> None:
    """A pinned port the sheet cannot draw is not kept: the record goes and
    the refusal says why, so layout.json holds only what is drawn."""
    layout.pinned = [(p, q) for p, q in getattr(layout, "pinned", []) if tuple(p) != tuple(pin)]
    layout.unpinned = getattr(layout, "unpinned", []) + [tuple(pin)]
    layout.port_refused = getattr(layout, "port_refused", []) + [
        f"port {pin[0]}.{pin[1]}: the {net.name} port at ({po.x:g}, {po.y:g}) is not drawn ({why}); not kept"]


def _drop_port(layout: Layout, pid: str, pin: PinRef) -> None:
    """A port nothing reaches is not drawn: release its claim and forget it."""
    layout.claims.release(pid)
    layout.ports[:] = [p for p in layout.ports if p.id != pid]
    layout.port_for.pop(pin, None)


def _net_port(layout: Layout, net: Net, pin: PinRef) -> int | None:
    """Flag a pin. Returns the index of the wire from pin to port, so the
    caller can record which component that wire belongs to; None when the
    pin was left bare."""
    cl: Claims = layout.claims
    pid = layout.port_for.get(pin)
    if pid is None:
        # the pin's band spot: three grids out on an IC or connector, one
        # on a passive; the lane laid with the part keeps it free
        from .edit import pin_request, _pin_port
        from .place import flag_steps
        d = layout.pin_dir(*pin)
        for k in flag_steps():                  # three grids out, then past what holds the row
            po = pin_request(layout, pin, k * round(d[0]), k * round(d[1]))   # a label, or a port on a terminal
            nw, nr = len(layout.warnings), len(getattr(layout, "port_refused", []))
            pid = _pin_port(layout, pin, po)
            if pid is not None:
                break
            del layout.warnings[nw:]            # a spot that was tried, not a finding
            # and not a refusal: emptying the list here took the refusals of
            # pinned ports with it, and an edit that had refused one ended
            # without saying so (microj)
            if hasattr(layout, "port_refused"):
                del layout.port_refused[nr:]
    if pid is None:
        layout.warnings.append(f"{pin[0]}.{pin[1]}: no room for a {net.name} flag at its band spot")
        return None
    po = next(p for p in layout.ports if p.id == pid)
    tip = layout.pin_tip(*pin)
    body = (math.cos(po.angle), math.sin(po.angle))
    arrive = (int(round(body[0])), int(round(body[1])))
    path = cl.route(net.name, cell_of(*tip), None, {cell_of(po.x, po.y): arrive}, allow=set(),
                    start_dirs=_start_dirs(layout, pin), lead=_lead(layout, pin), loose_dirs=_start_dirs(layout, pin, loose=True),
                    arrive_lead=_arrive_lead())
    if path is None:
        _drop_port(layout, pid, pin)
        layout.warnings.append(f"{pin[0]}.{pin[1]}: could not reach its {net.name} port; pin left bare")
        if getattr(po, "pinned", False) and not getattr(po, "auto", False) and not getattr(po, "drawn", False):
            _unpin(layout, net, pin, po, "no wire reaches it from the pin")
        return None
    pts = _snap_ends(path_to_points(path), tip, (po.x, po.y))
    return _add_wire(layout, net.name, pts, ("pin", *pin), ("port", pid))


def _is_tap(circuit, pin: PinRef) -> bool:
    """A two-net passive with its other end on a rail: it hangs off the
    node line rather than carrying it."""
    from .place import two_pins
    part = circuit.parts[pin[0]]
    if part.kind != "passive":
        return False
    a, b = two_pins(part, circuit)
    na, nb = circuit.net_of(pin[0], a.number), circuit.net_of(pin[0], b.number)
    return na is not None and nb is not None and na.power != nb.power


def _cluster_port(layout: Layout, net: Net, members: list, want: dict | None = None) -> bool:
    """A flag for a wired group whose pins all carry a wire already: the
    port sits out along one of the group's pins and its wire joins the
    group's wire at a point. IC pins first, then by refdes and pin: a
    total order, so the same circuit builds the same way every time.

    A net with a spine is the exception: its label stands at the spine's
    head, on the top row, pointing out -- the onward signal leaves the
    block there. Out along the op amp's own pin it stood at pin level, and
    expo-rail's VB1 left U1B from pin 7 instead of the top row."""
    cl: Claims = layout.claims
    if _row_end_port(layout, net, members):
        return True
    head = getattr(layout, "sum_head", {}).get(net.name)
    foot = getattr(layout, "sum_foot", {}).get(net.name)
    tries = []
    # the spot the placer pinned and this round dropped, first: an amplifier the signal runs
    # through leaves its output on the pin's own row, and the flag belongs where it was put
    for pin in members:
        if want and pin in want:
            tries.append((pin, [want[pin]]))
    if head is not None and foot in members:
        x, y, d = head
        tries.append((foot, [((snap(x + d[0] * k * G), y), d) for k in (1, 2, 3, 4)]))
    # an amplifier's output before its inputs: a follower's net is on both, and by pin number alone
    # the flag stood on the input side of a unit whose output is pin 7
    from .templates import amp_role
    order = sorted(members, key=lambda p: ({"ic": 0, "connector": 1, "passive": 2}[layout.circuit.parts[p[0]].kind],
                                           amp_role(layout.circuit, tuple(p)) == "in", p[0], p[1]))
    tries += [(pin, None) for pin in order]
    for pin, spots in tries:
        pid = claim_port(layout, net, port_kind(net), pin, spots=spots)
        if pid is None:
            continue
        po = next(p for p in layout.ports if p.id == pid)
        body = (math.cos(po.angle), math.sin(po.angle))
        leave = (-int(round(body[0])), -int(round(body[1])))
        goals = {c: None for c in _join_cells(layout, net)}
        search = lambda gs: cl.route(net.name, cell_of(po.x, po.y), leave, gs, allow=set(),
                                     lead=_arrive_lead(), loose_dirs=[leave])
        path = _apart_retry(layout, net, goals, search(goals), search)
        if path is None or len(path) > MAX_LEN:
            _drop_port(layout, pid, pin)
            continue
        end_cell = path[-1]
        jpt = center(end_cell)
        widx = _wire_at(layout, net.name, jpt, cl.wire_of[end_cell][net.name])
        pidx = _insert_vertex(layout, widx, jpt)
        if pidx is None:
            _drop_port(layout, pid, pin)
            continue
        jpt = layout.wires[widx].points[pidx - 1]
        pts = _snap_ends(path_to_points(path), (po.x, po.y), jpt)
        _add_wire(layout, net.name, pts, ("port", pid), ("wire", widx, pidx))
        return True
    return _wire_side_port(layout, net, members)


def _row_end_port(layout: Layout, net: Net, members: list) -> bool:
    """A flag that carries on the row two pins of one part are tied by.
    A lit button's contact (4) and LED anode (6) share a node: one straight
    wire joins their tips, the node's dot sits on the pin that carries the
    run on (4, down to the 330 R), and the far pin (6) ends that row. The
    label goes out along the row past the far pin, the right side first, so
    the node reads as one dot with the label leaving it. Hung out along a
    pin instead, it stood below pin 6, ran down beside the resistor and
    tee'd onto the run with a second dot, reading like the 330 R's other
    end (faders-b BTN tiles)."""
    cl: Claims = layout.claims
    mine = set(members)
    ends: dict = {}
    for w in layout.wires:
        if w.net != net.name:
            continue
        for e in (w.end1, w.end2):
            if e[0] == "pin":
                ends[(e[1], e[2])] = ends.get((e[1], e[2]), 0) + 1
    tries = []
    for w in layout.wires:
        if w.net != net.name or len(w.points) != 2 or w.end1[0] != "pin" or w.end2[0] != "pin":
            continue
        p1, p2 = (w.end1[1], w.end1[2]), (w.end2[1], w.end2[2])
        if p1 not in mine or p2 not in mine or p1[0] != p2[0]:
            continue
        for a, b in ((p1, p2), (p2, p1)):
            if ends.get(a, 0) < 2 or ends.get(b, 0) != 1:
                continue
            ta, tb = layout.pin_tip(*a), layout.pin_tip(*b)
            dx, dy = tb[0] - ta[0], tb[1] - ta[1]
            if (abs(dx) > 1e-6) == (abs(dy) > 1e-6):
                continue                    # not a straight row
            d = (math.copysign(1.0, dx), 0.0) if abs(dx) > 1e-6 else (0.0, math.copysign(1.0, dy))
            pd = layout.pin_dir(*b)
            if abs(pd[0] * d[0] + pd[1] * d[1]) > 1e-6:
                continue                    # the far pin points along the row: not its end
            tries.append((b, tb, d))
    # right, then left, then down, then up: a label leaves a row to the right
    tries.sort(key=lambda t: (-t[2][0], t[2][1], t[0]))
    for b, tb, d in tries:
        spots = [((snap(tb[0] + d[0] * k * G), snap(tb[1] + d[1] * k * G)), d) for k in (2, 3, 4)]
        for spot in spots:
            pid = claim_port(layout, net, port_kind(net), b, spots=[spot])
            if pid is None:
                continue
            po = next(p for p in layout.ports if p.id == pid)
            leave = (-int(round(d[0])), -int(round(d[1])))
            path = cl.route(net.name, cell_of(po.x, po.y), leave, {cell_of(*tb): None}, allow=set())
            if path is None or _bends(path) != 0:
                _drop_port(layout, pid, b)
                continue
            pts = _snap_ends(path_to_points(path), (po.x, po.y), tb)
            _add_wire(layout, net.name, pts, ("port", pid), ("pin", *b))
            return True
    return False


def _wire_side_port(layout: Layout, net: Net, members: list) -> bool:
    """A flag beside the group's own wire, when not one of its pins has
    room for one. `_cluster_port` hangs the flag off a pin, and a pasted
    block is packed tight enough that every spot around every pin of the
    group is taken -- a link board's UART_PDN: U2.14 boxed in by R9's
    lane and R9.1 by U2's. The net then draws as two pieces with no
    label between them, which is a reader's problem even though the
    netlist is whole.

    A flag does not have to stand on a pin. Anywhere along the wire the
    group already carries will join the same net, so the spots here are
    the wire's own cells, a couple of grids to either side. Runs only
    where the pin-anchored path has already failed, so a drawing that
    places its flags today is not touched."""
    cl: Claims = layout.claims
    kind = port_kind(net)
    mine = {p for p in members}
    pts: list = []
    for w in layout.wires:
        if w.net != net.name:
            continue
        if not any(e[0] == "pin" and (e[1], e[2]) in mine for e in (w.end1, w.end2)):
            continue
        pts += list(w.points)
    ignore = {r for r, _ in members} | {f"{r}.{n}" for r, n in net.pins}
    for x, y in pts:
        for body in ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
            for k in (2, 3, 4):
                px, py = x + body[0] * k * G, y + body[1] * k * G
                rect = port_rect_at(net.name, kind, (px, py), body)
                if not cl.free(rect, ignore=ignore, net=net.name):
                    continue
                pid = layout.new_port_id()
                default = BODY_DIR[kind]
                angle = math.atan2(body[1], body[0]) - math.atan2(default[1], default[0])
                po = Port(pid, net.name, kind, round(px, 4), round(py, 4), round(angle, 6))
                cl.claim(rect, pid)
                cl.open_tip((px, py), (-body[0], -body[1]), pid, net.name)
                layout.ports.append(po)
                leave = (-int(round(body[0])), -int(round(body[1])))
                goals = {c: None for c in _join_cells(layout, net)}
                if not goals:
                    # nothing on the net is drawn yet to join: min() over no
                    # goals crashed the test board's build after stepper-driver
                    # and water-input were pasted again
                    _drop_port(layout, pid, None)
                    continue
                search = lambda gs: cl.route(net.name, cell_of(px, py), leave, gs, allow=set(),
                                             lead=_arrive_lead(), loose_dirs=[leave])
                path = _apart_retry(layout, net, goals, search(goals), search)
                if path is None or len(path) > MAX_LEN:
                    _drop_port(layout, pid, None)
                    continue
                end_cell = path[-1]
                jpt = center(end_cell)
                widx = _wire_at(layout, net.name, jpt, cl.wire_of[end_cell][net.name])
                pidx = _insert_vertex(layout, widx, jpt)
                if pidx is None:
                    _drop_port(layout, pid, None)
                    continue
                jpt = layout.wires[widx].points[pidx - 1]
                wpts = _snap_ends(path_to_points(path), (px, py), jpt)
                _add_wire(layout, net.name, wpts, ("port", pid), ("wire", widx, pidx))
                layout.port_for[members[0]] = pid
                return True
    return False


# --- wires --------------------------------------------------------------

def _add_wire(layout: Layout, net: str, pts, end1, end2, drawn: bool = False) -> int:
    layout.wires.append(Wire(net, pts, end1, end2, drawn))
    idx = len(layout.wires) - 1
    layout.claims.add_wire(net, pts, idx)
    return idx


def _on_wire(w, pt) -> bool:
    for a, b in zip(w.points, w.points[1:]):
        if (abs(a[0] - b[0]) < 1e-6 and abs(pt[0] - a[0]) < 1e-3 and min(a[1], b[1]) - 1e-3 <= pt[1] <= max(a[1], b[1]) + 1e-3) or \
           (abs(a[1] - b[1]) < 1e-6 and abs(pt[1] - a[1]) < 1e-3 and min(a[0], b[0]) - 1e-3 <= pt[0] <= max(a[0], b[0]) + 1e-3):
            return True
    return False


def _wire_at(layout: Layout, net: str, pt, hint: int) -> int:
    """The wire of this net that actually passes through pt. One that only
    ends there cannot take the join -- `_insert_vertex` refuses a wire's
    own end -- so a wire running through pt beats one stopping on it. Two
    teeth of a summing comb meet the spine at one cell, and the second has
    to land on the spine and not on the first tooth's end, which otherwise
    ports it: "join point is off wire 17; ported instead"."""
    def through(w) -> bool:
        return _on_wire(w, pt) and not any(abs(e[0] - pt[0]) < 1e-3 and abs(e[1] - pt[1]) < 1e-3
                                           for e in (w.points[0], w.points[-1]))
    if through(layout.wires[hint]):
        return hint
    for i, w in enumerate(layout.wires):
        if w.net == net and through(w):
            return i
    if _on_wire(layout.wires[hint], pt):
        return hint
    for i, w in enumerate(layout.wires):
        if w.net == net and _on_wire(w, pt):
            return i
    return hint


def _insert_vertex(layout: Layout, widx: int, pt) -> int:
    """Make `pt` a vertex of wire widx (it lies on one of its segments).
    Returns the 1-based point index; fixes up other wires' references."""
    w = layout.wires[widx]
    # a join on the wire's own end would put a second wire on that pin or
    # port: not a join; the caller ports instead
    for e in (w.points[0], w.points[-1]):
        if abs(e[0] - pt[0]) < 1e-3 and abs(e[1] - pt[1]) < 1e-3:
            return None
    for i, (a, b) in enumerate(zip(w.points, w.points[1:])):
        if abs(a[0] - pt[0]) < 1e-3 and abs(a[1] - pt[1]) < 1e-3:
            return i + 1
        if abs(b[0] - pt[0]) < 1e-3 and abs(b[1] - pt[1]) < 1e-3:
            return i + 2          # already a vertex: never a repeated point
        # a segment may run a fraction off the cell centre (an off-grid
        # pin at its end); within half a cell the join is projected onto it
        near = CELL / 2 + 1e-3
        if abs(a[0] - b[0]) < 1e-6 and abs(pt[0] - a[0]) < near and min(a[1], b[1]) - 1e-3 <= pt[1] <= max(a[1], b[1]) + 1e-3:
            pt = (a[0], pt[1])
        elif abs(a[1] - b[1]) < 1e-6 and abs(pt[1] - a[1]) < near and min(a[0], b[0]) - 1e-3 <= pt[0] <= max(a[0], b[0]) + 1e-3:
            pt = (pt[0], a[1])
        else:
            continue
        if True:
            w.points.insert(i + 1, (round(pt[0], 4), round(pt[1], 4)))
            for o in layout.wires:
                for attr in ("end1", "end2"):
                    e = getattr(o, attr)
                    if e[0] == "wire" and e[1] == widx and e[2] > i + 1:
                        setattr(o, attr, ("wire", widx, e[2] + 1))
            return i + 2
    last = w.points[-1]
    if abs(last[0] - pt[0]) < 1e-3 and abs(last[1] - pt[1]) < 1e-3:
        return len(w.points)
    return None      # the claims map and the wire's geometry disagree; the caller ports instead


def _signal(layout: Layout, net: Net) -> None:
    """Wire a signal net, one block at a time. Inside a block, pins join
    each other by wire, including the stub of a pinned flag. Across
    blocks nothing is wired: each block's piece of the net has a flag,
    pinned by the block build or added by the sweep. With no blocks
    every part is its own block, so a pinned flag is an island."""
    blocks = getattr(layout, "blocks", {}) or {}
    block_of = {ref: name for name, refs in blocks.items() for ref in refs}
    pinned_ids = {po.id for po in layout.ports if getattr(po, "pinned", False)}
    island_ids = {po.id for po in layout.ports if getattr(po, "island", False)}
    # a stack is one drawn pin (sch/pinstack.py): the numbers behind it sit
    # on its tip and end its wire, so only the drawn pin is wired. Wired
    # each, an AQH2223's 1/3/4 drew three stubs over one another with two
    # junctions on the run (aqh2223-wiring-load-pin8); power nets skip them
    # the same way (route())
    behind = {(ref, n) for ref, pt in layout.circuit.parts.items() for g in pt.comp.symbol.stacks() for n in g[1:]}
    drawn_pins = [p for p in net.pins if p not in behind]
    pinned = {p for p in drawn_pins if layout.port_for.get(p) in pinned_ids}
    island = {p for p in pinned if layout.port_for.get(p) in island_ids}
    # one rule: pins of one block join each other, a block-boundary flag's
    # stub included; a sheet with no block lines is one block. A flag that
    # exists because wiring failed, or because a person said `port`, is
    # its own group: nothing wires to it.
    def blk(p):
        if p in island:
            return f"{p[0]}.{p[1]}"
        return block_of.get(p[0], p[0]) if blocks else "__sheet__"
    ended = {(e[1], e[2]) for w in layout.wires for e in (w.end1, w.end2) if e[0] == "pin"}
    for p in sorted(pinned):
        if p not in ended:
            _net_port(layout, net, p)        # the stub from pin to its pinned flag
    groups: dict = {}
    for p in drawn_pins:
        groups.setdefault(blk(p), []).append(p)
    # a lone pin leaves the sheet, and so does a flagged net: `flag` puts
    # its terminal at the boundary even when every pin is wired inside.
    # blocks.py has had the same clause; this path had only
    # the arity test, so a three-pin OUT went undrawn.
    whole = (len(groups) == 1 and not pinned and len(drawn_pins) > 1
             and not getattr(net, "terminal", False))
    for name, pins in groups.items():
        _wire_group(layout, net, pins, blk, name, whole)


def _join_cells(layout: Layout, net: Net, also=lambda c: True) -> set:
    """Cells of this net's wires a new wire may land on: not a pin's tip,
    and not within a grid of one. A join that close reads as the pin
    sitting on the dot -- flow-hall-pulse's FLOW_NODE label tee'd half a
    grid under C1's pin and drew a second dot on the trunk.
    
    When no cell is that far, the cells off the tips: a join close to a
    pin, as drawn before the keep-out, and not a join with nowhere to
    land -- build, edit, --rewire, edit on one node took min() over no
    goals and died. `also` filters before that choice."""
    cl: Claims = layout.claims
    tips = [cell_of(*layout.pin_tip(*q)) for q in net.pins if q[0] in layout.placements]
    off_tip = {c for c in cl.net_cells(net.name) if c not in cl.tip_net and also(c)}
    # ... nor within a grid of a symbol or a flag of the net: a join there leaves it half a
    # grid of its own lead (powerin-protected-rail's SRC flag, C2 tee'd a cell short of it;
    # `symbol-lead`)
    ends = tips + ([cell_of(po.x, po.y) for po in layout.ports if po.net == net.name]
                   if _arrive_lead() > 1 else [])
    clear = {c for c in off_tip if not any(abs(c[0] - t[0]) + abs(c[1] - t[1]) < 2 for t in ends)}
    apart = _apart_from_joins(layout, net, clear, tips)
    layout.apart_cut = (net.name, frozenset(clear - apart) if apart else frozenset())
    return clear or off_tip


def _landing(layout: Layout, net: Net, path) -> tuple:
    """The cell a join's path lands on: the first of its cells past the start
    on the net's own wire (SCH_LAND_FIRST stops it there), else its end."""
    cl: Claims = layout.claims
    for c in path[1:]:
        if net.name in (cl.wire_of.get(c) or {}):
            return c
    return path[-1]


def _apart_retry(layout: Layout, net: Net, goals: dict, path, again):
    """A join that landed within two grids of another join on its line
    (`_apart_from_joins`' cut: two dots side by side, lmc6482's R7 on the PC
    row a grid beside R8's tee) is searched again without those cells, and
    may not run along them to land past them (it ran down C1's column over
    the PC tee to land under it). A join that landed clear stands as routed,
    and so does one with nowhere else to go. `again(goals)` searches."""
    name, cut = getattr(layout, "apart_cut", (None, frozenset()))
    if path is None or name != net.name or not cut or _landing(layout, net, path) not in cut:
        return path
    fewer = {c: v for c, v in goals.items() if c not in cut}
    if not fewer:
        return path
    cl: Claims = layout.claims
    cl.walls = frozenset(c for c in cut if c not in fewer)
    try:
        again_path = again(fewer)
    finally:
        cl.walls = frozenset()
    if again_path is None:
        return path
    # the second landing has to be clear, or the first stands: it ended on a
    # wired pin's tip (svf-bjt's FREQ onto R7.2) or on a flag's stub a grid
    # from the tee it left (can-port's CANL), one fault for another
    land = _landing(layout, net, again_path)
    tips = {cell_of(*layout.pin_tip(*q)) for q in net.pins if q[0] in layout.placements}
    if any(abs(land[0] - t[0]) + abs(land[1] - t[1]) < 2 for t in tips) or \
            not _apart_from_joins(layout, net, {land}, list(tips)):
        return path
    return again_path


def _apart_from_joins(layout: Layout, net: Net, cells: set, tips: list) -> set:
    """The cells two grids or more from every join the net already has on
    their line (`junction-clear`: two junctions on one line stand two grids
    apart): lmc6482's R7 dropped onto the PC row a grid beside the tee of
    R8's run, two dots side by side. A pair on the rows or columns of the
    net's own pins is the pins' pitch, not a choice, and stands
    (the checker's own exception). SCH_JOINS_APART=0 lands where it did."""
    if os.environ.get("SCH_JOINS_APART", "1") == "0" or not cells:
        return set()
    joins = set()
    for w in layout.wires:
        if w.net != net.name:
            continue
        for e, p in ((w.end1, w.points[0]), (w.end2, w.points[-1])):
            if e[0] == "wire":
                joins.add(cell_of(*p))
    if not joins:
        return set(cells)
    txs, tys = {t[0] for t in tips}, {t[1] for t in tips}

    def near(c, j) -> bool:
        if c == j:
            return False                         # on the tee itself: a cross, one dot
        if c[0] == j[0]:
            return abs(c[1] - j[1]) < 4 and not (c[1] in tys and j[1] in tys)
        if c[1] == j[1]:
            return abs(c[0] - j[0]) < 4 and not (c[0] in txs and j[0] in txs)
        return False
    return {c for c in cells if not any(near(c, j) for j in joins)}


def _column_pins(circuit, net: Net) -> set:
    """The pins of this net that a `column` line names: its anchor pin, and
    each member part's pin on this net."""
    from .circuit import _resolve_pin
    out: set = set()
    for rule in getattr(circuit, "rules", ()):
        if rule.verb != "column":
            continue
        for ref, q in rule.refs:
            if ref not in circuit.parts:
                continue
            if q:
                num = _resolve_pin(circuit.parts[ref], q)
                if num and (ref, num) in net.pins:
                    out.add((ref, num))
            else:
                out.update((r, n) for r, n in net.pins if r == ref)
    return out


def _on_reserved_loop(layout: Layout, net: Net, path) -> bool:
    """A path the placer reserved is not a snake. MAX_LEN stops the router
    wandering across a sheet to join two pins; a loop round a unit is
    deliberate and its length is the drawing's, not the router's. Once a
    follower's loop had to climb to clear its rail symbol it ran 58 cells
    with four bends, went over budget, and both its pins were ported --
    the follower came out as two OUT labels facing each other instead of
    a drawing. Nearly the whole path has to be this net's own
    reserved loop; the stubs at its ends are not."""
    if path is None:
        return False
    cl: Claims = layout.claims
    mine = {f"{q[0]}.{q[1]}" for q in net.pins}
    return sum(1 for c in path if cl.loops.get(c) in mine) >= len(path) - 6


def _wire_group(layout: Layout, net: Net, group_pins: list, blk, name, whole: bool) -> None:
    """Each pin either joins an existing component of the net in this
    block by wire or becomes its own component with a flag. When every
    pin has been placed, one sweep enforces the invariant the file is
    judged by: every component is the whole net, or has a port."""
    cl: Claims = layout.claims
    circuit, warn = layout.circuit, layout.warnings.append
    # a `column` line's parts are wired to each other first, so the column
    # is the trunk and everything else tees onto it. Left to the node-line
    # order -- series part first, taps last -- flow-hall-pulse's R2 was
    # wired to C1 along the row and R1 dropped onto that run as a join,
    # landing half a grid off both pins' column with a kink at each end.
    # The file had said `column NODE after R1.2 C1`
    trunk = _column_pins(circuit, net) | {q for pair in getattr(layout, "joins", ()) for q in pair if q in net.pins}
    # A summing node whose spine the placer reserved: wire the pin on the
    # spine's far row first, so the first wire runs the spine end to end
    # and every other pin tees onto it. By distance the nearest pin goes
    # first, the spine stops where that pin met it, and the rest each drop
    # their own vertical -- the tree read off the tile. The
    # reservation alone could not fix it: the spine was already in the
    # cap's goal set and lost on cost, 9.0 straight down against 10.5 for
    # the comb, all of it the one turn at the corner.
    far_row = getattr(layout, "sum_bus", {}).get(net.name)
    pins = sorted(group_pins, key=lambda p: (0 if p in trunk else 1 + {"ic": 0, "connector": 1, "passive": 2}[circuit.parts[p[0]].kind] + (1 if _is_tap(circuit, p) else 0), p[0], p[1]))
    def own_wire(i: int) -> bool:
        w = layout.wires[i]
        for e in (w.end1, w.end2):
            if e[0] == "pin":
                return blk((e[1], e[2])) == name
        return False
    def net_goals():
        # a join lands at least one grid from any pin of the net -- two
        # cells -- not merely off the tip itself. Off the tip alone put the
        # node's junction half a grid from C1's pin, a stub short enough to
        # read as the pin sitting on the dot
        # 
        return {c: None for c in _join_cells(layout, net, lambda c: own_wire(cl.wire_of[c][net.name]))}
    if len(pins) == 1:
        if not whole and pins[0] not in layout.port_for:
            _net_port(layout, net, pins[0])
        return
    parent = {p: p for p in pins}
    def find(p):
        parent.setdefault(p, p)
        while parent[p] != p:
            parent[p] = parent[parent[p]]; p = parent[p]
        return p
    def union(a, b):
        parent[find(a)] = find(b)
    has_wire: set = set()            # pins that end a wire
    wire_pin: dict[int, PinRef] = {} # wire index -> a pin of its component
    # pins flagged before routing began (route(): too far to wire) already
    # end a wire; each is its own component with a port
    for i, w in enumerate(layout.wires):
        if w.net == net.name:
            for e in (w.end1, w.end2):
                if e[0] == "pin" and (e[1], e[2]) in pins:
                    has_wire.add((e[1], e[2])); wire_pin[i] = (e[1], e[2])
    # wires kept from last time already join pins: pin to pin, or onto
    # another wire of the net. One component each, before any routing
    for i, w in enumerate(layout.wires):
        if w.net == net.name:
            for e in (w.end1, w.end2):
                if e[0] == "pin" and (e[1], e[2]) in pins:
                    union(("w", i), (e[1], e[2]))
                elif e[0] == "wire":
                    union(("w", i), ("w", e[1]))
    routed = [p for p in pins if p in has_wire]     # pins that may be joined: wired, or a seed with no wire yet
    unrouted = [p for p in pins if p not in has_wire]
    if not routed:
        routed, unrouted = [unrouted[0]], unrouted[1:]
    # a spined net whose seed is a stranger to the unit's network -- a far
    # pin that happens first in the file -- gets the spine's foot as a
    # second seed. Without it the network's own parts reach for the
    # stranger, fail, and hang their label on the spine: svf-bjt's C4 put
    # INT1's label at the top of its own spine and the op amp's wire went
    # half a grid over to get past it. The stranger stays a seed, so it
    # never routes itself across the sheet; seeding the foot instead of it
    # sent expo-rail's R2 34 grids to reach Q1A.
    foot = getattr(layout, "sum_foot", {}).get(net.name)
    members = getattr(layout, "sum_members", {}).get(net.name, set())
    # ...unless a `column` line names both: then the foot wires to the seed
    if net.name in getattr(layout, "path_nets", ()) and foot in pins and not any(q in has_wire for q in pins):
        # a signal-path link (pinblocks._place_many): the stranger is the
        # section before, two grids off, and the net is one wire. The foot
        # is the only seed, so the stranger routes onto the spine like any
        # pin; left a second seed it was never wired and went bare
        routed, unrouted = [foot], [q for q in pins if q != foot]
    elif net.name in getattr(layout, "tie_nets", ()):
        # a tie (pinblocks._place_many: a pair's tails, a servo's input): the stranger stands
        # beside the unit and the net is one wire, so the foot routes onto it and is no second seed
        pass
    elif foot in unrouted and not any(q in members for q in routed) and not (foot in trunk and any(q in trunk for q in routed)):
        routed.append(foot)
        unrouted.remove(foot)
    # a vertical the other input's drop puts out past the first grid -- a summing spine, a
    # follower's loop -- keeps this net off the columns inside it, so the turn stands in line
    # with the drop (pinblocks._hold_inside; SCH_INPUTS_ONE_COLUMN=0 reserves nothing and this
    # is empty). Only while the group's own pins are wired: the flags and ports below reach
    # where they always did
    cl.keep_out = getattr(layout, "col_hold", {}).get(net.name) or frozenset()
    while unrouted:
        def dist(p):
            t = cell_of(*layout.pin_tip(*p))
            cells = set(net_goals()) | {cell_of(*layout.pin_tip(*q)) for q in routed}
            return min(abs(t[0] - c[0]) + abs(t[1] - c[1]) for c in cells) if cells else 10 ** 6
        # a column's own pins first, whatever their kind: the column is the
        # trunk (see `trunk` above -- the seed order alone did not hold,
        # because this sort ran after it and put taps last)
        unrouted.sort(key=lambda q: (q not in trunk,
                                     far_row is None or cell_of(*layout.pin_tip(*q))[1] != far_row,
                                     _is_tap(circuit, q), dist(q), q))
        p = unrouted.pop(0)
        goals: dict = net_goals()
        seeds = {}
        feet = {}                    # a wired passive's tip: a run may end on it, its own run going on
        for q in routed:
            if q not in has_wire:
                qt, qd = layout.pin_tip(*q), layout.pin_dir(*q)
                c = cell_of(*qt)
                goals[c] = (-int(round(qd[0])), -int(round(qd[1])))
                seeds[c] = q
            elif circuit.parts[q[0]].kind == "passive":
                # two feet on one row: the second foot's run ends on the
                # first, one straight line through both. A tip was a wall
                # unless it was the goal, and the only goals were joins a
                # grid clear of every tip, so R3.2's run along the row past
                # R4.2's tip dipped a grid round it and came back (can-port's
                # CANL). A chip's pin is not a foot: a run ending on it
                # from the side is a T at the pin
                c = cell_of(*layout.pin_tip(*q))
                # ... a foot in line with this pin, on its row or its column: a run that comes to a
                # tip from off its line ends in a T on the tip (expo-single-supply's servo output
                # came down onto C2's tip, a grid short of the output's own spine)
                pc = cell_of(*layout.pin_tip(*p))
                if c not in goals and (c[0] == pc[0] or c[1] == pc[1]):
                    # ... and only straight through the tip: the run arrives along the line of the
                    # foot's one wire there, from its other side, the two legs one run split on the
                    # tip (lead-straight's through). A run onto a tip whose wire leaves along its pin
                    # is a tee on the tip: hp-lpa4722's R2 came down onto R1.2, its wire running on
                    # to U1.14. That foot is no goal; the run joins the wire a grid off the tip.
                    # SCH_FOOT_THROUGH=0 takes a foot from any way, as before
                    arrive = None
                    if os.environ.get("SCH_FOOT_THROUGH", "1") != "0":
                        arrive = _through_arrival(layout, net.name, q)
                        if arrive is None:
                            continue
                    goals[c] = arrive
                    feet[c] = q
        # a stranger coming to a spined node from past its row (a servo's way back, R11 over the row
        # to U1B's output) lands on the spine's head: the node is one junction, over the pin. Let land
        # anywhere on the row, it joined between the feedback part and the head and the output ran out
        # past that junction and turned back to it (expo-ss-3v3's SERVO)
        # Only as a first try: where the head cannot be reached (a far stranger, svf-bjt's LP and BP from
        # the summer's inputs) the net's other joins stand as before rather than a flag
        head_ = getattr(layout, "sum_head", {}).get(net.name)
        foot_ = getattr(layout, "sum_foot", {}).get(net.name)
        all_goals = None
        if head_ is not None and foot_ is not None and p not in members and p != foot_:
            hc = cell_of(head_[0], head_[1])
            fy, py = layout.pin_tip(*foot_)[1], layout.pin_tip(*p)[1]
            if hc in goals and (py - head_[1]) * (head_[1] - fy) > 0:
                all_goals, goals = goals, {hc: goals[hc]}
        elif tuple(p) in (getattr(layout, "loop_land", None) or {}) and layout.loop_land[tuple(p)] in goals:
            # a follower's loop reserved onto a hang's tee lands there, one dot on the output's row
            # (pinblocks.reserve_unit_loops). A first try, as above
            lc = layout.loop_land[tuple(p)]
            all_goals, goals = goals, {lc: goals[lc]}
        elif net.name in getattr(layout, "tie_nets", ()) and circuit.parts[p[0]].kind == "ic" \
                and abs(layout.pin_dir(*p)[0]) < 1e-6 and len(circuit.parts[p[0]].comp.symbol.pins) == 3:
            # a pair's tail from its other half joins the first half's tail wire where that wire turns
            # toward what carries the tail away (expo-ss-3v3's EM at the corner R11 leaves from): the
            # node is one short wire across the two emitters. Let land partway up the column, it ran
            # a grid under R11 and the tail left from a second junction. A first try, as above
            corners = set()
            for w in layout.wires:
                if w.net != net.name:
                    continue
                for a_, b_, c_ in zip(w.points, w.points[1:], w.points[2:]):
                    if (abs(a_[0] - b_[0]) < 1e-6) != (abs(b_[0] - c_[0]) < 1e-6):
                        corners.add(cell_of(*b_))
            hit = {c: goals[c] for c in corners if c in goals}
            if hit:
                all_goals, goals = goals, hit
        # a `column` line's pins are wired to each other however far: the
        # line is the file saying "a wire here, not a flag pair". With only
        # the order, svf's `column SVF_LP after U1C.8 R3` ran R3 to its
        # neighbour C9 and flagged the pair again
        # only toward another pin the line names on this net: a line naming
        # one pin here (can-port's `column CANH_ROW after L1.1 J1` holds J1.2
        # on CANL) asks for no wire, and unbounded it ran onto CANL_X
        mates = {find(q) for q in trunk if q != p and q in parent and (q in has_wire or q in routed)} if p in trunk else set()
        held = bool(mates)
        if held:
            def of(c):
                q = seeds.get(c) or feet.get(c)
                if q is not None:
                    return find(q)
                w = (cl.wire_of.get(c) or {}).get(net.name)
                return find(wire_pin.get(w, ("w", w))) if w is not None else None
            kept = {c: d for c, d in goals.items() if of(c) in mates}
            if kept:
                goals = kept
        def search(gs):
            return cl.route(net.name, cell_of(*layout.pin_tip(*p)), None, gs, allow=set(),
                            start_dirs=_start_dirs(layout, p), lead=_lead(layout, p), loose_dirs=_start_dirs(layout, p, loose=True), limit=SEARCH_LIMIT * (4 if held else 1))
        far = dist(p) > REACH and not held
        path = None if far else _apart_retry(layout, net, goals, search(goals), search)
        if all_goals is not None and not wire_ok(path):
            goals = all_goals
            path = None if dist(p) > REACH and not held else cl.route(net.name, cell_of(*layout.pin_tip(*p)), None, goals, allow=set(),
                                                                    start_dirs=_start_dirs(layout, p), lead=_lead(layout, p), loose_dirs=_start_dirs(layout, p, loose=True), limit=SEARCH_LIMIT * (4 if held else 1))
        if not wire_ok(path) and not _on_reserved_loop(layout, net, path) and not (held and path is not None):
            # its own component, flagged; the sweep below sees it. Its
            # port wire is a wire of this net, so a later pin may land on
            # it — wire_pin has to know whose component it is.
            widx = _net_port(layout, net, p)
            if widx is not None:
                wire_pin[widx] = p
                has_wire.add(p)
            continue
        tip, end_cell = layout.pin_tip(*p), path[-1]
        if end_cell in seeds or end_cell in feet:
            q = seeds.get(end_cell) or feet[end_cell]
            pts = _snap_ends(path_to_points(path), tip, layout.pin_tip(*q))
            idx = _add_wire(layout, net.name, pts, ("pin", *p), ("pin", *q))
            has_wire.update((p, q)); union(p, q)
        else:
            # a run that meets the net's own wire before its goal lands where it meets it: run
            # on, it lay over that wire to a goal a cell further (the goals keep a grid clear of
            # every tip), and the node drew two dots a cell apart on one shared segment
            # (dac7513-bipolar-opa703's VOUT and VFB, tlv7021-window's wired-OR). SCH_LAND_FIRST=0 off
            if os.environ.get("SCH_LAND_FIRST", "1") != "0":
                for i_, c_ in enumerate(path[1:-1], 1):
                    w_ = (cl.wire_of.get(c_) or {}).get(net.name)
                    if w_ is None:
                        continue
                    pt_ = center(c_)
                    if any(w.net == net.name and _on_wire(w, pt_)
                           and not any(abs(e[0] - pt_[0]) < 1e-3 and abs(e[1] - pt_[1]) < 1e-3 for e in (w.points[0], w.points[-1]))
                           for w in layout.wires):
                        path, end_cell = path[:i_ + 1], c_
                    break
            jpt = center(end_cell)
            widx = _wire_at(layout, net.name, jpt, cl.wire_of[end_cell][net.name])
            pidx = _insert_vertex(layout, widx, jpt)
            if pidx is None:
                layout.warnings.append(f"{p[0]}.{p[1]}: join point {jpt} is off wire {widx}; ported instead")
                widx = _net_port(layout, net, p)
                if widx is not None:
                    wire_pin[widx] = p
                    has_wire.add(p)
                continue
            jpt = layout.wires[widx].points[pidx - 1]     # the vertex as inserted (may be projected)
            pts = _snap_ends(path_to_points(path), tip, jpt)
            idx = _add_wire(layout, net.name, pts, ("pin", *p), ("wire", widx, pidx))
            has_wire.add(p); union(p, wire_pin.get(widx, ("w", widx)))
        wire_pin[idx] = p
        routed.append(p)
    cl.keep_out = frozenset()
    # a flag claimed early for a pin that a wire reached after all is not
    # drawn. One the edit pinned there is: its own wire from the pin, or, when
    # none reaches it, it is let go and said so. Dropped quietly, layout.json
    # kept `port RV2.2 -3 1` while the sheet drew the flag where it had been
    # (svf run 3)
    # A pinned flag the placer marked drawn but left for the router to wire (`place_ports`
    # on a block's terminal; `_place_many` carries every sub-layout port over as drawn) was
    # dropped here unasked, and _cluster_port then hung it wherever the net's wires allowed:
    # the comparator's OUT left its output row for the head of the bridge R3 lies on, the
    # Sallen-Key's for two grids over the row (`amp-entry`). The spot is kept and handed to
    # _cluster_port to try first, so the flag joins the group's own wire there instead of
    # starting a second run from the tip; only a spot standing straight out on the pin's
    # line with no wire of the net running through it is worth offering.
    want: dict = {}
    for p in pins:
        pid = layout.port_for.get(p)
        if pid and p in has_wire and not any(e == ("port", pid) for w in layout.wires for e in (w.end1, w.end2)):
            po = next(q for q in layout.ports if q.id == pid)
            if getattr(po, "pinned", False) and not getattr(po, "auto", False) and not getattr(po, "drawn", False):
                if _wire_to_own_port(layout, net, p, po) is not None:
                    continue
                _unpin(layout, net, p, po, "no wire reaches it from the pin")
            elif getattr(po, "pinned", False) and _straight_out(layout, p, po) and not _wire_through(layout, po):
                want[p] = ((po.x, po.y), _port_body(po))
            _drop_port(layout, pid, p)
    # the sweep: one component, or every component has a port
    comps: dict = {}
    for p in pins:
        comps.setdefault(find(p), []).append(p)
    if len(comps) == 1 and whole:
        return
    for members in comps.values():
        if len(members) == 1 and members[0] not in has_wire:
            _net_port(layout, net, members[0])          # its flag, claimed early or now
            continue
        if any(m in layout.port_for for m in members):
            continue
        if not _cluster_port(layout, net, members, want):
            warn(f"{net.name}: wired pins near {members[0][0]} have no port to the rest of the net")
