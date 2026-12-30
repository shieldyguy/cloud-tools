# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The card: what a library block is, read off the block itself.

    sch card FOLDER                 draft it from the circuit, the parts and their pins.md; print it
    sch card FOLDER --note "..."    the card's note, kept verbatim
    sch card FOLDER --ok            the draft is ratified: the card is the block's word from here
    sch blocks                      every card under ~/tools/library/blocks, headline and envelope

A card is a headline anchored on the chip ("3.3 V LDO built around the
LP5907MFX-3.3"), the block's terminals with their captions, an
envelope read from the chip's pins.md (the datasheet's numbers, by
pin), the parts, a note, and where the drawing came from. The
tool drafts every line but the note; nothing on it is measured unless
pins.md says so. `docs/card.json` beside the circuit file is the card;
`ratified` is false until the draft is said to be right.

The note's first sentence says what the block is for and where it stops
("For a keep-alive rail under 1 mA from a vehicle's 12 V, behind
powerin-12v-testb."): `sch blocks` prints it under the headline, so it is
how the next designer picks between two blocks.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

from . import library

# the repo's own library, wherever the repo is checked out: ~/tools here,
# /home/runner/work/tools/tools on CI, where Path.home() has no tools
CHECKOUT_LIBRARY = Path(__file__).resolve().parents[2] / "library"


def main_library() -> Path:
    """Tools' library folder, which holds blocks/, pins/ and PARTS.kicad_blocks:
    $TOOLS_LIBRARY, as `parts` and `pcb` read it, else the checkout's. sch
    paste ignored it and a sandboxed block was refused while parts and pcb
    found it (board#9). The KiCad parts library (PARTS.kicad_sym,
    PARTS.pretty, PARTS.3dshapes) is not here: it is the parts repo's
    kicad/, parts_repo.kicad_dir()."""
    env = os.environ.get("TOOLS_LIBRARY")
    return Path(os.path.expanduser(env)) if env else CHECKOUT_LIBRARY


LIBRARY = main_library() / "blocks"
# the signed pin shapes are the drafter's precedents: code, never sandboxed
PINS = Path(__file__).resolve().parents[2] / "examples" / "pin-shapes"


def envelope_from_pins(part_dir: Path, pins_on_terminals: dict[str, str]) -> dict[str, str]:
    """{terminal: the Swing / Limit cell of the chip pin on it} from pins.md,
    and the datasheet line. Nothing when the part has no pins.md."""
    md = part_dir / "pins.md"
    if not md.exists():
        return {}
    out = {}
    text = md.read_text()
    ds = re.search(r"^- datasheet: (.+)$", text, re.M)
    if ds:
        out["datasheet"] = ds.group(1).strip()
    rows = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 5 and re.fullmatch(r"[A-Za-z0-9/+-]+", cells[0]) and cells[0] not in ("Pin", "-----"):
            rows[cells[0]] = cells[4]
    for term, pin in pins_on_terminals.items():
        if rows.get(pin):                         # an empty Limit cell says nothing: no "VOUT: ." line
            out[term] = rows[pin]
    return out


_PLAIN = re.compile(r"(R|C|L|FB)\d")


def anchor(circ):
    """The part the card is anchored on: the first ic, else the part the
    title names, else the first part that is no plain R, C, L or bead.
    The first part line was taken when no part was kind ic, so a circuit
    of LEDs and their resistors with the resistors listed first carried
    the resistor's number and datasheet (kt0603w, kt-0805g)."""
    parts = list(circ.parts.values())
    chips = [p for p in parts if p.kind == "ic"]
    if chips:
        return chips[0]
    title = (circ.title or "").upper()
    named = [p for p in parts if (p.comp.mpn or p.ident) and (p.comp.mpn or p.ident).upper() in title]
    if named:
        return named[0]
    return next((p for p in parts if not _PLAIN.match(p.ref)), parts[0])


def draft(pj) -> dict:
    from . import circuit as cf, cli, library
    circ = cf.load(pj.circuit, lambda l, u="": cli._fetch(l, u, with_3d=False))
    chip = anchor(circ)
    terminals = getattr(circ, "terminals", None) or {}
    pins_on = {}
    for tn in terminals:
        net = next((n for n in circ.nets if n.name == tn), None)
        if net:
            pin = next((num for ref, num in net.pins if ref == chip.ref), None)
            if pin:
                pins_on[tn] = pin
    part_dir = library.root() / (chip.comp.mpn or chip.ident).replace("/", "_")
    env = envelope_from_pins(part_dir, pins_on)
    old = json.loads(pj.card.read_text()) if pj.card.exists() else {}
    return {
        # resolved: `sch card .` from inside the block folder gives a root of
        # Path('.'), whose name is the empty string, and a card with no name is
        # a block `sch blocks` cannot print (five blocks; two before them)
        "name": pj.root.resolve().name,
        "headline": circ.title,
        "chip": chip.comp.mpn or chip.ident,
        "terminals": {tn: {"dir": d, "caption": c, "pin": pins_on.get(tn, "")} for tn, (d, c) in terminals.items()},
        "envelope": env,
        # A block whose every boundary net is a rail declares no terminals, and
        # a card that says only "none" does not say how to paste it. The rails
        # are how it joins: paste keeps each by name, or renames it (VIN=VIN_24).
        "rails": [n.name for n in circ.nets if n.power],
        "parts": [{"ref": p.ref, "part": p.comp.mpn or p.ident, "value": p.text} for p in circ.parts.values()],
        "note": old.get("note", ""),
        "source": _source(pj, old),
        "ratified": old.get("ratified", False),
    }


def _source(pj, old: dict) -> dict:
    """Where the drawing came from, read off the layout. The draft said
    "built by sch, then drawn by hand in KiCad" of every new block, and
    uart-port-ph4, placed by the verbs and never opened in an EDA, carried
    it. A pull says a sheet came back; it cannot say who drew it."""
    if old.get("source"):
        return old["source"]
    try:
        lay = json.loads(pj.layout.read_text())
    except (OSError, ValueError):
        lay = {}
    sheet = (lay.get("pulled") or {}).get("sheet")
    drawing = f"built by sch, then pulled back from {sheet}" if sheet else "built by sch and placed by its verbs; not redrawn in an EDA"
    return {"drawing": drawing, "when": datetime.now().strftime("%Y-%m-%d")}


def say(card: dict) -> str:
    """The card as one paragraph, for the chat where it is ratified."""
    env = card["envelope"]
    terms = ", ".join(f"{t} {v['dir'] or 'terminal'}" + (f" ({v['caption']})" if v["caption"] else "") for t, v in card["terminals"].items())
    rails = card.get("rails") or []
    if terms:
        head = f"Terminals: {terms}."
    elif rails:
        head = f"No terminals: it joins on the rails {', '.join(rails)}."
    else:
        head = "No terminals and no rails: nothing crosses its boundary."
    lines = [f"**{card['headline']}.** {head}"]
    for t, v in card["terminals"].items():
        if t in env:
            lines.append(f"{t}: {env[t]}.")
    if env.get("datasheet"):
        lines.append(f"Datasheet: {env['datasheet']}.")
    lines.append("Parts: " + ", ".join(f"{p['ref']} {p['part']}" + (f" {p['value']}" if p['value'] and p['value'] != p['part'] else "") for p in card["parts"]) + ".")
    if card["note"]:
        lines.append(f"note: {card['note']}")
    lines.append(f"Drawing: {card['source']['drawing']}, {card['source']['when']}. " + ("Ratified." if card["ratified"] else "Draft, not yet ratified."))
    return "\n".join(lines)


def blocks() -> list[dict]:
    return [json.loads(c.read_text()) for c in sorted(LIBRARY.glob("*/docs/card.json"))]
