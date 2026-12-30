# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A unit's feedback network, read off the netlist and the placed symbol:
which two pins of an IC are a unit's input and output (unit_pair), which
passives span input to output (feedback) and which feed the input (inputs),
and, on a placed sheet, the rows they stand on (unit_networks). The placer
lays the op amp rows by it and the checker reads the outcome by it
(pinrules feedback-rows), so the two never disagree about which parts form
a network -- only about where they stand (shared data, not
shared procedure). Moved out of pinblocks.
"""
from __future__ import annotations

import os

from .claims import CELL
from .model import GRID as G, Circuit, Layout, Placement, PinRef
from .place import part_item, two_pins


def unit_nets(layout: Layout, ic: Part) -> list:
    """Each feedback network round one of this chip's units, as placed:
    [(input pin, output pin, feedback parts, input parts)]."""
    pins = [(ic.ref, q.number) for q in ic.comp.symbol.pins]
    out = []
    for pa in pins:
        for pb in pins:
            box = unit_pair(layout, pa, pb)
            if box is None or not is_input(layout, pa, pb, box):
                continue                        # pa is the input: the output stands alone
            fbs, ins = unit_network(layout.circuit, layout, pa, pb)
            if fbs:
                out.append((pa, pb, fbs, ins))
    return out

def network_parts(circuit: Circuit, ic: Part) -> set:
    """The parts of every feedback network round this chip's units, read
    off the chip standing alone at the origin."""
    lay = Layout(circuit=circuit, placements={ic.ref: Placement(ic.ref, 0.0, 0.0)})
    lay.blocks = dict(getattr(circuit, "blocks", {}) or {})
    return {r for a, b, fbs, ins in unit_nets(lay, ic) for r in fbs + ins + chain_tails(circuit, lay, fbs, a, b)}


def is_input(layout: Layout, pa: PinRef, pb: PinRef, box) -> bool:
    """pa is the unit's input against pb: the output is the pin alone on its
    side. One pin a side (a gain block's RF in and out) reads left to right,
    the input the pin that exits left: read both ways, a PHA-23LN+ had two
    networks, its feedback spanning each way."""
    two = two_outputs(layout.circuit.parts.get(pa[0]))
    if two is not None and pa[0] == pb[0] and {pa[1], pb[1]} <= two[0] | two[1]:
        return pa[1] in two[0]
    na = _side_pins(layout, pa[0], layout.pin_dir(*pa), box)
    nb = _side_pins(layout, pb[0], layout.pin_dir(*pb), box)
    return na > nb or (na == nb and layout.pin_dir(*pa)[0] < 0)


def chain_partner(circuit: Circuit, layout: Layout, ref: str, ni, no):
    """A series feedback element: this two-pin passive on the input net,
    its far end a net of two pins and nothing else (no rail, no flag), and
    the other part there a two-pin passive whose far end is the output.
    A gain block's resistive feedback with its DC block (PHA-23LN+'s C3
    and R1, pin 1 to pin 3) is one row, the two parts end to end. Returns
    (far pin of ref, partner, partner's near pin, partner's far pin) or None."""
    p = circuit.parts.get(ref)
    if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
        return None
    a, b = two_pins(p, circuit)
    near = a if (circuit.net_of(ref, a.number) or ni).name == ni.name else b
    far = b if near is a else a
    mid = circuit.net_of(ref, far.number)
    if mid is None or mid.power or mid.name in (ni.name, no.name) or len(mid.pins) != 2 \
            or mid.name in (getattr(circuit, "terminals", None) or {}):
        return None
    oref, onum = next(q for q in mid.pins if q[0] != ref) if any(q[0] != ref for q in mid.pins) else (None, None)
    q = circuit.parts.get(oref)
    if q is None or q.kind != "passive" or len(q.comp.symbol.pins) != 2 or not same_block(layout, oref, ref):
        return None
    qa, qb = two_pins(q, circuit)
    qnear = qa if qa.number == onum else qb
    qfar = qb if qnear is qa else qa
    fnet = circuit.net_of(oref, qfar.number)
    if fnet is None or fnet.name != no.name:
        return None
    return far, oref, qnear, qfar


def chain_tails(circuit: Circuit, layout: Layout, fbs, pa: PinRef, pb: PinRef) -> list:
    """The second parts of the series feedback elements among fbs."""
    ni, no = circuit.net_of(*pa), circuit.net_of(*pb)
    if ni is None or no is None:
        return []
    out = []
    for r in fbs:
        c = chain_partner(circuit, layout, r, ni, no)
        if c is not None:
            out.append(c[1])
    return out

def unit_pair(layout: Layout, pa: PinRef, pb: PinRef):
    """The unit box when two pins of one IC are the ends of a loop round
    one unit: both exit sideways, on opposite sides, within one body
    group, and one of them is alone on its side (the output). None
    otherwise."""
    from .scene import body_groups
    if pa[0] != pb[0] or pa == pb:
        return None
    da, db = layout.pin_dir(*pa), layout.pin_dir(*pb)
    if da[1] != 0 or db[1] != 0 or da[0] == db[0]:
        return None
    ta, tb = layout.pin_tip(*pa), layout.pin_tip(*pb)
    for bx in body_groups(part_item(layout, pa[0])):
        if not (bx[1] - CELL <= ta[1] <= bx[3] + CELL and bx[1] - CELL <= tb[1] <= bx[3] + CELL):
            continue
        if min(_side_pins(layout, pa[0], da, bx), _side_pins(layout, pa[0], db, bx)) == 1:
            return tuple(bx)
        # a comparator with two outputs (Q and Q#, AD8561, LT1016, LT1711): no pin is
        # alone on the output side, but an input named + or - against one of the two
        # outputs is the unit's loop all the same
        two = two_outputs(layout.circuit.parts.get(pa[0]))
        if two is not None and ((pa[1] in two[0]) != (pb[1] in two[0])) \
                and {pa[1], pb[1]} <= two[0] | two[1]:
            return tuple(bx)
    return None


def two_outputs(part):
    """(input pin numbers, output pin numbers) of a comparator drawn as a
    triangle with two outputs on its tip side: exactly two pins on each
    side, the input side's named + and -. None otherwise (an amp_shape
    unit, a box). Read off the symbol, as amp_shape."""
    if os.environ.get("SCH_TWO_OUTPUT", "1") == "0" or part is None or part.kind != "ic":
        return None
    sym = part.comp.symbol
    if sym.rectangles:
        return None
    by: dict = {}
    for q in sym.pins:
        by.setdefault(q.orientation, []).append(q)
    for o, back in (("right", "left"), ("left", "right")):
        ins, outs = by.get(back, ()), by.get(o, ())
        if len(ins) == 2 and len(outs) == 2 and sorted(q.name.strip() for q in ins) == ["+", "-"]:
            return {q.number for q in ins}, {q.number for q in outs}
    return None

def _side_pins(layout: Layout, ic: str, d, box) -> int:
    """Pins of this unit that exit in direction d."""
    return sum(1 for q in layout.circuit.parts[ic].comp.symbol.pins if layout.pin_dir(ic, q.number) == d
               and box[1] - CELL <= layout.pin_tip(ic, q.number)[1] <= box[3] + CELL)

def _reactive(ref: str) -> bool:
    """A capacitor or an inductor, by the refdes prefix the circuit file
    already uses for part class."""
    return ref[:1].upper() in ("C", "L")

def unit_network(circuit: Circuit, layout: Layout, pa: PinRef, pb: PinRef):
    """The feedback network round one unit, read off the netlist: the
    parts spanning the input net to the output net (F, resistive first so
    it takes the row nearest the part), and the parts feeding the input
    from anywhere else (I, a summer's inputs, in refdes order). Row k
    carries I[k] arriving at the summing column from outside and F[k]
    spanning it to the output column."""
    ni, no = circuit.net_of(*pa), circuit.net_of(*pb)
    if ni is None or no is None:
        return [], []
    fb, ins = [], []
    for ref, num in ni.pins:
        p = circuit.parts.get(ref)
        if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
            continue
        if not same_block(layout, ref, pa[0]):
            continue
        far = circuit.net_of(*_other_pin(circuit, ref, num))
        # a reference is a signal the block leans on, not a rail: a part
        # from the summing node to VREF is an input like any other (the
        # Howland's R1, which found no slot as a pin-row passive)
        if far is None or (far.power and not far.reference):
            continue
        # nor a resistor then a capacitor to a rail off the input (lt1016-crystal-osc-10-25mhz's
        # R3 then C1 to ground off +IN): it feeds the input nothing, a hang, not a row's input.
        # A source on a rail (ltc6752-optical-receiver's photodiode up to R1) still is one
        if not far.power and far.name != no.name and os.environ.get("SCH_QUIET_NOT_INPUT", "1") != "0" \
                and ref[:1].upper() in ("R", "C", "L") and _rc_to_rail(circuit, far, ref):
            continue
        # a series element (C3 then R1 to the output) is feedback too: its
        # head is listed, its tail rides the head's row (chain_partner)
        chained = far.name != no.name and chain_partner(circuit, layout, ref, ni, no) is not None
        (fb if far.name == no.name or chained else ins).append(ref)
    fb.sort(key=lambda r: (_reactive(r), r))
    ins.sort()
    return fb, ins

def _rc_to_rail(circuit: Circuit, net, ref: str) -> bool:
    """The net's only other pin is a capacitor's whose far end is a rail."""
    rest = [(r, n) for r, n in net.pins if r != ref]
    if len(rest) != 1 or not _reactive(rest[0][0]) or rest[0][0][:1].upper() != "C":
        return False
    p = circuit.parts.get(rest[0][0])
    if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
        return False
    fn = circuit.net_of(*_other_pin(circuit, *rest[0]))
    return fn is not None and fn.power


def same_block(layout: Layout, a: str, b: str) -> bool:
    """Both parts in one of the layout's blocks, or the layout has none.
    Blocks join through flags, never wires, so a unit's network stops at
    its block's edge. Read off the netlist of a whole sheet, INT's C2 in
    the lfo's RANGE block was a summing input of U1: its row, 115 grids
    under the unit, became a tooth of U1's bus, and the loop claim on it
    refused R7.1's TRI flag in the OUT block."""
    home = {r: n for n, refs in (getattr(layout, "blocks", None) or {}).items() for r in refs}
    return home.get(a) == home.get(b)

def _other_pin(circuit: Circuit, ref: str, num: str) -> PinRef:
    p = circuit.parts[ref]
    a, b = two_pins(p, circuit)
    return (ref, b.number if a.number == num else a.number)

def unit_networks(layout: Layout) -> list:
    """Every unit carrying a feedback network, read off the placed sheet:
    (input pin, output pin, unit box, above, rows). Geometry and
    connectivity only, the same as `unit_loops`, so a layout rebuilt from
    its placements lays the same spines as the one the placer made. The
    last element is the network's parts, feedback and inputs. Read
    from the placer's own bookkeeping they were lost whenever a layout was
    rebuilt -- a block composed into its sheet, and every `sch edit` --
    and only a plain fresh build drew them."""
    circuit = layout.circuit
    out = []
    for ref, part in circuit.parts.items():
        if part.kind != "ic" or ref not in layout.placements:
            continue
        pins = [(ref, q.number) for q in part.comp.symbol.pins]
        for pa in pins:
            for pb in pins:
                box = unit_pair(layout, pa, pb)
                if box is None or not is_input(layout, pa, pb, box):
                    continue                # pa is the input: the output stands alone
                fbs, ins = unit_network(circuit, layout, pa, pb)
                if not fbs:
                    continue
                fbs = fbs + chain_tails(circuit, layout, fbs, pa, pb)
                above = layout.pin_tip(*pa)[1] >= (box[1] + box[3]) / 2
                rows = sorted({round((layout.placements[r].y - box[3]) / G) if above
                               else round((box[1] - layout.placements[r].y) / G)
                               for r in fbs + ins if r in layout.placements})
                out.append((pa, pb, tuple(box), above, rows, set(fbs) | set(ins)))
    return out
