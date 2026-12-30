# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""An MCU's pin assignment: the table it is written from, then the board's pass.

Before a board, `sch pins DESIGN` lists every I/O pin of the MCU with what it
can do and the net the circuit file puts on it, the free pins by peripheral,
and whether each pin gives what its net's `needs` line asks. Which signal
takes which pin is the designer's call; the net lines are the record, and a
`needs` line marks a net the board's pass may move.

On the board (the connectors and the MCU put, nothing
tucked), a pin can sit on the wrong side of the chip for what it drives.
From each signal pin it draws a straight line to the nearest pad its net
reaches on another part, past a two-pin part in series (NTC1_ADC through R6
to J3, so a part not yet placed does not bend the line). A part still at
the seed's spot is no line's end: a pin whose net reaches only such parts
has no line, and is named under "not drawn". It reports each line's length,
how far it turns from the side the pin leaves (`off`, degrees), and how
many other pin lines it must cross: two do when their pins come round the
chip in the other order from their targets (escape_cross; --search counts
the same way). Straight lines are not routes; they show which pins face
away. --search proposes moves inside each `needs` line that cut the
crossings, and scores the chip at each quarter turn (pcb/docs/style.md rule
5): first the pins it cannot move (USB D+/D-, SWD, any net without a
`needs` line) by the side each leaves against the side of the connector it
runs to, past an ESD array or a series part (0 facing, 1 a side over, 2
behind; USB counts twice), then the crossings. While such a connector is
still at the seed's spot it names no best turn and says why. Turn it with
`pcb put`, then --search again and --apply.

What a pin can do comes from the part's own pin table: ST's the pin database database
for an STM32 (lib/stm32db.py), the filed symbol's pin names for a WCH CH32,
its remaps shown beside the defaults and never counted as a role.
Each net's need is its `needs` line, else a signal in its name, else a guess
from it (lib/pinroles.py). Three rules fail nets together: two nets that
need an interrupt on one line number; two nets on one timer, unless both
need that timer's channels; an input on a pin the chip pulls down at reset
(an STM32's UCPD CC pins), unless the MCU drives that net.
"""
from __future__ import annotations

import functools
import importlib.util
import itertools
import math
import re
import os
from dataclasses import dataclass
from pathlib import Path


@functools.lru_cache(maxsize=None)
def _lib(name: str):
    """~/tools/lib/NAME.py, found beside this repo, as library.units() finds units.py."""
    here = Path(__file__).resolve()
    for cand in (here.parents[2] / "lib" / f"{name}.py", Path(os.path.expanduser(f"~/tools/lib/{name}.py"))):
        if cand.is_file():
            spec = importlib.util.spec_from_file_location(f"sch_{name}", cand)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise RuntimeError(f"lib/{name}.py not found beside the sch package or under ~/tools")


def stm32db():
    return _lib("stm32db")


def pinroles():
    return _lib("pinroles")


def pin_sets(mpn: str, db_file: Path | None = None) -> tuple[dict[str, list[tuple[str, str, list[str]]]], str]:
    """Package position -> every (name, type, signals) ST lists there, and the
    database file's name; ({}, why) when there is no database or no such part."""
    sdb = stm32db()
    if db_file is None:
        db = sdb.find_db()
        if db is None:
            return {}, "no STM32 pin database ($STM32_DB)"
        db_file = sdb.build_index(db).get(sdb.normalize(mpn))
        if db_file is None:
            return {}, f"{mpn} is not in {db}"
    sets, _package = sdb.load_pin_sets(str(db_file))
    return {str(pos): listed for pos, listed in sets.items()}, os.path.basename(str(db_file))


# A WCH part's symbol names each pin with its whole function list,
# "PA0/T2C1/CTS2/C1P1/A0": that is its pin table. A function written with a
# trailing underscore (T2C4_, TX2_) is a remap, and a CH32 remap moves a whole
# peripheral's pin group at once, so only default functions give a role.
_WCH = [
    (re.compile(r"^A(\d+)$"), "ADC1_IN{0}"),
    (re.compile(r"^T(\d+)C(\d+)(N?)$"), "TIM{0}_CH{1}{2}"),
    (re.compile(r"^TX(\d+)$"), "USART{0}_TX"),
    (re.compile(r"^RX(\d+)$"), "USART{0}_RX"),
    (re.compile(r"^(CTS|RTS|CK)(\d+)$"), "USART{1}_{0}"),
    (re.compile(r"^(SDA|SCL)$"), "I2C1_{0}"),
    (re.compile(r"^(MISO|MOSI|SCK)$"), "SPI1_{0}"),
    (re.compile(r"^CS$"), "SPI1_NSS"),
]


def symbol_sets(comp) -> tuple[dict[str, list[tuple[str, str, list[str]]]], str]:
    """Package position -> [(pin name, type, signals)] read off a WCH symbol's
    pin names; ({}, why) when the names carry no function list."""
    sets: dict[str, list[tuple[str, str, list[str]]]] = {}
    for q in getattr(getattr(comp, "symbol", None), "pins", []) or []:
        toks = [t.strip() for t in str(q.name).split("/") if t.strip()]
        if not toks or not re.fullmatch(r"P[A-K]\d+", toks[0]):
            continue
        signals = []
        for t in toks[1:]:
            for pat, fmt in _WCH:
                m = pat.match(t)
                if m:
                    signals.append(fmt.format(*m.groups()))
                    break
        sets[str(q.number)] = [(toks[0], "I/O", signals)]
    if not sets:
        return {}, "the symbol's pin names carry no function list"
    return sets, "the symbol's pin names (WCH), default functions only"


def symbol_remaps(comp) -> dict[str, list[str]]:
    """Package position -> the remapped functions a WCH symbol's pin names
    carry (a trailing _: TX2_, T2C3_, I2C_). Shown, never a role: a remap
    moves a whole peripheral's pins at once (AFIO), so a `needs` search
    does not count one. The CH32X035G8U6's I2C is remap only, and
    `sch pins` listed none. The group each takes is the
    datasheet's Table 2-3."""
    out: dict[str, list[str]] = {}
    for q in getattr(getattr(comp, "symbol", None), "pins", []) or []:
        toks = [t.strip() for t in str(q.name).split("/") if t.strip()]
        if not toks or not re.fullmatch(r"P[A-K]\d+", toks[0]):
            continue
        got = []
        for t in toks[1:]:
            if not t.endswith("_"):
                continue
            core = t.rstrip("_")
            if core == "I2C":
                got += ["I2C1_SCL", "I2C1_SDA"]
                continue
            for pat, fmt in _WCH:
                m = pat.match(core)
                if m:
                    got.append(fmt.format(*m.groups()))
                    break
        if got:
            out[str(q.number)] = list(dict.fromkeys(got))
    return out


def remap_lines(comp) -> list[str]:
    """The remaps by function, for the board's view: `I2C1_SCL  24 25 26 27`."""
    by: dict[str, list[str]] = {}
    for pos, sigs in sorted(symbol_remaps(comp).items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 10**6):
        for sg in sigs:
            by.setdefault(sg, []).append(pos)
    if not by:
        return []
    return ["remaps (a peripheral's pins move together, AFIO; not a role; the group is the datasheet's Table 2-3):"] + \
        [f"  {sg:12} {' '.join(ps)}" for sg, ps in sorted(by.items())]


def pin_names(mpn: str, db_file: Path | None = None) -> tuple[dict[str, str], str]:
    """Package position -> ST's pin name (both names at a remappable position)."""
    sets, note = pin_sets(mpn, db_file)
    return {pos: " / ".join(n for n, _, _ in listed) for pos, listed in sets.items()}, note


def mpn_of(part) -> str:
    """The manufacturer part number a circuit part was filed under."""
    comp = getattr(part, "comp", None)
    mpn = getattr(comp, "mpn", "") if comp is not None else ""
    return mpn if isinstance(mpn, str) and mpn else str(getattr(part, "value", "") or "")


@dataclass
class Line:
    net: str
    pin: str
    name: str          # ST's pin name, when the database is there
    side: str          # B R T L on the board, the side of the chip the pin leaves
    to: str            # REF.PAD, the nearest pad the net reaches on another part
    length: float      # mm, straight
    off: float         # degrees between the pin's bearing from the chip centre and the target's
    x: float = 0.0
    y: float = 0.0
    tx: float = 0.0
    ty: float = 0.0
    crossings: int = 0
    role: str = ""     # what the net needs from its pin, "" when nothing says
    why: str = ""      # needs ROLE | declared | guessed from ...
    ok: bool | None = None   # does the pin give it; None when there is no role
    signal: str = ""   # the pin's signal that gives it
    pulled: str = ""   # UCPDn when an input sits on that instance's dead-battery pin


def _bearing(dx: float, dy: float) -> float:
    return math.degrees(math.atan2(dy, dx))


def _side(dx: float, dy: float) -> str:
    a = _bearing(dx, dy) % 360
    return "R" if a < 45 or a >= 315 else "T" if a < 135 else "L" if a < 225 else "B"


def escape_cross(pads: list[tuple[float, float]], anchors: list[tuple[float, float]]):
    """A crossing test for traces that leave a small chip and run round it:
    two nets must cross when their pins, going round the chip, come in the
    other order from their targets as the chip sees them. Angles are unwrapped
    from a cut behind the chip, opposite where `anchors` (one pad per net)
    lie. Straight lines from a 4 mm QFN to parts 30 mm off cross whenever two
    pins sit on different sides, which routing never needs (the H-bridge:
    40 straight-line crossings that a descent could not lower; the
    client test board read 171 by straight lines and 47 this way)."""
    cx = sum(x for x, _ in pads) / len(pads)
    cy = sum(y for _, y in pads) / len(pads)
    vx = sum(math.cos(math.atan2(y - cy, x - cx)) for x, y in anchors)
    vy = sum(math.sin(math.atan2(y - cy, x - cx)) for x, y in anchors)
    cut = math.atan2(vy, vx) + math.pi

    def ang(x, y):
        return (math.atan2(y - cy, x - cx) - cut) % (2 * math.pi)

    def cross(p1, t1, p2, t2):
        return (ang(*p1) - ang(*p2)) * (ang(*t1) - ang(*t2)) < 0
    return cross


def reach(board, ref: str, skip=frozenset(), unplaced=frozenset()) -> dict[int, list[tuple[str, object]]]:
    """Net id -> (part, pad) for every pad the net reaches off `ref`. A
    two-pad part in series counts by what its other side reaches: NTC1_ADC
    runs through R6 to J3, so the line points at J3 whether or not R6 is
    placed yet (the pin assignment is made with only the connectors and the
    chips put). A part whose other side is a power net
    (a pull-up, a filter cap) counts as itself. A part in `unplaced` (still
    at the seed's spot) is no end: a line to it points nowhere real (thermo
    run 2: LED ran through R2 to D1 at its seed spot 40 mm off the board,
    and the search moved LED for it). A net that reaches only such parts
    has no line."""
    pr = pinroles()
    parts = {c.ref: c for c in board.components}
    direct: dict[int, list[tuple[str, object]]] = {}
    for c in board.components:
        if c.ref == ref:
            continue
        for pd in c.pads:
            if pd.net > 0:
                direct.setdefault(pd.net, []).append((c.ref, pd))
    out: dict[int, list[tuple[str, object]]] = {}
    for net, hits in direct.items():
        got = []
        for r, pd in hits:
            others = [q for q in parts[r].pads if q.number != pd.number]
            if len({q.number for q in parts[r].pads}) == 2 and others:
                far = others[0].net
                name = board.nets.get(far, "") if far > 0 else ""
                if far != net and name and name not in skip and not name.startswith("unconnected") \
                        and not pr._is_power(name.upper()):
                    beyond = [(r2, q) for r2, q in direct.get(far, []) if r2 != r]
                    placed = [(r2, q) for r2, q in beyond if r2 not in unplaced]
                    if placed:
                        got += placed
                        continue
                    if beyond and r in unplaced:
                        continue                  # the series part and its far end both still at the seed's spots
            if r in unplaced:
                continue
            got.append((r, pd))
        if got:
            out[net] = got
    return out


def measure(board, ref: str, skip: set[str], names: dict[str, str] | None = None, unplaced=frozenset()) -> list[Line]:
    """One line per signal pin of `ref` on a pcb.board.Board (mm, Y up). Nets in
    `skip` (the circuit's power nets) and nets that reach no other part are left out."""
    comp = next((c for c in board.components if c.ref == ref), None)
    if comp is None:
        raise SystemExit(f"{ref} is not on the board")
    hits = reach(board, ref, skip, unplaced)
    lines, anchors = [], []
    for pd in comp.pads:
        net = board.nets.get(pd.net, "") if pd.net > 0 else ""
        if not net or net in skip or net.startswith("unconnected") or pd.net not in hits:
            continue
        anchors.append((hits[pd.net][0][1].x, hits[pd.net][0][1].y))
        r, t = min(hits[pd.net], key=lambda rt: math.hypot(rt[1].x - pd.x, rt[1].y - pd.y))
        off = abs((_bearing(t.x - comp.x, t.y - comp.y) - _bearing(pd.x - comp.x, pd.y - comp.y) + 180) % 360 - 180)
        lines.append(Line(net, pd.number, (names or {}).get(pd.number, ""), _side(pd.x - comp.x, pd.y - comp.y),
                          f"{r}.{t.number}", math.hypot(t.x - pd.x, t.y - pd.y), off, pd.x, pd.y, t.x, t.y))
    cross = escape_cross(list({pd.number: (pd.x, pd.y) for pd in comp.pads}.values()), anchors) if lines else None
    for l1, l2 in itertools.combinations(lines, 2):
        if cross((l1.x, l1.y), (l1.tx, l1.ty), (l2.x, l2.y), (l2.tx, l2.ty)):
            l1.crossings += 1
            l2.crossings += 1
    return lines


def check_roles(lines: list[Line], sets: dict[str, list], needs: dict[str, str], outputs=frozenset()) -> None:
    """Fill each line's role and whether its pin gives it: every listing at the
    position counts (pin 43 is PA11 or PA9). EXTI nets sharing a line number,
    nets sharing a timer against pinroles.timer_clashes, and an input on a
    dead-battery pin (`outputs`: pinroles.parse_outputs) fail."""
    pr = pinroles()
    for l in lines:
        role, pat, why = pr.expected_role(l.net, needs)
        l.role, l.why = role or "", why or ""
        if not role:
            continue
        l.ok = False
        for _name, kind, signals in sets.get(l.pin, []):
            ok, sig = pr.pin_can(pat, kind, signals)
            if ok:
                l.ok, l.signal = True, sig
                break
    on_line: dict[int, list[Line]] = {}
    for l in lines:
        if l.role == "EXTI" and sets.get(l.pin):
            n = pr.exti_line(sets[l.pin][0][0])
            if n is not None:
                on_line.setdefault(n, []).append(l)
    for n, ls in on_line.items():
        if len(ls) > 1:
            for l in ls:
                l.ok = False
                l.why += f"; EXTI{n} also " + ", ".join(o.net for o in ls if o is not l)
    by = {l.net: l for l in lines}
    for inst, nets in pr.timer_clashes([(l.net, l.role, l.signal) for l in lines if l.ok]).items():
        for n in nets:
            by[n].ok = False
            by[n].why += f"; {inst} also " + ", ".join(o for o in nets if o != n) + \
                f" (nets share a timer only when all need {inst}_CH)"
    for l in lines:
        ucpd = pr.dead_battery(sets.get(l.pin))
        if ucpd and not pr.drives(l.net, l.role, outputs):
            l.pulled = ucpd
            if l.role:
                l.ok = False
                l.why += f"; {ucpd} dead-battery pull-down: an input reads 0 at boot (`needs out` if the MCU only drives it)"


def totals(lines: list[Line]) -> tuple[int, float]:
    """(crossings between pin lines, mm of line)."""
    return sum(l.crossings for l in lines) // 2, sum(l.length for l in lines)


def render(lines: list[Line], ref: str, db_note: str) -> str:
    n_cross, mm = totals(lines)
    out = [f"{ref}: {len(lines)} signal pins, {n_cross} crossings between their lines (escape order), {mm:.0f} mm of straight line",
           f"pin names: {db_note}",
           "", f"{'pin':>4} {'name':12} {'net':14} side {'to':10} {'mm':>6} {'off':>5} {'cross':>5}  {'needs':10} ok"]
    key = lambda l: (int(l.pin) if l.pin.isdigit() else 10**6, l.pin)
    for l in sorted(lines, key=key):
        ok = "" if l.ok is None else ("yes" if l.ok else "NO")
        out.append(f"{l.pin:>4} {l.name[:12]:12} {l.net[:14]:14} {l.side:^4} {l.to[:10]:10} {l.length:6.1f} {l.off:5.0f} {l.crossings:5d}  {l.role[:10]:10} {ok}")
    worst = sorted((l for l in lines if l.off >= 90), key=lambda l: (-l.crossings, -l.off))
    if worst:
        out += ["", "facing away (off 90 or more), most crossed first: " + ", ".join(f"{l.net} (pin {l.pin})" for l in worst)]
    said = [l for l in lines if l.role]
    bad = sorted((l for l in said if l.ok is False), key=key)
    out += ["", f"needs: {len(said) - len(bad)} of {len(said)} given by their pins; {len(lines) - len(said)} nets say nothing "
                f"(a `needs` line in the circuit file says what a net needs)"]
    out += [f"  NOT GIVEN: {l.net} on pin {l.pin} {l.name} needs {l.role}  [{l.why}]" for l in bad]
    out += [f"  PULLED LOW AT RESET: {l.net} on pin {l.pin} {l.name}: {l.pulled}'s dead-battery Rd (~5 k) until "
            f"firmware releases it; an input reads 0 at boot. `needs out ROLE {l.net}` if the MCU only drives it"
            for l in sorted(lines, key=key) if l.pulled and not l.role]
    return "\n".join(out)


def table(circ, ref: str, sets: dict[str, list], needs: dict[str, str], outputs=frozenset()) -> str:
    """Before a board: every I/O pin of `ref`, what it can do and the net the
    circuit file puts on it; the free pins by peripheral; whether each net's
    pin gives what its `needs` line asks."""
    syms = getattr(getattr(circ.parts[ref].comp, "symbol", None), "pins", []) or []
    number = {str(q.name): str(q.number) for q in syms}
    number.update({str(q.name).split("/")[0]: str(q.number) for q in syms})
    net_at: dict[str, str] = {}
    for n in circ.nets:
        if n.power:
            continue
        for r, p in n.pins:
            if r == ref:
                net_at[number.get(str(p), str(p))] = n.name
    key = lambda p: (int(p) if p.isdigit() else 10**6, p)
    io = {p: listed for p, listed in sets.items() if any(k in ("I/O", "MonoIO") for _, k, _ in listed)}
    remaps = symbol_remaps(circ.parts[ref].comp)
    out = [f"{ref}: {len(io)} I/O pins, {sum(p in net_at for p in io)} on a net, {sum(p not in net_at for p in io)} free",
           "", f"{'pin':>4} {'name':14} {'net':20} can" + ("   (remap: moves the peripheral's pins together; not a role)" if remaps else "")]
    for p in sorted(io, key=key):
        name = " / ".join(n for n, _, _ in io[p])
        sigs = sorted({s for _, _, ss in io[p] for s in ss})
        out.append(f"{p:>4} {name[:14]:14} {net_at.get(p, '-')[:20]:20} {' '.join(sigs)}"
                   + (f"   remap: {' '.join(remaps[p])}" if remaps.get(p) else ""))
    by_periph: dict[str, list[str]] = {}
    for p in sorted(io, key=key):
        if p not in net_at:
            for f in sorted({s.split("_")[0] for _, _, ss in io[p] for s in ss}) or ["GPIO"]:
                by_periph.setdefault(f, []).append(p)
            for f in sorted({s.split("_")[0] for s in remaps.get(p, [])}):
                by_periph.setdefault(f"{f} remap", []).append(p)
    if by_periph:
        out += ["", "free, by peripheral:"] + [f"  {f:8} {' '.join(ps)}" for f, ps in sorted(by_periph.items())]
    lines = [Line(net, p, "", "", "", 0.0, 0.0) for p, net in net_at.items() if p in sets]
    check_roles(lines, sets, needs, outputs)
    said = [l for l in lines if l.why.startswith("needs")]
    bad = sorted((l for l in lines if l.ok is False), key=lambda l: key(l.pin))
    out += ["", f"needs lines: {len(said)} of {len(lines)} signal nets; only those move in --search"]
    out += [f"  NOT GIVEN: {l.net} on pin {l.pin} needs {l.role}  [{l.why}]" for l in bad]
    return "\n".join(out)
