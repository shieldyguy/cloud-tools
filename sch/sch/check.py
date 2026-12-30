# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Check a drawn sheet: nets match the circuit file, every wire end sits
exactly on the pin it claims, nothing overlaps, every rail symbol stands
the right way up. The findings here are the drawing's, read off the
Scene the reader built, so what is checked is what gets drawn.
"""
from __future__ import annotations

import os

from .model import GRID

def invariant(sc) -> list[str]:
    """The one rule: no item extent (symbol + pins + text) overlaps
    another's, and no wire segment passes through an item except to end
    on one of its pin tips."""
    from .scene import item_rects
    out = []
    boxes = [(it.ref, r) for it in sc.items for r in item_rects(it)]
    seen = set()
    for i, (ra, a) in enumerate(boxes):
        for rb, b in boxes[i + 1:]:
            if ra != rb and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] and (ra, rb) not in seen:
                seen.add((ra, rb)); out.append(f"{ra} overlaps {rb}")
    tips = {it.ref: [(tx, ty) for _, _, tx, ty in it.pins] for it in sc.items}
    alltips = [(it.ref, tx, ty) for it in sc.items for _, _, tx, ty in it.pins]
    for i, (ra, ax, ay) in enumerate(alltips):
        for rb, bx, by in alltips[i + 1:]:
            if ra != rb and abs(ax - bx) + abs(ay - by) <= 1.3 + 1e-3:
                out.append(f"pin tip of {ra} is next to a pin tip of {rb}")
    for net, pts in sc.wires:
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            for ref, (bx0, by0, bx1, by1) in boxes:
                # a wire along a box's edge touches it and does not pass
                # through it (a ground wire under a ground glyph)
                e = 0.01
                if abs(y1 - y2) < 1e-6:
                    inside = by0 + e < y1 < by1 - e and min(x1, x2) < bx1 - e and max(x1, x2) > bx0 + e
                else:
                    inside = bx0 + e < x1 < bx1 - e and min(y1, y2) < by1 - e and max(y1, y2) > by0 + e
                if not inside:
                    continue
                ends_on_tip = any(abs(x - tx) < 1e-3 and abs(y - ty) < 1e-3
                                  for (x, y) in ((x1, y1), (x2, y2)) for (tx, ty) in tips[ref])
                short_jog = abs(x1 - x2) + abs(y1 - y2) < 1.3
                if not ends_on_tip and not short_jog:
                    out.append(f"wire {net} passes through {ref}")
    return out


def port_names(sc) -> dict[str, str]:
    """A port item's id -> what it is: `the NET flag` (or symbol). Ports are
    numbered as drawn, so a replay or an edit that adds one renumbers the
    rest, and PORT54 on one sheet is PORT58 on the next."""
    out = {}
    for it in sc.items:
        if it.kind != "port" or not it.ref.startswith("PORT"):
            continue
        net = getattr(it, "net", None) or next((t.s for t in it.texts if t.s), "")
        what = "symbol" if getattr(it, "port_kind", "") in ("gnd", "vcc") else "flag"
        out[it.ref] = f"the {net} {what}" if net else "a port"
    return out


def name_ports(findings, names: dict[str, str]) -> list[str]:
    """Each PORTnn in these findings said as what it is (port_names)."""
    import re
    return [re.sub(r"PORT\d+", lambda m: names.get(m.group(0), "a port"), f) for f in findings]


def _under_a_bottom_pin(sc, at, end=None) -> bool:
    """Whether a symbol's pin point stands on the column of a chip's pin
    that points down, within six grids under its tip: a rail there stands
    down (an op amp's V- on -15V, jfe2140-noise-test's U2). `end` is the
    symbol's own pin end, where its wire meets it."""
    x, y = at
    for it in sc.items:
        if it.kind != "ic":
            continue
        for bx, by, tx, ty in it.pins:
            if abs(tx - bx) < 1e-3 and ty < by - 1e-3 and abs(tx - x) < 1e-3 and ty - 6 * GRID - 1e-3 <= y <= ty + 1e-3:
                return True
            # further down, the column wired straight from the tip: two bypass caps teed
            # off it (lf398-schematic-example's C2 and C1 on V-) stand it ten grids under
            if abs(tx - bx) < 1e-3 and ty < by - 1e-3 and abs(tx - x) < 1e-3 and y < ty \
                    and os.environ.get("SCH_RAIL_DOWN_RUN", "1") != "0" and _column_wired(sc, x, (end or at)[1], ty):
                return True
            # or a part standing on that column between them, each of its ends wired straight
            # on (an AD8021's CCOMP from pin 5 down to -VS, the rail its pin 4 draws down)
            if abs(tx - bx) < 1e-3 and ty < by - 1e-3 and abs(tx - x) < 1e-3 and y < ty \
                    and os.environ.get("SCH_RAIL_DOWN_HANG", "1") != "0" and _part_on_column(sc, x, (end or at)[1], ty):
                return True
    return False


def _under_a_rail_foot(sc, circuit, at, end, net) -> bool:
    """Whether a rail symbol's pin point stands on the column of a declared cap's
    foot on that rail (templates.foot_rail: a `bypass` cap from one rail down to
    another), under the foot and wired straight to it: the decoupling drawing with
    the lower rail's symbol turned down where a ground would stand."""
    from . import templates as T
    caps = {r for r in circuit.parts if circuit.parts[r].kind == "passive" and T.foot_rail(circuit, r)}
    if not caps or net is None:
        return False
    x, y = at
    for it in sc.items:
        if it.kind in ("ic", "port") or getattr(it, "ref", None) not in caps or len(getattr(it, "pins", ()) or ()) != 2:
            continue
        low = min(((t[2], t[3]) for t in it.pins), key=lambda t: t[1])
        if abs(low[0] - x) < 1e-3 and low[1] > y and _column_wired(sc, x, (end or at)[1], low[1]):
            return True
    return False


def _part_on_column(sc, x: float, lo: float, hi: float) -> bool:
    """Whether one two-pin part stands on x between lo and hi, the column wired
    unbroken from lo to its lower tip and from its upper tip to hi."""
    for it in sc.items:
        if it.kind in ("ic", "port") or len(getattr(it, "pins", ()) or ()) != 2:
            continue
        (_b1x, _b1y, t1x, t1y), (_b2x, _b2y, t2x, t2y) = it.pins
        if abs(t1x - x) > 1e-3 or abs(t2x - x) > 1e-3:
            continue
        low, up = min(t1y, t2y), max(t1y, t2y)
        if lo - 1e-3 <= low and up <= hi + 1e-3 and _column_wired(sc, x, lo, low) and _column_wired(sc, x, up, hi):
            return True
    return False


def _column_wired(sc, x: float, lo: float, hi: float) -> bool:
    """Whether the sheet's wires run along x unbroken from lo to hi."""
    spans = []
    for _net, pts in sc.wires:
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if abs(x1 - x) < 1e-3 and abs(x2 - x) < 1e-3:
                spans.append((min(y1, y2), max(y1, y2)))
    reach = lo
    for a, b in sorted(spans):
        if a > reach + 1e-3:
            break
        reach = max(reach, b)
    return reach >= hi - 1e-3


def rail_orientation(sc, circuit=None) -> list[str]:
    """A ground stands down and a rail stands up (ground
    symbols pointing any way but down should be illegal).

    Read off the drawing, not off an angle: which side of its own pin tip
    the symbol's body is drawn on. An angle is stored differently by every
    reader and means a different thing for a label than for a symbol --
    conflating those two is what put three grounds on prog-stdc14 pointing
    left, stacked one grid apart. The body cannot lie about where it is.

    Measured on the sheets that are right (expo-rail, led-kt0603r-3v3):
    a rail's body sits above its tip and a ground's below, every time, by
    a fixed amount. Only the sign carries meaning.

    A reference is not held to it. Its open triangle says what it is
    whichever way it points, and a PNP hung emitter up takes VREF from
    above (expo-2t-3v3: a PNP drawn like an NPN is amateur
    hour). With no circuit given, every symbol is held to it."""
    from .scene import item_rects
    refs = {n.name for n in circuit.nets if getattr(n, "reference", "")} if circuit is not None else set()
    from .place import negative_rail
    negs = {n.name for n in circuit.nets if negative_rail(n)} if circuit is not None else set()
    out = []
    for it in sc.items:
        if it.kind != "port" or getattr(it, "port_kind", None) not in ("vcc", "gnd"):
            continue
        if getattr(it, "net", None) in refs:
            continue
        # the body, not its name: a reference standing down shows its name
        # under the symbol, and counted in, the name read as the body (VREF)
        import copy
        body = copy.copy(it)
        body.texts = []
        rects = list(item_rects(body))
        if not rects or not it.pins:
            continue
        mid = (min(r[1] for r in rects) + max(r[3] for r in rects)) / 2
        dy = mid - it.pins[0][1]
        want_down = it.port_kind == "gnd"
        if (dy > 0) != want_down and not want_down and negs and getattr(it, "net", None) in negs:
            continue                     # a negative rail stands down wherever it stands (place.negative_rail)
        if (dy > 0) != want_down and not want_down and _under_a_bottom_pin(sc, it.pins[0][:2], it.pins[0][2:]):
            continue                     # a rail on a chip's bottom pin stands down on its column (pin-blocks.md)
        if (dy > 0) != want_down and not want_down and circuit is not None \
                and _under_a_rail_foot(sc, circuit, it.pins[0][:2], it.pins[0][2:], getattr(it, "net", None)):
            continue                     # a declared cap's foot on another rail: that rail turned down under it
        if (dy > 0) != want_down:
            x, y = it.pins[0][0], it.pins[0][1]
            out.append(f"{getattr(it, 'net', it.ref)} is a {it.port_kind} symbol drawn "
                       f"{'up' if want_down else 'down'} at ({x:.2f}, {y:.2f}); "
                       f"a ground stands down and a rail stands up")
    return out


def boxed_rails(sc, circuit) -> list[str]:
    """A power net drawn as a flag box instead of its symbol: the one
    port rule (a ground is a ground symbol, standing down,
    a rail its bar, standing up; a boxed GND is unacceptable). Reported
    on every sheet read, whoever drew it, so the gate holds a hand-drawn
    sheet and an old sheet to the same rule as a build."""
    from .rails import is_rail, undeclared
    # a flagged terminal drawn as a rail (circuit.flag_rails: an LDO's IN off the `power`
    # line) wears its flag where the symbol would stand: the file says it is no rail
    power = {n.name for n in circuit.nets if n.power} - set(getattr(circuit, "flag_rails", None) or ())
    out = []
    for it in sc.items:
        form = getattr(it, "port_kind", None)
        if it.kind != "port" or form not in ("net", "label"):
            continue                                   # vcc and gnd are the symbols themselves
        net = getattr(it, "net", None)
        # A rail by name is held to the rule whether or not the circuit file
        # declares it. Testing the `power` line alone cannot catch the fault
        # that matters: a pull writes that line off the sheet's symbols, so a
        # rail drawn as a label is missing from it, and the check then agrees
        # with the drawing instead of correcting it (rails.py has the why).
        if is_rail(net, power):
            out.append(f"{net} is drawn as a {'box' if form == 'net' else 'plain label'} at "
                       f"({it.pins[0][2]:.2f}, {it.pins[0][3]:.2f}); a power net is its symbol, never a flag or a label")
    # a rail the file declares and the drawing holds whole as a wire (templates.local_rails:
    # ab0805's VBAT, fed from VBACKUP through R1 to one top pin) is declared all the same
    loose = undeclared({n.name for n in circuit.nets}, power | set(getattr(circuit, "wire_rails", None) or ()))
    for n in loose:
        out.append(f"{n} is a rail the circuit file does not declare: add it to the `power` line, "
                   "and draw it as its symbol -- a paste gives an undeclared rail the block's own name")
    return out


def plain_labels(sc, circuit) -> list[str]:
    """A signal net drawn as a plain label instead of a box (a global
    label).
     Reported on every
    sheet read, whoever drew it."""
    out = []
    for it in sc.items:
        if it.kind == "port" and getattr(it, "port_kind", None) == "label":
            net = getattr(it, "net", None)
            out.append(f"{net} is drawn as a plain label at ({it.pins[0][2]:.2f}, {it.pins[0][3]:.2f}); "
                       "a flag is a box (a global label), never a plain label")
    return out


def terminals_drawn(sc, circuit) -> list[str]:
    """Every `flag NET` is on the sheet. A terminal of the block is drawn
    at its boundary whether or not the net leaves it, so a net whose pins
    all sit inside one block still carries its flag -- and the router's
    "one component needs no flag" shortcut used to swallow exactly those.
    Found: stepper-driver's UART_PDN and ch32's USB_DP had been
    missing from their sheets through a build, a check and a grade.
    """
    want = set(getattr(circuit, "terminals", {}) or {})
    if not want:
        return []
    drawn = {getattr(it, "net", None) for it in sc.items if it.kind == "port"}
    drawn |= {getattr(it, "net", None) for it in sc.items if getattr(it, "net", None) and it.kind == "label"}
    return [f"{n} is a terminal of the block and is not drawn on the sheet; "
            "`flag` puts it at the boundary even when the net stays inside"
            for n in sorted(want - drawn)]


def compare_nets(file_nets: dict[str, set], circuit) -> list[str]:
    from .sheet import net_name
    out = []
    # A split part is one component: U1A.2 and U1B.6 are both pins of U1,
    # and that is what KiCad's netlist calls them. Compare on the base
    # ref, which costs nothing -- a part's pin numbers are unique across
    # its units, so no two pins collapse onto one.
    base = {p.ref: p.base_ref for p in circuit.parts.values() if p.unit}
    fold = (lambda s: {(base.get(r, r), n) for r, n in s}) if base else (lambda s: set(s))
    file_nets = {net_name(k): fold(v) for k, v in file_nets.items()}
    want = {net_name(n.name): fold(set(n.pins)) for n in circuit.nets}
    for name, pins in want.items():
        got = file_nets.get(name)
        if got is None:
            out.append(f"net {name} missing from file"); continue
        if got != pins:
            out.append(f"net {name}: file has {sorted(got)}, circuit has {sorted(pins)}")
    # a stack is one pin (sch/pinstack.py), so a netlist net that is only
    # one chip's stacked pins is the symbol's own node and not a net the
    # drawing made: a VDD stack the circuit file leaves on no net gets an
    # N$n of its own from KiCad, and nothing was joined
    from . import pinstack
    one = pinstack.folder(circuit)
    for name, pins in file_nets.items():
        if name not in want and len({one(p) for p in pins}) > 1:
            out.append(f"file has extra net {name}")
    return out



# --- connector pinout ----------------------------------------
#
# Every connector is pin 1 ground, pin 2 the supply, then the chip's pins in
# the order they leave the package toward it. A breakout shipped with two
# port headers and no ground pin: a header without ground is unusable on a
# bench, so that one FAILs; the order is a warning.

def is_ground(net) -> bool:
    """A ground by the power line (or a `reference ... down`), or by name
    when the net was never declared power."""
    from .place import _kind
    return net is not None and _kind(net) == "gnd"


def supply_net(circuit) -> str:
    """The supply a header's pin 2 carries: the first net the power line
    names that is not ground, else the first power net that is not."""
    by = {n.name: n for n in circuit.nets}
    for name in getattr(circuit, "power_order", []):
        if name in by and not is_ground(by[name]):
            return name
    return next((n.name for n in circuit.nets if n.power and not is_ground(n)), "")


def _pin_key(num: str):
    return (0, int(num), "") if num.isdigit() else (1, 0, num)


def header_findings(circuit) -> tuple[list[str], list[str]]:
    """(fails, warnings) for every connector: refdes J*, or kind=connector.
    A connector with no ground among its nets fails in a design that says
    `devboard`, and is a warning elsewhere (a motor coil, an isolated MIDI
    input, a keybed carry none by design); a strap (kind=jumper) and a
    connector of two pins or fewer are exempt, and so is a connector whose
    pins are named (a USB-C): the rule is the house header's. Pin 1 not
    ground, or pin 2 not a supply, is a warning."""
    fails, warns = [], []
    supply = supply_net(circuit)
    jumpers = getattr(circuit, "jumpers", set())
    seen = set()
    for ref, part in circuit.parts.items():
        base = part.base_ref or ref
        if base in seen or not (part.kind == "connector" or base.upper().startswith("J")):
            continue
        seen.add(base)
        units = [p for p in circuit.parts.values() if (p.base_ref or p.ref) == base]
        pins = sorted({(q.number, u.ref) for u in units for q in u.comp.symbol.pins}, key=lambda t: _pin_key(t[0]))
        if base in jumpers or ref in jumpers or len(pins) <= 2:
            continue
        if not _pin_row(units):
            continue                   # a USB-C's pins are VBUS, CC1, D+: the order is the standard's
        nets = [(num, circuit.net_of(r, num)) for num, r in pins]
        named = ", ".join(f"{num}={n.name if n else '-'}" for num, n in nets)
        if not any(is_ground(n) for _num, n in nets):
            (fails if getattr(circuit, "devboard", False) else warns).append(f"{base} carries no ground ({named}); every connector is pin 1 GND, pin 2 the supply, "
                         f"then its signals (`sch header`), or kind=jumper on a strap header")
            continue
        n1, n2 = nets[0][1], nets[1][1]
        if not is_ground(n1):
            warns.append(f"{base} pin {nets[0][0]} is {n1.name if n1 else 'open'}, not ground ({named})")
        # pin 2 carries a supply, whichever: a 5 V header on a 3.3 V board is
        # pin 2 +5V (the first power net is only sch header's default)
        if supply and (n2 is None or not n2.power or is_ground(n2)):
            # advice: the house header's order (a breakout); a chain port or a mating board's
            # pinout fixes its own, and the line says so (the blind node's J2)
            elsewhere = [f"{n.name} on pin {num}" for num, n in nets[2:] if n is not None and n.power and not is_ground(n)]
            warns.append(f"{base} pin {nets[1][0]} is {n2.name if n2 else 'open'}, not a supply ({named})"
                         + (f"; {', '.join(elsewhere)}" if elsewhere else "")
                         + ": advice, the house header is pin 1 GND, pin 2 the supply (`sch header`); "
                           "a pinout a cable or mating board fixes keeps its own")
    return fails, warns


def _pin_row(units) -> bool:
    """A header: pins numbered 1..N with no names of their own (or their
    number as the name). A connector whose pins are named (VBUS, CC1, Dp1)
    has a standard's pin order, not the house header's."""
    pins = [q for u in units for q in u.comp.symbol.pins]
    return all(q.number.isdigit() and (not q.name or q.name == q.number or q.name in ("~", "-")) for q in pins)

# --- the placement vocabulary, read off a drawing -------------------------
#
# Five rules the placer applies with no line in the circuit file, each
# written here as a predicate first (docs/vocabulary.md). Geometry comes
# off the sheet; a pin's net and a part's kind come from the circuit,
# never from the sheet -- an unlabelled net on a hand-drawn sheet is
# called N$0 by the reader and matches nothing.
#
# Findings, not FAILs. One becomes a FAIL when it is silent on the sheets
# a reference drawing and the placer asserts it.

def pin_dirs(sc) -> dict[tuple[str, str], tuple[tuple[float, float], tuple[float, float]]]:
    """(ref, pin) -> its tip and the way it points, off the drawing. A pin
    is a segment from the body out; sc.tips says which number is at which
    tip, and both readers fill it."""
    at = {(ref, round(t[0], 2), round(t[1], 2)): num for (ref, num), t in sc.tips.items()}
    out = {}
    for it in sc.items:
        for bx, by, tx, ty in it.pins:
            num = at.get((it.ref, round(tx, 2), round(ty, 2)))
            if num is None:
                continue
            dx, dy = tx - bx, ty - by
            d = (_sign(dx), 0.0) if abs(dx) >= abs(dy) else (0.0, _sign(dy))
            out[(it.ref, num)] = ((tx, ty), d)
    return out


def _union_rects(rects) -> tuple[float, float, float, float] | None:
    rs = list(rects)
    if not rs:
        return None
    return (min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs))


def _sign(v: float) -> float:
    return 1.0 if v > 0 else (-1.0 if v < 0 else 0.0)


def symbol_of(sc) -> dict[tuple[str, str], tuple[str, str, tuple[float, float]]]:
    """(ref, pin) -> the power symbol its own run reaches: (net, kind, tip).

    A drop is an L, and a reader gives an L two wires meeting at the
    corner, so following one wire finds nothing: `drops` ran on no built
    sheet at all until this walked the corners. It walks only
    through corners where exactly two wires meet. A pin whose run passes
    through a junction has merged into a sibling's, and the symbol at the
    far end is the sibling's, not its own -- that is a join, which the
    score counts and this does not attribute."""
    syms = {}
    for it in sc.items:
        k = getattr(it, "port_kind", None)
        if it.kind == "port" and k in ("vcc", "gnd") and it.pins:
            syms[_key(it.pins[0][2], it.pins[0][3])] = (getattr(it, "net", ""), k)
    out = {}
    for net, wires in sc.trace.items():
        at: dict = {}
        for i, (_wi, pts, _e1, _e2) in enumerate(wires):
            for pt in (pts[0], pts[-1]):
                at.setdefault(_key(*pt), []).append(i)
        for i, (_wi, pts, e1, e2) in enumerate(wires):
            for end, far in ((e1, pts[-1]), (e2, pts[0])):
                if end[0] != "pin":
                    continue
                s = _walk_to_symbol(wires, at, syms, i, far)
                if s is not None:
                    out[(end[1], end[2])] = s
    return out


def _tally(items) -> dict:
    out: dict = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out


def _key(x: float, y: float) -> tuple[float, float]:
    return (round(x, 2), round(y, 2))


def _walk_to_symbol(wires, at, syms, wi: int, pt, hops: int = 4):
    """From one end of a wire, on through corners, to a power symbol."""
    seen = {wi}
    for _ in range(hops):
        s = syms.get(_key(*pt))
        if s is not None:
            return (s[0], s[1], pt)
        here = at.get(_key(*pt), [])
        if len(here) != 2:
            return None                 # an open end, or a junction: not this pin's own run
        nxt = next((j for j in here if j not in seen), None)
        if nxt is None:
            return None
        seen.add(nxt)
        pts = wires[nxt][1]
        pt = pts[-1] if _key(*pts[0]) == _key(*pt) else pts[0]
    return None


def rail_faces(sc, circuit) -> list[str]:
    """`face`: a passive's rail pin points at its rail -- up to a supply,
    down to ground.
    

    A part between two rails is one finding, never one per pin. Ground is
    the bottom whatever it sits under, so a cap across a supply and ground
    is settled. Two supplies are not: `place._rail_rank` separates them by
    a pin name, which cannot see that VBUS through a Schottky is the higher
    of VBUS and +5V (node-board, answered). There the part is asked to
    stand and a `face` line says which way -- and a part already standing
    is left alone, since the ranking has no standing to overrule it."""
    from .place import _rail_rank, rail_pin, rail_pins
    out = []
    dirs = pin_dirs(sc)
    # a written line settles what the derivation cannot, and outranks it
    # where both speak (docs/vocabulary.md, "Defaults and overrides")
    from .circuit import _resolve_pin
    said = {}
    for rule in getattr(circuit, "rules", ()):
        if rule.verb != "face":
            continue
        for r, q in rule.refs:
            # a line may name a pin by name (`face D1.+ left`); the drawing
            # is keyed by number
            num = _resolve_pin(circuit.parts[r], q) if r in circuit.parts else q
            said[(r, num or q)] = rule.side
    for (ref, num), want in sorted(said.items()):
        g = dirs.get((ref, num))
        if g is None or _named(g[1]) == want:
            continue
        line = (f"{ref}.{num} {_at(g[0])} points {_named(g[1])}; "
                f"the circuit file says `face {ref}.{num} {want}`")
        # which way a part lies is not always the line's to settle: a two-pin part
        # laid along a row by a shape of its own (an op amp's feedback or input row,
        # the rail-to-rail row) keeps that row, and the line then only reads as a
        # standing finding on every build (the transimpedance stage's photodiode
        # ). Say which it is and what to do about the line
        part = circuit.parts.get(ref)
        ds = [dirs[(ref, q.number)][1] for q in (part.comp.symbol.pins if part else [])
              if (ref, q.number) in dirs]
        if want in ("up", "down") and len(ds) == 2 and all(abs(d[1]) < 1e-6 for d in ds):
            line += ("; it lies flat. A `face` line turns a part the placer hangs or stands; one the "
                     "drawing lays flat -- an op amp's feedback or input row, a part between two "
                     f"supplies, the spare row -- keeps its row, so take the line out or put {ref} "
                     "where you want it with `sch edit`")
        out.append(line)
    for ref in circuit.parts:
        if any(r == ref for r, _q in said):
            continue                    # the line has spoken for this part
        rails = rail_pins(circuit, ref)
        if not rails:
            continue
        if len(rails) == 2:
            out += _between_rails(ref, rails, dirs, circuit, _rail_rank)
            continue
        num, up = rail_pin(circuit, ref)         # the single-rail case rail_pins just settled
        net = circuit.net_of(ref, num)
        terms = getattr(circuit, "terminals", None) or {}
        if terms.get(net.name, ("",))[0] == "out":
            # a rail the block makes (`flag +5V out`): the inductor lies
            # along the switch pin's row to the node, and the rail symbol
            # stands there, over the output caps (buck, datasheet fig. 4)
            continue
        g = dirs.get((ref, num))
        if g is not None and g[1][1] != up and not (up > 0 and _under_a_bottom_pin(sc, g[0])):
            out.append(f"{ref}.{num} {_at(g[0])} is on {net.name} and points "
                       f"{_named(g[1])}; a part's rail pin points at its rail, "
                       f"{'up' if up > 0 else 'down'}")
    return out


def _between_rails(ref, rails, dirs, circuit, rank) -> list[str]:
    """One line for a two-pin part on two rails: which way it lies, not
    which way each pin points. Two findings that cannot both be satisfied
    are the predicate reporting on itself."""
    (na, a), (nb, b) = rails
    ga, gb = dirs.get((ref, na)), dirs.get((ref, nb))
    if ga is None or gb is None:
        return []
    from .place import kind_of_name
    # GND before a reference standing down: between the two, GND is the bottom
    ground = [n for n, x in sorted(rails, key=lambda r: kind_of_name(r[1].name) != "gnd") if kind_of(x) == "gnd"]
    if not ground:
        # Two supplies, no ground: the rail-to-rail template settled it after this
        # check was written -- "a part lying flat between two supply symbols, both
        # standing up" (docs/pin-blocks.md, Templates; usb-c D1 and node-board D1
        # between VBUS and +5V, both signed). Nothing stands up, so there is nothing
        # for a ranking or a `face` line to decide, and `rail-to-rail` holds the
        # shape: lying flat in the row above the block, a symbol standing at each
        # end. Asked to stand here, the drawing the placer and the rule both call
        # right was a finding on every build (rail-to-rail-diode)
        return []
    down = ground[0]
    up = na if down == nb else nb
    if dirs[(ref, down)][1][1] == -1.0 and dirs[(ref, up)][1][1] == 1.0:
        return []
    return [f"{ref} {_at(ga[0])} sits across {a.name} and {b.name} with pin {down} pointing "
            f"{_named(dirs[(ref, down)][1])}; ground is the bottom: pin {down} down, pin {up} up"]


def _at(pt) -> str:
    """Where on the sheet, in grids: what a finding is filed by."""
    return f"at ({pt[0] / GRID:.0f}, {pt[1] / GRID:.0f})"


def _named(d) -> str:
    return {(1.0, 0.0): "right", (-1.0, 0.0): "left", (0.0, 1.0): "up", (0.0, -1.0): "down"}.get(tuple(d), "nowhere")


def kind_of(net) -> str:
    """gnd or vcc for a Net or a bare name; a Net's `reference` line wins."""
    from .place import _kind, kind_of_name
    return _kind(net) if hasattr(net, "name") else kind_of_name(net)


def nested_drops(sc, circuit) -> list[str]:
    """`drops`: sibling power pins leaving one side of a part stand their
    symbols in one row, columns two apart by rank, so the drops nest and
    never cross. Three things say they do not: two symbols in one column,
    a rank order the columns invert, and a symbol standing in the row of
    another of the part's pins (prog-stdc14's H1, where pin 9 is
    unconnected and the rank count skipped the row it left)."""
    out = []
    dirs, syms = pin_dirs(sc), symbol_of(sc)
    from .circuit import _resolve_pin
    # a written line names the pins and the side, so the drops are judged
    # against what the design asked for rather than against the rank count
    for rule in getattr(circuit, "rules", ()):
        if rule.verb != "drops":
            continue
        want = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "up": (0.0, 1.0), "down": (0.0, -1.0)}[rule.side]
        for ref, q in rule.refs:
            num = _resolve_pin(circuit.parts[ref], q) if ref in circuit.parts else q
            g, s = dirs.get((ref, num)), syms.get((ref, num))
            if g is not None and tuple(g[1]) != want:
                out.append(f"{ref}.{q} leaves {_named(g[1])}, not {rule.side}; the circuit file says "
                           f"`drops {rule.net} on {ref} {rule.side} ...`")
            elif s is None:
                out.append(f"{ref}.{q} has no {rule.net} symbol of its own; the circuit file says "
                           f"`drops {rule.net} on {ref} {rule.side} ...` -- a symbol per pin")
            elif s[0] != rule.net:
                out.append(f"{ref}.{q} reaches a {s[0]} symbol, not {rule.net}; the circuit file says "
                           f"`drops {rule.net} on {ref} {rule.side} ...`")
    # two pins reaching one symbol have joined onto one run; ground is a
    # symbol per pin, and a shared one is nobody's drop to judge
    shared = {k for k, n in _tally(_key(*s[2]) for s in syms.values()).items() if n > 1}
    syms = {p: s for p, s in syms.items() if _key(*s[2]) not in shared}
    for ref, part in circuit.parts.items():
        if part.kind == "passive":
            continue
        by_net: dict[tuple[str, float], list] = {}
        for q in part.comp.symbol.pins:
            n = circuit.net_of(ref, q.number)
            g, s = dirs.get((ref, q.number)), syms.get((ref, q.number))
            if n is None or not n.power or g is None or s is None or g[1][1] != 0:
                continue
            by_net.setdefault((n.name, g[1][0]), []).append((q.number, g[0], s[2]))
        rows = {num: g[0][1] for (r, num), g in dirs.items() if r == ref}
        for (net, side), pins in by_net.items():
            # a symbol straight out from its own pin has no drop: nothing
            # runs down a column, nothing can cross, and nothing needs a
            # row of its own. A hand-drawn buck draws four ground pins two
            # grids apart that way and it reads cleanly; nesting rules
            # applied to it filed six findings against a good drawing.
            # Only the pins whose symbol left their row are drops.
            pins = [p for p in pins if abs(p[2][1] - rows[p[0]]) > 0.01]
            if len(pins) < 2:
                continue
            # rank 0 is the pin nearest the row of symbols; its column is nearest in
            up = -1.0 if kind_of(next((m for m in circuit.nets if m.name == net), net)) == "gnd" else 1.0
            order = sorted(pins, key=lambda p: -up * p[1][1])
            cols = [round((s[0] - t[0]) * side / GRID, 1) for _num, t, s in order]
            if len({round(c, 1) for c in cols}) != len(cols):
                out.append(f"{ref}: its {net} symbols share a column ({', '.join(str(c) for c in cols)} grids out); "
                           "the drops run down the same line")
            elif cols != sorted(cols):
                out.append(f"{ref}: {net} symbols stand {', '.join(str(c) for c in cols)} grids out "
                           f"for pins {', '.join(p[0] for p in order)}; nearest the row stands nearest in, or the drops cross")
            if len({round(s[1], 2) for _num, _t, s in pins}) != 1:
                out.append(f"{ref}: its {net} symbols stand in "
                           f"{len({round(s[1], 2) for _n, _t, s in pins})} rows; siblings stand in one")
            for num, _t, s in pins:
                if any(abs(s[1] - y) < 0.01 for n2, y in rows.items() if n2 != num):
                    out.append(f"{ref}.{num}: its {net} symbol {_at(s)} stands in the row of another of {ref}'s pins")
    return out


def one_rail_symbol(sc, circuit) -> list[str]:
    """`rail`: a rail is one symbol per part and net, the bus its sibling
    pins join; ground is a symbol per pin. Two bars on one part's supply
    net means two feeds drawn for one.

    And a symbol no wire touches at all. The writer never emits one -- a
    port nothing reaches is released before the sheet is written
    (route._drop_port) -- so this only ever fires on a drawing a person
    or an edit made. It is also the only breach of the one-bar rule that
    can be built without two runs, which is how the rule went untested:
    a second bar pasted beside the first reads as clean without it."""
    out = []
    syms = symbol_of(sc)
    from .circuit import _resolve_pin
    for rule in getattr(circuit, "rules", ()):
        if rule.verb != "rail":
            continue
        ref, q = rule.refs[0]
        num = _resolve_pin(circuit.parts[ref], q) if ref in circuit.parts else q
        got = syms.get((ref, num))
        if got is None:
            out.append(f"{ref}.{q} carries no {rule.net} symbol; the circuit file says "
                       f"`rail {rule.net} on {ref}.{q}`")
        elif got[0] != rule.net:
            out.append(f"{ref}.{q} carries a {got[0]} symbol, not {rule.net}; the circuit file says "
                       f"`rail {rule.net} on {ref}.{q}`")
    seen: dict[tuple[str, str, str], dict] = {}
    dirs = pin_dirs(sc)
    for (ref, num), (net, kind, tip) in syms.items():
        if kind == "vcc":
            # by the symbol, not by the pin: sibling pins joining one bar
            # are the rule working, and counting pins called that two bars.
            # Per side of the part: a rail on both sides (an LDO's VOUT on
            # pin 2 and the tab) gets a symbol on each --
            # 
            d = dirs.get((ref, num), ((0, 0), (0.0, 0.0)))[1]
            side = "left" if d[0] < 0 else "right" if d[0] > 0 else "up" if d[1] > 0 else "down"
            seen.setdefault((ref, net, side), {}).setdefault(_key(*tip), []).append(num)
    for (ref, net, side), bars in sorted(seen.items()):
        if len(bars) > 1:
            pins = ", ".join(sorted(n for ns in bars.values() for n in ns))
            out.append(f"{ref}: {len(bars)} {net} bars on its {side} side, on pins {pins}; "
                       "a rail is one symbol per part per side, the bus the other pins join")
    for it in sc.items:
        kind = getattr(it, "port_kind", None)
        if it.kind != "port" or kind not in ("vcc", "gnd") or not it.pins:
            continue
        tip = (it.pins[0][2], it.pins[0][3])
        on_a_pin = any(abs(q[0] - tip[0]) + abs(q[1] - tip[1]) < 0.05 for q in sc.tips.values())
        if not on_a_pin and not _touches_a_wire(sc, tip):
            out.append(f"{getattr(it, 'net', it.ref)} has a {'bar' if kind == 'vcc' else 'symbol'} "
                       f"{_at(tip)} that no wire touches; it is drawn and connects nothing")
    return out


def _touches_a_wire(sc, pt, tol: float = 0.05) -> bool:
    """Is this point on any wire? By distance, not by axis: a KiCad wire
    can be a ten-thousandth of a millimetre off vertical, which is
    nothing on the sheet and enough to make an axis test say no."""
    for _net, pts in sc.wires:
        for a, b in zip(pts, pts[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            n = dx * dx + dy * dy
            u = 0.0 if n == 0 else max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / n))
            if abs(a[0] + u * dx - pt[0]) + abs(a[1] + u * dy - pt[1]) < tol:
                return True
    return False


def _unit_network(circuit, ref: str) -> set:
    """`ref` and the parts across two of its pins: a unit's feedback or loop
    part, drawn with the unit (ad8656's R1 from U1B's output to its - input).
    A part with one end on the chip (a button, a pull-up) stands next to it."""
    mine = {n.name for q in circuit.parts[ref].comp.symbol.pins
            for n in [circuit.net_of(ref, q.number)] if n is not None and not n.power}
    got = {ref}
    for r, p in circuit.parts.items():
        if r == ref or p.kind != "passive":
            continue
        on = [q for q in p.comp.symbol.pins
              if circuit.net_of(r, q.number) is not None and circuit.net_of(r, q.number).name in mine]
        if len(on) >= 2:
            got.add(r)
    return got


def pin_room(sc, circuit) -> list[str]:
    """`room`: the three grids in front of a connected IC or connector pin
    are the pin's, whatever else wants them. A part standing in them walls
    the pin in; that is the lane the placer lays before any passive lands
    (place._lane_len), and this reads it back off the drawing."""
    from .scene import item_rects
    out = []
    dirs = pin_dirs(sc)
    kinds = {ref: p.kind for ref, p in circuit.parts.items()}
    boxes = [(it.ref, r) for it in sc.items if it.kind != "port" for r in item_rects(it)]
    # a written line names a band beside a whole part, not the three grids
    # in front of one pin, and says how wide
    body = {it.ref: _union_rects(item_rects(it)) for it in sc.items if it.kind != "port"}
    # the same line also sets how deep the lane in front of that part's
    # pins on that side runs: `room Q1 left 1` lets a bridge stand one
    # grid off a transistor's source (softpower-fet)
    depth = {}
    for rule in getattr(circuit, "rules", ()):
        if rule.verb != "room":
            continue
        depth[(rule.refs[0][0], rule.side)] = rule.grids
        ref = rule.refs[0][0]
        b = body.get(ref)
        if b is None:
            continue
        d = {"left": (-1, 0), "right": (1, 0), "up": (0, 1), "down": (0, -1)}[rule.side]
        n = rule.grids * GRID
        band = (b[0] - n, b[1], b[0], b[3]) if d == (-1, 0) else \
               (b[2], b[1], b[2] + n, b[3]) if d == (1, 0) else \
               (b[0], b[3], b[2], b[3] + n) if d == (0, 1) else (b[0], b[1] - n, b[2], b[1])
        # a chip's room is past its own drawing (room.py): a part across two of
        # its pins is the unit's, not what stands next to it (ad8656's R1,
        # U1B's feedback part under the unit, read under `room U1B down 4`)
        own = _unit_network(circuit, ref) if kinds.get(ref) in ("ic", "connector") else {ref}
        e = 1e-3                                 # a part exactly N grids off is clear of the band
        for other, r in boxes:
            if other in own:
                continue
            if band[0] + e < r[2] and r[0] < band[2] - e and band[1] + e < r[3] and r[1] < band[3] - e:
                out.append(f"{other} stands in the {rule.grids:g} grids {rule.side} of {ref}; "
                           f"the circuit file says `room {ref} {rule.side} {rule.grids:g}`")
    for (ref, num), (tip, d) in sorted(dirs.items()):
        net = circuit.net_of(ref, num)
        if kinds.get(ref) not in ("ic", "connector") or net is None:
            continue
        side = {(-1, 0): "left", (1, 0): "right", (0, 1): "up", (0, -1): "down"}.get(tuple(d))
        n = depth.get((ref, side), 3)
        if n <= 0:
            continue
        # the pin's own block is what the run goes to, not what walls the pin in: a part on
        # the pin's net lies two grids out on its row by the count (`order-out`), and
        # read as an intruder it was a finding on every plain series part (the Hall sensor's
        # R1 on VOUT, the opto's R1 on LED_A, the Sallen-Key's C1 on OUT)
        own = {r for r, _q in net.pins}
        x0, x1 = sorted((tip[0], tip[0] + d[0] * n * GRID))
        y0, y1 = sorted((tip[1], tip[1] + d[1] * n * GRID))
        lane = (x0 - 0.2, y0 - 0.2, x1 + 0.2, y1 + 0.2)
        for other, b in boxes:
            if other == ref or other in own:
                continue
            if lane[0] < b[2] and b[0] < lane[2] and lane[1] < b[3] and b[1] < lane[3]:
                out.append(f"{other} stands in the {'three' if n == 3 else f'{n:g}'} grids in front of {ref}.{num} {_at(tip)}")
    return sorted(set(out))


def _across_runs(sc, circuit, wires, ref: str, num: str, p) -> bool:
    """A part standing between two straight runs of two nets (pin-blocks.md,
    Templates: Bridge between the rows): this tip on one run, which goes on
    both ways along its row, and the part's other tip straight over or under
    it, one lead to a join on the other run. The join on the tip is the tee
    a datasheet draws for a filter cap across two inputs.

    Turned a quarter it is the Bridge across two end pins (a current-sense
    amplifier's shunt over IN+ and IN-): the run is a column going on up and
    down through this tip, the other tip level with it, one lead across to a
    join on the other column. `SCH_CLEAR_END_BRIDGE=0` reads the upright one
    only."""
    part = circuit.parts.get(ref) if circuit is not None else None
    if part is None or len(part.comp.symbol.pins) != 2:
        return False
    other = next(q.number for q in part.comp.symbol.pins if q.number != num)
    t2 = sc.tips.get((ref, other))
    if t2 is None:
        return False
    # k: the axis the two tips share (0: one column, the part upright; 1: one
    # row, the part lying); the runs through this tip go along k, the lead
    # from the other tip across it
    if abs(t2[0] - p[0]) <= 0.05:
        k = 0
    elif abs(t2[1] - p[1]) <= 0.05 and os.environ.get("SCH_CLEAR_END_BRIDGE", "1") != "0":
        k = 1
    else:
        return False
    r = 1 - k
    near = lambda a, b: abs(a[0] - b[0]) + abs(a[1] - b[1]) < 0.05
    ways = []
    for _wi, pts, _e1, _e2 in wires:
        for end, nxt in ((pts[0], pts[1] if len(pts) > 1 else None), (pts[-1], pts[-2] if len(pts) > 1 else None)):
            if nxt is not None and near(end, p):
                if abs(nxt[r] - p[r]) > 0.05:
                    return False
                ways.append(1 if nxt[k] > p[k] else -1)
    if sorted(ways) != [-1, 1]:
        return False
    onet = circuit.net_of(ref, other)
    if onet is None:
        return False
    for _wi, pts, _e1, _e2 in sc.trace.get(onet.name, ()):
        for end, far in ((pts[0], pts[-1]), (pts[-1], pts[0])):
            if near(end, t2) and abs(far[k] - t2[k]) < 0.05 and len(pts) == 2:
                ends = sum(1 for _w, q, _a, _b in sc.trace.get(onet.name, ()) for e in (q[0], q[-1]) if near(e, far))
                mid = any(len(q) > 2 and any(near(v, far) for v in q[1:-1]) for _w, q, _a, _b in sc.trace.get(onet.name, ()))
                if ends >= 3 or mid:
                    return True
    return False


def pin_clear(sc, circuit) -> list[str]:
    """`clear`: at least one grid of wire between any two pins, two when a
    junction sits between them.
    

    The measure is pin to pin along the wire, not pin to junction. Held
    the other way -- every pin at least 2 grids from every junction of its
    net -- it fires on a bypass cap tapping a rail run, which is how a
    bypass cap is drawn: 30 junctions across the shelf, every one of them
    a T, and the +24V tee over stepper-driver's C2 reads fine at half a
    grid. A rule that fires on a reference drawing is a wrong rule.

    A `clear N` line sets the pin-to-pin minimum for the sheet, and the
    junction minimum follows its shape: one apart means two through a
    junction, so N apart means N + 1."""
    want = next((r.grids for r in getattr(circuit, "rules", ()) if r.verb == "clear"), 1.0)
    out = []
    for net, wires in sc.trace.items():
        # the net as a graph: segment ends are nodes, each wire an edge of
        # its own run length, so a path from pin to pin is wire actually drawn
        def node(p):
            return (round(p[0], 2), round(p[1], 2))
        adj: dict = {}
        # the ways out of a node, by direction: two wires leaving a tip
        # along one span are one way drawn twice, not a join (a flag's run
        # laid over the wire to its tee, lt3092-remote-temp's R1.2)
        ways: dict = {}

        def way(p, q):
            return ((round(q[0] - p[0], 2) > 0) - (round(q[0] - p[0], 2) < 0),
                    (round(q[1] - p[1], 2) > 0) - (round(q[1] - p[1], 2) < 0))
        for _wi, pts, _e1, _e2 in wires:
            a, b = node(pts[0]), node(pts[-1])
            run = sum(abs(x[0] - y[0]) + abs(x[1] - y[1]) for x, y in zip(pts, pts[1:]))
            adj.setdefault(a, []).append((b, run))
            adj.setdefault(b, []).append((a, run))
            for p, rest in ((a, pts[1:]), (b, pts[-2::-1])):
                q = next((r for r in rest if node(r) != p), None)
                ways.setdefault(p, set()).add(way(p, q) if q is not None else ("bare", _wi))
        counts = {p: len(s) for p, s in ways.items()}
        junctions = {p for p, n in counts.items() if n >= 3}
        pins: dict = {}
        for _wi, pts, e1, e2 in wires:
            for end, pt in ((e1, pts[0]), (e2, pts[-1])):
                if end[0] == "pin":
                    pins.setdefault(node(pt), (end[1], end[2]))
        # a join on a pin's tip is a junction with no wire at all between
        # it and the pin
        # 
        for p, (r, n) in pins.items():
            if counts.get(p, 0) >= 2 and not _across_runs(sc, circuit, wires, r, n, p):
                out.append(f"{r}.{n} {_at(p)} carries a junction on its tip; {want:g} grid of {net} between a pin and any join")
        # shortest wire path between each pair of pins, and whether it
        # passes a junction on the way
        for src, (r1, p1) in sorted(pins.items()):
            seen = {src: (0.0, False)}
            frontier = [src]
            while frontier:
                cur = frontier.pop()
                dist, thru = seen[cur]
                for nxt, run in adj.get(cur, ()):
                    d, t = dist + run, thru or (cur in junctions and cur != src)
                    if nxt not in seen or seen[nxt][0] > d:
                        seen[nxt] = (d, t)
                        frontier.append(nxt)
            for dst, (r2, p2) in sorted(pins.items()):
                if dst <= src or dst not in seen:
                    continue
                dist, thru = seen[dst]
                need = (want + 1.0) if thru else want
                if dist < need * GRID - 0.01:
                    out.append(f"{r1}.{p1} and {r2}.{p2} {_at(src)} are joined by "
                               f"{dist / GRID:.1f} grids of {net}"
                               + (f" through a junction; {need:g} of wire when a junction is between them"
                                  if thru else f"; {need:g} of wire between any two pins"))
    return sorted(set(out))


def template_axis(sc, circuit) -> list[str]:
    """`template`: a part in series with a pin lies on that pin's axis, out
    past its tip. The survey names every part's template in the build
    report, and nothing held the drawing to that name: ten hall
    resistors read `series-then-flag from J1.2` sat in a spare row far from
    their pins, and the build passed.

    Only the shapes the signed sheets in examples/pin-shapes assert are judged:
    series-then-flag, and series-between on either of its two anchors. A
    hang, a fork's legs and a part reached through another part are drawn
    off the pin's axis on purpose (series-then-hang's R1 stands clear of
    U1.5), and bridge is left until its sheet says what axis means across
    two pins."""
    from . import templates as T
    dirs = pin_dirs(sc)
    out = []
    nets_of: dict = {}
    for ref, (t, pin) in sorted(T.survey_by_block(circuit).items()):
        if t not in (T.SERIES_FLAG, T.SERIES_ON) or pin is None or T.via_of(circuit, ref):
            continue
        # a chain that closes on another pin of its own anchor is a bridge,
        # read or not: a snubber's R and C in series across a triac's two
        # main terminals (moc3023m-noisy's R4 and C1, read series-then-flag
        # off Q2.2 and Q2.1) lies beside the anchor, not on one pin's axis
        if _closes_on_anchor(circuit, ref, pin):
            continue
        # a split part's unit -- an op amp, a transistor pair -- lays its
        # network on feedback rows, not its pin's row (docs/pin-blocks.md);
        # no signed sheet says where its other series parts lie (expo-rail)
        if getattr(circuit.parts[pin[0]], "unit", None):
            continue
        # and any chip's network, split or whole: a gain block's feedback
        # element stands on the rows over the unit (PHA-23LN+'s C3 and R1)
        if circuit.parts[pin[0]].kind == "ic":
            if pin[0] not in nets_of:
                from .networks import network_parts
                try:
                    nets_of[pin[0]] = network_parts(circuit, circuit.parts[pin[0]])
                except Exception:
                    nets_of[pin[0]] = set()
            if ref in nets_of[pin[0]]:
                continue
        part = circuit.parts[ref]
        tips = [dirs[(ref, q.number)][0] for q in part.comp.symbol.pins if (ref, q.number) in dirs]
        if len(tips) != 2:
            continue
        anchors = [pin]
        if t == T.SERIES_ON:
            anchors = [a for _q, n in T.two_nets(circuit, part) if n is not None for a in T.anchors_on(circuit, n, ref)]

        def off_axis(a) -> bool:
            # no drawn direction for the anchor (pin_dirs drops a tip it cannot
            # place; expo-single-supply's Q1A.4) is not evidence of a wrong drawing
            if a not in dirs:
                return False
            (tx, ty), (dx, dy) = dirs[a]
            if abs(dx) > abs(dy):
                return not all(abs(y - ty) < 0.05 and (x - tx) * dx > 0 for x, y in tips)
            # a top or bottom pin's column is its node: what does not stand on it
            # lies on a row teed off it past the tip (pin-blocks.md The procedure,
            # hv9961-typical's L1 on Q1's drain column, D1 holding the column)
            if os.environ.get("SCH_END_PIN_TEE", "1") != "0" \
                    and abs(tips[0][1] - tips[1][1]) < 0.05 and (tips[0][1] - ty) * dy > 0:
                return False
            return not all(abs(x - tx) < 0.05 and (y - ty) * dy > 0 for x, y in tips)
        if anchors and all(off_axis(a) for a in anchors) and not _stacked_twin(circuit, dirs, ref, part, anchors):
            see = f"examples/pin-shapes/{t}" if t == T.SERIES_FLAG else "docs/pin-blocks.md"
            out.append(f"{ref} reads {t} from {pin[0]}.{pin[1]} but does not lie on that pin's axis past its tip; see {see}")
    return sorted(out)


def _stacked_twin(circuit, dirs, ref: str, part, anchors) -> bool:
    """Whether another two-pin part on the same two nets as ref lies on one
    of the anchors' axes past its tip: ref is the part in parallel with it,
    stacked off the row as a loop (h11l1-switching-test's C2 over R1 into
    U1.1; pin-blocks.md Signal path). Only the part on the row is held to the
    axis. SCH_PARALLEL_ANY_PIN=0 holds both, as before."""
    import os
    if os.environ.get("SCH_PARALLEL_ANY_PIN", "1") == "0":
        return False
    from . import templates as T
    mine = {n.name for _q, n in T.two_nets(circuit, part) if n is not None}
    if len(mine) != 2:
        return False
    for other, op in circuit.parts.items():
        if other == ref or len(op.comp.symbol.pins) != 2:
            continue
        if {n.name for _q, n in T.two_nets(circuit, op) if n is not None} != mine:
            continue
        tips = [dirs[(other, q.number)][0] for q in op.comp.symbol.pins if (other, q.number) in dirs]
        if len(tips) != 2:
            continue
        for a in anchors:
            if a not in dirs:
                continue
            (tx, ty), (dx, dy) = dirs[a]
            if abs(dx) > abs(dy):
                on = all(abs(y - ty) < 0.05 and (x - tx) * dx > 0 for x, y in tips)
            else:
                on = all(abs(x - tx) < 0.05 and (y - ty) * dy > 0 for x, y in tips)
            if on:
                return True
    return False


def _closes_on_anchor(circuit, ref: str, pin, depth: int = 3) -> bool:
    """Whether the two-pin chain from ref, walked away from pin through
    two-pin parts, lands on another pin of pin's own part."""
    from . import templates as T
    anchor, own = pin[0], str(pin[1])
    seen, frontier = {ref}, [ref]
    for _ in range(depth):
        nxt = []
        for r in frontier:
            part = circuit.parts[r]
            if len(part.comp.symbol.pins) != 2:
                continue
            for _q, net in T.two_nets(circuit, part):
                if net is None or net.power or any(pr == anchor and str(pn) == own for pr, pn in net.pins):
                    continue
                if any(pr == anchor for pr, _pn in net.pins):
                    return True
                for pr, _pn in net.pins:
                    if pr not in seen and len(circuit.parts[pr].comp.symbol.pins) == 2:
                        seen.add(pr)
                        nxt.append(pr)
        frontier = nxt
    return False


VOCABULARY = (("face", rail_faces), ("drops", nested_drops), ("rail", one_rail_symbol),
              ("room", pin_room), ("clear", pin_clear), ("template", template_axis))


def vocabulary(sc, circuit) -> list[str]:
    """Every vocabulary predicate, each finding named for its rule."""
    out = []
    for name, fn in VOCABULARY:
        out += [f"{name}: {e}" for e in fn(sc, circuit)]
    return out
