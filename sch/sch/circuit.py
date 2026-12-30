# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Circuit file: plain text, one statement per line.

    page power POWERIN buck         # a page of the drawing: its name (a file stem) and the blocks on it;
    page mcu MCU                    # a net touching two pages crosses as a hierarchical label, the root
                                    # sheet is written from these lines; no page line: one page, as ever

    title Hall sensor sub board
    devboard                    # a breakout: every connector is pin 1 GND, pin 2 the supply, then signals; no ground FAILs
    part U1 ATMEGA328P-AU       # refdes, then the maker's part number: the part is the value
    part R1 0603WAF1002T5E 10k   # the value may be repeated for the reader; anything else there is refused
    part U2 NE556DR             # the number the library files it under, exactly
    part D1 BZT52B10_RHG        # a line is split on spaces, so an MPN with one in it ("BZT52B10 RHG")
                                # is named by the part's folder, which writes a space as _ (`parts find`
                                # prints the MPN; both names are taken wherever a part is named)
    part J2 S4B-ZR-SM4A-TF(LF)(SN) label=CHAIN_A kind=connector   # label= is a name, shown where the part has no value
    part RV1 3314J-1-103E label="RATE"                  # quotes when a label has a space
    part Y1 Q13FC13500004 kind=passive   # kind= when the refdes prefix does not say (Y, RN...); Q and K need none
    part J4 PZ254V-11-02P kind=jumper   # a strap header (an address jumper): a connector that carries no ground
    part C7 0603B104K101NT side=bottom    # side= puts it on the board's bottom when the board is seeded
    part R24 0603WAF0000T5E 0Ω dnp        # dnp: drawn and placed, never fitted; KiCad's DNP flag on symbol and footprint, fab leaves it off
    part J2 PZ254V-11-06-0950 kind=connector holes   # holes: the footprint's plated holes take wires or another board's pins; nothing
                                  # fitted, off the BOM and CPL, no part number printed; drawn as fitted (no DNP X)
    part U1A TLV9002IDDFR             # one unit of a split part (`parts split`): U1A and U1B are two
    part U1B TLV9002IDDFR             # placements of the one component U1, one footprint, one BOM line
    net VCC  U1.VCC C1.1 R1.1 J1.1   # pins by number or by symbol pin name
    net OUT  U1.2 R1.2 J1.2          # a pin carries one net: on two lines it is refused, and a net
                                     # written over several lines keeps the one name
    power VCC GND                # these nets become ports, never wires
    open U1.6 S1.3               # pins left open on purpose: each wears KiCad's no-connect X on its tip (ERC hears
                                 # it was meant), a pin the symbol hides is drawn; an open pin is on no net
    joined VO                    # a net whose output pins are joined on purpose: paralleled (an opto's two VO
                                 # pins, a bridge's OUT1 and OUT2), taking turns (two SDO on one MISO) or held
                                 # at a rail; ERC's two-outputs error on it is a report line, elsewhere a FAIL
    reference VREF down          # a reference: its own named symbol, down (a single supply's V/2) or up (a rail reference)
    flag IN in "2.2 to 5.5 V"    # a terminal of the block: flagged at its boundary even when the net
    flag OUT out                 # stays inside; in|out|inout is the flag's shape in KiCad, the caption the card's
    flag SYS out block=BATTERY   # a pasted block's own terminal (sch paste writes it): read by that block's tile
                                 # alone, as its library folder read it (`out` on a rail: a rail the block makes)
    label SVF_LP LP              # what the net's labels read on the sheet, when it is not the net's name: a pasted
                                 # block's LP stays LP while the net carries the copy's name (KiCad joins labels
                                 # by text, so the text belongs to one net and is no other net's name)
    needs TIM3_CH OUT1_EN OUT2_EN   # what these nets need from their MCU pin: ADC, timer, UART, a channel family
                                    # (TIM3_CH), one signal (USART2_TX), GPIO, or EXTI (no two on one line number);
                                    # sch pins and netlist-check read it, the drawing and the netlist do not
    class MOTOR 100 VIN VM_RAW      # a board net class: name, track width in mil, then nets or globs (HB*_OUT*)
    class OUT 30 clearance=8 via=32/16 HB*_OUT*   # clearance= and via=DIAMETER/DRILL when wanted, mil too
    class Default 8 clearance=7     # no nets: sets the class every other net is in; 0.2mm also reads, as mm
                                    # pcb seed and pcb update write these into the .kicad_pro; the drawing ignores them
    plan One paragraph: the chillest way to get this done, and its knobs.
    plan The reasoning, by question, goes in docs/how-we-got-here.md.
    plan Does VREF hold 1.65 V with both filters on it?   # a sentence ending in ? is a question for the sim:
                                    # `sim init` drafts a bench for it, `sch status` shows a sim row; no question, no sim

The placement vocabulary (docs/vocabulary.md), part of the design and
not of one drawing, so a pasted block re-places rather than carrying
frozen geometry:

    face R3.2 up                 # that pin points that way
    drops GND on H1 left 5 7 11  # a symbol per pin, nested by rank, off that side
    rail +3V3 on H1.3            # the part's one rail symbol hangs here; on a regulator's side pin on the rail its
                                 # block makes (feedback tied to the output), the pin wears the rail's symbol a grid
                                 # over its row and no return runs over the chip to the output node
    room H1 left 8               # grids beside H1 no part may take
    group R3 C6 SW2              # carried; the placer does not read it
    column RESET after H1.12 R3  # the router wires these to each other first, however far; the placer does not read it
    clear 2                      # grids of wire between any two pins, sheet-wide

`face`, `drops`, `rail`, `room` and `clear` are defaults the placer
applies with no line written; a line settles what the derivation cannot,
and the known case is a part between two rails. `group` and `column`
were the orbit placer's; pin-blocks draws its own columns, so a drawing
gone wrong goes to `sch rebuild --block` or `sch gather`, not to these
two. A `column` line's pins are wired to each other however far apart
(a flag pair in one block made a wire), when a path exists; on a drawing
already made, `unport` and `unwire` the pins so the router draws the net
again, or use `sch edit "join A.PIN B.PIN"`. None of them changes
`netlist_sha`, so a drawing already pulled still replays after one.

A pasted block's lines come from its library block: `sch paste` writes
the block's vocabulary and board lines (near, bypass, tuck, tap, put,
class) with its parts, renamed, under `# lines of library block NAME
(COPY), brought ...`; a design pasted before the block had them catches
up with `sch paste DESIGN --lines` (sch/blocklines.py), which leaves a
block whose comment is there and a line the designer already wrote.

A comment starts at a # that begins the line or follows a space; a #
inside a word is part of the name (`U1.RESET#`, `CS#`), here and in
`sch add --net`. `plan` lines join into one paragraph and a build
refuses a circuit without one.
Pin names are matched against the
filed symbol, ignoring case, spaces, and underscores, so
`U1.VCC`, `U1.1`, and `U1.rst_a` (for "RST A") all work.

The part number is what gets ordered, and the value is the filed
part's, always. The slot after the part number may repeat that value
for the reader, or hold nothing; any other word there is refused at
load (`part R4 0603WAF1001T5E 100k` when 0603WAF1001T5E is the 1 kΩ: the legacy sheet,
fifteen parts carrying a copied part number: someone will
reuse a part and rename its value unless that is impossible). A name
for a part goes in `label=`, shown on the sheet where the part has no
value of its own.

Every part but the resistors and capacitors prints its part number:
alone where the part has no value or label ("TPS2121RUXR"), else on the
line under it ("10kΩ" over "MCP41010-I/SN"), KiCad field PN; where a
voltage rating has that line, after a colon ("10uH: SWPA4030S100MT").
`pn=hide` on a part line turns one part's off, `pn=show` prints one
after a colon ("P-FET: AO4407A") and turns a resistor's or capacitor's
on, `pn=under` turns it on under the value. `hide pn` on a line of its
own turns them all off but the parts whose line asks. `show pn` is
read and changes nothing: it is what a file wrote when this was asked
for per design.

A passive's voltage rating prints one line past its value ("10uF" then
"25V") when the filed part has one (`parts ratings`); its tolerance,
tempco, power and current ride along as hidden KiCad fields. `hide
rating` on a line of its own leaves every passive's value alone on the
sheet, the way a maker's circuit states it (a datasheet's application
figure); `rating=hide` or `rating=show` on a part line settles that part
either way. The rating stays a field in KiCad and the BOM.

A dual op amp or a dual transistor is placed as its units, one device
each, once `parts split` has filed a unit map: name them U1A and U1B
and each wires, places and turns on its own. KiCad gets one multi-unit
symbol under one reference, so the board and the BOM see one
component, and `label=` on either unit speaks for both. The bare
refdes still works and still means the whole part drawn as one symbol,
so filing a map never changes a sheet already drawn.
"""
from __future__ import annotations

import math
import os
import re

import logging
from pathlib import Path

from dataclasses import dataclass, field

from . import pinstack
from .model import KINDS, Circuit, Net, Part, classify_ref, pn_by_default

log = logging.getLogger(__name__)


SIDES = ("up", "down", "left", "right")
RULES = ("face", "drops", "rail", "room", "group", "column", "clear", "draw", "bypass", "tuck", "near", "tap", "put", "lane")
PUT_VERBS = ("put", "move", "rot", "side", "lock", "unlock")      # pcb put's plain commands: the ref is the word after


@dataclass
class Rule:
    """One placement-vocabulary line, as written (docs/vocabulary.md).

    Every ref the line names is in `refs`, as (ref, pin) with pin "" when
    the line names a whole part. One list, so `sch rename` and a paste's
    ref map rewrite all seven verbs by walking it, and a verb added later
    is rewritten without touching either."""
    verb: str
    refs: list[tuple[str, str]] = field(default_factory=list)
    net: str = ""
    side: str = ""              # up | down | left | right
    grids: float = 0.0
    name: str = ""
    lineno: int = 0
    parts: int = 0              # draw: how many leading refs are the parts drawn; a ref with a pin after them is the anchor, the rest the via chain
    mil: float = 0.0            # tuck: the gap off the anchor, mil; 0 is the tool's default

    def text(self) -> str:
        """The line as it would be written back."""
        r = [f"{a}.{b}" if b else a for a, b in self.refs]
        if self.verb == "draw":
            rest = self.refs[self.parts:]
            anchor = [f"{a}.{b}" for a, b in rest if b]
            via = [a for a, b in rest if not b]
            return f"draw {' '.join(r[:self.parts])} {self.name}" + (f" {anchor[0]}" if anchor else "") \
                + (f" {self.net}" if self.net and not anchor else "") + (f" via {' '.join(via)}" if via else "")
        if self.verb == "face":
            return f"face {r[0]} {self.side}"
        if self.verb == "drops":
            return f"drops {self.net} on {self.refs[0][0]} {self.side} {' '.join(b for _a, b in self.refs)}"
        if self.verb == "rail":
            return f"rail {self.net} on {r[0]}"
        if self.verb == "room":
            return f"room {r[0]} {self.side} {self.grids:g}"
        if self.verb == "group":
            return f"group {' '.join(r)}"
        if self.verb == "column":
            return f"column {self.name} after {' '.join(r)}"
        if self.verb == "bypass":
            return f"bypass {r[0]} " + (self.name if self.name == "bulk" else " ".join(r[1:])) \
                + (" beside" if self.side == "beside" else "") \
                + (f" {self.name}" if self.name in ("apart", "pin") else "")
        if self.verb == "near":
            return f"near {' '.join(r)}"
        if self.verb == "tap":
            return f"tap {r[0]} {r[1]}"
        if self.verb == "lane":
            return f"lane {r[0]} {self.name}"
        if self.verb == "tuck":
            return f"tuck {r[0]}" + (f" {self.mil:g}" if self.mil else "")
        if self.verb == "put":
            return "put " + self.name.format(*r)
        return f"clear {self.grids:g}"


def _ref_pin(word: str, where: str) -> tuple[str, str]:
    ref, _dot, pin = word.partition(".")
    if not ref or not pin:
        raise ValueError(f"{where}: want REF.PIN, got {word!r}")
    return ref, pin


def _maybe_pin(word: str) -> tuple[str, str]:
    """A ref, or a ref and a pin when the line names one: `group` and
    `column` take either, and a rename has to rewrite the ref in both."""
    ref, _dot, pin = word.partition(".")
    return (ref, pin) if ref else (word, "")


def _side(word: str, where: str) -> str:
    if word.lower() not in SIDES:
        raise ValueError(f"{where}: side must be one of {', '.join(SIDES)}, got {word!r}")
    return word.lower()


def _grids(word: str, where: str) -> float:
    try:
        return float(word)
    except ValueError:
        raise ValueError(f"{where}: want a number of grids, got {word!r}")


_PIN_WORD = re.compile(r"^[A-Za-z][A-Za-z0-9_]*\.[A-Za-z0-9_+\-]+$")


def put_refs(command: str) -> tuple[str, list[tuple[str, str]]]:
    """A `put` line's pcb put command as a template ({0}, {1} ... where each ref
    stands) and the (ref, pin) it names in order, so a paste or a rename rewrites
    them as it rewrites every other line's. A relative command names REF.PIN words;
    a plain one (put, move, rot, side, lock) the part after its verb; `put REF`
    alone is the root; `put REF X Y [DEG]` is a plain put, its own `put` word
    dropped as pcb put's transcript writes it (`put put U1 ...` reads too)."""
    out, refs = [], []
    cmds = [c.strip() for c in command.replace("{", "{{").replace("}", "}}").split(";") if c.strip()]
    for c in cmds:
        words = re.findall(r"[^\s,]+|,", c)
        plain = words[0].lower() in PUT_VERBS
        if plain and words[0].lower() in ("lock", "unlock") and len(words) > 1 and words[1] == "net":
            who = set()
        elif plain and words[0].lower() == "move":
            who = set(range(1, len(words) - 2))
        elif plain:
            who = {1}
        elif len(words) == 1 or (len(words) == 2 and re.match(r"^-?[0-9.]+$", words[1])):
            who = {0}                                   # the root: `put U2`, or `put U2 90` turned on its own board
        elif len(words) >= 3 and all(re.match(r"^-?[0-9.]+$", w) for w in words[1:3]):
            who = {0}                                   # a plain put as the transcript records it, its own `put` word dropped: `put U1 30 -30 180`
        else:
            who = {i for i, w in enumerate(words) if _PIN_WORD.match(w)}
        text = []
        for i, w in enumerate(words):
            if i in who:
                ref, _dot, pin = w.partition(".") if not plain else (w, "", "")
                text.append("{%d}" % len(refs))
                refs.append((ref, pin))
            else:
                text.append(w)
        out.append(" ".join(text).replace(" ,", ","))
    return "; ".join(out), refs


def rule(verb: str, args: list[str], where: str) -> Rule:
    """One vocabulary line into a Rule, or a ValueError naming the line.
    Shape only: whether the refs, pins and nets exist is settled in
    `load`, where the parts are known."""
    if verb == "lane":
        # lane REF over|under: the return REF belongs to runs on that side of
        # its signal path, whatever its input's place on the unit says
        if len(args) != 2 or args[1].lower() not in ("over", "under"):
            raise ValueError(f"{where}: want `lane REF over|under`")
        return Rule("lane", [(args[0], "")], name=args[1].lower())
    if verb == "face":
        if len(args) != 2:
            raise ValueError(f"{where}: want `face REF.PIN {'|'.join(SIDES)}`")
        return Rule("face", [_ref_pin(args[0], where)], side=_side(args[1], where))
    if verb == "drops":
        if len(args) < 5 or args[1].lower() != "on":
            raise ValueError(f"{where}: want `drops NET on REF SIDE PIN [PIN ...]`")
        ref = args[2]
        return Rule("drops", [(ref, q) for q in args[4:]], net=args[0], side=_side(args[3], where))
    if verb == "rail":
        if len(args) != 3 or args[1].lower() != "on":
            raise ValueError(f"{where}: want `rail NET on REF.PIN`")
        return Rule("rail", [_ref_pin(args[2], where)], net=args[0])
    if verb == "room":
        if len(args) != 3:
            raise ValueError(f"{where}: want `room REF SIDE N`")
        return Rule("room", [_maybe_pin(args[0])], side=_side(args[1], where), grids=_grids(args[2], where))
    if verb == "group":
        if len(args) < 2:
            raise ValueError(f"{where}: want `group REF REF [REF ...]` -- a group of one is not a group")
        return Rule("group", [_maybe_pin(a) for a in args])
    if verb == "column":
        if len(args) < 3 or args[1].lower() != "after":
            raise ValueError(f"{where}: want `column NAME after REF [REF ...]`")
        return Rule("column", [_maybe_pin(a) for a in args[2:]], name=args[0])
    if verb == "draw":
        # draw REF [REF ...] NAME [REF.PIN] [via REF ...]: these parts take the
        # named precedent (a template of docs/pin-blocks.md, a sheet in
        # examples/pin-shapes), from that anchor pin, through those series parts
        from .templates import DRAW_NAMES
        rest = list(args)
        parts = []
        while rest and rest[0] not in DRAW_NAMES:
            parts.append(rest.pop(0))
        if not parts or not rest:
            raise ValueError(f"{where}: want `draw REF [REF ...] NAME [REF.PIN] [via REF ...]`, NAME one of {', '.join(sorted(DRAW_NAMES))}")
        name = rest.pop(0)
        refs = [(a, "") for a in parts]
        net = ""
        if rest and rest[0].lower() != "via":
            # REF.PIN, or a net's name: a network with no chip starts at a
            # flag's net (`draw C1 hang-to-ground VIN`)
            if "." in rest[0]:
                refs.append(_ref_pin(rest.pop(0), where))
            else:
                net = rest.pop(0)
        if rest:
            if rest[0].lower() != "via" or len(rest) < 2:
                raise ValueError(f"{where}: after the pin, `via REF [REF ...]`")
            refs += [(v, "") for v in rest[1:]]
        return Rule("draw", refs, name=name, parts=len(parts), net=net)
    if verb == "bypass":
        # bypass CAP REF.PIN [REF.PIN ...]: the pins this cap decouples, one
        # cap for adjacent pins on one rail; `bypass CAP bulk`
        # is a rail's bulk cap, serving no pin, drawn apart
        # A last word `beside` stands a cap on a side pin another line's cap
        # already takes in the next column out, teed off the pin's row run on
        # past it (the 10 uF beside its 0.1 uF); without it the cap keeps the
        # decoupling row
        # A last word `apart` draws this cap apart from its pin (the caps' own
        # row, under the tile), `pin` at its pin, whatever the design's
        # `bypass apart` line says; the pins are kept, for the board
        where_ = ""
        if len(args) > 2 and args[-1].lower() in ("apart", "pin"):
            where_ = args[-1].lower()
            args = args[:-1]
        beside = len(args) > 2 and args[-1].lower() == "beside"
        if beside:
            args = args[:-1]
        if where_ and len(args) >= 2 and args[1].lower() == "bulk":
            raise ValueError(f"{where}: `bypass CAP bulk` stands apart already; `{where_}` is for a cap that names its pins")
        if len(args) < 2:
            raise ValueError(f"{where}: want `bypass CAP REF.PIN [REF.PIN ...] [beside] [apart|pin]`, `bypass CAP bulk [beside]`, `bypass apart` or `bypass near`")
        if args[1].lower() == "bulk":
            if len(args) != 2:
                raise ValueError(f"{where}: `bypass CAP bulk` names no pins")
            return Rule("bypass", [(args[0], "")], name="bulk", side="beside" if beside else "")
        return Rule("bypass", [(args[0], "")] + [_ref_pin(a, where) for a in args[1:]], side="beside" if beside else "",
                    name=where_)
    if verb == "near":
        # near REF.PIN REF.PIN [REF.PIN ...]: these pads sit together on the
        # board, on one net or across nets (a cap's pads beside the pins they
        # span: placement intent from the physics, thermo); the board
        # reads it (pcb tuck), the drawing ignores it. The
        # switcher's ground pin, input cap and output caps tucked against each
        # other. pcb tuck measures to a partner pad's nearest edge, so a wide
        # pad is met from beside the chip (thermo C1)
        pads = [_ref_pin(a, where) for a in args]
        if len(pads) < 2:
            raise ValueError(f"{where}: want `near REF.PIN REF.PIN [REF.PIN ...]`")
        return Rule("near", pads)
    if verb == "tap":
        # tap PIN PAD: PIN's only copper is one run from PAD, a leaf off its
        # net (a buck's FB sensed at the output cap, a VDD pin
        # fed through its bypass cap). The board reads it (pcb wire --near
        # --easy lays the run first, the grade checks it), the drawing ignores it
        if len(args) != 2:
            raise ValueError(f"{where}: want `tap REF.PIN REF.PIN`, the pin and the pad it taps")
        pin, pad = _ref_pin(args[0], where), _ref_pin(args[1], where)
        if pin == pad:
            raise ValueError(f"{where}: a pin cannot tap itself")
        return Rule("tap", [pin, pad])
    if verb == "tuck":
        # tuck REF [MIL]: a board anchor. `pcb tuck BOARD` with no anchors
        # takes these lines in file order; the rest of REF's block tucks
        # in against it, MIL off its pads (Micro J: fourteen
        # anchors and four gaps typed by hand every run)
        if not args or len(args) > 2:
            raise ValueError(f"{where}: want `tuck REF [MIL]`")
        mil = 0.0
        if len(args) == 2:
            try:
                mil = mil_mm(args[1], f"{where}: tuck {args[0]}") / MIL
            except ValueError as e:
                raise ValueError(f"{where}: want `tuck REF [MIL]`; {e}")
            if mil <= 0:
                raise ValueError(f"{where}: a gap is a positive number of mil")
        return Rule("tuck", [(args[0], "")], mil=mil)
    if verb == "put":
        # put COMMAND: one line of `pcb put` as it was accepted, in the order the
        # parts went down; the block's placement record. The first line
        # is `put REF [DEG]`, the root (DEG its turn on the block's own board, 0
        # unsaid), which stands where the board put it; every
        # later line is relative to parts already down. `pcb put BOARD --lines`
        # replays them, `pcb stamp` replays a library block's about the root
        if not args:
            raise ValueError(f"{where}: want `put REF` (the root) or `put COMMAND`, a line `pcb put` takes")
        template, refs = put_refs(" ".join(args))
        if not refs:
            raise ValueError(f"{where}: a put line names a part")
        return Rule("put", refs, name=template)
    if len(args) != 1:
        raise ValueError(f"{where}: want `clear N`")
    return Rule("clear", grids=_grids(args[0], where))


COMMENT = re.compile(r"(?:^|(?<=\s))#")


def split_comment(raw: str) -> tuple[str, str]:
    """(body, comment). A comment starts at a `#` that begins the line or
    follows whitespace; one inside a word is the word's (RE#; RESET#
    and CS# on the MCP23017). Every reader and writer of a circuit
    line splits here, and `--net` on the command line too."""
    m = COMMENT.search(raw)
    return (raw, "") if m is None else (raw[:m.start()].rstrip(), raw[m.start():])


@dataclass
class Statements:
    """What a circuit file says, by name.

    Named rather than a tuple because two callers already unpacked it as
    `*_, terminals`, which silently means a different field the moment
    one is added -- and a whole week of this repo's bugs have been things
    that changed meaning without saying so."""
    title: str
    parts: list
    nets: list
    power: set
    blocks: list
    plan: str
    terminals: list
    rules: list = field(default_factory=list)
    references: dict = field(default_factory=dict)  # net -> "up" | "down" (`reference VREF down`)
    pn: dict = field(default_factory=dict)          # ref -> True | False | "under", from pn=show|hide|under on its part line
    show_pn: bool = False                           # `show pn`: read, and the default since 12/11; nothing asks it
    classes: list = field(default_factory=list)     # [(name, {track_width, clearance, via_diameter, via_drill}, [net or glob])]
    pages: list = field(default_factory=list)       # [(name, [block, ...])]: a page of the drawing is a set of blocks
    jumpers: set = field(default_factory=set)       # refs said kind=jumper: connectors exempt from the ground pin
    power_order: list = field(default_factory=list) # the power line's nets as written: the first not ground is the supply
    devboard: bool = False                          # `devboard`: a breakout, its connectors held to the pinout rule
    dnp: set = field(default_factory=set)           # refs whose part line says dnp: placed, not fitted
    labels: dict = field(default_factory=dict)      # net -> the text its labels read (`label SVF_LP LP`)
    rating: dict = field(default_factory=dict)      # ref -> True | False, from rating=show|hide on its part line
    hide_rating: bool = False                       # `hide rating`: no passive prints its voltage under its value
    hide_pn: bool = False                           # `hide pn`: no part prints its part number but one whose line asks
    bypass_apart: bool = False                      # `bypass apart`: the declared caps drawn apart from their pins
    bypass_near: bool = False                       # `bypass near`: a lone cap on an end pin close to the pin's column
    ground_level: bool = False                      # `ground level`: a chip's bottom ground pins on the anchor's one ground baseline
    pin_text: dict = field(default_factory=dict)    # ref -> {"numbers"|"names": shown}, from `numbers REF off`, `names REF off`
    open_pins: list = field(default_factory=list)   # [(REF.PIN word, lineno)], from `open U1.6 ...`: left open on purpose
    joined: list = field(default_factory=list)      # [(net, lineno)], from `joined VO ...`: its outputs joined on purpose
    block_flags: list = field(default_factory=list) # [(block, net, dir, caption, lineno)], from `flag NET ... block=NAME`
    holes: set = field(default_factory=set)         # refs whose part line says holes: a footprint of bare holes, nothing fitted

    def __iter__(self):
        """The old seven-tuple, for `title, parts, ... = parse(path)`."""
        return iter((self.title, self.parts, self.nets, self.power,
                     self.blocks, self.plan, self.terminals))


def questions(plan: str) -> list[str]:
    """The plan's sentences that end in a question mark: what the sim is
    for. A design made of carded blocks asks one where blocks meet, a value
    changed, or a load a block never saw; most ask none."""
    return [q.strip() for q in re.split(r"(?<=[.!?])\s+", plan or "") if q.strip().endswith("?")]


def parse(path: Path) -> Statements:
    title = path.stem
    parts: list[tuple[str, str, str]] = []
    nets: list[tuple[str, list[str]]] = []
    power: set[str] = set()
    power_order: list[str] = []
    jumpers: set[str] = set()
    dnp: set[str] = set()
    holes: set[str] = set()
    blocks: list[tuple[str, list[str]]] = []
    plan: list[str] = []
    terminals: list[tuple[str, str, str]] = []      # (net, in|out|inout|"", caption)
    block_flags: list = []                          # (block, net, in|out|inout|"", caption, lineno): `flag NET ... block=NAME`
    rules: list[Rule] = []
    references: dict[str, str] = {}
    pn: dict[str, bool] = {}
    show_pn = False
    hide_pn = False
    rating: dict[str, bool] = {}
    hide_rating = False
    bypass_apart = False
    bypass_near = False
    ground_level = False
    pin_text: dict = {}
    open_pins: list = []
    joined: list = []
    devboard = False
    pages: list[tuple[str, list[str]]] = []
    classes: list = []
    labels: dict[str, str] = {}
    for lineno, raw in enumerate(path.read_text().splitlines(), 1):
        line = split_comment(raw)[0].strip()
        if not line:
            continue
        words = line.split()
        verb, args = words[0].lower(), words[1:]
        if verb == "title":
            title = " ".join(args)
        elif verb == "plan":
            plan.append(" ".join(args))
        elif verb == "part":
            if len(args) < 2:
                raise ValueError(f"{path}:{lineno}: part needs refdes and LCSC id")
            kind = ""
            side = "top"
            label = ""
            rest = []
            import shlex
            try:
                args = args[:2] + shlex.split(" ".join(args[2:]))
            except ValueError as e:
                raise ValueError(f"{path}:{lineno}: {e}")
            for w in args[2:]:
                if w.startswith("label="):
                    label = w[6:]
                elif w.startswith("kind="):
                    kind = w[5:].lower()
                    if kind == "jumper":                # a connector everywhere but the ground-pin check
                        jumpers.add(args[0])
                        kind = "connector"
                    if kind not in KINDS:
                        raise ValueError(f"{path}:{lineno}: kind must be one of {', '.join(KINDS)}, or jumper")
                elif w.startswith("pn="):
                    if w[3:].lower() not in ("show", "hide", "under"):
                        raise ValueError(f"{path}:{lineno}: pn must be show, hide or under")
                    pn[args[0]] = "under" if w[3:].lower() == "under" else w[3:].lower() == "show"
                elif w.startswith("rating="):
                    if w[7:].lower() not in ("show", "hide"):
                        raise ValueError(f"{path}:{lineno}: rating must be show or hide")
                    rating[args[0]] = w[7:].lower() == "show"
                elif w.startswith("side="):
                    side = w[5:].lower()
                    if side not in ("top", "bottom"):
                        raise ValueError(f"{path}:{lineno}: side must be top or bottom")
                elif w.lower() == "dnp":
                    dnp.add(args[0])
                elif w.lower() == "holes":
                    holes.add(args[0])
                else:
                    rest.append(w)
            if args[0] in dnp and args[0] in holes:
                raise ValueError(f"{path}:{lineno}: part {args[0]}: dnp and holes together; a part is one or the other")
            parts.append((args[0], args[1], " ".join(rest), kind, side, label))
        elif verb == "net":
            if len(args) < 2:
                raise ValueError(f"{path}:{lineno}: net needs a name and at least one pin")
            nets.append((args[0], args[1:]))
        elif verb == "power":
            power.update(args)
            power_order += [n for n in args if n not in power_order]
        elif verb == "reference":
            # a reference net: a power net with its own symbol, standing up
            # like a rail or down where a single supply's V/2 is the circuit's
            # ground. Down borrows ground's direction and none of its
            # same-node rules
            if len(args) != 2 or args[1].lower() not in ("up", "down"):
                raise ValueError(f"{path}:{lineno}: reference needs a net and up or down")
            references[args[0]] = args[1].lower()
            power.add(args[0])
        elif verb == "flag":
            import shlex
            try:
                fa = shlex.split(line)[1:]
            except ValueError as e:
                raise ValueError(f"{path}:{lineno}: {e}")
            if not fa:
                raise ValueError(f"{path}:{lineno}: flag needs a net name")
            # `block=NAME`: a pasted block's own terminal, read by that block's tile alone
            # (sch paste writes it): the library block's drawing was made and signed with
            # its flags, `flag SYS out` among them, and without them in the design the
            # copy's tile judged SYS's caps as bypass caps on a plain supply
            scope = [w[6:] for w in fa[1:] if w.startswith("block=")]
            fa = [fa[0]] + [w for w in fa[1:] if not w.startswith("block=")]
            direction = fa[1].lower() if len(fa) > 1 and fa[1].lower() in ("in", "out", "inout") else ""
            caption = " ".join(fa[2:] if direction else fa[1:])
            if scope:
                block_flags.append((scope[0], fa[0], direction, caption, lineno))
            else:
                terminals.append((fa[0], direction, caption))
        elif verb in ("numbers", "names"):
            # a part's pin numbers (names) hidden or shown whatever its library symbol
            # says, as `sch edit "numbers Q3 off"` does to one drawing; here every build
            # draws it so (uln2004-pnp-buffer: the edit lived only in layout.json)
            if len(args) != 2 or args[1].lower() not in ("off", "on"):
                raise ValueError(f"{path}:{lineno}: want `{verb} REF off` or `{verb} REF on`")
            pin_text.setdefault(args[0], {})[verb] = args[1].lower() == "on"
        elif verb == "open":
            # pins the circuit leaves open on purpose: each wears KiCad's no-connect X
            # (so ERC hears it was meant), a hidden one drawn so the X has a pin to stand on
            if not args or any("." not in a for a in args):
                raise ValueError(f"{path}:{lineno}: want `open REF.PIN ...`")
            open_pins += [(a, lineno) for a in args]
        elif verb == "joined":
            # nets whose outputs the maker joins on purpose: paralleled for current, taking
            # turns on a bus, or held at a rail. KiCad's ERC refuses two output pins on one
            # net; on these the build reads its pin_to_pin finding as meant
            if not args:
                raise ValueError(f"{path}:{lineno}: want `joined NET ...`")
            joined += [(a, lineno) for a in args]
        elif verb == "label":
            if len(args) != 2:
                raise ValueError(f"{path}:{lineno}: label needs a net and the text its labels read")
            labels[args[0]] = args[1]
        elif verb == "block":
            if len(args) < 2:
                raise ValueError(f"{path}:{lineno}: block needs a name and at least one refdes")
            blocks.append((args[0], args[1:]))
        elif verb == "page":
            # a page of the drawing: its name (the sub-sheet's file stem) and the
            # blocks drawn on it. A design with no page line is one page, as ever.
            if len(args) < 2:
                raise ValueError(f"{path}:{lineno}: page needs a name and at least one block")
            if not re.match(r"^[A-Za-z0-9_-]+$", args[0]):
                raise ValueError(f"{path}:{lineno}: page {args[0]!r}: a page is named like a file (letters, digits, - and _)")
            pages.append((args[0], args[1:]))
        elif verb == "bypass" and [a.lower() for a in args] == ["apart"]:
            # the design's caps drawn apart from their pins: each supply pin
            # carries its rail symbol alone and the caps stand in their own
            # row; a design line, not a cap's, so the board's readers of the
            # bypass lines never see it
            bypass_apart = True
        elif verb == "bypass" and [a.lower() for a in args] == ["near"]:
            # a cap alone on a top or bottom pin hangs from a short branch off the
            # pin's column, close to it, on the side clear of what the sides drew
            # (pinblocks._end_one_near); a design line, as `bypass apart` is
            bypass_near = True
        elif verb == "ground" and [a.lower() for a in args] == ["level"]:
            # a chip's bottom ground pins stand their symbols on the anchor's one ground
            # baseline when a chain to ground off a side pin lowers it; a design line, as
            # `bypass near` is
            ground_level = True
        elif verb in RULES:
            r = rule(verb, args, f"{path}:{lineno}")
            r.lineno = lineno
            rules.append(r)
        elif verb == "show":
            if [a.lower() for a in args] != ["pn"]:
                raise ValueError(f"{path}:{lineno}: want `show pn`")
            show_pn = True
        elif verb == "hide":
            if [a.lower() for a in args] == ["pn"]:
                hide_pn = True
            elif [a.lower() for a in args] == ["rating"]:
                hide_rating = True
            else:
                raise ValueError(f"{path}:{lineno}: want `hide rating` or `hide pn`")
        elif verb == "devboard":
            # a breakout: every connector owes GND and the supply on pins 1 and 2;
            # elsewhere a missing ground is a warning, since a motor
            # coil, an isolated MIDI input or a keybed carry none by design
            if args:
                raise ValueError(f"{path}:{lineno}: `devboard` takes nothing")
            devboard = True
        elif verb == "needs":
            # what a net needs from its MCU pin (lib/pinroles.py); sch pins and
            # netlist-check read it from the file, the drawing and the netlist ignore it
            if len(args) < 2:
                raise ValueError(f"{path}:{lineno}: needs wants a role and at least one net")
        elif verb == "class":
            classes.append(net_class(args, f"{path}:{lineno}"))
        else:
            raise ValueError(f"{path}:{lineno}: unknown statement '{verb}'")
    return Statements(title, parts, nets, power, blocks, " ".join(plan).strip(), terminals, rules, references,
                      pn, show_pn, classes, pages, jumpers, power_order, devboard, dnp, labels,
                      rating=rating, hide_rating=hide_rating, hide_pn=hide_pn, bypass_apart=bypass_apart,
                      bypass_near=bypass_near, ground_level=ground_level, pin_text=pin_text,
                      open_pins=open_pins, joined=joined, block_flags=block_flags, holes=holes)


MIL = 0.0254          # mm per mil, exactly (pcb/pcb/units.py holds the same)
_MIL_WORD = re.compile(r"^(-?[0-9]*\.?[0-9]+)(mil|mm)?$", re.I)


def mil_mm(word: str, what: str) -> float:
    """A copper size as the circuit file writes it, in mm: a bare number is
    mil, `NNmil`
    mil, `N.Nmm` mm. A bare number under 4 is refused as an old line's mm
    (0.2 or a MOTOR class's 1.5 read as mil would lay a track a fortieth
    as wide; every old class line was 3.0 mm or under); a finer size says
    its unit, 3.5mil. pcb/pcb/units.py's to_mm, the same rule."""
    m = _MIL_WORD.match(word.strip())
    if not m:
        raise ValueError(f"{what}: {word!r} is not a number in mil (8) or in mm (0.2mm)")
    v, unit = float(m.group(1)), (m.group(2) or "").lower()
    if unit == "mm":
        return v
    if not unit and 0 < abs(v) < 4:
        mil = v / MIL
        said = f"{round(mil):d}" if abs(mil - round(mil)) < 0.0005 else f"{mil:.3f}".rstrip("0")
        raise ValueError(f"{what}: copper sizes are in mil; a bare {word} is read as an old "
                         f"mm value: {v:g} mm is {said} mil, write {said}, or {v:g}mm; {v:g}mil if mil is meant")
    # onto the 0.1 um grid where within 20 nm of it: 5.906 mil (an old 0.15 mm written in mil)
    # reads 0.15, not 0.1500124, which KiCad's DRC in nm would hold 0.15 copper to (units.snap)
    mm = round(v * MIL, 6)
    return round(mm, 4) if abs(mm - round(mm, 4)) < 2e-5 else mm


def net_class(args: list[str], where: str) -> tuple[str, dict, list[str]]:
    """`class NAME WIDTH [clearance=MIL] [via=DIA/DRILL] NET ...` as
    (name, {track_width, clearance, via_diameter, via_drill}, nets):
    written in mil (an `mm` suffix reads as mm), returned in mm for KiCad,
    the nets as written (a glob is kept a glob)."""
    if len(args) < 2:
        raise ValueError(f"{where}: class wants a name and a track width in mil")
    name, nums, nets = args[0], {}, []
    nums["track_width"] = mil_mm(args[1], f"{where}: class {name}: track width")
    for w in args[2:]:
        key, eq, val = w.partition("=")
        if eq and key == "clearance":
            nums["clearance"] = mil_mm(val, f"{where}: class {name}: clearance")
        elif eq and key == "via":
            dia, _, drill = val.partition("/")
            nums["via_diameter"] = mil_mm(dia, f"{where}: class {name}: via diameter")
            if drill:
                nums["via_drill"] = mil_mm(drill, f"{where}: class {name}: via drill")
        elif eq:
            raise ValueError(f"{where}: class {name}: {key}= is not clearance= or via=")
        else:
            nets.append(w)
    return name, nums, nets


def netlist_sha(path: Path) -> str:
    """A hash of what the circuit file says about the netlist: parts,
    nets, power, blocks. A `flag`, `plan`, title or comment change leaves
    it alone, so a pulled drawing still replays after one (the LDO block:
    three flag lines sent the sheet back through the placer)."""
    import hashlib
    title, parts, nets, power, blocks, plan, terminals = parse(path)
    body = repr((sorted(parts), sorted((n, sorted(p)) for n, p in nets), sorted(power), sorted((b, sorted(r)) for b, r in blocks)))
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def load(path: Path, fetch) -> Circuit:
    """Build a Circuit. *fetch(lcsc) -> ComponentData* supplies symbols."""
    said = parse(path)
    title, part_lines, net_lines, power, blocks, plan, terminals = said
    parts: dict[str, Part] = {}
    warnings: list[str] = []
    from . import values
    from . import library
    U = library.units()
    sibling: dict[str, str] = {}        # U1 -> the part U1A named, so U1B must name it too
    for ref, lcsc, value, kind, side, label in part_lines:
        if ref in parts:
            raise ValueError(f"duplicate refdes {ref}")
        base, suffix = U.split_ref(ref)
        if suffix:
            if sibling.setdefault(base, lcsc) != lcsc:
                raise ValueError(f"{ref}: {base} is already {sibling[base]}; the units of one "
                                 f"part are one part, so {base}'s units cannot name {lcsc} too")
            try:
                comp = fetch(lcsc, suffix)
            except RuntimeError as e:
                raise ValueError(f"{ref}: {e}")
            order = library.unit_order(lcsc)
            unit_no = order.index(suffix) + 1 if suffix in order else 1
        else:
            try:
                comp = stack_units(fetch(lcsc))
            except RuntimeError as e:           # the unit branch above said it this way already:
                raise ValueError(f"{ref}: {e}")  # a part that is not filed is a line to fix, not a crash
            base, unit_no = ref, 0
        filed = comp.value or ""
        if value and not values.same(value, filed):
            # the whole MPN was on the line and the split left its tail in the
            # value: B5819W SL loads the other part B5819W and reads SL as one
            whole = library.folders().get(f"{lcsc} {value}".upper())
            if whole is not None:
                raise ValueError(f"{ref}: {lcsc} is {comp.mpn}, and {value!r} after it is the rest of another part's "
                                 f"number -- a part line splits on spaces, so write {whole.name} for \"{lcsc} {value}\"")
            raise ValueError(f"{ref}: {lcsc} is {comp.mpn}" + (f", a {filed}" if filed else ", which has no value")
                             + f"; the line says {value!r}. The value is the part's: repeat it or leave it out, "
                             f"a name goes in label=; a different value is a different part (parts find, parts get)")
        parts[ref] = Part(ref=ref, ident=lcsc, value=filed, comp=comp, declared=kind, side=side,
                          label=label, base_ref=base, unit=unit_no, ratings=library.ratings(lcsc))

    nets: list[Net] = []
    seen: dict[tuple[str, str], str] = {}
    written: set[tuple[str, str]] = set()        # the pins the file itself names, apart from those a stack brought
    by_stack: dict[tuple[str, str], str] = {}    # a pin a stack brought -> the pin that was written
    stacked = {r: {n: g for g in p.comp.symbol.stacks() for n in g} for r, p in parts.items()}
    for name, pin_words in net_lines:
        pins = []
        for w in pin_words:
            if "." not in w:
                raise ValueError(f"net {name}: '{w}' is not REF.PIN")
            ref, pin = w.split(".", 1)
            if ref not in parts:
                raise ValueError(f"net {name}: unknown part {ref}")
            num = _resolve_pin(parts[ref], pin)
            if num is None:
                names = [(p.number, p.name) for p in parts[ref].comp.symbol.pins]
                raise ValueError(f"net {name}: {ref} has no pin '{pin}'; has {names}")
            if (ref, num) in written:
                raise ValueError(f"{ref}.{num} is on both {seen[(ref, num)]} and {name}: a pin carries one net. "
                                 f"If the two are the same node, write them as one net under one name "
                                 f"(`net {seen[(ref, num)]} ...` with every pin of both); if not, take {ref}.{num} "
                                 f"off the net it does not belong on" if seen[(ref, num)] != name
                                 else f"net {name}: {ref}.{num} is listed twice; name each pin once on the line")
            # pins of one name at one place are one drawn pin and one node
            # (sch/pinstack.py): naming any one of them puts the whole stack
            # on the net, so the board still gets every pad and the guard
            # sees the one node the symbol draws
            group = stacked[ref].get(num, [num])
            for n2 in group:
                was = seen.get((ref, n2))
                if was == name:
                    continue                      # already here: a second member of the stack written on the same net
                if was is not None:
                    raise ValueError(_stack_clash(ref, num, n2, group, name, was, by_stack))
                seen[(ref, n2)] = name
                if n2 != num:
                    by_stack[(ref, n2)] = num
                pins.append((ref, n2))
            written.add((ref, num))
        # several `net X ...` lines are one net (a long power net is
        # written a few pins at a time); the same pin twice is caught above
        existing = next((n for n in nets if n.name == name), None)
        if existing is not None:
            existing.pins.extend(pins)
        else:
            nets.append(Net(name=name, pins=pins, power=name in power, reference=said.references.get(name, "")))
    # `open U1.6`: a pin left open on purpose is on no net, and a hidden one is
    # drawn; and a hidden pin the file puts on a net is drawn and wired like
    # any pin (BUF802's 9 on -6V, a no-connect pin, its type passive; a pot's frame)
    open_pins: set[tuple[str, str]] = set()
    for w, lineno in said.open_pins:
        ref, pin = w.split(".", 1)
        if ref not in parts:
            raise ValueError(f"{path}:{lineno}: open {w}: no part {ref}")
        num = _resolve_pin(parts[ref], pin)
        if num is None:
            raise ValueError(f"{path}:{lineno}: open {w}: {ref} has no pin {pin}")
        if (ref, num) in seen:
            raise ValueError(f"{path}:{lineno}: open {w}: {ref}.{num} is on net {seen[(ref, num)]}; "
                             f"an open pin is on no net")
        if len(stacked[ref].get(num, [num])) > 1:
            raise ValueError(f"{path}:{lineno}: open {w}: {ref}.{num} is one drawn pin over several pads, "
                             f"and KiCad reads an X on a node of more than one pin as a connection")
        open_pins.add((ref, num))
    shown_pins = _show_hidden_pins(parts, open_pins, seen, stacked)
    # every part's kind is settled here, once; the placer and the checker read it
    unknown = []
    # kind= on one unit speaks for the part: Q1A kind=ic settles Q1B too,
    # since they are one device and a refdes prefix like Q says nothing.
    declared_by_base: dict[str, str] = {}
    for ref, part in parts.items():
        if part.declared:
            declared_by_base.setdefault(U.split_ref(ref)[0], part.declared)
    for ref, part in parts.items():
        base, suffix = U.split_ref(ref)
        if suffix and not part.declared:
            part.declared = declared_by_base.get(base, "")
        two = len({n.name for n in nets if any(r == ref for r, _ in n.pins)}) == 2
        part.kind = part.declared or classify_ref(ref, len(part.comp.symbol.pins), two) or ""
        if not part.kind:
            unknown.append(ref)
    if unknown:
        raise ValueError(f"cannot tell what {', '.join(unknown)} " + ("is" if len(unknown) == 1 else "are")
                         + f" from the refdes; add kind=ic|passive|connector to the part line")
    # the part number on the sheet: pn= on the line wins, on either unit of a
    # split part; else every part but a resistor or capacitor prints it, under
    # its value or label when it has one, unless the file says `hide pn`
    for ref, part in parts.items():
        base = U.split_ref(ref)[0]
        said_pn = said.pn.get(ref, next((v for r, v in said.pn.items() if U.split_ref(r)[0] == base), None))
        holes = ref in said.holes or base in said.holes     # bare holes: no part fitted, so no part number
        part.show_pn = bool(said_pn) if said_pn is not None else (not holes and not said.hide_pn and pn_by_default(base, part.comp.mpn or ""))
        part.pn_under = said_pn == "under" or said_pn is None
        said_rating = said.rating.get(ref, next((v for r, v in said.rating.items() if U.split_ref(r)[0] == base), None))
        part.show_rating = said_rating if said_rating is not None else not said.hide_rating
    # A connector's pins are passive, whatever the symbol says. The filed
    # symbol types all four pins of a B4B-PH-K-S as input, the USBLC6's too, and
    # KiCad's ERC failed the net holding only those two (uart-port-ph4).
    for part in parts.values():
        sym = part.comp.symbol
        if part.kind == "connector" and any(p.electrical_type != "passive" for p in sym.pins):
            part.comp = part.comp.model_copy(update={"symbol": sym.model_copy(update={
                "pins": [p.model_copy(update={"electrical_type": "passive"}) for p in sym.pins]})})
    # A unit with one pin in on one side and one out on the other, and no other
    # pin, of a part whose amplifier unit is placed here too, is a section of
    # that amplifier's signal path (LM13700's Darlington buffer behind its OTA):
    # an amplifier of one input. A logic gate's unit has no amplifier beside it,
    # nor a whole two-pin part a unit (`SCH_BUFFER_UNIT=0` off).
    from .templates import amp_shape
    if os.environ.get("SCH_BUFFER_UNIT", "1") != "0":
        amps = {p.base_ref for p in parts.values() if p.unit and amp_shape(p) is not None}
        for part in parts.values():
            sides = sorted(q.orientation for q in part.comp.symbol.pins)
            if part.unit and part.kind == "ic" and part.base_ref in amps and sides == ["left", "right"]:
                part.buffer = True
    # An amplifier drawn as a triangle carries + and - inside it and no
    # supply pin's name: the rail symbols name the supply. A symbol that
    # printed V+ and V- inside the triangle stood them on its + and -
    # (the public library's MCP6001-OT on mcp41010-inverting-amp).
    from .templates import amp_shape
    for part in parts.values():
        sym = part.comp.symbol
        if part.kind != "ic":
            continue
        # ... and a unit drawn as a sideways triangle beside a boxed unit of the same part (a fully
        # differential amp's OUT+ and OUT- at the tip and its supply box, THS4551) is a triangle too:
        # its unit is no amp_shape and the part has a rectangle, so its PD#, VOCM, FB+ and FB-
        # printed over one another inside the slopes (clean-sheets ths4551-gain1-matched)
        tri = triangle_units(sym) if os.environ.get("SCH_TRIANGLE_UNITS", "1") != "0" else set()
        if sym.rectangles and not tri:
            continue
        on = (lambda p: True) if not sym.rectangles else (lambda p: p.owner_part_id in tri)
        # a triangle: an amplifier's shape, or a drawn body whose two side inputs are named + and -
        # (an OTA, whose bias pin leaves beside the output: LM13700's units C and A)
        signed = {p.name.strip() for p in sym.pins if p.orientation in ("left", "right")}
        triangle = bool(tri) or amp_shape(part) is not None or (bool(sym.polylines) and {"+", "-"} <= signed)
        if not triangle:
            continue
        quiet = set()
        if amp_shape(part) is not None and not sym.rectangles:
            quiet = {p.number for p in sym.pins if p.orientation in ("up", "down") and p.show_name
                     and (p.kicad_type == "power_in" or any(n.power and (part.ref, p.number) in n.pins for n in nets))}
        # ... and no other name on its sides: an input-side or tip pin's name that is
        # not a + or a - (LM13700's DIODE_BIAS) printed inside the triangle, on the
        # output pin's number at the tip (clean-sheets lm13700-typical-vca)
        if os.environ.get("SCH_TRIANGLE_NAMES", "1") != "0":
            quiet |= {p.number for p in sym.pins if p.orientation in ("left", "right") and p.show_name and on(p)
                      and p.name.strip() not in ("", "~", p.number) and "+" not in p.name and "-" not in p.name}
        # ... nor any top or bottom pin's name, on any triangle: a comparator with Q and Q#
        # both on the right (AD8561, LT1016, LT1711) is no amp_shape, so its V+, V- and GND
        # printed on one another inside the slopes, and a pin that is no supply (LATCH, an
        # LM311's BAL and STRB, TLV3501's SHDN) over them and over the output's tip; the
        # pin's net, flag or rail symbol names it, and its number stays
        if os.environ.get("SCH_TRIANGLE_END_NAMES", "1") != "0":
            quiet |= {p.number for p in sym.pins if p.orientation in ("up", "down") and p.show_name and on(p)
                      and p.name.strip() not in ("", "~", p.number)}
        # ... and a top or bottom pin's number stands beside its stub, off the slope: a pin that
        # meets a slope one grid from its tip carries its number across the slope's line (AD620's
        # 7 and 4, INA821, OPA376, THS4521's 3 and 6), which a datasheet never draws; the stub
        # grows out by whole grids until the number clears the slope (end_stub_length)
        grow = {}
        if os.environ.get("SCH_TRIANGLE_END_STUB", "1") != "0":
            for p in sym.pins:
                if p.orientation in ("up", "down") and on(p) and not p.is_hidden and p.show_number:
                    L = end_stub_length(sym, p)
                    if L > p.length:
                        # every pin on the same tip with it (a hidden GND pad stacked on GND)
                        for q in sym.pins:
                            if (q.x, q.y, q.orientation, q.owner_part_id) == (p.x, p.y, p.orientation, p.owner_part_id):
                                grow[q.number] = q.length + (L - p.length)
        if quiet or grow:
            def fix(p):
                up = {}
                if p.number in quiet:
                    up["show_name"] = False
                if p.number in grow:
                    d = -1.0 if p.orientation == "up" else 1.0
                    up["y"] = p.y + d * (grow[p.number] - p.length)
                    up["length"] = grow[p.number]
                return p.model_copy(update=up) if up else p
            part.comp = part.comp.model_copy(update={"symbol": sym.model_copy(update={
                "pins": [fix(p) for p in sym.pins]})})
    wrong: list[str] = []       # nothing reaches here with a value that is not the part's (refused above)

    for pname in power:
        if not any(n.name == pname for n in nets):
            warnings.append(f"power net {pname} is declared but no net has that name")
    for ref, part in parts.items():
        unconnected = [p.number for p in part.comp.symbol.pins if (ref, p.number) not in seen]
        unsaid = [n for n in unconnected if (ref, n) not in open_pins]
        if unsaid:
            warnings.append(f"{ref} pins not on any net: {', '.join(unsaid)}")
        # ... and a stack among them is said on its own. KiCad's no-connect X
        # marks a node, not a pin, so an X on a node that carries more than one
        # pin is "a pin with a no connection flag is connected": a stack left on
        # no net carries no mark, and KiCad then says `pin_not_connected` about
        # it. The build says why here, and sorts that one ERC line as expected
        # (cli._stack_on_no_net); nothing else makes a stack's pins a finding.
        bare = set(unconnected)
        for g in part.comp.symbol.stacks():
            if set(g) <= bare:
                warnings.append(f"{ref}.{'/'.join(g)} is one drawn pin over {len(g)} pads and is on no net: "
                                f"it carries no no-connect mark, because KiCad reads an X on a node of "
                                f"more than one pin as a connection. Put the pin on a net to be rid of it")
    named: dict[str, list[str]] = {}
    in_block: dict[str, str] = {}
    for bname, refs in blocks:
        for r in refs:
            if r not in parts:
                raise ValueError(f"block {bname}: unknown part {r}")
            if r in in_block:
                raise ValueError(f"{r} is in both block {in_block[r]} and block {bname}")
            in_block[r] = bname
        named.setdefault(bname, []).extend(refs)
    if named:
        loose = [r for r in parts if r not in in_block]
        if loose:
            warnings.append(f"not in any block, each drawn alone: {', '.join(loose)}")
    circ = Circuit(title=title, parts=parts, nets=nets, warnings=warnings, blocks=named, plan=plan, wrong_parts=wrong)
    # pages: each names blocks that exist, and no block sits on two pages
    on_page: dict[str, str] = {}
    for pname, bnames in said.pages:
        for b in bnames:
            if b not in named:
                raise ValueError(f"page {pname}: no block named {b}")
            if b in on_page:
                raise ValueError(f"block {b} is on both page {on_page[b]} and page {pname}")
            on_page[b] = pname
    circ.pages = {pname: list(bnames) for pname, bnames in said.pages}
    circ.jumpers = set(said.jumpers)
    circ.dnp = set(said.dnp)
    circ.holes = set(said.holes)
    circ.power_order = list(said.power_order)
    circ.devboard = bool(said.devboard)
    # the block's terminals: a flag at the boundary whether or not the net
    # leaves, its shape in KiCad, its caption on the card
    known = {n.name for n in nets}
    for tn, direction, caption in terminals:
        if tn not in known:
            raise ValueError(f"flag {tn}: no such net")
    circ.terminals = {tn: (direction, caption) for tn, direction, caption in terminals}
    for n in nets:
        n.terminal = n.name in circ.terminals        # its flag is a port, not a label (place.port_kind)
    # a pasted block's own terminals (`flag NET ... block=NAME`): its tile's, not the design's
    circ.block_flags = {}
    for bname, tn, direction, caption, lineno in said.block_flags:
        if bname not in named:
            raise ValueError(f"line {lineno}: flag {tn} block={bname}: no block {bname}")
        if tn not in known:
            raise ValueError(f"line {lineno}: flag {tn} block={bname}: no such net")
        circ.block_flags.setdefault(bname, {})[tn] = (direction, caption)
    # a label's text is its net in KiCad: one text, one net, and never
    # another net's name, or the sheet joins two nets the file keeps apart
    by_text: dict[str, str] = {}
    for net, text in said.labels.items():
        if net not in known:
            raise ValueError(f"label {net}: no such net")
        if net in power:
            raise ValueError(f"label {net}: a power net is drawn as its symbol, which reads its name")
        if text != net and text in known:
            raise ValueError(f"label {net} {text}: {text} is another net's name, and on the sheet the two would join")
        if text in by_text:
            raise ValueError(f"label {net} {text}: {by_text[text]} reads {text} too, and on the sheet the two would join")
        by_text[text] = net
    circ.labels = {n: t for n, t in said.labels.items() if t != n}
    # a flagged terminal a `bypass` line decouples (an LDO's IN, off the `power` line) is
    # drawn as a supply is, its parts standing up to it, but every symbol a rail would
    # take is the terminal's own flag (the author, 12/10: "IN is not a rail, it can't have a
    # rail symbol buddy"; the filed drawing "with correct flag inputs instead of the rail
    # symbol"). The placer and the checker read it as a rail; the writers draw the flag
    # (flag_rail). The file's `power` line is untouched, and that is what the board reads
    circ.flag_rails = _flag_rails(said.rules, circ)
    for n in nets:
        if n.name in circ.flag_rails:
            n.power = True
            n.flag_rail = True
    circ.rules = check_rules(said.rules, circ, path)
    circ.bypass_apart = said.bypass_apart
    circ.bypass_near = said.bypass_near
    circ.ground_level = said.ground_level
    for ref in said.pin_text:
        if ref not in circ.parts and not any(getattr(p, "base_ref", None) == ref for p in circ.parts.values()):
            raise ValueError(f"{path}: numbers/names {ref}: no part {ref}")
    circ.pin_text = {r: dict(v) for r, v in said.pin_text.items()}
    circ.open_pins = open_pins
    circ.joined = set()
    for name, lineno in said.joined:
        n = next((n for n in circ.nets if n.name == name), None)
        if n is None:
            raise ValueError(f"{path}:{lineno}: joined {name}: no net {name}")
        driving = [f"{r}.{num}" for r, num in n.pins
                   for q in [next((q for q in circ.parts[r].comp.symbol.pins if q.number == num), None)]
                   if q is not None and getattr(q, "kicad_type", "") in ("output", "tri_state", "power_out")]
        if len(driving) < 2:
            warnings.append(f"joined {name}: {len(driving)} output pin(s) on it ({', '.join(driving) or 'none'}); "
                            f"the line says something only of a net two outputs share")
        circ.joined.add(name)
    for ref in shown_pins:
        # its own lib_symbols entry: the filed symbol hides the pin (kicad_out._shape_key)
        object.__setattr__(circ.parts[ref].comp, "own_shape", True)
    # a rail the drawing holds whole -- one anchor pin, its caps and the series
    # part that feeds it from another rail -- is a wire on the sheet, not a rail
    # with a symbol at every pin (templates.local_rails). Cleared once,
    # here, so the placer, the checker, the router and the writer read one
    # answer; the file's own `power` line is untouched, and that is what the
    # board reads (pcb.power.circuit_file). After check_rules, which holds the
    # file's own lines to what the file says: a `bypass` line on such a net
    # names a cap from a rail to ground, and it still is one
    from .templates import local_rails
    circ.wire_rails = local_rails(circ)
    for n in nets:
        if n.name in circ.wire_rails:
            n.power = False
    return circ


def _flag_rails(rules: list, circ: Circuit) -> set:
    """The flagged terminals off the `power` line that a `bypass` line names a pin
    on, the cap's other end on ground: `bypass C3 U2.1` with `flag IN in` and IN on
    no power line. Each is drawn as a rail, its symbols the terminal's flags.
    SCH_FLAG_RAIL=0 finds none, and the bypass line is refused as before."""
    if os.environ.get("SCH_FLAG_RAIL", "1") == "0":
        return set()
    from .place import _kind
    terminals = set(getattr(circ, "terminals", None) or ())
    for flags in (getattr(circ, "block_flags", None) or {}).values():
        terminals |= set(flags)
    out = set()
    for r in rules:
        if r.verb != "bypass" or r.name == "bulk" or len(r.refs) < 2 or r.refs[0][0] not in circ.parts:
            continue
        cap = circ.parts[r.refs[0][0]]
        if cap.kind != "passive" or len(cap.comp.symbol.pins) != 2:
            continue
        cnets = [circ.net_of(cap.ref, q.number) for q in cap.comp.symbol.pins]
        for ref, pin in r.refs[1:]:
            part = circ.parts.get(ref)
            num = _resolve_pin(part, pin) if part is not None else None
            n = circ.net_of(ref, num) if num is not None else None
            if n is None or n.power or n.name not in terminals or not any(c is n for c in cnets):
                continue
            other = next((c for c in cnets if c is not n), None)
            if other is not None and other.power and _kind(other) == "gnd":
                out.add(n.name)
    return out


def check_rules(rules: list, circ: Circuit, path: Path) -> list:
    """The vocabulary lines against the parts and nets they name. Shape is
    settled at parse; this is the half that needs the netlist, and it is
    the same rule as `flag NET`: a line naming something that is not there
    is a mistake in the file, not a finding about a drawing."""
    known = {n.name for n in circ.nets}
    # a split part's bare refdes is the whole part: `tuck U1` over U1A..U1D
    # is the board's one footprint, and `near U1.4 C9.1` is pin 4 on the
    # unit that carries it (svf: refused here, "no part U1")
    units: dict[str, list[str]] = {}
    for ref, p in circ.parts.items():
        if p.unit and p.base_ref != ref:
            units.setdefault(p.base_ref, []).append(ref)
    for r in rules:
        where = f"{path}:{r.lineno}: {r.verb}"
        if r.verb == "put":
            # the board's refs and pads: a split part is its one footprint (U1, not U1A), and a pad
            # number is the footprint's, which pcb put checks; only a part the file lacks is a mistake
            gone = [ref for ref, _pin in r.refs if ref not in circ.parts and ref not in units]
            if gone:
                raise ValueError(f"{where}: no part {gone[0]}")
            continue
        if r.net and r.net not in known:
            raise ValueError(f"{where} {r.net}: no such net")
        named = []
        for ref, pin in r.refs:
            if ref in units and ref not in circ.parts:
                if pin:
                    ref = next((u for u in units[ref] if _resolve_pin(circ.parts[u], pin) is not None), None) or ref
                    if ref not in circ.parts:
                        raise ValueError(f"{where}: {ref} has no pin {pin}")
                # a group or a column of the whole part holds every unit
                named += [(u, "") for u in units[ref]] if not pin and r.verb in ("group", "column") else [(ref, pin)]
                continue
            if ref not in circ.parts:
                raise ValueError(f"{where}: no part {ref}")
            if pin and _resolve_pin(circ.parts[ref], pin) is None:
                raise ValueError(f"{where}: {ref} has no pin {pin}")
            # `face D1.A left`: every reader of a face line (the placer's
            # turn, the vocab check, the templates) looks the pin up by its
            # number, so a pin name is the number here, once
            if pin and r.verb == "face":
                pin = _resolve_pin(circ.parts[ref], pin)
            named.append((ref, pin))
        r.refs = named
        if any(ref not in circ.parts for ref, _pin in r.refs) and r.verb != "tuck":
            whole = next(ref for ref, _pin in r.refs if ref not in circ.parts)
            raise ValueError(f"{where}: {whole} is drawn as {', '.join(units[whole])}; name the unit, or a pin ({whole}.PIN)")
        if r.verb == "draw":
            from .templates import DRAW_ON_CONNECTOR
            want = "connector" if r.name in DRAW_ON_CONNECTOR else "passive"
            for ref, _pin in r.refs[:r.parts]:
                if circ.parts[ref].kind != want:
                    raise ValueError(f"{where}: {r.name} draws a {want}; {ref} is a {circ.parts[ref].kind}")
            # in a block of passives alone (a datasheet's network between
            # flags, no chip) a passive's pin is where a part is drawn from:
            # refused there, the network had no line at all (uc3845-current-sense)
            block_of = {x: b for b, xs in (getattr(circ, "blocks", {}) or {}).items() for x in xs}
            mine = block_of.get(r.refs[0][0])
            chipless = not any(p.kind in ("ic", "connector") for x, p in circ.parts.items()
                               if block_of.get(x) == mine)
            for ref, pin in r.refs[r.parts:]:
                k = circ.parts[ref].kind
                if pin and k not in ("ic", "connector") and not (k == "passive" and chipless):
                    raise ValueError(f"{where}: a part is drawn from an IC's or a connector's pin, or in a block "
                                     f"with no chip from a passive's; {ref} is a {k}")
                if not pin and k != "passive":
                    raise ValueError(f"{where}: via names the series passives to the pin; {ref} is a {k}")
        if r.verb == "draw" and r.name == "bypass":
            # the bypass template stands a cap under a rail symbol over a ground
            # symbol: on a cap off a signal net (ws2811's VDD1, fed through R1)
            # it crashed the placer asking a signal net for a rail symbol
            from .templates import kind as net_kind
            for cap, _pin in r.refs[:r.parts]:
                nets = [circ.net_of(cap, q.number) for q in circ.parts[cap].comp.symbol.pins]
                if sorted(net_kind(n) for n in nets) != ["gnd", "vcc"]:
                    said = {"vcc": "a rail", "gnd": "ground", "sig": "not on the power line"}
                    on = ", ".join(f"{n.name} ({said[net_kind(n)]})" if n is not None else "no net" for n in nets)
                    raise ValueError(f"{where}: {cap} is not a cap from a rail to ground: it runs {on}. The bypass "
                                     f"template draws a rail symbol over the cap and a ground symbol under it; a rail "
                                     f"is a net named on the `power` line")
        if r.verb == "bypass":
            from .templates import kind as net_kind
            cap = r.refs[0][0]
            nets = [circ.net_of(cap, q.number) for q in circ.parts[cap].comp.symbol.pins]
            kinds = sorted(net_kind(n) for n in nets)
            # a cap from the pin's rail down to another rail (the INA326's 0.1 uF from V+ to
            # V-, a buck-boost's from VIN to VNEG, a floating monitor's from V+ to its V-):
            # the decoupling drawing with that rail's symbol at the foot, turned down
            # (templates.foot_rail). The pins it names say which end is the pin's
            pinned = [circ.net_of(ref, _resolve_pin(circ.parts[ref], pin)) for ref, pin in r.refs[1:]
                      if ref in circ.parts and _resolve_pin(circ.parts[ref], pin) is not None]
            rail_foot = (r.name != "bulk" and kinds == ["vcc", "vcc"] and len(nets) == 2 and nets[0] is not nets[1]
                         and circ.parts[cap].kind == "passive" and pinned and pinned[0] in nets
                         and os.environ.get("SCH_BYPASS_RAIL_FOOT", "1") != "0")
            # a chip's own supply pin on no rail (a VREG pin) decoupled up to a rail (the
            # LTC6102's VREG to V+): the pin's hang to that rail, in the first column off the
            # pin (templates.pin_to_rail)
            pin_rail = (r.name != "bulk" and kinds == ["sig", "vcc"] and circ.parts[cap].kind == "passive"
                        and pinned and pinned[0] in nets and net_kind(pinned[0]) == "sig"
                        and os.environ.get("SCH_BYPASS_PIN_RAIL", "1") != "0")
            if circ.parts[cap].kind != "passive" or (kinds != ["gnd", "vcc"] and not rail_foot and not pin_rail):
                # say what a rail is: a block's IN/OUT terminals are flags, not rails (block#5)
                said = {"vcc": "a rail", "gnd": "ground", "sig": "not on the power line"}
                on = ", ".join(f"{n.name} ({said[net_kind(n)]})" if n is not None else "no net" for n in nets)
                sigs = [n.name for n in nets if n is not None and net_kind(n) == "sig"]
                own = (f" A supply a chip makes for itself (a VREG or VDDIO pin with only its cap) is a rail once "
                       f"named there: `power ... {sigs[0]} GND`, and this line then stands {cap} off the pin's "
                       f"column." if len(sigs) == 1 and "gnd" in kinds and circ.parts[cap].kind == "passive" else "")
                raise ValueError(f"{where}: {cap} is not a cap from a rail to ground: it runs {on}. A rail is a net "
                                 f"named on the `power` line (power +5V GND); a flagged terminal (a block's IN, OUT) "
                                 f"is not one, though a cap from a terminal's pin straight to ground may name it, "
                                 f"and the terminal is drawn as a rail with its flags for symbols "
                                 f"(ldo-lp5907-3v3-reset's `bypass C3 U2.1`).{own}")
            rail = pinned[0] if (rail_foot or pin_rail) else next(n for n in nets if net_kind(n) == "vcc")
            from .templates import out_rails as _out_rails
            # a rail the block makes that a chip's own supply pin sits on (a monitor
            # powered from the load end of its shunt): the line names that pin, and the
            # cap is the pin's, at the pin (pinblocks.end_bypass, bypass_columns)
            def _supply_pin(ref, pin):
                q = next((q for q in circ.parts[ref].comp.symbol.pins
                          if q.number == _resolve_pin(circ.parts[ref], pin)), None) if ref in circ.parts else None
                return q is not None and getattr(q, "kicad_type", "") == "power_in"
            at_pin = (len(r.refs) > 1 and all(_supply_pin(ref, pin) for ref, pin in r.refs[1:])
                      and os.environ.get("SCH_BYPASS_MADE_RAIL", "1") != "0")
            if r.name != "bulk" and rail.name in _out_rails(circ) and not at_pin:
                # a rail the block makes is not bussed and its caps are not decoupling,
                # so
                # bypass_columns and end_bypass skip such a cap and the line did nothing
                raise ValueError(f"{where}: {rail.name} is a rail this block makes (`flag {rail.name} out`), so "
                                 f"{cap} is one of its output caps, not a decoupling cap (\"the output "
                                 f"cap is not a decoupling cap\"). Leave this bypass line out: an out rail's caps "
                                 f"stand under its own row by themselves. `bypass {cap} bulk` if it is the rail's bulk")
            anchors = {ref for ref, _pin in r.refs[1:]}
            if len(anchors) > 1:
                raise ValueError(f"{where}: the pins are on one part; this names {', '.join(sorted(anchors))}")
            # each block is placed alone, so a cap in one block and its chip in
            # another cannot stand off that chip's pin (it crashed the placer:
            # KeyError in templates.rail_name, lt8391's `bypass C3 U1.VIN`)
            block_of = {ref: b for b, refs in (getattr(circ, "blocks", {}) or {}).items() for ref in refs}
            for ref in anchors:
                if block_of and block_of.get(cap, cap) != block_of.get(ref, ref):
                    def _in(x):
                        return f"block {block_of[x]}" if x in block_of else "a block of its own"
                    raise ValueError(f"{where}: {cap} is in {_in(cap)} and {ref} in {_in(ref)}; a bypass line ties a "
                                     f"cap to a pin of its own block. Put {cap} in {ref}'s block, or leave the line "
                                     f"out (across blocks the rail is a symbol on each side)")
            for ref, pin in r.refs[1:]:
                if circ.parts[ref].kind not in ("ic", "connector"):
                    raise ValueError(f"{where}: {ref} is a {circ.parts[ref].kind}; a cap decouples a chip's pins")
                n = circ.net_of(ref, _resolve_pin(circ.parts[ref], pin))
                if n is not rail:
                    raise ValueError(f"{where}: {ref}.{pin} is not on {cap}'s rail {rail.name}"
                                     f"{'' if n is None else f', it is on {n.name}'}")
        if r.verb == "tap":
            (a, ap), (b, bp) = r.refs
            na = circ.net_of(a, _resolve_pin(circ.parts[a], ap))
            nb = circ.net_of(b, _resolve_pin(circ.parts[b], bp))
            if na is None or na is not nb:
                raise ValueError(f"{where}: {a}.{ap} and {b}.{bp} are not on one net "
                                 f"({na.name if na else 'no net'}, {nb.name if nb else 'no net'})")
        # a pin the line names must be on the net the line names
        if r.verb in ("drops", "rail"):
            for ref, pin in r.refs:
                n = circ.net_of(ref, _resolve_pin(circ.parts[ref], pin))
                if n is None or n.name != r.net:
                    raise ValueError(f"{where}: {ref}.{pin} is not on {r.net}"
                                     f"{'' if n is None else f', it is on {n.name}'}")
    return rules


def triangle_units(sym) -> set:
    """The units of a symbol drawn as a sideways triangle: a closed
    polyline of three corners, two of them on one x and three grids or
    more apart, in a unit with no rectangle. Part units, Y down."""
    boxed = {r.owner_part_id for r in sym.rectangles}
    out = set()
    for pl in sym.polylines:
        pts = list(dict.fromkeys((round(x, 3), round(y, 3)) for x, y in pl.points))
        if len(pts) != 3 or pl.owner_part_id in boxed:
            continue
        xs = {x for x, _ in pts}
        ys = [y for _, y in pts]
        if len(xs) == 2 and max(ys) - min(ys) >= 30.0:
            out.add(pl.owner_part_id)
    return out


def end_stub_length(sym, pin) -> float:
    """The length (part units, whole grids) a triangle's top or bottom pin
    needs for its number, drawn beside the pin at its middle, to clear the
    slope the pin meets: the pin's own length when it already does, or
    when the pin meets no slope. KiCad puts a standing pin's number a
    text offset beside the pin, as tall as its text is high, centred on
    the pin's length."""
    MM = 0.254                                  # mm in a part unit
    from .model import _ORIENT
    dx, dy = _ORIENT[pin.orientation]
    bx, by = pin.x - pin.length * dx, pin.y - pin.length * dy
    slope = None
    for pl in sym.polylines:
        if pl.owner_part_id != pin.owner_part_id:
            continue
        for (x1, y1), (x2, y2) in zip(pl.points, pl.points[1:]):
            if abs(x2 - x1) < 1e-6 or abs(y2 - y1) < 1e-6:
                continue
            if min(x1, x2) - 1e-6 <= bx <= max(x1, x2) + 1e-6:
                y = y1 + (y2 - y1) * (bx - x1) / (x2 - x1)
                if abs(y - by) < 0.5:
                    slope = abs((y2 - y1) / (x2 - x1))
    if slope is None:
        return pin.length
    h = getattr(pin, "number_size", None) or 1.27
    half = len(pin.number) * h * 0.75 / 2       # half the number's run along the pin
    need = 2 * (half + slope * (0.25 + h) + 0.25)   # mm
    more = math.ceil((need / MM - pin.length) / 10.0 - 1e-9)     # the tip moves out by whole grids
    return pin.length + max(0, more) * 10.0


def stack_units(comp):
    """A symbol drawn as several units on top of each other (a dual op
    amp, a quad gate) becomes one symbol with the units stacked
    vertically, two grids apart, so every pin has its own place.

    The step is a whole number of grids. Measured body to body it was
    whatever the drawing's extremes happened to be -- a triangle's apex at
    a quarter grid -- and every pin of every unit below the first came out
    a quarter grid off KiCad's 50 mil, which its ERC reports as
    endpoint_off_grid (five analog switches of the public library).
    A whole-grid step keeps each unit's own pins where the library drew
    them, and the gap only grows."""
    sym = comp.symbol
    units = sorted({p.owner_part_id for p in sym.pins})
    if len(units) <= 1:
        return comp
    def ys(uid):
        vals = [p.y for p in sym.pins if p.owner_part_id == uid]
        for r in sym.rectangles:
            if r.owner_part_id == uid:
                vals += [r.y, r.y + r.height]
        for ln in sym.lines:
            if ln.owner_part_id == uid:
                vals += [ln.y1, ln.y2]
        for pl in sym.polylines:
            if pl.owner_part_id == uid:
                vals += [y for _, y in pl.points]
        for a in sym.arcs:
            if a.owner_part_id == uid:
                vals += [a.start_y, a.end_y]
        return (min(vals), max(vals)) if vals else (0.0, 0.0)
    offset = {units[0]: 0.0}
    bottom = ys(units[0])[1]
    GRID_U = 10.0                               # part units in one grid (2.54 mm)
    for uid in units[1:]:
        top, bot = ys(uid)
        # part units, Y down: 60 = six grids, room for a port and its wire
        offset[uid] = math.ceil((bottom + 60.0 - top) / GRID_U - 1e-9) * GRID_U
        bottom = bot + offset[uid]
    def shift(obj, keys):
        o = offset.get(obj.owner_part_id, 0.0)
        return obj.model_copy(update={k: getattr(obj, k) + o for k in keys}) if o else obj
    new = sym.model_copy(update={
        "pins": [shift(p, ["y"]) for p in sym.pins],
        "rectangles": [shift(r, ["y"]) for r in sym.rectangles],
        "lines": [shift(ln, ["y1", "y2"]) for ln in sym.lines],
        "arcs": [shift(a, ["start_y", "end_y"]) for a in sym.arcs],
        "circles": [shift(c, ["cy"]) for c in sym.circles],
        "polylines": [pl.model_copy(update={"points": [(x, y + offset.get(pl.owner_part_id, 0.0)) for x, y in pl.points]})
                      for pl in sym.polylines],
        "text": [shift(t, ["y"]) for t in sym.text],
    })
    return comp.model_copy(update={"symbol": new})


def _show_hidden_pins(parts: dict, open_pins: set, seen: dict, stacked: dict) -> dict:
    """Draw the hidden pins the file needs drawn: one it names `open` (its
    X needs a pin to stand on) and one it puts on a net (the AD8203's 6,
    ISO6740's 7 and LM741's 8, no-connect pins hidden in KiCad's symbols;
    the BUF802's 9 that its board ties to -6V; a pot's frame, hidden in the
    house symbol, that a board grounds). Left hidden, the pin is on no wire
    and its pad comes onto the board on no net, whatever the file says. Not
    a hidden power input: KiCad joins that one by its name. A hidden pin
    often lies inside the body, its tip on the edge: drawn, it is turned
    out, its inner end where its tip was. An open pin and a no-connect one
    on a net are typed passive, a pad the board ties; another keeps its type.
    A stacked pin (several pads at one place) is not shown: it is drawn by
    the pin it stands under. SCH_OPEN_PINS=0 leaves hidden pins hidden.
    {ref: [pin numbers shown]}."""
    if os.environ.get("SCH_OPEN_PINS", "1") == "0":
        return {}
    shown: dict[str, list[str]] = {}
    for ref, part in parts.items():
        sym = part.comp.symbol
        want = {p.number for p in sym.pins if p.is_hidden and len(stacked[ref].get(p.number, [p.number])) == 1
                and ((ref, p.number) in open_pins
                     or ((ref, p.number) in seen and p.kicad_type != "power_in"))}
        if not want:
            continue
        step = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
        inner = lambda p: (p.x - step[p.orientation][0] * p.length, p.y - step[p.orientation][1] * p.length)

        def body(unit):
            """The unit's body as far as its drawn pins' inner ends and its rectangles reach."""
            ends = [inner(q) for q in sym.pins if not q.is_hidden and q.owner_part_id == unit]
            for r in sym.rectangles or []:
                if getattr(r, "owner_part_id", unit) == unit:
                    ends += [(r.x, r.y), (r.x + r.width, r.y + r.height)]
            return ends

        def fix(p):
            if p.number not in want:
                return p
            up = {"is_hidden": False}
            if (ref, p.number) in open_pins or p.kicad_type == "no_connect":
                up.update(electrical_type="passive", kicad_type=None)
            ends = body(p.owner_part_id)
            xs, ys = [e[0] for e in ends], [e[1] for e in ends]
            ix, iy = inner(p)
            if ends and min(xs) + 1e-6 < ix < max(xs) - 1e-6 and min(ys) + 1e-6 < iy < max(ys) - 1e-6:
                dx, dy = step[p.orientation]
                up["x"], up["y"] = p.x + dx * p.length, p.y + dy * p.length
            return p.model_copy(update=up)
        part.comp = part.comp.model_copy(update={"symbol": sym.model_copy(update={
            "pins": [fix(p) for p in sym.pins]})})
        shown[ref] = sorted(want)
    return shown


def _resolve_pin(part: Part, key: str) -> str | None:
    pins = part.comp.symbol.pins
    for p in pins:
        if p.number == key:
            return p.number
    norm = lambda t: "".join(ch for ch in t.upper() if ch not in " _")
    matches = [p for p in pins if norm(p.name) == norm(key)]
    if len(matches) == 1:
        return matches[0].number
    # a name on several pins drawn at one place is that one drawn pin:
    # `U1.VDD` on a chip whose three VDDs stack (sch/pinstack.py)
    if matches:
        group = pinstack.members(part, matches[0].number)
        if {p.number for p in matches} <= set(group):
            return group[0]
    return None


def _stack_clash(ref: str, num: str, other: str, group: list[str], name: str, was: str,
                 by_stack: dict[tuple[str, str], str]) -> str:
    """The one line a file gets when it puts two pins of one stack on two
    nets. The symbol draws them at one place, so there is no drawing that
    keeps them apart."""
    stack = "/".join(group)
    said = by_stack.get((ref, other), other)
    return (f"net {name}: {ref}.{num} and {ref}.{said} are one pin -- {ref}'s symbol draws "
            f"{ref}.{stack} at one place -- so they are one node, and {ref}.{said} is already on {was}")
