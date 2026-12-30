# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Pin assignment search: moves inside what each net needs that cut the
crossings between the MCU's pin lines (sch pins --search).

A net moves only on the designer's word: a `needs` line in the circuit file
(lib/pinroles.py). It may take any free pin that gives its role, or trade pins
with another such net when each pin gives the other's role. Nets without a
`needs` line, power and reset pins stay where they are. These rules hold after
every move:

  - a peripheral signal serves one net: two gates cannot both take TIM3_CH1
    on different pins;
  - a net with a timer role owns its timer instance: FLOW cannot capture on
    TIM15_CH2 while STEP sets TIM15's period on CH1. Nets that all need one
    channel family (`needs TIM3_CH OUT1_EN ... OUT4_EN`) share it;
  - nets that need EXTI keep distinct line numbers (PB3 and PC3 are both EXTI3);
  - a UART's TX and RX stay on one instance: nets named alike but for TX/RX
    (A_TX, A_RX) that start on one USART move only where both still share
    one; the search moves one net or trades two, so a pair it cannot move
    together stays put (the blind node's B_TX to USART3_TX);
  - a crystal, boot or RTC-domain pin (PC14-OSC32_IN, PF0-OSC_IN, PA14-BOOT0,
    PC13) takes no net that is not already on it: legal as GPIO, not a pin to
    pick by crossings (PC13-PC15 drive a few mA, one output at a time);
  - a UCPD dead-battery pin (one ST lists a UCPDn_CC signal on: PA8, PB15,
    PD0, PD2 on the G0B1) takes only a net the MCU drives -- `needs out ROLE
    NET`, or a transmit signal -- since it is pulled low from reset
    (pinroles.dead_battery).

Crossings are counted by escape order (pins.escape_cross), as `sch pins` counts them.

A move is kept only when it lowers the cost -- crossings between pin lines
first, then millimetres of line -- and each moved net's line runs to the nearest
pad its net reaches from wherever its pin now is. Writes nothing.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .pins import escape_cross, pinroles, reach as pins_reach

SPECIAL = re.compile(r"OSC|BOOT|^PC13\b")
# a proposal that gains no crossing must save this much straight line, mm, or
# none is made: thermo run 2's search moved four nets for 17 -> 17 crossings
# and 121 -> 120 mm, each move a sheet rebuild and a drafter round
WORTH_MM = 3.0


@dataclass
class Net:
    name: str
    pin: str                                  # package position now
    targets: list[tuple[float, float]]        # pads the net reaches on other parts
    role: str = ""
    gives: dict[str, str] = field(default_factory=dict)   # position -> the signal that gives the role ("GPIO" for any I/O)
    movable: bool = False

    @property
    def legal(self) -> set[str]:
        return set(self.gives)


UART = re.compile(r"^((?:LP)?US?ART\d+)_(TX|RX)$")
PAIR_KEY = re.compile(r"(?<![A-Z0-9])(TX|RX)(?![A-Z0-9])|(?<=[A-Z0-9_])(TX|RX)D?$", re.I)


def uart_pairs(nets: list[Net]) -> dict[str, str]:
    """net -> its pair's key, for each TX/RX pair (one name but for TX or RX)
    whose pins now give TX and RX of one UART instance."""
    groups: dict[str, list[Net]] = {}
    for n in nets:
        if PAIR_KEY.search(n.name):
            groups.setdefault(PAIR_KEY.sub("*", n.name.upper()), []).append(n)
    out = {}
    for key, g in groups.items():
        insts = {UART.match(n.gives.get(n.pin, "")).group(1) for n in g if UART.match(n.gives.get(n.pin, ""))}
        if len(g) == 2 and len(insts) == 1 and all(UART.match(n.gives.get(n.pin, "")) for n in g):
            out.update({n.name: key for n in g})
    return out


@dataclass
class Move:
    net: str
    frm: str
    to: str


def _given(pr, pat, listed) -> str:
    for _name, kind, signals in listed:
        ok, sig = pr.pin_can(pat, kind, signals)
        if ok:
            return sig
    return ""


def problem(board, ref: str, lines, sets: dict[str, list], needs: dict[str, str], outputs=frozenset(), skip=frozenset(),
            unplaced=frozenset()):
    """(nets, pad positions, positions held by nets that do not move) for search().
    `outputs` are the nets a `needs out` line names (pinroles.parse_outputs)."""
    pr = pinroles()
    comp = next(c for c in board.components if c.ref == ref)
    pad_xy = {pd.number: (pd.x, pd.y) for pd in comp.pads}
    reach = {board.nets.get(net, ""): [(pd.x, pd.y) for _r, pd in hits]
             for net, hits in pins_reach(board, ref, skip, unplaced).items()}
    io = [pos for pos, listed in sets.items() if pos in pad_xy and any(k in ("I/O", "MonoIO") for _, k, _ in listed)
          and not any(SPECIAL.search(name) for name, _, _ in listed)]
    nets = []
    for l in lines:
        role, pat, why = pr.expected_role(l.net, needs)
        n = Net(l.net, l.pin, reach.get(l.net, []), role or "")
        if role:
            here = _given(pr, pat, sets.get(l.pin, []))
            if here:
                n.gives[l.pin] = here
            if why.startswith("needs"):
                n.movable = True
                driven = pr.drives(l.net, role, outputs)
                for pos in io:
                    if not driven and pr.dead_battery(sets[pos]):
                        continue
                    sig = _given(pr, pat, sets[pos])
                    if sig:
                        n.gives[pos] = sig
        nets.append(n)
    movable = {n.name for n in nets if n.movable}
    held = set()
    for pd in comp.pads:
        name = board.nets.get(pd.net, "") if pd.net > 0 else ""
        if name and not name.startswith("unconnected") and name not in movable:
            held.add(pd.number)
    return nets, pad_xy, held


def _line(n: Net, pos: str, pad_xy):
    px, py = pad_xy[pos]
    tx, ty = min(n.targets, key=lambda t: math.hypot(t[0] - px, t[1] - py)) if n.targets else (px, py)
    return (px, py), (tx, ty)


def _length(seg) -> float:
    (a, b), (c, d) = seg
    return math.hypot(c - a, d - b)


def escape_order(nets: list[Net], pad_xy):
    """pins.escape_cross for these nets, cut from each net's first target: the
    crossing test here and in `sch pins`, so the two print one number."""
    return escape_cross(list(pad_xy.values()), [n.targets[0] for n in nets if n.targets])


def cost(nets: list[Net], assign: dict[str, str], pad_xy, cross=None) -> tuple[int, float]:
    cross = cross or escape_order(nets, pad_xy)
    segs = [_line(n, assign[n.name], pad_xy) for n in nets]
    crossings = sum(1 for i in range(len(segs)) for j in range(i + 1, len(segs)) if cross(*segs[i], *segs[j]))
    return crossings, sum(_length(s) for s in segs)


def search(nets: list[Net], pad_xy, held: set[str], sets: dict[str, list], rounds: int = 200,
           kick: int = 0, seed: int = 0, cross=None):
    """Steepest descent over single moves and pairwise trades, after `kick`
    random legal moves when asked (a restart, search_best). Returns
    (assignment net -> position, moves in the order taken, cost before, cost after)."""
    import random
    pr = pinroles()
    by = {n.name: n for n in nets}
    assign = {n.name: n.pin for n in nets}
    seg = {n.name: _line(n, n.pin, pad_xy) for n in nets}
    cross = cross or escape_order(nets, pad_xy)
    before = cost(nets, assign, pad_xy, cross)

    pair_of = uart_pairs(nets)

    def rules_hold(changed: dict[str, str]) -> bool:
        uart_at: dict[str, str] = {}
        exti_used: set[int] = set()
        signals_used: set[str] = set()
        taken: list[tuple[str, str, str]] = []
        for n in nets:
            pos = changed.get(n.name, assign[n.name])
            if n.role == "EXTI":
                listed = sets.get(pos) or [("", "", [])]
                ln = pr.exti_line(listed[0][0])
                if ln is not None:
                    if ln in exti_used:
                        return False
                    exti_used.add(ln)
            sig = n.gives.get(pos, "")
            if sig and sig != "GPIO":
                if sig in signals_used:
                    return False
                signals_used.add(sig)
                taken.append((n.name, n.role, sig))
                u = UART.match(sig)
                if u and n.name in pair_of:
                    inst = uart_at.setdefault(pair_of[n.name], u.group(1))
                    if inst != u.group(1):
                        return False
        return not pr.timer_clashes(taken)

    def delta(changed: dict[str, str]) -> tuple[int, float]:
        new = {name: _line(by[name], pos, pad_xy) for name, pos in changed.items()}
        dc, dl = 0, 0.0
        for name, s in new.items():
            old = seg[name]
            dl += _length(s) - _length(old)
            for other, so in seg.items():
                if other in changed:
                    continue
                dc += int(cross(*s, *so)) - int(cross(*old, *so))
        names = list(changed)
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                dc += int(cross(*new[names[i]], *new[names[j]])) - int(cross(*seg[names[i]], *seg[names[j]]))
        return dc, dl

    order = lambda p: int(p) if p.isdigit() else 10**6
    moves: list[Move] = []
    rng = random.Random(seed)
    movable = [n for n in nets if n.movable]
    for _ in range(kick if movable else 0):
        n = rng.choice(movable)
        at = {pos: name for name, pos in assign.items()}
        pos = rng.choice(sorted(n.legal - held, key=order) or [assign[n.name]])
        other = at.get(pos)
        if other is None:
            changed = {n.name: pos}
        elif other != n.name and by[other].movable and assign[n.name] in by[other].legal:
            changed = {n.name: pos, other: assign[n.name]}
        else:
            continue
        if rules_hold(changed):
            for name, q in changed.items():
                moves.append(Move(name, assign[name], q))
                assign[name] = q
                seg[name] = _line(by[name], q, pad_xy)
    for _ in range(rounds):
        at = {pos: name for name, pos in assign.items()}
        free = {p for p in pad_xy if p not in at and p not in held}
        best = None
        for n in nets:
            if not n.movable:
                continue
            for pos in sorted(n.legal - {assign[n.name]}, key=order):
                if pos in held:
                    continue
                other = at.get(pos)
                if other is None:
                    options = [{n.name: pos}]
                else:
                    o = by[other]
                    if not o.movable:
                        continue
                    # a trade, or the occupant steps aside to a free pin that gives its role
                    # (OUT2_EN into PA7 while LEAK2_ADC goes to a free ADC pin)
                    options = [{n.name: pos, other: assign[n.name]}] if assign[n.name] in o.legal else []
                    options += [{n.name: pos, other: q} for q in sorted(o.legal & free, key=order)]
                for changed in options:
                    if not rules_hold(changed):
                        continue
                    dc, dl = delta(changed)
                    if dc < 0 or (dc == 0 and dl < -0.5):
                        if best is None or (dc, dl) < best[0]:
                            best = ((dc, dl), changed)
        if best is None:
            break
        for name, pos in best[1].items():
            moves.append(Move(name, assign[name], pos))
            assign[name] = pos
            seg[name] = _line(by[name], pos, pad_xy)
    return assign, moves, before, cost(nets, assign, pad_xy, cross)


def search_best(nets: list[Net], pad_xy, held: set[str], sets: dict[str, list], restarts: int = 60):
    """The plain descent, then `restarts` more from random legal kicks, the
    cheapest kept: descent alone stops at the first dead end (the motor dev
    board's H-bridge: 88 crossings down to 40, where kicks go further)."""
    cross = escape_order(nets, pad_xy)
    best = search(nets, pad_xy, held, sets, cross=cross)
    kick = max(4, 2 * sum(n.movable for n in nets))
    for i in range(restarts):
        got = search(nets, pad_xy, held, sets, kick=kick, seed=i + 1, cross=cross)
        if got[3] < best[3]:
            best = got
    _assign, _moves, before, after = best
    if after[0] >= before[0] and before[1] - after[1] < WORTH_MM:
        return {n.name: n.pin for n in nets}, [], before, before      # nothing worth a rebuild
    return best


def turned(board, ref: str, deg: int):
    """The board with `ref`'s pads turned `deg` CCW (Y up) about its origin, as
    `pcb put "rot REF ..."` would turn it; every other part where it is."""
    from types import SimpleNamespace as NS
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    comps = []
    for comp in board.components:
        if comp.ref == ref:
            pads = [NS(number=p.number, net=p.net, x=comp.x + (p.x - comp.x) * c - (p.y - comp.y) * s,
                       y=comp.y + (p.x - comp.x) * s + (p.y - comp.y) * c) for p in comp.pads]
            comp = NS(ref=comp.ref, x=comp.x, y=comp.y, angle=getattr(comp, "angle", 0.0) + a, pads=pads)
        comps.append(comp)
    return NS(components=comps, nets=board.nets)


# Pins the search cannot move are scored by where they land against the
# connector they run to (faders: the turn the crossings liked faced the
# USB pins away from J2, because their line ended at the USBLC6 beside the
# chip and the connector behind it was never weighed). A pin is fixed when no
# `needs` line lets it move: USB D+/D-, SWD, a chain port's UART. Its
# connector is found through the small parts between (an ESD array, a series
# resistor, a choke: SMALL pads or fewer), placed or not. A crystal is not
# scored here: it is placed after the chip, beside its pins, whatever the turn.
USB = re.compile(r"(?:^|_)(?:USB|OTG)?_?D[MPN](?:_|$)|D[+-]", re.I)
SWD = re.compile(r"SWDIO|SWCLK|(?:^|_)SW(?:D|O)(?:_|$)", re.I)
SMALL = 6
# a USB pair weighs twice: it must leave the chip toward its connector to run
# short and side by side; every other fixed pin weighs one
WEIGHT = {"USB": 2}


def pinned_kind(net: str) -> str:
    return "USB" if USB.search(net) else "SWD" if SWD.search(net) else ""


def is_connector(ref: str, connectors) -> bool:
    if connectors is not None:
        return ref in connectors
    return bool(re.match(r"(J|P|CN|USB)\d", ref))


def connector_of(board, ref: str, net: str, connectors=None, skip=frozenset(), depth: int = 2):
    """The connector `net` runs to off `ref`, through at most `depth` small
    parts (SMALL pads or fewer, not connectors), placed or not: (connector
    ref, its pads on the net reached), or None when none is reached."""
    pr = pinroles()
    ids = {v: k for k, v in board.nets.items()}
    start = ids.get(net)
    if start is None:
        return None
    on: dict[int, list] = {}
    for c in board.components:
        for pd in c.pads:
            if pd.net > 0:
                on.setdefault(pd.net, []).append((c, pd))
    frontier, seen_nets, seen = {start}, {start}, {ref}
    for _ in range(depth + 1):
        found, nxt, through = [], set(), set()
        for nid in sorted(frontier):
            for c, pd in on.get(nid, []):
                if c.ref in seen:
                    continue
                if is_connector(c.ref, connectors):
                    found.append((c.ref, pd))
                elif len({q.number for q in c.pads}) <= SMALL:
                    through.add(c.ref)
                    for q in c.pads:
                        name = board.nets.get(q.net, "") if q.net > 0 else ""
                        if q.net not in seen_nets and name and name not in skip and not name.startswith("unconnected") \
                                and not pr._is_power(name.upper()):
                            nxt.add(q.net)
        if found:
            first = sorted({r for r, _ in found})[0]
            return first, [pd for r, pd in found if r == first]
        seen |= through
        seen_nets |= nxt
        frontier = nxt
        if not frontier:
            break
    return None


def _side_of(dx: float, dy: float) -> int:
    """0 R, 1 T, 2 L, 3 B: the side of a chip a bearing leaves by."""
    a = math.degrees(math.atan2(dy, dx)) % 360
    return 0 if a < 45 or a >= 315 else 1 if a < 135 else 2 if a < 225 else 3


def fixed_nets(board, ref: str, lines, needs: dict[str, str], connectors=None, skip=frozenset(), unplaced=frozenset()):
    """(scored, unknown): each net the search cannot move (no `needs` line)
    that runs to a connector, as (net, pin, connector ref, its pads); and, as
    sentences, why a fixed pin cannot be scored -- its connector still at the
    seed's spot, or a USB or SWD net that reaches none."""
    scored, unknown = [], []
    for l in lines:
        if l.net in needs:
            continue
        got = connector_of(board, ref, l.net, connectors, skip)
        kind = pinned_kind(l.net)
        if got is None:
            if kind:
                unknown.append(f"{l.net} ({kind}, pin {l.pin}) reaches no connector through small parts")
            continue
        conn, pads = got
        if conn in unplaced:
            unknown.append(f"{l.net}'s connector {conn} is still at the seed's spot; put it")
            continue
        scored.append((l.net, l.pin, conn, pads))
    return scored, unknown


def facing(board, ref: str, scored) -> tuple[int, list[tuple[str, str, int]]]:
    """How far each fixed pin leaves the chip from the side its connector is
    on: 0 the same side, 1 a side over, 2 the side behind, times the net's
    WEIGHT. (total, [(net, connector, points)])."""
    comp = next(c for c in board.components if c.ref == ref)
    xy = {pd.number: (pd.x, pd.y) for pd in comp.pads}
    total, rows = 0, []
    for net, pin, conn, pads in scored:
        if pin not in xy:
            continue
        px, py = xy[pin]
        t = min(pads, key=lambda q: math.hypot(q.x - px, q.y - py))
        d = (_side_of(px - comp.x, py - comp.y) - _side_of(t.x - comp.x, t.y - comp.y)) % 4
        pts = min(d, 4 - d) * WEIGHT.get(pinned_kind(net), 1)
        total += pts
        rows.append((net, conn, pts))
    return total, rows


def turns(board, ref: str, lines, sets: dict[str, list], needs: dict[str, str], outputs=frozenset(), skip=frozenset(), restarts: int = 60,
          unplaced=frozenset(), connectors=None):
    """Rule 5 (pcb/docs/style.md): the chip's turn is chosen with its pins. For
    each quarter turn from where it stands: (deg, cost as the pins stand, cost
    after search_best, facing() of the fixed pins), the current turn first so
    a tie keeps it."""
    scored, _unknown = fixed_nets(board, ref, lines, needs, connectors, skip, unplaced)
    rows = []
    for deg in (0, 90, 180, 270):
        b = turned(board, ref, deg)
        nets, pad_xy, held = problem(b, ref, lines, sets, needs, outputs, skip, unplaced)
        _assign, _steps, before, after = search_best(nets, pad_xy, held, sets, restarts=restarts)
        rows.append((deg, before, after, facing(b, ref, scored)))
    return rows


def render_turns(rows, ref: str, angle: float, unknown=()) -> tuple[str, int]:
    """The table of turns and the absolute angle of the best one: -1 when the
    turn it has is best, and when a fixed pin's connector is not known
    (`unknown`, fixed_nets), and then no turn is named. The fixed pins'
    points rank first, the crossings and mm after the search second."""
    now = round(math.degrees(angle)) % 360
    rows = [r if len(r) > 3 else (*r, (0, [])) for r in rows]
    best = None if unknown else min(rows, key=lambda r: (r[3][0], r[2], r[0] != 0))
    per0 = rows[0][3][1] if rows else []
    out = [f"turns of {ref} (now {now} deg): " + ("the fixed pins' points, then " if per0 else "")
           + "crossings and mm as the pins stand -> after the search"]
    for row in rows:
        deg, before, after, (pts, per) = row
        mark = "  <- best" if row is best else ""
        fixed = f"fixed {pts:2d}   " if per0 else ""
        behind = [n for n, _c, p in per if p >= 2 * WEIGHT.get(pinned_kind(n), 1)]
        out.append(f"  {(now + deg) % 360:>3} deg   {fixed}{before[0]:3d} x {before[1]:4.0f} mm  ->  {after[0]:3d} x {after[1]:4.0f} mm{mark}"
                   + (f"   behind: {', '.join(behind)}" if behind else ""))
    if per0:
        out.append("  fixed: pins the search cannot move, 0 facing their connector, 1 a side over, 2 behind"
                   + (", USB x2" if any(pinned_kind(n) == "USB" for n, _c, _p in per0) else "") + ": "
                   + ", ".join(f"{n}->{c}" for n, c, _p in per0))
    if unknown:
        out.append("  no best turn named: where a fixed pin's connector is, is not known -- " + "; ".join(unknown))
        return "\n".join(out), -1
    return "\n".join(out), (now + best[0]) % 360 if best[0] else -1


def net_moves(nets: list[Net], assign: dict[str, str]) -> list[Move]:
    """Where each net ends up against where it started: one move per net that changed."""
    return [Move(n.name, n.pin, assign[n.name]) for n in nets if assign[n.name] != n.pin]


def render(nets: list[Net], assign: dict[str, str], before, after, names: dict[str, str]) -> str:
    moved = net_moves(nets, assign)
    by = {n.name: n for n in nets}
    fixed = [n.name for n in nets if not n.movable]
    key = lambda m: int(m.frm) if m.frm.isdigit() else 10**6
    out = [f"search: {sum(n.movable for n in nets)} nets may move (a `needs` line), {len(fixed)} stay"
           + (f" ({', '.join(fixed[:8])}{', ...' if len(fixed) > 8 else ''})" if fixed else ""),
           f"proposed: {len(moved)} nets move; crossings {before[0]} -> {after[0]}, straight line {before[1]:.0f} -> {after[1]:.0f} mm"]
    for m in sorted(moved, key=key):
        out.append(f"  {m.net:14} pin {m.frm:>3} {names.get(m.frm, '')[:12]:12} -> pin {m.to:>3} {names.get(m.to, '')[:12]:12} {by[m.net].gives.get(m.to, '')}")
    return "\n".join(out)
