# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Templates: what a two-pin part is, from its two nets alone.


 And: "I think in my mind I
am constantly referring to and reusing templates."

A template is the shape a part takes on the sheet, decided before it
is placed and by topology only -- what its two nets are: an anchor's
pin, a rail, ground, or another part. The names are the ones in
docs/pin-blocks.md, read off the three hand-drawn reference sheets.
The build holds each name to those sheets: the part's actual
geometry on the sheet must be the shape its template says.

This module decides. It does not place; place.py does that with these
answers instead of its own per-case lists.
"""
from __future__ import annotations

import os
import re

from .model import Circuit, Net, Part, PinRef
from .place import two_pins

# The names. A part gets exactly one.
BYPASS = "bypass"                 # rail to ground: stands under the feed pin, shares its rail symbol
HANG_GND = "hang-to-ground"       # a pin's net to ground: stands down to a ground symbol
HANG_RAIL = "hang-to-rail"        # a pin's net to a rail: stands up to a rail symbol (a pull-up)
SERIES_FLAG = "series-then-flag"  # lies along the pin's row; the net past it leaves the block
SERIES_HANG = "series-then-hang"  # lies along the row; the net past it hangs to a rail or ground
SERIES_COL = "series-hang"        # the whole chain stands in the pin's column, one under the other, to its ground or rail
SERIES_ON = "series-between"      # lies along the row; the net past it reaches another anchor
BRIDGE = "bridge"                 # across two pins of one anchor: lies flat at the pin pair
RAIL_RAIL = "rail-to-rail"        # between two rails: lies flat, both symbols up
LOOSE = "loose"                   # a pin unconnected, or nothing this decides

FORK = "one-above-two-below"      # a series part to a node, two or three legs hanging from it (pinblocks.fork; a hand drawing)
FAN = "connector-fan"             # a connector's pins each straight out to a flag or a symbol

# What a `draw` line in the circuit file may name: the templates, and the
# two shapes the placer draws by topology, so the file can name the precedent
DRAW_NAMES = {BYPASS, HANG_GND, HANG_RAIL, SERIES_FLAG, SERIES_HANG, SERIES_COL, SERIES_ON, BRIDGE, RAIL_RAIL, FORK, FAN}
DRAW_ON_CONNECTOR = {FAN}

# Which way each template lies on the sheet, for the test and the builder.
STANDS = {BYPASS, HANG_GND, HANG_RAIL, SERIES_COL}
LIES = {SERIES_FLAG, SERIES_HANG, SERIES_ON, BRIDGE, RAIL_RAIL}


def kind(net: Net | None) -> str:
    """'gnd', 'vcc', 'sig', or 'none'."""
    from .place import _kind
    if net is None:
        return "none"
    if not net.power:
        return "sig"
    return "gnd" if _kind(net) == "gnd" else "vcc"


def _hangs_down_to(circuit: Circuit, ref: str, num: str, net: Net | None) -> bool:
    """A two-pin passive's pin on a negative rail whose other end is a signal
    node: the part hangs down to the rail as a part to ground does, the
    rail's symbol turned down under it (`place.negative_rail`). A cap from
    ground to the rail is its decoupling, not a hang, and keeps its reading."""
    from .place import negative_rail
    if not negative_rail(net):
        return False
    part = circuit.parts.get(ref)
    if part is None or part.kind != "passive" or len(part.comp.symbol.pins) != 2:
        return False
    other = next((q for q in part.comp.symbol.pins if q.number != num), None)
    far = circuit.net_of(ref, other.number) if other is not None else None
    return far is not None and not far.power


def far_kind(circuit: Circuit, ref: str, num: str) -> str:
    """The kind of a chain's far end, the way the chain stands toward it: the
    net's own, except that a negative rail under a hang is down (`_hangs_down_to`)."""
    net = circuit.net_of(ref, num)
    k = kind(net)
    return "gnd" if k == "vcc" and _hangs_down_to(circuit, ref, num, net) else k


def kind_at(circuit: Circuit, ref: str, num: str, net: Net | None = None) -> str:
    """The kind of the net at this pin: the net's own, except that a part's
    pin on a reference the file faces the other way (`face R5.1 up` on a net
    a `reference VREF down` line stands down) is that way at this pin. A
    reference is the block's quiet node, not a supply or a ground: a PNP's
    emitter hangs up to it where an op amp's input stands down on it
    (expo-2t's Q3 drawn emitter down under a ground-shaped
    symbol was inscrutable)."""
    net = circuit.net_of(ref, num) if net is None else net
    k = kind(net)
    if k == "vcc" and _hangs_down_to(circuit, ref, num, net):
        return "gnd"
    if net is None or not net.power or not getattr(net, "reference", ""):
        return k
    for r in getattr(circuit, "rules", ()) or ():
        if getattr(r, "verb", "") != "face" or r.side not in ("up", "down"):
            continue
        for x in (r.refs or ()):
            fr, fn = (x.split(".") + [""])[:2] if isinstance(x, str) else x
            if fr == ref and fn == num:
                return "vcc" if r.side == "up" else "gnd"
    return k


def anchors_on(circuit: Circuit, net: Net, exclude: str = "") -> list[PinRef]:
    """Pins of ICs and connectors on this net -- the pins a part hangs off.
    No net, no pins: a pin on no net line has none (`sch add` of a part
    to a net a pull had dropped crashed here)."""
    if net is None:
        return []
    return [(r, n) for r, n in net.pins
            if r != exclude and circuit.parts[r].kind in ("ic", "connector")]


def two_nets(circuit: Circuit, part: Part):
    from .place import two_pins
    a, b = two_pins(part, circuit)
    return (a, circuit.net_of(part.ref, a.number)), (b, circuit.net_of(part.ref, b.number))


def flying(circuit: Circuit, ref: str) -> str | None:
    """The chip a two-pin part flies across, or None: each of its two nets holds pins of that
    one chip and of two-pin parts across that chip's pins, and nothing else (a charge pump's
    flying cap, the caps of a pump chained pin to pin, a cap across an input pair). The nets
    alone decide it: no name is read, and a `flag` line on a net changes nothing here
    (docs/pin-blocks.md, Templates: Flying cap)."""
    part = circuit.parts.get(ref)
    if part is None or part.kind != "passive":
        return None

    def across(r: str) -> set:
        """The chips a two-pin part has both its nets on."""
        p = circuit.parts.get(r)
        if p is None or p.kind != "passive":
            return set()
        try:
            (_a, na), (_b, nb) = two_nets(circuit, p)
        except Exception:
            return set()
        if na is None or nb is None or na is nb or na.power or nb.power:
            return set()
        return {a for a, _n in anchors_on(circuit, na)} & {a for a, _n in anchors_on(circuit, nb)}
    for chip in sorted(across(ref)):
        (_a, na), (_b, nb) = two_nets(circuit, part)
        if all(r == chip or chip in across(r) for net in (na, nb) for r, _n in net.pins):
            return chip
    return None


def draw_rules(circuit: Circuit) -> dict[str, tuple[str, PinRef | None, list[str]]]:
    """What the circuit file's `draw` lines say, by ref: (the name, the
    anchor pin, the series parts to it nearest the pin first). A named
    part takes the name over its reading from the nets; under a fork the
    series part nearest the node stands from the pin as series-then-hang
    and the named parts are its legs."""
    out: dict[str, tuple[str, PinRef | None, list[str]]] = {}
    for r in getattr(circuit, "rules", ()) or ():
        if getattr(r, "verb", "") != "draw":
            continue
        from .circuit import _resolve_pin
        rest = r.refs[r.parts:]
        pin = None
        for ref, num in rest:
            if num:
                pin = (ref, _resolve_pin(circuit.parts[ref], num) or num)
                break
        via = [ref for ref, num in rest if not num]
        for i, (ref, _) in enumerate(r.refs[:r.parts]):
            # series-hang names its chain from the pin out: each part is
            # reached through the ones before it (D1 through R2), so the
            # chain is drawn once, from its first part
            before = [x for x, _p in r.refs[:i]] if r.name == SERIES_COL else []
            out[ref] = (r.name, pin, via + before)
        if r.name == FORK and via:
            out[via[-1]] = (SERIES_HANG, pin, via[:-1])
    return out


def bypass_rules(circuit: Circuit) -> dict[str, list[PinRef] | str]:
    """What the circuit file's `bypass` lines say, by cap: the chip pins it
    decouples, or "bulk" for a rail's bulk cap that serves no pin. A cap
    with no line is not here: its rail net cannot say which pin it serves."""
    from .circuit import _resolve_pin
    out: dict[str, list[PinRef] | str] = {}
    for r in getattr(circuit, "rules", ()) or ():
        if getattr(r, "verb", "") != "bypass":
            continue
        cap = r.refs[0][0]
        out[cap] = "bulk" if r.name == "bulk" else \
            [(ref, _resolve_pin(circuit.parts[ref], num) or num) for ref, num in r.refs[1:]]
    return out


def cap_head(circuit: Circuit, ref: str, a, b):
    """The pin of a two-pin part that stands up, to its rail: the end on the
    net of the pins a `bypass` line names (a cap from a rail to another rail:
    the INA326's 0.1 uF from V+ down to V-, a buck-boost's input cap from VIN
    down to VNEG), else the end on a rail."""
    said = bypass_rules(circuit).get(ref)
    if isinstance(said, list) and said:
        pnet = circuit.net_of(*said[0])
        if pnet is not None:
            if circuit.net_of(ref, a.number) is pnet:
                return a
            if circuit.net_of(ref, b.number) is pnet:
                return b
    return a if kind(circuit.net_of(ref, a.number)) == "vcc" else b


def foot_rail(circuit: Circuit, ref: str) -> bool:
    """A declared cap whose foot is a rail, not ground (`cap_head`): its
    foot takes that rail's symbol turned down where a ground would stand."""
    said = bypass_rules(circuit).get(ref)
    if not isinstance(said, list) or not said or ref not in circuit.parts:
        return False
    (a, na), (b, nb) = two_nets(circuit, circuit.parts[ref])
    foot = nb if cap_head(circuit, ref, a, b) is a else na
    return kind(foot) == "vcc"


def pin_to_rail(circuit: Circuit, ref: str) -> bool:
    """A declared cap from a chip's own supply pin on no rail (a VREG pin)
    up to a rail (the LTC6102's VREG to V+): the pin's hang to that rail,
    standing in the first column off the pin (pinblocks' stand_bypass)."""
    said = bypass_rules(circuit).get(ref)
    if not isinstance(said, list) or not said or ref not in circuit.parts \
            or os.environ.get("SCH_BYPASS_PIN_RAIL", "1") == "0":
        return False
    (a, na), (b, nb) = two_nets(circuit, circuit.parts[ref])
    head = cap_head(circuit, ref, a, b)
    hnet, foot = (na, nb) if head is a else (nb, na)
    return kind(hnet) == "sig" and kind(foot) == "vcc" and circuit.net_of(*said[0]) is hnet


def bypass_apart(circuit: Circuit) -> list:
    """The declared caps drawn apart from their pins, in the order of their
    lines: a `bypass` line ending `apart`, or every declared cap of a design
    with a `bypass apart` line whose own line does not end `pin`. Each stands
    in the caps' own row under the tile, its own rail symbol over its own
    ground, and its supply pin carries its rail symbol alone
    (pinblocks._stand_apart, pinrules' bypass-apart). The line keeps its
    pins: the board places the cap by them all the same."""
    every = bool(getattr(circuit, "bypass_apart", False))
    said = []
    for r in getattr(circuit, "rules", ()) or ():
        if getattr(r, "verb", "") != "bypass" or r.name == "bulk" or len(r.refs) < 2:
            continue
        cap = r.refs[0][0]
        if cap in circuit.parts and (r.name == "apart" or (every and r.name != "pin")):
            said.append((r.lineno, cap))
    return list(dict.fromkeys(c for _l, c in sorted(said)))


def housekeeping_cells(circuit: Circuit, refs) -> set:
    """The housekeeping cells among `refs`: each chip no signal leaves (every
    live pin on a rail, or on a net only it and passives hanging off it are
    on, and no flag's), as pinblocks._place_many's housekeeping row reads a
    supply unit or an unused section, and the passives hanging off such a
    chip alone. The row the apart caps run on in (pinblocks._stand_apart,
    pinrules' bypass-apart).

    "Hanging off it alone" is the whole passive network off the chip's live
    pins, followed through the passives to their far ends: it reaches no
    flag and no other chip. A signal amplifier whose output runs through a
    resistor to an output flag is not a cell, though every part on its own
    nets is a passive (ref102-noise-test's U1, ths4521-test-psrr's U1); an
    unused section's bias divider (R6 over R7 into U1B, ada4522-current-shunt)
    hangs off it, though the divider's two parts share a node. A cap whose
    `bypass` line names a cell's pin is the cell's too, at the pin or not
    (max6350-dual-5v's pump outputs C1 and C7, mc78l-tracking-15v's C1).
    SCH_HOUSE_NETWORK=0 reads one net deep, as before."""
    refs = set(refs)
    terminals = set(getattr(circuit, "terminals", None) or {})
    def live(r):
        return [n for q in circuit.parts[r].comp.symbol.pins
                for n in [circuit.net_of(r, q.number)] if n is not None and not n.power]
    def passive(x):
        return x in circuit.parts and circuit.parts[x].kind == "passive"
    if os.environ.get("SCH_HOUSE_NETWORK", "1") == "0":
        chips = set()
        for r in refs:
            part = circuit.parts.get(r)
            if part is None or part.kind != "ic":
                continue
            if all(n.name not in terminals and all(x == r or passive(x) for x, _n in n.pins) for n in live(r)):
                chips.add(r)
        hangs = {r for r in refs if passive(r) and live(r)
                 and all(n.name not in terminals and all(x == r or x in chips for x, _n in n.pins) for n in live(r))
                 and any(x in chips for n in live(r) for x, _n in n.pins)}
        return chips | hangs
    chips, hangs = set(), set()
    for r in refs:
        part = circuit.parts.get(r)
        if part is None or part.kind != "ic":
            continue
        seen, mine, todo, alone = set(), set(), list(live(r)), True
        while todo and alone:
            n = todo.pop()
            if n.name in seen:
                continue
            seen.add(n.name)
            if n.name in terminals:
                alone = False
                break
            for x, _n in n.pins:
                if x == r or x in mine:
                    continue
                if not passive(x):
                    alone = False
                    break
                mine.add(x)
                todo += live(x)
        if alone:
            chips.add(r)
            hangs |= mine
    for cap, pins in bypass_rules(circuit).items():
        if isinstance(pins, list) and any(ref in chips for ref, _n in pins):
            hangs.add(cap)
    return chips | (hangs & refs)


def bypass_beside(circuit: Circuit) -> set:
    """The caps whose `bypass` line ends `beside`: on a side pin another
    line's cap already takes, each stands in the next column out
    (pinblocks._follows)."""
    return {r.refs[0][0] for r in getattr(circuit, "rules", ()) or ()
            if getattr(r, "verb", "") == "bypass" and getattr(r, "side", "") == "beside"}


def bulk_on_a_rail_pin(circuit: Circuit, anchor: str) -> dict:
    """A `bypass CAP bulk` cap whose rail the anchor has a pin on: {cap: that pin's
    number}. Such a cap takes a column on the rail's run beside the declared ones,
    sharing the pin's one symbol, instead of standing in the row above the chip on a
    second symbol of its own -- an island on a net the tile already draws.
    A rail the anchor has no pin
    on (a ferrite's far end, a fuse's output) has no run to stand on and the cap keeps
    the row. Read in the placer (`pinblocks.bypass_columns`) and in the checker
    (`row_caps`), so the two never disagree about which it is."""
    part = circuit.parts.get(anchor)
    if part is None or part.kind not in ("ic", "connector"):
        return {}
    outs = out_rails(circuit)
    out: dict = {}
    for cap, pins in bypass_rules(circuit).items():
        if pins != "bulk" or cap not in circuit.parts:
            continue
        name = rail_name(circuit, cap)
        if name in outs:
            continue                              # an out rail's caps are its filter's
        mine = [q for q in part.comp.symbol.pins
                if (circuit.net_of(anchor, q.number) or Net(name="", pins=[])).name == name]
        if mine and os.environ.get("SCH_BULK_ONE_ANCHOR", "1") != "0":
            # a rail on two anchors' pins (two dual op amps' supply units, both on VDD) is
            # one run for the cap: the first anchor its net line names, the one the placer
            # tees it off. Each anchor took it here, the checker kept the last (U2C) while
            # the placer stood it on the first (U1C), and own-symbol failed the tee
            # (mcp602-ina-three-amp's C3). SCH_BULK_ONE_ANCHOR=0 gives it to each again
            first = _first_anchor(circuit, circuit.net_of(*_rail_pin(circuit, cap)), cap)
            if first is not None and first[0] != anchor and circuit.parts[first[0]].kind == "ic":
                continue
        if len(mine) == 1:
            out[cap] = mine[0].number
        elif len(mine) > 1 and len({q.orientation for q in mine}) == 1 \
                and mine[0].orientation in ("up", "down") \
                and os.environ.get("SCH_BULK_FIRST_END", "1") != "0":
            # a rail on several pins of one end edge (an MCU's VDDs along its top) runs up
            # each pin's column, and the row above the chip is where those columns and
            # their caps' tees stand: the bulk cap tees off the first of them its net line
            # names (the pin `pin_of` reads it from), after that pin's own caps, on its one
            # symbol (stm32l431-power-supply's C2 stood in the row on a VDD symbol of its
            # own, pin 24's tee run through it)
            first = _first_anchor(circuit, circuit.net_of(*_rail_pin(circuit, cap)), cap)
            nums = {q.number for q in mine}
            if first is not None and first[0] == anchor and first[1] in nums:
                out[cap] = first[1]
    return out


def hangs_open(circuit: Circuit, ref: str) -> bool:
    """A two-pin part with one end on a signal net and the other left open
    on purpose (`open R4.2`): it hangs from its node as a part to ground
    does, its open end down with its X where the ground symbol would stand
    (lmc6482-three-opamp-inamp-res11a's R4, one resistor of a matched
    network left open as the maker draws it). SCH_HANG_OPEN=0 off."""
    import os
    part = circuit.parts.get(ref)
    if part is None or part.kind != "passive" or os.environ.get("SCH_HANG_OPEN", "1") == "0":
        return False
    (a, na), (b, nb) = two_nets(circuit, part)
    opens = getattr(circuit, "open_pins", None) or set()
    return ((na is None and (ref, a.number) in opens and nb is not None and kind(nb) == "sig")
            or (nb is None and (ref, b.number) in opens and na is not None and kind(na) == "sig"))


def _rail_pin(circuit: Circuit, cap: str) -> PinRef:
    """The cap's pin on its rail (not its ground)."""
    (a, na), (b, nb) = two_nets(circuit, circuit.parts[cap])
    return (cap, a.number) if kind(na) == "vcc" else (cap, b.number)


def rail_chain(circuit: Circuit, ref: str) -> list[tuple[str, str, str]] | None:
    """The series parts from one supply rail to another that `ref` is one of,
    in order from one end: [(ref, its pin toward the start, its pin toward
    the end)], two parts or more. Every node between two of them is two
    pins, both on the chain, no flag and no anchor; both ends are rails
    (vcc), two different ones. usb-3v3's F1 then D1, from VBUS_C to +5V:
    read one part at a time each hung off no chip or connector, and both
    went to the spare row. None when `ref` is in no such chain."""
    from .place import two_pins
    flagged = {tuple(p) for p in (getattr(circuit, "flag_pins", None) or ())}

    def passive2(r):
        p = circuit.parts.get(r)
        return p is not None and p.kind == "passive" and len(p.comp.symbol.pins) == 2

    def inner(net, r):
        """The part past `net` from `r` when `net` is an inner node, else None."""
        if net is None or net.power or getattr(net, "terminal", False) or len(net.pins) != 2:
            return None
        if any(tuple(p) in flagged for p in net.pins):
            return None
        other = [p for p in net.pins if p[0] != r]
        if len(other) != 1 or not passive2(other[0][0]):
            return None
        return other[0]

    if not passive2(ref):
        return None

    def walk(r, from_pin):
        """From part r entering at from_pin, outward: the parts and the end rail."""
        out = []
        seen = {ref}
        while True:
            a, b = two_pins(circuit.parts[r], circuit)
            far = b if a.number == from_pin else a
            fnet = circuit.net_of(r, far.number)
            out.append((r, from_pin, far.number))
            if fnet is not None and fnet.power:
                return out, fnet
            nxt = inner(fnet, r)
            if nxt is None or nxt[0] in seen:
                return None, None
            seen.add(nxt[0])
            r, from_pin = nxt
    a, b = two_pins(circuit.parts[ref], circuit)
    # walk each way from ref: toward a's side and toward b's side
    na, nb = circuit.net_of(ref, a.number), circuit.net_of(ref, b.number)
    fwd, end_b = walk(ref, a.number)               # ref, then on past b
    if fwd is None:
        return None
    if na is not None and na.power:
        back, end_a = [], na
    else:
        prev = inner(na, ref)
        if prev is None:
            return None
        back, end_a = walk(prev[0], prev[1])          # from the part past a, outward
        if back is None:
            return None
        back = [(r, f, t) for r, t, f in reversed(back)]  # turned to run toward ref
    chain = back + fwd
    if len(chain) < 2 or end_a is end_b or kind(end_a) != "vcc" or kind(end_b) != "vcc":
        return None
    return chain


def template_of(circuit: Circuit, ref: str) -> str:
    """The template this part takes: the file's draw line when it names
    one, else by its two nets."""
    part = circuit.parts[ref]
    if part.kind != "passive":
        return LOOSE
    said = draw_rules(circuit).get(ref)
    if said and said[0] not in (FORK, FAN):
        return said[0]
    (a, na), (b, nb) = two_nets(circuit, part)
    ka, kb = kind_at(circuit, ref, a.number, na), kind_at(circuit, ref, b.number, nb)
    if "none" in (ka, kb):
        return HANG_GND if hangs_open(circuit, ref) else LOOSE
    ks = {ka, kb}
    if ks == {"vcc", "gnd"}:
        return BYPASS
    if ks == {"vcc"} and isinstance(bypass_rules(circuit).get(ref), list) \
            and os.environ.get("SCH_BYPASS_RAIL_FOOT", "1") != "0":
        return BYPASS                   # a pin's decoupling cap down to another rail (`foot_rail`)
    if ks <= {"vcc", "gnd"}:            # vcc-vcc, gnd-gnd
        return RAIL_RAIL
    if ks == {"sig", "gnd"}:
        return HANG_GND
    if ks == {"sig", "vcc"}:
        return RAIL_RAIL if rail_chain(circuit, ref) else HANG_RAIL
    if rail_chain(circuit, ref):
        return RAIL_RAIL                # the middle of a chain from rail to rail
    # both signal: which end is the pin, and what is past the other
    near, far = _near_far(circuit, ref, na, nb)
    if near is None:
        return LOOSE
    if far is None:
        if cross_feedback(circuit, ref) is not None:
            return SERIES_FLAG          # a channel's feedback across the chip: stacked off its input
        return BRIDGE                   # both nets are the same anchor's pins
    past = anchors_on(circuit, far, ref)
    if past:
        return SERIES_ON
    from .place import _chain_end
    if _chain_end(circuit, far, {ref}) in ("gnd", "vcc"):
        return SERIES_HANG
    return SERIES_FLAG


def survey_by_block(circuit: Circuit) -> dict[str, tuple[str, PinRef | None]]:
    """Each part's reading inside its own block, the way the placer reads it
    (blocks.build places each block alone, connected through flags). Read
    over the whole circuit, a resistor whose anchors sit in other blocks is
    `series-between` two pins it is never drawn beside -- the leak channels'
    R48, between J21 and U1 on the client test board. A circuit with
    no block lines is one drawing, and is read whole."""
    if not getattr(circuit, "blocks", None):
        return survey(circuit)
    from . import blocks
    out: dict[str, tuple[str, PinRef | None]] = {}
    for name, refs in blocks.blocks_of(circuit).items():
        sub, _boundary = blocks.sub_circuit(circuit, refs, name)
        out.update({r: v for r, v in survey(sub).items() if r in refs})
    return out


def pin_of(circuit: Circuit, ref: str) -> PinRef | None:
    """The anchor pin this part serves: the pin whose block it belongs
    to. For a part on a rail net (bypass, hang-to-rail) that is the
    anchor's pin on the SIGNAL or FEED side, never the ground."""
    part = circuit.parts[ref]
    if part.kind != "passive":
        return None
    said = draw_rules(circuit).get(ref)
    if said and said[1] is not None:
        return said[1]
    (a, na), (b, nb) = two_nets(circuit, part)
    t = template_of(circuit, ref)
    if t == BYPASS:
        said = bypass_rules(circuit).get(ref)
        if isinstance(said, list) and said:
            return said[0]                      # the first pin written; pinblocks orders a group by row
        feed = na if kind(na) == "vcc" else nb
        return _feeds_hang(circuit, feed, ref) or _first_anchor(circuit, feed, ref)
    if t in (HANG_GND, HANG_RAIL):
        sig = na if kind(na) == "sig" else nb
        return _feeds_hang(circuit, sig, ref) or _outer_conn_pin(circuit, sig, ref, t) \
            or _first_anchor(circuit, sig, ref) or _chain_anchor(circuit, sig, {ref})
    if t == RAIL_RAIL:
        chain = rail_chain(circuit, ref)
        if chain:
            # every part of a chain serves one anchor, the one either end rail of the chain
            # reaches: a connector first, where the rail comes into the block (usb-3v3's F1
            # and D1 are J1's, off its VBUS_C run, not the clamp U2's, a pin on that rail)
            ends = [(chain[0][0], chain[0][1]), (chain[-1][0], chain[-1][2])]
            for r_, n_ in ends:
                conn = [p for p in anchors_on(circuit, circuit.net_of(r_, n_), r_)
                        if circuit.parts[p[0]].kind == "connector"]
                if conn:
                    return conn[0]
            for r_, n_ in ends:
                got = _first_anchor(circuit, circuit.net_of(r_, n_), r_)
                if got:
                    return got
            return None
        return _first_anchor(circuit, na, ref) or _first_anchor(circuit, nb, ref)
    if t == SERIES_FLAG:
        cf = cross_feedback(circuit, ref)
        if cf is not None:
            return cf[0]
    near, _far = _near_far(circuit, ref, na, nb)
    return near


def feeds_pair(circuit: Circuit, net: Net | None):
    """(transistor, its pin, chip, the chip's pin) when `net` is one `transistor_feeds` joins, else None."""
    if net is None or os.environ.get("SCH_Q_JOIN", "1") == "0":
        return None
    on = [(r, x) for r, x in net.pins if circuit.parts[r].kind == "ic"]
    if len(on) != 2:
        return None
    (a, xa), (b, xb) = on
    if not transistor_feeds(circuit, a, b, net.name):
        return None
    return (a, xa, b, xb) if is_transistor(circuit, circuit.parts[a]) else (b, xb, a, xa)


def _feeds_hang(circuit: Circuit, net: Net | None, ref: str) -> PinRef | None:
    """The anchor pin a hang on a transistor-and-chip net serves (`transistor_feeds`): the
    transistor's when the hang's rail is one the transistor's other pins sit on (a pass
    transistor's base resistor up to its emitter's VIN), the chip's otherwise (the regulator's
    input cap to ground). A power net a transistor and a chip are both on gives a bypass cap the
    chip's pin (the regulator's output cap, not the pass transistor's collector)."""
    if net is None or os.environ.get("SCH_Q_JOIN", "1") == "0":
        return None
    part = circuit.parts[ref]
    if net.power:
        ics = [(r, x) for r, x in net.pins if circuit.parts[r].kind == "ic"]
        chips = [p for p in ics if not is_transistor(circuit, circuit.parts[p[0]])]
        if len(chips) == 1 and len(ics) > 1:
            q = next((q for q in circuit.parts[chips[0][0]].comp.symbol.pins if q.number == chips[0][1]), None)
            if q is not None and q.orientation in ("left", "right"):
                return chips[0]
        return None
    fp = feeds_pair(circuit, net)
    if fp is None:
        # a transistor off another's base (`off_base`): the node's hangs are the base's own
        ics = [(r, x) for r, x in net.pins if circuit.parts[r].kind == "ic"]
        if len(ics) == 2:
            ob = off_base(circuit, ics[0][0], ics[1][0], net.name)
            if ob is not None:
                return next(p for p in ics if p[0] == ob[0])
        return None
    t, tx, c, cx = fp
    # the two must be a pair `joined` stands together: a signal net either shares with a third
    # anchor (a current-limit transistor on the pass transistor's base node) makes a web, and
    # the hangs stay where the file's order puts them
    if any(not n.power and ({t, c} & {r for r, _x in n.pins})
           and ({r for r, _x in n.pins if circuit.parts[r].kind in ("ic", "connector")} - {t, c})
           for n in circuit.nets):
        return None
    (_a, na), (_b, nb) = two_nets(circuit, part)
    rail = nb if na is net else na
    t_rails = {circuit.net_of(t, q.number).name for q in circuit.parts[t].comp.symbol.pins
               if circuit.net_of(t, q.number) is not None}
    if rail is not None and rail.name in t_rails:
        return (t, tx)
    return (c, cx)


def via_of(circuit: Circuit, ref: str) -> list[str]:
    """The series parts between this part and the pin it serves, nearest
    the pin first; [] when the part sits on the pin's own net."""
    said = draw_rules(circuit).get(ref)
    if said and (said[2] or said[1] is None or os.environ.get("SCH_DRAW_VIA_NETS", "1") == "0"):
        return list(said[2])
    # a draw line naming a pin the part does not touch, with no `via`, reaches it
    # through what the nets put between them: `draw R3 R1 series-then-flag U1A.2` names
    # R3 on the pin and R1 past it (opa2134-lowpass-30k). Read as on the pin's own net,
    # R1 was checked against the pin's row while it lay on R3's
    pin = said[1] if said else pin_of(circuit, ref)
    if pin is None:
        return []
    (a, na), (b, nb) = two_nets(circuit, circuit.parts[ref])
    nets = [n for n in (na, nb) if n is not None and not n.power]
    if any(any((r, n) == pin for r, n in net.pins) for net in nets):
        return []
    for net in nets:
        path = _path_to(circuit, net, pin, {ref}, 0)
        if path is not None:
            return list(reversed(path))
    return []


def _path_to(circuit: Circuit, net: Net, pin: PinRef, seen: set, depth: int) -> list[str] | None:
    if any((r, n) == pin for r, n in net.pins):
        return []
    if depth > 6:
        return None
    from .place import two_pins
    for r, num in net.pins:
        if r in seen or circuit.parts[r].kind != "passive":
            continue
        a, b = two_pins(circuit.parts[r], circuit)
        other = b if a.number == num else a
        nxt = circuit.net_of(r, other.number)
        if nxt is None or nxt.power:
            continue
        got = _path_to(circuit, nxt, pin, seen | {r}, depth + 1)
        if got is not None:
            return [r] + got
    return None


def _outer_conn_pin(circuit: Circuit, net: Net | None, ref: str, t: str) -> PinRef | None:
    """A series part into a rail off a connector whose net takes several of its pins
    (a Eurorack header's 9 and 10 on +12 V): the run leaves from the group's pin
    furthest from the middle of the connector's pins, so the rails' rows stand as far
    apart as the header allows and the upper row's caps hang clear of the lower row
    (pin-blocks.md, Templates: Series part into a rail). None otherwise."""
    if net is None or os.environ.get("SCH_SERIES_RAIL_COLUMN", "1") == "0" or not is_output_filter(circuit, ref, t, net):
        return None
    pins = anchors_on(circuit, net, ref)
    if len(pins) < 2 or len({r for r, _n in pins}) != 1 or circuit.parts[pins[0][0]].kind != "connector":
        return None
    sym = circuit.parts[pins[0][0]].comp.symbol.pins
    ys = [q.y for q in sym]
    mid = (min(ys) + max(ys)) / 2
    at = {q.number: q for q in sym}
    return max(pins, key=lambda p: abs(at[p[1]].y - mid) if p[1] in at else -1.0)


def _across_sides(circuit: Circuit, ref: str):
    """(anchor, (its pin on one net, its pin on the other)) when this two-pin part runs
    from a pin on a chip's left side to a pin on its right side, each net holding that
    one pin of the chip and both nets signals; None otherwise. An amplifier unit's
    feedback is its own rows' (The op amp's feedback row), not this."""
    part = circuit.parts.get(ref)
    if part is None or part.kind != "passive" or len(part.comp.symbol.pins) != 2:
        return None
    (a, na), (b, nb) = two_nets(circuit, part)
    if na is None or nb is None or na is nb or kind(na) != "sig" or kind(nb) != "sig":
        return None
    on_a = [p for p in anchors_on(circuit, na, ref) if circuit.parts[p[0]].kind == "ic"]
    on_b = [p for p in anchors_on(circuit, nb, ref) if circuit.parts[p[0]].kind == "ic"]
    if len(on_a) != 1 or len(on_b) != 1 or on_a[0][0] != on_b[0][0]:
        return None
    chip = circuit.parts[on_a[0][0]]
    if amp_shape(chip) is not None:
        return None
    side = {q.number: q.orientation for q in chip.comp.symbol.pins}
    if {side.get(on_a[0][1]), side.get(on_b[0][1])} != {"left", "right"}:
        return None
    return chip.ref, (on_a[0], on_b[0])


def cross_feedback(circuit: Circuit, ref: str):
    """(the anchor pin it stands off, the pin across the chip) for a part that is one of
    two or more each across a left pin and a right pin of one chip, no two across the same
    pair: a stereo amplifier's two feedback resistors, each from a channel's inverting
    input on one side to its output on the other (hp-lpa4722's R2 from INL- to OUTL, R4
    from INR- to OUTR). Each is that channel's feedback, drawn as the op amp rows draw one:
    stacked off its input's row beside the input part, one riser off the node, its far
    end the output's flag (`_side.stack_series`); the two stand as one circuit drawn twice,
    mirrored (`cross_twin`). Read as bridges past everything, the first lay past the side
    with a three-bend loop back over its input part and the second past that, too far for
    a wire, as a pair of flags. The pin it stands off is the one whose node carries
    another part (the input part); with none or both, the left one.
    SCH_CROSS_FEEDBACK=0 reads them as bridges again."""
    if os.environ.get("SCH_CROSS_FEEDBACK", "1") == "0":
        return None
    me = _across_sides(circuit, ref)
    if me is None:
        return None
    chip, pair = me
    pairs = {frozenset(pair)}
    for r, p in circuit.parts.items():
        if r == ref or p.kind != "passive":
            continue
        o = _across_sides(circuit, r)
        if o is not None and o[0] == chip:
            if frozenset(o[1]) in pairs:
                return None                      # two across one pair: a ladder, the bridge's own
            pairs.add(frozenset(o[1]))
    if len(pairs) < 2:
        return None

    def fed(pin):
        n = circuit.net_of(*pin)
        return any(r != ref and circuit.parts[r].kind == "passive" for r, _n in n.pins)
    p0, p1 = pair
    f0, f1 = fed(p0), fed(p1)
    if f0 != f1:
        return (p0, p1) if f0 else (p1, p0)
    side = {q.number: q.orientation for q in circuit.parts[chip].comp.symbol.pins}
    return (p0, p1) if side.get(p0[1]) == "left" else (p1, p0)


def _first_anchor(circuit: Circuit, net: Net | None, exclude: str) -> PinRef | None:
    if net is None:
        return None
    pins = anchors_on(circuit, net, exclude)
    ics = [p for p in pins if circuit.parts[p[0]].kind == "ic"]
    return (ics or pins or [None])[0]


def _chain_anchor(circuit: Circuit, net: Net, seen: set, depth: int = 0) -> PinRef | None:
    """Walk a signal net through series parts to the anchor pin it
    hangs off, for a part deep in a chain (expo-rail R13 under R12).
    A pin on no net line hangs off nothing (faders-b: a passive
    with an open pin crashed pin_of here)."""
    if net is None or depth > 6:
        return None
    hit = _first_anchor(circuit, net, "")
    if hit is not None:
        return hit
    from .place import two_pins
    for r, num in net.pins:
        if r in seen or circuit.parts[r].kind != "passive":
            continue
        a, b = two_pins(circuit.parts[r], circuit)
        other = b if a.number == num else a
        nxt = circuit.net_of(r, other.number)
        if nxt is None or nxt.power:
            continue
        got = _chain_anchor(circuit, nxt, seen | {r}, depth + 1)
        if got is not None:
            return got
    return None


def _near_far(circuit: Circuit, ref: str, na: Net, nb: Net):
    """(the anchor pin this part is nearest, the net past it). Both nets
    on one anchor: (that anchor's pin on na, None) -- a bridge. Neither
    net on an anchor: walk the chain from each side; the side that
    reaches an anchor sooner is near."""
    pa, pb = anchors_on(circuit, na, ref), anchors_on(circuit, nb, ref)
    if pa and pb:
        same = {p[0] for p in pa} & {p[0] for p in pb}
        if same:
            return _first_anchor(circuit, na, ref), None
        # between one amplifier's output and another's input, the part is the
        # input's: an output fans out by wire, and what stands at an input is
        # that input's network (signal-loops: the SVF's R4 and R5 lay on the
        # integrators' outputs, each ending in a P1 flag, by pin order alone)
        fa, fb = _first_anchor(circuit, na, ref), _first_anchor(circuit, nb, ref)
        if amp_role(circuit, fa) == "out" and amp_role(circuit, fb) == "in":
            return fb, na
        return fa, nb
    if pa:
        return _first_anchor(circuit, na, ref), nb
    if pb:
        return _first_anchor(circuit, nb, ref), na
    ca, cb = _chain_anchor(circuit, na, {ref}), _chain_anchor(circuit, nb, {ref})
    if ca is not None:
        return ca, nb
    if cb is not None:
        return cb, na
    return None, None


def amp_shape(part: Part):
    """(input pin numbers, the output pin number) of a unit drawn as an
    amplifier: one pin alone on one side, two or more on the opposite side
    (an op amp, an OTA, a comparator; not a transistor, whose base stands
    alone with nothing across from it). None otherwise. Read off the symbol,
    so it needs no part class and no pin types.

    A triangle with a second pin on its output side (an OTA's amplifier
    bias input entering beside the output, LM13700's units A and C) is an
    amplifier too: the output is the pin on the triangle's apex, the
    inputs the pins on its flat side, and the other pin is neither
    (`SCH_APEX_OUTPUT=0` off). A one-in one-out unit standing behind an
    amplifier of its own part (Part.buffer: LM13700's Darlington buffer)
    is an amplifier of one input."""
    if part is None or part.kind != "ic":
        return None
    sym = part.comp.symbol
    by: dict = {}
    for q in sym.pins:
        by.setdefault(q.orientation, []).append(q.number)
    for o, back in (("right", "left"), ("left", "right")):
        if len(by.get(o, ())) == 1 and len(by.get(back, ())) >= 2:
            return set(by[back]), by[o][0]
    if getattr(part, "buffer", False):
        return set(by["left"]), by["right"][0]
    if os.environ.get("SCH_APEX_OUTPUT", "1") != "0":
        apex = _apex(sym)
        if apex is not None:
            (ax, ay), o, back = apex
            outs = [q.number for q in sym.pins if q.orientation == o and abs(q.y - ay) < 1e-6]
            if len(outs) == 1 and len(by.get(back, ())) >= 2:
                return set(by[back]), outs[0]
    return None


def _apex(sym):
    """((x, y) of the apex, the output side, the input side) of a unit
    drawn as a sideways triangle: a closed polyline of three corners, two
    on one x and three grids or more apart (circuit.triangle_units), in a
    unit with no rectangle, and the only one: a whole dual stacked into one
    symbol (lfo's U1) carries a triangle a unit and no one apex. None
    otherwise. Part units, Y down."""
    boxed = {r.owner_part_id for r in sym.rectangles}
    found = []
    for pl in sym.polylines:
        if pl.owner_part_id in boxed:
            continue
        pts = list(dict.fromkeys((round(x, 3), round(y, 3)) for x, y in pl.points))
        if len(pts) != 3 or len({x for x, _ in pts}) != 2:
            continue
        flat = [pt for pt in pts if sum(1 for q in pts if q[0] == pt[0]) == 2]
        tip = [pt for pt in pts if pt not in flat]
        if len(tip) != 1 or len(flat) != 2 or abs(flat[0][1] - flat[1][1]) < 30.0:
            continue
        found.append((tip[0], "right", "left") if tip[0][0] > flat[0][0] else (tip[0], "left", "right"))
    return found[0] if len(found) == 1 else None


def quiet_net(circuit: Circuit, net: Net | None, but: str = "", depth: int = 0) -> bool:
    """A net that carries no signal into a section: a rail, ground, a
    reference, or a node nothing reaches but two-pin parts whose far ends
    are quiet themselves (a bias resistor to VREF, a divider between the
    rails with its cap). `but` is the section asking: its own pins do not
    count. A net with no pin but the section's is not quiet: it leaves the
    block as a flag, and a flag is fed from outside."""
    if net is None:
        return True
    if net.power:
        return True
    # an amplifier's input takes from the net and gives it nothing: only what feeds the net is asked
    rest = [(r, n) for r, n in net.pins if r != but and not (
        amp_shape(circuit.parts.get(r)) is not None and n in amp_shape(circuit.parts[r])[0]
        and circuit.net_of(r, amp_shape(circuit.parts[r])[1]) is not net)]
    if not rest or depth > 2:
        return False
    for r, n in rest:
        p = circuit.parts.get(r)
        shape = amp_shape(p)
        if shape is not None and (n == shape[1] or n in shape[0]):
            # a follower's output is as quiet as what it follows (a buffered VREF)
            others = [circuit.net_of(r, i) for i in shape[0] if circuit.net_of(r, i) not in (None, net)]
            if circuit.net_of(r, shape[1]) is net and any(circuit.net_of(r, i) is net for i in shape[0]) \
                    and others and all(quiet_net(circuit, o, r, depth + 1) for o in others):
                continue
            return False
        if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
            return False
        a, b = two_pins(p, circuit)
        far = circuit.net_of(r, (b if a.number == n else a).number)
        if far is None or far is net or not quiet_net(circuit, far, but, depth + 1):
            return False
    return True


def amp_entry(circuit: Circuit, ref: str) -> str:
    """How the signal enters an amplifier section, read off the netlist
    (the feedback parts lie on the signal row and the
    amplifier hangs below it when the inputs and the feedback meet at one
    input; the row runs through the amplifier when the signal enters the
    other input). One of:

      "row"       the input that carries the feedback is fed from outside
                  and every other input sits on a quiet net: an inverting
                  stage, a summer, an integrator, a transimpedance stage.
      "through"   the input that carries the feedback carries nothing else
                  but hangs to quiet nets, and another input is fed from
                  outside: a non-inverting stage.
      "follower"  the output is tied straight to an input.
      "both"      both are fed from outside (a difference amplifier, a
                  servo), or feedback reaches two inputs (a Howland pump):
                  the side with the feedback keeps the row.
      "open"      no feedback of its own: an OTA, a comparator.
      ""          not an amplifier."""
    part = circuit.parts.get(ref)
    shape = amp_shape(part)
    if shape is None:
        return ""
    ins, o = shape
    out = circuit.net_of(ref, o)
    if out is None or out.power:
        return "open"
    def spans(net: Net) -> list:
        got = []
        for r, n in net.pins:
            p = circuit.parts.get(r)
            if r == ref or p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
                continue
            a, b = two_pins(p, circuit)
            if circuit.net_of(r, (b if a.number == n else a).number) is out:
                got.append(r)
        return got
    live = {n: circuit.net_of(ref, n) for n in sorted(ins) if circuit.net_of(ref, n) is not None}
    if any(net is out for net in live.values()):
        return "follower"
    fb = {n: spans(net) for n, net in live.items() if not net.power and spans(net)}
    if not fb:
        return "open"
    if len(fb) > 1:
        return "both"
    f = next(iter(fb))
    def fed(n: str) -> bool:
        net = live[n]
        if net.power:
            return False
        if n != f:
            return not quiet_net(circuit, net, ref)
        rest = [(r, rn) for r, rn in net.pins if r != ref and r not in fb[f]]
        if not rest:
            return net.name in (getattr(circuit, "terminals", None) or {})      # a transimpedance stage's input: a flag and nothing else
        for r, rn in rest:
            p = circuit.parts.get(r)
            if amp_shape(p) is not None and rn in amp_shape(p)[0]:
                continue                        # another section's input on the node: it takes, it does not feed
            if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
                return True
            a, b = two_pins(p, circuit)
            far = circuit.net_of(r, (b if a.number == rn else a).number)
            if far is not None and not quiet_net(circuit, far, ref):
                return True
        return False
    own, other = fed(f), any(fed(n) for n in live if n != f)
    if other and own:
        return "both"
    return "through" if other else "row"


def loop_input(circuit: Circuit, ref: str) -> str | None:
    """The input pin a follower's tie or a non-inverting stage's feedback
    reaches (`amp_entry` "follower" or "through"): the one the loop or the
    divider stands off. None for any other unit."""
    how = amp_entry(circuit, ref)
    if how not in ("follower", "through"):
        return None
    ins, o = amp_shape(circuit.parts[ref])
    out = circuit.net_of(ref, o)
    for n in sorted(ins):
        net = circuit.net_of(ref, n)
        if net is None or net.power:
            continue
        if how == "follower" and net is out:
            return n
        if how == "through":
            for r, rn in net.pins:
                p = circuit.parts.get(r)
                if r == ref or p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
                    continue
                a, b = two_pins(p, circuit)
                if circuit.net_of(r, (b if a.number == rn else a).number) is out:
                    return n
    return None


def section_key(part: Part):
    """What makes two sections of a path alike: the same part and the same
    unit shape, every pin where the other's is against its output."""
    shape = amp_shape(part)
    if shape is None:
        return None
    o = next(q for q in part.comp.symbol.pins if q.number == shape[1])
    return (part.ident, tuple(sorted((q.orientation, round(q.x - o.x, 2), round(q.y - o.y, 2)) for q in part.comp.symbol.pins)))


def live_terminals(circuit: Circuit, part: Part) -> list:
    """The part's wired pins, pins stacked on one spot under one name counted once (AO4407A's
    SO-8 on Transistor_FET:IRF7404: S on 1-3, D on 5-8). Counted as eight, the P-FET was no
    transistor: it stood as an island off its partner, source down on a turned-down rail.
    `SCH_STACKED_TERMINAL=0` counts every pin."""
    live = [q for q in part.comp.symbol.pins if circuit.net_of(part.ref, q.number) is not None]
    if os.environ.get("SCH_STACKED_TERMINAL", "1") == "0":
        return live
    seen: dict = {}
    for q in live:
        seen.setdefault((q.name, round(q.x, 3), round(q.y, 3), q.orientation), q)
    return list(seen.values())


def pot_by_wiper(circuit: Circuit, part: Part, net, any_ends: bool = False) -> tuple | None:
    """(the wiper, the end on a rail, the other end) of a potentiometer hung by its wiper from
    `net` (a gate held by a pot across a floating supply, every gate-charge test's RV1): a
    three-pin passive whose pin on `net` leaves sideways from between its two ends, which leave
    its body the opposite ways, one end on a power net and the other on neither of the two.
    None otherwise. `any_ends`: (the wiper, one end, the other) whatever nets its ends are on (a pot
    inside a divider, its wiper into an input). `SCH_POT_STAND=0` turns it off."""
    if os.environ.get("SCH_POT_STAND", "1") == "0" or part is None or part.kind != "passive":
        return None
    pins = part.comp.symbol.pins
    if len(pins) != 3 or net is None:
        return None
    wip = [q for q in pins if circuit.net_of(part.ref, q.number) is net]
    if len(wip) != 1:
        return None
    w = wip[0]
    ends = [q for q in pins if q is not w]
    vert = {"up", "down"}
    horiz = {"left", "right"}
    ways = {q.orientation for q in ends}
    if not (ways == vert and w.orientation in horiz or ways == horiz and w.orientation in vert):
        return None
    nets = [circuit.net_of(part.ref, q.number) for q in ends]
    if any(n is None or n is net for n in nets) or nets[0] is nets[1]:
        return None
    if any_ends:
        return w, ends[0], ends[1]
    pw = [q for q, n in zip(ends, nets) if n.power]
    if len(pw) != 1:
        return None
    far = pw[0]
    return w, far, next(q for q in ends if q is not far)


def _three_pins(circuit: Circuit, part: Part):
    """(the side pin, [the two end pins]) of a three-pin part drawn as a transistor, else None."""
    if part is None or part.kind != "ic":
        return None
    live = live_terminals(circuit, part)
    side = [q for q in live if q.orientation in ("left", "right")]
    ends = [q for q in live if q.orientation in ("up", "down")]
    if len(live) != 3 or len(side) != 1 or len(ends) != 2 or side[0].orientation != "left":
        return None
    return side[0], ends


def pair_tail(circuit: Circuit, part: Part):
    """(this transistor's tail pin number, the other transistor's ref, its tail pin number): the end
    pin that shares a signal net with the like end pin of another transistor (a pair's joined
    emitters). The tail is where a pair is fed or tied, never its output. A supply is a tail
    too between the two halves of one dual (expo-rail's Q1A and Q1B, both emitters on VCC): a
    matched dual is bought to be a pair, while two lone transistors on one supply are only
    neighbours. None otherwise."""
    me = _three_pins(circuit, part)
    if me is None:
        return None
    dual = lambda r: bool(part.unit) and circuit.parts[r].unit and circuit.parts[r].base_ref == part.base_ref
    for q in me[1]:
        net = circuit.net_of(part.ref, q.number)
        if net is None:
            continue
        for r, n in net.pins:
            if r == part.ref or (net.power and not dual(r)):
                continue
            other = _three_pins(circuit, circuit.parts.get(r))
            if other is not None and any(o.number == n and o.orientation == q.orientation for o in other[1]):
                return q.number, r, n
    t = tail_through(circuit, part)
    return t[:3] if t is not None else None


def _through_one(circuit: Circuit, ref: str, num: str):
    """(the resistor, its pin on this pin's net, its far pin, the far net) when the pin's net holds
    this pin and one two-pin resistor and nothing else, and the resistor's far net is a signal
    net; else None."""
    net = circuit.net_of(ref, num)
    if net is None or net.power or len(net.pins) != 2:
        return None
    r, n = next(p for p in net.pins if tuple(p) != (ref, num))
    p = circuit.parts.get(r)
    if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2 or not r.upper().startswith("R"):
        return None
    f = next(q.number for q in p.comp.symbol.pins if q.number != n)
    far = circuit.net_of(r, f)
    if far is None or far.power:
        return None
    return r, n, f, far


def tail_through(circuit: Circuit, part: Part):
    """A pair whose tails join through a resistor each (a JFE2140 pair's sources into TAIL through
    R1 and R2, the degeneration): (this transistor's tail pin, the other transistor's ref, its tail
    pin, this tail's resistor, its pin on the tail pin's net, its far pin, the other's resistor, its
    near pin, its far pin, the net the two resistors share), or None. Like end pins, each on a net of
    its own with one resistor, the two resistors' far ends on one signal net. `SCH_PAIR_RES=0`
    turns it off."""
    if os.environ.get("SCH_PAIR_RES", "1") == "0":
        return None
    me = _three_pins(circuit, part)
    if me is None:
        return None
    for q in me[1]:
        mine = _through_one(circuit, part.ref, q.number)
        if mine is None:
            continue
        for r, n in mine[3].pins:
            if r == mine[0]:
                continue
            res = circuit.parts.get(r)
            if res is None or res.kind != "passive" or len(res.comp.symbol.pins) != 2:
                continue
            m = next(x.number for x in res.comp.symbol.pins if x.number != n)
            mnet = circuit.net_of(r, m)
            if mnet is None or mnet.power or len(mnet.pins) != 2:
                continue
            o_ref, o_num = next(p for p in mnet.pins if tuple(p) != (r, m))
            if o_ref == part.ref:
                continue
            other = _three_pins(circuit, circuit.parts.get(o_ref))
            if other is not None and any(o.number == o_num and o.orientation == q.orientation for o in other[1]):
                return q.number, o_ref, o_num, mine[0], mine[1], mine[2], r, m, n, mine[3]
    return None


def across(circuit: Circuit, ref: str):
    """A two-pin part that stands across an anchor's two end pins (a flyback diode across a coil and
    its series resistor): one pin on the net of the anchor's bottom end pin, the other on a supply the
    anchor's top end pin, filed straight over the bottom one, reaches through one two-pin part.
    (the anchor, its bottom pin, its top pin, the part over the top pin, that part's supply pin, this
    part's pin on the bottom net, this part's supply pin) or None. Hung under the bottom pin with a
    supply symbol hooked in beside it, nothing said what it was for (relay-12v-spdt)."""
    part = circuit.parts.get(ref)
    if part is None or part.kind != "passive" or len(part.comp.symbol.pins) != 2:
        return None
    for dn, dv in (part.comp.symbol.pins, part.comp.symbol.pins[::-1]):
        n, v = circuit.net_of(ref, dn.number), circuit.net_of(ref, dv.number)
        if n is None or v is None or n.power or not v.power or kind(v) != "vcc":
            continue
        for a_ref, b_num in n.pins:
            anchor = circuit.parts.get(a_ref)
            if anchor is None or anchor.kind != "ic" or a_ref == ref:
                continue
            bq = next((q for q in anchor.comp.symbol.pins if q.number == b_num), None)
            if bq is None or bq.orientation != "down":
                continue
            for aq in anchor.comp.symbol.pins:
                m = circuit.net_of(a_ref, aq.number)
                if aq.orientation != "up" or abs(aq.x - bq.x) > 1e-6 or m is None or m.power or len(m.pins) != 2:
                    continue
                r_ref, r_m = next((p_ for p_ in m.pins if p_[0] != a_ref), (None, None))
                over = circuit.parts.get(r_ref)
                if over is None or over.kind != "passive" or len(over.comp.symbol.pins) != 2:
                    continue
                r_v = next(q.number for q in over.comp.symbol.pins if q.number != r_m)
                if circuit.net_of(r_ref, r_v) is v:
                    return a_ref, b_num, aq.number, r_ref, r_v, dn.number, dv.number
    return None


def switch_under(circuit: Circuit, ref: str):
    """A transistor that switches the low end of another part's column (a relay coil's driver): its
    output, the end pin on top, shares a net with one other anchor's bottom end pin and with no
    third anchor. (that anchor, its pin, this transistor's output pin, the net's name) or None. The
    transistor stands under the pin it switches, the net one wire between them."""
    part = circuit.parts.get(ref)
    sh = transistor_shape(circuit, part)
    if sh is None:
        # a two-ended sink that is no transistor (an LM334 under a JFET's source): its one top pin
        # on a signal net is what it hangs from
        if part is None or part.kind != "ic" or amp_shape(part) is not None:
            return None
        tops = [q for q in part.comp.symbol.pins if q.orientation == "up" and circuit.net_of(ref, q.number) is not None]
        if len(tops) != 1 or circuit.net_of(ref, tops[0].number).power:
            return None
        sh = (set(), tops[0].number, None)
    out = next((q for q in part.comp.symbol.pins if q.number == sh[1]), None)
    net = circuit.net_of(ref, sh[1])
    if out is None or out.orientation != "up" or net is None or net.power:
        return None
    others = [(r, n) for r, n in net.pins if r != ref and circuit.parts[r].kind in ("ic", "connector")]
    if len(others) != 1:
        return None
    a_ref, a_num = others[0]
    anchor = circuit.parts[a_ref]
    aq = next((q for q in anchor.comp.symbol.pins if q.number == a_num), None)
    if anchor.kind != "ic" or aq is None or aq.orientation != "down" or amp_shape(anchor) is not None:
        return None
    if os.environ.get("SCH_CASCODE", "1") == "0" and transistor_shape(circuit, anchor) is not None:
        return None
    # a transistor over it (a cascode: the upper device's source on the lower one's drain) is
    # a column like a coil's: the lower stands under the upper's bottom pin, one wire up
    return a_ref, a_num, sh[1], net.name


def loop_through(circuit: Circuit, pin, src) -> bool:
    """The return from `src` into `pin` is that amplifier's own negative feedback, closed through the
    transistor it drives: `pin` is an input of an amplifier whose output goes to one transistor's base
    (or gate) and nowhere else, and `src` is an end pin of that transistor. The pair is one inverting
    stage whose output is the transistor's end, so the return's row is the stage's signal row: the
    input's own entry lies on it, in line with the feedback part, and the amplifier hangs below.
"""
    amp = circuit.parts.get(pin[0])
    sh = amp_shape(amp)
    if sh is None or pin[1] not in sh[0]:
        return False
    out = circuit.net_of(pin[0], sh[1])
    tp = _three_pins(circuit, circuit.parts.get(src[0]))
    if out is None or out.power or tp is None or src[1] not in [q.number for q in tp[1]]:
        return False
    return {tuple(p_) for p_ in out.pins} == {(pin[0], sh[1]), (src[0], tp[0].number)}


def pairs(circuit: Circuit) -> list:
    """[(A, A's tail pin, B, B's tail pin, the net)]: two transistors joined at their tails, A the
    first of the two in the file. Each transistor is in one pair at most."""
    out, seen = [], set()
    for ref, part in circuit.parts.items():
        t = pair_tail(circuit, part)
        if t is None or ref in seen or t[1] in seen:
            continue
        seen |= {ref, t[1]}
        out.append((ref, t[0], t[1], t[2], circuit.net_of(ref, t[0]).name))
    return out


def servo(circuit: Circuit, ref: str):
    """The amplifier that servoes a transistor: the transistor's output is on an input of
    the amplifier, and the amplifier's output comes back, directly or through one two-pin part, to
    the one other pin of the transistor that is not resting on a quiet net (`quiet_net`): its tail
    when the base rests (expo-single-supply's reference PNP, its emitters driven), or its base when
    the tail rests (expo-rail's, its emitter on the supply and its base driven). Either way the
    loop is one figure: transistor in, amplifier, back to the transistor. (the amplifier's ref, its
    input pin number, the net at the transistor's output, the part on the way back or None, that
    part's pin on the amplifier's output net, the amplifier's output net, the transistor's pin the
    loop comes back to) or None."""
    part = circuit.parts.get(ref)
    sh = transistor_shape(circuit, part)
    if sh is None or amp_shape(part) is not None:
        return None
    base = next(iter(sh[0]))
    out_net = circuit.net_of(ref, sh[1])
    if out_net is None or out_net.power:
        return None
    rests = lambda num: quiet_net(circuit, circuit.net_of(ref, num))
    driven = [num for num, other in ((sh[2], base), (base, sh[2]))
              if circuit.net_of(ref, num) is not None and not circuit.net_of(ref, num).power and rests(other)]
    if len(driven) != 1:
        return None
    to, to_net = driven[0], circuit.net_of(ref, driven[0])
    for r, n in out_net.pins:
        amp = amp_shape(circuit.parts.get(r))
        if amp is None or n not in amp[0]:
            continue
        back = circuit.net_of(r, amp[1])
        if back is None or back.power:
            continue
        if back is to_net:
            return r, n, out_net.name, None, None, back.name, to
        for x, xn in back.pins:
            px = circuit.parts.get(x)
            if px is None or px.kind != "passive" or len(px.comp.symbol.pins) != 2:
                continue
            a_, b_ = two_pins(px, circuit)
            far = (b_ if a_.number == xn else a_).number
            if circuit.net_of(x, far) is to_net:
                return r, n, out_net.name, x, xn, back.name, to
    return None


def transistor_shape(circuit: Circuit, part: Part):
    """(input pin numbers, the output pin number, the other end pin) of a
    three-pin part drawn as a transistor: one pin on its left (the base,
    the gate), one at each end. The output is the end pin that is not on a
    rail and, of two such, the one that does not hang to a rail (a
    follower's emitter with its collector on the supply; a current source's
    collector with its emitter resistor to the rail). None otherwise."""
    if part is None or part.kind != "ic":
        return None
    live = live_terminals(circuit, part)
    side = [q for q in live if q.orientation in ("left", "right")]
    ends = [q for q in live if q.orientation in ("up", "down")]
    if len(live) != 3 or len(side) != 1 or len(ends) != 2 or side[0].orientation != "left":
        return None
    cand = [q for q in ends if not circuit.net_of(part.ref, q.number).power]
    if len(cand) == 2:
        # one of a pair: the tail the two share is not the output (expo-single-supply's PNPs)
        tail = pair_tail(circuit, part)
        if tail is not None:
            cand = [q for q in cand if q.number != tail[0]]
    if len(cand) == 2:
        both = cand
        cand = [q for q in cand if not (hangs_to(circuit, part.ref, q.number, "vcc") or hangs_to(circuit, part.ref, q.number, "gnd"))]
        if not cand and os.environ.get("SCH_STAGE_OUT", "1") != "0":
            # a common-source stage, its drain hung to the rail and its source to ground through
            # their resistors (jfe150-typical's R3 and R4): the output is the end that feeds an
            # amplifier's input, on its pin or through one two-pin part
            cand = [q for q in both if _feeds_an_input(circuit, part.ref, q.number)]
    if len(cand) != 1:
        return None
    other = next(q for q in ends if q is not cand[0])
    return {side[0].number}, cand[0].number, other.number


def _feeds_an_input(circuit: Circuit, ref: str, num: str) -> bool:
    """The pin's net reaches another part's amplifier input, on the net or through one two-pin
    part to it (a drain through its coupling cap into the op amp's summing node)."""
    net = circuit.net_of(ref, num)
    if net is None or net.power:
        return False
    def an_input(n) -> bool:
        for r, x in n.pins:
            if r == ref:
                continue
            a = amp_shape(circuit.parts[r])
            if a is not None and x in a[0]:
                return True
        return False
    if an_input(net):
        return True
    for r, x in net.pins:
        p = circuit.parts[r]
        if r == ref or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
            continue
        a_, b_ = two_pins(p, circuit)
        far = circuit.net_of(r, (b_ if a_.number == x else a_).number)
        if far is not None and not far.power and an_input(far):
            return True
    return False


def section_shape(circuit: Circuit, part: Part):
    """(input pin numbers, the output pin number) of a section of a signal
    path: an amplifier's shape, or beside it a transistor's."""
    a = amp_shape(part)
    if a is not None:
        return a
    t = transistor_shape(circuit, part)
    return (t[0], t[1]) if t is not None else None


def follower_out(circuit: Circuit, ref: str, num: str):
    """The output pin a follower's input is looped to, or None: the part is a three-pin amplifier unit
    (two inputs, one output: an op amp's section, not a regulator, not a transistor), `num` is one of
    its inputs, and that input's net is a power net its own output is on too (a buffer that makes its
    rail). The placer loops the input to the output (pinblocks._follower_loop) and the checker asks no
    symbol of it: one test, read in both places.

    The unit that carries its supply pins is the same amplifier (a single op amp; the section of a
    quad the package's supply stands on): two inputs, the output, and every other pin standing up or
    down on a rail of its own. Three pins only, the reference buffer of a state-variable filter drew a
    VREF symbol on its input and another on its output and no loop (`SCH_FOLLOWER_SUPPLY=0`)."""
    part = circuit.parts.get(ref)
    if part is None or part.kind != "ic":
        return None
    shape = amp_shape(part)
    if shape is None or num not in shape[0]:
        return None
    n = circuit.net_of(ref, num)
    if n is None or not n.power or circuit.net_of(ref, shape[1]) is not n:
        return None
    if len(part.comp.symbol.pins) != 3:
        if len(shape[0]) != 2 or os.environ.get("SCH_FOLLOWER_SUPPLY", "1") == "0":
            return None
        for q in part.comp.symbol.pins:
            if q.number in shape[0] or q.number == shape[1]:
                continue
            m = circuit.net_of(ref, q.number)
            if q.orientation not in ("up", "down") or m is None or not m.power or m is n:
                return None
    return shape[1]


def amp_role(circuit: Circuit, pin: PinRef | None) -> str:
    """'in', 'out' or '' for a pin of an amplifier-shaped unit."""
    if pin is None:
        return ""
    shape = section_shape(circuit, circuit.parts.get(pin[0]))
    if shape is None:
        return ""
    return "out" if pin[1] == shape[1] else "in" if pin[1] in shape[0] else ""


def signal_path(circuit: Circuit, survey, owner: dict) -> list:
    """Every link of every signal path of the block, as one list (`signal_paths` keeps them apart)."""
    return [l for p in signal_paths(circuit, survey, owner) for l in p]


def _from_output(circuit: Circuit, ref: str, near: Net, but: str) -> bool:
    """A two-pin part on a node whose far end is on the output of an amplifier other than `but`
    (`near` is the net the asking link comes in on: a part on it is no return)."""
    p = circuit.parts.get(ref)
    if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
        return False
    nets = [circuit.net_of(ref, q.number) for q in p.comp.symbol.pins]
    if near in nets:
        return False
    return any(n is not None and not n.power and any(r != but and amp_shape(circuit.parts[r]) is not None
                                                   and amp_role(circuit, (r, x)) == "out" for r, x in n.pins)
               for n in nets)


def signal_paths(circuit: Circuit, survey, owner: dict) -> list:
    """The forward path through a block's amplifier sections, from the
    netlist: [(A, A's output pin, B, B's input pin, S, S's far pin number,
    the net at A's output)]. A link is A's output on B's input, directly or
    through one series part S lying on B's input row. The path starts at the
    section an `in` terminal reaches (else the one nothing drives), follows
    links to sections not yet on it, and takes one way on at a fan-out; a
    link back to a section already on the path is feedback and is not here."""
    amps = {r: section_shape(circuit, p) for r, p in circuit.parts.items()}
    amps = {r: v for r, v in amps.items() if v}
    if len(amps) < 2:
        return []
    links: dict = {}
    for a, (_ins, o) in amps.items():
        net = circuit.net_of(a, o)
        if net is None or net.power:
            continue
        def own(net_, but=()) -> bool:
            """Nothing on this net but the section's own: its pin, its feedback parts, its hangs to a
            rail. A link into or out of a transistor is taken only off such a net: where the net also
            feeds a third part through a series part (expo-rail's VB1, on to R13 and R2) the sections
            are tied by more than a line: no link, and the servo's drive comes back as returns."""
            for r_, n_ in net_.pins:
                if r_ == a or r_ in but:
                    continue
                p_ = circuit.parts[r_]
                if p_.kind != "passive" or len(p_.comp.symbol.pins) != 2:
                    return False
                a_, b_ = two_pins(p_, circuit)
                far_ = circuit.net_of(r_, (b_ if a_.number == n_ else a_).number)
                if far_ is None or not (far_.power or any(x[0] == a for x in far_.pins)):
                    return False
            return True
        for r, n in net.pins:
            part = circuit.parts[r]
            if r != a and r in amps and n in amps[r][0]:
                if (amp_shape(circuit.parts[a]) is None or amp_shape(part) is None) and not own(net, but={r}):
                    continue
                links.setdefault(a, []).append((a, (a, o), r, (r, n), None, None, net.name))
            elif part.kind == "passive" and r in survey:
                t, pin = survey[r]
                if t not in (SERIES_ON, SERIES_FLAG) or pin is None or pin[0] == a or amp_role(circuit, pin) != "in":
                    continue
                if owner.get(r) != pin[0] or via_of(circuit, r):
                    continue
                # the only part lying on that input's row: a second is a stack, and the stack's are flags.
                # Into a transistor's base a second part from another amplifier's output is that
                # amplifier's return, not a rival (expo-rail's R13, from the servo's output into the
                # partner's base beside R12 from the summer): a base has one input, and what else comes
                # to it comes back from further along
                # A series part whose far net only hangs to a rail (the peak detector's R1 and C1 off
                # the hold node) is a load on the node, not a second way in: it stands in a column off
                # the row and leaves the row to the link (`SCH_LINK_PAST_HANG=0` off)
                base = amp_shape(circuit.parts[pin[0]]) is None
                past_hang = os.environ.get("SCH_LINK_PAST_HANG", "1") != "0"
                rivals = [x for x, (tx, px) in survey.items() if x != r and px == pin
                          and tx in (SERIES_ON, SERIES_FLAG, SERIES_HANG, SERIES_COL) and not via_of(circuit, x)
                          and not (past_hang and tx == SERIES_HANG)
                          and not (base and _from_output(circuit, x, net, a))]
                if rivals:
                    continue
                if (amp_shape(circuit.parts[a]) is None or amp_shape(circuit.parts[pin[0]]) is None) and not own(net, but={r}):
                    continue
                links.setdefault(a, []).append((a, (a, o), pin[0], pin, r, n, net.name))
    if not links:
        return []
    terms = getattr(circuit, "terminals", None) or {}
    starts = []
    for name, (d, _c) in terms.items():
        net = next((n for n in circuit.nets if n.name == name), None)
        if d != "in" or net is None or net.power:
            continue
        for r, n in net.pins:
            if r in amps and n in amps[r][0]:
                starts.append(r)
            elif r in survey and survey[r][1] is not None and amp_role(circuit, survey[r][1]) == "in":
                starts.append(survey[r][1][0])
    driven = {l[2] for ls in links.values() for l in ls}
    fed = list(starts)
    starts += [a for a in amps if a not in driven] + list(amps)
    # a path starts at an amplifier; a transistor joins one only where a link enters its base
    # (svf-bjt's tuning transistors pass the signal collector to emitter: their base is a control),
    # or where the block's input comes into its gate and its output drives an amplifier
    # (jfe150-typical's JFET stage ahead of the op amp: a section reached through a transistor)
    lead = lambda a: a in fed and a in links and any(amp_shape(circuit.parts[l[2]]) is not None for l in links[a]) \
        and os.environ.get("SCH_STAGE_LEAD", "1") != "0"
    starts = [a for a in starts if amp_shape(circuit.parts[a]) is not None or lead(a)]
    paths, seen, taken = [], set(), set()
    # a section the block's input feeds that leads nowhere (the load cell's U1A, fed by V1, its
    # output the block's) is held open: a path from another section the block's input feeds may
    # end in it (U1B, fed by V2, into U1A through R1). A section nothing outside feeds (a
    # reference's buffer) does not take it (`SCH_EMPTY_START=0` off)
    hollow = set()
    held = os.environ.get("SCH_EMPTY_START", "1") != "0"
    for a in starts:
        path, a0, fresh = [], a, a not in seen
        while a in links and a not in seen:
            seen.add(a)
            nxt = next((l for l in links[a] if (l[2] not in seen or (l[2] in hollow and a0 in fed))
                        and l[2] not in taken), None)
            if nxt is None:
                break
            path.append(nxt)
            taken.add(nxt[2])
            hollow.discard(nxt[2])
            a = nxt[2]
        if not path and fresh and held and a0 in fed:
            hollow.add(a0)
        seen.add(a)
        # a path runs through an amplifier: a row of transistors alone stays as it was drawn
        if path and any(amp_shape(circuit.parts[x]) is not None for l in path for x in (l[0], l[2])):
            paths.append(path)
    first = list(circuit.parts)
    paths.sort(key=lambda p: first.index(p[0][0]))
    return paths


_POLARITY: dict = {}


_PARAM_KIND: dict = {}


def filed_kind(part: Part) -> str:
    """The filed part's own word for what it is (part.json `params.kind`: 'potentiometer', ...), '' when none."""
    key = (part.ident or "").upper()
    if key not in _PARAM_KIND:
        got = ""
        try:
            import json
            from .library import _index
            path = _index().get(key)
            if path is not None:
                got = str((json.loads(path.read_text()).get("params") or {}).get("kind") or "").lower()
        except Exception:
            got = ""
        _PARAM_KIND[key] = got
    return _PARAM_KIND[key]


def polarity(part: Part) -> str:
    """'pnp', 'npn', 'p', 'n' or '' from the filed part's params (part.json `params.polarity` or `.channel`)."""
    key = (part.ident or "").upper()
    if key not in _POLARITY:
        got = ""
        try:
            import json
            from .library import _index
            path = _index().get(key)
            if path is not None:
                pr = json.loads(path.read_text()).get("params") or {}
                got = str(pr.get("polarity") or pr.get("channel") or "").lower()
        except Exception:
            got = ""
        _POLARITY[key] = got
    return _POLARITY[key]


def hangs_to(circuit: Circuit, ref: str, num: str, k: str, real: bool = False) -> bool:
    """A two-pin part hangs from this pin's net to a rail of kind k ('vcc' or 'gnd'). `real`: to a
    supply or ground itself, never a reference drawn that way."""
    net = circuit.net_of(ref, num)
    if net is None or net.power:
        return False
    for r, rn in net.pins:
        p = circuit.parts.get(r)
        if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
            continue
        a, b = two_pins(p, circuit)
        fpin = (b if a.number == rn else a).number
        far = circuit.net_of(r, fpin)
        if far is not None and far.power and kind_at(circuit, r, fpin, far) == k and not (real and getattr(far, "reference", "")):
            return True
    return False


def made_rails(circuit: Circuit, any_rail: bool = False) -> dict:
    """The rails a divider makes on the sheet: a reference net (a `reference`
    line: a power symbol's name) that is also the mid node between one
    two-pin part up to a supply and one or more two-pin parts down to
    ground (the VCA's VRA: R6 from VCC, R7 and C2 to ground). {net: {"up":
    (ref, rail pin, node pin), "down": [(ref, node pin, ground pin), ...]}}."""
    out: dict = {}
    for n in circuit.nets:
        ref = getattr(n, "reference", "")
        if not n.power or not (ref or (any_rail and kind(n) != "gnd")):
            continue                    # any_rail: a plain supply net too (made_block: an RC off a supply is the same column)
        ups, downs, ties = [], [], {}
        for r, rn in n.pins:
            p = circuit.parts.get(r)
            if p is None or p.kind != "passive":
                continue
            if len(p.comp.symbol.pins) != 2:
                # a part of more pins on two nets only, the node and ground, with one ground pin and a
                # node pin at its other end: it hangs like a two-pin part, its other node pins tied to
                # the node (a 431 with its reference on its cathode: a shunt regulator)
                t = _tied_hang(circuit, p, n)
                if t and t[0] == rn:
                    downs.append((r, t[0], t[1]))
                    ties[r] = t[2]
                continue
            a, b = two_pins(p, circuit)
            o = b.number if a.number == rn else a.number
            far = circuit.net_of(r, o)
            if far is None or not far.power or far is n:
                continue
            if getattr(far, "reference", ""):
                # a reference feeding the node is its supply when the made rail is the whole tile (a
                # quiet copy of a reference: VRS from VREF through a resistor, a capacitor to ground),
                # whichever way that reference points; inside an amplifier's tile it is as it was
                if any_rail:
                    ups.append((r, o, rn))
                continue
            if kind(far) == "vcc":
                ups.append((r, o, rn))
            elif kind(far) == "gnd":
                downs.append((r, rn, o))
        if len(ups) == 1 and downs:
            # a tied part stands first, under the part up: its tie rises on the far side and the rail's
            # symbol leaves past the last column
            out[n.name] = {"up": ups[0], "down": sorted(downs, key=lambda d: (d[0] not in ties, d[0][:1].upper() != "R", d[0])),
                           "ties": {r: v for r, v in ties.items()}}
    return out


_OPPOSITE = {"up": "down", "down": "up", "left": "right", "right": "left"}


def _tied_hang(circuit: Circuit, part: Part, node: Net):
    """(node pin, ground pin, [the other node pins]) for a part of three or
    more pins that sits on two nets, `node` and ground, with one ground pin
    and a node pin pointing the opposite way; None otherwise."""
    pins = part.comp.symbol.pins
    nets = {q.number: circuit.net_of(part.ref, q.number) for q in pins}
    if any(v is None for v in nets.values()):
        return None
    others = {v.name: v for v in nets.values() if v is not node}
    if len(others) != 1:
        return None
    far = next(iter(others.values()))
    if not far.power or kind(far) != "gnd":
        return None
    gnd = [q for q in pins if nets[q.number] is far]
    mine = [q for q in pins if nets[q.number] is node]
    if len(gnd) != 1:
        return None
    top = next((q for q in mine if q.orientation == _OPPOSITE.get(gnd[0].orientation)), None)
    if top is None:
        return None
    return top.number, gnd[0].number, [q.number for q in mine if q is not top]


def branches(circuit: Circuit, path: list, taken=()) -> list:
    """The branches off a signal path: a unit that is not on the path, taps
    the net of one of the path's outputs with one pin on its left, and has
    no other pin on a net the path's sections are on, so it drives nothing
    back (the VCO's Darlington buffers on TRI and SQ). [{unit, pin, src,
    net}]. It is drawn off the line, wired from a tee on that net."""
    if not path:
        return []
    order = [path[0][0]] + [l[2] for l in path]
    on = set(order)
    outs = {(s_, section_shape(circuit, circuit.parts[s_])[1]) for s_ in order}
    out = []
    for b, part in circuit.parts.items():
        if part.kind != "ic" or b in on or b in taken:
            continue
        hits, back = [], False
        for q in part.comp.symbol.pins:
            n = circuit.net_of(b, q.number)
            if n is None or n.power:
                continue
            srcs = [tuple(p) for p in n.pins if tuple(p) in outs]
            if srcs:
                hits.append((q, srcs[0], n))
            elif any(p[0] in on for p in n.pins):
                back = True
        if len(hits) == 1 and not back and hits[0][0].orientation == "left":
            out.append({"unit": b, "pin": (b, hits[0][0].number), "src": hits[0][1], "net": hits[0][2].name})
    return out


def flag_shape(circuit: Circuit, net_name: str, pin: PinRef | None, flagged=None) -> str:
    """The shape of a net's flag at the end `pin` owns: "input", "output",
    "bidirectional" or "passive". The shape follows the signal at that end:
    where a driver of the net stands on the sheet (an amplifier's
    output, a pin filed as an output; never a pin filed as an input, though
    its box reads as an amplifier's), the flag on the driver reads output
    and a flag on any other pin of the net reads input, whatever the net's
    `flag` line says of the block as a whole. `flagged`, the pins of the net
    that carry a flag on the sheet: where no driver is among them, the flags
    are the net's way out of the block, not a pair's receiving end, and the
    `flag` line gives the shape (a pull-up's end flagged, the chip's output
    wired). With no driver on the sheet the `flag` line gives it; with
    neither it is a plain box."""
    terms = getattr(circuit, "terminals", None) or {}
    said = {"in": "input", "out": "output", "inout": "bidirectional"}.get(terms.get(net_name, ("", ""))[0], "passive")
    if said == "bidirectional":
        return said
    net = next((n for n in circuit.nets if n.name == net_name), None)
    if net is None:
        return said
    def drives(p) -> bool:
        part = circuit.parts.get(p[0])
        if part is None or part.kind != "ic":
            return False
        q = next((q for q in part.comp.symbol.pins if q.number == p[1]), None)
        if os.environ.get("SCH_FLAG_FILED_IN", "1") != "0" and (
                getattr(q, "kicad_type", None) in ("input", "power_in")
                or getattr(q, "electrical_type", "") == "input"):
            return False
        return amp_role(circuit, tuple(p)) == "out" or getattr(q, "electrical_type", "") == "output"
    drivers = [tuple(p) for p in net.pins if drives(p)]
    if not drivers or pin is None:
        return said
    if tuple(pin) in drivers:
        return "output"
    if flagged is not None and said != "passive" and os.environ.get("SCH_FLAG_WAY_OUT", "1") != "0" \
            and not ({tuple(p) for p in flagged} & set(drivers)):
        return said
    return "input"


def beyond(circuit: Circuit, path: list) -> list:
    """What stands beside a path's last section and so further along it: the other half of
    the pair that section is in, and the amplifier servoing a transistor among them, in that order.
    The placer stands them there (`pinblocks._place_many`, `beside`); returns may come back from them."""
    if not path:
        return []
    got = [path[-1][2]]
    on = {path[0][0]} | {l[2] for l in path}
    grew = True
    while grew:
        grew = False
        for a, _at, b, _bt, _n in pairs(circuit):
            for x, y in ((a, b), (b, a)):
                if x in got and y not in got and y not in on:
                    got.append(y); grew = True
        for t in list(got):
            sv = servo(circuit, t)
            if sv is not None and sv[0] not in got and sv[0] not in on:
                got.append(sv[0]); grew = True
    return got[1:]


def return_chains(circuit: Circuit, path: list, skip=(), more=()) -> list:
    """The returns of a signal path: each a chain of series parts from an
    input of a section on the path back to the output of that section or a
    later one. [{dest, pin, parts: [(ref, near, far)], nodes: [{net, hangs:
    [(ref, node pin, rail pin)], flag}], src, net}], the parts from the
    input out, a node after every part but the last (what hangs from the
    net between two parts to a rail, and whether that net is the block's
    terminal). `skip` is the parts that are not a return whatever they
    reach: a unit's own feedback network, the path's link parts, a one-wire
    net's part. A chain that forks, meets a chip that is not its source, or
    comes from a section before its input is not here: it stays as it was. `more`: the units that
    stand beside the path's end (a pair's other half, the amplifier servoing it), further along it."""
    if not path:
        return []
    order = [path[0][0]] + [l[2] for l in path] + [m for m in more if section_shape(circuit, circuit.parts[m])]
    idx = {s: i for i, s in enumerate(order)}
    terms = getattr(circuit, "terminals", None) or {}
    skip = set(skip) | {l[4] for l in path if l[4]}
    def two(r):
        p = circuit.parts.get(r)
        return p is not None and p.kind == "passive" and len(p.comp.symbol.pins) == 2
    def other(r, num):
        a, b = two_pins(circuit.parts[r], circuit)
        return b.number if a.number == num else a.number
    out, used = [], set()
    for dest in order:
        shape = section_shape(circuit, circuit.parts[dest])
        for num in sorted(shape[0]):
            n0 = circuit.net_of(dest, num)
            if n0 is None or n0.power:
                continue
            # a return with no part on it: the input's own net is the output of its section or a later one
            bare = [tuple(p) for p in n0.pins if p[0] in idx and amp_role(circuit, p) == "out" and idx[p[0]] >= idx[dest]]
            if bare:
                out.append({"dest": dest, "pin": (dest, num), "parts": [], "nodes": [], "src": bare[0], "net": n0.name})
                continue
            for r, rn in n0.pins:
                if not two(r) or r in skip or r in used:
                    continue
                parts, nodes, cur_ref, cur_near = [], [], r, rn
                ok = False
                for _ in range(5):
                    far = other(cur_ref, cur_near)
                    net = circuit.net_of(cur_ref, far)
                    if net is None or net.power:
                        break
                    parts.append((cur_ref, cur_near, far))
                    # ... or a transistor's other end pin (its emitter, when the collector is the output):
                    # the servo's feedback comes back from there
                    srcs = [p for p in net.pins if p[0] in idx and (amp_role(circuit, p) == "out" or (
                        transistor_shape(circuit, circuit.parts[p[0]]) is not None and amp_shape(circuit.parts[p[0]]) is None
                        and transistor_shape(circuit, circuit.parts[p[0]])[2] == p[1]))]
                    if srcs:
                        ok = idx[srcs[0][0]] >= idx[dest]
                        src = tuple(srcs[0])
                        break
                    if any(circuit.parts[x].kind != "passive" or not two(x) for x, _n in net.pins):
                        break
                    rest = [(x, xn) for x, xn in net.pins if x != cur_ref]
                    hangs = [(x, xn, other(x, xn)) for x, xn in rest
                             if circuit.net_of(x, other(x, xn)) is not None and circuit.net_of(x, other(x, xn)).power]
                    onward = [(x, xn) for x, xn in rest if (x, xn, other(x, xn)) not in hangs]
                    if len(onward) != 1 or onward[0][0] in skip or any(onward[0][0] == p[0] for p in parts):
                        break
                    nodes.append({"net": net.name, "hangs": hangs, "flag": net.name in terms})
                    cur_ref, cur_near = onward[0]
                if not ok:
                    continue
                refs = {p[0] for p in parts} | {h[0] for nd in nodes for h in nd["hangs"]}
                if refs & used:
                    continue
                used |= refs
                out.append({"dest": dest, "pin": (dest, num), "parts": parts, "nodes": nodes, "src": src,
                            "net": circuit.net_of(*src).name})
    return out


def returns(circuit: Circuit, survey, anchor: str, forward=()) -> set:
    """The feedback parts at an amplifier's inputs: on an input that carries
    two or more series parts, each one whose far end is some amplifier's
    output and that is not a signal-path link. They come back from further
    along the path, so none of them takes the input's row: they stack off
    it (the SVF's R4 and R5 on U1A's + input)."""
    out: set = set()
    shape = amp_shape(circuit.parts.get(anchor))
    if shape is None:
        return out
    by_pin: dict = {}
    for r, (t, pin) in survey.items():
        if pin is not None and pin[0] == anchor and pin[1] in shape[0] \
                and t in (SERIES_ON, SERIES_FLAG) and not via_of(circuit, r):
            by_pin.setdefault(pin, []).append(r)
    for pin, refs in by_pin.items():
        if len(refs) < 2:
            continue
        near = circuit.net_of(*pin)
        for r in refs:
            if r in forward:
                continue
            (a, na), (b, nb) = two_nets(circuit, circuit.parts[r])
            far = nb if na is near else na
            if far is not None and any(amp_role(circuit, p) == "out" for p in far.pins):
                out.add(r)
    return out


def survey(circuit: Circuit) -> dict[str, tuple[str, PinRef | None]]:
    """Every passive: (template, the anchor pin it serves)."""
    return {ref: (template_of(circuit, ref), pin_of(circuit, ref))
            for ref, p in circuit.parts.items() if p.kind == "passive"}


# --- what a part is, read off the netlist: shared by the placer and the checker -------------
# Moved here from pinblocks so pinrules reads the same classification without
# importing the placer: clamps by shape, the rails a block makes, the output
# filter's inductor, a part's rail, the face lines, a chain out to a rail, and
# the one-wire rule. Where a part stands is the placer's; what it is
# is decided once, here.

def clamps(circuit: Circuit) -> dict[str, tuple[str, str]]:
    """Parts that tie lines to one rail, known by their shape: the one pin
    on a rail on one edge of the symbol, two or more lines on the opposite
    edge, each on its own net. {ref: (the rail pin, 'gnd' or 'vcc')}.
    A PESD5V0S2BT fits; a transistor (its base on a side) and a USBLC6
    with VBUS on a supply (two rails) do not."""
    back = {"up": "down", "down": "up", "left": "right", "right": "left"}
    out: dict[str, tuple[str, str]] = {}
    for p in circuit.parts.values():
        if p.kind != "ic":
            continue
        live = [q for q in p.comp.symbol.pins if circuit.net_of(p.ref, q.number) is not None]
        rails = [q for q in live if circuit.net_of(p.ref, q.number).power]
        lines = [q for q in live if not circuit.net_of(p.ref, q.number).power]
        if len(rails) != 1 or len(lines) < 2:
            continue
        if len({circuit.net_of(p.ref, q.number).name for q in lines}) != len(lines):
            continue
        if any(q.orientation != back.get(rails[0].orientation) for q in lines):
            continue
        k = kind(circuit.net_of(p.ref, rails[0].number))
        if k in ("gnd", "vcc"):
            out[p.ref] = (rails[0].number, k)
    return out

def one_wire(circuit: Circuit, survey, owner: dict) -> dict:
    """Nets drawn as one wire between two anchors:
    anchor A's pin, one series part S lying on anchor B's pin row, and
    nothing else on the net but A's own hangs. {net: (A, A's pin, S, S's
    far pin, B, B's pin)}, B the anchor the survey gave S. Every other
    anchor-to-anchor net stays a label pair."""
    out: dict = {}
    for ref, (t, pin) in survey.items():
        if pin is None or t not in (SERIES_FLAG, SERIES_ON):
            continue
        b = pin[0]
        part = circuit.parts[ref]
        a_pin, b_pin = two_pins(part, circuit)
        near = a_pin if circuit.net_of(ref, a_pin.number) is circuit.net_of(*pin) else b_pin
        far = b_pin if near is a_pin else a_pin
        net = circuit.net_of(ref, far.number)
        if net is None or net.power:
            continue
        anchors_on = [(r, n) for r, n in net.pins if circuit.parts[r].kind != "passive"]
        if len(anchors_on) != 1 or anchors_on[0][0] == b:
            continue
        a = anchors_on[0][0]
        # A's own hangs and nothing else: a second series part into the node
        # (expo-rail's R13 from VB1 into Q1B's base, on R12's row) or a
        # bridge off A's pin (expo-2t's R14) would lie where the wire runs,
        # and the router looped over it
        if any(r != ref and circuit.parts[r].kind == "passive"
               and (owner.get(r) != a or survey.get(r, (None, None))[0] not in (HANG_GND, HANG_RAIL))
               for r, _n in net.pins):
            continue
        out[net.name] = (a, anchors_on[0], ref, far.number, b, pin)
    # a wired-OR outranks the tie: two sections driving one net are one figure,
    # one over the other, and a series part between their inputs stands off the rows
    ors = {frozenset((j[0], j[2])) for j in joined(circuit, survey, owner) if j[5] == "or"}
    return {k: v for k, v in out.items() if frozenset((v[0], v[4])) not in ors}

def like_chain(circuit: Circuit, owner: dict) -> set:
    """Pairs of like parts a chain of signal nets holds in a row: each net
    between two anchors of one part number and nothing else but one of the
    two's own parts, the anchors a path through them (three addressable
    LEDs, each DOUT into the next one's DIN). {frozenset((a, b)), ...}.
    The two rules `joined` keeps for its pairs -- not two on one supply,
    not where either reaches a third anchor -- are about which two of
    several stand together; in a path of like parts each link says it.
    Without it the chain was islands joined by D12 and D23 flag pairs
    (ws2812b-2020-chain, sk6812mini-e-chain). SCH_LIKE_CHAIN=0 off."""
    if os.environ.get("SCH_LIKE_CHAIN", "1") == "0":
        return set()
    anchors = {r: p for r, p in circuit.parts.items() if p.kind in ("ic", "connector")}
    num = lambda r: (anchors[r].comp.mpn or anchors[r].ident or "").upper()
    links: dict = {}
    reach: dict = {}
    for net in circuit.nets:
        if net.power or getattr(net, "reference", ""):
            continue
        on = {r for r, _n in net.pins if r in anchors}
        for r in on:
            reach.setdefault(r, set()).update(on - {r})
        if len(on) != 2 or len([1 for r, _n in net.pins if r in on]) != 2:
            continue
        a, b = sorted(on)
        if num(a) != num(b) or not num(a):
            continue
        rest = [r for r, _n in net.pins if r not in on]
        if len(rest) > 1 or any(owner.get(r) not in (a, b) for r in rest):
            continue
        links.setdefault(frozenset((a, b)), []).append(net.name)
    # each anchor's other anchors are its chain neighbours alone, two at most, no loop
    deg: dict = {}
    for k in links:
        for r in k:
            deg[r] = deg.get(r, 0) + 1
    if any(d > 2 for d in deg.values()) or any(reach.get(r, set()) - {x for k in links if r in k for x in k}
                                                for r in deg):
        return set()
    if len(links) >= len(deg):                    # a loop (or nothing)
        return set()
    # three or more in a path: two like parts on one supply keep joined's rule
    # (draw-two-anchors' U1 and U2 stand apart, LINK a flag pair)
    comp: dict = {r: {r} for r in deg}
    for k in links:
        a, b = tuple(k)
        if comp[a] is not comp[b]:
            merged = comp[a] | comp[b]
            for r in merged:
                comp[r] = merged
    return {k for k in links if len(comp[next(iter(k))]) >= 3}


def drives_pin(circuit: Circuit, a: str, b: str, nets: list) -> bool:
    """A transistor whose output is wired to one chip's side pin and to nothing else (tps3831-mr-fet's
    BSS138, its drain on the supervisor's /MR): the two stand together on their one supply, the
    transistor under the pin's run, the net one wire, as a FET under the gate it drives does
    (`joined`'s "join"). Apart they were two islands and a flag pair. `nets`: [(name, a's pin, b's
    pin, pin count)], one net. SCH_DRIVE_PIN=0 off."""
    if os.environ.get("SCH_DRIVE_PIN", "1") == "0" or len(nets) != 1:
        return False
    name, pa, pb, count = nets[0]
    # the file's own `column` line on the net draws it (ptn78000-inhibit's INH_N, signed so)
    if any(getattr(r, "verb", "") == "column" and getattr(r, "name", "") == name for r in getattr(circuit, "rules", ()) or ()):
        return False
    if transistor_feeds(circuit, a, b, name):
        return True
    if count != 2:
        return False
    for t, tp, c, cp in ((a, pa, b, pb), (b, pb, a, pa)):
        sh = transistor_shape(circuit, circuit.parts[t])
        chip = circuit.parts[c]
        if sh is None or tp != sh[1] or chip.kind != "ic" or transistor_shape(circuit, chip) is not None:
            continue
        q = next((q for q in chip.comp.symbol.pins if q.number == cp), None)
        if q is not None and q.orientation in ("left", "right"):
            return True
    return False


def is_transistor(circuit: Circuit, part: Part) -> bool:
    """A transistor: drawn as one (`transistor_shape`), or a three-pin Q part with one pin on
    its left and one at each end, whatever its ends are tied to (a pass transistor, emitter
    and collector both on rails)."""
    if part is None or part.kind != "ic":
        return False
    if transistor_shape(circuit, part) is not None:
        return True
    if not (part.comp.ref_des or part.ref).upper().startswith("Q") and not part.ref.upper().startswith("Q"):
        return False
    # by terminal: a tab repeating the collector (BCP53's pins 2 and 4) is that terminal again
    terms: dict = {}
    for q in part.comp.symbol.pins:
        terms.setdefault(q.name if q.name not in ("", "~") else q.number, set()).add(q.orientation)
    if len(terms) != 3 or any(len(o) != 1 for o in terms.values()):
        return False
    os_ = [next(iter(o)) for o in terms.values()]
    return os_.count("left") == 1 and sum(o in ("up", "down") for o in os_) == 2


def transistor_feeds(circuit: Circuit, a: str, b: str, name: str) -> bool:
    """A transistor and the chip it works with, on a net that holds one pin of each, the chip's
    on a side pin, and else only two-pin parts hung from it to a rail or to ground (a pass
    transistor's base on a regulator's IN with the base resistor and the input cap; a driven
    FET's gate on the driver pin; its drain on the sense pin): the two are one figure and the
    net one wire, as `drives_pin`'s FET under the pin it pulls. SCH_Q_JOIN=0 off."""
    if os.environ.get("SCH_Q_JOIN", "1") == "0":
        return False
    net = next((n for n in circuit.nets if n.name == name), None)
    if net is None or net.power or getattr(net, "reference", ""):
        return False
    for t, c in ((a, b), (b, a)):
        tp, cp = circuit.parts.get(t), circuit.parts.get(c)
        if not is_transistor(circuit, tp) or cp is None or cp.kind != "ic" or is_transistor(circuit, cp):
            continue
        # an amplifier and the transistor it servoes, or one of a pair, are the servo's and the
        # pair's drawings (expo-rail's U1B on Q1A's emitter), not this
        on_t = [x for r, x in net.pins if r == t]
        on_c = [x for r, x in net.pins if r == c]
        opamp = any((q.name or "").upper().replace("IN", "") in ("+", "-") for q in cp.comp.symbol.pins)
        if pair_tail(circuit, tp) is not None or (opamp and amp_shape(cp) is not None):
            continue
        if len(on_t) != 1 or len(on_c) != 1:
            continue
        q = next((q for q in cp.comp.symbol.pins if q.number == on_c[0]), None)
        if q is None or q.orientation not in ("left", "right"):
            continue
        ok = True
        for r, x in net.pins:
            if r in (t, c):
                continue
            p = circuit.parts[r]
            if p.kind != "passive" or len(p.comp.symbol.pins) != 2:
                ok = False
                break
            far = next(qq.number for qq in p.comp.symbol.pins if qq.number != x)
            fn = circuit.net_of(r, far)
            if fn is None or not fn.power:
                ok = False
                break
        if ok:
            return True
    return False


def _hung(circuit: Circuit, ref: str, num: str, depth: int) -> bool:
    """A two-pin part whose other end is on a rail, or on a net holding only one more such part."""
    p = circuit.parts[ref]
    if p.kind != "passive" or len(p.comp.symbol.pins) != 2 or depth <= 0:
        return False
    far = next(q.number for q in p.comp.symbol.pins if q.number != num)
    fn = circuit.net_of(ref, far)
    if fn is None:
        return False
    if fn.power:
        return True
    rest = [(r, x) for r, x in fn.pins if r != ref]
    return len(rest) == 1 and _hung(circuit, rest[0][0], rest[0][1], depth - 1)


def off_base(circuit: Circuit, a: str, b: str, name: str):
    """A transistor whose output (collector, drain) is on another transistor's base or gate node,
    the node's other parts passives (a shutdown NPN pulling the clamp's base low; ir1161-shutdown's
    Q2 on Q1's base): (the transistor whose base it is, the one off it), else None. The one off
    the base stands under the node, its output one wire up onto it. SCH_Q_JOIN=0 off."""
    if os.environ.get("SCH_Q_JOIN", "1") == "0":
        return None
    net = next((n for n in circuit.nets if n.name == name), None)
    if net is None or net.power or getattr(net, "reference", ""):
        return None
    for host, drv in ((a, b), (b, a)):
        hp, dp = circuit.parts.get(host), circuit.parts.get(drv)
        if not is_transistor(circuit, hp) or dp is None:
            continue
        sh = transistor_shape(circuit, dp)
        if sh is None:
            continue
        on_h = [x for r, x in net.pins if r == host]
        on_d = [x for r, x in net.pins if r == drv]
        if len(on_h) != 1 or len(on_d) != 1 or on_d[0] != sh[1]:
            continue
        # a collector or a drain: an emitter into the next base is a follower, a figure already
        # (expo-2t-3v3's Q2 into Q3)
        qd = next((q for q in dp.comp.symbol.pins if q.number == on_d[0]), None)
        if qd is None or not (qd.name or "").upper().startswith(("C", "D")):
            continue
        q = next((q for q in hp.comp.symbol.pins if q.number == on_h[0]), None)
        if q is None or q.orientation != "left":
            continue
        # the node's other parts hang from it to a rail, directly or through one more two-pin
        # part (ir1161's zener and R1 up to VOUT): a node that goes on into the circuit (a
        # soft-power gate on the button's diode and the source's resistor) is no base to stand under
        if not all(r in (host, drv) or _hung(circuit, r, x, 2) for r, x in net.pins):
            continue
        return host, drv
    return None


def _hand_role(circuit: Circuit, ref: str, num: str) -> str:
    """What a chip's pin does in a hand-off: 'out', 'in', 'passive' or ''."""
    q = next((q for q in circuit.parts[ref].comp.symbol.pins if q.number == num), None)
    t = getattr(q, "electrical_type", "") if q is not None else ""
    # a pin the KiCad symbol files power_out (a reference's VOUT: REF102, LM4128, LM4132)
    # comes in as unspecified and drives what it feeds as any output does; read as no
    # output, a reference and the op amp it feeds stood as islands. The filed type
    # outranks the amplifier reading of the outline, which takes the REF102 (TEMP alone
    # on the left) for an amplifier whose output is TEMP. SCH_POWER_OUT_HAND=0 off
    if os.environ.get("SCH_POWER_OUT_HAND", "1") != "0":
        if t == "output" or (t == "unspecified" and getattr(q, "kicad_type", "") == "power_out"):
            return "out"
    r_ = amp_role(circuit, (ref, num))
    if r_:
        return r_
    return "out" if t == "output" else "in" if t == "input" else "passive" if t == "passive" else ""


def _plain_chip(circuit: Circuit, r: str) -> bool:
    """A chip for a hand-off: kind ic, no transistor (by shape or by its Q refdes)."""
    p = circuit.parts[r]
    return p.kind == "ic" and transistor_shape(circuit, p) is None \
        and not (p.comp.ref_des or r).upper().startswith("Q") and not r.upper().startswith("Q")


def hand_through(circuit: Circuit, survey: dict, owner: dict) -> dict:
    """A chip's output handed to another chip through one series part that other chip draws
    (ref102-neg10-opa227: the REF102's VOUT through R1, the inverting stage's input resistor,
    into the op amp's -). {net: (A, A's pin, B, (S, S's free pin))}: the net holds A's one side
    pin, an output, and S, which `owner` gives to B, whose other end is on a side pin of B; else
    only A's own hangs to a rail. The two stand as a join, A's pin on the row S's free tip ends,
    the net one wire; apart they were islands and the net a flag pair. SCH_HAND_THROUGH=0 off."""
    if os.environ.get("SCH_HAND_THROUGH", "1") == "0" or os.environ.get("SCH_CHIP_JOIN", "1") == "0":
        return {}
    said = faces_said(circuit)
    terms = getattr(circuit, "terminals", None) or {}
    out: dict = {}
    for net in circuit.nets:
        # a net the block's `flag` line names keeps its box where the series part's drawing puts
        # it, and the reference's run would end in a second: not here
        if net.power or getattr(net, "reference", "") or net.name in terms:
            continue
        chips = [(r, n) for r, n in net.pins if circuit.parts[r].kind != "passive"]
        if len(chips) != 1:
            continue
        a, a_num = chips[0]
        if not _plain_chip(circuit, a) or (a, a_num) in said:
            continue
        qa = next((q for q in circuit.parts[a].comp.symbol.pins if q.number == a_num), None)
        if qa is None or qa.orientation not in ("left", "right") or _hand_role(circuit, a, a_num) != "out":
            continue
        rest = [(r, n) for r, n in net.pins if r != a]
        theirs = [(r, n) for r, n in rest if owner.get(r) not in (a, None)]
        # several series parts the other chip draws, each into its own side pin (a reference into
        # both inputs of the amplifier it biases, opa189-rtd-linearized's R1 and R2): the chip's
        # run meets the first, and the other chip's drawing joins the rest as it did its flag
        # (`SCH_HAND_SEVERAL=0` off)
        also = set()
        if len(theirs) > 1 and os.environ.get("SCH_HAND_SEVERAL", "1") != "0" \
                and len({owner.get(r) for r, _n in theirs}) == 1:
            also = {r for r, _n in theirs[1:]}
            theirs = theirs[:1]
        if len(theirs) != 1:
            continue
        s, s_near = theirs[0]
        if any(owner.get(r) != a or survey.get(r, (None, None))[0] not in (HANG_GND, HANG_RAIL, BYPASS)
               for r, _n in rest if r != s and r not in also):
            continue
        sp = circuit.parts[s]
        if sp.kind != "passive" or len(sp.comp.symbol.pins) != 2:
            continue
        b = owner[s]
        if b not in circuit.parts or b == a or not _plain_chip(circuit, b):
            continue
        p1, p2 = two_pins(sp, circuit)
        far = p2 if p1.number == s_near else p1
        far_net = circuit.net_of(s, far.number)
        if far_net is None or far_net.power:
            continue
        on_b = [n for r, n in far_net.pins if r == b]
        if not on_b or any(r != b and circuit.parts[r].kind != "passive" for r, _n in far_net.pins):
            continue
        if not any(q.number in on_b and q.orientation in ("left", "right") for q in circuit.parts[b].comp.symbol.pins):
            continue
        # two amplifier sections are a signal path's (`signal_paths`), and a chip whose output comes
        # back into the other's side pin, directly or through one part, is a loop the returns draw
        # (a BUF634 inside its op amp's feedback)
        sh_a = section_shape(circuit, circuit.parts[a])
        if sh_a and sh_a[1] == a_num and section_shape(circuit, circuit.parts[b]):
            continue
        if _comes_back(circuit, b, a):
            continue
        out[net.name] = (a, a_num, b, (s, s_near))
    return out


def _comes_back(circuit: Circuit, b: str, a: str) -> bool:
    """An output of b reaches a side pin of a, directly or through one two-pin part."""
    sides = {q.number for q in circuit.parts[a].comp.symbol.pins if q.orientation in ("left", "right")}
    for q in circuit.parts[b].comp.symbol.pins:
        if _hand_role(circuit, b, q.number) != "out":
            continue
        net = circuit.net_of(b, q.number)
        if net is None or net.power:
            continue
        nets = [net]
        for r, n in net.pins:
            p = circuit.parts[r]
            if p.kind == "passive" and len(p.comp.symbol.pins) == 2:
                p1, p2 = two_pins(p, circuit)
                far = circuit.net_of(r, (p2 if p1.number == n else p1).number)
                if far is not None and not far.power:
                    nets.append(far)
        if any(r == a and n in sides for nn in nets for r, n in nn.pins):
            return True
    return False


def hand_off(circuit: Circuit, a: str, b: str, nets: list) -> bool:
    """Two chips (kind ic, neither a connector) of which one hands the other a
    signal on a net between them: an output into an input or a passive pin
    (a DAC's VOUT into a comparator's +, a pot's wiper into an op amp's -),
    or two amplifier outputs on one node (a wired-OR). Two inputs on one net
    (a shared CS, a sensor into both comparators) hand nothing over. A chip and
    the chip it feeds stand together on one supply; the supply exclusion in
    `joined` is for a connector and what it feeds or clamps.
    `nets`: [(name, a's pin, b's pin, pin count)]. SCH_CHIP_JOIN=0 off."""
    if os.environ.get("SCH_CHIP_JOIN", "1") == "0":
        return False
    if circuit.parts[a].kind != "ic" or circuit.parts[b].kind != "ic":
        return False
    # a transistor is no chip: the switch under the coil it drives is `switch_under`'s, the FET a
    # controller's GATE drives is drawn with the controller (hv9961-typical)
    if any(transistor_shape(circuit, circuit.parts[r]) is not None
           or (circuit.parts[r].comp.ref_des or r).upper().startswith("Q") or r.upper().startswith("Q") for r in (a, b)):
        return False
    # a `face` line on a pin of the hand-off says where that pin points, which standing
    # the two together would undo (tlv7021-window's U2.1 faced left, its divider between)
    said = faces_said(circuit)
    if any((r, x) in said for name, _pa, _pb, _n in nets
           for n in circuit.nets if n.name == name for r, x in n.pins if r in (a, b)):
        return False
    role = lambda ref, num: _hand_role(circuit, ref, num)
    for name, _pa, _pb, _n in nets:
        net = next(n for n in circuit.nets if n.name == name)
        # side pins only: a chip whose pin on the net leaves top or bottom (a two-terminal current
        # source under the node it feeds, lm331-temperature-to-frequency's LM234) is no hand-off
        # beside the other, and stood under it, it landed on the node's own hangs
        def sided(r, x):
            q = next((q for q in circuit.parts[r].comp.symbol.pins if q.number == x), None)
            return q is not None and q.orientation in ("left", "right")
        ra = {role(r, x) for r, x in net.pins if r == a and sided(r, x)}
        rb = {role(r, x) for r, x in net.pins if r == b and sided(r, x)}
        if "out" in ra and "out" in rb:
            # a wired-OR: two amplifier outputs on one node
            if amp_shape(circuit.parts[a]) is not None and amp_shape(circuit.parts[b]) is not None:
                return True
            continue
        if ("out" in ra and rb & {"in", "passive"}) or ("out" in rb and ra & {"in", "passive"}) \
                or ("in" in ra and "passive" in rb) or ("in" in rb and "passive" in ra):
            return True
        if into_bottom(circuit, a, b, name) or into_bottom(circuit, b, a, name):
            return True
    return False


def into_bottom(circuit: Circuit, a: str, b: str, name: str) -> bool:
    """An amplifier's output into another chip's bottom pin and into nothing but that and the
    amplifier's own pins (an in-amp's REF driven by its reference buffer, ina849-ref-buffer's U2 into
    U1.6): the buffer stands under-left of the chip, its output's run turning up into the pin, one
    wire. Apart they were two islands on a VREF flag pair. SCH_INTO_BOTTOM=0 off."""
    if os.environ.get("SCH_INTO_BOTTOM", "1") == "0":
        return False
    net = next((n for n in circuit.nets if n.name == name), None)
    sh = amp_shape(circuit.parts.get(a))
    if net is None or net.power or sh is None or circuit.net_of(a, sh[1]) is not net:
        return False
    theirs = [n for r, n in net.pins if r == b]
    if len(theirs) != 1 or any(r not in (a, b) for r, _n in net.pins):
        return False
    q = next((q for q in circuit.parts[b].comp.symbol.pins if q.number == theirs[0]), None)
    return q is not None and q.orientation == "down" and _hand_role(circuit, b, q.number) in ("in", "passive")


def return_only(circuit: Circuit, a: str, b: str) -> bool:
    """A connector and a chip whose one shared supply net is ground: the connector feeds the chip
    nothing, it carries the chip's signals and their return (a transceiver's bus pair out on a
    terminal block with a ground pin, a headphone amplifier's outputs on its jack). Not two anchors
    on one supply for `joined`: read so, the two stood as islands and each signal left on two
    boxes, every pin of it on the tile. SCH_JOIN_RETURN=0 off."""
    if os.environ.get("SCH_JOIN_RETURN", "1") == "0":
        return False
    if sorted(circuit.parts[r].kind for r in (a, b)) != ["connector", "ic"]:
        return False
    both = [n for n in circuit.nets if n.power and any(r == a for r, _x in n.pins) and any(r == b for r, _x in n.pins)]
    return bool(both) and all(kind(n) == "gnd" for n in both)


def joined(circuit: Circuit, survey: dict, owner: dict) -> list:
    """Two anchors a net joins with every one of its pins on the tile:
    [(A, A's pin, B, B's pin, [the nets the two share])], A first in file
    order. A net whose every pin is on the sheet is a wire.
    Drawn as one anchor beside the other with each shared net a wire; left
    apart, the two stood as islands and the router named each cluster, so
    one net left on two flags of the same name (motor-driver's OUT1 and
    OUT2 between the bridge and its terminal block, the window
    comparator's wired-OR, the high-side switch's GATE).

    A net carrying a passive is still such a net when that passive is one
    of the two's own drawing (a pull-up on the wired output): what is on
    it is drawn with one of them either way. A net with a series part
    lying on the far anchor's row is `one_wire`'s and is left to it -- its
    own pins name one anchor, not two, so it never reaches here. A `flag`
    line's terminal keeps its one flag, at the pin the boundary chose."""
    order = list(circuit.parts)
    anchors = {r for r, p in circuit.parts.items() if p.kind in ("ic", "connector")}
    shared: dict = {}
    for net in circuit.nets:
        if net.power or getattr(net, "reference", ""):
            continue
        on = sorted({r for r, _n in net.pins if r in anchors}, key=order.index)
        if len(on) != 2:
            continue
        a, b = on
        if into_bottom(circuit, b, a, net.name):
            a, b = b, a                         # the buffer first: the chip stands beside it, over its run
        if any(r not in (a, b) and owner.get(r) not in (a, b) for r, _n in net.pins):
            continue
        # and one part of its own at most: the wired output's pull-up, the gate's
        # pull-up, the switched node's flyback diode. A net carrying a termination, a
        # clamp and a bias leg is a drawing in itself and the two anchors it reaches are
        # arranged by the clamp and satellite rules, which standing them side by side
        # undid (rs485-port's A and B, four bends apiece)
        # Between two chips one hands the other a signal on, hangs to ground or a rail are
        # the hand-off's own and stand off the wire as on any pin (lm4128-force-sense's
        # VREF, C2 and R1 to ground on the reference's output into the buffer's +)
        rest_ = [r for r, _n in net.pins if r not in (a, b)]
        if len(rest_) > 1 and not (
                os.environ.get("SCH_HAND_HANGS", "1") != "0"
                and all(survey.get(r, (None, None))[0] in (HANG_GND, HANG_RAIL, BYPASS) for r in rest_)
                and (hand_off(circuit, a, b, [(net.name, None, None, 0)]) or transistor_feeds(circuit, a, b, net.name))) \
                and not ((ob_ := off_base(circuit, a, b, net.name)) and all(owner.get(r) == ob_[0] for r in rest_)):
            continue
        pins = {r: n for r, n in net.pins if r in (a, b)}
        if os.environ.get("SCH_CHIP_JOIN", "1") != "0" and hand_off(circuit, a, b, [(net.name, None, None, 0)]):
            # two pins of one chip on the net (a DAC's VOUT and VFB): the lower side pin is
            # where its own wire between them turns into the row, so the run to the other
            # chip leaves there, straight on; the last in the file left a second dot a grid off
            for r in (a, b):
                mine = [q for q in circuit.parts[r].comp.symbol.pins
                        if (r, q.number) in [tuple(x) for x in net.pins] and q.orientation in ("left", "right")]
                if len(mine) > 1:
                    pins[r] = max(mine, key=lambda q: q.y).number      # part units are y down
        if into_bottom(circuit, a, b, net.name):
            pins[a] = amp_shape(circuit.parts[a])[1]   # the buffer's output, not its looped input
        if len(pins) != 2:                       # two pins of one anchor on it: not a join
            continue
        shared.setdefault((a, b), []).append((net.name, pins[a], pins[b], len(net.pins)))
    # a chip's output into one series part the other chip draws (a reference's VOUT through
    # an inverting stage's input resistor): the pair stands as a join, its pin in the slot
    # given as (part, far pin), the part's free tip being the end the row meets
    through = hand_through(circuit, survey, owner)
    for name_, (a, a_pin, b, s_pin) in through.items():
        # the chip handing over stands first when its pin leaves rightward, whatever the file's
        # order: the other stands right of it, the run straight on into the series part's tip (the
        # reference left of the amplifier it biases; after it, the run turned back round the
        # reference). `SCH_HAND_FIRST=0` off
        qa_ = next(q for q in circuit.parts[a].comp.symbol.pins if q.number == a_pin)
        first_ = qa_.orientation == "right" and os.environ.get("SCH_HAND_FIRST", "1") != "0"
        k = (a, b) if order.index(a) < order.index(b) or first_ else (b, a)
        if any(s_[0] == name_ for s_ in shared.get(k, [])):
            continue
        net_ = next(n for n in circuit.nets if n.name == name_)
        ent = (name_, a_pin, s_pin, len(net_.pins)) if k[0] == a else (name_, s_pin, a_pin, len(net_.pins))
        shared.setdefault(k, []).append(ent)
    out, seen = [], set()
    like = like_chain(circuit, owner)
    for (a, b) in sorted(shared, key=lambda k: (frozenset(k) not in like, -len(shared[k]), order.index(k[0]), order.index(k[1]))):
        if frozenset((a, b)) in like:
            seen |= {a, b}
            out.append((a, shared[(a, b)][0][1], b, shared[(a, b)][0][2], [s_[0] for s_ in shared[(a, b)]], "join"))
            continue
        if a in seen or b in seen:
            continue
        # two anchors on one supply are already one block to the drawing -- a sensor and
        # the header that feeds it is a connector fan, a clamp beside its receptacle is a
        # satellite -- and standing them by a signal net broke both (hall-latch's J1.2
        # lost its wire). This is for two drawings a signal alone holds together
        on_supply = any(n.power and any(r == a for r, _x in n.pins) and any(r == b for r, _x in n.pins)
                        for n in circuit.nets)
        # ... and a connector that shares ground alone with its chip feeds it nothing (`return_only`):
        # the two stand together by their signals, unless the placer found no way to draw those as
        # wires and set the pair apart (`join_apart`, pinblocks.place)
        if on_supply and return_only(circuit, a, b) \
                and frozenset((a, b)) not in (getattr(circuit, "join_apart", None) or ()):
            on_supply = False
        thru_ = {s_[0] for s_ in shared[(a, b)] if s_[0] in through}
        feeds_ = any(transistor_feeds(circuit, a, b, s_[0]) or off_base(circuit, a, b, s_[0]) for s_ in shared[(a, b)])
        if on_supply and not hand_off(circuit, a, b, shared[(a, b)]) and not drives_pin(circuit, a, b, shared[(a, b)]) \
                and not thru_ and not feeds_:
            continue
        # and the two are an island of their own: a signal net either of them shares with
        # a third anchor makes a web, and which two of the three stand together is not
        # this rule's to say (powerin-12-24v's VA, on its driver and both FETs)
        if any(not n.power and len({r for r, _x in n.pins if r in anchors} | {a}) > 1
               and ({r for r, _x in n.pins if r in anchors} - {a, b})
               and ({a, b} & {r for r, _x in n.pins}) for n in circuit.nets):
            continue
        # nor is a transistor whose own input and output both come from the other: two
        # transistors in a loop are a current sink or a mirror, one figure already
        # (input-24v's Q1 and Q2 on SINK_B and SINK_E)
        loop = False
        for one_, two_ in ((a, b), (b, a)):
            sh = transistor_shape(circuit, circuit.parts[one_])
            if sh is None:
                continue
            # a chip that drives a FET's gate and senses its drain is a driver and its switch,
            # not a loop (ucc24612-low-side's VG and VD)
            if feeds_ and not is_transistor(circuit, circuit.parts[two_]):
                continue
            on = {n for s in shared[(a, b)] for n in ([s[1]] if one_ == a else [s[2]])}
            loop = loop or (sh[1] in on and bool(set(sh[0]) & on))
        if loop:
            continue
        seen |= {a, b}
        # the net they are placed on: a wired output first -- two sections driving one
        # net are a wired-OR and stand one over the other, the outputs one column, the
        # pull-up on it and the name leaving once; else the barest net (a wire and
        # nothing else), and of those the one whose pins both leave their symbols
        # sideways, which is the pair of rows a straight run joins
        def side(r, n):
            if isinstance(n, tuple):            # a series part's free tip (`hand_through`): it lies on a row
                return True
            return next(q.orientation in ("left", "right") for q in circuit.parts[r].comp.symbol.pins if q.number == n)
        # a wired-OR is two amplifier sections, never two transistors: a pair of
        # collectors on one node is a current source or a sink, drawn as it was
        wired = [s for s in shared[(a, b)]
                 if amp_shape(circuit.parts[a]) is not None and amp_shape(circuit.parts[b]) is not None
                 and not isinstance(s[1], tuple) and not isinstance(s[2], tuple)
                 and amp_role(circuit, (a, s[1])) == "out" and amp_role(circuit, (b, s[2])) == "out"]
        if wired:
            best, how = min(wired, key=lambda s: s[0]), "or"
        else:
            best = min(shared[(a, b)], key=lambda s: (s[3], not (side(a, s[1]) and side(b, s[2])), order.index(a), s[0]))
            how = "join"
        # every net the two drawings between them hold whole, not only the ones with a
        # pin on each: once the two stand together, a net on one's pin and the other's
        # own passive is a wire like the rest (the window comparator's LO, on U1B's pin,
        # R2 drawn with U1A and R3 with U1B). Left out it was the one flag pair still there
        group = {a: a, b: b}
        group.update({r: owner[r] for r in owner if owner.get(r) in (a, b)})
        nets = []
        for net in circuit.nets:
            if net.power or getattr(net, "reference", "") or net.name in nets:
                continue
            if any(r not in group for r, _n in net.pins):
                continue
            if {group[r] for r, _n in net.pins} == {a, b}:
                nets.append(net.name)
        if on_supply:
            # chips on one supply stand together by what they hand over: those nets are the wires.
            # A net both take in (a shared clock or chip select, flagged in) stays its flags --
            # drawn as wires too, two MAX7219s' CLK and LOAD ran over each other's lanes and the
            # build was refused (max7219-cascade-16-digit)
            hands = [n_ for n_ in nets if hand_off(circuit, a, b, [(n_, None, None, 0)]) or n_ in thru_
                     or drives_pin(circuit, a, b, [s_ for s_ in shared[(a, b)] if s_[0] == n_])
                     or off_base(circuit, a, b, n_)]
            if not hands:
                continue
            nets = hands
            if not any(s_[0] == best[0] for s_ in shared[(a, b)] if s_[0] in hands):
                best = min((s_ for s_ in shared[(a, b)] if s_[0] in hands),
                           key=lambda s_: (s_[3], not (side(a, s_[1]) and side(b, s_[2])), s_[0]))
        ob_ = off_base(circuit, a, b, best[0])
        if ob_ is not None and ob_[0] == b:
            # the one whose base it is first: the other stands under its node
            out.append((b, best[2], a, best[1], nets, how))
            continue
        out.append((a, best[1], b, best[2], nets, how))
    return out


def faces_said(circuit) -> dict:
    """(ref, pin number) -> up|down|left|right, from the file's `face` lines."""
    from .circuit import _resolve_pin
    out = {}
    for r in getattr(circuit, "rules", ()) or ():
        if getattr(r, "verb", "") != "face":
            continue
        for x in (r.refs or ()):
            ref, q = (x.split(".") + [""])[:2] if isinstance(x, str) else x
            if ref in circuit.parts and q:
                out[(ref, _resolve_pin(circuit.parts[ref], q) or q)] = r.side
    return out

def rails_said(circuit) -> dict:
    """(ref, pin number) -> the rail's name, from the file's `rail NET on REF.PIN` lines: the
    pins that wear their rail's symbol themselves."""
    from .circuit import _resolve_pin
    out = {}
    for r in getattr(circuit, "rules", ()) or ():
        if getattr(r, "verb", "") != "rail":
            continue
        for x in (r.refs or ()):
            ref, q = (x.split(".") + [""])[:2] if isinstance(x, str) else x
            if ref in circuit.parts and q:
                out[(ref, _resolve_pin(circuit.parts[ref], q) or q)] = r.net
    return out


def chain(circuit: Circuit, anchor: str, ref: str, near_num: str, far_num: str) -> list:
    """From a part out to a rail (the module-level twin of _side's chain_of)."""
    out, seen, cur_ref, cur_near, cur_far = [], {anchor}, ref, near_num, far_num
    for _ in range(6):
        out.append((cur_ref, cur_near, cur_far)); seen.add(cur_ref)
        nxt = circuit.net_of(cur_ref, cur_far)
        if nxt is None:
            return out if hangs_open(circuit, cur_ref) else []    # `open R4.2`: the chain ends in its X
        if nxt.power:
            return out
        more = [(r, n) for r, n in nxt.pins if r not in seen and circuit.parts[r].kind == "passive"]
        if len(more) != 1 or anchors_on(circuit, nxt, cur_ref):
            return []
        r, n = more[0]
        a, b = two_pins(circuit.parts[r], circuit)
        other = b if a.number == n else a
        cur_ref, cur_near, cur_far = r, n, other.number
    return []

def out_rails(circuit: Circuit) -> set:
    """Rails this block makes: `flag NET out` on a power net."""
    terms = getattr(circuit, "terminals", None) or {}
    return {name for name, (d, _c) in terms.items() if d == "out"
            and any(n.name == name and n.power for n in circuit.nets)}


def local_rails(circuit: Circuit) -> set:
    """Power nets the drawing holds whole and draws as a wire rather than as a
    rail: a supply fed from another rail through one two-pin part and reaching
    nothing but one anchor's top or bottom pin and the parts hanging from that
    node to ground (an ATmega's AVCC past its ferrite bead, an ADC's AVDD past
    its RC). Names only; `circuit.load` clears `power` on them once, so the
    placer, the checker, the router and the writer all read one answer.

    A net whose every pin is on the sheet is a wire. Such a net
    is a rail by name alone -- on this tile it is one node between a series
    part, a pin and its caps, and drawn as a rail it was a bead skewed between
    two symbols with the feeding rail's bus run through one of them and the fed
    name standing twice (mcu-atmega328-xtal). Left a wire it is the
    pin's own column: the cap tees off it, the series part stands at its head
    and the one symbol past that is the rail that feeds it
    (`end-pin-column`).

    That column is why the fed pin has to leave the symbol's top or bottom.
    A supply pin on a side has a row, not a column of its own, and a row
    carries the pin's neighbours: made a wire, the buffer's +3V3_DRV ran
    twenty grids out between its two output rows, a grid from each one's
    resistor, to reach a column past everything on the side (one-wire-out).
    There the rail-to-rail figure the file asks for is the drawing, and the
    symbols are what a reader follows it by.

    Not a rail the tile only passes on either: two anchors on it, a `flag`
    line's terminal, a pin in another block, a reference, ground, or anything
    on the node that is not a two-pin part to ground are each enough to keep it
    a rail. Nor is either end of a filter between two such nets: with both ends
    local the tile makes neither, and the figure is `rail_filter`'s -- the part
    flat between two symbols with its caps under its ends."""
    from . import blocks as B
    from .model import Layout, Placement
    terms = getattr(circuit, "terminals", None) or {}
    where: dict = {}
    for name, refs in (B.blocks_of(circuit) if getattr(circuit, "blocks", None) else {}).items():
        for r in refs:
            where[r] = name

    def on_an_end(ref: str, num: str) -> bool:
        """The pin leaves the symbol's top or bottom edge, so it has a column
        of its own. Read off the placed symbol, as `networks.network_parts`
        reads a unit: the one place the two pin conventions are resolved."""
        lay = Layout(circuit=circuit, placements={ref: Placement(ref, 0.0, 0.0)})
        return round(lay.pin_dir(ref, num)[0]) == 0

    def backup_source(far, via: str) -> bool:
        """A node past one series part that holds nothing but parts to ground: a
        backup cell or supercap behind its resistor (ab0805-battery-backup's
        VBACKUP past R1 into VBAT). The fed pin is then the chain's own column,
        the series part at its head and the source hanging off its far end, as
        the datasheet draws it; a rail there had nothing to stand the source on
        (R1 and C2 in the spare row)."""
        if os.environ.get("SCH_LOCAL_BACKUP", "1") == "0" or far.power or far.name in terms:
            return False
        if where and len({where.get(r) for r, _n in far.pins}) != 1:
            return False
        legs = 0
        for r2, n2 in far.pins:
            if r2 == via:
                continue
            q = circuit.parts.get(r2)
            if q is None or q.kind != "passive" or len(q.comp.symbol.pins) != 2:
                return False
            a2, b2 = two_pins(q, circuit)
            other = circuit.net_of(r2, (b2 if a2.number == n2 else a2).number)
            if other is None or kind(other) != "gnd":
                return False
            legs += 1
        return legs > 0

    fed: dict = {}                                # the candidates, each with the rail that feeds it
    for net in circuit.nets:
        if not net.power or kind(net) != "vcc" or getattr(net, "reference", "") or net.name in terms:
            continue
        anchors = [(r, n) for r, n in net.pins
                   if circuit.parts.get(r) is not None and circuit.parts[r].kind in ("ic", "connector")]
        if len(anchors) != 1 or not on_an_end(*anchors[0]):
            continue
        if where and len({where.get(r) for r, _n in net.pins}) != 1:
            continue                              # a pin in another block: the net leaves, and a wire cannot
        feeds, ok = [], True
        for r, n in net.pins:
            if (r, n) == anchors[0]:
                continue
            p = circuit.parts.get(r)
            if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
                ok = False
                break
            a, b = two_pins(p, circuit)
            far = circuit.net_of(r, (b if a.number == n else a).number)
            if far is None or far is net:
                ok = False
                break
            k = kind(far)
            if k == "vcc" and not getattr(far, "reference", ""):
                feeds.append(far.name)            # the rail that feeds this one, through r
            elif k == "sig" and backup_source(far, r):
                feeds.append("")                  # fed by its own source past r: no rail feeds it
            elif k != "gnd":
                ok = False
                break
        if ok and len(feeds) == 1:
            fed[net.name] = feeds[0]
    return {name for name, from_ in fed.items() if from_ not in fed}

def is_output_filter(circuit: Circuit, ref: str, t: str, near_net: Net) -> bool:
    """The part that carries the current of a rail this block makes, on a pin whose far
    end is that rail: an inductor (a buck's), a fuse (a protected input's), or a
    diode where the pin also carries an inductor up to the rail that feeds the chip (a
    boost's). A resistor on such a pin is a divider leg and is not taken: a
    feedback resistor reaches the same rail from FB and was read as the inductor, the
    rail row laid along FB with the caps and L1 left with a rail symbol of its own
    (buck-lmr16030-12v)."""
    m = re.match(r"[A-Za-z]+", ref)
    from .place import negative_rail
    far_net = net_of_far(circuit, ref, near_net)
    # a part hanging down to a negative rail reads as a hang to ground (`_hangs_down_to`)
    hang = t == HANG_RAIL or (t == HANG_GND and negative_rail(far_net))
    if not hang or not m or far_net.name not in out_rails(circuit):
        return False
    if m.group(0).upper() in ("L", "F"):
        return True                               # an inductor or a fuse carries the rail's current
    # a series diode off a connector's pins into the rail (a module's reverse-polarity
    # Schottky, one per rail of a Eurorack header): it carries the rail's current as a
    # fuse does, the pin's net holding only the connector's pins and it
    # (powerin-eurorack-10p's D1 and D2). SCH_FILTER_SERIES_DIODE=0 off
    if m.group(0).upper() == "D" and os.environ.get("SCH_FILTER_SERIES_DIODE", "1") != "0" \
            and all(r == ref or (circuit.parts.get(r) is not None and circuit.parts[r].kind == "connector")
                    for r, _n in near_net.pins) \
            and any(r != ref for r, _n in near_net.pins):
        return True
    # a boost reads the same way with the other two parts swapped:
    # the inductor comes
    # up to the switch node from the rail that feeds the chip and the diode carries the
    # node on to the rail the block makes, so the diode is the part that lies on the run
    if m.group(0).upper() != "D":
        return False
    # a flyback's secondary: the rectifier off the transformer's winding carries the rail
    # the block makes, and its caps stand down off the rail where the diode ends
    # (ncp1380-typical-ab's D5 off T1.5, C7 spared). SCH_FILTER_RECTIFIER=0 off
    if os.environ.get("SCH_FILTER_RECTIFIER", "1") != "0" and any(
            re.match(r"T\d", r) and circuit.parts.get(r) is not None and circuit.parts[r].kind == "ic"
            for r, _n in near_net.pins) and sum(1 for r, _n in near_net.pins if r != ref) == 1:
        return True
    outs = out_rails(circuit)
    for r, _n in near_net.pins:
        p = circuit.parts.get(r)
        if r == ref or p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
            continue
        mr = re.match(r"[A-Za-z]+", r)
        far = net_of_far(circuit, r, near_net)
        if mr and mr.group(0).upper() == "L" and far is not None and far.power and far.name not in outs:
            return True
    return False

def filtered_rails(circuit: Circuit, survey: dict) -> set:
    """Out rails an output filter in this block draws its own way: the far
    net of every is_output_filter inductor. Their caps stand on the
    filter's run, so the decoupling row leaves them alone -- and a rail
    with no such filter and no side pin has no run at all, which is why
    this is asked rather than `out_rails` alone."""
    out = set()
    for ref, (t, pin) in survey.items():
        near = circuit.net_of(*pin) if pin is not None else None
        if near is not None and is_output_filter(circuit, ref, t, near):
            rail = net_of_far(circuit, ref, near)
            out.add(rail.name)
            post = post_filter(circuit, rail)     # the row runs on through a post filter, its caps on it
            if post is not None:
                out.add(post[3].name)
    return out


def external_switch(circuit: Circuit) -> dict:
    """{transistor: (chip, the chip's switch pin, the transistor's pin on the switch
    node, its gate pin, the chip's gate pin, its third pin)} for each external switch
    standing over a controller's switch node: a three-net transistor with one pin on
    the near net of an output filter off a chip's side pin, its gate net that pin's and
    one pin of the same chip on the same side and nothing else, and no passive the
    survey hangs off it (ltc1624-step-down-3v3-2a's Q1: source on SW, gate from TG,
    drain to SENSE). The chip's drawing stands it over the run (`pinblocks.output_filter`)
    instead of a drawing of its own beside the filter, the switch node run into the
    inductor's tip and the gate a four-bend loop. SCH_EXT_SWITCH=0 off."""
    if os.environ.get("SCH_EXT_SWITCH", "1") == "0":
        return {}
    survey_ = survey(circuit)
    switch: dict = {}                              # the switch net's name -> (chip, its pin)
    for ref, (t, pin) in survey_.items():
        near = circuit.net_of(*pin) if pin is not None else None
        if near is None or not is_output_filter(circuit, ref, t, near):
            continue
        # a switch node: the chip's pin on it named so, or a catch diode to ground on it.
        # Not an inductor off an ideal diode's pin (powerin-12-24v's L1 on U1.C, Q2 the FET)
        q = next((x for x in circuit.parts[pin[0]].comp.symbol.pins if x.number == pin[1]), None)
        named = q is not None and re.match(r"(SW|LX|PH|VSW)\b", (q.name or "").upper())
        catch = any(re.match(r"D\d", r) and any(kind(circuit.net_of(r, x.number)) == "gnd"
                                               for x in circuit.parts[r].comp.symbol.pins
                                               if circuit.net_of(r, x.number) is not None)
                    for r, _n in near.pins if r in circuit.parts)
        if named or catch:
            switch.setdefault(near.name, tuple(pin))
    if not switch:
        return {}
    hung = {pin[0] for _r, (_t, pin) in survey_.items() if pin is not None}
    from .model import Layout, Placement
    out = {}
    for q in circuit.parts.values():
        if q.kind != "ic" or not re.match(r"Q\d", q.ref) or q.ref in hung:
            continue
        nets: dict = {}
        for p in q.comp.symbol.pins:
            n = circuit.net_of(q.ref, p.number)
            if n is None:
                break
            nets.setdefault(n.name, []).append(p.number)
        else:
            if len(nets) != 3:
                continue
            on = [name for name in nets if name in switch]
            if len(on) != 1:
                continue
            chip, sw_pin = switch[on[0]]
            if chip == q.ref:
                continue
            lay = Layout(circuit=circuit, placements={chip: Placement(chip, 0.0, 0.0)})
            side = round(lay.pin_dir(chip, sw_pin)[0])
            if side == 0:
                continue
            gate = None
            for name, nums in nets.items():
                if name == on[0]:
                    continue
                net = next(n for n in circuit.nets if n.name == name)
                others = [(r, n) for r, n in net.pins if r != q.ref]
                if not net.power and len(nums) == 1 and len(others) == 1 and others[0][0] == chip \
                        and round(lay.pin_dir(chip, others[0][1])[0]) == side:
                    gate = (nums[0], others[0][1])
            if gate is None:
                continue
            third = next(nums[0] for name, nums in nets.items() if name != on[0] and gate[0] not in nums)
            out[q.ref] = (chip, sw_pin, nets[on[0]][0], gate[0], gate[1], third)
    return out


def filter_columns(circuit: Circuit, rail: Net, refs=None) -> list:
    """The columns standing down off an output filter's rail row, in ref order: each a
    chain [(ref, near pin, far pin), ...] from the rail to ground. A two-pin part from
    the rail to ground is one (a cap, a transient diode across the rail); so is a series
    pair through a node of its own, a resistor and its cap from the rail to ground
    (lm5007-buck-10v's R5 and C5, lm5165's RESR and COUT: the output cap with its ESR
    drawn), which stands as one column off the row like a cap. `refs` limits the
    parts read. The placer stands them (`pinblocks.output_filter`) and output-filter
    reads them. SCH_FILTER_CHAIN=0: the single parts alone."""
    def two(r):
        p = circuit.parts.get(r)
        if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2 or (refs is not None and r not in refs):
            return None
        a, b = p.comp.symbol.pins
        na, nb = circuit.net_of(r, a.number), circuit.net_of(r, b.number)
        return None if na is None or nb is None else ((a.number, na), (b.number, nb))
    out = []
    for r, _n in rail.pins:
        t = two(r)
        if t is None:
            continue
        near, far = (t[0], t[1]) if t[0][1] is rail else (t[1], t[0])
        if far[1] is rail:
            continue
        if kind(far[1]) == "gnd":
            out.append([(r, near[0], far[0])])
            continue
        if os.environ.get("SCH_FILTER_CHAIN", "1") == "0" or far[1].power or len(far[1].pins) != 2 \
                or (getattr(circuit, "terminals", None) or {}).get(far[1].name):
            continue
        r2 = next((x for x, _m in far[1].pins if x != r), None)
        t2 = two(r2) if r2 is not None else None
        if t2 is None:
            continue
        n2, f2 = (t2[0], t2[1]) if t2[0][1] is far[1] else (t2[1], t2[0])
        if kind(f2[1]) == "gnd":
            out.append([(r, near[0], far[0]), (r2, n2[0], f2[0])])
    return sorted(out, key=lambda c: c[0][0])


def post_filter(circuit: Circuit, rail: Net):
    """The post filter past an output filter's caps: an inductor or bead from the made
    rail to a second rail the block makes, which no anchor pin carries (mc33063-step-down's
    L2 from VOUT to VOUTF, C4 past it). (ref, its pin on the rail, its far pin, the far
    rail) or None. The rail row runs on through it (`pinblocks.output_filter`), the far
    rail's caps standing down past it. SCH_POST_FILTER=0 off."""
    if os.environ.get("SCH_POST_FILTER", "1") == "0":
        return None
    outs = out_rails(circuit)
    for r, n in sorted(rail.pins):
        p = circuit.parts.get(r)
        m = re.match(r"[A-Za-z]+", r)
        if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2 or not m \
                or m.group(0).upper() not in ("L", "FB"):
            continue
        q = next(x for x in p.comp.symbol.pins if x.number != n)
        far = circuit.net_of(r, q.number)
        if far is None or far is rail or not far.power or far.name not in outs:
            continue
        if any(circuit.parts.get(x) is not None and circuit.parts[x].kind in ("ic", "connector") for x, _m in far.pins):
            continue
        return (r, n, q.number, far)
    return None


def filter_rail_parts(circuit: Circuit, survey: dict) -> dict:
    """{ref: the anchor} for each two-pin part from a filtered rail to ground that no
    anchor pin carries (`survey` gives it no pin): an output cap on a rail fed back
    through a divider, so no chip pin is on it (ltc1624-step-down-3v3-2a's C6 and C7,
    lm3478-boost-5v's C2 and C3). It stands on the output filter's rail row with the
    caps a pin does carry; without an owner it went to the spare row as hanging off
    no chip. SCH_FILTER_CAPS=0 off."""
    if os.environ.get("SCH_FILTER_CAPS", "1") == "0":
        return {}
    rails: dict = {}
    posts: dict = {}
    for ref, (t, pin) in survey.items():
        near = circuit.net_of(*pin) if pin is not None else None
        if near is not None and is_output_filter(circuit, ref, t, near):
            rail = net_of_far(circuit, ref, near)
            rails.setdefault(rail.name, pin[0])
            post = post_filter(circuit, rail)     # and the post filter's far rail, its part too
            if post is not None:
                rails.setdefault(post[3].name, pin[0])
                posts[post[0]] = pin[0]
    out = {r: a for r, a in posts.items() if r in survey and survey[r][1] is None}
    for net in circuit.nets:
        if net.name not in rails:
            continue
        for chain in filter_columns(circuit, net):
            for r, _a, _b in chain:
                if r in survey and survey[r][1] is None:
                    out[r] = rails[net.name]
    return out


def net_of_far(circuit: Circuit, ref: str, near_net: Net) -> Net:
    part = circuit.parts[ref]
    a, b = two_pins(part, circuit)
    return circuit.net_of(ref, b.number) if circuit.net_of(ref, a.number) is near_net else circuit.net_of(ref, a.number)

def rail_name(circuit: Circuit, ref: str) -> str:
    (a, na), (b, nb) = two_nets(circuit, circuit.parts[ref])
    return (na if cap_head(circuit, ref, a, b) is a else nb).name


def made_block(circuit: Circuit, refs=None):
    """Passives alone that are one rail made on the sheet and nothing else (a
    shunt reference: the feed from its supply, the node, the 431 and its cap
    to ground; a rail's RC filter: the resistor from the supply, the node,
    the cap to ground): (net name, the made rail) or None. The node need not
    be a `reference` here: with nothing else on the tile, a supply fed
    through one part with parts to ground under it is this column. The placer draws the
    column as the whole tile (pinblocks._made_block) and the checker holds
    it to made-rail: one test, read in both places."""
    parts = {r for r in (refs if refs is not None else circuit.parts) if r in circuit.parts}
    if not parts or any(circuit.parts[r].kind in ("ic", "connector") for r in parts):
        return None
    mades = {n: m for n, m in made_rails(circuit, any_rail=True).items()
             if ({m["up"][0]} | {d[0] for d in m["down"]}) == parts}
    if len(mades) != 1:
        return None
    return next(iter(mades.items()))


def rail_filter(circuit: Circuit, refs=None):
    """A filter between two rails with its caps under its ends (a ferrite bead splitting
    an analogue rail off a digital one, an LC input filter): the series part, and for
    each of its two ends (its pin, the rail's name, the parts from that rail to ground).
    None when the parts are anything else.

    Templates: "a part lying flat between two supply symbols, both standing up", with
    each end's bulk under it, grounds on one baseline. Read part by part it was three
    templates and three islands -- the bead rail-to-rail, each cap a bypass in a column
    of its own with a rail symbol of its own over it (rail-ferrite)."""
    parts = [circuit.parts[r] for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    if any(p.kind == "connector" for p in parts) or len(parts) < 2:
        return None
    series = []
    for p in parts:
        # two pins apiece is the whole test: the checker reads one of them as the tile's
        # stand-in anchor and calls it an ic, so a `kind` test would answer differently
        # in the two places
        if len(p.comp.symbol.pins) != 2:
            return None
        a, b = two_pins(p, circuit)
        na, nb = circuit.net_of(p.ref, a.number), circuit.net_of(p.ref, b.number)
        if na is None or nb is None:
            return None
        if kind(na) == "vcc" and kind(nb) == "vcc" and na is not nb:
            series.append((p, a, b, na, nb))
    if len(series) != 1:
        return None
    p, a, b, na, nb = series[0]
    ends = {na.name: [], nb.name: []}
    for q in parts:
        if q is p:
            continue
        qa, qb = two_pins(q, circuit)
        ka, kb = circuit.net_of(q.ref, qa.number), circuit.net_of(q.ref, qb.number)
        top = qa if (ka is not None and ka.name in ends) else qb
        gnd = qb if top is qa else qa
        if circuit.net_of(q.ref, top.number) is None or circuit.net_of(q.ref, top.number).name not in ends \
                or kind(circuit.net_of(q.ref, gnd.number)) != "gnd":
            return None
        ends[circuit.net_of(q.ref, top.number).name].append((q.ref, top.number, gnd.number))
    if not any(ends.values()):
        return None
    return p.ref, [(a.number, na.name, ends[na.name]), (b.number, nb.name, ends[nb.name])]


def pass_block(circuit: Circuit, refs=None):
    """A connector, one pass element and at most the bulk on its output (a
    cell's connector, its reverse-polarity FET, the rail's capacitor): the element is a three-pin part with a pin
    at each end and one on its side; one end is wired to a connector pin and
    to nothing else, the side pin is on ground, the other end is on a supply,
    and the connector's other pins are on ground. {"conn": ref, "pass": ref,
    "in": (conn pin, pass pin), "side": pin, "out": pin} or None. The placer
    lays the element on the connector pin's row (pinblocks._pass_block); the
    checker reads the tile by its ordinary rules, which that drawing meets."""
    parts = [circuit.parts[r] for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    conn = next((p for p in parts if p.kind == "connector"), None)
    els = [p for p in parts if p is not conn and len(p.comp.symbol.pins) == 3]
    caps = [p for p in parts if p is not conn and p not in els]
    if conn is None or len(els) != 1 or els[0].kind == "connector":
        return None
    el = els[0]
    nets = {q.number: circuit.net_of(el.ref, q.number) for q in el.comp.symbol.pins}
    if any(v is None for v in nets.values()):
        return None
    side = [q for q in el.comp.symbol.pins if nets[q.number].power and kind(nets[q.number]) == "gnd"]
    ends = [q for q in el.comp.symbol.pins if q not in side]
    if len(side) != 1 or len(ends) != 2 or ends[0].orientation != _OPPOSITE.get(ends[1].orientation):
        return None
    i = next((q for q in ends if not nets[q.number].power), None)
    o = next((q for q in ends if q is not i), None)
    if i is None or not nets[o.number].power or kind(nets[o.number]) != "vcc":
        return None
    link = [p for p in nets[i.number].pins if p[0] != el.ref]
    if len(link) != 1 or link[0][0] != conn.ref:
        return None
    for q in conn.comp.symbol.pins:
        if q.number == link[0][1]:
            continue
        n = circuit.net_of(conn.ref, q.number)
        if n is None or not n.power or kind(n) != "gnd":
            return None
    # what else stands on the tile: two-pin parts from the element's supply to ground (its bulk), each
    # hung from the row past the element
    hung = []
    for c in caps:
        if c.kind != "passive" or len(c.comp.symbol.pins) != 2:
            return None
        a, b = c.comp.symbol.pins
        na, nb = circuit.net_of(c.ref, a.number), circuit.net_of(c.ref, b.number)
        if na is nets[o.number] and nb is not None and nb.power and kind(nb) == "gnd":
            hung.append((c.ref, a.number, b.number))
        elif nb is nets[o.number] and na is not None and na.power and kind(na) == "gnd":
            hung.append((c.ref, b.number, a.number))
        else:
            return None
    return {"conn": conn.ref, "pass": el.ref, "in": (link[0][1], i.number), "side": side[0].number, "out": o.number,
            "hung": sorted(hung)}


def split_rails_block(circuit: Circuit, refs=None) -> list:
    """A connector bringing in a positive and a negative rail through a two-pin series
    part each (a Eurorack header's +12 V and -12 V, a Schottky per rail), each rail's
    caps to ground and nothing else: every connector pin is on ground or on a net
    holding only the connector's pins and one two-pin part, whose other net is a rail
    on the `power` line holding only it and two-pin parts to ground; at least one rail
    is negative (place.negative_rail) and one is not. [{"pin": the pin whose row
    carries it (its net's pin furthest from the middle of the connector's pins),
    "pins": the net's other pins, "part": ref, "near": pin, "far": pin, "rail": net
    name, "neg": bool, "caps": [(ref, rail pin, ground pin)]}] else []. Ground is the
    middle (the author 11/27): pinblocks._split_rails_block. SCH_SPLIT_RAILS=0 off."""
    from .place import negative_rail
    if os.environ.get("SCH_SPLIT_RAILS", "1") == "0":
        return []
    parts = [circuit.parts[r] for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    conns = [p for p in parts if p.kind == "connector"]
    if len(conns) != 1:
        return []
    conn = conns[0]
    rest = [p for p in parts if p is not conn]
    if not rest or any(p.kind != "passive" or len(p.comp.symbol.pins) != 2 for p in rest):
        return []
    mine = {p.ref for p in parts}
    sym = {q.number: q for q in conn.comp.symbol.pins}
    ys = [q.y for q in conn.comp.symbol.pins]
    mid = (min(ys) + max(ys)) / 2
    used: set = set()
    rows, seen = [], set()
    for q in conn.comp.symbol.pins:
        n = circuit.net_of(conn.ref, q.number)
        if n is None:
            return []
        if n.power:
            if kind(n) != "gnd" or getattr(n, "reference", ""):
                return []
            continue
        if n.name in seen:
            continue
        seen.add(n.name)
        others = [(r, x) for r, x in n.pins if r != conn.ref]
        if len(others) != 1 or others[0][0] not in mine:
            return []
        ref, near = others[0]
        part = circuit.parts[ref]
        far = next(k.number for k in part.comp.symbol.pins if k.number != near)
        rail = circuit.net_of(ref, far)
        if rail is None or not rail.power or kind(rail) != "vcc" or getattr(rail, "reference", ""):
            return []
        caps = []
        for r, x in rail.pins:
            if r == ref:
                continue
            if r not in mine or r == conn.ref:
                return []
            c = circuit.parts[r]
            g = next(k.number for k in c.comp.symbol.pins if k.number != x)
            gn = circuit.net_of(r, g)
            if gn is None or not gn.power or kind(gn) != "gnd":
                return []
            caps.append((r, x, g))
        used |= {ref} | {c[0] for c in caps}
        cp = sorted((x for r, x in n.pins if r == conn.ref), key=lambda x: -abs(sym[x].y - mid))
        rows.append({"pin": cp[0], "pins": cp[1:], "part": ref, "near": near, "far": far,
                     "rail": rail.name, "neg": negative_rail(rail), "caps": caps})
    if not rows or used != {p.ref for p in rest} or sorted(r["neg"] for r in rows) != [False, True] \
            or any(len(r["caps"]) != 1 for r in rows):
        return []
    pos, neg = (r for r in sorted(rows, key=lambda r: r["neg"]))
    return [pos, neg]


def rows_block(circuit: Circuit, refs=None) -> list:
    """Passives alone, two or more, each a two-pin part between two signal nets of its own that no
    other part of the tile touches (series resistors on a pair of outputs): [(ref, left pin, right pin)]
    in file order, else []. Each is a row of its own, flag, part, flag, and the rows stand in one column."""
    parts = [circuit.parts[r] for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    if len(parts) < 2 or any(p.kind != "passive" or len(p.comp.symbol.pins) != 2 for p in parts):
        return []
    mine = {p.ref for p in parts}
    out = []
    for p in parts:
        a, b = two_pins(p, circuit)
        for q in (a, b):
            n = circuit.net_of(p.ref, q.number)
            if n is None or n.power or any(r in mine and r != p.ref for r, _n in n.pins):
                return []
        # the net more of the circuit hangs on is where the signal comes from: on the left
        na, nb = circuit.net_of(p.ref, a.number), circuit.net_of(p.ref, b.number)
        if len(nb.pins) > len(na.pins) or (len(nb.pins) == len(na.pins) and b.number < a.number):
            a, b = b, a
        out.append((p.ref, a.number, b.number))
    return out


def twins(a: Part, b: Part) -> bool:
    """Two two-pin passives of one part (one ident and value, neither a
    split part's unit): a matched pair, drawn column for column when they
    stand on two neighbouring rows (pin-blocks.md, Twins)."""
    return a.ref != b.ref and a.kind == b.kind == "passive" and not a.unit and not b.unit \
        and len(a.comp.symbol.pins) == len(b.comp.symbol.pins) == 2 \
        and (a.ident, a.value) == (b.ident, b.value) and bool(a.ident or a.value)


def ladder_block(circuit: Circuit, refs=None, choke: str | None = None, stop: tuple | None = None) -> dict | None:
    """Passives alone between two rows (a termination on a pair: an output
    pair's 100 Ω across it at each end, a Y of two resistors to a node with
    its third part to ground, a series cap on each row on to the receiver):
    the first two flag lines name the two rows' left ends, each row runs on
    through the parts that lie on it, and what stands between the rows
    stands there, nearest the driver first. None when the parts are
    anything else. {"rows": [[net, ...], [net, ...]], "items": [...],
    "right": [net, ...]}; an item is ("rung", ref, pin on the top row, pin
    on the bottom row, (top index, bottom index)), ("y", (ref, top-row pin,
    node pin), (ref, bottom-row pin, node pin), node, [(tail, node pin,
    supply pin), ...], (top index, bottom index)), ("series",
    {row: (ref, near pin, far pin)}) or, with `choke` (a two-winding part,
    feed_block's), ("choke", ref, (top in, top out), (bottom in, bottom
    out)), both rows on through it. `stop`: the two nets the rows must end
    on (a module's input pins), where the receiver's flags are not asked.
    SCH_LADDER=0: None."""
    if os.environ.get("SCH_LADDER", "1") == "0":
        return None
    parts = [circuit.parts[r] for r in (refs if refs is not None else circuit.parts) if r in circuit.parts and r != choke]
    if len(parts) < 2 or any(p.kind != "passive" or len(p.comp.symbol.pins) != 2 for p in parts):
        return None
    mine = {p.ref for p in parts}
    windings = _windings(circuit, choke) if choke else None
    if choke and windings is None:
        return None
    terms = [n for n in (getattr(circuit, "terminals", None) or {})]
    nets = {n.name: n for n in circuit.nets}
    flagged = [t for t in terms if t in nets and not nets[t].power and any(r in mine for r, _n in nets[t].pins)]
    if len(flagged) < 2:
        return None
    # the two rows' left ends are a pair: one direction on both (a driver's two outputs, a
    # receiver's two inputs); a chain from an input to an output is not two rows
    dirs = getattr(circuit, "terminals", {})
    if (dirs.get(flagged[0]) or ("",))[0] != (dirs.get(flagged[1]) or ("",))[0]:
        return None
    boundary = {circuit.net_of(*p).name for p in getattr(circuit, "flag_pins", ()) if circuit.net_of(*p) is not None}
    ends: dict = {}
    for p in parts:
        a, b = two_pins(p, circuit)
        na, nb = circuit.net_of(p.ref, a.number), circuit.net_of(p.ref, b.number)
        if na is None or nb is None or na.name == nb.name:
            return None
        ends[p.ref] = ((a.number, na.name), (b.number, nb.name))
    power = {n.name for n in circuit.nets if n.power}
    rows = [[flagged[0]], [flagged[1]]]
    used: set = set()
    items: list = []
    seen = {flagged[0], flagged[1]}

    def on(ref, net):
        (pa, na), (pb, nb) = ends[ref]
        return pa if na == net else pb if nb == net else None

    def other(ref, net):
        (pa, na), (pb, nb) = ends[ref]
        return (pb, nb) if na == net else (pa, na)

    order = [p.ref for p in parts]
    for _step in range(len(parts) + 1):
        top, bot = rows[0][-1], rows[1][-1]
        it = (len(rows[0]) - 1, len(rows[1]) - 1)
        here: list = []
        for r in order:
            if r in used:
                continue
            if on(r, top) and on(r, bot):
                here.append((order.index(r), ("rung", r, on(r, top), on(r, bot), it)))
        # a Y: one part from each row to a node of its own, that node's other parts to a supply
        for r in order:
            if r in used or not on(r, top):
                continue
            xp, x = other(r, top)
            if x in power or x in seen or x in flagged or x in boundary:
                continue
            on_x = [q for q, _n in nets[x].pins if q != choke]
            if any(q not in mine for q in on_x):
                return None
            if choke and len(on_x) != len(nets[x].pins):
                continue
            b = [q for q in on_x if q != r and q not in used and on(q, bot)]
            tails = [q for q in on_x if q != r and q not in b]
            if len(b) != 1 or not tails or any(other(q, x)[1] not in power for q in tails):
                continue
            b = b[0]
            item = ("y", (r, on(r, top), xp), (b, on(b, bot), on(b, x)), x,
                    [(q, on(q, x), other(q, x)[0]) for q in tails], it)
            here.append((min(order.index(r), order.index(b)), item))
        # twins: one part from each row to one node and nothing else on it but its flag (an
        # output pair's two RL/2 halves meeting at the VOS node), the two of one part number. They lie on their rows column for column, their far
        # ends joined by one wire, the node off it (pinblocks._ladder_block). Read as a
        # series part and a rung, the second stood from the first one's far node down to
        # its row (fin1019-driver-dc-test's R2). SCH_LADDER_TWINS=0 off
        if os.environ.get("SCH_LADDER_TWINS", "1") != "0" and not choke:
            for r in order:
                if r in used or not on(r, top):
                    continue
                xp, x = other(r, top)
                # (a rail node is not one: each part to a rail is a hang with a symbol of its own)
                if x in seen or x in rows[0] or x in rows[1] or x not in nets or x in power:
                    continue
                on_x = [q for q, _n in nets[x].pins]
                b = [q for q in on_x if q != r and q not in used and on(q, bot)]
                if len(on_x) != 2 or len(b) != 1 or not twins(circuit.parts[r], circuit.parts[b[0]]):
                    continue
                b = b[0]
                here.append((min(order.index(r), order.index(b)),
                             ("pair", (r, on(r, top), xp), (b, on(b, bot), on(b, x)), x, [], it)))
        here.sort(key=lambda t: t[0])
        for _k, item in here:
            refs_ = [item[1]] if item[0] == "rung" else [item[1][0], item[2][0]] + [t[0] for t in item[4]]
            if any(q in used for q in refs_):
                continue
            used.update(refs_)
            if item[0] in ("y", "pair"):
                seen.add(item[3])
            if item[0] == "pair":
                rows[0].append(item[3])
                rows[1].append(item[3])
            items.append(item)
        # both rows on through a choke's two windings
        if windings and choke not in used:
            (ta, tb), (ba, bb) = windings
            if circuit.net_of(choke, ta) is not None and circuit.net_of(choke, ta).name == top \
                    and circuit.net_of(choke, ba) is not None and circuit.net_of(choke, ba).name == bot \
                    and circuit.net_of(choke, tb) is not None and circuit.net_of(choke, bb) is not None:
                used.add(choke)
                for row, q in ((0, tb), (1, bb)):
                    n2 = circuit.net_of(choke, q).name
                    seen.add(n2)
                    rows[row].append(n2)
                items.append(("choke", choke, (ta, tb), (ba, bb)))
                continue
        # what lies on each row past them: one part from the row's net to a net of its own; the
        # bottom row's taken after the top's, so a part across to the top row's new net is a rung
        step: dict = {}
        for row, net in ((0, top), (1, bot)):
            nxt = [r for r in order if r not in used and on(r, net) and other(r, net)[1] not in power
                   and other(r, net)[1] not in seen and other(r, net)[1] not in rows[1 - row]
                   and not (row == 1 and 0 in step and other(r, net)[1] == other(step[0][0], top)[1])]
            if len(nxt) > 1:
                return None
            if nxt:
                r = nxt[0]
                step[row] = (r, on(r, net), other(r, net)[0])
        if not step:
            break
        for row, (r, near, far) in step.items():
            used.add(r)
            n2 = other(r, rows[row][-1])[1]
            seen.add(n2)
            rows[row].append(n2)
        items.append(("series", step))
    if used != mine | ({choke} if choke else set()) or not any(i[0] != "series" for i in items):
        return None
    if stop is not None:
        if (rows[0][-1], rows[1][-1]) != tuple(stop):
            return None
        right = []
    else:
        right = [t for t in flagged[2:]]
        lasts = {rows[0][-1], rows[1][-1]}
        if any(t not in lasts or t in (rows[0][0], rows[1][0]) for t in right):
            return None
    # a Y's tail stands down past the bottom row's end (or up past the top's, to a rail): the row
    # it crosses must end at the Y
    for k, item in enumerate(items):
        if item[0] != "y" or not item[4]:
            continue
        later = items[k + 1:]
        for _t, _xn, sp in item[4]:
            down = kind(circuit.net_of(_t, sp)) != "vcc"
            row = 1 if down else 0
            if any(i[0] != "series" or row in i[1] for i in later) or rows[row][-1] in right or stop is not None:
                return None
    return {"rows": rows, "items": items, "right": right}


def _windings(circuit: Circuit, ref: str):
    """A four-pin part drawn as two windings, two pins a side, each upper left
    pin level with an upper right one: ((upper in, upper out), (lower in,
    lower out)), the in pins on the left; else None."""
    p = circuit.parts.get(ref)
    if p is None or len(p.comp.symbol.pins) != 4:
        return None
    left = sorted((q for q in p.comp.symbol.pins if q.orientation == "left"), key=lambda q: q.y)     # part units: y down
    right = sorted((q for q in p.comp.symbol.pins if q.orientation == "right"), key=lambda q: q.y)
    if len(left) != 2 or len(right) != 2 or any(abs(a.y - b.y) > 1e-6 for a, b in zip(left, right)):
        return None
    return (left[0].number, right[0].number), (left[1].number, right[1].number)


def feed_block(circuit: Circuit, refs=None) -> dict | None:
    """A module fed from a pair of input flags through a two-row network (a
    mains front end: L and N in, the fuse on L, the varistor and the X cap
    across, the common-mode choke, the module's AC pins; the output cap
    across the module's outputs): {"module": ref, "ladder": ladder_block's
    dict (with the choke), "inputs": (upper pin, lower pin), "outputs": [pin,
    ...] top to bottom, "out": [(ref, upper-net pin, lower-net pin), ...]},
    else None. The module is the one chip with exactly two pins on its left,
    on the two rows' last nets, the upper on the top row; every other pin on
    its right. SCH_FEED=0: None."""
    if os.environ.get("SCH_FEED", "1") == "0":
        return None
    refs = [r for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    # a choke by its reference (L, FL, T) and its two windings; a module with two pins a side is no choke
    is_choke = lambda r: re.match(r"(L|FL|T)\d", r) is not None and _windings(circuit, r) is not None
    chokes = [r for r in refs if circuit.parts[r].kind != "passive" and is_choke(r)]
    chips = [r for r in refs if circuit.parts[r].kind in ("ic", "connector") and r not in chokes]
    if len(chips) != 1 or len(chokes) > 1:
        return None
    m = circuit.parts[chips[0]]
    left = sorted((q for q in m.comp.symbol.pins if q.orientation == "left"), key=lambda q: q.y)     # part units: y down
    right = sorted((q for q in m.comp.symbol.pins if q.orientation == "right"), key=lambda q: q.y)
    if len(left) != 2 or len(right) + 2 != len(m.comp.symbol.pins) or not right:
        return None
    nl = [circuit.net_of(m.ref, q.number) for q in left]
    nr = [circuit.net_of(m.ref, q.number) for q in right]
    if any(n is None or n.power for n in nl) or any(n is None for n in nr):
        return None
    outs, rest = [], []
    rnames = [n.name for n in nr]
    for r in refs:
        if r == m.ref or r in chokes:
            continue
        p = circuit.parts[r]
        if p.kind == "passive" and len(p.comp.symbol.pins) == 2:
            a, b = two_pins(p, circuit)
            na, nb = circuit.net_of(r, a.number), circuit.net_of(r, b.number)
            if na is not None and nb is not None and na.name in rnames and nb.name in rnames and na.name != nb.name:
                hi, lo = (a, b) if rnames.index(na.name) < rnames.index(nb.name) else (b, a)
                outs.append((r, hi.number, lo.number))
                continue
        rest.append(r)
    lad = ladder_block(circuit, rest + chokes, choke=chokes[0] if chokes else None, stop=(nl[0].name, nl[1].name))
    if lad is None:
        return None
    return {"module": m.ref, "ladder": lad, "inputs": (left[0].number, left[1].number),
            "outputs": [q.number for q in right], "out": outs}


def windings_of(part: Part):
    """A transformer drawn as two windings facing each other: two pins on the
    left (the primary), two or three on the right (the secondary, a centre tap
    between its ends), nothing else. ((left top, left bottom), (right top,
    tap or None, right bottom)) by the symbol's own y (part units: y down),
    else None."""
    pins = part.comp.symbol.pins
    if re.match(r"T\d", part.ref) is None or len(pins) not in (4, 5):
        return None
    left = sorted((q for q in pins if q.orientation == "left"), key=lambda q: q.y)
    right = sorted((q for q in pins if q.orientation == "right"), key=lambda q: q.y)
    if len(left) != 2 or len(right) + 2 != len(pins):
        return None
    if len(right) == 3 and not (right[0].y < right[1].y < right[2].y):
        return None
    return (left[0].number, left[1].number), \
        (right[0].number, right[1].number if len(right) == 3 else None, right[-1].number)


def input_transformer(circuit: Circuit, refs=None) -> dict | None:
    """A transformer coupling a source into an amplifier's two inputs (a
    signal transformer ahead of an instrumentation amplifier): its primary's
    two ends are flags of the block alone, each secondary end is one net with
    one input pin of the one chip, a centre tap (if any) is on ground. {"t":
    ref, "amp": ref, "primary": (pin, pin), "secondary": [(T pin, amp pin),
    (T pin, amp pin)], "tap": pin or None}, else None. SCH_INPUT_XFMR=0: None."""
    if os.environ.get("SCH_INPUT_XFMR", "1") == "0":
        return None
    refs = [r for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    ts = [r for r in refs if windings_of(circuit.parts[r]) is not None]
    chips = [r for r in refs if circuit.parts[r].kind in ("ic", "connector") and r not in ts]
    if len(ts) != 1 or len(chips) != 1:
        return None
    t, u = ts[0], chips[0]
    (la, lb), (ra, tap, rb) = windings_of(circuit.parts[t])
    terms = getattr(circuit, "terminals", None) or {}
    for q in (la, lb):
        n = circuit.net_of(t, q)
        if n is None or n.power or [tuple(p) for p in n.pins] != [(t, q)] or n.name not in terms:
            return None
    sec = []
    for q in (ra, rb):
        n = circuit.net_of(t, q)
        if n is None or n.power or len(n.pins) != 2 or n.name in terms:
            return None
        other = [tuple(p) for p in n.pins if tuple(p) != (t, q)]
        if len(other) != 1 or other[0][0] != u:
            return None
        up = next((p for p in circuit.parts[u].comp.symbol.pins if p.number == other[0][1]), None)
        if up is None or up.orientation != "left":
            return None
        sec.append((q, other[0][1]))
    if tap is not None:
        n = circuit.net_of(t, tap)
        if n is not None and kind(n) != "gnd":
            return None
    # nothing else on the transformer's nets: every other part is the amplifier's own
    return {"t": t, "amp": u, "primary": (la, lb), "secondary": sec, "tap": tap}


THYRISTOR_ENDS = {"A", "K", "A1", "A2", "MT1", "MT2", "T1", "T2"}


def thyristor(part: Part):
    """A three-pin switch drawn standing with its gate on the left, near the
    lower terminal: a triac (A2 over A1) or an SCR (anode over cathode).
    (up pin, down pin, gate pin), else None. The lower terminal is the one
    the gate is fired against (A1, the cathode)."""
    pins = part.comp.symbol.pins
    if part.kind == "passive" or len(pins) != 3:
        return None
    by = {q.orientation: q for q in pins}
    if set(by) != {"up", "down", "left"}:
        return None
    up, down, g = by["up"], by["down"], by["left"]
    if (g.name or "").upper() not in ("G", "GATE") or (up.name or "").upper() not in THYRISTOR_ENDS \
            or (down.name or "").upper() not in THYRISTOR_ENDS:
        return None
    if g.y <= (up.y + down.y) / 2:                  # part units: y down; the gate sits by the lower terminal
        return None
    return up.number, down.number, g.number


def switch_block(circuit: Circuit, refs=None) -> dict | None:
    """A driver chip firing one thyristor, or an inverse-parallel pair, that
    switches between two flagged line nets (an optotriac and its power triac,
    a snubber and a varistor across it; an optocoupler's two outputs on two
    SCRs' gates): {"driver": ref, "top": net, "bottom": net, "qs": [(ref, up
    pin, down pin, gate pin, flipped)], "gate_parts": {q: [(ref, gate-net
    pin, line pin, "top"|"bottom")]}, "links": [(driver pin, series part or
    None, its near pin, its far pin, "gate" q | "top" | "bottom")], "across":
    [("rung", ref, top pin, bottom pin) | ("pair", (ref, top pin, node pin),
    (ref, node pin, bottom pin), node)], "rest": [refs drawn with the
    driver]}, else None. The top line is the earlier of the two in the flag
    lines; a thyristor whose lower terminal is on the top line stands
    mirrored, its gate near the top. Each gate is wired to a pin on the
    driver's right side, straight or through one series part; a gate's own
    parts (a resistor, a diode to its terminal) go from the gate to a line.
    SCH_SWITCH=0: None."""
    if os.environ.get("SCH_SWITCH", "1") == "0":
        return None
    refs = [r for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    qs = [r for r in refs if thyristor(circuit.parts[r]) is not None]
    if not 1 <= len(qs) <= 2:
        return None
    terms = list(getattr(circuit, "terminals", None) or {})
    nets = {n.name: n for n in circuit.nets}
    shapes = {q: thyristor(circuit.parts[q]) for q in qs}
    lines: list = []
    for q in qs:
        up, down, _g = shapes[q]
        for x in (up, down):
            n = circuit.net_of(q, x)
            if n is None or n.power or n.name not in terms:
                return None
            if n.name not in lines:
                lines.append(n.name)
    if len(lines) != 2:
        return None
    top, bottom = sorted(lines, key=terms.index)
    q_out, gates = [], {}
    for q in qs:
        up, down, g = shapes[q]
        if circuit.net_of(q, up).name == circuit.net_of(q, down).name:
            return None
        flipped = circuit.net_of(q, down).name == top
        gn = circuit.net_of(q, g)
        if gn is None or gn.power or gn.name in terms or gn.name in lines or gn.name in gates.values():
            return None
        gates[q] = gn.name
        q_out.append((q, up, down, g, flipped))
    chips = [r for r in refs if circuit.parts[r].kind in ("ic", "connector") and r not in qs]
    drivers = {r for r in chips for gname in gates.values() for r2, _n in nets[gname].pins if r2 == r}
    stage_nets = set(lines) | set(gates.values())
    used = set(qs)
    gate_parts: dict = {q: [] for q in qs}
    across, links = [], []
    two = lambda r: circuit.parts[r].kind == "passive" and len(circuit.parts[r].comp.symbol.pins) == 2
    def ends(r):
        a, b = two_pins(circuit.parts[r], circuit)
        na, nb = circuit.net_of(r, a.number), circuit.net_of(r, b.number)
        return (a.number, na), (b.number, nb)
    # a gate's own parts, and what stands across the two lines
    for r in refs:
        if r in used or not two(r):
            continue
        (pa, na), (pb, nb) = ends(r)
        if na is None or nb is None:
            continue
        names = (na.name, nb.name)
        if set(names) == {top, bottom}:
            across.append(("rung", r, pa if na.name == top else pb, pb if na.name == top else pa))
            used.add(r)
            continue
        for q, gname in gates.items():
            if gname in names and (set(names) - {gname}) & {top, bottom}:
                gp, lp, ln = (pa, pb, nb.name) if na.name == gname else (pb, pa, na.name)
                gate_parts[q].append((r, gp, lp, "top" if ln == top else "bottom"))
                used.add(r)
                break
    # a series pair across the lines through a node of its own (a snubber's R and C)
    for r in refs:
        if r in used or not two(r):
            continue
        (pa, na), (pb, nb) = ends(r)
        if na is None or nb is None:
            continue
        for (lp, ln), (xp, xn) in (((pa, na), (pb, nb)), ((pb, nb), (pa, na))):
            if ln.name not in (top, bottom) or xn.power or xn.name in terms or len(xn.pins) != 2:
                continue
            mate = next((r2 for r2, _n in xn.pins if r2 != r), None)
            if mate is None or mate in used or mate not in refs or not two(mate):
                continue
            (ma, mna), (mb, mnb) = ends(mate)
            mx, (mp, mn) = ((ma, (mb, mnb)) if mna is not None and mna.name == xn.name else (mb, (ma, mna)))
            other = bottom if ln.name == top else top
            if mn is None or mn.name != other:
                continue
            first, second = ((r, lp, xp), (mate, mx, mp)) if ln.name == top else ((mate, mp, mx), (r, xp, lp))
            across.append(("pair", first, second, xn.name))
            used |= {r, mate}
            stage_nets.add(xn.name)
            break
    # the driver: one chip on the gates, its pins there on its right side, straight or through one
    # series part
    if len(drivers) != 1:
        drv_pins = set()
        for gname in gates.values():
            for r, x in nets[gname].pins:
                if r in used or r not in refs or not two(r):
                    continue
                (pa, na), (pb, nb) = ends(r)
                far = nb if na.name == gname else na
                drv_pins |= {r2 for r2, _x in far.pins if r2 in chips}
        drivers = drivers | drv_pins
    if len(drivers) != 1:
        return None
    d = next(iter(drivers))
    side = {q.number: q.orientation for q in circuit.parts[d].comp.symbol.pins}
    dests = {gname: ("gate", q) for q, gname in gates.items()}
    dests[top], dests[bottom] = ("top",), ("bottom",)
    for q in circuit.parts[d].comp.symbol.pins:
        n = circuit.net_of(d, q.number)
        if n is None or n.power:
            continue
        if n.name in (top, bottom):
            return None                              # a line on the driver's own pin: not this shape
        if n.name in gates.values():
            if side[q.number] != "right" or any(r2 == d and x2 != q.number for r2, x2 in n.pins):
                return None
            links.append((q.number, None, None, None, dests[n.name]))
            continue
        others = [(r2, x2) for r2, x2 in n.pins if r2 != d]
        if len(others) == 1 and others[0][0] not in used and others[0][0] in refs and two(others[0][0]) \
                and len(n.pins) == 2:
            s = others[0][0]
            (pa, na), (pb, nb) = ends(s)
            near, (far, fn) = (pa, (pb, nb)) if na.name == n.name else (pb, (pa, na))
            if fn is not None and fn.name in dests:
                if side[q.number] != "right":
                    return None
                links.append((q.number, s, near, far, dests[fn.name]))
                used.add(s)
                stage_nets.add(n.name)
    if {l[4][1] for l in links if l[4][0] == "gate"} != set(qs) or len([l for l in links if l[4][0] == "gate"]) != len(qs):
        return None
    used.add(d)
    rest = [r for r in refs if r not in used]
    # what is drawn with the driver touches none of the switch's nets
    for r in rest:
        for q in circuit.parts[r].comp.symbol.pins:
            n = circuit.net_of(r, q.number)
            if n is not None and n.name in stage_nets:
                return None
    for gname in stage_nets:
        if gname in nets and any(r not in refs for r, _x in nets[gname].pins):
            return None
    if len(qs) == 2:
        # an inverse-parallel pair: one stands, the other mirrored, each gate's parts to its own
        # lower terminal's line
        if q_out[0][4] == q_out[1][4]:
            return None
        for q, _u, _dn, _g, fl in q_out:
            if any(side_ != ("top" if fl else "bottom") for _r, _gp, _lp, side_ in gate_parts[q]):
                return None
    return {"driver": d, "top": top, "bottom": bottom, "qs": q_out, "gate_parts": gate_parts,
            "links": links, "across": across, "rest": rest}


def divider_block(circuit: Circuit, refs=None) -> dict | None:
    """Passives alone that are a divider from a rail to ground with its tap led
    out through a series part to a flag (an enable divider: VIN, R1, the node,
    R2 to ground, R3 on to EN, a clamp from the node to ground): {"top": (ref,
    rail pin, node pin), "leg": (ref, node pin, ground pin), "node": net,
    "hangs": [(ref, node pin, supply pin), ...], "out": (ref, node pin, flag
    pin)}, else None. The leg is the first resistor from the node to ground
    in the file, else the first part. SCH_DIVIDER=0: None."""
    if os.environ.get("SCH_DIVIDER", "1") == "0":
        return None
    parts = [circuit.parts[r] for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    if len(parts) < 3 or any(p.kind != "passive" or len(p.comp.symbol.pins) != 2 for p in parts):
        return None
    mine = {p.ref for p in parts}
    terms = set(getattr(circuit, "terminals", None) or {})
    ends = {}
    for p in parts:
        a, b = two_pins(p, circuit)
        na, nb = circuit.net_of(p.ref, a.number), circuit.net_of(p.ref, b.number)
        if na is None or nb is None or na.name == nb.name:
            return None
        ends[p.ref] = ((a.number, na), (b.number, nb))
    rail_ends = [(r, e) for r, es in ends.items() for e in es if kind(e[1]) == "vcc"]
    if len(rail_ends) != 1:
        return None
    top, (tp, rail) = rail_ends[0]
    np_, node = next(e for e in ends[top] if e[1] is not rail)
    boundary = {circuit.net_of(*p).name for p in getattr(circuit, "flag_pins", ()) if circuit.net_of(*p) is not None}
    if node.power or node.name in terms or node.name in boundary or any(r not in mine for r, _n in node.pins):
        return None
    on_node = [r for r, _n in node.pins if r != top]
    downs, outs = [], []
    for r in on_node:
        (pa, na), (pb, nb) = ends[r]
        near, (fp, fn) = (pa, (pb, nb)) if na is node else (pb, (pa, na))
        if kind(fn) == "gnd":
            downs.append((r, near, fp))
        elif not fn.power and fn.name in terms and [q for q, _n in fn.pins] == [r]:
            outs.append((r, near, fp))
        else:
            return None
    if not downs or len(outs) != 1 or len(on_node) + 1 != len(parts):
        return None
    leg = next((d for d in downs if d[0].startswith("R")), downs[0])
    return {"top": (top, tp, np_), "leg": leg, "node": node.name,
            "hangs": [d for d in downs if d is not leg], "out": outs[0]}


def pot_pins(circuit: Circuit, part: Part | None):
    """(wiper, one end, the other end), symbol pins, of a potentiometer: a passive with three
    wired pins, two leaving its body opposite ways and the third, the wiper, leaving from
    between them across that line. A pin on no net (an RK09's mounting lug) is not one of
    them. None for anything else, and for a part filed as no potentiometer whose ref says
    nothing either (a transistor's three pins leave the same ways)."""
    if part is None or part.kind not in ("passive", "ic"):
        return None
    if part.kind == "ic" and filed_kind(part) != "potentiometer" \
            and not re.match(r"(RV|VR|RP)\d", part.ref.upper()):
        return None
    live = [q for q in part.comp.symbol.pins if circuit.net_of(part.ref, q.number) is not None]
    if len(live) != 3:
        return None
    vert, horiz = {"up", "down"}, {"left", "right"}
    for w in live:
        ends = [q for q in live if q is not w]
        ways = {q.orientation for q in ends}
        if (ways == vert and w.orientation in horiz) or (ways == horiz and w.orientation in vert):
            nets = [circuit.net_of(part.ref, q.number) for q in live]
            if len({n.name for n in nets}) != 3:
                return None
            return w, ends[0], ends[1]
    return None


def _two_pin_far(circuit: Circuit, ref: str, net: Net):
    """(near pin, far pin, far net) of a two-pin passive with one end on `net`, else None."""
    p = circuit.parts.get(ref)
    if p is None or p.kind != "passive" or len(p.comp.symbol.pins) != 2:
        return None
    a, b = two_pins(p, circuit)
    na, nb = circuit.net_of(ref, a.number), circuit.net_of(ref, b.number)
    if na is None or nb is None or na.name == nb.name:
        return None
    if na.name == net.name:
        return a.number, b.number, nb
    if nb.name == net.name:
        return b.number, a.number, na
    return None


def pot_summer(circuit: Circuit, refs=None) -> dict | None:
    """An amplifier with pots across its summing node (docs/pin-blocks.md, The op amp's
    feedback row: a pot across the summing node; an active Baxandall): one unit whose
    other input rests on a quiet net, and two or more pots, each with its wiper on the
    inverting input's net S, directly or through one two-pin part, one end reaching a
    common input node X through a chain of two-pin parts and the other the output's net O
    through another, a part across either half of the pot (end to wiper) when the wiper
    goes through its part. X is a flag, or a flag's lead of series parts reaches it. The
    rest of the block (the supply unit, its caps) is the amplifier's own drawing.

    {"amp", "inv", "out", "S", "O", "X", "start", "lead": [(ref, near, far)],
     "rows": [{"pot", "in", "out", "wiper", "in_chain", "out_chain", "via", "across"}]}
    with the rows in file order, else None. SCH_POT_SUMMER=0: None."""
    if os.environ.get("SCH_POT_SUMMER", "1") == "0":
        return None
    refs = [r for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    pots = {}
    for r in refs:
        pp = pot_pins(circuit, circuit.parts[r])
        if pp is not None:
            pots[r] = pp
    if len(pots) < 2:
        return None
    amps = [r for r in refs if r not in pots and amp_shape(circuit.parts[r]) is not None
            and any(circuit.net_of(r, q) is not None for q in amp_shape(circuit.parts[r])[0])]
    if len(amps) != 1:
        return None
    u = amps[0]
    ins, outp = amp_shape(circuit.parts[u])
    O = circuit.net_of(u, outp)
    if O is None or O.power:
        return None
    on = lambda net: [r for r, _q in net.pins if r in refs]
    # the inverting input: the input whose net the pots' wipers reach
    found = None
    for inv in sorted(ins):
        S = circuit.net_of(u, inv)
        others = [circuit.net_of(u, q) for q in ins if q != inv]
        if S is None or S.power or not all(n is not None and n.power for n in others):
            continue
        found = (inv, S)
    if found is None:
        return None
    inv, S = found
    rows, used = [], {u}
    for r in [x for x in refs if x in pots]:
        w, e1, e2 = pots[r]
        wn = circuit.net_of(r, w.number)
        via, across = None, []
        if wn.name != S.name:
            parts_w = [x for x in on(wn) if x != r]
            to_s = [x for x in parts_w if (f := _two_pin_far(circuit, x, wn)) is not None and f[2].name == S.name]
            if len(to_s) != 1:
                return None
            f = _two_pin_far(circuit, to_s[0], wn)
            via = (to_s[0], f[0], f[1])
            ends = {circuit.net_of(r, e1.number).name, circuit.net_of(r, e2.number).name}
            for x in parts_w:
                if x == to_s[0]:
                    continue
                f = _two_pin_far(circuit, x, wn)
                if f is None or f[2].name not in ends:
                    return None
                across.append((x, f[0], f[1], f[2].name))
        rows.append([r, w.number, e1, e2, via, across])
        used.add(r)
        if via:
            used.add(via[0])
        used.update(a[0] for a in across)
    S_parts = {x for x in on(S)} - {u}
    if S_parts != {row[0] for row in rows if row[4] is None} | {row[4][0] for row in rows if row[4] is not None}:
        return None
    across_of = {row[0]: {a[0] for a in row[5]} for row in rows}

    def walk(net, first, stop):
        """Two-pin parts from `net` through `first` and on through bare nodes until `stop(net)`."""
        chain, cur, ref = [], net, first
        for _s in range(len(refs) + 1):
            f = _two_pin_far(circuit, ref, cur)
            if f is None or f[2].power or ref in used:
                return None
            chain.append((ref, f[0], f[1]))
            cur = f[2]
            if stop(cur):
                return chain, cur
            nxt = [x for x in on(cur) if x != ref]
            if len(nxt) != 1:
                return None
            ref = nxt[0]
        return None

    X = None
    for row in rows:
        r, wpin, e1, e2, via, across = row
        got = {}
        for e in (e1, e2):
            en = circuit.net_of(r, e.number)
            rest = [x for x in on(en) if x != r and x not in across_of[r]]
            if en.name == O.name:
                got[e.number] = ("out", [], en)
                continue
            if len(rest) != 1:
                return None
            # toward O, or toward the input node (the other pots' chains meet there)
            res = walk(en, rest[0], lambda n: n.name == O.name or len([x for x in on(n)]) > 2
                       or any(t[0] in pots and t[0] != r for t in n.pins))
            if res is None:
                return None
            chain, end = res
            got[e.number] = ("out" if end.name == O.name else "in", chain, end)
        kinds = sorted(v[0] for v in got.values())
        if kinds != ["in", "out"]:
            return None
        (ip, (_k, ic_, xn)), = [(k, v) for k, v in got.items() if v[0] == "in"]
        (op, (_k2, oc_, _o)), = [(k, v) for k, v in got.items() if v[0] == "out"]
        if X is None:
            X = xn
        elif X.name != xn.name:
            return None
        for c in ic_ + oc_:
            used.add(c[0])
        # the input chain read from X toward the pot, the output chain from the pot to O
        ic_ = [(c[0], c[2], c[1]) for c in reversed(ic_)]
        row[:] = [{"pot": r, "in": ip, "out": op, "wiper": wpin, "in_chain": ic_, "out_chain": oc_,
                   "via": via, "across": across}]
    if X is None or X.power or X.name == O.name:
        return None
    # the lead: from a flag, series parts through bare nodes to X
    flags = list(getattr(circuit, "terminals", None) or {})
    for q in getattr(circuit, "flag_pins", ()) or ():
        n = circuit.net_of(*q)
        if n is not None and not n.power and n.name not in flags:
            flags.append(n.name)
    rest = [x for x in on(X) if x not in used]
    lead, start = [], X.name
    if X.name not in flags:
        if len(rest) != 1:
            return None
        cur, ref = X, rest[0]
        for _s in range(len(refs) + 1):
            f = _two_pin_far(circuit, ref, cur)
            if f is None or f[2].power:
                return None
            lead.append((ref, f[1], f[0]))           # read from the flag toward X
            used.add(ref)
            cur = f[2]
            if cur.name in flags:
                break
            nxt = [x for x in on(cur) if x != ref]
            if len(nxt) != 1:
                return None
            ref = nxt[0]
        else:
            return None
        lead.reverse()
        start = cur.name
    elif rest:
        return None
    # the rest is the amplifier's own drawing: it touches none of the network's nets
    net_names = {S.name, O.name, X.name} | {circuit.net_of(r, q.number).name for r in used if r != u
                                           for q in circuit.parts[r].comp.symbol.pins
                                           if circuit.net_of(r, q.number) is not None
                                           and not circuit.net_of(r, q.number).power}
    for r in refs:
        if r in used:
            continue
        for q in circuit.parts[r].comp.symbol.pins:
            n = circuit.net_of(r, q.number)
            if n is not None and n.name in net_names:
                return None
    return {"amp": u, "inv": inv, "out": outp, "S": S.name, "O": O.name, "X": X.name, "start": start,
            "lead": lead, "rows": [row[0] for row in rows], "network": used - {u}}


def pot_rows(circuit: Circuit, refs=None) -> dict | None:
    """Passives alone, read from the input flag, that carry a pot (docs/pin-blocks.md,
    Templates: A pot as a divider on a row, A pot across two rows): a volume pot and a pan
    pot after it. {"start": net, "lead": [(ref, near, far)], "pot": (ref, fed pin, quiet pin,
    wiper pin), "out": ("row", chain, flag net) | ("rows", [fork part a, fork part b],
    steps)}, else None.

    The lead is the series parts lying on the row from the start flag, through bare nodes,
    to the pot's fed end; the pot's other end is on a quiet net (ground, a rail, a
    reference); its wiper's node leads on, either along one row of series parts to a flag,
    or forking through one two-pin part each onto two rows. Down the two rows, in step:
    ("rung", ref, top pin, bottom pin, wiper pin or None), a part across them (a pot whose
    wiper is on a quiet net, or a two-pin part); ("pair", (ref, near, far) on the top row,
    the same on the bottom), a series part on each. The rows end on their flags, the top row
    the one whose flag the file names first. SCH_POT_DIVIDER=0 and SCH_POT_ACROSS=0 each
    refuse their shape (and so the block)."""
    if os.environ.get("SCH_POT_DIVIDER", "1") == "0":
        return None
    refs = [r for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    parts = [circuit.parts[r] for r in refs]
    pots = {p.ref: pot_pins(circuit, p) for p in parts if pot_pins(circuit, p) is not None}
    if not pots or any(p.kind != "passive" and p.ref not in pots for p in parts):
        return None
    if any(p.ref not in pots and len(p.comp.symbol.pins) != 2 for p in parts):
        return None
    mine = set(refs)
    said = getattr(circuit, "terminals", None) or {}
    flagged = [t for t in said]
    for q in getattr(circuit, "flag_pins", ()) or ():
        n = circuit.net_of(*q)
        if n is not None and not n.power and n.name not in flagged:
            flagged.append(n.name)
    nets = {circuit.net_of(r, q.number).name: circuit.net_of(r, q.number) for r in refs
            for q in circuit.parts[r].comp.symbol.pins if circuit.net_of(r, q.number) is not None}
    flagged = [f for f in flagged if f in nets]
    ins = [t for t in flagged if isinstance(said.get(t), tuple) and said[t][0] == "in"]
    outs_said = [t for t in flagged if isinstance(said.get(t), tuple) and said[t][0] == "out"]
    starts = ins or [f for f in flagged if f not in outs_said]
    if not starts or nets[starts[0]].power:
        return None
    start = starts[0]
    used: set = set()
    on = lambda n: [r for r, _q in nets[n].pins if r in mine and r not in used]
    quiet = lambda n: n is not None and n.power

    def bare(n: str) -> bool:
        return n not in flagged and not nets[n].power

    # the lead: series parts through bare nodes to the pot's fed end
    lead, cur = [], start
    pot = None
    for _step in range(len(refs) + 1):
        here = on(cur)
        ps = [r for r in here if r in pots]
        if ps:
            if len(here) != 1:
                return None
            r = ps[0]
            w, e1, e2 = pots[r]
            n1, n2 = circuit.net_of(r, e1.number), circuit.net_of(r, e2.number)
            fed, q = (e1, e2) if n1.name == cur else (e2, e1) if n2.name == cur else (None, None)
            if fed is None or not quiet(circuit.net_of(r, q.number)):
                return None
            pot = (r, fed.number, q.number, w.number)
            used.add(r)
            break
        if len(here) != 1 or (cur != start and not bare(cur)):
            return None
        f = _two_pin_far(circuit, here[0], nets[cur])
        if f is None or f[2].power:
            return None
        lead.append((here[0], f[0], f[1]))
        used.add(here[0])
        cur = f[2].name
    if pot is None:
        return None
    wnet = circuit.net_of(pot[0], pot[3]).name
    if wnet in flagged and on(wnet):
        return None

    def row_on(n: str):
        """Series parts on from n through bare nodes to a flag: (chain, flag net) or None."""
        chain = []
        for _s in range(len(refs) + 1):
            if n in flagged and not on(n):
                return chain, n
            here = on(n)
            if len(here) != 1 or (chain and not bare(n) and n not in flagged):
                return None
            f = _two_pin_far(circuit, here[0], nets[n])
            if f is None or f[2].power:
                return None
            chain.append((here[0], f[0], f[1]))
            used.add(here[0])
            n = f[2].name
        return None

    here = on(wnet)
    if len(here) <= 1:
        got = row_on(wnet)
        if got is None or used != mine:
            return None
        return {"start": start, "lead": lead, "pot": pot, "out": ("row", got[0], got[1])}
    if len(here) != 2 or os.environ.get("SCH_POT_ACROSS", "1") == "0" or wnet in flagged:
        return None
    fork = []
    for r in here:
        f = _two_pin_far(circuit, r, nets[wnet])
        if f is None or f[2].power:
            return None
        fork.append((r, f[0], f[1], f[2].name))
        used.add(r)
    a, b = fork[0][3], fork[1][3]
    steps = []
    for _s in range(len(refs) + 1):
        rest_a, rest_b = on(a), on(b)
        if not rest_a and not rest_b:
            break
        rungs = []
        for r in rest_a:
            if r not in rest_b:
                continue
            if r in pots:
                w, e1, e2 = pots[r]
                ne = {circuit.net_of(r, e1.number).name: e1.number, circuit.net_of(r, e2.number).name: e2.number}
                if set(ne) != {a, b} or not quiet(circuit.net_of(r, w.number)):
                    return None
                rungs.append(("rung", r, ne[a], ne[b], w.number))
            else:
                f = _two_pin_far(circuit, r, nets[a])
                if f is None:
                    return None
                rungs.append(("rung", r, f[0], f[1], None))
        if rungs:
            steps += rungs
            used.update(s[1] for s in rungs)
            continue
        if len(rest_a) != 1 or len(rest_b) != 1:
            return None
        fa, fb = _two_pin_far(circuit, rest_a[0], nets[a]), _two_pin_far(circuit, rest_b[0], nets[b])
        if fa is None or fb is None or fa[2].power or fb[2].power:
            return None
        steps.append(("pair", (rest_a[0], fa[0], fa[1]), (rest_b[0], fb[0], fb[1])))
        used.update((rest_a[0], rest_b[0]))
        a, b = fa[2].name, fb[2].name
    if used != mine or a not in flagged or b not in flagged or a == b:
        return None
    if not any(s[0] == "rung" for s in steps):
        return None
    if flagged.index(b) < flagged.index(a):
        # the top row is the one whose flag the file names first (MIX_L over MIX_R)
        fork.reverse()
        steps = [("rung", s[1], s[3], s[2], s[4]) if s[0] == "rung" else ("pair", s[2], s[1]) for s in steps]
    return {"start": start, "lead": lead, "pot": pot,
            "out": ("rows", [f[:3] for f in fork], steps)}


def net_block(circuit: Circuit, refs=None) -> dict | None:
    """Passives alone that are a datasheet's network between flags (a ripple
    injection RC, a UVLO divider, a current-sense filter, a clock coupling),
    read as rows from the input flag, left to right: {"start": net, "nodes":
    {net: {"flag": bool, "items": [...]}}}, else None. Each node is a row;
    its items, in drawing order:

    ("drop", chain, "gnd" or "vcc"): a part, or a run of parts through bare
    nodes, from the row down to ground or up to a rail's symbol (a top row's
    only);
    ("rise", (ref, near, far), net): a part up off the row to a net that is
    only a flag (a bootstrap cap to BST);
    ("branch", chain, node, leg, beside): a run standing down off the row to
    a node with a row of its own under it; a divider's top leg when `leg`
    (the resistor from that node to ground) stands under it in its column,
    `beside` [(ref, near, far)] the parts across the top leg, beside it;
    ("over", path, mid, node, late): the parts across the series run to the
    next node, over the row ([(ref, near, far)]; `mid` the net between two of
    them, `late` [(ref, mid pin, far pin, net)] the parts from `mid` to a node
    drawn further on);
    last ("series", chain, node): the parts lying on the row to the next
    node, or ("out", (ref, near, far), net): one part lying on to a net that
    is only a flag. "bypass": [(ref, rail pin, ground pin)], the caps straight
    from a rail to ground, each under its own symbol past the rows.

    A node with a flag of its own ends its row with it, the start node
    excepted (its flag is the row's left end). A run of resistors to a node
    with a resistor to ground is a divider; of two runs to one node the
    longer lies on the row and the other stands over it, or beside a
    divider's top leg. A `draw` line naming a standing template (hang-to-
    ground, series-hang) keeps its part off the row, a lying one puts it on.
    Drawn off a stand-in, such a network kept one part and spared the rest
    ('series-then-flag on (R3, 1): not on a side pin blocks draws').
    SCH_NET_BLOCK=0: None."""
    if os.environ.get("SCH_NET_BLOCK", "1") == "0":
        return None
    refs = [r for r in (refs if refs is not None else circuit.parts) if r in circuit.parts]
    parts = [circuit.parts[r] for r in refs]
    if len(parts) < 2 or any(p.kind != "passive" or len(p.comp.symbol.pins) != 2 for p in parts):
        return None
    said_terms = getattr(circuit, "terminals", None) or {}
    ends = {}
    for p in parts:
        a, b = two_pins(p, circuit)
        na, nb = circuit.net_of(p.ref, a.number), circuit.net_of(p.ref, b.number)
        if na is None or nb is None or na.name == nb.name:
            return None
        ends[p.ref] = ((a.number, na), (b.number, nb))
    # a cap straight from a rail to ground is a bypass under its own symbol,
    # drawn past the rows (lm5007-self-bias's C1 under VCC); a network that is
    # only such caps and runs off a rail is the stand-in's (powerin-12v-testb's
    # caps under VOUT, flow-hall-pulse's pull-up): the rows take it only when
    # they draw what a stand-in cannot
    bypass = []
    for r in list(refs):
        es = ends[r]
        # a flagged rail is a row's node: its cap stands down off the row
        if sorted(kind(n) for _q, n in es) == ["gnd", "vcc"] and not any(n.name in said_terms for _q, n in es):
            (pa, na), (pb, nb) = es
            bypass.append((r, pa, pb) if kind(na) == "vcc" else (r, pb, pa))
            refs.remove(r)
    if not refs:
        return None
    nets = {n.name: n for r in refs for _q, n in ends[r]}
    # every net with a flag: the file's terminals and the block's boundary
    # (a net another block reaches, flagged at its edge)
    terms = [t for t in said_terms if t in nets]
    for q in getattr(circuit, "flag_pins", ()) or ():
        n = circuit.net_of(*q)
        if n is not None and n.name in nets and n.name not in terms and not n.power:
            terms.append(n.name)
    flagged = list(terms)
    if not flagged:
        return None
    ins = [t for t in flagged if isinstance(said_terms.get(t), tuple) and said_terms[t][0] == "in"]
    start = (ins or flagged)[0]
    if nets[start].power:
        # a run off a rail stands each part up to a symbol of its own: the
        # stand-in's (pic18f25k80-external-por's R1 and D1 under VDD)
        return None
    on: dict = {}                                 # net -> [refs on it], file order
    for r in refs:
        for _q, n in ends[r]:
            on.setdefault(n.name, []).append(r)
    said = draw_rules(circuit)

    def symbol(n: str) -> str | None:
        """'gnd' or 'vcc' for a net drawn as its symbol, else None."""
        net = nets[n]
        if n == start or n in terms or not net.power:
            return None
        return kind(net)

    def far(r: str, n: str) -> tuple:
        (pa, na), (pb, nb) = ends[r]
        return (pa, pb, nb.name) if na.name == n else (pb, pa, na.name)

    used: set = set()
    visited = {start}

    def run(n: str, r: str) -> tuple:
        """The parts from n through r and on through bare nodes (two parts,
        no flag): ([(ref, near, far)], the net it ends on)."""
        chain, cur, ref = [], n, r
        while True:
            near, fp, fn = far(ref, cur)
            chain.append((ref, near, fp))
            if (symbol(fn) or fn in terms or fn in visited or len(on[fn]) != 2
                    or any(x in used for x in on[fn] if x != ref)):
                return chain, fn
            nxt = next(x for x in on[fn] if x != ref)
            if any(x == nxt for x, _a, _b in chain):
                return chain, fn
            cur, ref = fn, nxt

    def resistors(chain) -> bool:
        return all(r.upper().startswith("R") for r, _a, _b in chain)

    def leg_of(e: str, skip: set):
        """The resistor from node e straight to ground: its divider's leg."""
        for r in on[e]:
            if r in used or r in skip or not r.upper().startswith("R"):
                continue
            near, fp, fn = far(r, e)
            if symbol(fn) == "gnd":
                return (r, near, fp)
        return None

    nodes: dict = {}
    queue, top = [start], {start}
    while queue:
        n = queue.pop(0)
        own_flag = n in terms and n != start
        groups: dict = {}                         # end net -> [chain, ...]
        drops = []
        for r in on[n]:
            if r in used:
                continue
            chain, e = run(n, r)
            if e == n:
                return None
            for x, _a, _b in chain:
                used.add(x)
            if symbol(e):
                # a part to a rail stands up to its symbol (lm5007-self-bias's D2
                # from VOUT to VCC); alone it is the stand-in's (a pull-up to +3V3)
                drops.append(("drop", chain, symbol(e)))
            elif e in visited:
                return None
            else:
                groups.setdefault(e, []).append(chain)
        branches, overs, cands, outs = [], [], [], []
        for e, chains in groups.items():
            if e in terms and len(on[e]) == 1 and len(chains) == 1 and len(chains[0]) == 1:
                outs.append((chains[0][0], e))
                continue
            div = [c for c in chains if resistors(c) and leg_of(e, {x for x, _a, _b in c}) is not None]
            if div:
                rest = [c for c in chains if c is not div[0]]
                if any(len(c) != 1 for c in rest):
                    return None
                branches.append([div[0], e, None, [c[0] for c in rest]])
            elif len(chains) > 1:
                chains = sorted(chains, key=lambda c: -len(c))
                cands.append((chains[0], e))
                overs += [("over", c, None, e, []) for c in chains[1:]]
            else:
                cands.append((chains[0], e))
        # a node reached through one part and joined to a sibling node by one
        # more: the two stand over the row to that sibling, which the row reaches
        for c, m in list(cands):
            if m in terms or len(c) != 1:
                continue
            links = [(r, *far(r, m)) for r in on[m] if r not in used]
            to_sib = [l for l in links if any(l[3] == e for _c, e in cands if e != m)]
            if len(to_sib) != 1 or any(symbol(l[3]) for l in links):
                continue
            r, near, fp, e = to_sib[0]
            late = [l for l in links if l is not to_sib[0]]
            if any(l[3] in visited or l[3] == e for l in late):
                return None
            used.update([r] + [l[0] for l in late])
            cands.remove((c, m))
            overs.append(("over", c + [(r, near, fp)], m, e, late))
            visited.add(m)
        series = None
        if not own_flag:
            named = lambda ce: said.get(ce[0][0][0], ("",))[0]
            pick = sorted([ce for ce in cands if named(ce) not in STANDS], key=lambda ce: named(ce) not in LIES)
            if pick:
                series = ("series", *pick[0])
                cands.remove(pick[0])
            elif outs and not cands:
                ch, e = outs.pop(0)
                series = ("out", ch, e)
        for c, e in cands:
            branches.append([c, e, None, []])
        if overs and (series is None or series[0] != "series" or n not in top
                      or any(o[3] != series[2] for o in overs)):
            return None
        # a rail or a flag up off a lower row would cross the row over it
        if n not in top and (outs or any(d[2] == "vcc" for d in drops)):
            return None
        items = drops + [("rise", ch, e) for ch, e in outs]
        for c, e, _leg, beside in branches:
            leg = leg_of(e, {x for x, _a, _b in c})
            if leg is not None:
                used.add(leg[0])
            items.append(("branch", c, e, leg, beside))
            visited.add(e)
            queue.append(e)
        items += overs
        if series:
            items.append(series)
            visited.add(series[2])
            if series[0] == "series":
                queue.append(series[2])
                if n in top:
                    top.add(series[2])
        nodes[n] = {"flag": n in terms, "items": items, "top": n in top}
    for nd in list(nodes.values()):
        for it in nd["items"]:
            if it[0] == "over" and any(l[3] not in nodes for l in it[4]):
                return None
    if used != set(refs):
        return None
    # a run with nothing to ground is a series row the stand-in draws already (water-input's R1, R2)
    if not any(it[0] == "drop" or (it[0] == "branch" and it[3] is not None)
               for nd in nodes.values() for it in nd["items"]):
        return None
    # one row with single parts down off it to a rail (a reset's RC with its
    # pull-up) is the stand-in's drawing, and signed so on many sheets: only a
    # network that needs a second row, a part over or up off the row, or a run
    # hanging whole is drawn here, or one whose file draws a part from a
    # passive's pin or a net (`draw R2 C1 series-then-hang R1.1`: the sense
    # filter as a row, uc3845-current-sense)
    opted = any(pin is not None and pin[0] in ends for _n, pin, _v in said.values()) or any(
        getattr(r, "verb", "") == "draw" and getattr(r, "net", "") in nets for r in getattr(circuit, "rules", ()) or ())
    # ... but parts alone from a flagged node to ground (a reset's button and
    # cap, a DAC's test load, an antenna coil with a tuning cap off each end)
    # hang side by side off the row, each down to its own symbol on one
    # baseline: off a stand-in the first lay on the row with its ground
    # hooked round sideways and the next stood in line under it
    # (stm32l151-reset's SW1, stm32g0b1-dac-load's C1). A crystal with its
    # load caps keeps the stand-in's pi drawing, signed on every sheet: the
    # crystal lies on the row and its caps already hang off its two pins.
    # SCH_GROUND_HANGS=0 off
    crystal = any("crystal" in " ".join(str(getattr(p.comp, a, "") or "") for a in
                                        ("component_type", "category", "description")).lower() for p in parts)
    # A flagged rail (nc7sb3157-test-ac-load's VI) is a rail's part, the
    # stand-in's hang to it: on the rows it lay on to the flag.
    railnet = any(n.power and kind(n) != "gnd" for n in nets.values())
    opted = opted or (os.environ.get("SCH_GROUND_HANGS", "1") != "0" and not bypass and not crystal and not railnet and all(
        it[0] != "drop" or it[2] == "gnd" for nd in nodes.values() for it in nd["items"]))
    if not opted and not any(it[0] in ("branch", "over", "rise") or (it[0] == "drop" and len(it[1]) > 1)
               for nd in nodes.values() for it in nd["items"]):
        return None
    # with a part to a rail, only a network that needs a second row, a part
    # over the row or up off it to a flag: a reset's RC, an LED's pull-up and
    # a test load are the stand-in's drawing, and signed so
    railed = bool(bypass) or any(it[0] == "drop" and it[2] == "vcc" for nd in nodes.values() for it in nd["items"])
    if railed and not any(it[0] in ("branch", "over", "rise") for nd in nodes.values() for it in nd["items"]):
        return None
    tails = {it[2] for nd in nodes.values() for it in nd["items"] if it[0] in ("rise", "out")}
    if any(t not in nodes and t not in tails for t in flagged):
        return None
    return {"start": start, "nodes": nodes, "bypass": bypass}


def chain_block(circuit: Circuit, refs=None) -> list:
    """Passives alone, one run from a rail down to ground (led-kt0603r-3v3:
    +3V3, R1, D1, ground): [(part, near, far), ...] from the rail end, or
    [] when the parts are not one such chain. The placer stands it in one
    column (pinblocks._chain_block) and the checker holds it to one
    (pinrules series-hang): one test, read in both places."""
    if refs is not None and any(circuit.parts[r].kind in ("ic", "connector") for r in refs if r in circuit.parts):
        return []
    parts = [p for r, p in circuit.parts.items() if p.kind == "passive" and (refs is None or r in refs)]
    starts = []
    for p in parts:
        a, b = two_pins(p, circuit)
        for q in (a, b):
            n = circuit.net_of(p.ref, q.number)
            if n is not None and kind(n) == "vcc":
                starts.append((p.ref, q.number, (b if q is a else a).number))
    if len(starts) != 1:
        return []
    ch = chain(circuit, "", *starts[0])
    if not ch or len(ch) != len(parts):
        return []
    end = circuit.net_of(ch[-1][0], ch[-1][2])
    return ch if end is not None and kind(end) == "gnd" else []


def chain_blocks(circuit: Circuit, refs=None) -> list:
    """Passives alone that are one chain or several side by side, each a run
    from a rail down to ground and sharing nothing but the rails (three LEDs
    each with its own resistor, KT-0603R's parallel strings): [chain, ...]
    in the order of their rail-end parts, or [] otherwise. Drawn as one, a
    chain off the biggest part took one string and spared the rest ('D1
    hang-to-ground from no pin'). Each stands in a column of its own, the
    columns side by side on one top row and one ground baseline
    (pinblocks._chain_block). Two caps alone from one rail to ground are two
    such chains: off a stand-in the second stood in the decoupling row over
    the first, one column, its ground on the other's rail symbol
    (msp432e401y-adc-external-reference, stm32f205-vref-vdda); SCH_CHAINS_TWO=0
    holds them to four parts or more as before. SCH_CHAINS=0 takes one chain only."""
    import os
    one = chain_block(circuit, refs)
    if one:
        return [one]
    if os.environ.get("SCH_CHAINS", "1") == "0":
        return []
    if refs is not None and any(circuit.parts[r].kind in ("ic", "connector") for r in refs if r in circuit.parts):
        return []
    parts = [p for r, p in circuit.parts.items() if refs is None or r in refs]
    if len(parts) < (4 if os.environ.get("SCH_CHAINS_TWO", "1") == "0" else 2) or any(p.kind != "passive" for p in parts):
        return []
    starts = []
    for p in parts:
        a, b = two_pins(p, circuit)
        for q in (a, b):
            n = circuit.net_of(p.ref, q.number)
            if n is not None and kind(n) == "vcc":
                starts.append((p.ref, q.number, (b if q is a else a).number))
    if len(starts) < 2 or len({r for r, _n, _f in starts}) != len(starts):
        return []
    out, seen = [], set()
    for st in sorted(starts, key=lambda s: _natural(s[0])):
        ch = chain(circuit, "", *st)
        end = circuit.net_of(ch[-1][0], ch[-1][2]) if ch else None
        if not ch or end is None or kind(end) != "gnd" or any(r in seen for r, _n, _f in ch):
            return []
        seen |= {r for r, _n, _f in ch}
        out.append(ch)
    if len(parts) < 4 and any(len(ch) != 1 for ch in out):
        return []                # under four, only parts each straight from the rail to ground
    return out if len(seen) == len(parts) else []


def _natural(ref: str) -> tuple:
    import re
    m = re.match(r"([A-Za-z_]*)(\d*)(.*)", ref)
    return (m.group(1), int(m.group(2) or 0), m.group(3))


def stand_in(parts, circuit: Circuit | None = None) -> Part | None:
    """Passives alone that are not one chain: the part with the most pins
    stands in for the chip and the rest are drawn off its pins
    (pinblocks._stand_in); the checker reads such a tile by the same
    choice.

    A part between two supplies is not one of them. It lies flat, a symbol
    standing at each end (RAIL_RAIL, docs/pin-blocks.md "A part between two
    supplies lies flat"), and a part that lies cannot stand in for the chip:
    standing in, the ferrite of `rail-ferrite` and `repro-spare-row` was
    drawn upright on its own rail symbol with a dogleg across to the other,
    and its two bulk caps went off in the decoupling row. Taken only
    when there is nothing else to take."""
    passives = [p for p in parts if p.kind == "passive"]
    if circuit is not None:
        # a passive whose pin a `draw` line draws from is the one the file
        # names to stand in (`draw C1 hang-to-ground R1.1`)
        named = {pin[0] for _n, pin, _v in draw_rules(circuit).values() if pin is not None}
        said = [p for p in passives if p.ref in named]
        if len(said) == 1:
            return said[0]
        standing = [p for p in passives if template_of(circuit, p.ref) not in LIES]
        passives = standing or passives
    return max(passives, key=lambda q: (len(q.comp.symbol.pins), q.ref)) if passives else None


def is_bootstrap(circuit: Circuit, ref: str, switch_nets: set) -> bool:
    """A two-pin part with a pin on a buck's switch run: a bridge there is
    the bootstrap cap, which stands on the run before the inductor
    (buck-ap63203 fig. 21). The placer stands it so and the checker
    leaves it to output-filter by this one test."""
    return any(circuit.net_of(ref, q.number) is not None and circuit.net_of(ref, q.number).name in switch_nets
               for q in circuit.parts[ref].comp.symbol.pins)


def bootstraps(circuit: Circuit, survey: dict) -> set:
    """The bridges `is_bootstrap` reads as bootstrap caps: on the switch run of
    an output filter, the run the checker's output-filter and the placer read
    (pinrules' switch nets). docs/pin-blocks.md, Bootstrap cap."""
    switch = set()
    for ref, (t, pin) in survey.items():
        if pin is None or t not in (HANG_RAIL, SERIES_HANG, SERIES_FLAG):
            continue
        n = circuit.net_of(*pin)
        if n is not None and is_output_filter(circuit, ref, t, n):
            switch.add(n.name)
    return {ref for ref, (t, _pin) in survey.items() if t == BRIDGE and is_bootstrap(circuit, ref, switch)}
