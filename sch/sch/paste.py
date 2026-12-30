# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch paste: a library block into a design, as a block of its own.

    sch paste DESIGN ldo-lp5907-3v3 IN=VIN_5V OUT=3V3 EN=EN_LDO

The block's part and net lines go into the design's circuit file with
fresh refs, under a `block` line named for the copy (`--as PITCH`;
without a name, the library block's first word in capitals, LDO, then
LDO2 for a second copy), and the block's drawing goes into the
design's layout.json under the same refs, offset below everything the
design has, so the next build keeps it as drawn and packs it like any
block. Nothing points back to the library: to update, delete the block
and paste again (less coupling; the card is for choosing).

BLOCK is a folder name under the library's blocks/ ($TOOLS_LIBRARY/blocks
when it is set, as parts and pcb read it; else the checkout's
library/blocks), or a block folder's absolute path, for a block drafted
outside the library (sch paste . /abs/path/sht40-i2c SDA=SDA SCL=SCL).

Three renames, all the paste writes: a terminal takes the design's net
(IN=VIN_5V); a power net keeps its name, global by name in every CAD,
and the report says when the design has no such rail, unless the
command renames it (VCC=VCC_556: the legacy sheet's expo blocks belong on the
button-switched rail); an internal net gets the copy's name in
front (PITCH_SN, LDO_F1A; not a slash, which KiCad reads as a
hierarchy separator and mangles to {slash}), so two copies never short through a
shared label.

The labels keep reading what the block's drawing chose: SVF's LP flags
still say LP on the copy's net SVF_LP, by a `label SVF_LP LP` line
(svf run 5). KiCad joins labels by their text, so a text the
design already shows or names -- a second copy's LP -- falls back to the
copy's net name, and the report says so.

Two wirings say more than a net name. TERMINAL=nc leaves the pin open:
no net line, no flag, and the build marks it no-connect -- an open-drain
FAULT a design does not read. On a terminal the block's own parts share
(an address strap and its pull-down, an open drain and its pull-up) nc
leaves the terminal open and the parts joined: the net stays, the copy's
own (ADC_ADDR), drawn as the library drew it, with no flag line; deleted,
ADDR=nc floated the ADS1115's ADDR pin and its 10 k. A terminal wired to a power
net (PH=+3V3) arrives without the block's flag spot or its wires, so the
router draws the rail symbol where a rail belongs; carried, the symbol
stood on the flag's spot over the next flag (hbridge-drv8876).

What a paste carries, under the copy's refs and nets: every part, net
and `needs` line; the placement lines (`near`, `bypass`, `tuck`, `tap`,
`put`, `face`, `draw`, `column` and the rest of the vocabulary) and
`class`; `reference`, `label`, `open`, `joined`,
`numbers` and `names`; the drawing; and the block's terminals, as
`flag NET DIR block=NAME "caption"`. Those flags are the copy's tile's
alone, not the design's (the design's net is the design's), and they are
what the library drawing was drawn and signed with: `flag SYS out` makes
SYS a rail the block makes, its caps that rail's filter, and without it
the design judged them bypass caps on a plain supply (battery-5v-bq2407x,
12/3). A terminal left open (nc) or wired onto a rail brings none. A
block drawn with `hide rating` or `hide pn` brings rating=hide or pn=hide
on each of its part lines. Not carried: the design-wide lines (`bypass
apart`, `bypass near`, `ground level`, `devboard`, `page`) and the plan.

The copy is one block, whatever tiles the library folder drew it in:
the block is the design's unit (one name for its nets, its board lines,
`--lines`, a rebuild, the pack and the seal), and its tiles' drawings
come along inside it as they stood. A pasted block is judged on that one
tile by the rules its library tiles met.
"""
from __future__ import annotations

import json
from dataclasses import replace
import re
from datetime import datetime
from pathlib import Path

from .card import LIBRARY
from .model import GRID


def _refs_in(lines: list[str]) -> set[str]:
    return {l.split()[1] for l in lines if l.strip().startswith("part ")}


def _nets_in(lines: list[str]) -> set[str]:
    return {l.split()[1] for l in lines if l.strip().startswith("net ")}


def _power_in(lines: list[str]) -> set[str]:
    out: set[str] = set()
    for l in lines:
        if l.strip().startswith("power "):
            out.update(l.split()[1:])
    return out


def _blocks_in(lines: list[str]) -> set[str]:
    return {l.split()[1] for l in lines if l.strip().startswith("block ")}


def _refs_drawn(layout_path: Path) -> set[str]:
    """Every ref layout.json still carries a record for: placements, ports,
    and the pin ends of wires."""
    try:
        d = json.loads(layout_path.read_text())
    except (OSError, ValueError):
        return set()
    refs = set(d.get("placements", {}))
    refs |= {p["pin"][0] for p in d.get("pinned_ports", []) + d.get("ports", []) if p.get("pin")}
    refs |= {e[1] for w in d.get("wires", []) for e in (w.get("end1"), w.get("end2"))
             if isinstance(e, list) and len(e) > 1 and e[0] in ("pin", "port")}
    return refs


def _next_ref(prefix: str, taken: set[str]) -> str:
    """The number after the design's highest of that prefix: a pasted
    block's refs follow the design's, never fill a gap below them."""
    used = [int(m.group(1)) for r in taken for m in [re.fullmatch(rf"{re.escape(prefix)}(\d+)[A-Z]?", r)] if m]
    return f"{prefix}{max(used, default=0) + 1}"


def copy_net(name: str, n: str) -> str:
    """A pasted block's internal net in the design: the copy's name in front,
    once. The usb-c-esd-5v block's USB_DP_C pasted --as USB came out
    USB_USB_DP_C and reached the board that way (usb-serial)."""
    return n if n.startswith(f"{name}_") else f"{name}_{n}"


def paste(design_circuit: Path, block_name: str, wiring: dict[str, str], layout_path: Path, name: str | None = None) -> list[str]:
    """Write the block into the circuit file and layout.json; return the report.
    `name` is what the design calls this copy: its block line and the
    prefix of its internal nets (PITCH_SN). Without one, the library
    block's first word in capitals, numbered from the second copy on
    (EXPO, EXPO2): expo-single-supply.2_SN is not a net name."""
    from . import circuit as cf
    folder = LIBRARY / block_name
    if not folder.is_dir():
        raise ValueError(f"no block {block_name!r} under {LIBRARY}")
    # the block's circuit file, found rather than spelled: expo-rail keeps
    # sim-cv.txt beside expo-rail.txt, so the first .txt in docs/ is the
    # wrong file and a paste would read the wrong netlist. 
    # already knows which one carries the design -- the one with a .
    from .project import project as _project
    src_txt = _project(folder).circuit
    src_lay = folder / "build" / "sch" / "layout.json"
    card = json.loads((folder / "docs" / "card.json").read_text()) if (folder / "docs" / "card.json").exists() else {}
    *_, b_terminals = cf.parse(src_txt)
    terminals = {t for t, _, _ in b_terminals}
    b_lines = src_txt.read_text().splitlines()
    b_power = _power_in(b_lines)
    unknown = set(wiring) - terminals - b_power
    if unknown:
        raise ValueError(f"{block_name} has no terminal {', '.join(sorted(unknown))}; it has {', '.join(sorted(terminals)) or 'none'}"
                         + (f" and the rails {', '.join(sorted(b_power))}" if b_power else ""))
    # nc: the terminal's pin joins no net. A rail cannot be left open.
    open_ = {t for t, n in wiring.items() if n.lower() == "nc"}
    if open_ & b_power:
        raise ValueError(f"{block_name}: {', '.join(sorted(open_ & b_power))} is a rail the block draws; "
                         f"a rail can be renamed, not left open (nc)")
    # nc on a terminal the block's own parts hold (an address strap and its pull-down, a reset
    # and its pull-up) leaves the terminal open to the design, not the parts: the net stays,
    # the copy's own, drawn as the library drew it, and only its flag line goes (no longer
    # the block's terminal, its box reads the copy's net name as any named net's does). Deleted whole, ADDR=nc floated both the
    # ADS1115's ADDR pin and the 10 k that held it, and build, ERC and check passed it (12/18)
    b_pins: dict[str, list[str]] = {}
    for n, pins in cf.parse(src_txt).nets:
        b_pins.setdefault(n, []).extend(pins)
    held = {t for t in open_ if len(b_pins.get(t, ())) > 1}
    open_ -= held
    unwired = terminals - set(wiring)
    if unwired:
        # an unnamed terminal used to become a net of its own under the copy's
        # name: a dangling USB_USB_DM that reads like a wiring decision and is
        # not one, found by nobody until the sheet is drawn. Say which
        # terminals, what each is for, and what to type.
        cap = {t: (d or "", c or "") for t, d, c in b_terminals}
        rows = "\n".join("    " + " ".join(x for x in (t, cap[t][0]) if x)
                         + (f"  -- {cap[t][1]}" if cap[t][1] else "")
                         for t in sorted(unwired))
        raise ValueError(
            f"{block_name}: every terminal joins a net of the design's, and these were given none:\n"
            + rows + "\n  name each one: "
            + " ".join(f"{t}=NET" for t in sorted(unwired)))

    d_lines = design_circuit.read_text().splitlines()
    d_refs, d_nets, d_power, d_blocks = _refs_in(d_lines), _nets_in(d_lines), _power_in(d_lines), _blocks_in(d_lines)
    if name:
        if name in d_blocks:
            raise ValueError(f"the design already has a block named {name}; pick another --as")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", name):
            raise ValueError(f"--as {name!r}: letters and digits only, so the net names read on a sheet")
    else:
        base = re.split(r"[-_. ]", Path(block_name).name)[0].upper() or "BLOCK"     # a folder path names it by its last part
        name, k = base, 2
        while name in d_blocks:
            name = f"{base}{k}"; k += 1

    # refs: the next free number of each prefix in the design, counting the
    # refs the drawing still records. A block deleted from the circuit file
    # keeps its wires in layout.json; handed its refs, the new block took
    # them over and a build kept them on +5V and GND (the test board's
    # XL1509 swapped for an AP63205: TMC_RX joined to GND, C30 bare)
    ref_map: dict[str, str] = {}
    taken = set(d_refs) | _refs_drawn(layout_path)
    # a unit keeps its letter and its siblings keep one number: U1A and U1B
    # are two placements of one U1, and pasted as U2 the op amp was drawn as
    # the whole dual on the unit's spot, over its neighbours (legs)
    units: dict[tuple[str, str], str] = {}
    for l in b_lines:
        if l.strip().startswith("part "):
            old = l.split()[1]
            m = re.fullmatch(r"([A-Za-z]+)(\d+)([A-Z])", old)
            if m:
                key = (m.group(1), m.group(2))
                if key not in units:
                    units[key] = _next_ref(m.group(1), taken)
                    taken.add(units[key])
                new = units[key] + m.group(3)
            else:
                prefix = re.match(r"[A-Za-z]+", old).group(0)
                new = _next_ref(prefix, taken)
            taken.add(new)
            ref_map[old] = new

    # nets: terminal -> the design's net; power -> itself; internal -> block/net
    def net_name(n: str) -> str:
        if n in held:
            return copy_net(name, n)             # nc, held by the block's own parts: the copy's net
        if n in wiring:
            return wiring[n]
        if n in b_power:
            return n
        if n in terminals:
            return copy_net(name, n)             # a terminal left unwired: still a net of its own, named
        return copy_net(name, n)
    rails = {p: wiring.get(p, p) for p in b_power}          # a rail keeps its name unless the command renames it
    # an internal net takes the copy's name in front, and that name must be
    # new: wired TRIB=VCO_TRI, the VCO's internal TRI became VCO_TRI too and
    # the two merged, the buffer's base shorted to its emitter (legs)
    b_nets = {l.split()[1] for l in b_lines if l.strip().startswith("net ")}
    wired_to = set(wiring.values())
    clash = sorted(copy_net(name, n) for n in b_nets
                   if (n not in wiring or n in held) and n not in b_power and (copy_net(name, n) in d_nets or copy_net(name, n) in wired_to))
    if clash:
        raise ValueError(f"{block_name}: the copy's own net{'s' if len(clash) > 1 else ''} {', '.join(clash)} would take a "
                         f"name the design or this wiring already uses, and the two would join; wire the terminal "
                         f"to another name, or paste --as another name")
    rails_missing = sorted(r for r in rails.values() if r not in d_power and r not in d_nets)
    # a terminal wired to a rail: its block net becomes the rail, and the
    # drawing of it -- a flag's spot and the wire to it -- stays behind
    # (a terminal the block itself draws as a rail, VIN, keeps its drawing)
    on_rail = {t for t, n in wiring.items() if t in terminals and t not in open_ and t not in b_power
               and (n in d_power or n in rails.values())}
    undrawn = open_ | on_rail                # block nets whose ports and wires are not carried

    def rewrite_pins(words: list[str]) -> list[str]:
        out = []
        for w in words:
            ref, _, pin = w.partition(".")
            out.append(f"{ref_map.get(ref, ref)}.{pin}")
        return out

    out_lines = ["", f"# ---- {name}: {block_name} pasted from the library on {datetime.now():%Y-%m-%d}"
                     + (f"; {card.get('headline')}" if card.get("headline") else "")]
    net_lines_seen = set()
    # a block drawn with `hide rating` keeps its values alone in the design: the line is the
    # file's, so each pasted part line carries it, and the design's other parts are left as they are
    said_src = cf.parse(src_txt)
    hide_rating = said_src.hide_rating
    # and one drawn with `hide pn` keeps its part numbers off the same way: its drawing
    # was signed without them, and has no room for them
    hide_pn = said_src.hide_pn
    for l in b_lines:
        s = l.strip()
        if s.startswith("part "):
            words = l.split(None, 2)
            rest = words[2] if len(words) > 2 else ""
            code = re.split(r"(?:^|(?<=\s))#", rest, 1)[0]
            note = rest[len(code):]
            if hide_rating and not re.search(r"(?:^|\s)rating=", code):
                code = code.rstrip() + " rating=hide" + (" " if note else "")
            if hide_pn and not re.search(r"(?:^|\s)pn=", code):
                code = code.rstrip() + " pn=hide" + (" " if note else "")
            rest = code + rename_refs(note, ref_map)
            out_lines.append(f"part {ref_map[words[1]]}" + (f" {rest}" if rest else ""))
        elif s.startswith("net "):
            # a comment starts where the circuit file's own reader says it does:
            # at a `#` that begins the line or follows a space. Split on any `#`,
            # the latch's U1.Q# pasted as U1.Q -- Q and Q# on one net -- and the
            # rest of its VCC line after PRE# was lost (legs)
            words = re.split(r"(?:^|(?<=\s))#", s, 1)[0].split()
            if words[1] in open_:
                continue                          # nc: the pins stay on no net
            new = net_name(words[1])
            out_lines.append(f"net {new} " + " ".join(rewrite_pins(words[2:])))
            net_lines_seen.add(new)
        elif s.startswith("needs "):
            # what a net needs from its MCU pin travels with the net, under the
            # design's name, so `sch pins --search` can move it (three
            # driver blocks pasted into the motor dev boards arrived without)
            words = re.split(r"(?:^|(?<=\s))#", s, 1)[0].split()
            nets = [net_name(n) for n in words[2:] if n not in open_ and n not in held]
            if nets:
                out_lines.append(f"needs {words[1]} " + " ".join(nets))
    # the block's placement vocabulary, under the design's refs and net
    # names: a pasted block re-places correctly because it carries these
    # (docs/vocabulary.md). Today it can carry only frozen geometry.
    # a split part's bare refdes (tuck U1 over U1A..U1D) follows its units' new name
    from . import library
    split = library.units().split_ref
    whole = {split(a)[0]: split(b)[0] for a, b in ref_map.items() if split(a)[1] and split(b)[1]}
    # under the comment `sch paste --lines` reads as brought, so a later
    # catch-up leaves them (blocklines.py); a class merges with the design's
    from .blocklines import MARK, class_lines, _code
    b_rules = cf.parse(src_txt).rules
    b_class = [_code(l) for l in b_lines if _code(l).startswith("class ")]
    c_lines, c_notes = class_lines(b_class, lambda n: None if n in open_ else net_name(n), d_lines)
    if b_rules or c_lines:
        out_lines.append(MARK.format(lib=block_name, name=name, when="with the paste"))
    for r in b_rules:
        # a column's net is its name (`column AC_L after L1.2 U1.1`): left as the
        # block's, the paste named a net the design does not have (hlk-pm03)
        net_of = r.name if r.verb == "column" else r.net
        if net_of and net_of in open_:
            continue
        renamed = {"name": net_name(r.name)} if r.verb == "column" and r.name else {}
        out_lines.append(replace(r, refs=[(ref_map.get(a, whole.get(a, a)), b) for a, b in r.refs],
                                 net=net_name(r.net) if r.net else "", **renamed).text())
    out_lines += c_lines
    new_power = sorted(r for r in set(rails.values()) if r not in d_power)
    if new_power:
        out_lines.append("power " + " ".join(new_power))
    # a reference rail keeps its own symbol and direction: `power VREF` alone
    # drew the svf block's V/2 as a rail, up (svf)
    d_refs_said = {l.split()[1] for l in d_lines if l.strip().startswith("reference ") and len(l.split()) > 1}
    for l in b_lines:
        w = re.split(r"(?:^|(?<=\s))#", l.strip(), 1)[0].split()
        if len(w) == 3 and w[0] == "reference" and rails.get(w[1], w[1]) not in d_refs_said:
            out_lines.append(f"reference {rails.get(w[1], w[1])} {w[2]}")
    label_lines, label_notes = _label_lines(b_lines, src_lay, d_lines, net_name, wiring, b_power | terminals | open_,
                                            net_lines_seen | set(wiring.values()))
    out_lines += label_lines
    said_lines, flag_lines = _said_lines(cf.parse(src_txt), ref_map, whole, net_name, open_, on_rail | held, name)
    out_lines += said_lines
    out_lines.append(f"block {name} " + " ".join(ref_map[r] for r in ref_map))
    out_lines += flag_lines

    # the drawing is judged before anything is written: checked after the
    # write, a refusal left the CH32 core's part and net lines in the display
    # board with no drawing behind them
    notes = []
    b = json.loads(src_lay.read_text()) if src_lay.exists() else {}
    if b.get("placements") and not b.get("pulled"):
        # a layout a build wrote is not a complete drawing: the rail symbols
        # the placer draws directly on a pin are in no record, and a paste
        # would carry the gap (the stepper block: eight power pins with
        # nothing). A block's layout is a pull of its own sheet, twice.
        have = {tuple(q["pin"]) for q in b.get("pinned_ports", []) + b.get("ports", [])}
        wired = {tuple(e[1:3]) for w in b.get("wires", []) for e in (w["end1"], w["end2"]) if e[0] in ("pin", "port")}
        # pins by number, as the layout records them. A net line may name a
        # pin (SW1.A), and read as written every named pin looked bare.
        from . import library
        pins = [pin for net in cf.load(src_txt, lambda lcsc, unit="": library.fetch(lcsc, unit)).nets for pin in net.pins]
        nothing = sorted(f"{r}.{n}" for r, n in pins if (r, n) not in have and (r, n) not in wired)
        if nothing:
            raise ValueError(f"{block_name}: built, not pulled: {len(nothing)} pin(s) carry no drawing ({', '.join(nothing[:6])}"
                             f"{', ...' if len(nothing) > 6 else ''}); `sch pull` the block's sheet, twice, then paste")
    design_circuit.write_text("\n".join(d_lines).rstrip("\n") + "\n" + "\n".join(out_lines) + "\n")

    notes += _carry_drawing(b, folder, layout_path, design_circuit, name, block_name, ref_map, net_name, undrawn, terminals, on_rail, wiring,
                            held)

    notes = [f"block {name}: " + ", ".join(f"{o} -> {n}" for o, n in ref_map.items()),
             "nets: " + ", ".join(f"{t} -> {wiring[t]}" for t in sorted(wiring))] + notes
    if open_:
        notes.append("left open, no-connect: " + ", ".join(sorted(open_)))
    if held:
        notes.append("nc, the terminal open and its net kept inside the block: " + ", ".join(
            f"{t} on {copy_net(name, t)} ({' '.join(rewrite_pins(b_pins[t]))})" for t in sorted(held)))
    if rails_missing:
        notes.append("rails the block draws that the design has no net for: " + ", ".join(rails_missing))
    notes += label_notes
    notes += c_notes
    notes += carry_answered(design_circuit.parent, name, block_name,
                            block_benches(src_txt.parent, {**ref_map, **whole}, {n: net_name(n) for n in b_nets | b_power}, open_ | held))
    return notes



def _said_lines(said, ref_map: dict, whole: dict, net_name, open_: set, on_rail: set, name: str) -> tuple[list[str], list[str]]:
    """The block's lines about its own drawing and pins, under the copy's refs and nets:
    `open` (a pin left open on purpose wears its no-connect X; dropped, the copy's
    PG came back bare), `joined`, `numbers`/`names`; and, second, its terminals as
    `flag NET DIR block=NAME`, read by the copy's tile alone (blocks.sub_circuit).
    The flags are what the library drawing was drawn and signed with: `flag SYS out`
    makes SYS a rail the block makes, its caps the out rail's filter; without it
    the design judged them bypass caps on a plain supply. A terminal left open or
    wired onto a rail (its drawing not carried) brings no flag."""
    from .sync import _q
    ref = lambda r: ref_map.get(r, whole.get(r, r))
    lines = []
    opened = []
    for w, _lineno in said.open_pins:
        r, _, pin = w.partition(".")
        opened.append(f"{ref(r)}.{pin}")
    if opened:
        lines.append("open " + " ".join(opened))
    joined = [net_name(n) for n, _lineno in said.joined if n not in open_]
    if joined:
        lines.append("joined " + " ".join(joined))
    for r, said_ in (said.pin_text or {}).items():
        for verb, on in said_.items():
            lines.append(f"{verb} {ref(r)} {'on' if on else 'off'}")
    flags = []
    for t, d, cap in said.terminals:
        if t in open_ or t in on_rail:
            continue
        flags.append(f"flag {net_name(t)}" + (f" {d}" if d else "") + f" block={name}" + (f" {_q(cap)}" if cap else ""))
    return lines, flags


def _label_lines(b_lines: list[str], src_lay: Path, d_lines: list[str], net_name, wiring: dict, not_internal: set,
                 new_nets: set) -> tuple[list[str], list[str]]:
    """`label NET TEXT` for each internal net the block's drawing labels:
    the copy's net (SVF_LP) reads the block's text (LP). A text the design
    already names or shows, or one of this paste's own net names, would
    join two nets on the sheet; that net reads its own name instead, said
    in one line."""
    try:
        lay = json.loads(src_lay.read_text()) if src_lay.exists() else {}
    except (OSError, ValueError):
        lay = {}
    flagged = {p["net"] for p in lay.get("pinned_ports", []) + lay.get("ports", []) if p.get("kind") in ("net", "label")}
    said: dict[str, str] = {}               # the block's own label lines: a block pasted into a block
    shown: set[str] = set()                 # every text the design's labels read
    for lines, into in ((b_lines, said), (d_lines, None)):
        for l in lines:
            w = re.split(r"(?:^|(?<=\s))#", l.strip(), 1)[0].split()
            if len(w) == 3 and w[0] == "label":
                if into is None:
                    shown.add(w[2])
                else:
                    into[w[1]] = w[2]
    taken = _nets_in(d_lines) | _power_in(d_lines) | shown | new_nets
    out, fell = [], []
    for n in sorted(flagged):
        if n in wiring or n in not_internal:
            continue
        text, net = said.get(n, n), net_name(n)
        if text == net:
            continue
        if text in taken:
            fell.append(f"{text} -> {net}")
            continue
        out.append(f"label {net} {text}")
        taken.add(text)
    notes = ["labels read as the block draws them: " + ", ".join(f"{l.split()[1]} reads {l.split()[2]}" for l in out)] if out else []
    if fell:
        notes.append("labels another net already reads, drawn as the copy's net: " + ", ".join(fell))
    return out, notes


def _carry_drawing(b: dict, folder: Path, layout_path: Path, design_circuit: Path, name: str, block_name: str,
                   ref_map: dict, net_name, undrawn: set, terminals: set, on_rail: set = frozenset(),
                   wiring: dict | None = None, held: set = frozenset()) -> list[str]:
    """The block's drawing (its layout.json, `b`) into the design's
    layout.json under the design's refs and nets, below everything the
    design has drawn. Returns the report lines. A `held` net (nc on a
    terminal the block's parts hold) keeps its whole drawing, the box at
    the flag's spot reading the copy's net name: no longer the block's
    terminal, it is drawn as any named net of the block is."""
    notes: list[str] = []
    wiring = wiring or {}
    block_sheet = None
    if b.get("pulled", {}).get("sheet"):
        _t = {".kicad_sch": "kicad"}.get(Path(b["pulled"]["sheet"]).suffix, "")
        cand = folder / _t / b["pulled"]["sheet"]
        block_sheet = cand if cand.exists() else next(iter(folder.rglob(b["pulled"]["sheet"])), None)
    if b.get("placements"):
        try:                                          # what each block part is: a later swap ends its adoption
            from . import circuit as cf
            b_idents = {ref: lcsc for ref, lcsc, *_ in cf.parse(_project(folder).circuit).parts}
        except Exception:
            b_idents = {}
        d = json.loads(layout_path.read_text()) if layout_path.exists() else \
            {"circuit": str(design_circuit.resolve()), "placements": {}, "blocks": {}, "pinned_ports": [], "wires": [], "target": b.get("target", "kicad")}
        # the block goes below everything the design has drawn: its drawn
        # extent, not its placement anchors. A QFN's body reaches well past
        # its anchor and a rail symbol stands three grids off its pin, so
        # stacking anchor-to-anchor put the CH32's ground symbols in the
        # stepper block's top row (stepper board: "pinned VMOT port sits
        # on something (owner PORT161 (GND of U1.2))", then every wire on
        # that row dropped). Ports and wire points bracket what is drawn.
        def _extent(lay):
            xs = [p["x"] for p in lay.get("placements", {}).values()]
            ys = [p["y"] for p in lay.get("placements", {}).values()]
            for q in lay.get("pinned_ports", []) + lay.get("ports", []):
                xs.append(q["x"]); ys.append(q["y"])
            for w in lay.get("wires", []):
                for x, y in w["points"]:
                    xs.append(x); ys.append(y)
            return (min(xs), min(ys), max(xs), max(ys)) if xs else None
        ys = [p["y"] for p in d["placements"].values()]
        de, be = _extent(d), _extent(b)
        dy = (de[1] - be[3] - 8 * GRID) if de else 0.0
        dx = (de[0] - be[0]) if de else 0.0
        dx, dy = round(dx / GRID) * GRID, round(dy / GRID) * GRID
        for old, pl in b["placements"].items():
            q = dict(pl); q["x"] = round(pl["x"] + dx, 4); q["y"] = round(pl["y"] + dy, 4)
            if block_sheet is None:
                q.pop("absorbed", None)
            # else `absorbed` -- the sheet instance's own turn and mirror -- stays:
            # it is the angle the sheet's own symbol is drawn at (adopt_placements)
            d["placements"][ref_map[old]] = q
            if block_sheet is not None:
                # the block's wires were drawn to the symbols on its own sheet;
                # the design draws the part with the same symbol (adopt_into)
                # `part` is what the symbol was drawn for: a later swap in the
                # circuit file ends the adoption (adopt_into)
                d.setdefault("adopted", {})[ref_map[old]] = {"sheet": str(block_sheet), "ref": old,
                                                             **({"part": b_idents[old]} if b_idents.get(old) else {})}
        for p in b.get("pinned_ports", []):
            if p["net"] in undrawn:
                continue
            q = dict(p)
            q["pin"] = [ref_map.get(p["pin"][0], p["pin"][0]), p["pin"][1]]
            q["net"] = net_name(p["net"])
            q["x"], q["y"] = round(p["x"] + dx, 4), round(p["y"] + dy, 4)
            q["drawn"] = True           # the sheet's spot, not a request: placed as it is (edit._pin_port)
            if p["net"] in terminals and p["net"] not in held:
                q["terminal"] = True    # the block's flag, whatever rail the design wires it to (edit._pinned_port)
            d["pinned_ports"].append(q)
        pinned_here = {(tuple(p["pin"]), p["net"]) for p in b.get("pinned_ports", [])}
        for p in b.get("ports", []):
            # the block's free ports -- labels and rail symbols the sheet has
            # but nobody pinned -- go in as pinned and drawn, or the placer
            # makes them again in its own form: the stepper block's
            # +24V boxes on the TMC2209 came back as rail symbols on top of
            # the neighbouring flags. A pinned record with no dx/dy is
            # placed at its x, y (edit._pin_port).
            if p["net"] in undrawn:
                continue
            if (tuple(p["pin"]), p["net"]) in pinned_here:
                # a built block's layout lists its pinned ports again as
                # ports; copied twice, BUCK5's rail symbols each stood on
                # their own twin (the test board's AP63203)
                continue
            q = dict(p)
            q["pin"] = [ref_map.get(p["pin"][0], p["pin"][0]), p["pin"][1]]
            q["net"] = net_name(p["net"])
            q["x"], q["y"] = round(p["x"] + dx, 4), round(p["y"] + dy, 4)
            q.setdefault("dx", None); q.setdefault("dy", None); q.setdefault("island", False)
            q["drawn"] = True
            if p["net"] in terminals and p["net"] not in held:
                q["terminal"] = True
            d["pinned_ports"].append(q)
        base = len(d["wires"])          # fixed: the loop below appends as it goes
        # a join names another wire by its index, so dropping a wire moves
        # every later one down; a kept wire never joins a dropped one, since
        # a join stays on its own net and a dropped net goes whole
        kept = [i for i, w in enumerate(b.get("wires", [])) if w["net"] not in undrawn]
        index = {old: base + k for k, old in enumerate(kept)}
        for i in kept:
            w = b["wires"][i]
            q = dict(w)
            q["drawn"] = True                   # the block's drawing, whoever drew it: a --rewire keeps it
            q["net"] = net_name(w["net"])
            q["points"] = [[round(x + dx, 4), round(y + dy, 4)] for x, y in w["points"]]
            for e in ("end1", "end2"):
                end = list(w[e])
                if end[0] in ("pin", "port"):
                    end[1] = ref_map.get(end[1], end[1])
                elif end[0] == "wire":
                    # a join names another wire by its index in this list, so the
                    # block's indices shift by however many the design already had
                    # -- counted once, before any of the block's are appended. Read
                    # inside the loop it grew with each one, and the LDO block's two
                    # joins landed on the wrong net and on themselves
                    end[1] = index[end[1]]
                q[e] = end
            d["wires"].append(q)
        d.setdefault("blocks", {})[name] = [ref_map[r] for r in ref_map]
        from . import drawn
        drawn.mark(d, d["blocks"][name], f"paste:{block_name}", "paste")
        # a pasted drawing stays a pulled one: the next build replays it with the
        # block's own placements and wires; nothing here goes to the placer
        layout_path.parent.mkdir(parents=True, exist_ok=True)
        if layout_path.parent.name == "sch" and layout_path.parent.parent.name == "build":
            from .project import keep_scratch_out
            keep_scratch_out(layout_path.parent.parent)
        layout_path.write_text(json.dumps(d, indent=1))
        notes.append(f"drawing: {len(b['placements'])} parts, {len(b.get('pinned_ports', [])) + len(b.get('ports', []))} ports, {len(b.get('wires', []))} wires, placed {dx / GRID:+.0f}, {dy / GRID:+.0f} grids")
        if on_rail:
            notes.append("on a rail, drawn by the router: " + ", ".join(f"{t} -> {wiring[t]}" for t in sorted(on_rail)))
    else:
        notes.append("the block has no layout.json: its parts will be placed by the next build")
    return notes

def block_benches(docs: Path, refs: dict, nets: dict, open_: set) -> list[tuple[str, str | None, list[str]]]:
    """(file name, text, the block's result) for a block's docs/sim.txt and
    each docs/sim-*.txt, both under the design's refs and nets. The text is
    None when the bench drives a terminal the paste left open: that net is
    not in the design."""
    tok = re.compile(r"[A-Za-z0-9_+.\-]+")
    main = [docs / "sim.txt"] if (docs / "sim.txt").is_file() else []
    out = []
    for bench in main + sorted(docs.glob("sim-*.txt")):
        text = bench.read_text()
        body = [re.split(r"(?:^|(?<=\s))#", l, maxsplit=1)[0] for l in text.splitlines()]
        named = {t for l in body for t in tok.findall(l)}
        result = block_result(docs.parent, bench.name)
        out.append((bench.name, None if named & open_ else translate_bench(text, refs, nets),
                    translate_bench("\n".join(result), refs, nets).splitlines() if result else []))
    return out


def block_result(folder: Path, bench_name: str) -> list[str]:
    """The block's own run of that bench: its requirement lines and its
    last line, from build/sim/ (sim.txt) or build/sim/STEM/; empty when the
    block keeps none."""
    stem = bench_name.removesuffix(".txt")
    rep = folder / "build" / "sim" / ("report.txt" if bench_name == "sim.txt" else f"{stem.removeprefix('sim-') or stem}/report.txt")
    if not rep.is_file():
        return []
    lines = rep.read_text().strip().splitlines()
    return [l for l in lines[:-1] if l.startswith(("ok", "FAIL"))] + lines[-1:]


def carry_answered(docs: Path, name: str, block_name: str, benches: list, force: bool = True) -> list[str]:
    """A pasted block's benches into docs/answered/ as records: each
    answered its question when the block was made, and the record carries
    the block's result. A design runs a bench only for a question its plan
    asks; before that, paste wrote the block's bench as the
    design's docs/sim.txt and every fresh run re-ran an unchanged block.
    Returns the report lines."""
    notes = []
    for bench_name, text, result in benches:
        if text is None:
            notes.append(f"answered: {block_name}'s {bench_name} not carried; it drives a terminal left open here")
            continue
        dst = docs / "answered" / f"{name.lower()}-{bench_name}"
        if dst.exists() and not force:
            notes.append(f"answered: kept docs/answered/{dst.name}")
            continue
        head = [f"# {block_name}'s {bench_name}, pasted as {name}: answered when the block was made. A record,",
                "# not a run, under this design's refs and nets. A question this design asks of it goes in",
                "# the plan as a sentence ending in ?, and `sim init` drafts the bench for that."]
        head += (["# the block's result:"] + [f"#   {l}" for l in result]) if result else ["# the block keeps no report of this bench's run"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text("\n".join(head) + "\n" + text)
        notes.append(f"answered: {block_name}'s {bench_name} -> docs/answered/{dst.name}" + (f" ({result[-1].split('  (')[0]})" if result else ""))
    return notes


_REF = re.compile(r"(?<![A-Za-z0-9_])[A-Z]+[0-9]+[A-Z]?(?![A-Za-z0-9_])")


def rename_refs(text: str, refs: dict) -> str:
    """Prose with each ref renamed, all at once (R26 -> R21 never chains on
    to R16): a comment that says "past C6" says the design's C5 after a
    paste (svf run 3). R26.1 and R26-R28 are refs; words are left."""
    return _REF.sub(lambda m: refs.get(m.group(0), m.group(0)), text)


def translate_bench(text: str, refs: dict, nets: dict) -> str:
    """A bench's text with each ref and net word renamed, and the refs in
    its comments too."""
    tok = re.compile(r"[A-Za-z0-9_+.\-]+")
    out = []
    for line in text.splitlines():
        code = re.split(r"(?:^|(?<=\s))#", line, 1)[0]
        new = tok.sub(lambda m: nets.get(m.group(0), refs.get(m.group(0), m.group(0))), code)
        out.append(new + rename_refs(line[len(code):], refs))
    return "\n".join(out).rstrip("\n") + "\n"


def pasted(design_circuit: Path, refused: list[str] | None = None) -> list[dict]:
    """Each block the circuit file says was pasted from the library (its
    `# ---- NAME: BLOCK pasted from the library` line and a `block NAME`
    line), read back: the copy's name, the library block, its folder and
    circuit file, `refs` (block ref -> design ref) and `nets` (block net ->
    design net). A block net is the design net its pins landed on.
    The refs pair the way `sch lines` pairs them (blocklines.pair): by the
    block line's order while the nets agree, else part by part on part
    number, pins and nets. A count that matches is not a pairing: faders-b's
    MCU line had R22 put in and J1 taken out, still 13 parts, and by
    position every part after C1 took another's symbol (SW1 drawn as a
    resistor with no pin 3). A copy whose parts do not all pair is
    left out, and `refused` gets a line naming the parts that do not."""
    from . import circuit as cf, library
    from .blocklines import pair, notes_of, _bypassed, _fetch
    from .project import project as _project
    d_lines = design_circuit.read_text().splitlines()
    d_blocks = {}
    for l in d_lines:
        w = re.split(r"(?:^|(?<=\s))#", l.strip(), 1)[0].split()
        if len(w) > 1 and w[0] == "block":
            d_blocks[w[1]] = w[2:]
    d_net_of = {}
    for net, pins in cf.parse(design_circuit).nets:
        for rp in pins:
            d_net_of[tuple(rp.split(".", 1))] = net
    split = library.units().split_ref
    out = []
    des = d_said = fetch = None
    for l in d_lines:
        m = re.match(r"#\s*----\s*(\w+):\s*(\S+)\s+pasted from the library", l.strip())
        if not m or m.group(1) not in d_blocks:
            continue
        name, block_name = m.groups()
        folder = LIBRARY / block_name
        if not folder.is_dir():
            continue
        try:
            src_txt = _project(folder).circuit
        except SystemExit:
            continue
        b_refs = [x.split()[1] for x in src_txt.read_text().splitlines() if x.strip().startswith("part ")]
        new = d_blocks[name]
        try:
            if des is None:
                fetch = _fetch()
                des, d_said = cf.load(design_circuit, fetch), cf.parse(design_circuit)
            lib, l_said = cf.load(src_txt, fetch), cf.parse(src_txt)
            refs, _by = pair(lib, b_refs, des, [r for r in new if r in des.parts],
                             (notes_of(src_txt), notes_of(design_circuit), _bypassed(l_said.rules), _bypassed(d_said.rules)))
        except (Exception, SystemExit) as e:
            if refused is not None:
                refused.append(f"{name}: not read back as {block_name}: {e}")
            continue
        lost = [r for r in b_refs if r not in refs]
        extra = [r for r in new if r not in refs.values()]
        if lost or extra:
            if refused is not None:
                said = []
                if lost:
                    said.append(f"{block_name}'s {' '.join(lost)} pair{'s' if len(lost) == 1 else ''} with nothing in the copy")
                if extra:
                    said.append(f"the copy's {' '.join(extra)} pair{'s' if len(extra) == 1 else ''} with nothing in {block_name}")
                refused.append(f"{name}: not read back as {block_name}: " + "; ".join(said))
            continue
        whole = {split(a)[0]: split(b)[0] for a, b in refs.items() if split(a)[1] and split(b)[1]}
        nets = {}
        for net, pins in cf.parse(src_txt).nets:
            for rp in pins:
                ref, _, pin = rp.partition(".")
                there = d_net_of.get((refs.get(ref, ref), pin))
                if there:
                    nets[net] = there
                    break
        out.append({"name": name, "block": block_name, "folder": folder, "src": src_txt,
                    "refs": refs, "whole": whole, "nets": nets})
    return out


def reached_past(design_circuit: Path) -> list[str]:
    """Each design net that lands on a pasted block's inner node: a net the
    library block keeps to itself (not a terminal, not a rail) whose design
    net carries a pin the block's own net does not. The drawing pasted has
    no port there, so the sheet leaves the net in two (dock-mini-battery,
    12/4: the charger's pins on the MCU block's fused VBUS_F, U1.1 on its
    CC2, and KiCad's netlist had both split). The block needs a terminal
    for it, or a variant of the block that has one."""
    from . import circuit as cf
    from .blocklines import _fetch
    copies = pasted(design_circuit)
    if not copies:
        return []
    fetch = _fetch()
    des = cf.load(design_circuit, fetch)
    on = {n.name: {(r, str(p)) for r, p in n.pins} for n in des.nets}
    out = []
    for c in copies:
        said = cf.parse(c["src"])
        terms = {t for t, _d, _c in said.terminals}
        rails = _power_in(c["src"].read_text().splitlines())
        lib = cf.load(c["src"], fetch)
        mine: dict[str, set] = {}
        for n in lib.nets:
            if n.name in terms or n.name in rails:
                continue
            dn = c["nets"].get(n.name)
            if dn is None:
                continue
            mine.setdefault(dn, set()).update((c["refs"].get(r, c["whole"].get(r, r)), str(p)) for r, p in n.pins)
        for dn, image in sorted(mine.items()):
            inner = sorted(b for b, d in c["nets"].items() if d == dn and b not in terms and b not in rails)
            extra = sorted(on.get(dn, set()) - image)
            if extra:
                out.append(f"block {c['name']} ({c['block']}): the design joins {' '.join(f'{r}.{p}' for r, p in extra)} "
                           f"to {dn}, the block's inner node {'/'.join(inner)}; the block has no terminal there, so its "
                           f"drawing has no port for them and the sheet joins them only by a label's luck. Give "
                           f"{c['block']} a terminal for {'/'.join(inner)}, or paste a variant of it that has one")
    return out


def pasted_benches(design_circuit: Path) -> list[tuple[str, str, list]]:
    """(copy name, library block, block_benches) for each
    pasted block that keeps a bench. svf run 3 copied the circuit
    file without what the paste carried; `sim init` carries it again."""
    from . import circuit as cf
    out = []
    for c in pasted(design_circuit):
        terms = {t for t, _d, _c in cf.parse(c["src"]).terminals}
        benches = block_benches(c["folder"] / "docs", {**c["refs"], **c["whole"]}, c["nets"], terms - set(c["nets"]))
        if benches:
            out.append((c["name"], c["block"], benches))
    return out


def restore_drawings(design_circuit: Path, layout_path: Path) -> list[str]:
    """The library block's own drawing for each pasted block that has none
    in layout.json, the way the paste carried it. A folder copied with only
    docs/ lost the svf block's drawing, and the placer redrew the carded
    block as nine islands joined by labels: the state-variable loop, the
    signal path and the BJT control path gone.
    Returns the report lines."""
    try:
        d = json.loads(layout_path.read_text()) if layout_path.exists() else {}
    except (OSError, ValueError):
        return []
    have = set((d.get("placements") or {}))
    from . import circuit as cf
    notes: list[str] = []
    refused: list[str] = []
    copies = pasted(design_circuit, refused)
    if refused:
        # said where it decides a drawing: a copy already drawn here keeps its own
        block_refs = dict(cf.parse(design_circuit).blocks)
        notes += [f"{r}; the placer draws it, not the library" for r in refused
                  if not any(x in have for x in block_refs.get(r.split(":", 1)[0], []))]
    for c in copies:
        if any(r in have for r in c["refs"].values()):
            continue                          # drawn here: the design's drawing, whatever it is
        src_lay = c["folder"] / "build" / "sch" / "layout.json"
        try:
            b = json.loads(src_lay.read_text()) if src_lay.exists() else {}
        except (OSError, ValueError):
            b = {}
        if not b.get("placements"):
            continue
        terminals = {t for t, _d, _c in cf.parse(c["src"]).terminals}
        b_power = _power_in(c["src"].read_text().splitlines())
        d_power = _power_in(design_circuit.read_text().splitlines())
        nets = c["nets"]
        b_nets = {n for n, _p in cf.parse(c["src"]).nets}
        # a block net with no pin in the design was left open (nc); a terminal
        # wired to a rail is drawn by the router, as the paste leaves it
        undrawn = {n for n in b_nets | b_power if n not in nets} | \
                  {t for t in terminals if t not in b_power and nets.get(t) in d_power}
        net_name = lambda n, nets=nets, name=c["name"]: nets.get(n, copy_net(name, n))
        refs = c["refs"]
        lines = _carry_drawing(b, c["folder"], layout_path, design_circuit, c["name"], c["block"], refs, net_name,
                               undrawn, terminals)
        notes += [f"{c['name']}: {c['block']}'s own drawing, from the library: " + "; ".join(lines)]
    return notes


def adopt_into(circ, adopted: dict, target: str | None = None) -> list[str]:
    """Each pasted part drawn with its block's own symbol where that
    differs from the filed one: `adopted` maps the design's ref to the
    block's sheet and the ref it had there. What a replay does inside a
    block (replay._adopt), carried through paste -- without it an older
    stepper block's eleven old-symbol parts drew with the filed symbols
    on the stepper board and every wire on them was off by the origin
    difference. Returns the report lines.

    An adoption holds only while the part is the one the symbol was drawn
    for: `part` in the record, else the part the sheet names. The carrier's
    SW1, repointed from the TS-1187A (pins A-D) to the GT-TC048D (pins 1-4),
    kept the TS-1187A's graphics under the new part's numbers. A swapped
    part's record is removed from `adopted`, and the note says so."""
    from .pull import adopt_symbols, derive_folds, part_names, sheet_folds, sheet_idents, sheet_symbols
    notes = []
    stale = []
    for new, a in list(adopted.items()):
        part = circ.parts.get(new)
        was = (a.get("part") or "").strip()
        if part is not None and was and was.upper() not in part_names(part):
            stale.append((new, was, part.ident, Path(a["sheet"]).name))
            del adopted[new]
    by_sheet: dict[str, dict[str, str]] = {}
    for new, a in adopted.items():
        by_sheet.setdefault(a["sheet"], {})[new] = a["ref"]
    same = {"kicad": ".kicad_sch"}.get(target or "", None)
    for sheet, refs in by_sheet.items():
        sp = Path(sheet)
        if same and sp.suffix != same:
            # a symbol read from another CAD's sheet lands in that CAD's frame:
            # the USB-C block's Type-C, cut from a .kicad_sch, moved every pin
            # when adopted into a design in another CAD. Until the frames are
            # reconciled, a block drawn in another CAD draws with the filed symbol.
            notes.append(f"{sp.name} is a {sp.suffix} sheet and this is a {target} design: the parts library's symbols draw {', '.join(sorted(refs))}"); continue
        if not sp.exists():
            sp = _in_this_library(sp)
        if not sp.exists():
            sp = _under_this_home(sp)
        if not sp.exists():
            notes.append(f"{sp.name} is gone; the parts library's symbols draw {', '.join(sorted(refs))}"); continue
        try:
            # a part the block's writer drew as another's entry turned comes
            # back as its own symbol (sheet_folds)
            try:
                from .project import project
                blk = project(sp).layout
                folds = {**derive_folds(sp, blk), **sheet_folds(sp, blk)}
            except SystemExit:
                folds = sheet_folds(sp)
            syms = sheet_symbols(sp, folds)
        except Exception as e:
            notes.append(f"{sp.name}: its own symbols could not be read ({e}); the parts library's are used"); continue
        # a record without `part`: the sheet says what it drew
        try:
            idents = sheet_idents(sp)
        except Exception:
            idents = {}
        for new, old in list(refs.items()):
            part, drawn = circ.parts.get(new), (idents.get(old) or "").strip()
            if part is None or not drawn or "part" in adopted[new]:
                continue
            if drawn.upper() in part_names(part):
                adopted[new]["part"] = drawn
            else:
                stale.append((new, drawn, part.ident, sp.name))
                del adopted[new], refs[new]
        changed = adopt_symbols(circ, {new: syms[old] for new, old in refs.items() if old in syms})
        if changed:
            notes.append(f"{len(changed)} part(s) drawn with {sp.name}'s own symbol, which differs from the filed one: " + ", ".join(sorted(changed)))
    for new, was, now, name in sorted(stale):
        notes.append(f"{new} is {now} now, not the {was} {name} drew it as: the adoption is dropped and the filed symbol draws it")
    return notes


def said_once(work: Path, notes: list[str], write: bool = True) -> list[str]:
    """The adopt notes when they differ from the ones last said, else none:
    the same 32-part line opened every svf build and edit. The
    last ones said are kept in build/sch/adopt.txt by the build of that
    design (write=True); a load compares and writes nothing (edit.load:
    it reads precedents and library sheets too, and wrote adopt.txt beside
    examples/pin-shapes/one-above-two-below.txt's layout). Nothing is ever
    written under the library, whoever asks."""
    said = work / "adopt.txt"
    lines = [f"adopt:   {n}" for n in notes]
    try:
        before = said.read_text().splitlines()
    except OSError:
        before = None
    if lines == before:
        return []
    if write and not in_library(work):
        try:
            said.write_text("".join(f"{n}\n" for n in lines))
        except OSError:
            pass
    return notes


def in_library(path: Path) -> bool:
    """Under the checkout's library/ or $TOOLS_LIBRARY: sealed products and
    the drafter's precedents, which no tool writes."""
    from .card import CHECKOUT_LIBRARY, main_library
    try:
        p = Path(path).resolve()
    except OSError:
        p = Path(path)
    for root in {CHECKOUT_LIBRARY, main_library()}:
        try:
            if p.is_relative_to(root.resolve()):
                return True
        except (OSError, ValueError):
            continue
    return False


def _under_this_home(sp: Path) -> Path:
    """A sheet recorded under another machine's home (/Users/NAME/... or
    /home/NAME/...), found at the same place under this one's. The dock's
    pulled sheet was recorded on the laptop as ~/...; on
    the Mac mini every edit drew its 25 adopted parts with the filed symbols,
    the two USB-C sockets' stacked pins a grid off their pulled ports, and
    the edit guard counted one +5V and one VBUS_OTG symbol more on every
    block move (`sch pack` needed --force)."""
    bits = sp.parts
    if len(bits) > 3 and bits[0] == "/" and bits[1] in ("Users", "home"):
        return Path.home().joinpath(*bits[3:])
    return sp


def _in_this_library(sp: Path) -> Path:
    """A block sheet recorded under another checkout's library, found in this
    one. The test board's BUCK12 and LEAK blocks were pasted from a worktree
    since removed, and every build drew their 25 parts with the filed symbols,
    saying only that the sheet 'is gone'."""
    bits = sp.parts
    for i in range(len(bits) - 2):
        if bits[i] == "library" and bits[i + 1] == "blocks":
            return LIBRARY.joinpath(*bits[i + 2:])
    return sp

