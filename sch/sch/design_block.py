# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A design a KiCad 10 design block: the sheet and the board together,
so a circuit that has been drawn and routed once can be placed again.

    NAME.kicad_blocks/                 the library, a folder KiCad's tables name
      expo-single-supply.kicad_block/  one block, a folder
        expo-single-supply.kicad_sch   the schematic fragment
        expo-single-supply.kicad_pcb   the layout fragment
        expo-single-supply.json        description, keywords, default fields

Both halves are the design's own files, copied. Nothing points back:
placing a design block copies its contents, KiCad keeps no live link,
and updating the library never reaches an instance already placed --
the same rule `sch paste` follows, arrived at from the other end.

What ties the halves is a group carrying a library link. KiCad writes
that itself when a person places the block as a group, and then `Apply
Design Block Layout` puts this board's routing onto the footprints that
schematic fragment made. None of that is scriptable: no kicad-cli verb
touches design blocks, and the schematic editor answers no IPC action.
Writing the library is the half a tool can do.

Terminals stay global labels, which is what the sheet already draws. Two
instances of one block then share a terminal's net and have to be
renamed apart by hand -- six edits for two copies. The alternative is
hierarchical labels, which scope per instance and cost more than they
save here: the block's own project stops passing ERC (a hierarchical
label in a root sheet is `pin_not_connected`, a finding worth keeping),
and the design placing it has to become a hierarchy, which sch's readers
do not follow (two in the legacy sheet, and it is flat).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# KiCad refuses these in a design block name
BAD = set('/:;\\|<>"*?')


def block_name(name: str) -> str:
    """The library block's name, which is also every file's stem inside
    it. A design folder's name, with what KiCad will not take taken out."""
    out = "".join("-" if c in BAD else c for c in name).strip()
    return re.sub(r"-{2,}", "-", out)


def strip_outline(text: str) -> tuple[str, int]:
    """A board fragment carries no board. The seed's placeholder rectangle
    would arrive in whatever design places this one and sit across it, so
    every Edge.Cuts item goes; the footprints, traces and vias stay."""
    out, dropped = [], 0
    for kind, body in _top_level(text):
        if kind.startswith("gr_") and '(layer "Edge.Cuts")' in body:
            dropped += 1
            continue
        out.append(body)
    return "".join(out), dropped


def models_to_main(text: str) -> tuple[str, int]:
    """A block's models point at the shared library, not at the project
    that made it. The board fragment names each STEP
    ${KIPRJMOD}/PARTS.3dshapes/X.step -- its own project's copy -- and
    KIPRJMOD re-resolves to whoever places the block, which has that file
    only by luck (the expo block's two passives were missing
    in the legacy sheet and its two ICs were not). ${PARTS_LIB} is KiCad's global
    path variable, set by `parts library register` to the parts repo's
    kicad/, which holds every STEP `parts get` has filed.

    Only PARTS.3dshapes is the shared library's: ${KIPRJMOD}/3d (imports from
    other EDAs), ${KIPRJMOD}/lfo.3dshapes and every other folder are
    the design's own and are left as they are (review H5).

    A block handed to someone without that library still has no bodies.
    Carrying the STEPs inside the fragment is possible -- KiCad embeds
    them, see the log -- and is an export's job, not a build's."""
    return re.subn(r"\$\{KIPRJMOD\}/PARTS\.3dshapes/", "${PARTS_LIB}/PARTS.3dshapes/", text)

def _top_level(text: str):
    """(head, source) for each child of the top (kicad_pcb ...) node, and
    the text between them, so putting the pieces back gives the file
    byte for byte. Nothing is reformatted: a board is 140 kB of someone's
    routing and a writer that pretty-prints it is a writer that can lose
    it."""
    i, n = 0, len(text)
    while i < n:
        j = text.find("\n\t(", i)
        if j < 0:
            yield "", text[i:]
            return
        p = text.index("(", j)                      # find gives the newline; the node starts at its paren
        yield "", text[i:p]
        k, depth = p, 0
        while k < n:
            if text[k] == '"':                      # a string may hold a paren
                k += 1
                while k < n and text[k] != '"':
                    k += 2 if text[k] == "\\" else 1
            elif text[k] == "(":
                depth += 1
            elif text[k] == ")":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        head = re.match(r"\(\s*([A-Za-z_0-9]+)", text[p:p + 40])
        yield (head.group(1) if head else ""), text[p:k + 1]
        i = k + 1


def metadata(card_path: Path, name: str) -> dict:
    """description, keywords and fields, from the block's card. KiCad's
    chooser searches all three, so the headline is worth having there."""
    card = {}
    if card_path.is_file():
        try:
            card = json.loads(card_path.read_text())
        except (OSError, ValueError):
            card = {}
    words = [name] + [w for w in re.split(r"[\s,]+", card.get("headline", "")) if len(w) > 3]
    if card.get("chip"):
        words.append(card["chip"])
    return {"description": card.get("headline", "") or name,
            "keywords": " ".join(dict.fromkeys(words))[:200],
            "fields": {}}


def export(sheet: Path, board: Path | None, card: Path, into: Path, name: str) -> tuple[Path, list[str]]:
    """Write the .kicad_block folder. Returns (folder, notes)."""
    name = block_name(name)
    folder = into / f"{name}.kicad_block"
    folder.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    (folder / f"{name}.kicad_sch").write_text(sheet.read_text(encoding="utf-8"), encoding="utf-8")
    notes.append(f"{name}.kicad_sch from {sheet}")
    if board is not None and board.is_file():
        text, dropped = strip_outline(board.read_text(encoding="utf-8"))
        text, remodelled = models_to_main(text)
        (folder / f"{name}.kicad_pcb").write_text(text, encoding="utf-8")
        notes.append(f"{name}.kicad_pcb from {board}" + (f", {dropped} Edge.Cuts item(s) dropped" if dropped else "")
                     + (f", {remodelled} 3D model(s) pointed at ${{PARTS_LIB}}" if remodelled else ""))
    else:
        notes.append("no board: the block places a schematic only, and Apply Design Block Layout has nothing to apply")
    (folder / f"{name}.json").write_text(json.dumps(metadata(card, name), indent=1) + "\n", encoding="utf-8")
    notes.append(f"{name}.json from {card.name if card.is_file() else 'the block name'}")
    return folder, notes
