# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch where: every spot a part fits and its wires route, ranked.

    sch where NAME.layout.json C1                 around where C1 is now
    sch where NAME.layout.json C1 --near U1.2     around that pin, ranked by distance to it
    sch where NAME.layout.json C1 --at -86 -20    around a point: the closest legal spot to one that was refused
    sch where NAME.layout.json C1 --map           the ranking drawn on a tile, NAME.where-C1.svg

Each spot is a (x, y, angle) on the 2.54 grid inside the window. A spot
is kept if the part's claim is free there and its power pins get ports;
the kept spots are routed nearest-first, up to --limit, and each is
scored on what the router left: bare pins on the sheet, this part's
signal pins that got a flag instead of a wire, whether its rail pin ends
up pointing at its rail, segments in the wires of its nets, then
distance. Ties keep the nearer spot. The layout file is
not changed; the best line is a `sch edit` command to paste.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass

from .claims import Claims
from .model import GRID, Layout, Placement, snap
from .place import _align, _ports_fit, _reserve_rects, served_pins

G = GRID
ANGLES = (0, 90, 180, 270)


@dataclass
class Spot:
    x: float
    y: float
    angle: int
    dist: int                     # grids, manhattan, from the part's nearest tip to the origin
    bare: int = -1                # -1: not routed
    flags: int = -1
    wraps: int = 0                # wires on the part's own pins that run back past its body
    faces: int = 0                # 1 when the part's rail pin points away from its rail
    near: int = 0                 # grids to the origin, ahead of wire for a bypass cap
    segs: int = -1
    cross: int = 0                # wire crossings on the whole sheet with the part here (R16's ground wire through AUX_L)
    short: int = 0                # netlist findings the loaded drawing did not have: nets this spot's wires join or split
    hits: int = 0                 # overlap findings the loaded drawing did not have: what the edit's guard refuses on
    bars: int = 0                 # supply nets drawn with more rail symbols than the loaded drawing has
    joins: int = 0                # ground pins newly on a sibling's wire instead of their own symbol

    @property
    def key(self):
        # a spot that shorts two nets is not a spot, whatever else it wins:
        # bare pins, flags and crossings are all blind to a wire that tees
        # onto another net's wire (C17 by U4, client test board).
        # Nor is one whose pieces sit on each other, or that spends a rail
        # symbol or a ground symbol: `sch edit` refuses all three, and a
        # ranking that measured none of them sent highside-out's R6 and U1
        # to spots the edit sent back
        # convention outranks economy: a spot that stands the part the right
        # way beats one a segment shorter that lays it on its side. Before
        # The top spot for a cap to ground came back horizontal, and
        # `face` could only say so afterwards.
        # A bypass cap is ranked on distance before wire: being near the pin
        # it decouples IS its job, and a corner with its own rail pair always
        # draws less wire than a spot under the pin.
        # A wire that runs back past its own part's body is the shape a
        # person never draws, and outranks the rail pin's facing: R12 and R17
        # on the svf turned to 270 stood VREF down and looped their signal
        # wires up over themselves (svf run 3)
        return (self.short, self.hits, self.bars, self.joins, self.bare, self.flags, self.cross, self.wraps, self.faces, self.near, self.segs, self.dist)

    def command(self, ref: str) -> str:
        return f"put {ref} {self.x:g} {self.y:g} {self.angle}"


def _origin(layout: Layout, ref: str, near, at=None) -> tuple[float, float]:
    if at is not None:
        return at
    if near is not None:
        return layout.pin_tip(*near)
    pl = layout.placements[ref]
    return pl.x, pl.y


def _tips(layout: Layout, ref: str):
    return [layout.pin_tip(ref, q.number) for q in layout.circuit.parts[ref].comp.symbol.pins]


def _grid_dist(a, b) -> int:
    return int(round((abs(a[0] - b[0]) + abs(a[1] - b[1])) / G))


def fits(layout: Layout, ref: str, near, radius: int, angles=ANGLES, at=None) -> list[Spot]:
    """Every spot in the window whose claim is free with the part gone,
    nearest first. No routing yet."""
    from . import edit
    circuit = layout.circuit
    origin = _origin(layout, ref, near, at)
    saved = layout.placements[ref]
    del layout.placements[ref]
    edit.reclaim(layout)                          # the map without this part
    # and with every wire and port the drawing already has: reclaim lays parts,
    # tips, lanes and pinned ports only, and a spot checked against that map
    # put R17's pin tip on the HPVSS wire and its body across HP_G1
    edit.install_wires(layout, phase="pins")
    for part in circuit.parts.values():
        if part.ref in layout.placements:
            edit.place_ports(layout, part.ref)
    edit.install_wires(layout, phase="ports")
    cl: Claims = layout.claims
    ignore = {ref} | {f"{ref}.{q.number}" for q in circuit.parts[ref].comp.symbol.pins}
    lanes_ok = served_pins(circuit, ref)
    out = []
    ox, oy = snap(origin[0]), snap(origin[1])
    for angle in angles:
        for i in range(-radius, radius + 1):
            for j in range(-radius, radius + 1):
                layout.placements[ref] = Placement(ref, snap(ox + i * G), snap(oy + j * G), math.radians(angle), saved.hflip, saved.text_side)
                _align(layout, ref)
                pl = layout.placements[ref]
                if all(cl.free(r, ignore=ignore, lanes_ok=lanes_ok) for r in _reserve_rects(layout, ref)) and _ports_fit(layout, ref):
                    d = min(_grid_dist(t, origin) for t in _tips(layout, ref))
                    out.append(Spot(pl.x, pl.y, angle, d))
                del layout.placements[ref]
    layout.placements[ref] = saved
    edit.reclaim(layout)
    # one spot per (x, y, angle): _align can land two grid offsets on one placement
    seen, uniq = set(), []
    for s in sorted(out, key=lambda s: (s.dist, s.angle, s.x, s.y)):
        if (s.x, s.y, s.angle) not in seen:
            seen.add((s.x, s.y, s.angle)); uniq.append(s)
    return uniq


def score(layout: Layout, ref: str, spot: Spot) -> None:
    """Route the whole sheet with the part at this spot and read what the
    router left. The placement is put back; the routing is not (call
    restore() after the last spot)."""
    from . import edit
    circuit = layout.circuit
    saved = layout.placements[ref]
    # finish's second pass pins a port for a pin it left bare, into
    # layout.pinned, and skips a pin already there on the next pass: a spot's
    # automatic pin outlived its spot and left the next spot's pin bare (R16
    # on a big board). Each spot is scored from the list as loaded
    pinned0, warnings0 = list(getattr(layout, "pinned", [])), list(layout.warnings)
    new = Placement(ref, spot.x, spot.y, math.radians(spot.angle), saved.hflip, saved.text_side)
    layout.placements[ref] = new
    # the part's pinned ports go where `edit put` would take them
    layout.pinned = edit.carried_ports(pinned0, ref, saved, new)
    layout.port_refused = []
    edit.reclaim(layout)
    edit.finish(layout)
    nets = {n.name for q in circuit.parts[ref].comp.symbol.pins for n in [circuit.net_of(ref, q.number)] if n is not None}
    spot.bare = len(layout.bare)
    # flags the sheet gains at this spot, not flags this part carries. A net
    # that leaves the block carries its flag on some pin whatever happens;
    # counting C1's pin for taking it ranked every standing spot for
    # flow-hall-pulse's C1 below every lying one, while the sheet's flags
    # stood at 3 either way
    # 
    spot.flags = max(0, _signal_flags(layout) - getattr(layout, "_where_base_flags", 0))
    spot.segs = sum(len(w.points) - 1 for w in layout.wires if w.net in nets)
    from .score import _crossings
    spot.cross = _crossings([(w.net, w.points) for w in layout.wires])
    spot.short = len(net_findings(layout) - getattr(layout, "_where_base", set()))
    hits, bars, joins = guard_reading(layout)
    hits0, bars0, joins0 = getattr(layout, "_where_base_guard", (set(), {}, 0))
    # a pinned port the spot carries onto something: the router finds the
    # pin another port and nothing is bare, but the edit says "sits on
    # something" for each (svf J1: ranked first, five refused)
    spot.hits = len(hits - hits0) + len(_sitting(layout) - getattr(layout, "_where_base_sitting", set()))
    spot.bars = sum(1 for n, k in bars.items() if k > bars0.get(n, 0))
    spot.joins = max(0, joins - joins0)
    spot.wraps = wraps(layout, ref)
    from .place import faces_rail, is_bypass
    ok = faces_rail(layout, ref)
    spot.faces = 0 if ok in (True, None) else 1
    spot.near = spot.dist if is_bypass(circuit, ref) else 0
    layout.placements[ref] = saved
    layout.pinned, layout.warnings = pinned0, warnings0


def wraps(layout: Layout, ref: str) -> int:
    """Wires ending on this part's pins that run back past its body: a
    point further behind the pin than the part's farthest pin tip, on the
    pin's own axis."""
    part = layout.circuit.parts[ref]
    tips = {q.number: layout.pin_tip(ref, q.number) for q in part.comp.symbol.pins}
    n = 0
    for num, t in tips.items():
        d = layout.pin_dir(ref, num)
        far = min((o[0] - t[0]) * d[0] + (o[1] - t[1]) * d[1] for o in tips.values())
        if far > -1e-6:
            continue                      # nothing behind this pin: no body to run back past
        for w in layout.wires:
            if not any(e[0] == "pin" and (e[1], e[2]) == (ref, num) for e in (w.end1, w.end2)):
                continue
            if any((p[0] - t[0]) * d[0] + (p[1] - t[1]) * d[1] < far - 1e-6 for p in w.points):
                n += 1
    return n


def _sitting(layout: Layout) -> set[str]:
    """The pinned ports the last reclaim and finish refused, by pin: the
    lines `sch edit` prints as "sits on something"."""
    return {line.split(":", 1)[0] for line in getattr(layout, "port_refused", [])}


def _signal_flags(layout: Layout) -> int:
    """Signal pins on the whole sheet given a flag instead of a wire."""
    circuit = layout.circuit
    return sum(1 for (r, num), _ in layout.port_for.items()
               if (n := circuit.net_of(r, num)) is not None and not n.power)


def declared_face(layout: Layout, ref: str) -> str | None:
    """The way a `face` line in the circuit file says one of this part's
    pins points, or None. A written line is the design's, and a spot that
    breaks it is not a choice, the way a short is not."""
    for rule in getattr(layout.circuit, "rules", ()):
        if rule.verb == "face" and any(r == ref for r, _q in rule.refs):
            return rule.side
    return None


def net_findings(layout: Layout) -> set[str]:
    """What the routed layout's geometry says the netlist is, against the
    circuit: the readers' own connectivity (touching.connect) run on the
    layout in memory, pin tips, wire points and port anchors, with nothing
    written. A wire that tees onto another net's wire joins the two, and no
    count of bare pins sees it."""
    from .touching import connect
    from .check import compare_nets
    from .scene import Scene
    circ = layout.circuit
    tips = [((r, n), layout.pin_tip(r, n)) for net in circ.nets for r, n in net.pins if r in layout.placements]
    # as the writer draws them: one two-point segment per pair of points, so
    # a vertex in the middle of a straight run is a segment end, and a
    # segment end on another net's wire is a junction in KiCad. Read as
    # whole polylines, ENN's idle vertex on STEPPER_CP's run was a crossing;
    # written, it shorted them (C17 by U4, client test board)
    wires = [[a, b] for w in layout.wires for a, b in zip(w.points, w.points[1:])]
    labels = [(po.net, (po.x, po.y)) for po in layout.ports]
    nets, errors = connect(Scene(title=""), tips, wires, labels, circ)
    return set(compare_nets(nets, circ)) | set(errors)


def guard_reading(layout: Layout) -> tuple[set[str], dict[str, int], int]:
    """What the edit's guard refuses on, read off the routed layout in
    memory: the overlap findings (check.invariant, port numbers dropped
    -- ports are numbered as placed and a spot that adds one renumbers
    the rest, cli._new_hits), rail symbols per supply net (cli._bar_counts)
    and ground joins (score._joins). The guard reads them off a written
    sheet; this reads the scene the writer draws from."""
    from . import check
    from .scene import scene_from_layout
    from .score import score as sheet_score
    sc = scene_from_layout(layout)
    circ = layout.circuit
    # the kinds the guard reads off a written sheet (cli._collides_of), read here
    found = ([f"claims: {c}" for c in check.invariant(sc)] + [f"flags: {e}" for e in check.terminals_drawn(sc, circ)]
             + [f"ports: {e}" for e in check.boxed_rails(sc, circ)] + [f"ports: {e}" for e in check.plain_labels(sc, circ)]
             + [f"rails: {e}" for e in check.rail_orientation(sc, circ)])
    names = check.port_names(sc)
    hits = set(check.name_ports(found, names))
    bars: dict[str, int] = {}
    for po in layout.ports:
        if po.kind == "vcc":
            bars[po.net] = bars.get(po.net, 0) + 1
    joins = sheet_score(sc, {n.name for n in layout.circuit.nets if n.power}).get("joins") or 0
    return hits, bars, joins


def rule_reading(layout: Layout, refs) -> set[tuple[str, str]]:
    """The drawing rules' failures (pinrules) that name one of `refs`, as
    (rule, what), read off the routed layout in memory. The other readings
    here are the netlist's and the guard's; a column whose run off the pin
    jogged (lm324-noninverting-dc's R1 two out, its run up and back under
    the pin's row: row-is-node, series-hang) added none of theirs.
    SCH_CHAIN_RULES=0 reads nothing."""
    if os.environ.get("SCH_CHAIN_RULES", "1") == "0" or not refs:
        return set()
    from . import pinrules
    named = re.compile(r"\b(" + "|".join(map(re.escape, refs)) + r")\b")
    try:
        rep = pinrules.check(layout)
    except Exception:                            # a reading that cannot run adds nothing
        return set()
    return {(f.rule, f.what) for f in rep.findings if not f.ok and (named.search(f.what) or named.search(f.say))}


def restore(layout: Layout) -> None:
    """Back to the routed drawing as loaded, after a run of score()."""
    from . import edit
    edit.reclaim(layout)
    edit.finish(layout)


def where(layout: Layout, ref: str, near=None, radius: int = 6, limit: int = 60, at=None,
          column: bool = False) -> tuple[list[Spot], int]:
    """Ranked spots and how many fit in the window. Only the nearest
    `limit` are routed; the rest are reported as fitting, unscored.

    `column`: the search is for a `column` line, and a column is one x.
    A spot's distance from the anchor's column then ranks ahead of its
    wire count -- gathered "near" R1.2, C1 landed one column left on a
    stub, three segments cheaper than standing straight under it."""
    spots = fits(layout, ref, near, radius, at=at)
    # the findings and flags the drawing already has, so a spot answers
    # only for what it adds. fits() leaves the map laid but unrouted.
    layout.port_refused = []
    restore(layout)
    layout._where_base_sitting = _sitting(layout)
    layout._where_base = net_findings(layout)
    layout._where_base_guard = guard_reading(layout)
    layout._where_base_flags = _signal_flags(layout)
    for s in spots[:limit]:
        score(layout, ref, s)
    restore(layout)
    if column:
        ox = _origin(layout, ref, near, at)[0]
        for s in spots[:limit]:
            s.near = round(abs(s.x - ox) / G)
    scored = sorted(spots[:limit], key=lambda s: s.key)
    if declared_face(layout, ref) is not None:
        # the file has said which way this part faces: a spot that breaks
        # that is out, not merely behind. If none is left the caller sees
        # an empty list and says so, rather than drawing what the file forbids
        scored = [s for s in scored if s.faces == 0]
    return scored + spots[limit:], len(spots)


def report(layout: Layout, ref: str, near, spots: list[Spot], fitting: int, radius: int, top: int = 12, at=None) -> str:
    circuit = layout.circuit
    pl = layout.placements[ref]
    nets = [circuit.net_of(ref, q.number) for q in circuit.parts[ref].comp.symbol.pins]
    head = f"where {ref} ({' / '.join(n.name if n else '-' for n in nets)})"
    head += f", at ({at[0]:g}, {at[1]:g})" if at else (f", near {near[0]}.{near[1]}" if near else f", around ({pl.x:g}, {pl.y:g})")
    scored = [s for s in spots if s.bare >= 0]
    lines = [f"{head}: {fitting} spots fit within {radius} grids, {len(scored)} routed"]
    if not scored:
        lines.append("  nothing fits; widen --radius or move what is in the way")
        return "\n".join(lines)
    lines.append(f"  {'#':>2} {'angle':>5} {'x':>8} {'y':>8} {'short':>5} {'hits':>4} {'bars':>4} {'joins':>5} {'bare':>4} {'flags':>5} {'cross':>5} {'wrap':>4} {'face':>4} {'segs':>4} {'dist':>4}")
    for k, s in enumerate(scored[:top], 1):
        here = " <- now" if (abs(s.x - pl.x) < 1e-6 and abs(s.y - pl.y) < 1e-6 and s.angle == int(round(math.degrees(pl.angle))) % 360) else ""
        lines.append(f"  {k:>2} {s.angle:>5} {s.x:>8g} {s.y:>8g} {s.short:>5} {s.hits:>4} {s.bars:>4} {s.joins:>5} {s.bare:>4} {s.flags:>5} {s.cross:>5} {s.wraps or '':>4} {'no' if s.faces else '':>4} {s.segs:>4} {s.dist:>4}{here}")
    best = scored[0]
    lines.append(f"short: netlist findings this spot adds -- nets joined or split; any spot above 0 is a short, not a choice; "
                 f"hits, bars, joins: overlaps (a pinned port carried onto something among them), rail symbols and ground joins this spot adds, which sch edit refuses; "
                 f"bare: pins left with neither wire nor port on the whole sheet; flags: {ref}'s signal pins "
                 f"given a flag instead of a wire; cross: wire crossings on the sheet; wrap: {ref}'s wires that run back past its own body; face: `no` when {ref}'s rail pin would point away from its rail; segs: wire segments on {ref}'s nets; dist: grids to the origin")
    if best.short or best.hits or best.bars or best.joins:
        # a spot the edit would refuse is not offered as one to paste
        lines.append(f"best: none -- every routed spot adds a short, an overlap, a rail symbol or a ground join; "
                     f"the least bad, \"{best.command(ref)}\", sch edit refuses")
    else:
        lines.append(f"best: sch edit ... \"{best.command(ref)}\"")
    return "\n".join(lines)


def map_svg(layout: Layout, ref: str, near, spots: list[Spot], top: int = 12, at=None) -> str:
    """The ranking drawn on a tile around the origin: the top spots as
    dots at the part's placement, numbered by rank, green for the best
    score fading to red; every other fitting spot a small grey dot."""
    from . import render
    from .scene import scene_from_layout
    from xml.sax.saxutils import escape
    origin = _origin(layout, ref, near, at)
    sc = scene_from_layout(layout)
    pad = 32.0
    clip = (origin[0] - pad, origin[1] - pad, origin[0] + pad, origin[1] + pad)
    svg = render.to_svg(sc, [f"where {ref}: the top {top} numbered by rank, green best; grey dots also fit"],
                        clip=clip, px=12.0, claims=layout.claims)
    scored = [s for s in spots if s.bare >= 0][:top]
    keys = sorted({s.key for s in scored})
    marks = []
    PX = 12.0
    X = lambda x: (x - clip[0]) * PX
    Y = lambda y: (clip[3] - y) * PX
    for k, s in enumerate(spots, 1):
        if not (clip[0] <= s.x <= clip[2] and clip[1] <= s.y <= clip[3]):
            continue
        if s.bare < 0 or k > top:
            marks.append(f'<circle cx="{X(s.x):.1f}" cy="{Y(s.y):.1f}" r="3" fill="#888" fill-opacity="0.5"><title>{escape(s.command(ref))}</title></circle>')
            continue
        if s.bare < 0:
            marks.append(f'<circle cx="{X(s.x):.1f}" cy="{Y(s.y):.1f}" r="5" fill="none" stroke="#888" stroke-width="1"><title>{s.command(ref)}</title></circle>')
            continue
        t = keys.index(s.key) / max(1, len(keys) - 1)
        hue = int(120 * (1 - t))
        marks.append(f'<circle cx="{X(s.x):.1f}" cy="{Y(s.y):.1f}" r="7" fill="hsl({hue},80%,50%)" fill-opacity="0.85"><title>{escape(s.command(ref))} — bare {s.bare} flags {s.flags} segs {s.segs}</title></circle>')
        marks.append(f'<text x="{X(s.x):.1f}" y="{Y(s.y) + 3.5:.1f}" font-size="9" text-anchor="middle" fill="#000">{k}</text>')
    return svg.replace("</svg>", "\n".join(marks) + "\n</svg>")


def _vocab(layout: Layout) -> set[str]:
    """The vocabulary findings (check.vocabulary) of the routed layout in memory."""
    from .check import vocabulary
    from .scene import scene_from_layout
    return set(vocabulary(scene_from_layout(layout), layout.circuit))


def chain_column(layout: Layout, refs: list[str], pin, outs=None) -> str | None:
    """Stand a `series-hang` chain in a column off its pin on a drawn sheet:
    the first part's near tip a grid off the pin's row (the row turns down
    a grid before it: a wire never bends on a pin's tip, and on the row
    itself lm324-noninverting-dc's R1.1 failed lead-straight in every
    column; SCH_CHAIN_LEAD=0 puts it on the row), each part under (or over)
    the last, two grids apart, the far end at its ground or rail. Column by
    column outward from the first column (GND_OUT: whoever the count gives it
    to, pin-blocks.md Every block; from four, `order-out` refused the column
    nothing held, lm317-battery-charger), the first where the chain adds no
    short, overlap, bare pin, vocabulary finding or drawing rule's failure
    naming a chain part (rule_reading) is kept. Returns what was done, or None with the parts
    left where they were. `where` places one part at a time, and on
    thermo's U1.23 R2 lay flat four rows down with D1 by C1."""
    from . import edit
    from .place import _place_vertical, two_pins
    circuit = layout.circuit
    tip, d = layout.pin_tip(*pin), layout.pin_dir(*pin)
    if abs(d[1]) > 1e-6:
        return None                               # a pin leaving up or down has no row to hang from
    net, seq = circuit.net_of(*pin), []
    for ref in refs:
        part = circuit.parts[ref]
        a, b = two_pins(part, circuit)
        if circuit.net_of(ref, a.number) is net:
            near, far = a, b
        elif circuit.net_of(ref, b.number) is net:
            near, far = b, a
        else:
            return None
        seq.append((part, near, far))
        net = circuit.net_of(ref, far.number)
    if net is None or not net.power:
        return None
    from .templates import kind
    up = kind(net) == "vcc"
    if any(r not in layout.placements for r in refs):
        return None
    saved = {r: layout.placements[r] for r in refs}
    # the readings with the chain where the placer left it: a column may
    # add nothing to them (the router cannot draw a sheet with parts missing)
    layout.port_refused = []
    restore(layout)
    mine = {(r, q.number) for r in refs for q in circuit.parts[r].comp.symbol.pins} | {tuple(pin)}
    bare0 = {tuple(p) for p in layout.bare} - mine
    short0, (hits0, _b, _j), sit0 = net_findings(layout), guard_reading(layout), _sitting(layout)
    # a finding that names a chain part is the chain's own, wherever it stood
    named = re.compile(r"\b(" + "|".join(map(re.escape, refs)) + r")\b")
    vocab0 = {v for v in _vocab(layout) if not named.search(v)}
    rules0 = rule_reading(layout, refs)
    # the ports the placer pinned for its own spot go with it; the router
    # gives the chain's foot its symbol
    pinned0 = list(getattr(layout, "pinned", []))
    layout.pinned = [(q, po) for q, po in pinned0 if q[0] not in refs]
    if outs is None:
        from .pinspace import GND_OUT
        start = int(GND_OUT) if os.environ.get("SCH_CHAIN_FIRST_COL", "1") != "0" else 4
        outs = range(start, 15)
    lead = G if os.environ.get("SCH_CHAIN_LEAD", "1") != "0" else 0.0
    last_part, last_far = seq[-1][0].ref, seq[-1][2].number

    def stand(k) -> bool:
        # a symbol the last column's second pass pinned for the foot stays
        # behind with that column, or every column after ran its wire to it
        layout.pinned = [(q, po) for q, po in pinned0 if q[0] not in refs]
        x, y = tip[0] + d[0] * k * G, tip[1] + (lead if up else -lead)
        for part, near, far in seq:
            _place_vertical(layout, part, x, y, up_pin=(far if up else near), centered=False,
                            anchor_up=not up, offset=0.0, text_side=1 if d[0] > 0 else -1)
            ft = layout.pin_tip(part.ref, far.number)
            y = ft[1] + (2 * G if up else -2 * G)
        layout.port_refused = []
        restore(layout)
        bare = {tuple(p) for p in layout.bare}
        hits = guard_reading(layout)[0]
        return not (net_findings(layout) - short0) and not (hits - hits0) and not (_sitting(layout) - sit0) \
            and bare <= bare0 and not (_vocab(layout) - vocab0) and not (rule_reading(layout, refs) - rules0)

    def foot_on_symbol() -> bool:
        """The far end's own symbol a short straight lead off its tip: a
        column whose ground found no room by its foot ran a long wire down
        to one (adm208e-typical's C4 by the TxOUT flags). SCH_CHAIN_FOOT=0
        takes the first column whatever its foot."""
        if os.environ.get("SCH_CHAIN_FOOT", "1") == "0":
            return True
        pid = layout.port_for.get((last_part, last_far))
        po = next((q for q in layout.ports if q.id == pid), None) if pid else None
        if po is None:
            return False
        ft = layout.pin_tip(last_part, last_far)
        return abs(po.x - ft[0]) < 1e-6 and abs(po.y - ft[1]) <= 3 * G + 1e-6

    fallback = None
    for k in outs:
        if stand(k):
            if foot_on_symbol():
                return f"{' '.join(refs)} series-hang: stood in the column {k} grids out from {pin[0]}.{pin[1]}"
            if fallback is None:
                fallback = k
    if fallback is not None and stand(fallback):
        return f"{' '.join(refs)} series-hang: stood in the column {fallback} grids out from {pin[0]}.{pin[1]}"
    for r in refs:
        layout.placements.pop(r, None)
    layout.placements.update(saved)
    layout.pinned = pinned0
    restore(layout)
    return None
