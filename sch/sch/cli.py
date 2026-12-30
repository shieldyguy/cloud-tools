# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch VERB DESIGN — a schematic from a circuit file, and the circuit file from a schematic

A design is its circuit file and its layout. Every EDA file is a
rendering of those two and can be drawn again from them; no EDA owns
the design. KiCad is the default target. The circuit
file's format is `sch help-format`; the drawing rules are
sch/docs/pin-blocks.md. SHEET is the drawing, NAME.kicad_sch.

A job (a part swapped, a sim, one tile, a whole board) starts with `sch
status DESIGN`, which says what this is and the next command, and `sch
VERB --help`, a verb's manual. Every verb that writes ends with its
next: line.

The design
    status      DESIGN | --all               where it stands: the gate per tile, the stages, what is open, the next command
    adopt       DESIGN                       a folder or a foreign KiCad sheet brought into shape
    tidy        DESIGN | --all               the folder into its shape: docs/, kicad/, build/
    blocks                                   every library block's card, headline and envelope
    card        BLOCK                        a block's card: drafted from the block, then ratified
    heat        DESIGN|BLOCK [--ambient C]   each pass element's and resistor's watts from the stated volts and load, and its junction against the limit
    paste       DESIGN BLOCK IN=NET OUT=NET  a library block into the design, as a block
    header      DESIGN.txt J2 PART --signals ...   a dev-board header: pin 1 GND, pin 2 the supply, then the signals
    add         DESIGN.txt R16 PART --net NET=PIN   one part into the circuit file and the drawing, placed and wired
    pins        DESIGN [--search|--apply]    the MCU's pins by function and the nets on them; on the board, the pins that face away and the chip's best turn
    remove      SHEET REF ...                parts off the sheet, their wire stubs with them
    rename      DESIGN OLD NEW [--ref]       a net's name, or a refdes, in the circuit file, the sheet and the layout
    help-format                              the circuit file, line by line

Draw
    build       CIRCUIT.txt --for kicad      the sheet from the circuit file: placed by pin-blocks, routed, tiles into build/sch/
    rebuild     DESIGN --block NAME          one block redrawn, the rest frozen; the first move when a tile is wrong
    pack        DESIGN                       the blocks set out again in the circuit file's order on the smallest landscape page
    edit        DESIGN "move R1 2 0; map U1"   one named move; not for finding a drawing
    where       DESIGN C1 [--near U1.2]      every spot a part fits and routes, ranked; writes nothing
    gather      DESIGN REF ... --at U1.2     a group of parts at their best spots round one pin
    look        DESIGN [BLOCK|REF|X,Y,W,H]   one PNG of a window onto the drawing
    render      SHEET [-o SVG|PDF]           draw what is in the file
    live        DESIGN [--save] [--socket URL] the built sheet drawn into the open KiCad 11 editor through the API, unsaved; --save has KiCad write it

Look and sign
    review      DESIGN [TILE ...] [--fact TEXT]   the packet for the look; `--from FILE` files the answer and signs
    accept      DESIGN TILE --words "..."    the author accepts one tile as drawn, over the drafter's open answer; his words are the record
    check       SHEET [CIRCUIT.txt]          part numbers against values, unplaced parts, wires, overlaps, nets against the circuit
    rules       DESIGN [--tile NAME] [--json]  the pin-blocks rules on the built drawing: per tile, per rule, pass or fail with the evidence, and the score
    trace       SHEET [NET ...]              each net's drawn path as text
    grade       BLOCK                        is this block awesome: the four gates of docs/awesome.md

Round trip
    pull        SHEET [--live]               a sheet saved from its EDA back into the circuit file and the layout; --live reads the open KiCad 11 editor instead, saved or not, and writes nothing
    fix         SHEET --parts [--swap]       a part swapped in place, the drawing untouched
    bom         SHEET [-o NAME-bom.xlsx]     the BOM from the saved sheet
    design-block DESIGN                      the design into a KiCad design block library

A part's pictures
    symbol      PART.json                    a filed part's symbol as SVG (parts render calls this)
    footprint   PART.json                    its footprint

Set aside (callable, not the process)
    pluck, connector                         a foreign KiCad sheet taken apart: a group into a block folder, a connector rewired
"""
from __future__ import annotations

MANUAL = """
    sch build CIRCUIT.txt --for kicad [-o DIR]                  place (pin-blocks, docs/pin-blocks.md), route, write the target's SHEET beside the circuit; layout, report, review, tiles into build/sch/
    sch add DESIGN.txt R16 0603WAF1002T5E --net AUX_L=1 --net GND=2 [--block HP] [--near C15]   a part into the circuit file and the layout, placed by where, its pins routed, the sheet rebuilt with that one change
    sch add SHEET PART [--at X Y] [--ref R]        drop a library part onto an existing sheet, wired to nothing; PART is an MPN or an LCSC id
    sch remove SHEET REF [REF ...]                 take parts off an existing KiCad sheet; the wire segments on their pins go too, nothing else moves
    sch fix SHEET --parts [--only R11,R3] [--swap]   swap a part in place: each named part takes the number and value its circuit line names, and its filed ratings (a passive's voltage printed under its value), the drawing untouched, a part whose new symbol is the old one turned turned back onto its wires; --swap lets a footprint change and a new symbol carry the wires, pins matched by name (a nameless drawn pin borrows the filed part's) or by the circuit file's new numbers; without --only, every part that differs
    sch fix SHEET --parts --reseat [--only J1]     a drawn part takes its filed symbol when the pins only grew along their axes: wire ends slide with the tips, anything in the way refused by name
    sch edit DESIGN "move R1 2 0; map U1"          change placements by command, re-route, rewrite the outputs
    sch review DESIGN [TILE ...] [--fact TEXT]   the packet for the look: each open tile as `tile NAME HASH` with its pictures, then sch/docs/pin-blocks.md's Every block rules, the Templates paragraphs the tile's parts are drawn to, and one question; `--from FILE` files the answer, and only a filed answer signs
    sch where DESIGN C1 [--near U1.2 | --at X Y] [--map]   every spot C1 fits and routes, ranked; changes nothing
    sch trace SHEET [NET ...]                       each net's drawn path as text, from the file
    sch check SHEET [CIRCUIT.txt]                   part numbers against values, parts filed but not placed, the board's refdes; nets, wire ends, overlaps
    sch rules DESIGN [--tile NAME] [--json] | rules --audit [-o DIR]        docs/pin-blocks.md's rules held to build/sch/layout.json: every tile, every rule geometry decides, pass or fail with
                                                    the ref, pin and coordinates (grids), then `pin blocks: N of M rules met on K tiles`; exit 1 while one fails.
                                                    --audit: every library block's sealed drawing and a fresh build held to the rules, a report under DIR
                                                    ("12 blocks predate rail-height"), never a gate; writes nothing under library/ and says so
    sch bom SHEET [-o NAME-bom.xlsx|.csv]           the BOM from the saved sheet, one row per part number; refused while a part number lies about its value
    sch status DESIGN [--json] | --all             where it stands: gate per tile, stages, each target, open items, next command; --all over ~/tools/designs
    sch tidy DESIGN [--dry] [--hand-over] | --all  the folder into its shape: a folder per target, docs/, build/; each move printed;
                                                    a failing sheet only in build/sch handed over, marked open. Required when a verb ends `tidy: REQUIRED`;
                                                    a sheet waiting for the look stays for it (--hand-over: unsigned anyway, for hand edits)
    sch render SHEET [-o SVG|PDF]                   draw what is in the file
    sch pull SHEET        a sheet saved from its EDA: its parts and nets into the circuit file, its placements into the layout, NAME.pdf beside it
    sch pull --live DESIGN [--socket URL]           the sheet as the open pinned KiCad 11 editor has it, saved or not, read through the API door: the report of what a pull would change; nothing of the design written
    sch symbol PART.json [-o SVG]                   draw a filed part's symbol (parts render calls this)
    sch footprint PART.json [-o SVG]                draw a filed part's footprint
"""   # one entry per verb form; `sch VERB --help` prints a verb's entries (_manual). The top-level help is the table above

import argparse
import os
import re
import logging
import json
import math
import sys
from datetime import datetime
from .project import project
from pathlib import Path


def _fetch(lcsc: str, unit: str = "", with_3d: bool = True):
    """Symbols come from the parts library (library.py); nothing here
    touches the network. `unit` is the letter of a split part's unit,
    empty for the whole part."""
    from . import library
    return library.fetch(lcsc, unit)


TARGETS = {"kicad": "ready"}
SUFFIX = {"kicad": ".kicad_sch"}


def _read(path: Path, kinds: dict | None = None, circuit=None):
    """The reader for a written sheet: kicad_in.read for a .kicad_sch.

    The flag kind comes from here, not from whoever ran last:
    `place.FLAG_KIND` is a module global, and the caller gets its own
    back."""
    from . import kicad_in, place
    was = place.FLAG_KIND
    place.FLAG_KIND = "net"                     # a flag is a box, never a plain label (a hard rule)
    try:
        return kicad_in.read(path, kinds=kinds, circuit=circuit)
    finally:
        place.FLAG_KIND = was


def _sheet_path(layout, out: Path, name: str) -> Path:
    return out / f"{name}{SUFFIX[getattr(layout, 'target', 'kicad')]}"


def _staged(pj, layout) -> Path:
    """Where a build writes the sheet: inside build/sch. It moves into the
    target's folder only when the gate passes (`_promote`)."""
    st = _sheet_path(layout, pj.work, pj.name)
    target = getattr(layout, "target", "kicad")
    return st if st.exists() or not pj.sheet(target).exists() else pj.sheet(target)


TARGET_OF = {".kicad_sch": "kicad"}


def _promote(pj, staged: Path, by: str = "gate", still_open: list[str] = ()) -> list[Path]:
    """The gate passed: the sheet, with KiCad's library, tables and
    project, is copied from build/sch into
    the target's own folder. The other targets are not touched (every
    target is equally live). `by` says who promoted it, kept
    with its sha in build/sch/promoted.json (review.record_promotion):
    "gate", "tidy" handing over an unsigned sheet, or "pcb update" when
    every tile a change touched is signed."""
    import shutil
    into = pj.target_dir(TARGET_OF[staged.suffix])
    into.mkdir(parents=True, exist_ok=True)
    done = []
    for f in [staged]:
        if f.exists():
            shutil.copy2(f, into / f.name); done.append(into / f.name)
    if staged.suffix == ".kicad_sch":
        from . import parts_repo
        from .kicad_out import companions, merge_project
        # a packaged design (`pcb package`, its parts.lock says so) keeps the
        # fp-lib-table that names its own PARTS.pretty; every other one takes
        # the build's, PARTS on ${PARTS_LIB}/PARTS.pretty
        keep = {"fp-lib-table"} if parts_repo.packaged(into) and (into / "fp-lib-table").is_file() else set()
        for f in companions(staged):
            if f.name in keep:
                continue
            if f.is_dir():
                if (into / f.name).exists():
                    shutil.rmtree(into / f.name)
                shutil.copytree(f, into / f.name); done.append(into / f.name)
            elif f.suffix == ".kicad_pro" and f.exists():
                # the live project is the board's too, and carries what `pcb
                # rules` wrote there: copying the staged one over it dropped
                # the fab floors and every net class. Only the sheet's
                # own keys cross
                try:
                    patch = json.loads(f.read_text(encoding="utf-8"))
                except ValueError:
                    patch = {}
                done.append(merge_project(into / f.name, patch if isinstance(patch, dict) else {}))
            elif f.exists():
                shutil.copy2(f, into / f.name); done.append(into / f.name)
        if parts_repo.stamp(into):                 # kicad/parts.lock: the parts commit, a record
            done.append(into / "parts.lock")
    # a copy of the sheet still at the root is from before the folder took its
    # shape (or a plugin wrote it there): one live sheet per target, in its folder
    root_copy = pj.root / staged.name
    if root_copy.exists() and root_copy.resolve() != (into / staged.name).resolve():
        stale = pj.work / "stale"; stale.mkdir(parents=True, exist_ok=True)
        shutil.move(str(root_copy), str(stale / root_copy.name))
        print(f"moved the root copy of {root_copy.name} to build/sch/stale/; the live sheet is {into.name}/{staged.name}", file=sys.stderr)
    if (into / staged.name).exists():
        from . import review
        review.record_promotion(pj, into / staged.name, by, still_open)
    return done


def _pngs(pj) -> None:
    """Every tile SVG to PNG, once, after any banner is on it, and the
    whole sheet to build/sch/look.png, where a library block keeps its
    picture: a design folder had none, and svf run 4 rendered
    NAME.svg by hand to see the sheet."""
    import subprocess
    from .render import tile_rasterizer
    conv = tile_rasterizer()
    if not conv:
        return
    from .render import png_zoom
    for svg in pj.tiles.glob("*.svg"):
        z = png_zoom(svg.read_text(encoding="utf-8"))
        subprocess.run([conv, "-b", "white", "-z", f"{z:.4f}", str(svg), "-o", str(svg.with_suffix(".png"))], check=False)
    if pj.svg.exists():
        subprocess.run([conv, "-b", "white", str(pj.svg), "-o", str(pj.work / "look.png")], check=False)


def verdict(pj, fails: list[str], reasons: list[str], target: str = "kicad") -> str:
    """The last line a build prints, and the only one that says done.
    Survives `tail -1`; the file gate does not depend on anyone reading it."""
    if fails or reasons:
        why = [f.split(":", 1)[0].replace("FAIL ", "").strip() + ": " + f.split(":", 1)[1].strip() for f in fails] + reasons
        return "NOT DONE: " + "; ".join(why)
    sheet = pj.sheet(target)
    return f"DONE {sheet}" if sheet.exists() else f"NOT DONE: no {sheet.name} in {sheet.parent.name}/"


def next_line(pj) -> str:
    """The command after this one, printed just above the verdict: the
    line `sch status` ends with, decided in one place (status.next_command).
    An agent mid-task reads it without going to look."""
    from . import status
    global _SHAPE_SAID
    note = _shape_note(pj)
    _SHAPE_SAID = True                          # main prints it only for a verb that never came here
    head = f"{note}\n" if note else ""
    try:
        return head + "next: " + status.status(pj)["next"]
    except Exception as e:                      # said, not swallowed: a missing line reads as nothing to do
        return head + f"next: sch status {pj.root}   (status could not read the folder: {e})"


def _refused_tail(pj, refs) -> str:
    """The last line of a refused edit or gather: the verb that
    ranks the spots that work, then the override."""
    from .status import _tilde
    ref = next(iter(refs), None)
    if ref is None:                             # no part moved: there is no spot to rank
        return "refused: the drawing is as it was. `--force` writes it anyway."
    return f"refused: the drawing is as it was. `sch where {_tilde(pj.root)} {ref}` ranks the spots {ref} fits; `--force` writes it anyway."


def cmd_build(a) -> int:
    from . import circuit as cf, edit, place, route
    if TARGETS.get(a.target) != "ready":
        print(f"sch: --for {a.target} is {TARGETS.get(a.target, 'not a target')}; ready: "
              + ", ".join(k for k, v in TARGETS.items() if v == "ready"), file=sys.stderr)
        return 2
    place.FLAG_KIND = "net"                     # a flag is a box, never a plain label (a hard rule)
    pj = project(a.circuit)                                  # any of the design's files, or the folder
    why = _pages_refusal(pj, "build")
    if why:
        print(why, file=sys.stderr)
        return 2
    # --for is the design's target from here on: every path that reads the
    # layout (edit.load) takes it from layout.json's target
    try:
        _lj = json.loads(pj.layout.read_text()) if pj.layout.exists() else None
    except (OSError, ValueError):
        _lj = None
    if _lj is not None and _lj.get("target") != a.target:
        _was = _lj.get("target") or "unset"
        _lj["target"] = a.target
        pj.layout.write_text(json.dumps(_lj, indent=1))
        print(f"target:  {pj.layout.name} was {_was}; now {a.target}", file=sys.stderr)
    src = pj.circuit if pj.circuit.exists() else Path(a.circuit)
    out = Path(a.out) if a.out else pj.root
    name = a.name or pj.name
    from . import sync
    for sheet in (pj.sheet(a.target), pj.work / pj.sheet(a.target).name):
        changed, _ = sync.state(pj.layout, sheet, src)
        if changed and sheet.exists() and not a.force:
            print(f"{sheet} changed since the last build or pull (saved in the editor?). `sch pull {sheet.name}` brings its parts, nets "
                  f"and placements into the circuit file and layout; `--force` draws over it.", file=sys.stderr)
            return 1
    print("reading symbols...", file=sys.stderr)
    try:
        circ = cf.load(src, _fetch)
    except ValueError as e:
        print(f"{src.name}: {e}", file=sys.stderr)
        return 2
    if a.why:
        place.WHY.update(a.why.split(","))
    placer = "pin-blocks"                       # the one placer (docs/pin-blocks.md)
    placer_line = "placer:  pin-blocks"
    from . import pinblocks as place
    a.placer = placer
    out.mkdir(parents=True, exist_ok=True)
    for ref, p in circ.parts.items():
        has3d = "3D" if p.comp.model_3d and p.comp.model_3d.step_file_path else "no 3D"
        print(f"  {ref:5} {p.lcsc_id or '-':10} {p.comp.mpn}  {p.value}  [{has3d}]", file=sys.stderr)
    if not circ.plan:
        print(f"{src.name}: no plan. Before the first drawing, write the chillest way to get this done as `plan ...` lines "
              f"in the circuit file: the topology and its knobs, one paragraph. The reasoning goes in docs/how-we-got-here.md. Then build.", file=sys.stderr)
        return 2
    print(f"plan: {circ.plan}", file=sys.stderr)
    from . import replay
    lp = project(out / f"{name}.txt").layout
    if not (a.fresh and getattr(a, "redraw_pasted", False)):
        # a pasted block with no drawing here takes its library drawing, so the
        # placer draws only what has none (svf run 3)
        from .paste import restore_drawings
        for n in restore_drawings(src, lp):
            print(f"paste:   {n}", file=sys.stderr)
    adopted: dict = {}
    dropped_adoptions: set = set()
    if lp.exists():
        # pasted parts draw with their block's own symbols before anything is placed
        try:
            adopted = json.loads(lp.read_text()).get("adopted") or {}
        except (OSError, ValueError):
            adopted = {}
        if adopted:
            from .paste import adopt_into, said_once
            had = set(adopted)
            for n in said_once(lp.parent, adopt_into(circ, adopted, a.target)):
                print(f"adopt:   {n}", file=sys.stderr)
            dropped_adoptions = had - set(adopted)      # a swapped part: the keep below must not bring it back
    ok, why = replay.eligible(lp, src) if not (a.fresh or a.rewire or a.keep) else (False, "")
    if a.replay or ok:
        # a pulled layout is the drawing: written back as it is, checked, never redrawn
        if a.replay and not ok:
            print(f"replay: {why}; replaying what layout.json has", file=sys.stderr)
            why = f"replayed from {lp.name} on request"
        pulled = (json.loads(lp.read_text()).get("pulled") or {}) if lp.exists() else {}
        # the first replay after a pull carries the drafter's answers across
        # the tiles it moved nothing in (review.after_pull); a later replay,
        # or one forced with --replay, is not one
        person = ok and bool(pulled) and not pulled.get("signed")
        after_pull = ok and bool(pulled) and "moved" in pulled
        layout, notes = replay.load(lp, _fetch)
        layout.target = a.target
        pj = project(out / f"{name}.txt")
        pj.make_work()
        if _invents_refused(layout, name, "the replay", pj.root):
            return 1
        edit.save(layout, src, pj.layout)
        print(why, file=sys.stderr)
        rc = _write_outputs(layout.circuit, layout, out, name, extra=[f"replay:  {why}"] + [f"replay:  {n}" for n in notes],
                            replay=True, pulled=pulled if after_pull else None)
        if person or after_pull:
            d = json.loads(pj.layout.read_text())
            if d.get("pulled"):
                if person:
                    d["pulled"]["signed"] = datetime.now().isoformat(timespec="seconds")
                d["pulled"].pop("moved", None)          # read once, by this replay
                pj.layout.write_text(json.dumps(d, indent=1))
        return rc
    if lp.exists() and not (a.fresh or a.rewire or a.keep):
        try:
            pulled = json.loads(lp.read_text()).get("pulled")
        except (OSError, ValueError):
            pulled = None
        if pulled:
            # the drawing is a person's, pulled from their sheet: the placer would redraw it (the legacy sheet)
            print(f"{lp.name} was pulled from {pulled.get('sheet')}; the placer would redraw that sheet ({why}).\n"
                  f"Edit the sheet in its CAD tool or with sch add / sch remove, then sch pull; --fresh redraws it on purpose.", file=sys.stderr)
            return 1
        print(f"placing: {why}", file=sys.stderr)
    if a.fresh and "pasted from the library" in src.read_text(errors="replace") and not getattr(a, "redraw_pasted", False):
        # --fresh redraws every pasted block and loses its reviewed drawing
        # (stepper board); guarded by hand before this
        print(f"{src.name} has pasted blocks; --fresh would redraw them and lose their reviewed drawings.\n"
              f"  one part moved, wires kept: sch edit {out} \"move REF DX DY\"\n"
              f"  a block brought up to date: sch paste it again\n"
              f"  redraw them anyway: --fresh --redraw-pasted", file=sys.stderr)
        return 1
    if circ.blocks:
        from . import blocks
        # the blocks the keep below puts back whole are set out first, where
        # they were drawn, and the rest are shelved clear of them: shelved
        # blind, the OnBoard hub's POWER sat on its pasted core
        _kp = a.keep or (None if a.fresh else (project(out / f"{name}.txt").layout if project(out / f"{name}.txt").layout.exists() else None))
        fixed, hint = {}, {}
        if _kp:
            try:
                _old = json.loads(Path(_kp).read_text())
                fixed = blocks.kept_extents(_old, blocks.blocks_of(circ))
                hint = {n: tuple(b) for n, b in (_old.get("rebuilt_at") or {}).items()}     # sch rebuild's: where the block stood
            except (OSError, ValueError):
                fixed = {}
        layout = blocks.build(circ, place, route, search, edit, fixed=fixed, hint=hint)
    else:
        layout = search(circ, place, route)
    # the pasted parts were placed with their block's own symbols (adopt_into
    # above), so every layout this build saves has to say so, --fresh
    # included: without the map an edit reloads the filed symbols and each
    # wire on them is off by the origin difference (client test board
    # stepper: every edit anywhere left U4.4 and R26.1 bare)
    layout.adopted = adopted
    keep = a.keep or (None if a.fresh else (project(out / f"{name}.txt").layout if project(out / f"{name}.txt").layout.exists() else None))
    keep_notes: list[str] = []                  # every record the keep dropped, for the report
    old, kept_refs = None, set()                # for the drawn records (drawn.py)
    _was = project(out / f"{name}.txt")
    if (a.fresh or a.rewire) and _was.layout.exists():
        # the two flags that throw a drawing's wires away said nothing about
        # it, and one-part changes went through them for an hour
        _ws = json.loads(_was.layout.read_text()).get("wires") or []
        _n = len(_ws) if a.fresh else len([w for w in _ws if not w.get("drawn")])
        if _n:
            from .status import _tilde
            _flag, _what = ("fresh", "every placement and ") if a.fresh else ("rewire", "")
            _again = "routes every net again" if a.fresh else f"draws them again; the placer's {len(_ws) - _n} stay"
            keep_notes.append(f"keep:    --{_flag} drops {_what}{_n} kept wire(s) and {_again}; "
                              f"one part moves with its wires kept: sch edit {_tilde(_was.root)} \"move REF DX DY\"")
    if keep:
        # a netlist change keeps the drawing: old placements and pinned
        # ports for every part still in the circuit, the rest as built
        # (the default whenever a layout exists; --fresh starts over)
        print(f"keeping placements from {Path(keep)}", file=sys.stderr)
        old = json.loads(Path(keep).read_text())
        kept_refs = {r for r in layout.placements if r in (old.get("placements") or {})}
        # adopt_into's reading wins: it dropped swapped parts and recorded `part`
        layout.adopted = {r: adopted.get(r, v) for r, v in (old.get("adopted") or {}).items() if r not in dropped_adoptions}
        placed_fresh = dict(layout.placements)      # where the placer put each part, before the keep
        for ref, d in old.get("placements", {}).items():
            if ref in layout.placements:
                # `absorbed` is the adopted symbol's own turn on its block's
                # sheet; dropped here, the stepper's bypass caps drew their
                # value text over their reference on every build
                layout.placements[ref] = edit.Placement(ref, d["x"], d["y"], d.get("angle", 0.0), d.get("hflip", False), d.get("text_side", 1), d.get("texts") or None, d.get("absorbed"))
        # the spare row is the placer's reading, and a part the keep put back
        # is not in it: BUCK5's LED, drawn where its block draws it, failed
        # the build as spare on every rebuild
        layout.spare = [r for r in getattr(layout, "spare", []) if r not in old.get("placements", {})]
        # a pinned port survives only if its pin is still on that net: a part
        # that stays while its net goes (a node board's LED_HB) crashed the writer
        # a pin moved to another net keeps its drawing when everything that
        # drawing reaches moved with it (the test board's AP63203 output,
        # +5V to +3V3); it is relabelled before the filters below
        keep_notes.extend(edit.follow_moved_pins(
            old, lambda r, q: (circ.net_of(r, q).name if circ.net_of(r, q) is not None else None)))
        on_net = {(ref, num, n.name) for n in circ.nets for ref, num in n.pins}
        live = [p for p in old.get("pinned_ports", []) if (p["pin"][0], p["pin"][1], p["net"]) in on_net]
        # a drawn port far from its own pin is a record the placer's first
        # pass wrote at a spot its block no longer holds; kept, it defends
        # itself in every later build. BUCK12's and BUCK5's rail symbols sat
        # 300-500 grids from their pins across four builds
        from .model import GRID as _G
        far: list = []
        for p in live:
            if p.get("x") is None or p.get("dx") is not None or p["pin"][0] not in layout.placements:
                continue
            tx, ty = layout.pin_tip(p["pin"][0], p["pin"][1])
            # 100 grids: a flag column stands 15-40 grids out and is drawn on
            # purpose (PROG's labels, the MCU's GND); the stale ones were 265-486
            if (abs(p["x"] - tx) + abs(p["y"] - ty)) > 100 * _G:
                far.append(p)
        for p in far:
            keep_notes.append(f"keep:    {p['pin'][0]}.{p['pin'][1]}: its {p['net']} port stood "
                              f"{round((abs(p['x'] - layout.pin_tip(*p['pin'])[0]) + abs(p['y'] - layout.pin_tip(*p['pin'])[1])) / _G)} "
                              f"grids from its pin; the placer draws it again")
        live = [p for p in live if p not in far]
        # a record on a net the circuit no longer has is dropped and the
        # placer draws that pin its own way -- said out loud, because a net
        # renamed by hand in the circuit file looks exactly like this (the
        # link board's STEPPER_STEP -> STEP: paste TERMINAL=NET renames the
        # records too; a regex on the file does not)
        gone = [p for p in old.get("pinned_ports", []) if p not in live and p["pin"][0] in layout.placements
                and circ.net_of(p["pin"][0], p["pin"][1]) is not None]     # a pin that left every net needs no port
        for p in gone:
            keep_notes.append(f"keep:    {p['pin'][0]}.{p['pin'][1]}: its port was on {p['net']}, which the circuit no longer has; "
                              f"the placer draws that pin itself (a renamed net? `sch paste ... {p['net'].split('_', 1)[-1]}=NEWNAME` renames the record)")
        kept = {tuple(p["pin"]) for p in live}
        # a port the placer stood at a spot of its own rides with its part back
        # to the kept placement; a part turned or mirrored since loses it to
        # place_ports. Left where the placer put it, BUCK5's +5V symbols and
        # the OUT channels' +12V stood 300 grids from their pins.
        # .. and none on a pin the kept wires already reach: carried, the USB
        # block's clamp lines grew USB_USB_DM_C and _DP_C flags beside their
        # own wires on every build, and `unport` held only until the next
        nets = {n.name for n in circ.nets}
        old_wires = old.get("wires", [])
        # --rewire keeps the wires marked drawn -- the placer's buses and
        # runs, a paste's, a pull's -- and drops the router's. Emptied whole,
        # the placer's went too while `wired` below still suppressed the
        # ports for the pins they had reached: U1.14 bare (highside-out).
        # `wired` still counts the router's old wires: those pins are the
        # router's to draw again, and a placer flag on one pins it to the flag
        built_wires = list(getattr(layout, "kept_wires", None) or [])
        layout.kept_wires, joined_away = edit.keep_wires(old_wires, nets, drawn_only=a.rewire)
        # ... and the wires this build's placer drew for parts the old layout
        # never had: pin-blocks' ground bus is one of them, and replaced by the
        # old list it was gone and the router gave each ground pin its own
        # symbol (the ESP32-S3 block's GND 41 beside GND 40)
        still = _still_as_placed(circ, old, placed_fresh, layout)
        layout.kept_wires += edit.placer_wires_for(built_wires, set(old.get("placements") or {}),
                                                   base=len(layout.kept_wires), still=still,
                                                   kept=list(layout.kept_wires))
        wired = edit.wired_pins(old_wires, nets)
        # a wire on a stacked pad reaches its stack's drawn pin (sch/pinstack.py): a pull
        # names the TPS63020's L1 tip 9, the placer flags the drawn 8, and kept, that
        # flag stood beside the coil's own wire in every design the block was pasted into
        from . import pinstack
        _one = pinstack.folder(circ)
        wired |= {_one(p) for p in wired}
        placer_ports = []
        for pin, po in getattr(layout, "pinned", []):
            if pin in kept or tuple(pin) in wired:
                continue
            was, now = placed_fresh.get(pin[0]), layout.placements.get(pin[0])
            if was is not None and now is not None and (was.x, was.y, was.angle, was.hflip) != (now.x, now.y, now.angle, now.hflip):
                if abs(was.angle - now.angle) > 1e-9 or was.hflip != now.hflip:
                    continue
                if getattr(po, "x", None) is not None and getattr(po, "y", None) is not None:
                    po.x, po.y = round(po.x + now.x - was.x, 4), round(po.y + now.y - was.y, 4)
            placer_ports.append((pin, po))
        layout.pinned = [(tuple(p["pin"]), edit._pinned_port(p, layout, pulled=bool(old.get("pulled")))) for p in live] \
            + placer_ports
        if old.get("sheet_offset") is not None:
            layout.sheet_offset = tuple(old["sheet_offset"])
        # the page the kept drawing stands on, as its last writer (sch pack's
        # lay_page, or the writer itself) set it. Left out, the writer fitted a
        # page afresh round its own looser estimate of the drawing, ten grids
        # of margin round it, and a build after `sch pack --figures` put the
        # dock mini back on A1, every block 440 grids along. The writer still
        # fits again a page the drawing has left (kicad_out.sheet_frame)
        if old.get("kicad_frame") and getattr(layout, "target", "kicad") == "kicad" \
                and os.environ.get("SCH_KEEP_FRAME", "1") != "0":
            kf = old["kicad_frame"]
            layout.kicad_frame = (kf[0], kf[1], tuple(kf[2]))
        if joined_away and not a.rewire:
            keep_notes.append(f"keep:    {joined_away} wire(s) joined a wire on a net the circuit no longer has; the router redraws them")
        # the pinned-port filter above explains itself; this one did not, and a
        # wire is the half that usually carries a pasted block's connection. A
        # drawing on a net the circuit no longer has is dropped, the router has
        # to redraw it on a sheet already full, and when it cannot the pin is
        # simply bare with nothing said (J1.A5 on USB_CC1 -> CC1).
        if not a.rewire:
            stale: dict[str, int] = {}
            for w in old_wires:
                n = w.get("net")
                if n is not None and n not in nets:
                    stale[n] = stale.get(n, 0) + 1
            for n, count in sorted(stale.items()):
                keep_notes.append(f"keep:    {count} wire(s) drawn on {n}, which the circuit no longer has; the router redraws "
                                  f"that net (a renamed net? `sch paste ... {n.split('_', 1)[-1]}=NEWNAME` renames the drawing)")
        # the placer laid out every part fresh and the kept placements were
        # then restored over that, so a part with no kept placement sat where
        # the placer had put it against a different picture: the stepper
        # link board's LED resistor landed on the USB block's USB_DM label and its
        # VBUS wire. On a drawn sheet the new parts are placed last,
        # each around a kept net-mate, on the map the kept drawing makes.
        fresh = [r for r in layout.placements if r not in (old.get("placements") or {})]
        # ... but a part whose whole block is new was placed with its block,
        # and its block was set out clear of the kept ones (blocks.arrange,
        # fixed): moved one by one to a net-mate, the OnBoard hub's LED and
        # sensor blocks were spread 300 mm across the pasted core
        _olds = set(old.get("placements") or {})
        _new_block = {r for refs in (getattr(circ, "blocks", None) or {}).values()
                      if not any(x in _olds for x in refs) for r in refs}
        fresh = [r for r in fresh if r not in _new_block]
        if fresh and old.get("placements") and edit.is_drawn(layout):
            from . import where as _where
            edit.reclaim(layout); edit.finish(layout)
            settled = set(old.get("placements") or {})
            # a `series-hang` line's chain stands in its pin's column as one
            # piece; placed part by part, each went wherever `where` found room
            stood = _stand_series_hangs(circ, layout, fresh, settled)
            settled |= stood
            fresh = [x for x in fresh if x not in stood]
            together = _placed_together(circ, layout, fresh, still)
            for ref in fresh:
                # a mate on a signal net first, a rail last: the LED went beside
                # the Type-C because GND was the first net that had a kept part
                near = None
                # a part a `draw` line draws from a pin is placed at that pin: by its first
                # net-mate opa2277-load-cell's `draw R1 series-between U1B.7` stood R1 at U1A.2
                from .templates import draw_rules as _draw_rules
                _said = _draw_rules(circ).get(ref)
                if _said is not None and _said[1] is not None and _said[1][0] in settled and not _said[2]:
                    near = tuple(_said[1])
                for n in ([] if near else sorted((n for n in circ.nets if any(r == ref for r, _ in n.pins)), key=lambda n: n.power)):
                    mate = next(((r, q) for r, q in n.pins if r != ref and r in settled), None)
                    if mate:
                        near = mate; break
                # the placer drew this part against its net-mate; carried by the
                # mate's move from the placer's spot to its kept one, it keeps
                # the shape the placer gave it (a bypass cap standing on its
                # pin). where searches from there, and from the mate when that
                # spot is taken (thermo's rebuild of one cap)
                pl = layout.placements[ref]
                if ref in together:
                    # every part it meets stands where this build's placer put them, its
                    # wires to them taken with it: the placer's spot is the drawing
                    # `build --fresh` makes (tps563206-simplified's C2 on a rebuild)
                    print(f"place:   {ref} where the placer drew it: what it meets stands as the placer drew it", file=sys.stderr)
                    settled.add(ref)
                    continue
                carried = None
                if near and near[0] in placed_fresh:
                    fm, km = placed_fresh[near[0]], layout.placements[near[0]]
                    if abs(fm.angle - km.angle) < 1e-9 and fm.hflip == km.hflip:
                        carried = (round(pl.x + km.x - fm.x, 4), round(pl.y + km.y - fm.y, 4))
                best = None
                try:
                    if carried:
                        spots, _n = _where.where(layout, ref, near, radius=2, limit=24, at=carried)
                        best = next((sp for sp in spots if sp.bare == 0 and not sp.short and not sp.hits), None)
                    if best is None:
                        spots, _n = _where.where(layout, ref, near, radius=8, limit=24)
                        best = next((sp for sp in spots if sp.bare >= 0), None)
                except Exception as e:
                    print(f"place:   {ref}: where failed ({e}); left where the placer put it", file=sys.stderr); continue
                if best is None:
                    print(f"place:   {ref}: no spot fits near {near[0] + '.' + near[1] if near else 'its own place'}; left where the placer put it", file=sys.stderr); continue
                layout.placements[ref] = edit.Placement(ref, best.x, best.y, math.radians(best.angle), pl.hflip if abs(math.radians(best.angle) - pl.angle) < 1e-9 else False, pl.text_side)
                # its ports go with it: drawn for the placer's spot, they stayed
                # there and both of thermo's C1 pins read bare
                moved = layout.placements[ref]
                same = abs(moved.angle - pl.angle) < 1e-9 and moved.hflip == pl.hflip
                keep_pinned = []
                for pin, po in layout.pinned:
                    if pin[0] == ref:
                        if not same or getattr(po, "x", None) is None:
                            continue
                        po.x, po.y = round(po.x + moved.x - pl.x, 4), round(po.y + moved.y - pl.y, 4)
                    keep_pinned.append((pin, po))
                layout.pinned = keep_pinned
                print(f"place:   {ref} at ({best.x:g}, {best.y:g}) {best.angle} deg, near {near[0] + '.' + near[1] if near else 'its own place'}, on the drawn map", file=sys.stderr)
                settled.add(ref)                    # the next new part may sit by this one
                edit.reclaim(layout); edit.finish(layout)
        edit.reclaim(layout)
        edit.finish(layout)
    elif os.environ.get("SCH_FRESH_SERIES_HANG", "1") != "0":
        # a drawing with nothing kept stands a `series-hang` chain the way a
        # rebuild over it does, in the first column that adds no finding: the
        # circuit file is the drawing's source, and `build --fresh` laid
        # lm324-noninverting-dc's R1 past the flags while `rebuild --block`
        # stood it under the pin's junction (the drafter's ask, signed)
        if _stand_series_hangs(circ, layout, list(layout.placements), set(layout.placements), "left where the placer stood it"):
            edit.reclaim(layout)
            edit.finish(layout)
    layout.target = a.target
    # A line nobody acts on looks exactly like an answer (prog-stdc14's
    # `column`), so the build says what each of these does.
    # `column` and `group` were the orbit placer's arrangement verbs, written
    # to coax it into a shape pin-blocks draws by rule: ch32's `column BOOT
    # after U1.27 R3 SW1` re-laid a chain the builder had already stood in
    # one column, R3 flat under SW1. Predicates (face, clear...) hold.
    skipped = [r for r in (getattr(circ, "rules", None) or []) if r.verb in ("column", "group")]
    for r in skipped:
        # a `column` line is still the router's: its parts are wired first,
        # as the trunk the rest tees onto (route._column_pins). "not applied"
        # said the line did nothing
        what = "moves nothing; the router wires its parts to each other first" if r.verb == "column" else "not applied"
        print(f"placer:  pin-blocks draws its own columns; `{r.verb} {r.name}` (line {r.lineno}) {what}", file=sys.stderr)
    pj = project(out / f"{name}.txt")
    pj.make_work()
    from . import drawn
    layout.drawn = drawn.after_build(old, getattr(layout, "blocks", None) or circ.blocks, layout.placements, kept_refs,
                                     placer, "fresh" if a.fresh else "build", rebuilt=getattr(a, "rebuilt", None))
    layout.draw_lines = drawn.draw_lines_after_build(old, circ, kept_refs)
    if kept_refs:
        placer_line += f"; {len(kept_refs)} of {len(layout.placements)} part(s) kept from {Path(keep).name}"
        # a placer change shows only on a fresh draw: a drafter rebuilt with the
        # kept parts and read the old drawing as the fix not working (aqh2223)
        if not getattr(a, "rebuilt", None):
            kept_blocks = sorted({b for b, refs in (getattr(layout, "blocks", None) or circ.blocks).items()
                                  if any(r in kept_refs for r in refs)})
            placer_line += (" (drawn as they stood; the placer draws a block afresh on `sch rebuild --block "
                            + (kept_blocks[0] if len(kept_blocks) == 1 else "NAME") + "`)")
    if _invents_refused(layout, name, "the rebuild" if getattr(a, "rebuilt", None) else "the build", pj.root):
        return 1
    edit.save(layout, src, pj.layout)
    for _n in keep_notes:                       # still said on the terminal, and now also kept
        print(_n, file=sys.stderr)
    rc = _write_outputs(circ, layout, out, name, extra=keep_notes, placer=placer_line)
    _save_frame(layout, pj.layout)
    return rc


REFUSED_WRITE = False      # set by _invents_refused: the write it guarded saved nothing (rebuild puts its layout back)


def _invents_refused(layout, name: str, verb: str, design: Path | str = "") -> bool:
    """A drawing never changes the netlist (connectivity.py has the why,
    faders-b): before a verb saves layout.json and writes the sheet,
    the sheet it would write is read back the way KiCad reads it, and a
    pin on a net the circuit file does not give it refuses the write.
    No --force: the circuit file is the netlist, and a connection is made
    there. True when refused, with the refusal printed."""
    global REFUSED_WRITE
    from . import connectivity
    try:
        bad = connectivity.refusals(layout, name)
    except Exception as e:                       # a guard that cannot read says so; the build's own checks still run
        print(f"guard:   the sheet {verb} would write could not be read for its netlist ({e}); not checked", file=sys.stderr)
        return False
    if not bad:
        return False
    REFUSED_WRITE = True
    design = Path(design).resolve() if design else name
    print(f"refused: {verb} would change the netlist, so nothing was written (not the sheet, not layout.json). "
          f"A drawing never makes a connection; the circuit file does:", file=sys.stderr)
    for b in bad:
        print(f"  {b}", file=sys.stderr)
    print(f"next: move what touches the pin (sch edit {design} \"move REF DX DY\"), or give the net another pin "
          f"(sch pins {design} --search); the drawing is as it was", file=sys.stderr)
    return True


def _save_frame(layout, layout_path: Path) -> None:
    """The KiCad writer chooses the page and frame as it writes, after
    layout.json was saved; a pull needs them (the LDO block: "no
    kicad_frame ... sch build writes the frame" right after a build)."""
    fr = getattr(layout, "kicad_frame", None)
    if not fr or not layout_path.exists():
        return
    data = json.loads(layout_path.read_text())
    now = [fr[0], fr[1], list(fr[2])]
    # written when it changed too: a frame the writer refit because the
    # drawing left its page (the test board's repack) was never saved,
    # so the next build loaded the old page and drew off it again
    if data.get("kicad_frame") != now:
        data["kicad_frame"] = now
        layout_path.write_text(json.dumps(data, indent=1))


SLACK_STEPS = 1     # pin blocks takes no room or order: one placement (the orbit placer tried 4 x 4)
ORDERS = 1


def search(circ, place, route):
    from . import edit
    """One search over room and order, scored by what the router leaves
    bare, then what the placer left in the spare row, then spread. The
    first clean layout wins; otherwise the best. The score is typed data
    from the layout, never the text of a warning."""
    best = None
    for slack in range(SLACK_STEPS):
        before = best[0][2] if best else None
        for order in range(ORDERS):
            cand = place.place(circ, slack=slack, order=order)
            # where the placer's drawing lands one net on another (the guard
            # would refuse it), those wires come off and the router draws them
            from . import landings
            redrawn = landings.mend(cand)
            edit.settle(cand)
            # a pin's tip on another net's run the writer steps the run round; where
            # the sheet it writes still joins or drops something, those runs too
            if landings.probe(cand):
                alt = place.place(circ, slack=slack, order=order)
                more = landings.mend(alt, tips=True)
                if more != redrawn:
                    edit.settle(alt)
                    if (landings.probe(alt), len(alt.bare)) < (landings.probe(cand), len(cand.bare)):
                        cand, redrawn = alt, more
            if redrawn:
                cand.warnings.append(f"placer: {len(redrawn)} wire(s) landed on another net's wire, tip or port "
                                     f"({', '.join(sorted({k[0] for k in redrawn}))}); the router drew them again")
            spread = sum(abs(pl.x) + abs(pl.y) for pl in cand.placements.values())
            from .score import _crossings
            crossings = _crossings([(w.net, w.points) for w in cand.wires])
            score = (len(cand.bare), len(cand.spare), crossings, spread)
            if best is None or score < best[0]:
                best = (score, slack, order, cand)
            if score[:3] == (0, 0, 0):
                break
        if best[0][:3] == (0, 0, 0):
            break
        # past a layout with nothing bare or spare, another step of room is
        # tried only while the last one cut crossings: a sheet that cannot
        # reach zero stops at the first step that did not help instead of
        # running every combination for nothing
        if before is not None and best[0][:2] == (0, 0) and best[0][2] >= before:
            break
    score, slack, order, layout = best
    if slack or order:
        layout.warnings.append(f"placed with {slack} step(s) of extra room, order {order}")
    if getattr(layout, "as_drawing", False):
        # `room` lines: the gap past a part set on the finished drawing, whichever
        # placer drew it (room.py)
        from . import room
        layout.warnings += room.apply(layout)
    return layout


def _forget_texts(path: Path, refs: list[str]) -> None:
    """The remembered Reference, Value and Voltage spots of these parts off
    layout.json: the writer found them on top of each other and used the
    placer's, and kept they were found and said again on every build."""
    d = json.loads(path.read_text())
    for ref in refs:
        pl = (d.get("placements") or {}).get(ref)
        if pl and pl.get("texts"):
            pl["texts"] = {k: v for k, v in pl["texts"].items() if k not in ("Reference", "Value", "Voltage")}
            if not pl["texts"]:
                del pl["texts"]                  # as edit.save writes a part with none
    path.write_text(json.dumps(d, indent=1))


def _write_outputs(circ, layout, out: Path, name: str, extra: list[str] = (), dry: bool = False, replay: bool = False, probe: bool = False,
                   pulled: dict | None = None, placer: str = "", dry_refused: int = 0) -> int:
    """The sheet, then everything derived from reading it back: report,
    sheet SVG, tiles, score. Shared by build and edit; `dry` prints the
    findings and names nothing to look at (the files are about to go).
    `replay`: the drawing was pulled from a sheet; a failing check leaves
    the sheet in the folder where they saved it. `pulled` (layout.json's
    record of the pull) is set on the first replay after a pull: a signed
    tile the pull moved nothing in keeps its answer, one where it moved
    something reopens and says what (review.after_pull). The gate is asked of
    every write (a pulled design skipped it forever, so an agent's
    edit on top of a person's drawing was never looked at)."""
    from . import geom, kicad_out, kicad_cli, render, scene, check, score
    pj = project(out / f"{name}.txt")
    pj.make_work()
    # the sheet is staged in build/sch and read back from there; it reaches
    # the design folder only through the gate at the end of this function
    dch = _sheet_path(layout, pj.work if not dry else out, name)
    layout.texts_dropped = []
    kicad_out.write(layout, dch)
    if layout.texts_dropped and not dry and pj.layout.exists():
        _forget_texts(pj.layout, layout.texts_dropped)
    # and off the layout in hand, so this build's tiles are windowed on the
    # markings it wrote, as the replay after it is: thermo's J5 value, read
    # back by a pull and dropped here, widened the TC tile from 940 to 1082 px
    # on the build after the pull and not on the next one. A dry
    # write (edit's trial, the guard's probe) leaves them for the real one to say
    for ref in (layout.texts_dropped if not dry else []):
        pl = layout.placements.get(ref)
        if pl is not None and getattr(pl, "texts", None):
            pl.texts = {k: v for k, v in pl.texts.items() if k not in ("Reference", "Value", "Voltage")} or None
    lib_note = []
    kicad_lines: list[str] = []
    if dch.suffix == ".kicad_sch" and not dry:
        try:
            for g in kicad_out.write_library(layout, dch):
                kicad_lines.append(f"kicad:   {g}")
        except Exception as e:
            lib_note = [f"FAIL lib:   PARTS.kicad_sym and the library tables not written ({e}); Update PCB will find no footprints"]
    if dch.suffix == ".kicad_sch" and not probe:
        # a guard's probe reads the sheet with sch's own readers and throws the report away:
        # KiCad's answer is asked on the real write
        # KiCad's own ERC and netlist on the file: a second opinion that
        # shares no code with the writer. Errors fail the build; warnings
        # are report lines; no kicad-cli is a report line too.
        viol, why = kicad_cli.erc(dch)
        if why:
            kicad_lines.append(f"kicad:   {why}")
        for sev, typ, txt in viol:
            if sev == "error" and typ == "pin_not_driven":
                term = _terminal_of(circ, txt)
                if term is not None:
                    # what drives it is whatever places this drawing: the reason
                    # `power_pin_not_driven` is a warning already (the USB block's
                    # clamp outputs), said per finding instead of per sheet, so an input
                    # on no terminal is still an error. KiCad cannot see a `flag` line.
                    sev, txt = "warning", f"{txt}; {term} is this sheet's own terminal, driven by what places it"
                else:
                    od = _open_drain_on(circ, txt)
                    if od is not None:
                        # KiCad counts no open-collector or open-emitter pin as a driver, so the
                        # maker's open-drain power-good into the next converter's enable (which
                        # holds its own pull-up) failed every build of tps54240-sequential-startup
                        sev, txt = "warning", (f"{txt}; {od} on its net is an open-drain output, which drives it "
                                               f"through the input's own pull-up or the design's")
            if sev == "error" and typ == "pin_to_pin":
                jn = _joined_on(circ, txt)
                if jn is not None:
                    # the maker's join: an opto's VO pins 6 and 7, a bridge's paralleled
                    # outputs, two SDO taking turns on MISO. KiCad cannot tell one from a
                    # short; the circuit file says which, and two outputs on a net it
                    # names nothing of are still the error
                    sev, txt = "warning", f"{txt}; {jn} is joined on purpose (`joined {jn}`)"
            if sev == "error" and typ == "pin_not_connected":
                st = _stack_on_no_net(circ, txt)
                if st is not None:
                    # the drawing cannot mark it: an X on a node of more than
                    # one pin reads as a connection. The circuit's own line
                    # above says which stack and what to do about it
                    sev, txt = "warning", (f"{txt}; {st[0]}.{'/'.join(st[1])} is one drawn pin over "
                                           f"{len(st[1])} pads and is on no net, so it carries no no-connect mark")
            (lib_note if sev == "error" else kicad_lines).append(f"{'FAIL erc:   ' if sev == 'error' else 'erc:     '}{typ}: {txt}")
        knets, why = kicad_cli.netlist(dch, circ)
        if why:
            kicad_lines.append(f"kicad:   {why}")
        elif knets is not None:
            lib_note += [f"FAIL kicad: {e}" for e in check.compare_nets(knets, circ)]
            if not any(l.startswith("FAIL kicad") for l in lib_note):
                kicad_lines.append(f"kicad:   ERC {len(viol)} findings, netlist agrees with the circuit on {len(knets)} nets")
    sc, nets, wire_errs = _read(dch, kinds={ref: p.kind for ref, p in circ.parts.items()}, circuit=circ)
    # FAIL lines are what the build exits 1 on: the file is written so
    # `sch edit` can fix it, but nobody should mistake it for finished
    fails, report_only = [], []
    fails += [f"FAIL bare:  {ref}.{pin} has neither a wire nor a port" for ref, pin in layout.bare]
    fails += [f"FAIL spare: {ref} found no slot; it sits in the spare row" for ref in layout.spare]
    fails += [f"FAIL nets:  {e}" for e in check.compare_nets(nets, circ)]
    fails += [f"FAIL parts: {e}" for e in circ.wrong_parts]      # the number is what gets ordered
    fails += [f"FAIL wires: {e}" for e in wire_errs]
    # a design net on a pasted block's inner node: the block's contract is its terminals
    # (the dock-mini-battery's VBUS_F and CC2 reached past them, and the sheet split both)
    try:
        from .paste import reached_past
        fails += [f"FAIL paste: {e}" for e in (reached_past(pj.circuit) if pj.circuit.exists() else [])]
    except (Exception, SystemExit) as e:
        report_only.append(f"paste:   the pasted blocks' terminals were not checked ({e})")
    # the look of a replay is the person's: an overlap is told, not failed.
    # So is a pasted block's -- its ports and wires are a sheet's, placed as
    # drawn (edit._pin_port), and the placer's own work never overlaps by
    # construction, so what invariant finds on such a sheet is the drawing's
    drawn = replay or bool(getattr(layout, "pulled", None)) or any(getattr(po, "drawn", False) for _p, po in getattr(layout, "pinned", []))
    (report_only if drawn else fails).extend(f"{'claims: ' if drawn else 'FAIL claims: '}{c}" for c in check.invariant(sc))
    # A rail drawn as anything but its symbol is refused on every sheet,
    # whoever drew it (power and ground are always power port
    # symbols, real deal stuff). This used to exempt a pulled or pasted
    # drawing, on the rule that such a sheet keeps the form it was drawn in
    # -- which exempted every plucked library block, and those are the sheets
    # a paste reads the power line from.
    fails += [f"FAIL ports: {e}" for e in check.boxed_rails(sc, circ)]
    fails += [f"FAIL flags: {e}" for e in check.terminals_drawn(sc, circ)]
    fails += [f"FAIL ports: {e}" for e in check.plain_labels(sc, circ)]
    # Orientation is never something a person meant, on any sheet, so this one
    # has no exemption at all: read off which side of its pin the body is
    # drawn, not off a stored angle.
    fails += [f"FAIL rails: {e}" for e in check.rail_orientation(sc, circ)]
    # a connector without a ground pin is unusable on a bench
    hdr_fail, hdr_warn = check.header_findings(circ)
    fails += [f"FAIL header: {e}" for e in hdr_fail]
    report_only += [f"header:  {e}" for e in hdr_warn]
    # The placement vocabulary: findings, never FAILs. A predicate becomes
    # a FAIL when it is silent on the reference sheets and the placer
    # asserts it (docs/vocabulary.md).
    # a face line the placer could not draw is said once, by the placer, with why
    spoken = {w.split()[1] for w in layout.warnings if w.startswith("face:")}
    report_only += [f"vocab:   {e}" for e in check.vocabulary(sc, circ)
                    if not (e.startswith("face: ") and e.split()[1] in spoken)]
    if dch.suffix == ".kicad_sch":
        from . import kicad_in
        fails += [f"FAIL lcsc:  {e}" for e in kicad_in.lcsc_findings(dch, circ)]     # the id ordered is the filed one
    fails += lib_note
    # a position the library has no part for (a NOPART- part): said first, on every build,
    # so a pasted block with a gap in it is never mistaken for one that is ready to order
    no_part = [f"NO PART: {ref} ({(p.value or '').replace('NO PART', '').strip() or p.comp.mpn}): the parts library has no part "
               f"for this position; it is drawn, and still to pick"
               for ref, p in circ.parts.items() if (p.comp.mpn or p.ident or "").upper().startswith("NOPART-")]
    report = no_part + fails + list(extra) + kicad_lines + report_only
    report += [f"circuit: {w}" for w in circ.warnings]
    report += [f"lcsc:    {ref}: {p.comp.mpn or p.ident} has no LCSC id filed; the sheet's LCSC field and the BOM's id are empty"
               for ref, p in circ.parts.items() if not p.lcsc_id]
    report += [f"3d:      {ref} has no 3D model in the parts library" for ref, p in circ.parts.items()
               if not (p.comp.model_3d and p.comp.model_3d.step_file_path)]
    report += [f"placer:  {w}" for w in layout.warnings if not w.startswith("draw:")]
    # the placer's reading of every passive: its template, the pin it
    # serves and the series parts between; `from no pin` is the line to
    # answer in the circuit file (put pin blocks into categories)
    report += [f"draw:    {w[6:]}" for w in list(layout.warnings) + list(getattr(layout, "readings", []))
               if w.startswith("draw:")]
    report += [f"overlap: {c}" for c in scene.collisions(sc)]
    # the sheet is the count, on a build as on a read: the router's own
    # tally (route._symbol_or_join) counts a chip's second ground pin
    # joining its first, which is a bus and no cost
    report += score.lines(score.score(sc, {n.name for n in circ.nets if n.power}))
    from . import review
    was_fresh = review.fresh(pj) if pulled and pj.review.exists() else set()
    # each tile as it stood, so an answer for a picture this build only
    # reprints follows it (review.carry_print)
    printed = {} if probe or not pj.tiles.is_dir() else {f.stem: f.read_text() for f in pj.tiles.glob("*.svg")}
    blank = [] if probe else _tiles(sc, out, name, report, claims=layout.claims, layout=layout) + _block_tiles(sc, layout, out, name)
    if dch.suffix == ".kicad_sch" and not dry and os.environ.get("SCH_NO_KICAD_TILES") != "1":
        # the same windows cut from KiCad's own drawing: what the editor shows, for the look
        # (a whole KiCad per sheet; SCH_NO_KICAD_TILES=1 turns them off)
        try:
            kicad_cli.block_tiles(dch, layout, pj.tiles)
        except Exception as e:
            kicad_lines.append(f"kicad:   no KiCad tiles ({e})")
    tile_fails = [] if replay else [f"FAIL tile:  {t} has no ink; the window shows nothing" for t in blank]
    fails += tile_fails
    report = tile_fails + report
    if placer:                                  # which placer ran, after the FAILs: told, not a finding
        at = next((i for i, l in enumerate(report) if not l.startswith("FAIL")), len(report))
        report.insert(at, placer)
    pj.svg.write_text(render.to_svg(sc, fails, page=_page_of_sheet(dch)))     # the sheet carries only what fails; the report is a file
    pj.report.write_text("\n".join(report) + ("\n" if report else ""))
    print("\n".join(report))
    # the lines go to stdout and the count to stderr: flushed first, so a
    # piped build prints the count after its lines, not before them, and
    # the count says which lines it counts (block2#7, board2#22)
    sys.stdout.flush()
    findings = len(report) - 1 - bool(placer)   # the score line is not a finding, nor the placer's name
    if findings:
        print(f"{findings} findings: the report lines above but the score" + (" and the placer's name" if placer else "")
              + (f", {len(fails)} failing" if fails else "") + f"; kept in {os.path.relpath(pj.report, pj.root)}", file=sys.stderr)
    else:
        print("clean: nets match and connect, wire ends on pins, no overlaps", file=sys.stderr)
    if dry:
        print("dry: nothing written", file=sys.stderr)
        if fails:
            print(verdict(pj, fails, [], layout.target))
        elif dry_refused:
            # the edit's guard refuses it: "would pass" here, then the refusal under it, read as a
            # pass that the real edit then refused (mcp6567-test-circuit, tlv7041-quadrature-encoder)
            print(f"DRY: the checks pass, but the edit would be refused: {dry_refused} finding(s), below")
        else:
            print("DRY: would pass the checks; the look is still owed")
        return 1 if (fails or dry_refused) else 0
    from . import review, sync
    reprinted = review.carry_print(pj, printed)
    if reprinted:
        print(f"reprint: {len(reprinted)} tile(s) drawn as they were, printed a digit apart, keep the drafter's answer: "
              f"{', '.join(reprinted)}", file=sys.stderr)
    own_kept = review.carry_own(pj)
    if own_kept:
        print(f"kept:    {len(own_kept)} tile(s) whose own parts, ports and wires are as they were looked at keep the drafter's answer: "
              f"{', '.join(own_kept)}", file=sys.stderr)
    review.write_template(pj)
    if pulled:
        carried, reopened = review.after_pull(pj, was_fresh, pulled)
        if carried:
            print(f"replay:  {len(carried)} signed tile(s) the pull moved nothing in keep the drafter's answer: {', '.join(carried)}", file=sys.stderr)
        for t, what in reopened.items():
            print(f"replay:  {t} reopened: the pull moved {', '.join(what)}; the drafter looks again", file=sys.stderr)
    # The gate. The report says legal; only a look says good; and nothing
    # is handed over until both hold (review.py has the why).
    reasons = review.gate(pj)
    if not fails and not reasons:
        for f in pj.tiles.glob("*.svg"):
            f.write_text(render.unstamp(f.read_text()))
        pj.svg.write_text(render.unstamp(pj.svg.read_text()))
        _pngs(pj)
        _pdf_and_bom(circ, pj)
        for f in _promote(pj, dch):
            print(f"wrote {f}", file=sys.stderr)
        from .tidy import MARK
        if (pj.work / MARK).exists():
            (pj.work / MARK).unlink()
            print(f"the sheet tidy handed over has passed the gate; build/sch/{MARK} removed", file=sys.stderr)
        print(f"wrote {pj.svg}", file=sys.stderr)
    else:
        # the drawing tells on itself: every render wears the banner until
        # the gate passes, and no approved-but-outdated deliverable stays out
        by_tile = {t: f"{st}: {d}" for t, st, d in review.state(pj)}
        for f in pj.tiles.glob("*.svg"):
            f.write_text(render.stamp(f.read_text(), "NOT REVIEWED — " + by_tile.get(f.stem, "unanswered")))
        pj.svg.write_text(render.stamp(pj.svg.read_text(), ("NOT DONE — " + "; ".join((fails + reasons)[:3]))[:140]))
        _pngs(pj)
        if replay:
            print(f"replay failed its checks; {dch.name} in the folder is as you saved it, the staged copy carries the report", file=sys.stderr)
        if pj.sheet(layout.target).exists() and pj.sheet(layout.target).resolve() != dch.resolve():
            print(f"{pj.sheet(layout.target)} stays as last promoted; status shows it is older than this build", file=sys.stderr)
        print(f"staged {dch}\nwrote {pj.svg}", file=sys.stderr)
        print(f"\nopen until the drafter looks: {review.call(pj.root)}", file=sys.stderr)
        for t, st, d in review.state(pj):
            if st != "fresh":
                print(f"  build/sch/tiles/{t}.png   {st}: {d}", file=sys.stderr)
    sync.record(pj.layout, dch, pj.circuit)          # the sheet and the circuit agree at this moment
    print(next_line(pj))
    print(verdict(pj, fails, reasons, layout.target))
    return 1 if (fails or reasons) else 0


def _pdf_and_bom(circ, pj) -> None:
    """NAME.pdf (the sheet, printed from the tool's own SVG, the same
    drawing for every target) and NAME-bom.xlsx at the root. The BOM is
    one sheet in the shape JLCPCB's importer reads: one row per LCSC part
    with every designator on it (R1,R2,R3 / 10k 0603), part number in the
    first column, designators in the second, JLCPCB's own headers."""
    import shutil, subprocess
    conv = shutil.which("rsvg-convert")
    if conv and pj.svg.exists():
        subprocess.run([conv, "-f", "pdf", str(pj.svg), "-o", str(pj.pdf)], check=False)
    try:
        _bom_xlsx(bom_rows(circ), pj.bom, bom_rows(circ, fitted=False))
    except ImportError:
        return


BOM_HEADERS = ["LCSC Part #", "Designator", "Comment", "Footprint", "Quantity", "MPN", "Description"]


def _bom_xlsx(rows: list[list], out: Path, not_fitted: list[list] = ()) -> None:
    """The BOM sheet, JLCPCB's headers, fitted parts only: JLC's importer
    counts designators, so a DNP part on it is placed. The not-fitted
    parts, at quantity 0, on a second sheet of that name. Each LCSC
    number links to its JLC product page, jlcpcb.com/partdetail/C<n>
    (the search URL often does not open the part); the
    cell's value stays the bare number JLC's importer reads. ImportError
    when openpyxl is missing."""
    import openpyxl
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "BOM"
    sheets = [(ws, rows)]
    if not_fitted:
        sheets.append((wb.create_sheet("Not fitted"), not_fitted))
    for w_, rs in sheets:
        w_.append(BOM_HEADERS)
        for row in rs:
            w_.append(row)
            cell = w_.cell(row=w_.max_row, column=1)
            if re.fullmatch(r"C\d+", str(cell.value or "")):
                cell.hyperlink = f"https://jlcpcb.com/partdetail/{cell.value}"
        for col, w in zip("ABCDEFG", (12, 28, 16, 30, 9, 28, 40)):
            w_.column_dimensions[col].width = w
    wb.save(out)


def _ref_key(ref: str):
    return re.sub(r"\d+", "", ref), int(re.sub(r"\D", "", ref) or 0)


def bom_rows(circ, fitted: bool = True) -> list[list]:
    """One row per LCSC part: [lcsc, designators, comment, footprint,
    qty, mpn, description]. The id is the filed part's, never the
    circuit's token. Designators comma-joined in refdes order;
    the comment is the parts' value when they agree (10k), else the
    MPN (six headers labelled PB, MW, EXP... are one part). The units of
    a split part are one package, U1A-U1D one U1, as pcb fab counts
    footprints (svf run 4: the MCP6004 was ordered four times).
    A dnp part (KiCad's DNP; circ.dnp) is left out; fitted=False gives
    those alone, each at quantity 0 (thermo's J1). A holes part
    (circ.holes: bare holes, nothing ever fitted) is in neither list."""
    from .library import units
    split = units().split_ref
    dnp = set(getattr(circ, "dnp", None) or ())
    holes = set(getattr(circ, "holes", None) or ())
    lcsc_of = {r: p.lcsc_id or f"?{p.comp.mpn}" for r, p in circ.parts.items()}

    def base_of(ref, part):
        # a circuit file's part knows its base; a sheet's U1A is a unit when
        # another unit of that base carries the same part number
        if getattr(part, "base_ref", None):
            return part.base_ref
        b, u = split(ref)
        sibs = [r for r in circ.parts if r != ref and split(r)[0] == b and split(r)[1]]
        return b if u and b not in circ.parts and any(lcsc_of[r] == lcsc_of[ref] for r in sibs) else ref
    groups: dict[str, list] = {}
    seen: set = set()
    for ref, part in sorted(circ.parts.items(), key=lambda kv: _ref_key(kv[0])):
        base = base_of(ref, part)
        if base in seen or ref in holes or base in holes or ((ref in dnp or base in dnp) == fitted):
            continue
        seen.add(base)
        groups.setdefault(part.lcsc_id or f"?{part.comp.mpn}", []).append((base, part))
    rows = []
    for lcsc, members in groups.items():
        c = members[0][1].comp
        values = {p.value for _, p in members}
        comment = values.pop() if len(values) == 1 else (getattr(c, "mpn", "") or "")
        rows.append([lcsc if not lcsc.startswith("?") else "", ",".join(r for r, _ in members), comment,
                     getattr(c, "package", "") or getattr(getattr(c, "footprint", None), "name", "") or "",
                     len(members) if fitted else 0, getattr(c, "mpn", "") or "", getattr(c, "description", "") or ""])
    rows.sort(key=lambda r: _ref_key(r[1].split(",")[0]))
    return rows


def _tiles(sc, out: Path, name: str, report: list[str] = (), claims=None, layout=None) -> list[str]:
    """One zoomed SVG per IC/connector neighbourhood, for review at a
    scale where a one-cell offset is visible. Each tile carries the
    report lines that name something inside it, and the claims map
    underneath: a spot that looks empty and is not shows its owner."""
    import re
    from . import render
    from .scene import item_bbox
    tiles = project(out / f"{name}.txt").tiles
    tiles.mkdir(parents=True, exist_ok=True)
    for f in list(tiles.glob("*.svg")) + list(tiles.glob("*.png")):
        f.unlink()                                  # a stale tile is a tile nobody should look at
    blank = []
    in_block = {r for refs in (getattr(layout, "blocks", {}) or {}).values() for r in refs} if layout is not None else set()
    for it in sc.items:
        if it.kind not in ("ic", "connector") or it.ref in in_block:
            continue                                # its block's tile is the same picture; one look, not two
        x0, y0, x1, y1 = item_bbox(it, pad=32.0)
        inside = {o.ref for o in sc.items if o.kind != "port"
                  and x0 <= (item_bbox(o)[0] + item_bbox(o)[2]) / 2 <= x1 and y0 <= (item_bbox(o)[1] + item_bbox(o)[3]) / 2 <= y1}
        notes = [ln for ln in report if any(re.search(rf"\b{re.escape(r)}\b", ln) for r in inside)]
        text = render.to_svg(sc, notes, clip=(x0, y0, x1, y1), px=12.0, claims=claims)
        (tiles / f"{it.ref}.svg").write_text(text)
        if render.ink(text) == 0:
            blank.append(it.ref)
    return blank


def _file_clip(layout, clip):
    """A window given in the layout's frame, moved into the file's: the
    file carries the sheet's frame, the layout does not."""
    from .kicad_out import sheet_frame as kf
    ox, oy, _ = kf(layout)
    oy = -oy                                    # the reader keeps the file's Y negated: y_scene = y - oy
    x0, y0, x1, y1 = clip
    return (x0 + ox, y0 + oy, x1 + ox, y1 + oy)


def _block_tiles(sc, layout, out: Path, name: str) -> list[str]:
    """One SVG per block, and a PNG of each when rsvg-convert is here:
    the picture to look at is a block at a scale where a grid is visible,
    never the whole sheet. Returns the tiles that carry no ink."""
    import shutil, subprocess
    from . import render, blocks
    groups = getattr(layout, "blocks", {}) or {}
    blank = []
    if not groups:
        return blank
    from . import review
    pj = project(out / f"{name}.txt")
    tiles = pj.tiles
    tiles.mkdir(parents=True, exist_ok=True)
    own = {}
    for bname, refs in groups.items():
        if len(refs) == 1 and bname == refs[0]:
            continue                                # a lone part has its own tile already
        own[f"block-{bname}"] = review.own_drawing(sc, layout, refs)
        x0, y0, x1, y1 = _file_clip(layout, blocks.block_extent(layout, refs))
        svg = tiles / f"block-{bname}.svg"
        text = render.to_svg(sc, [], clip=(x0, y0, x1, y1), px=10.0)
        svg.write_text(text)
        if render.ink(text) == 0:
            blank.append(f"block-{bname}")
    review.own_path(pj).write_text(json.dumps(own, indent=1) + "\n")     # each block's own drawing, for review.carry_own
    return blank                                    # PNGs are made once, after the banner decision (_pngs)


def cmd_look(a) -> int:
    """A window onto the vector drawing, rasterised once at the scale
    asked for. The picture to judge is a block at a scale where a grid
    is visible, never the whole sheet."""
    import shutil, subprocess
    from . import edit, render, scene, blocks, check
    if Path(a.layout).suffix.lower() == ".kicad_sch" and (getattr(a, "saved", False) or __import__("sch.kicad_edit", fromlist=["x"]).foreign(Path(a.layout)) or _page_of(Path(a.layout))):
        from .kicad_edit import look as klook          # a sheet sch never built, or a page of an adopted design: kicad-cli draws it
        print(klook(Path(a.layout), a.what, px=a.px, out=Path(a.out).with_suffix(".png") if a.out else None))
        return 0
    pj = project(a.layout)
    path = pj.layout
    layout, src = edit.load(path, _fetch)
    from . import place
    place.FLAG_KIND = "net"                     # a flag is a box, never a plain label
    name = pj.name
    dch = _staged(pj, layout)
    sc, _, _ = _read(dch, kinds={ref: p.kind for ref, p in layout.circuit.parts.items()}, circuit=layout.circuit)
    what = a.what
    groups = getattr(layout, "blocks", {}) or {}
    if what.startswith("block-") and what[len("block-"):] in groups and what not in groups:
        what = what[len("block-"):]             # the tile's name, as the look and status print it (svf run 5)
    if what in groups:
        edit.reclaim(layout); edit.finish(layout)
        clip = _file_clip(layout, blocks.block_extent(layout, groups[what]))
    elif what in layout.placements:
        edit.reclaim(layout); edit.finish(layout)
        clip = _file_clip(layout, blocks.block_extent(layout, [what], pad=8 * edit.G))
    else:
        try:
            x, y, w, h = (float(v) for v in what.split(","))
        except ValueError:
            print(f"sch look: {what!r} is not a block, a placed ref, or X,Y,W,H in mm; the blocks: "
                  + (", ".join(f"block-{g}" for g in sorted(groups)) or "none"), file=sys.stderr)
            return 2
        clip = _file_clip(layout, (x, y, x + w, y + h))
    # look.png is the whole sheet the build writes; a window gets its own name
    svg = Path(a.out) if a.out else pj.work / f"look-{re.sub(r'[^A-Za-z0-9_+-]', '_', what)}.svg"
    svg.write_text(render.to_svg(sc, [], clip=clip, px=a.px))
    conv = shutil.which("rsvg-convert")
    if conv:
        png = svg.with_suffix(".png")
        subprocess.run([conv, "-b", "white", str(svg), "-o", str(png)], check=False)
        print(png)
    else:
        print(svg)
    return 0


CROPPED = "This image is cropped: judge what is inside the edges."
QUESTION = ("Quick: beautiful or no? For each tile, answer: the tile line copied; `beautiful: yes|no: why, naming a part`; "
            "`wrong first: <the part and how it should look instead>`, or `wrong first: nothing: <a part that stands and why>`; "
            "`also:` other things wrong, one line each, optional.")


def _tile_names(known: set, names) -> set:
    """The tiles a `sch review DESIGN NAME ...` asks for. A block's tile is
    block-NAME; asked for by its block name, the tile matched nothing and the
    packet said "nothing left to review" while the gate listed it unanswered
    (four drafters). A full or unknown name is taken as typed."""
    return {n if n in known or f"block-{n}" not in known else f"block-{n}" for n in names}


def cmd_accept(a) -> int:
    """the author accepts one tile as drawn (review.accept)."""
    from . import review
    import datetime
    pj = project(a.layout)
    names = _tile_names({t for t, _st, _d in review.state(pj)}, [a.tile])
    tile = sorted(names)[0] if len(names) == 1 else a.tile
    try:
        line = review.accept(pj, tile, a.words, a.date or datetime.date.today().isoformat())
    except ValueError as e:
        print(f"refused: {e}")
        return 1
    print(f"{tile}: {line}")
    print(next_line(pj))
    print(verdict(pj, [], review.gate(pj)))
    return 0


def cmd_review(a) -> int:
    if Path(a.layout).suffix.lower() == ".kicad_sch" and (__import__("sch.kicad_edit", fromlist=["x"]).foreign(Path(a.layout)) or _page_of(Path(a.layout))):
        from .kicad_edit import review as kreview      # a sheet sch never built, or a page of an adopted design: windows, not tiles
        return kreview(Path(a.layout), list(a.tiles), a.from_file, False)
    """The packet for the look: only the tiles still open, each with its
    round. Pictures only — no netlist, no report (a reviewer handed
    the netlist re-checked 64 MCU pins by eye, half a million tokens to
    confirm what check.compare_nets had already proven)."""
    from . import review
    pj = project(a.layout)
    if getattr(a, "carry", None):
        import subprocess
        def old_svg(tile):
            p = pj.tiles / f"{tile}.svg"
            r = subprocess.run(["git", "show", f"{a.carry}:./{p.name}"], cwd=p.parent, capture_output=True, text=True)
            return r.stdout if r.returncode == 0 else None
        moved = review.carry(pj, old_svg)
        for t in moved:
            print(f"carried: {t}")
        print(f"{len(moved)} tile(s) carried: their answers were filed for the picture they draw now at {a.carry}")
        print(next_line(pj))
        print(verdict(pj, [], review.gate(pj)))
        return 0
    if a.from_file:
        text = sys.stdin.read() if a.from_file == "-" else Path(a.from_file).read_text()
        filed, refused, defects = review.file_answers(pj, text, by_drafter=True)
        for t in filed:
            print(f"filed: {t}")
        for r in refused:
            print(f"refused: {r}")
        if refused:
            print(f"  the tile changed: {review.call(pj.root)} looks again")
        for d in defects:
            print(f"DEFECT {d}   -- the drafter reads pictures only; trace it (sch trace) before believing it")
        print(next_line(pj))
        print(verdict(pj, [], review.gate(pj)))
        return 1 if refused else 0
    want = _tile_names({t for t, _st, _d in review.state(pj)}, a.tiles or [])
    left = [(t, st, d) for t, st, d in review.state(pj) if st != "fresh" and (not want or t in want)]
    # a drawing that fails a rule is not shown to the drafter: the rule is fixed first
    for t, st, d in left:
        if st == "rules":
            print(f"not looked at: {t} {d}", file=sys.stderr)
    only_rules = bool(left) and all(st == "rules" for _t, st, _d in left)
    left = [x for x in left if x[1] != "rules"]
    # nor is a drawing the drafter has refused three times shown to it again as it stands
    held = review.stopped(pj)
    for t, _st, d in left:
        if t in held:
            print(f"not looked at: {t} {d}; the look comes back when the tile's own drawing changes", file=sys.stderr)
    only_held = bool(left) and all(t in held for t, _st, _d in left)
    left = [x for x in left if x[0] not in held]
    if only_held:
        print(f"nothing for the drafter: every open tile is left open at round {review.STOP_AT} or later"
              + (", or fails a rule first" if only_rules or any(st == "rules" for _t, st, _d in review.state(pj)) else ""))
        print(next_line(pj))
        print(verdict(pj, [], review.gate(pj)))
        return 1
    if only_rules:
        print("nothing for the drafter: every open tile fails a rule first")
        print(next_line(pj))
        print(verdict(pj, [], review.gate(pj)))
        return 1
    if not left:
        print("nothing left to review" if not want else f"nothing left to review in {', '.join(sorted(want))}")
        print(next_line(pj))
        print(verdict(pj, [], review.gate(pj)))
        return 0
    facts = [f.strip() for f in (getattr(a, "fact", None) or []) if f.strip()]
    bad = [f for f in facts if not_a_fact(f)]
    if bad:
        print("refused: a fact is a board fact the picture cannot show (a pin left open on purpose, a part not "
              "fitted), never what was tried, a ruling or a command: " + "; ".join(bad), file=sys.stderr)
        return 2
    from . import kicad_cli
    # The packet is the pictures, the rules the drawing has passed (below) and
    # one question. Precedents, block drawings, last answers, the sch edit
    # list and the second ask left it: five looks, none of them
    # agreeing on every drawing.
    print(CROPPED)
    if facts:
        print("Facts: " + "; ".join(facts))
    print()
    banner = False
    seals = review.seals(pj)
    for t, _st, _d in left:
        print(f"tile {t} {review.tile_hash(pj.tiles / f'{t}.svg')}")
        ch = (seals.get(t) or {}).get("changed")
        if ch:
            # a pasted block the paste or an edit changed: the rest is the library's signed drawing
            print(f"  new here (the rest is a signed library block): {', '.join(ch)}")
        kpng = pj.tiles / "kicad" / f"{t}.png"
        wins = kicad_cli.tile_windows(pj.tiles, t)
        if kpng.exists():
            print(f"  {kpng}   the whole block" if wins else f"  {kpng}")
            for k, (wp, refs) in enumerate(wins, 1):
                print(f"  {wp}   window {k} of {len(wins)} ({', '.join(refs)}): read pins and values here")
        else:
            png = pj.tiles / f"{t}.png"
            print(f"  {png if png.exists() else pj.tiles / (t + '.svg')}")
            banner = True
        print()
    if banner:
        print("Ignore the red banner.")
        print()
    if review.ruled_call():
        print(QUESTION)
        return 1
    # the one look has the rules in hand: Every block, and each tile's own Templates paragraphs
    print(review.RULES_HEAD)
    print()
    print("Every block (sch/docs/pin-blocks.md):")
    print()
    print("\n".join(_house_rules()))
    print()
    for t, _st, _d in left:
        tmpl = _template_rules(str(pj.root), t)
        if tmpl:
            print(f"The templates {t}'s parts are drawn to (sch/docs/pin-blocks.md, Templates):")
            print()
            print("\n\n".join(tmpl))
            print()
    print(review.ONE_LOOK_Q)
    return 1


# A fact the drafter is given is the board's: what the picture cannot show.
# What a builder tried, why a move failed, or a ruling argues the drawing
# (thermo: "fact: what was tried on R2" and the CH32 tile signed).
NOT_A_FACT = re.compile(r"^\s*(?:tried|ruling|the tools)\b|\b(?:sch|pcb) [a-z]"
                        r"|\b(?:move|rot|put|gather|rebuild|where|draw|flip|swap|unwire)\s+[A-Z]+\d", re.I)


def not_a_fact(text: str) -> bool:
    """A --fact that is no board fact: it names a command or opens on tried, ruling, the tools."""
    return bool(NOT_A_FACT.search(text))


def _rule_text(template: str) -> list[str]:
    """The rule a pin sheet draws, in its own words: the `plan` lines of
    examples/pin-shapes/TEMPLATE.txt. The packet prints them under the
    precedent so the drafter reads the rule from the sheet, never from a
    builder's paraphrase (a builder quoted the superseded decoupling
    row and the drafter rejected a correct bypass column for three rounds)."""
    import re, textwrap
    from . import card
    f = card.PINS / f"{template}.txt"
    if not f.is_file():
        return []
    text = " ".join(l[len("plan"):].strip() for l in f.read_text().splitlines() if l.startswith("plan"))
    # every sheet's plan reads "drawn alone, so it can be seen and pulled:
    # RULE. The anchor is ...": the rule is the part between, the rest is
    # about the specimen
    m = re.search(r"pulled:\s*(.*?)\s*(?:The anchor|The exemplar)", text)
    return textwrap.wrap(m.group(1) if m else text, 88)


def _house_rules() -> list[str]:
    """The `## Every block` section of docs/pin-blocks.md, as written: the
    rules every tile is held to, read where they live."""
    f = Path(__file__).resolve().parent.parent / "docs" / "pin-blocks.md"
    if not f.is_file():
        return []
    lines, on = [], False
    for line in f.read_text().splitlines():
        if line.startswith("## "):
            if on:
                break
            on = line.strip() == "## Every block"
            continue
        if on:
            lines.append(line)
    body = "\n".join(lines).strip().split("\n\n", 1)
    return body[1].splitlines() if len(body) > 1 else []


_TEMPLATE_CIRC: list = []


def _template_rules(design: str, tile: str) -> list[str]:
    """The `## Templates` paragraphs of docs/pin-blocks.md for the templates
    the tile's parts are drawn to, as written. The ruled check held a no to
    Every block alone, which names a bridge's slot but not why it lies flat,
    so a drafter asking a crystal across a one-grid pitch to stand never saw
    the Bridge paragraph that weighs standing against lying (bq32002,
    ds1302, ds1307, pcf85363a: held on asks the rules answer)."""
    from . import templates as T
    from . import circuit as cf
    f = Path(__file__).resolve().parent.parent / "docs" / "pin-blocks.md"
    try:
        pj = project(design)
        key = (str(pj.circuit), pj.circuit.stat().st_mtime_ns)
        if _TEMPLATE_CIRC[:1] != [key]:             # one reading for a packet's tiles
            _TEMPLATE_CIRC[:] = [key, cf.load(pj.circuit, lambda l, u="": _fetch(l, u, with_3d=False))]
        circ = _TEMPLATE_CIRC[1]
    except (Exception, SystemExit):
        return []
    if not f.is_file():
        return []
    name = tile[len("block-"):] if tile.startswith("block-") else tile
    refs = set((getattr(circ, "blocks", {}) or {}).get(name) or [name])
    from . import blocks as B
    # a bootstrap cap is read as a bridge but stood upright on the switch run:
    # handed the Bridge paragraphs ("lies flat", "stands between the rows"),
    # drafters asked it to stand between BOOT and SW rows one or two grids
    # apart, which no three-grid cap can (lm2841, tps563206, tps92200)
    boots = set()
    for bname, brefs in (B.blocks_of(circ).items() if getattr(circ, "blocks", None) else [(None, None)]):
        if brefs is not None and not (set(brefs) & refs):
            continue
        sub = B.sub_circuit(circ, brefs, bname)[0] if brefs is not None else circ
        boots |= T.bootstraps(sub, T.survey(sub))
    used = {("bootstrap cap" if r in boots else t) for r, (t, _pin) in T.survey_by_block(circ).items() if r in refs}
    used = {u.replace("-", " ") for u in used}
    paras, on = [], False
    for block in re.split(r"\n\s*\n", f.read_text()):
        if block.startswith("## "):
            on = block.splitlines()[0].strip() == "## Templates"
            continue
        if not on:
            continue
        m = re.match(r"\*\*([^*]+?)\.?\*\*", block.strip())
        if not m:
            continue
        head = re.sub(r"[,.]", "", m.group(1)).lower().strip()
        if any(head == u or head.startswith(u + " ") for u in used):
            paras.append(" ".join(block.split()))
    return paras


def _exemplars(pj) -> dict:
    """Each part's template, paired with the picture of the signed sheet
    for it, for the look: the drafter judges those parts against the
    precedent they are drawn to (the hall blocks, were approved on
    taste while their template said otherwise). A picture, like the tiles:
    the PNG, never the circuit."""
    from . import card, templates as T
    from . import circuit as cf
    try:
        circ = cf.load(pj.circuit, lambda l, u="": _fetch(l, u, with_3d=False))
    except Exception as e:
        # said in the packet: a look with no precedent lines and no reason
        # reads as a design with nothing to hold its parts to
        print(f"precedents unavailable: {type(e).__name__}: {e}")
        return {}
    shelf = card.PINS
    out = {}
    for ref, (t, _pin) in T.survey_by_block(circ).items():
        png = next(iter(sorted((shelf / t).glob("build/sch/tiles/kicad/*.png"))), None) if (shelf / t).is_dir() else None
        if png is not None:
            out[ref] = (t, png)
    return out


def cmd_status(a) -> int:
    """The gate, per tile, from the files — never from anyone's summary;
    then the stages and each target (status.py). Exit 0 only when some
    target has the sheet and the gate holds. --all: every design in ~/tools/designs."""
    import json as _json
    from . import review, status as stt
    if a.all:
        rows = stt.all_designs()
        print(_json.dumps(rows, indent=1) if a.json else stt.table(rows))
        return 0
    a.layout = a.layout or "."
    try:
        pj = project(a.layout)
    except SystemExit as e:
        root = Path(a.layout).resolve()
        s = stt.folder_shape(root, str(e).split(": ", 1)[-1])
        print(_json.dumps(s, indent=1) if a.json else stt.render(s))
        return 1
    s = stt.status(pj)
    if a.json:
        print(_json.dumps(s, indent=1))
        return 0 if s["deliverables"] else 1
    if pj.review.exists():
        rows = review.state(pj)
        rn = review.rounds(pj)
        w = max((len(t) for t, _, _ in rows), default=10)
        for t, st, d in rows:
            print(f"  {st:6} {t:{w}}  r{rn.get(t, 0)}  {d}")
    else:
        print(f"no {pj.review}: not built")
    if s["deliverables"]:
        import hashlib
        for t, f in s["deliverables"].items():
            print(f"DELIVERABLE {t}: {f} {hashlib.sha256(Path(f).read_bytes()).hexdigest()[:8]}")
    else:
        reasons = review.gate(pj) if pj.review.exists() else []
        print("DELIVERABLE: none" + (f" — {len(reasons)} tile(s) not fresh" if reasons else " — no target has the sheet"))
        # a sheet promoted when the gate last held is still on disk, and pcb
        # seed reads it: said, so "none" does not read as "never signed". The
        # svf's kicad/svf.kicad_sch was promoted under a signature
        # the gate fix then read as open
        from .project import TARGETS
        for t in TARGETS:
            f = pj.sheet(t)
            if reasons and f.exists():
                import hashlib, datetime
                when = datetime.datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                print(f"  {f.relative_to(pj.root) if f.is_relative_to(pj.root) else f} {hashlib.sha256(f.read_bytes()).hexdigest()[:8]} "
                      f"was promoted {when} when the gate last held; it is not the deliverable while a tile reads open above")
    print()
    print(stt.render(s))
    return 0 if s["deliverables"] else 1


def _quiet(circ, layout, tmp: Path, name: str) -> None:
    """A probe write, with its report swallowed.

    The guards ask "what would this do" by writing into a folder that is
    thrown away, and that write printed its whole findings list. So a
    refused edit read as a catastrophe that had already happened: an agent
    saw `bare: J1.3` and `net B1` broken, concluded `sch edit` had wrecked
    the block, abandoned the tool and hand-edited s-expressions instead --
    while the guard had in fact refused and written nothing. A
    question must not print its answer as if it were news.
    """
    import contextlib, io
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        _write_outputs(circ, layout, tmp, name, dry=True, probe=True)


def _probe(layout, name: str):
    """One probe write for every guard that reads the sheet a write would
    make: (folder to remove, the sheet or None). The three guards wrote it
    three times, a quarter of every edit."""
    import tempfile
    from . import project as pjm
    tmp = Path(tempfile.mkdtemp(prefix="sch-probe-"))
    # what the probe write finds is not the edit's to report: the real write
    # finds it again, and every "refdes and value filed on top of each
    # other" line was said twice per svf edit
    said = list(layout.warnings)
    _quiet(layout.circuit, layout, tmp, name)
    layout.warnings[:] = said
    suffix = pjm.SHEET_SUFFIX.get(getattr(layout, "target", "kicad"), ".kicad_sch")
    return tmp, next(iter(list(tmp.rglob(f"{name}{suffix}"))), None)


_GUARD_SCENE: dict = {}


def _guard_scene(sheet: Path, circ):
    """One reading of a sheet for the guard's three questions (rail symbols, ground joins,
    findings): each read the same file for itself, the staged sheet three times before an
    edit and the probe sheet three times after. Kept for the file as it is on disk (its
    path, size and time), one sheet at a time for each folder."""
    st = sheet.stat()
    key = (str(sheet), st.st_mtime_ns, st.st_size, id(circ))
    got = _GUARD_SCENE.get(str(sheet.parent))
    if got is None or got[0] != key:
        got = (key, _read(sheet, kinds={r: q.kind for r, q in circ.parts.items()}, circuit=circ))
        _GUARD_SCENE.clear()
        _GUARD_SCENE[str(sheet.parent)] = got
    return got[1]


def _guard_before(staged: Path, layout):
    """What a re-placement can spend, measured before it happens. The
    netlist is read off the layout in memory, the rest off the staged
    sheet."""
    return {"nets": _net_base(layout),
            "bars": _bar_counts(staged, layout.circuit),
            "joins": _joins_of(staged, layout.circuit),
            "hits": _collides_of(staged, layout.circuit)}


def _net_base(layout) -> set:
    """The netlist findings the drawing has as loaded, read the way
    `where` reads them: routed in memory, `where.net_findings`. One
    reader for the guard and for `where`, so a spot `where` calls clean
    is one the edit's guard passes. The routing is put back afterwards --
    the flags `settle` pins on a second pass are not the edit's to keep --
    and the map is laid again for whatever runs next."""
    from . import edit, where
    pinned0, warnings0 = list(getattr(layout, "pinned", [])), list(layout.warnings)
    edit.reclaim(layout)
    edit.finish(layout)
    base = where.net_findings(layout)
    layout.pinned = pinned0
    edit.reclaim(layout)
    layout.warnings = warnings0     # this map's findings are the next reclaim's to tell
    return base


def _guard_refuse(layout, name: str, before: dict, verb: str) -> list:
    """The three things a re-placement spends silently, checked together.

    One function, because a guard on one of two paths is a guard nobody
    can rely on: with the guards on one verb only, a `column` line costs
    three ground pins their symbols and writes it -- the same path a build
    takes when it applies a line."""
    import shutil
    out = []
    fresh = _would_change_nets(layout, name, before["nets"])
    if fresh:
        out.append(f"{verb} changes the netlist: " + "; ".join(fresh[:3]))
    tmp, drawn = _probe(layout, name)
    try:
        # what the commands asked for by name is not spent silently: a rail symbol a `port`
        # stood on a pin that had none, a ground pin a `wire` ran onto a sibling's wire
        asked = getattr(layout, "asked", None) or {}
        more = _would_add_bars(layout, name, before["bars"], drawn=drawn, asked=asked.get("bars") or {})
        joined = _would_join_grounds(layout, name, before["joins"], drawn=drawn, asked=len(asked.get("joins") or ()))
        hits = _would_collide(layout, name, before.get("hits"), drawn=drawn)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if hits and before.get("layout_path") is not None:
        # a finding the saved drawing gains from this sch alone, drawn as it stands with no
        # command applied, is not the edit's: the staged sheet was written by an older sch.
        # Part numbers printed by default (12/11) put three parts on their neighbours in
        # keys, midi and dsp-g474, and refused every edit there until a rebuild
        standing = _standing_hits(before["layout_path"], name)
        if standing:
            kept = _new_hits(standing, set(hits))
            if len(kept) < len(hits):
                print(f"guard:   {len(hits) - len(kept)} finding(s) the drawing has as it stands, drawn by this sch "
                      f"(the next build writes them), are not the edit's: " + "; ".join(sorted(set(hits) - set(kept))[:3]),
                      file=sys.stderr)
            hits = kept
    moved = sorted(getattr(layout, "moved_refs", None) or ())
    if more:
        out.append(f"{verb} would draw more rail symbols: " + "; ".join(more)
                   + ("".join(f"; `rewire {r}` in the same list lays {r}'s wires again from where it stands" for r in moved[:3])
                      if moved else ""))
    if joined:
        out.append(f"{verb} would put {joined} more ground pin(s) on a sibling's wire "
                   "instead of their own symbol"
                   + ("; `port REF.PIN DX DY` stands a pin's own symbol" if moved else ""))
    if hits:
        out.append(f"{verb} would give the drawing {len(hits)} finding(s) it does not have: " + "; ".join(hits[:3]))
    elif before.get("hits") is None:
        # a guard that cannot measure says so. Silence here read as "no
        # overlaps" for one commit, because `check` is not imported at
        # cli's top level and the NameError went into an `except`.
        print(f"guard:   the sheet as it stands could not be read; "
              f"{verb} is not checked for new findings", file=sys.stderr)
    return out


def _standing_hits(path: Path, name: str) -> set | None:
    """The sheet findings (_collides_of) the saved layout draws now, as an
    edit with no command would: loaded afresh from disk, which an edit
    writes only after its guard passes."""
    import shutil
    from . import edit
    try:
        layout, _src = edit.load(path, _fetch)
        edit.reclaim(layout)
        edit.finish(layout)
        tmp, drawn = _probe(layout, name)
    except Exception:
        return None
    try:
        return _collides_of(drawn, layout.circuit) if drawn else None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _collides_of(sheet: Path, circ) -> set | None:
    """The findings a sheet already has that a build fails on and the
    netlist check does not see: overlaps (claims), a terminal not drawn
    (flags), a rail drawn as a box or a plain label (ports), a rail
    symbol the wrong way up (rails). Each prefixed by its kind, the way
    the report prints it. Overlaps alone: `turn U1 180; move
    U1 0 -11` on gpio-out-lv lost both terminals and the edit wrote it.
    None when the sheet cannot be read, which means "unknown" and never
    "none" -- a guard that reads a crash as a clean sheet is worse than
    no guard."""
    from . import check
    if not sheet.is_file():
        return None
    try:
        sc, _n, _e = _guard_scene(sheet, circ)
        # a port by what it is, not its number: the svf (run 3) read
        # "RV2 overlaps PORT58" as a finding the drawing already had under
        # another number, when it was RV2.2's own flag moved onto RV2
        return ({f"claims: {c}" for c in check.name_ports(check.invariant(sc), check.port_names(sc))}
                | {f"flags: {e}" for e in check.terminals_drawn(sc, circ)}
                | {f"ports: {e}" for e in check.boxed_rails(sc, circ)}
                | {f"ports: {e}" for e in check.plain_labels(sc, circ)}
                | {f"rails: {e}" for e in check.rail_orientation(sc, circ)})
    except Exception:
        return None


def _would_collide(layout, name: str, before, drawn=False) -> list:
    """The sheet findings a write would add that are not there now
    (_collides_of). A drawing whose pieces sit on each other is not
    readable at any level of taste, and `sch edit` would write one
    without a word: the drafter asked for `move C1 -8 0` on expo-rail,
    the move put a wire through Q1A and a pin tip beside PORT12, and the
    block went from collides-ok to a finding with nothing printed but
    the score. A lost terminal is the same silence."""
    import shutil, tempfile
    from . import project as pjm
    if before is None:
        return []
    tmp = None
    if drawn is False:                       # no probe handed in: write one
        tmp, drawn = _probe(layout, name)
    try:
        after = _collides_of(drawn, layout.circuit) if drawn else None
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    return _new_hits(before, after) if after else []


def _new_hits(before: set, after: set) -> list:
    """The findings in `after` that `before` does not have, read without port
    numbers: an edit that adds or drops a port renumbers every port past it,
    and the test board's standing "wire ENN passes through PORT297" came back
    as PORT292 and PORT290 and refused two edits as new."""
    import re
    norm = lambda s: re.sub(r"PORT\d+", "a port", s)     # a sheet read before port_names named them
    seen = {norm(h) for h in before}
    return sorted(h for h in after if norm(h) not in seen)


def _joins_of(sheet: Path, circ) -> int | None:
    """Ground symbols shared between parts (`score._joins`): a chip's pins
    on their own bus cost nothing, a pin on another part's ground wire
    costs one. The ground-side twin of `_bar_counts`, watching the
    direction that one deliberately does not."""
    from . import score as sc_mod
    if not sheet.is_file():
        return None
    try:
        sc, _n, _e = _guard_scene(sheet, circ)
        return sc_mod.score(sc, {n.name for n in circ.nets if n.power}).get("joins")
    except Exception:
        return None


def _would_join_grounds(layout, name: str, before, drawn=False, asked: int = 0) -> int | None:
    """How many ground pins a write would newly have joining a sibling's
    wire, or None when it would cost none."""
    import shutil, tempfile
    from . import project as pjm
    if before is None:
        return None
    tmp = None
    if drawn is False:                       # no probe handed in: write one
        tmp, drawn = _probe(layout, name)
    try:
        after = _joins_of(drawn, layout.circuit) if drawn else None
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    if after is None or after - asked <= before:
        return None
    return after - asked - before


def _bar_counts(sheet: Path, circ) -> dict:
    """How many rail bars each supply net is drawn with. Grounds are not
    counted -- see below.

    The thing a re-placement quietly spends. `joins` on the score line
    does not see it: it counts by attribution, and a bar at the end of a
    shared trunk is attributed to nobody, so a net going from three bars
    to five reads as joins 0 both times (ldo-ams1117-3v3). Bars are
    what changed and bars are what is counted."""
    if not sheet.is_file():
        return {}
    try:
        sc, _n, _e = _guard_scene(sheet, circ)
    except Exception:
        return {}
    # Rails only. Ground is a symbol per pin and a join onto a sibling's wire
    # only when none fits, so MORE ground symbols is the convention arriving --
    # gathering C1 on node-board takes `joins` 2 to 0 by giving two ground pins
    # their own symbols, and counting those as a regression refused a genuine
    # improvement. A rail is the opposite: one symbol per part, the bus
    # the other pins join, so a rail bar appearing is a join lost.
    out: dict = {}
    for it in sc.items:
        if it.kind == "port" and getattr(it, "port_kind", None) == "vcc":
            net = getattr(it, "net", "")
            out[net] = out.get(net, 0) + 1
    return out


def _would_add_bars(layout, name: str, before: dict, drawn=False, asked: dict | None = None) -> list:
    """Nets a write would draw with more rail symbols than they have now."""
    import shutil, tempfile
    from . import project as pjm
    if not before:
        return []
    tmp = None
    if drawn is False:                       # no probe handed in: write one
        tmp, drawn = _probe(layout, name)
    try:
        after = _bar_counts(drawn, layout.circuit) if drawn else {}
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    asked = asked or {}
    return [f"{net}: {before.get(net, 0)} rail symbol(s) -> {after[net]}"
            for net in sorted(after) if after[net] - asked.get(net, 0) > before.get(net, 0)]


def _would_change_nets(layout, name: str, before):
    """The netlist findings the routed layout has that `before` does not:
    nets joined, split or missing, wire ends that land somewhere they
    should not. Read in memory (`where.net_findings`), the reader `where`
    ranks by; this wrote the sheet into a folder thrown away
    and read it back through `kicad_in`, a second reader for `where` to
    disagree with. The written sheet is still read after a write: FAIL
    nets, and KiCad's own netlist beside it."""
    from . import where
    if before is None:
        return []
    return sorted(where.net_findings(layout) - before)


def _exemplar_lines(layout, refused: list[str]) -> list[str]:
    """A refused edit names the rule each part it touched is drawn by, and
    the exemplar sheet of that rule in ~/tools/examples/pin-shapes when one is
    there: "R14 is a hang-to-rail from U1.3, see examples/pin-shapes/hang-to-rail.txt".
    The moment kept being missed."""
    from . import templates as T
    lib = Path(__file__).resolve().parents[2] / "library" / "pins"
    circ = layout.circuit
    out, seen = [], set()
    for r in refused:
        for ref in re.findall(r"\b([A-Z]+\d+)\b", r):
            if ref in seen or ref not in circ.parts or circ.parts[ref].kind != "passive":
                continue
            seen.add(ref)
            t = T.template_of(circ, ref)
            pin = T.pin_of(circ, ref)
            said = T.draw_rules(circ).get(ref)
            ex = lib / (said[0] if said else t)
            out.append(f"{ref} is a {t}" + (f" from {pin[0]}.{pin[1]}" if pin else "") + (f" ({said[0]}, the file's draw line)" if said else "")
                       + (f", see {ex}" if ex.is_dir() else ""))
    return out


def cmd_edit(a) -> int:
    from . import place, edit
    if Path(a.layout).suffix.lower() == ".kicad_sch" and (__import__("sch.kicad_edit", fromlist=["x"]).foreign(Path(a.layout)) or _page_of(Path(a.layout))):
        from .kicad_edit import edit as kedit          # a sheet sch never built: no layout to route from
        return kedit(Path(a.layout), list(a.commands) + list(a.more), force=a.force)
    pj = project(a.layout)
    why = _pages_refusal(pj, 'edit')
    if why:
        print(why, file=sys.stderr)
        return 2
    path = pj.layout
    layout, src = edit.load(path, _fetch)
    out = pj.root
    name = pj.name
    # An edit moves a part and the router draws the rest again around it, so
    # a move can join two nets that were never joined -- on prog-stdc14 three
    # moves put +3V3 and NRST on one wire, and the drawing looked better for
    # it. Nothing in a picture says so. The netlist does. The same
    # guard `gather` answers to; measured before the commands run
    from . import project as pjm
    staged = pj.work / f"{name}{pjm.SHEET_SUFFIX.get(getattr(layout, 'target', 'kicad'), '.kicad_sch')}"
    before = _guard_before(staged, layout)
    before["layout_path"] = path
    was = edit.remember(path, src)
    nw = len(layout.warnings)
    edit.reclaim(layout)
    # this map is for the commands to be judged on; what it found is told
    # by the reclaim after them. Kept, a port the edit unpinned was still
    # reported "pinned ... sits on something" by the drawing it left
    del layout.warnings[nw:]
    layout._sheet_path = staged                 # `text` reads the labels where the sheet has them
    applied, refused = edit.run(layout, list(a.commands) + list(a.more), sys.stderr)
    layout.moved_refs = {c.split()[1] for c in applied if c.split()[0].lower() in ("move", "put") and len(c.split()) > 1
                         and c.split()[1] in layout.placements}
    if refused:
        # nothing to draw. Writing the untouched layout here redrew a wire
        # the router had left, and ended on the score and the verdict with
        # the refusal scrolled off above them (seven protection blocks).
        # A list is one edit: written with its refused commands skipped, the
        # rest stood half-done (a move kept, the text move meant for it
        # refused) and the drafter judged a drawing nobody asked for
        kept = f", and the {len(applied)} that applied are not kept either" if applied else ""
        print(f"refused: nothing was written; {len(refused)} command(s) refused{kept}", file=sys.stderr)
        return 1
    if (list(a.commands) + list(a.more)) and not applied:
        print("nothing to apply; nothing was written", file=sys.stderr)       # every command a no-op (`rot` to the angle it stands at)
        return 1
    if all(c.split()[0].lower() in edit.RESTORING for c in applied):
        seen = edit.recall(layout, path, src, was)
        if seen is not None:
            # the labels a `text` command of this list set are this edit's, not the kept drawing's
            mine = {c.split()[1] for c in applied if c.split()[0].lower() == "text" and len(c.split()) > 1} \
                if os.environ.get("SCH_TEXT_KEEP_OWN", "1") != "0" else set()
            edit.restore(layout, seen, keep_texts=mine)
            print("edit:    the parts stand as they did in an earlier drawing; its wires and ports are back", file=sys.stderr)
    layout.port_refused = []        # only the final state's refusals are reported
    layout.port_moved = []
    layout.unpinned = []
    edit.reclaim(layout)            # fresh map: pinned ports included, old lanes gone
    edit.finish(layout)
    if getattr(a, "frame", None):
        layout.kicad_frame = a.frame            # sch pack: the page and where the drawing stands on it
    # a `port` whose spot the drawing then refused, or no wire reached,
    # changed nothing: its record is dropped and the port is drawn where the
    # router puts it. It printed ok, and layout.json kept a spot the sheet
    # did not show (svf run 3)
    unfit = set(getattr(layout, "unfit", []))
    if unfit:
        # stored, a spot the sheet did not draw said RV2.2's flag stood three
        # grids left while the router drew it where it had been (svf run 3)
        layout.pinned = [(p, q) for p, q in layout.pinned if tuple(p) not in unfit]
        layout.unpinned = list(getattr(layout, "unpinned", [])) + sorted(unfit)
    gone = {f"{r}.{n}" for r, n in getattr(layout, "unpinned", [])}
    if applied and all(c.split()[0].lower() == "port" and c.split()[1] in gone for c in applied):
        for r in getattr(layout, "port_refused", []):
            print(f"refused: {r}", file=sys.stderr)
        print("refused: nothing was written; the drawing is as it was", file=sys.stderr)
        return 1
    # a pinned port that did not fit is told with the refusals and is not
    # one: the command landed and the drawing is written
    told = refused + getattr(layout, "port_refused", [])
    for line in _exemplar_lines(layout, told):
        print(f"edit:    {line}", file=sys.stderr)
    for m in getattr(layout, "port_moved", []):
        print(f"edit:    {m}", file=sys.stderr)
    for ref, radius in getattr(layout, "map_requests", []):
        print(edit.cell_map(layout, ref, radius))
    for pin in getattr(layout, "why_requests", []):
        print(edit.why_pin(layout, pin))
    if a.dry:
        # everything a real edit does — write, read back, check, score —
        # into a folder that is thrown away; the layout file is untouched
        import shutil, tempfile
        # the guard runs under --dry too: a dry run that returned before it
        # said "would pass" of an edit the write refused. And before the outputs, as the
        # real edit runs it: writing the sheet settles labels on the layout, and a guard
        # measured after that passed `text U1 3 1; text U2 3 1` that the edit refused
        # ('claims: U1 overlaps R5', tlv7041-quadrature-encoder)
        bad = _guard_refuse(layout, name, before, "the edit") if os.environ.get("SCH_DRY_GUARD_FIRST", "1") != "0" else None
        from . import connectivity
        nets_bad = [f"the edit would change the netlist, which no --force writes: {x}" for x in connectivity.refusals(layout, name)]
        tmp = Path(tempfile.mkdtemp(prefix="sch-dry-"))
        try:
            # the staged project file goes along: ERC reads its severities,
            # and without it a dry run failed on pin_not_driven where the
            # edit itself would not
            pro = pj.work / f"{name}.kicad_pro"
            if pro.is_file():
                shutil.copy2(pro, tmp / pro.name)
            _write_outputs(layout.circuit, layout, tmp, name, extra=[f"edit:    refused {r}" for r in told], dry=True,
                           dry_refused=0 if a.force else len(bad or []) + len(nets_bad))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if bad is None:
            bad = _guard_refuse(layout, name, before, "the edit")
        bad += nets_bad
        _refused_last(told)
        if bad:
            print(f"{'forced: the edit would be written with' if a.force else 'refused: the edit would not be written.'} "
                  f"{len(bad)} finding(s):", file=sys.stderr)
            for f in bad:
                print(f"  {f}", file=sys.stderr)
            print(_refused_tail(pj, _moved(a, layout)), file=sys.stderr)
        return 1 if (refused or bad) else 0
    # `edit` had only the netlist half of the guard, so it would spend rail
    # symbols, ground symbols and overlaps without a word -- one drafter's
    # `move C1 -8 0` on expo-rail drew a wire through Q1A and printed nothing
    # but the score.
    bad = _guard_refuse(layout, name, before, "the edit")
    if bad and not a.force:
        print(f"refused: nothing was written. {len(bad)} finding(s):", file=sys.stderr)
        for f in bad:
            print(f"  {f}", file=sys.stderr)
        print(_refused_tail(pj, _moved(a, layout)), file=sys.stderr)
        return 1
    if bad:
        print(f"edit:    --force: {len(bad)} finding(s) written anyway", file=sys.stderr)
    if getattr(a, "count_moves", True):
        _count_moves(layout, applied)           # a pack moves no drawing: its blocks are set out, not drawn again
    # the before-copy and its undo line, as rebuild prints: svf run 5 took a
    # looked-at edit back by copying layout.json by hand (row 9)
    if _invents_refused(layout, name, "the edit", pj.root):
        _refused_last(told)
        return 1
    keep = path.with_name("layout.before-edit.json")
    __import__("shutil").copy2(path, keep)
    edit.save(layout, src, path)
    _write_outputs(layout.circuit, layout, out, name, extra=[f"edit:    refused {r}" for r in told])
    _save_frame(layout, path)
    print(f"undo:    cp '{keep}' '{path}' && sch build '{pj.circuit}' --for {getattr(layout, 'target', 'kicad')} --replay --force",
          file=sys.stderr)
    # written, so 0: what the verdict says is owed (a look, a FAIL line) is
    # in the verdict. The exit was 1 for a refusal and for an unanswered
    # look alike, and an edit that had landed read as one that had not
    _refused_last(told)
    if bad:
        # --force skips the refusal, not the checks: `flip J2` wrote 25
        # failing checks and exited 0
        print(f"forced:  written with {len(bad)} failing check(s); undo the line above or fix them:", file=sys.stderr)
        for f in bad:
            print(f"  {f}", file=sys.stderr)
        return 1
    return 0


def _count_moves(layout, applied: list[str]) -> None:
    """One move on each block (or loose part) an applied edit command names
    a part or pin of; `map` and `why` only read."""
    from . import drawn
    blocks = getattr(layout, "blocks", {}) or {}
    layout.drawn = dict(getattr(layout, "drawn", None) or {})
    for line in applied:
        words = line.split()
        if not words or words[0].lower() in ("map", "why"):
            continue
        refs = set()
        for w in words[1:]:
            for t in w.split(","):
                t = t.split(".")[0]
                if t in blocks and t not in layout.placements:
                    refs.update(blocks[t])
                elif t in layout.placements:
                    refs.add(t)
        if refs:
            drawn.bump(layout.drawn, blocks, refs)


def _bump_moved(layout, before: dict) -> None:
    """gather: one move on each block a part of moved in."""
    from . import drawn
    refs = drawn.moved_refs(before, layout.placements)
    if refs:
        layout.drawn = dict(getattr(layout, "drawn", None) or {})
        drawn.bump(layout.drawn, getattr(layout, "blocks", {}) or {}, refs)


def _moved(a, layout) -> list[str]:
    """The refs the edit's commands name, for the refusal's `where` line."""
    return [c.split()[1] for c in ";".join(list(a.commands) + list(a.more)).split(";")
            if len(c.split()) > 1 and c.split()[1] in layout.placements]


def _refused_last(refused: list[str]) -> None:
    """After the verdict, the refusals again, so the last line of an edit
    that refused anything starts `refused`. They were printed as they
    happened, above a report that scrolls them off. stdout is flushed
    first: under a pipe it is block-buffered and stderr is not, and the
    verdict came out last."""
    sys.stdout.flush()
    for r in refused:
        print(f"refused: {r}", file=sys.stderr)


def _gather_refs(layout, refs, near, radius: int, limit: int) -> list:
    """Place each ref at its best spot around `near`, in the order given."""
    from . import edit, where
    moved = []
    for ref in refs:
        spots, _fitting = where.where(layout, ref, near, radius=radius, limit=limit)
        where.restore(layout)
        if not spots:
            print(f"gather:  {ref}: no spot fits within {radius} grids; left where it was", file=sys.stderr)
            continue
        was = layout.placements[ref]
        taken = None
        for s in spots[:8]:
            layout.placements[ref] = edit.Placement(ref, s.x, s.y, math.radians(s.angle), was.hflip, was.text_side)
            edit.reclaim(layout)
            edit.finish(layout)
            if not _body_clash(layout, ref):
                taken = s
                break
        if taken is None:
            layout.placements[ref] = was
            edit.reclaim(layout)
            edit.finish(layout)
            print(f"gather:  {ref}: every spot was taken by the time it landed; left where it was", file=sys.stderr)
            continue
        s = taken
        moved.append(f"{ref} to {s.x:g} {s.y:g} {s.angle}" + ("" if not s.faces else "  (no spot stood it right)"))
    return moved


def _body_clash(layout, ref: str) -> str | None:
    """The first part this one's drawn body runs into, or None. What
    `check.invariant` asks of a written sheet, asked of a placement."""
    from .scene import item_rects
    from .place import part_item
    mine = list(item_rects(part_item(layout, ref)))
    for other in layout.placements:
        if other == ref:
            continue
        for b in item_rects(part_item(layout, other)):
            for a in mine:
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    return other
    return None


def _release_stranded_ports(layout, moved: set) -> list:
    """Unpin the ports a gather has just landed something on.

    A pulled layout's ports are the drawing, not advice, so `edit._pin_port`
    stands them where the sheet had them even when something is now there
    (that rule keeps a replay honest). Rearranging is the case it does not
    fit: on hbridge, moving J2 left IN1, IN2 and ISENSE pinned at spots the
    move had taken, their labels written with no wire reaching them --
    isolated_pin_label, and a block that cannot build.

    Only the ones actually sat on are released, so everything the move did
    not disturb still replays exactly."""
    from .scene import item_rects, port_item
    from .place import part_item
    def rects_of(po):
        return list(item_rects(port_item(po)))
    obstacles = []
    for ref in layout.placements:
        obstacles += [(ref, r) for r in item_rects(part_item(layout, ref))]
    freed = []
    keep = []
    for pin, po in list(getattr(layout, "pinned", []) or []):
        hit = None
        for a in rects_of(po):
            for ref, b in obstacles:
                if ref == pin[0]:
                    continue
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    hit = ref
                    break
            if hit:
                break
        if hit and (hit in moved or pin[0] in moved):
            freed.append(f"{pin[0]}.{pin[1]} ({po.net}) released: {hit} now stands where it was")
            continue
        keep.append((pin, po))
    if freed:
        layout.pinned = keep
    return freed


def cmd_gather(a) -> int:
    """Put a group of parts at their best spots around one pin.

        sch gather DESIGN R3 C6 SW2 --near H1.12

    Arrangement is the half no rule fixes: on prog-stdc14 four parts that
    share one net stood 22 grids apart in a diagonal, because the placer
    sites each part against the whole sheet and never against its
    neighbours (four drafter looks, four `beautiful: no`, every one
    a part stranded from what it connects to).

    This is not a new placer. It asks `where` for each part in turn --
    which already ranks legality, then convention, then wire -- and takes
    the best spot, so each part is placed against the ones already moved.
    The order given is the order used; the caller knows which part anchors
    the others.

    Same guard as `sch edit`: if the netlist that comes back off the sheet
    differs from the circuit file's, nothing is written."""
    from . import edit, where, project as pjm
    pj = project(a.design)
    why = _pages_refusal(pj, 'gather')
    if why:
        print(why, file=sys.stderr)
        return 2
    path = pj.layout
    layout, src = edit.load(path, _fetch)
    from .drawn import snapshot
    placed_before = snapshot(layout.placements)
    missing = [r for r in a.refs if r not in layout.placements]
    if missing:
        print(f"sch: not on the sheet: {', '.join(missing)}", file=sys.stderr)
        return 2
    try:
        near = edit._pin(layout, a.near)
    except edit.EditError as e:
        print(f"sch: {e}", file=sys.stderr)
        return 2

    name = pj.name
    staged = pj.work / f"{name}{pjm.SHEET_SUFFIX.get(getattr(layout, 'target', 'kicad'), '.kicad_sch')}"
    before = _net_base(layout)
    bars_before = _bar_counts(staged, layout.circuit)
    joins_before = _joins_of(staged, layout.circuit)

    edit.reclaim(layout)
    edit.finish(layout)
    moved = _gather_refs(layout, a.refs, near, a.radius, a.limit)
    for m in moved:
        print(f"gather:  {m}", file=sys.stderr)
    freed = _release_stranded_ports(layout, {m.split()[0] for m in moved})
    for f in freed:
        print(f"gather:  {f}", file=sys.stderr)
    if freed:
        edit.reclaim(layout)
        edit.finish(layout)

    fresh = _would_change_nets(layout, name, before)
    if fresh and not a.force:
        print(f"refused: gathering changes the netlist, so nothing was written. "
              f"{len(fresh)} new finding(s):", file=sys.stderr)
        for f in fresh[:6]:
            print(f"  {f}", file=sys.stderr)
        print(_refused_tail(pj, a.refs), file=sys.stderr)
        return 1
    # A re-placement can spend the joins a router had already made, and every
    # pin on the net ends up carrying its own symbol. On ldo-ams1117-3v3 that
    # took +3V3 from three rail symbols to five and `rail` filed it -- a
    # drawing made worse by a rule the repo already enforces.
    more = _would_add_bars(layout, name, bars_before)
    if more and not a.force:
        print(f"refused: gathering would draw more rail symbols, so nothing was written:", file=sys.stderr)
        for m in more:
            print(f"  {m}", file=sys.stderr)
        print("  a pin that joined a bus now starts its own bar.", file=sys.stderr)
        print(_refused_tail(pj, a.refs), file=sys.stderr)
        return 1
    # The ground-side twin, and the direction `_bar_counts` deliberately does
    # not watch. Gathering C3 onto U1A.8 on expo-rail moves the cap thirty
    # grids closer to the pin it decouples and costs C1.2 and C3.2 their own
    # ground symbols -- both share one after. Found by sweep, not by guess
    # (sch-da): five instances on two blocks, none in the five gathers I
    # had run, which is evidence about my sample and not about the case.
    joined = _would_join_grounds(layout, name, joins_before)
    if joined and not a.force:
        print(f"refused: gathering would put {joined} more ground pin(s) on a sibling's wire "
              f"instead of their own symbol, so nothing was written.", file=sys.stderr)
        print("  a chip's ground pins share their own bus; a pin on another part's ground wire "
              "is the cost.", file=sys.stderr)
        print(_refused_tail(pj, a.refs), file=sys.stderr)
        return 1
    if _invents_refused(layout, name, "gathering", pj.root):
        return 1
    _bump_moved(layout, placed_before)
    edit.save(layout, src, path)
    rc = _write_outputs(layout.circuit, layout, pj.root, name)
    _save_frame(layout, path)
    return rc


def cmd_grade(a) -> int:
    """Is this block awesome yet, and which of the four is missing."""
    from . import grade as gr
    from .card import LIBRARY
    roots = []
    if a.all:
        roots = [d for d in sorted(LIBRARY.iterdir()) if d.is_dir()]
    else:
        roots = [Path(a.design).resolve()]
    out, bad = [], 0
    for r in roots:
        try:
            g = gr.grade(project(r))
        except Exception as e:
            g = {"block": r.name, "awesome": False, "criteria": {}, "error": f"{type(e).__name__}: {e}"}
        out.append(g)
        bad += 0 if g["awesome"] else 1
    if a.json:
        print(json.dumps(out if a.all else out[0], indent=1))
    elif a.all:
        for g in out:
            missing = [k for k, c in g["criteria"].items() if not c["pass"]] or (["error"] if g.get("error") else [])
            print(f"  {g['block']:24} {'AWESOME' if g['awesome'] else ', '.join(missing)}")
        print(f"\n  {len(out) - bad} of {len(out)} awesome")
    else:
        print(gr.say(out[0]))
    return 1 if bad else 0


def cmd_where(a) -> int:
    from . import edit, where
    pj = project(a.layout)
    path = pj.layout
    layout, src = edit.load(path, _fetch)
    if a.ref not in layout.placements:
        print(f"sch: {a.ref} is not on the sheet", file=sys.stderr)
        return 2
    near = None
    if a.near:
        try:
            near = edit._pin(layout, a.near)
        except edit.EditError as e:
            print(f"sch: {e}", file=sys.stderr)
            return 2
    at = tuple(a.at) if a.at else None
    edit.reclaim(layout)
    edit.finish(layout)
    spots, fitting = where.where(layout, a.ref, near, radius=a.radius, limit=a.limit, at=at)
    print(where.report(layout, a.ref, near, spots, fitting, a.radius, top=a.top, at=at))
    if a.map:
        out = pj.work / f"where-{a.ref}.svg"
        out.write_text(where.map_svg(layout, a.ref, near, spots, top=a.top, at=at))
        print(f"wrote {out}", file=sys.stderr)
    return 0


def _drawn_sheet(path: Path) -> Path:
    """A design folder, circuit file or layout.json read as the sheet it has
    drawn: the newest of the staged and promoted sheets, any target. Handed
    the uart-port-ph4 block's folder, `sch trace` read the directory as XML
    and died."""
    if path.suffix.lower() == ".kicad_sch":
        return path
    pj = project(path)
    drawn = [s for s in (pj.work / pj.sheet("kicad").name, pj.sheet("kicad")) if s.exists()]
    return max(drawn, key=lambda s: s.stat().st_mtime) if drawn else path


def cmd_trace(a) -> int:
    from . import circuit as cf, trace
    path = Path(a.sheet)
    # with the design's circuit when the sheet has one: an internal net wears
    # no label, and read alone it is N$n, so `sch trace SHEET IN_K` answered
    # "not in the file" for a net the layout draws
    circ = None
    try:
        pj = project(path)
        if pj.circuit.is_file():
            circ = cf.load(pj.circuit, lambda l, u="": _fetch(l, u, with_3d=False))
    except SystemExit:
        pass
    sc, nets, _ = _read(_drawn_sheet(path), kinds={r: q.kind for r, q in circ.parts.items()} if circ else None, circuit=circ)
    print(trace.trace(sc, nets, a.nets or None))
    return 0


def cmd_pins(a) -> int:
    """The MCU's pins: before a board, the table the assignment is written
    from; on the board, measured, searched, applied (pins.py)."""
    from . import circuit as cf, pins as pn
    pj = project(a.design or ".")
    board = pj.board("kicad")
    circ = cf.load(pj.circuit, lambda l, u="": _fetch(l, u, with_3d=False))
    ref = a.part
    if ref is None:
        mcus = [p for p in circ.parts.values() if pn.mpn_of(p).upper().startswith(("STM32", "CH32"))]
        if len(mcus) != 1:
            raise SystemExit(f"{len(mcus)} MCUs sch pins reads (STM32, CH32) in {pj.circuit.name}; name one with --part")
        ref = mcus[0].ref
    if pn.mpn_of(circ.parts[ref]).upper().startswith("CH32"):
        sets, db_note = pn.symbol_sets(circ.parts[ref].comp)       # WCH: the symbol is the pin table
    else:
        sets, db_note = pn.pin_sets(pn.mpn_of(circ.parts[ref]), Path(a.db) if a.db else None)
    names = {pos: " / ".join(n for n, _, _ in listed) for pos, listed in sets.items()}
    text = pj.circuit.read_text(errors="replace")
    needs, outputs = pn.pinroles().parse_needs(text), pn.pinroles().parse_outputs(text)
    if not board.exists():
        if getattr(a, "search", False) or getattr(a, "apply", False):
            raise SystemExit(f"{board}: no KiCad board; --search and --apply measure on one: `pcb seed` the signed sheet, put the connectors and {ref}")
        if not sets:
            raise SystemExit(f"{ref}: no pin table ({db_note})")
        print(pn.table(circ, ref, sets, needs, outputs))
        print(f"\npin names: {db_note}")
        print(f"next: net lines for {ref}'s signals and a `needs` line for each that may move; the board's pass is `sch pins --search` once the connectors and {ref} are put")
        return 0
    try:
        from pcb import kicad as pk
    except ImportError:
        raise SystemExit("sch pins reads the board through pcb, which is not importable beside sch")
    board_data = pk.load(board)
    try:
        from pcb.cli import _unplaced           # the parts still where `pcb seed` dropped them
        seeded = _unplaced(board, board_data)
    except ImportError:
        seeded = set()
    unplaced = seeded - {ref}
    if ref in seeded:
        # measured from the seed's pile, off the board, every move is noise
        # (r1-place#8: eight moves proposed for a U1 120 mm off the outline)
        put = f'pcb put {board} "put {ref} X Y DEG"'
        if getattr(a, "search", False) or getattr(a, "apply", False):
            raise SystemExit(f"{ref} is still where pcb seed dropped it, off the board: the search would measure the pile. "
                             f"Put it first ({put}, after the connectors), then sch pins --search")
        print(f"warning: {ref} is still where pcb seed dropped it, off the board: these lengths are the pile's; {put} first")
    power_ = {n.name for n in circ.nets if n.power}
    lines = pn.measure(board_data, ref, power_, names, unplaced)
    drawn = {l.net for l in lines}
    blind = sorted(n for n in {board_data.nets.get(p.net, "") for p in next(c for c in board_data.components if c.ref == ref).pads
                               if p.net > 0} - drawn - power_ if n and not n.startswith("unconnected")
                   and any(board_data.nets.get(k, "") == n for k in pn.reach(board_data, ref, power_)))
    if blind:
        print(f"not drawn: {', '.join(blind)}: each reaches only parts still at the seed's spot; put them (or the series part's far end) first")
    pn.check_roles(lines, sets, needs, outputs)
    print(pn.render(lines, ref, db_note))
    for line in pn.remap_lines(circ.parts[ref].comp):
        print(line)
    if getattr(a, "search", False) or getattr(a, "apply", False):
        from . import pinsearch as ps
        power = {n.name for n in circ.nets if n.power}
        nets, pad_xy, held = ps.problem(board_data, ref, lines, sets, needs, outputs, power, unplaced)
        assign, _steps, before, after = ps.search_best(nets, pad_xy, held, sets)
        print()
        print(ps.render(nets, assign, before, after, names))
        moves = ps.net_moves(nets, assign)
        if not getattr(a, "apply", False):
            comp = next(c for c in board_data.components if c.ref == ref)
            connectors = {r for r, q in circ.parts.items() if q.kind == "connector"}
            _scored, unknown = ps.fixed_nets(board_data, ref, lines, needs, connectors, power, unplaced)
            table, best = ps.render_turns(ps.turns(board_data, ref, lines, sets, needs, outputs, power, unplaced=unplaced,
                                                   connectors=connectors), ref, getattr(comp, "angle", 0.0), unknown)
            print()
            print(table)
            if best >= 0:
                print(f"turn first: pcb put {board} \"rot {ref} {best}\", then sch pins --search again")
        if getattr(a, "apply", False) and moves:
            from . import pinapply as pa
            sym = {q.number: q.name for q in circ.parts[ref].comp.symbol.pins}
            gives = {(n.name, pos): sig for n in nets for pos, sig in n.gives.items()}
            new, notes = pa.rewrite(pj.circuit.read_text(errors="replace"), ref, moves, sym, names, gives)
            pj.circuit.write_text(new)
            print(f"wrote {len(moves)} moves into {pj.circuit}")
            for note in notes:
                print(f"note: {note}")
            print(f"next: sch build {pj.circuit} --for kicad, sch review on the MCU tile, then pcb update {pj.sheet('kicad')}")
            print(f"undo: git checkout -- {pj.circuit}")
        elif getattr(a, "apply", False):
            print(f"nothing to apply: no move lowers the crossings or saves {ps.WORTH_MM:g} mm of line")
        else:
            print("nothing written; --apply writes these moves into the circuit file")
    return 0


def cmd_check(a) -> int:
    from . import circuit as cf, check, scene
    src = Path(a.sheet)
    # the circuit first: it says each part's kind, so the reader draws every
    # extent the way the placer claimed it, and the vocabulary predicates
    # take a pin's net by (ref, pin) from it -- never off the sheet, where
    # an unlabelled net is called N$0 (docs/vocabulary.md)
    circ = cf.load(Path(a.circuit), lambda l, u="": _fetch(l, u, with_3d=False)) if a.circuit else None
    kinds = {ref: p.kind for ref, p in circ.parts.items()} if circ else None
    sc, nets, wire_errs = _read(src, kinds=kinds, circuit=circ)
    # What this reader cannot answer is said out loud, never left as an
    # empty list: a caller grepping the output for a finding would read a
    # traceback as a clean sheet -- a whole block library was called clean
    # that way.
    findings, notes, warns = [], [], []
    findings += [f"wires:   {e}" for e in wire_errs] + [f"overlap: {c}" for c in scene.collisions(sc)]
    findings += [f"rails:   {e}" for e in check.rail_orientation(sc, circ)]
    if circ is not None:
        findings += [f"nets:    {e}" for e in check.compare_nets(nets, circ)]
        if src.suffix.lower() == ".kicad_sch":
            from . import kicad_in
            findings += [f"lcsc:    {e}" for e in kicad_in.lcsc_findings(src, circ)]
        findings += [f"ports:   {e}" for e in check.boxed_rails(sc, circ)]
        findings += [f"flags:   {e}" for e in check.terminals_drawn(sc, circ)]
        findings += [f"ports:   {e}" for e in check.plain_labels(sc, circ)]
        findings += [f"vocab:   {e}" for e in check.vocabulary(sc, circ)]
        hdr_fail, hdr_warn = check.header_findings(circ)
        findings += [f"header:  {e}" for e in hdr_fail]
        warns = [f"header:  {e} (a warning)" for e in hdr_warn]
    else:
        notes.append("nets:    no circuit file given, so nets, part numbers and rail declarations "
                     "were not compared: `sch check SHEET CIRCUIT.txt`")
    if src.suffix.lower() == ".kicad_sch":
        from .kicad_out import parts_shadows
        shadow = parts_shadows(src.parent)
        if shadow:
            warns.append(f"library: {' and '.join(shadow)} name the design's own copy PARTS, which hides the main library "
                         f"(KiCad's global PARTS) from this design: `sch fix {src.name} --tables` renames it to the design's name (a warning)")
    for n in notes:
        print(n, file=sys.stderr)
    print("\n".join(findings) if findings else "clean")
    if warns:
        print("\n".join(warns))
    return 1 if findings else 0


def sheet_parts(src: Path) -> dict:
    """ref -> SheetPart from a saved sheet: the KiCad pull's view for a
    .kicad_sch. Anything else is a ValueError, not a traceback."""
    if src.suffix.lower() == ".kicad_sch":
        from . import kicad_in
        return kicad_in.SheetView(src).parts()
    raise ValueError(f"no parts reader for a {src.suffix} sheet; `sch bom` takes a .kicad_sch")


def _sheet_dnp(src: Path, flag: str = "dnp", value: str = "yes") -> set[str]:
    """The refs a KiCad sheet marks DNP, (dnp yes) on the symbol; with
    flag="in_bom", value="no", the refs it leaves off the BOM. None from
    any other sheet; power symbols (#) never."""
    if src.suffix.lower() != ".kicad_sch":
        return set()
    from . import sexpr
    out = set()
    for n in sexpr.parse(src.read_text(encoding="utf-8"))[0]:
        if isinstance(n, list) and n and n[0] == "symbol":
            d = sexpr.get(n, flag)
            if d is not None and str(d[1]) == value:
                ref = next((str(p[2]) for p in sexpr.find(n, "property") if len(p) > 2 and str(p[1]) == "Reference"), "")
                if ref and not ref.startswith("#"):
                    out.add(ref)
    return out


def cmd_bom(a) -> int:
    """The BOM the way JLC reads it, from the saved sheet: the file is the
    truth for what is on it, so the BOM comes from nowhere else. A part
    the sheet marks DNP is left out of the rows and the quantities (in an
    .xlsx, a "Not fitted" sheet lists it); a part it marks (in_bom no) and
    not DNP is in neither. Refused while any part number
    is not its value -- that BOM orders the wrong part."""
    from . import sheet as sh
    src = Path(a.sheet)
    pj = project(src)
    try:
        parts = sheet_parts(src)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    wrong, unfiled = sh.identity_findings(parts, sh.library_lookup())
    dnp = _sheet_dnp(src)
    circ = type("C", (), {"parts": sh.bom_parts(parts), "dnp": dnp, "holes": _sheet_dnp(src, "in_bom", "no") - dnp})()
    rows, unfitted = bom_rows(circ), bom_rows(circ, fitted=False)
    print(f"{'LCSC':10} {'qty':>3}  {'designators':28} {'comment':14} {'MPN':26} package")
    for lcsc, refs, comment, pkg, qty, mpn, _ in rows:
        print(f"{lcsc or '-':10} {qty:>3}  {refs:28} {comment:14} {mpn:26} {pkg}")
    for lcsc, refs, comment, pkg, qty, mpn, _ in unfitted:
        print(f"{lcsc or '-':10} {qty:>3}  {refs:28} {comment:14} {mpn:26} {pkg}   not fitted")
    for w in wrong:
        print(f"WRONG: {w}", file=sys.stderr)
    if unfiled:
        print(f"not filed: {', '.join(unfiled)}", file=sys.stderr)
    if wrong and not a.force:
        print(f"NOT WRITTEN: {len(wrong)} part number(s) are not their value; fix the circuit file and `sch fix --parts`, or --force", file=sys.stderr)
        return 1
    out = Path(a.out) if a.out else pj.bom
    if out.suffix.lower() == ".csv":
        import csv
        with out.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(BOM_HEADERS)
            w.writerows(rows)
        if unfitted:
            print(f"not fitted, left out of {out.name}: {', '.join(r[1] for r in unfitted)}", file=sys.stderr)
    else:
        try:
            _bom_xlsx(rows, out, unfitted)
        except ImportError:
            print("openpyxl is not installed; write a .csv (-o NAME.csv)", file=sys.stderr)
            return 2
    print(f"wrote {out}", file=sys.stderr)
    return 0


def cmd_pull(a) -> int:
    """The pull, then its report (pull_report): the sheet and its save
    time, Changed, Needs you, Next. What the pull printed
    is --verbose, printed first and unchanged; without it, it is held
    back and shown only when the pull refuses or dies. A caller that
    builds its own Namespace (pluck, adopt) gets the verbose lines, which
    it may read."""
    import contextlib, io
    from . import pull_report as pr
    verbose = getattr(a, "verbose", True)
    rep: dict = {}
    if verbose:
        rc = _pull(a, rep)
    else:
        held = io.StringIO()
        try:
            with contextlib.redirect_stdout(held), contextlib.redirect_stderr(held):
                rc = _pull(a, rep)
        except BaseException:
            sys.stderr.write(held.getvalue())
            raise
        if rc != 0:
            sys.stderr.write(held.getvalue())
    if rc != 0 or "after" not in rep:
        return rc
    lines, electrical = pr.changed(rep["before"], rep["after"], rep.get("pin_map") or {})
    need = pr.needs(rep.get("findings", []), rep.get("flag_notes", []), rep.get("extra", []))
    board = rep["pj"].board(rep.get("target", "kicad"))
    nxt = "pcb update if the board should follow" if electrical and board.is_file() else ""
    moved = []
    if rep.get("layout") and "drawn_before" in rep:
        try:
            moved = pr.drawing(rep["drawn_before"], json.loads(Path(rep["layout"]).read_text()))
        except (OSError, ValueError):
            moved = []
    if verbose:
        print()
    print(pr.render(rep.get("header") or pr.header(rep["pj"].name, rep["sheets"]), lines, need, nxt, moved))
    return 0


def _pull_live(a, dch: Path, rep: dict) -> int:
    """`sch pull --live`: the sheet as the open pinned KiCad 11 editor has
    it, saved or not, read through the API door (live.image) into a design
    image under build/sch/live/pull/, and the pull run there against copies
    of the circuit file and the layout. Nothing of the design is written:
    the report says what a pull of the saved file would change. The file
    stays the source of truth; KiCad's save is what a pull reads."""
    import argparse
    from . import live
    pj = project(dch)
    sheet = dch if dch.suffix.lower() == ".kicad_sch" else pj.sheet("kicad")
    if not sheet.is_file():
        print(f"no KiCad sheet for {pj.name}: `sch build {pj.circuit} --for kicad` first", file=sys.stderr)
        return 2
    img, named, counts = live.image(pj, sheet, a.socket)
    when = datetime.now().strftime("%H:%M")
    print(f"editor:  {a.socket} has {sheet.name} open ({counts})")
    print(f"image:   {img}; the pull runs there")
    ns = argparse.Namespace(sheet=str(img), layout=None, force=True, verbose=getattr(a, "verbose", True), live=False, socket=a.socket)
    rc = _pull(ns, rep)
    rep.update(pj=pj, extra=list(rep.get("extra", [])) + named,
               header=f"Read the {pj.name} sheet from the editor on {a.socket} at {when}, as it stands there, saved or not.\n"
                      f"Nothing written: a pull writes from the file KiCad saves.")
    return rc


def _pull(a, rep: dict) -> int:
    from .pull_report import snapshot
    dch = Path(a.sheet)
    if getattr(a, "live", False):
        return _pull_live(a, dch, rep)
    pj = project(dch)
    layout = Path(a.layout) if a.layout else pj.layout
    circ = pj.circuit
    if not circ.exists() and layout.exists() and json.loads(layout.read_text()).get("circuit"):
        circ = Path(json.loads(layout.read_text())["circuit"])       # a circuit built with -o from elsewhere
    rep.update(pj=pj, before=snapshot(circ))
    from . import drawn
    placed_before = (drawn.read(layout).get("placements") or {})
    try:
        rep.update(layout=layout, drawn_before=json.loads(layout.read_text()) if layout.exists() else {})
    except (OSError, ValueError):
        pass
    if dch.suffix.lower() == ".kicad_sch":
        rc = _pull_kicad(a, dch, pj, layout, circ, rep)
        if rc == 0:
            _mark_pulled(layout, placed_before)
            _record_moves(layout, rep.get("drawn_before"))
        return rc
    print(f"sch pull takes a .kicad_sch; {dch.name} is not one", file=sys.stderr)
    return 2


def _record_moves(layout: Path, before: dict | None) -> None:
    """What this pull moved, under `pulled.moved` in layout.json: the
    replay after it carries each drafter answer across a tile where
    nothing moved and reopens one where something did (review.after_pull)."""
    from .pull_report import moves
    try:
        d = json.loads(layout.read_text())
    except (OSError, ValueError):
        return
    if d.get("pulled") is None:
        return
    d["pulled"]["moved"] = moves(before or {}, d)
    layout.write_text(json.dumps(d, indent=1))


def _mark_pulled(layout: Path, before: dict) -> None:
    """by=pull on every block the pull drew a part of somewhere new: a part
    new to the layout, or one the person moved, turned or mirrored."""
    from . import drawn
    data = drawn.read(layout)
    def same(p, q):                             # a pull reads -90 deg back as 270
        turn = ((p.get("angle") or 0) - (q.get("angle") or 0)) % (2 * math.pi)
        return (abs(p["x"] - q["x"]) < 0.01 and abs(p["y"] - q["y"]) < 0.01
                and min(turn, 2 * math.pi - turn) < 1e-3 and bool(p.get("hflip")) == bool(q.get("hflip")))
    refs = [r for r, p in (data.get("placements") or {}).items() if r not in before or not same(before[r], p)]
    if refs:
        units = drawn.mark(data, refs, "pull", "pull")
        layout.write_text(json.dumps(data, indent=1))
        print(f"drawn:   {len(units)} block(s) drawn by the pull: {', '.join(units)}", file=sys.stderr)


def cmd_tidy(a) -> int:
    from . import tidy
    from .status import registered
    folders = [f for _, f in registered()] if a.all else [Path(a.design)]
    rc = 0
    for folder in folders:
        try:
            pj = project(folder)
        except SystemExit as e:
            print(f"{folder}: {e}", file=sys.stderr); rc = 1
            continue
        moves = tidy.plan(pj)
        pending = tidy.unpromoted(pj)
        print(f"{pj.name}  {folder}" + ("" if moves or pending else "  tidy"))
        for line in tidy.lines(pj, moves):
            print("  " + line)
        if moves and not a.dry:
            tidy.apply(pj, moves)
            print(f"  moved {len(moves)}")
        for line in tidy.hand_over(pj, a.dry, force=a.hand_over):       # after the moves: a root copy has gone to its folder by now
            print("  " + line)
    return rc


def cmd_card(a) -> int:
    from . import card as cd
    pj = project(a.design)
    card = cd.draft(pj)
    if a.note:
        card["note"] = a.note
    if a.ok:
        card["ratified"] = True
        card["source"]["ratified"] = datetime.now().strftime("%Y-%m-%d")
    pj.card.parent.mkdir(parents=True, exist_ok=True)
    pj.card.write_text(json.dumps(card, indent=1))
    print(cd.say(card))
    print(f"wrote {pj.card}")
    return 0


def cmd_paste(a) -> int:
    from . import paste as ps
    if a.lines:
        return _paste_lines(a)
    if not a.block:
        print("sch paste DESIGN BLOCK TERMINAL=NET ...; or sch paste DESIGN --lines [BLOCK ...] for the blocks it has", file=sys.stderr)
        return 2
    wiring = {}
    for w in a.wiring:
        if "=" not in w:
            print(f"wiring is TERMINAL=NET, not {w!r}", file=sys.stderr); return 2
        t, n = w.split("=", 1); wiring[t] = n
    why = _raw_refusal(Path(a.design), 'paste', 'sch paste {design} BLOCK, then the build draws it')
    if why:
        print(why, file=sys.stderr)
        return 2
    if Path(a.design).suffix.lower() == ".kicad_sch":
        # a sheet the tool never built: the block's drawing copied in as drawn (kicad_paste.py)
        from .kicad_paste import paste as paste_sheet
        return paste_sheet(Path(a.design), a.block, wiring, at=tuple(a.at) if a.at else None, name=a.as_)
    pj = project(a.design)
    why = _pages_refusal(pj, 'paste')
    if why:
        print(why, file=sys.stderr)
        return 2
    undo = _keep_pair(pj, "paste")
    try:
        notes = ps.paste(pj.circuit, a.block, wiring, pj.layout, name=a.as_)
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr); return 1
    for n in notes:
        print(n)
    for line in pj.circuit.read_text(encoding="utf-8").splitlines():
        w = line.split()
        if len(w) >= 3 and w[0] == "part" and w[2].upper().startswith("NOPART-"):
            print(f"NO PART: {w[1]} {w[2]}: the parts library has no part for this position; it is drawn, and still to pick")
    print(f"wrote {pj.circuit}\nnext: sch build {pj.circuit} --for {json.loads(pj.layout.read_text()).get('target', 'kicad') if pj.layout.exists() else 'kicad'}")
    if undo:
        print(undo)
    return 0


def _paste_lines(a) -> int:
    """sch paste DESIGN --lines [NAME ...]: the board lines of the blocks the
    design pasted, brought from the library (sch/blocklines.py)."""
    from . import blocklines
    names = ([a.block] if a.block else []) + list(a.wiring)
    pj = project(a.design)
    undo = None if a.dry else _keep_pair(pj, "paste-lines")
    try:
        notes = blocklines.bring(pj.circuit, names or None, dry=a.dry)
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr); return 1
    for n in notes:
        print(n)
    if not a.dry and any(n.startswith("wrote ") for n in notes):
        print(f"next: pcb propose reads the lines; sch status {pj.circuit}")
        if undo:
            print(undo)
    return 0


def cmd_blocks(a) -> int:
    from . import card as cd
    cards = cd.blocks()
    if not cards:
        print(f"no cards under {cd.LIBRARY}")
        return 0
    for c in cards:
        env = "; ".join(f"{t}: {v}" for t, v in c["envelope"].items() if t != "datasheet")
        print(f"{c['name']:24} {c['headline']}" + (f"  [{env}]" if env else "") + ("" if c["ratified"] else "  (draft)"))
        said = _first_sentence(c.get("note") or "")
        if said:
            print(f"{'':24} {said}")
    return 0


def _first_sentence(note: str) -> str:
    """A card's note opens with what the block is for and where it stops; the list
    prints that sentence under the headline. A full stop ends it only before a
    space, so 3.3 V and 42.1 V stay whole."""
    note = " ".join(note.split())
    end = note.find(". ")
    return note if end < 0 else note[:end + 1]


def cmd_pluck(a) -> int:
    sheet = Path(a.sheet)
    out = Path(a.out)
    if sheet.suffix.lower() != ".kicad_sch":
        print(f"sch pluck takes a .kicad_sch; {sheet.name} is not one", file=sys.stderr)
        return 2
    return _pluck_kicad(sheet, a.refs, out, out.name)


def _block_erc(pro: Path) -> None:
    """`pin_not_driven` is a warning in a block, for the reason
    `power_pin_not_driven` already is: a terminal is driven by whatever
    the design puts on it, and there is no design here. A whole design
    keeps it an error -- an input nothing drives is a real finding
    there. Without this every cut block reads as failing its own gate
    (the USB block's clamp outputs), and a gate that cries wolf on
    every block is a gate nobody reads."""
    try:
        data = json.loads(pro.read_text())
    except (OSError, ValueError):
        return
    data.setdefault("erc", {}).setdefault("rule_severities", {})["pin_not_driven"] = "warning"
    pro.write_text(json.dumps(data, indent=2) + "\n")


def _terminal_of(circ, text: str):
    """The name of this sheet's own terminal the pin an ERC line names sits on, or
    None. `Symbol U1 Pin 2 [-, Input, Line]` is KiCad's wording; the sheet's refdes is
    the whole part's, so both units of a split one are asked."""
    import re as _re
    terms = {n for n, (d, _c) in (getattr(circ, "terminals", None) or {}).items() if d in ("in", "inout")}
    m = _re.search(r"Symbol (\S+) Pin (\S+)", text or "")
    if m is None or not terms:
        return None
    ref, num = m.group(1), m.group(2)
    for r, p in circ.parts.items():
        if r != ref and (getattr(p, "base_ref", "") or r) != ref:
            continue
        n = circ.net_of(r, num)
        if n is not None and n.name in terms:
            return n.name
    return None


def _open_drain_on(circ, text: str):
    """'U1.6 PWRGD' when the net of the pin an ERC line names carries an
    open-collector or open-emitter output of another pin, else None. Off
    with SCH_ERC_OPEN_DRAIN=0."""
    import re as _re
    if os.environ.get("SCH_ERC_OPEN_DRAIN", "1") == "0":
        return None
    m = _re.search(r"Symbol (\S+) Pin (\S+)", text or "")
    if m is None:
        return None
    ref, num = m.group(1), m.group(2)
    for r, p in circ.parts.items():
        if r != ref and (getattr(p, "base_ref", "") or r) != ref:
            continue
        n = circ.net_of(r, num)
        if n is None:
            continue
        for r2, n2 in n.pins:
            if (r2, n2) == (r, num):
                continue
            q = next((q for q in circ.parts[r2].comp.symbol.pins if q.number == n2), None)
            if q is not None and getattr(q, "kicad_type", "") in ("open_collector", "open_emitter"):
                return f"{r2}.{n2} {q.name}"
    return None


def _joined_on(circ, text: str):
    """The net a `pin_to_pin` ERC line's two pins share when the circuit file
    says `joined NET` of it, else None. Both pins are read off KiCad's text
    (`[Symbol U1 Pin 6 [Output, Line]; Symbol U1 Pin 7 [Output, Line]]`), each
    on the whole part or a unit of it, and both must be on that one net."""
    import re as _re
    joined = getattr(circ, "joined", None) or set()
    pins = _re.findall(r"Symbol (\S+) (?:Hidden pin|Pin) (\S+)", text or "")
    if not joined or len(pins) != 2:
        return None
    on = []
    for ref, num in pins:
        nets = {n.name for r, p in circ.parts.items() if r == ref or (getattr(p, "base_ref", "") or r) == ref
                for n in [circ.net_of(r, num)] if n is not None}
        on.append(nets)
    common = on[0] & on[1] & joined
    return min(common) if common else None


def _stack_on_no_net(circ, text: str):
    """(refdes, the stack's pin numbers) when the pin an ERC line names is one
    of a stack that is on no net, else None.

    KiCad's no-connect X marks a node, not a pin, so an X on a node carrying
    more than one pin is "a pin with a no connection flag is connected"
    (kicad_out.write): a stack left on no net carries no mark, and KiCad then
    says `pin_not_connected` about every pad of it. That is the whole of the
    case -- 20 parts of the public library drawn alone, a FET's source pads, a
    crystal's case pins, an opto's spare leads -- and `circuit.load` has
    already said it in the tool's own words. Sorted as expected here, and only
    here: a pin that is not in a stack, or a stack with a net on it, is a
    finding like any other. `Symbol U1 Pin 5` and `Symbol U1 Hidden pin 2` are
    both KiCad's wording; the sheet's refdes is the whole part's, so both units
    of a split one are asked."""
    import re as _re
    from . import pinstack
    m = _re.search(r"Symbol (\S+) (?:Hidden pin|Pin) (\S+)", text or "")
    if m is None:
        return None
    ref, num = m.group(1), m.group(2)
    for r, p in circ.parts.items():
        if r != ref and (getattr(p, "base_ref", "") or r) != ref:
            continue
        g = pinstack.members(p, num)
        if len(g) > 1 and all(circ.net_of(r, n) is None for n in g):
            return r, g
    return None


def _terminals(circ: Path) -> dict:
    """{net: (direction, caption)} from a circuit file's flag lines, less
    the rails: a power net is drawn as its symbol, never as a port."""
    import re
    if not circ.is_file():
        return {}
    text = circ.read_text()
    power = {w for l in text.splitlines() if l.startswith("power ") for w in l.split()[1:]}
    out = {}
    for line in text.splitlines():
        m = re.match(r'flag (\S+) (\S+)\s*"([^"]*)"', line.strip())
        if m and m.group(1) not in power:
            out[m.group(1)] = (m.group(2), m.group(3))
    return out


def _pluck_kicad(sheet: Path, refs: list[str], out: Path, name: str) -> int:
    """pluck from a KiCad sheet: the drawing is kept and the rest is cut
    away (kicad_cut), sheet and board both, because a KiCad design that
    reached a board is the one worth plucking and its geometry is the
    thing being kept. It never rewrites anything it did not have to."""
    import shutil
    from . import kicad_cut, kicad_in, sync
    if not refs:
        print("pluck from a KiCad sheet needs the parts: the whole sheet is already the design", file=sys.stderr)
        return 2
    src = project(sheet)
    (out / "docs").mkdir(parents=True, exist_ok=True)
    (out / "kicad").mkdir(parents=True, exist_ok=True)
    from .project import Project; Project(out, name).make_work()
    dest = out / "kicad" / f"{name}.kicad_sch"
    shutil.copy2(sheet, dest)
    board = src.board("kicad")
    dboard = out / "kicad" / f"{name}.kicad_pcb"
    if board.is_file():
        shutil.copy2(board, dboard)
    for side in ("sym-lib-table", "fp-lib-table", "PARTS.kicad_sym"):
        if (sheet.parent / side).is_file():
            shutil.copy2(sheet.parent / side, out / "kicad" / side)
    src_pro = sheet.with_suffix(".kicad_pro")
    if src_pro.is_file():
        shutil.copy2(src_pro, out / "kicad" / f"{name}.kicad_pro")
        _block_erc(out / "kicad" / f"{name}.kicad_pro")
    notes: list[str] = []
    try:
        notes += kicad_cut.cut_sheet(dest, refs, title=name, block=name.split("-")[0].upper())
        if board.is_file():
            notes += kicad_cut.cut_board(dboard, refs)
        else:
            notes.append("no KiCad board beside the sheet: the block places a schematic only")
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    circ = out / "docs" / f"{name}.txt"
    if not circ.exists():
        view = kicad_in.SheetView(dest, None)
        sheet_flags, _ = view.flags()
        notes += sync.write_circuit(circ, view, name, dest.name,
                                    blocks=view.blocks(), flags=sheet_flags)
        notes.append(f"{circ.name} has no plan paragraph yet: write one before anything builds it")
    notes += kicad_cut.ports_from_labels(dest, _terminals(circ))

    # The drawing record. A cut moves nothing, so the block's sheet sits in
    # the donor's own coordinates and the donor's frame is the block's frame
    # (measured on node board: its two blocks carry node board's 25.4, -15.24). With
    # it seeded, `sch pull` reads the cut sheet; without it pull refuses for
    # want of a frame and `sch build` -- the only other way to write one --
    # draws over the very geometry the pluck kept.
    lay = out / "build" / "sch" / "layout.json"
    frame, seeded = None, {}
    if src.layout.is_file():
        donor = json.loads(src.layout.read_text())
        frame = donor.get("kicad_frame")
        # The kept parts where the donor had them. A pull with no frame to
        # read measures one by voting each placed part's offset between the
        # sheet and the layout, so these placements are what lets it: they
        # are the same numbers, the cut having moved nothing. A donor that
        # never recorded a frame (keys) is plucked from all the same.
        seeded = {r: pl for r, pl in (donor.get("placements") or {}).items() if r in set(refs)}
    if not lay.exists() and (frame or len(seeded) >= 2):
        seed = {"circuit": str(circ.resolve()), "placements": seeded, "blocks": {},
                "pinned_ports": [], "wires": [], "target": "kicad"}
        if frame:
            seed["kicad_frame"] = frame
        lay.write_text(json.dumps(seed, indent=1))
        notes.append((f"frame {frame[0]}, {frame[1]} from {src.name}, whose coordinates this sheet keeps"
                      if frame else
                      f"{src.name} recorded no frame, so the pull measures one from "
                      f"{len(seeded)} of the block's parts where the donor had them"))
    elif not lay.exists():
        notes.append(f"{src.name}'s layout.json has neither a frame nor two of these parts, so the block gets "
                     "no drawing record: pull the donor design once, then pluck again")
    for n in notes:
        print(f"  {n}")

    # Pulled twice, which is what `sch paste` asks of a block: the first
    # writes the placements, ports and wires off the cut sheet, the second
    # is the one that proves they settled.
    if lay.is_file():
        import argparse as _ap
        import contextlib, io
        # force: the sheet wins, and on a pluck it is the only thing that can.
        # It was cut from the donor moments ago and carries the circuit file's
        # own flag lines, written into it by ports_from_labels as each port's
        # shape and Note -- which is what a pull reads back. Plucking a second
        # time to draw the ports a new flag line asks for changed both files,
        # and without this that read as a conflict (prog-stdc14).
        pull_args = _ap.Namespace(sheet=str(dest), layout=None, force=True)
        print("  pull 1:")
        if cmd_pull(pull_args) != 0:
            print("  pull refused; the block has no drawing record", file=sys.stderr)
            return 1
        quiet = io.StringIO()
        with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
            rc = cmd_pull(pull_args)
        settled = "already matches the sheet" in quiet.getvalue()
        print(f"  pull 2: {'settled' if settled else 'the second pull changed something -- read it'}")
        if not settled:
            print(quiet.getvalue())

    print(f"wrote {out}")
    # What is left is the part no tool can do. A plucked net wearing another
    # CAD's name for it (N$0) would paste into a design as BUCK_N$0.
    from . import rename as rn
    loose = rn.unnamed_nets(circ) if circ.is_file() else []
    if loose:
        print(f"  {len(loose)} net(s) carry no name of their own: {', '.join(loose)}")
        print(f"    `sch rename {out} {loose[0]} SOMENAME` -- circuit file, labels and layout together")
    print(f"  the title is the block's name and the plan paragraph is a placeholder: both are yours to write")
    bare = [n for n in _bare_terminals(dest, circ)]
    if bare:
        print(f"  {len(bare)} label(s) cross the boundary with no flag line, so the block declares no terminal for them: "
              + ", ".join(bare))
        print(f"    write the flag lines, then `sch pull {dest}` draws each one as a port")
    print(f"  then: `sch card {out}`")
    return 0


def _bare_terminals(sheet: Path, circ: Path) -> list[str]:
    """Labels left on the cut sheet that no `flag` line names and no `power`
    line claims: each is a net leaving the block that its card will not
    mention. A rail is not one -- it is drawn as its symbol and paste keeps
    it by name."""
    from . import kicad_in
    if not circ.is_file():
        return []
    text = circ.read_text()
    power = {w for l in text.splitlines() if l.startswith("power ") for w in l.split()[1:]}
    named = set(_terminals(circ))
    try:
        view = kicad_in.SheetView(sheet, None)
    except Exception:
        return []
    return sorted({str(po.net) for po in getattr(view.c, "ports", [])} - power - named)


def _pages_refusal(pj, verb: str) -> str | None:
    """The refusal for a design of pages, or None.

    The reader and the pull know pages; the writer still draws one
    sheet, and one sheet of a four-page design is not the design. Every verb
    that ends in a build asks here before it writes anything (a rebuild
    once dropped a block's drawing and only then hit build's refusal)."""
    from . import circuit as cf
    try:
        pages = cf.parse(pj.circuit).pages if pj.circuit.is_file() else []
    except ValueError:
        return None                                          # load reports the file's own errors
    if not pages:
        return None
    return (f"refused: {pj.circuit.name} is a design of pages ({', '.join(n for n, _ in pages)}); "
            f"sch {verb} draws one sheet, and native pages are not built yet. Nothing was written. "
            f"sch status {pj.root} says where it stands.")


def _raw_refusal(sheet: Path, verb: str, instead: str) -> str | None:
    """The refusal for a raw-sheet geometry verb on a sheet sch builds, or
    None. A design in shape is edited on the pair (circuit file and layout),
    so the build redraws the tile and the drafter sees it; the raw verbs are
    for a sheet sch never built, a design of pages, and onboarding.
    A raw edit on a built sheet, then a pull, used to come back as the
    person's own drawing."""
    from .kicad_edit import foreign
    if Path(sheet).suffix.lower() != ".kicad_sch" or not Path(sheet).exists():
        return None
    if foreign(Path(sheet)) or _page_of(Path(sheet)):
        return None
    from .kicad_edit import _home
    root = _home(sheet)
    if root.name == "build":                    # the staged sheet in build/sch
        root = root.parent
    return (f"refused: {Path(sheet).name} is a sheet sch builds; sch {verb} on the sheet would change it behind the "
            f"drawing. On the design: {instead.format(design=root)}. Nothing was written.")


def _keep_pair(pj, verb: str) -> str:
    """Before-copies of the circuit file and layout.json, and the undo line
    that puts both back: a verb that writes the pair says how to take it
    back, as pcb's verbs do."""
    import shutil
    pj.make_work()
    cmds = []
    for f in (pj.circuit, pj.layout):
        if f.exists():
            kept = pj.work / f"{f.stem}.before-{verb}{f.suffix}"
            shutil.copy2(f, kept)
            cmds.append(f"cp '{kept}' '{f}'")
    return "undo:    " + " && ".join(cmds) if cmds else ""

def cmd_pack(a) -> int:
    """Set a sheet's blocks out again on the page, each moved whole.

        sch pack DESIGN [--figures] [--dry] [--force]

    The blocks flow left to right, top to bottom in the order their
    `block` lines stand in the circuit file, like words in a paragraph.
    Rows break at the tightest gutter that keeps every tile honest (no
    neighbour's ink inside its window) for the smallest landscape ISO
    page clear of the title block; then the gutters stretch as glue and
    the drawing is centred on the paper (blocks.lay_page; pin-blocks.md,
    The page). Reorder the block lines to change the reading order.

    A fresh `sch build` lays the page this way already. A sheet that
    exists keeps its arrangement through every build, rebuild and edit
    until this verb is run: nothing moves that nobody asked to move.

    Each block moves as `sch edit "move NAME DX DY"` moves one, its parts,
    drawn wires and symbols together, so nothing inside it changes: its
    tile draws the picture it was signed on, and the signature stands.
    `--figures` also sets a block's figures out again inside it, each
    whole, choosing the fewest blocks that reach the smallest page; those
    blocks' tiles change and are open for a look. Without it, pack says
    when it would reach a smaller page. A design of pages is refused, as
    edit refuses one.
    """
    from . import edit, blocks as bl
    pj = project(a.design)
    why = _pages_refusal(pj, "pack")
    if why:
        print(why, file=sys.stderr)
        return 2
    if not pj.layout.exists():
        print(f"sch pack: no layout under {pj.root}; a fresh `sch build {pj.circuit}` lays the page out itself", file=sys.stderr)
        return 2
    layout, _src = edit.load(pj.layout, _fetch)
    edit.reclaim(layout); edit.finish(layout)
    # the reading order is the circuit file's; layout.json keeps the blocks in
    # the order they were first drawn, and a pasted block lands last there
    order = list(bl.blocks_of(layout.circuit))
    have = getattr(layout, "blocks", None) or {}
    groups = {n: [r for r in have[n] if r in layout.placements] for n in order if n in have}
    groups.update({n: [r for r in refs if r in layout.placements] for n, refs in have.items() if n not in groups})
    groups = {n: rs for n, rs in groups.items() if rs}
    if len(groups) < 2:
        print(f"sch pack: {pj.name} draws {len(groups)} block; nothing to set out", file=sys.stderr)
        return 0
    # --figures: a block's figures set out again inside it, each whole; its tile
    # then shows a new drawing, and is open for a look
    figs = {}
    for net_, bs_ in bl.wired_across(layout, groups):
        print(f"pack:    a run of {net_} joins {' and '.join(bs_)}; set apart, each end takes a symbol of its own "
              f"(the edit's check counts one more; --force accepts it)", file=sys.stderr)
    plain = [bl.record(layout, rs, n) for n, rs in groups.items()]
    offsets, paper, notes = bl.lay_page(plain)
    recs = plain
    narrow = any("miss" in n_ for n_ in notes)
    if getattr(a, "figures", False) or narrow:
        # each block as it stands or with its figures set out another way: the
        # set of choices on the smallest page, then the fewest blocks redrawn
        # (each one's signature is spent), then the one that leaves most room
        import itertools
        # a small figure parked off in its block, meeting a bigger one only through
        # flags and symbols, goes beside the pins it meets whenever --figures is
        # asked (bl.satellites): those blocks are redrawn whatever the page
        sats = {n: s_ for n, s_ in ((n, bl.satellites(layout, rs)) for n, rs in groups.items()) if s_}
        alts = {n: bl.refigure(layout, rs) for n, rs in groups.items()}
        # each block's choices: as it stands, its connector beside the pins it
        # meets (satellites), or the shelves set another way (refigure). The
        # smallest page first; then the most connectors brought beside their
        # pins; then the fewest other blocks redrawn; then the most room
        opts = {n: [None] + ([("sat", sats[n])] if n in sats else []) + [("alt", v) for v in alts.get(n) or []]
                for n in groups}
        opts = {n: v for n, v in opts.items() if len(v) > 1}
        names = list(opts)
        best = None
        for pick in itertools.product(*[opts[n] for n in names]):
            chosen = {n: c for n, c in zip(names, pick) if c is not None}
            ch = {n: c[1] for n, c in chosen.items()}
            nsat = sum(1 for c in chosen.values() if c[0] == "sat")
            rs_ = [bl.record(layout, rs, n, ch.get(n)) for n, rs in groups.items()]
            off_, pap_, notes_ = bl.lay_page(rs_)
            key = (bl.papers().index(tuple(pap_)) if tuple(pap_) in bl.papers() else 99,
                   -nsat, len(ch) - nsat, round(bl.page_fill(rs_, pap_), 3))
            if best is None or key < best[0]:
                best = (key, ch, rs_, off_, pap_, notes_)
        if getattr(a, "figures", False):
            _, figs, recs, offsets, paper, notes = best
        elif best[4] != paper:
            notes.append(f"page:    {best[4][0]} with `sch pack {Path(pj.root).resolve()} --figures`: it sets the figures of "
                         f"{', '.join(sorted(best[1]))} out again inside their blocks, and their tiles open for a look")
    for n_ in notes:
        print(n_, file=sys.stderr)
    G = edit.G
    steps = {n: (round(dx / G), round(dy / G)) for n, (dx, dy) in offsets.items()}
    kept = getattr(layout, "kicad_frame", None)
    if all(v == (0, 0) for v in steps.values()) and kept and tuple(kept[2]) == tuple(paper) and (kept[0], kept[1]) == (0.0, 0.0):
        print("pack:    the blocks already stand in reading order on their page; nothing moved", file=sys.stderr)
        return 0
    # the set in its new shape lands clear of the sheet as it stands, and stays
    # there; the page's frame is moved instead, by the same whole grids, so the
    # drawing stands on the paper where lay_page set it. Moved onto the old
    # sheet one by one, a block landed on one that had not moved yet, or on a
    # symbol the router will stand somewhere else once every block is down
    wins = {r["name"]: r["win"] for r in recs}
    right = max(b[2] for b in wins.values())
    far = max(0, round((right - min(wins[n][0] + offsets[n][0] for n in wins)) / G) + 40)
    # ... and once every block stands clear, each comes back the same whole grids:
    # the sheet it left is empty by then and lay_page's places do not meet, so
    # the frame stays at the origin. Leaving the set out there moved the page
    # thousands of mm on every pack (dock-mini-simple's R1 at x 2331, then
    # 85148, then 172813 mm), and the next pack measured from there
    frame = (0.0, 0.0, tuple(paper))
    # by its parts, not its name: layout.json's list of a block can name a part the circuit dropped
    name = lambda n: ",".join(groups[n]) + ("," if len(groups[n]) == 1 else "")
    lines = [f"move {name(n)} {dx + far} {dy}" for n, (dx, dy) in steps.items() if n not in figs]
    back = [f"move {name(n)} {-far} 0" for n in steps if n not in figs]
    for n, (fl, fm) in figs.items():
        dx, dy = steps[n]
        for k, f in enumerate(fl):
            fx, fy = fm.get(k, (0.0, 0.0))
            lines.append(f"move {','.join(f)}{',' if len(f) == 1 else ''} {dx + far + round(fx / G)} {dy + round(fy / G)}")
            back.append(f"move {','.join(f)}{',' if len(f) == 1 else ''} {-far} 0")
        print(f"pack:    block-{n}: its {len(fl)} figures set out again; its tile shows a new drawing and is open "
              f"until the drafter looks (sch_review), its old signature does not hold", file=sys.stderr)
    lines += back if far else []
    print(f"pack:    {paper[0]}; " + "; ".join(f"{n} {dx} {dy}" for n, (dx, dy) in steps.items() if (dx, dy) != (0, 0)) + " (grids)",
          file=sys.stderr)
    import argparse as _ap
    return cmd_edit(_ap.Namespace(layout=a.design, commands=[], more=lines, dry=getattr(a, "dry", False), force=getattr(a, "force", False),
                                  count_moves=False, verb="pack", frame=frame))


def cmd_rebuild(a) -> int:
    """Drop one block's drawing and let the build draw that block only.
    When the block's `draw` lines name some of its parts, only those are
    dropped and drawn again; the rest of the block stays as drawn. Of those
    lines, only the ones the drawing does not honour yet (layout.json's
    `draw_lines`, written by each build) count; with none new, all do.

    Not new placement code: a build already keeps every part that has a
    placement and places only the rest (`--keep`, the default). So a
    rebuild is a deletion -- the block's placements, the ports on its
    pins and the wires between them come out of layout.json, and the
    build that follows finds exactly that hole to fill.

    `pulled` goes with them. It marks a drawing as a person's, which
    makes the build refuse to place at all; a rebuild is the one time
    placing is what was asked for. The block's own adoptions go too;
    every other part keeps the symbol it was adopted with. Everything outside the block still has
    a placement, so it is replayed, not redrawn.

    A block pasted from the library is drawn again as the library block
    draws it, never by the placer: the placer drew the svf block as nine
    islands joined by labels (run 3). A `draw` line or `sch edit`
    changes part of it.

    layout.json is the tool's: a drawing that came out wrong is redrawn
    here or moved by `sch edit`, not patched by hand. A python patch of
    the OnBoard hub's layout skipped the placer's rules and hid the bug
    the placer should have fixed.
    """
    from . import circuit as cf
    pj = project(a.circuit)
    why = _pages_refusal(pj, "rebuild")
    if why:
        print(why, file=sys.stderr)
        return 2
    circ = cf.load(pj.circuit, lambda l, u="": _fetch(l, u, with_3d=False))
    names = dict(getattr(circ, "blocks", None) or {})
    raw_blocks = a.block if isinstance(a.block, list) else [a.block]
    blocks = list(dict.fromkeys(b.strip() for item in raw_blocks for b in str(item).split(",") if b.strip()))
    missing = [b for b in blocks if b not in names]
    if not blocks or missing:
        bad = missing[0] if missing else ""
        print(f"refused: no block {bad!r} in {pj.circuit.name}; it has "
              + (", ".join(sorted(names)) or "none"), file=sys.stderr)
        return 1
    if not pj.layout.exists():
        print(f"refused: {pj.layout} does not exist; there is nothing to rebuild part of", file=sys.stderr)
        return 1
    # a `draw` line naming parts of the block is the change asked for: only
    # those parts are drawn again, the rest of the block stays as drawn. A
    # rebuild of the whole block for one cap's line threw away the pasted
    # drawing that had been accepted, and F1/D2 fell to the spare row.
    # .. and only the lines the drawing does not honour yet (layout.json's
    # draw_lines): one new line took every draw line's parts in the block with
    # it, and thermo's USB corner was drawn again for R2 and D1 (run 2)
    d = json.loads(pj.layout.read_text())
    from . import drawn as _drawn
    _pl = d.get("placements") or {}
    refs: set = set()
    block_refs: dict[str, set] = {}
    block_asked: dict[str, set] = {}
    shapes_before: dict[str, object] = {}
    rebuilt_at: dict[str, list] = {}
    for blk in blocks:
        brefs = set(names[blk])
        shapes_before[blk] = _block_shape(_pl, brefs)
        lines, recorded = _drawn.new_draw_rules(d, circ, brefs)
        asked = {x for r in lines for x, _p in r.refs[:r.parts] if x in brefs}
        if asked:
            brefs = asked
            if not recorded:
                print(f"rebuild: {pj.layout.name} has no record of the draw lines its drawing honours; "
                      f"taking the block's last one as the new line: draw {_drawn.draw_key(lines[0])}", file=sys.stderr)
        block_refs[blk] = brefs
        block_asked[blk] = asked
        refs |= brefs
        # where the block stood, for the build to put it back there when it still
        # fits: set beside the rest instead, a rebuilt MCU left a hole in the
        # middle of the keys' page and the page grew from A2 to A1
        _first = next((r for r in names.get(blk) or () if r in _pl), None)
        if _first is not None and brefs == set(names.get(blk) or ()):
            rebuilt_at[blk] = [_first, _pl[_first]["x"], _pl[_first]["y"]]
    before = (len(_pl),
              len(d.get("pinned_ports") or []) + len(d.get("ports") or []),
              len(d.get("wires") or []))
    if rebuilt_at:
        d["rebuilt_at"] = rebuilt_at
    d["placements"] = {r: v for r, v in (d.get("placements") or {}).items() if r not in refs}
    for key in ("ports", "pinned_ports"):
        if key in d:
            d[key] = [q for q in d[key] if (q.get("pin") or [None])[0] not in refs]
    def _touches(w):
        for e in (w.get("end1"), w.get("end2")):
            if isinstance(e, list) and len(e) > 1 and e[0] in ("pin", "port") and e[1] in refs:
                return True
        return False
    kept_wires, dropped = [], 0
    for w in (d.get("wires") or []):
        if _touches(w):
            dropped += 1
            continue
        kept_wires.append(w)
    # a wire that named another by index has to follow the shift
    index_map, k = {}, 0
    for i, w in enumerate(d.get("wires") or []):
        if not _touches(w):
            index_map[i] = k; k += 1
    for w in kept_wires:
        for key in ("end1", "end2"):
            e = w.get(key)
            if isinstance(e, list) and len(e) > 1 and e[0] == "wire":
                e[1] = index_map.get(e[1], e[1])
    d["wires"] = kept_wires
    # what stays is still the person's drawing: its ports keep their spots.
    # Without `pulled` every kept port was snapped to the grid, thermo's
    # pulled VBUS_C symbol moved half a grid off J2.B4A9 and the pin went bare
    if d.pop("pulled", None):
        for q in d.get("pinned_ports") or []:
            q["drawn"] = True
    # only the block's own adoptions go: a part outside it keeps the sheet's
    # symbol, or its pins move under the filed one and its wires come off
    if d.get("adopted"):
        d["adopted"] = {r: v for r, v in d["adopted"].items() if r not in refs}
    keep = pj.layout.with_name("layout.before-rebuild.json")
    keep.write_text(pj.layout.read_text())
    pj.layout.write_text(json.dumps(d, indent=1))
    # --force: the layout copied back records the sheet from before the
    # rebuild, so without it the undo's build refused the rebuild's own sheet
    # as "changed since the last build" (svf)
    print(f"undo:    cp '{keep}' '{pj.layout}' && sch build '{pj.circuit}' --for {a.target} --replay --force", file=sys.stderr)
    after = (len(d["placements"]), len(d.get("pinned_ports") or []) + len(d.get("ports") or []), len(d["wires"]))
    label = f"block {blocks[0]}" if len(blocks) == 1 else f"blocks {', '.join(blocks)}"
    asked_all = set().union(*block_asked.values()) if block_asked else set()
    print(f"{label}: dropped {before[0] - after[0]} placement(s)"
          + (f" ({', '.join(sorted(refs))}, named by its draw lines)" if asked_all and len(blocks) == 1 else "")
          + f", {before[1] - after[1]} port(s), {dropped} wire(s); {after[0]} placement(s) stay and are replayed", file=sys.stderr)

    # the build's own argv, so every default it has is the one it gets.
    # --force: the layout was just edited on purpose, so the sheet on disk
    # is the older of the pair and must not win.
    global REFUSED_WRITE
    REFUSED_WRITE = False
    rc = main(["build", str(pj.circuit), "--for", a.target, "--force", "--rebuilt", ",".join(blocks)])
    if REFUSED_WRITE:
        # the build refused what it drew: the block's hole goes back too, or
        # the next build would find it and draw the same thing again
        pj.layout.write_text(keep.read_text())
        print(f"rebuild: {pj.layout.name} put back as it was before the rebuild", file=sys.stderr)
        return rc
    # a rebuild that drew the block the same said nothing about it: the night
    # read "19 of 19 part(s) kept" and took it for a rebuild that did
    # nothing. Say what came back and why
    try:
        after = json.loads(pj.layout.read_text()).get("placements") or {}
    except (OSError, ValueError):
        after = {}
    from .paste import pasted
    pasted_by_name = {c["name"]: c["block"] for c in pasted(pj.circuit)}
    for blk in blocks:
        shape_before = shapes_before[blk]
        if shape_before and _block_shape(after, block_refs[blk]) == shape_before:
            lib = pasted_by_name.get(blk)
            if lib and not block_asked[blk]:
                why = (f"it is pasted from {lib}, and a pasted block is drawn again as the library draws it, "
                       f"not by the placer. A `draw` line on its parts redraws those (then rebuild), `sch edit` moves one, "
                       f"`sch build --fresh --redraw-pasted` lets the placer draw every pasted block")
            else:
                why = "the placer drew it the same way again"
            print(f"rebuild: block {blk} came back in the shape it had ({len(shape_before)} part(s), "
                  f"placed where the sheet had room): {why}", file=sys.stderr)
    return rc


def _stand_series_hangs(circ, layout, movable, settled, then: str = "placed part by part") -> set:
    """Each `draw ... series-hang PIN` chain whose parts are all `movable`
    and whose anchor is `settled`, stood in its pin's column by
    where.chain_column. The parts stood, said one line each. The build
    runs it on the parts a rebuild dropped and on every part of a drawing
    with nothing kept, so the two draw the line one way."""
    from . import where as _where
    from .circuit import _resolve_pin
    from .templates import SERIES_COL
    stood: set = set()
    if getattr(circ, "ground_level", False):
        # `ground level` puts the chain's ground on the anchor's one baseline with the
        # chip's; stood short, its ground sat on a row of its own (a ground-level
        # fixture's SW1). The placer's chain is kept, fresh and rebuilt alike
        return stood
    for r in (getattr(circ, "rules", None) or []):
        chain = [x for x, _p in r.refs[:r.parts]]
        anchor = next(((x, p) for x, p in r.refs[r.parts:] if p), None)
        if r.verb != "draw" or r.name != SERIES_COL or anchor is None or not all(x in movable for x in chain):
            continue
        anchor = (anchor[0], _resolve_pin(circ.parts[anchor[0]], anchor[1]) or anchor[1])
        if anchor[0] not in settled or anchor[0] in chain:
            continue
        got = _where.chain_column(layout, chain, anchor)
        if got:
            print(f"place:   {got}", file=sys.stderr)
            stood |= set(chain)
        else:
            print(f"place:   {' '.join(chain)}: no column off {anchor[0]}.{anchor[1]} adds nothing for series-hang; {then}", file=sys.stderr)
    return stood


def _still_as_placed(circ, old: dict, placed_fresh: dict, layout) -> set:
    """The kept parts standing exactly where this build's placer put them, in a
    block (or, with no blocks, a sheet) whose kept parts all do: the picture a
    new part of it was drawn against is the kept one. SCH_REBUILD_AS_FRESH=0
    reads none, and a new part goes to `where` and the router as before."""
    if os.environ.get("SCH_REBUILD_AS_FRESH", "1") == "0" or old.get("pulled"):
        return set()
    kept = set(old.get("placements") or {})
    def same(r):
        f, k = placed_fresh.get(r), layout.placements.get(r)
        return (f is not None and k is not None and abs(f.x - k.x) < 1e-6 and abs(f.y - k.y) < 1e-6
                and abs(f.angle - k.angle) < 1e-9 and bool(f.hflip) == bool(k.hflip))
    groups = [set(refs) for refs in (getattr(circ, "blocks", None) or {}).values()] or [set(layout.placements)]
    out = set()
    for g in groups:
        mine = g & kept
        if mine and all(same(r) for r in mine):
            out |= mine
    return out


def _placed_together(circ, layout, fresh: list, still: set) -> set:
    """The new parts that keep the placer's spot: each one's every net-mate
    is `still` or another of them, every wired pin reached (_drawn_as_placed
    read against `still` and the group). Read one at a time, two new parts
    that meet each other each had a mate that was not still, and both went
    to `where`: tja1043-typical-3v-mcu's R4 and R5 (one draw line) left the
    placer's drawing that `build --fresh` makes and failed row-is-node.
    SCH_REBUILD_TOGETHER=0 reads each against `still` alone."""
    if not still:
        return set()
    if os.environ.get("SCH_REBUILD_TOGETHER", "1") == "0":
        return {r for r in fresh if _drawn_as_placed(circ, layout, r, still)}
    group = set(fresh)
    while True:
        keep = {r for r in group if _drawn_as_placed(circ, layout, r, set(still) | (group - {r}))}
        if keep == group:
            return group
        group = keep


def _drawn_as_placed(circ, layout, ref: str, still: set) -> bool:
    """A new part whose every net-mate is `still` and whose every wired pin the
    placer's taken wires (or a port of its own) reach: where the placer put it."""
    if not still:
        return False
    reached = {(e[1], e[2]) for w in (layout.kept_wires or []) for e in (w.get("end1"), w.get("end2"))
               if isinstance(e, list) and len(e) > 2 and e[0] in ("pin", "port")}
    reached |= {tuple(pin)[:2] for pin, _po in getattr(layout, "pinned", [])}
    any_mate = False
    for n in circ.nets:
        mine = [q for r, q in n.pins if r == ref]
        if not mine:
            continue
        mates = [r for r, _q in n.pins if r != ref]
        if any(r not in still for r in mates):
            return False
        if mates:
            any_mate = True
            if any((ref, q) not in reached for q in mine):
                return False
    return any_mate


def _block_shape(placements: dict, refs) -> dict:
    """The block's parts relative to its first, with their turns: equal when
    the block was drawn the same, wherever it stands."""
    have = sorted(r for r in refs if r in placements)
    if not have:
        return {}
    o = placements[have[0]]
    return {r: (round(placements[r]["x"] - o["x"], 3), round(placements[r]["y"] - o["y"], 3),
                round(placements[r].get("angle", 0.0), 4), bool(placements[r].get("hflip"))) for r in have}


def cmd_rename(a) -> int:
    from . import project as pjm, rename as rn
    if getattr(a, "design_name", None):
        if a.old or a.more or a.ref:
            print("--design NEW renames the design and takes nothing else: sch rename FOLDER --design NEW", file=sys.stderr)
            return 2
        try:
            for line in rn.rename_design(Path(a.design), a.design_name):
                print(line)
        except (ValueError, SystemExit) as e:
            print(f"refused: {e}", file=sys.stderr)
            return 1
        return 0
    if a.ref:
        if a.old or a.more or len(a.ref) % 2:
            print("--ref takes refs in pairs and nothing else: sch rename DESIGN --ref OLD NEW [OLD NEW ...]", file=sys.stderr)
            return 2
        pj = project(a.design)
        pairs = list(zip(a.ref[::2], a.ref[1::2]))
        try:
            report = rn.rename_refs(pj.circuit, pj.layout, pj.work, pairs)
        except ValueError as e:
            print(f"refused: {e}", file=sys.stderr)
            return 1
        from . import kicad_in, sync
        root = pj.sheet("kicad")
        pages = [f for _n, f, _ in kicad_in.sheets_of(root)] if root.is_file() else []
        if pages:                                       # an adopted design: no build draws its pages, so they change here
            done = rn.rename_refs_pages([root] + pages, pairs, pj.work / "before-rename")
            report = [l for l in report if not l.startswith(("the sheet is not edited", "next: sch build"))]
            report[-1:-1] = done + [f"next: pcb update {root} (the board's footprints follow by reference)"]
            report[-1] += "; " + "; ".join(f"cp {pj.work / 'before-rename' / f.name} {f}" for f in [root] + pages
                                           if (pj.work / "before-rename" / f.name).exists())
            for f in [root] + pages:
                sync.record(pj.layout, f, pj.circuit)
        for n in report:
            print(n)
        return 0
    if not (a.old and a.new):
        print("sch rename DESIGN OLD NEW [OLD NEW ...] for nets, or --ref OLD NEW ... for parts", file=sys.stderr)
        return 2
    names = [a.old, a.new] + list(a.more)
    if len(names) % 2:
        print("names come in pairs: OLD NEW [OLD NEW ...]", file=sys.stderr)
        return 2
    pairs = list(zip(names[::2], names[1::2]))
    d = Path(a.design)
    from . import kicad_in
    if d.suffix.lower() == ".kicad_sch" and (__import__("sch.kicad_edit", fromlist=["x"]).foreign(d) or _page_of(d) or kicad_in.sheets_of(d)):
        # a sheet sch never built, a page of an adopted design, or its root: every page of the project and its circuit file
        from .kicad_edit import rename as krename
        page = _page_of(d)
        circ = page[0] if page else project(d).circuit
        if not circ.exists():                           # the root named for the imported project, the circuit for the design
            try:
                circ = project(d.parent).circuit
            except SystemExit:
                pass
        return krename(d, pairs, circ)
    pj = project(a.design)
    sheets = [pj.sheet(t) for t in pjm.TARGETS] + [pj.work / f"{pj.name}{pjm.SHEET_SUFFIX[t]}" for t in pjm.TARGETS]
    try:
        for old, new in pairs:
            for n in rn.rename(pj.circuit, sheets, pj.layout, old, new):
                print(f"  {n}" if not n.startswith(old) else n)
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_render(a) -> int:
    src = Path(a.sheet)
    out = Path(a.out) if a.out else src.with_suffix(".svg")
    print(f"wrote {render_sheet(src, out)}")
    return 0


def _restage(pj, sheet: Path) -> None:
    """After a pull the staged copy in build/sch is the sheet just pulled:
    the build's guard hashes both copies against one record, and the
    stale staging from the last build would otherwise refuse the build
    the pull was done for (flux module)."""
    import shutil
    staged = pj.work / sheet.name
    if sheet.resolve() != staged.resolve() and sheet.exists():
        pj.make_work()
        shutil.copy2(sheet, staged)
        print(f"staged {staged.relative_to(pj.root) if staged.is_relative_to(pj.root) else staged} from the pulled sheet")


def _not_a_person(layout: Path, sheet_changed) -> None:
    """A pull of a sheet as sch last wrote it is not a person's drawing:
    its replay records no look (a raw-sheet edit, then a pull, came
    back signed as the person's). `sheet_changed` is sync.state's, read
    before anything here touched the sheet; None (no record yet, an
    adoption) is a person's sheet."""
    if sheet_changed is not False:
        return
    d = json.loads(layout.read_text())
    if d.get("pulled"):
        d["pulled"]["signed"] = "no: the sheet is as sch last wrote it, not a person's save"
        layout.write_text(json.dumps(d, indent=1))

def _pull_kicad(a, sheet: Path, pj, layout: Path, circ: Path, rep: dict | None = None) -> int:
    """pull for a KiCad-saved sheet: kicad_pull for the layout, the
    sheet's own view for the circuit file."""
    from . import sync, kicad_in
    from .kicad_pull import pull
    sheet_changed, circ_changed = sync.state(layout, sheet, circ)
    if sheet_changed and circ_changed and not a.force:
        print(f"CONFLICT: both {sheet.name} and {circ.name} changed since they last agreed ({json.loads(layout.read_text())['synced']['when']}).\n"
              f"  pull would write the sheet's parts and nets over the circuit file's edits. Read both, then\n"
              f"  `sch pull --force` (the sheet wins) or `sch build --force` (the circuit file wins).", file=sys.stderr)
        return 1
    if sheet_changed is None:
        print("no sync record yet; this pull writes one", file=sys.stderr)
    elif not sheet_changed:
        print(f"{sheet.name} is as the last build or pull left it", file=sys.stderr)
    known = None
    if circ.exists():
        try:
            from . import circuit as cf
            known = cf.load(circ, _fetch)          # names the nets the sheet draws without a label
        except Exception as e:
            print(f"circuit: {circ.name} does not load ({e}); unlabelled nets come back as N$k", file=sys.stderr)
    # A flag line written after the sheet was drawn is answered here, not by
    # cutting the block out of its donor a second time. ports_from_labels
    # turns each label a flag line names into the port the tool draws and is
    # idempotent -- a port already standing takes the new direction or caption
    # rather than a second port on the same point. Before the only way to
    # apply a new flag was to pluck again, which restored the donor's own
    # label names and undid any rename.
    pages = kicad_in.sheets_of(sheet)                 # a root with sheet symbols is a project of pages
    page_sheets = [sub for _, sub, _ in pages] or [sheet]
    if circ.is_file():
        from . import kicad_cut
        for ps in page_sheets:
            for n in kicad_cut.ports_from_labels(ps, _terminals(circ)):
                print(f"  {n}")
    if pages:
        for name, sub, _ in pages:
            print(f"page {name}:")
            for n in pull(sub, layout, known, page=name):
                print(f"  {n}")
    else:
        for n in pull(sheet, layout, known):
            print(n)
    _not_a_person(layout, sheet_changed)
    print(f"wrote {layout}")
    view = kicad_in.ProjectView(sheet, known) if pages else kicad_in.SheetView(sheet, known)
    for e in view.errors:
        print(f"wires:   {e}")
    sheet_flags, flag_notes = view.flags()
    for e in flag_notes:
        print(f"flags:   {e}")
    for n in sync.write_circuit(circ, view, pj.name, sheet.name, blocks=view.blocks(), flags=sheet_flags,
                                pages=view.page_blocks() if pages else None):
        print(n)
    if rep is not None:
        from .pull_report import snapshot
        rep.update(after=snapshot(circ), pin_map=view.pin_map(), findings=view.findings, flag_notes=flag_notes,
                   sheets=[sheet] + [sub for _, sub, _ in pages], target="kicad")
    try:                                              # the layout's blocks are the circuit file's
        from . import circuit as cf
        data = json.loads(layout.read_text())
        data["blocks"] = dict(cf.load(circ, _fetch).blocks)
        # A part drawn with its sheet's own symbol keeps that shape. Without
        # this the layout rebuilds it from the filed symbol and reports pins
        # somewhere else entirely: stepper-driver's C4 stands up on the
        # sheet and lies flat in the layout, 24 of that block's 55 pins and
        # 32 of node-board's 81 disagreeing (sch-da). `where`, `gather`
        # and `edit` all read pin_dir, so they were placing against a
        # capacitor the drawing does not have. `replay` and `paste` already
        # adopt; a pull is where it has to be recorded.
        from .pull import adopt_symbols, adoptions_after_pull, sheet_symbols
        fresh = cf.load(circ, _fetch)
        syms = {}
        for ps in page_sheets:
            syms.update(sheet_symbols(ps))
        own = adopt_symbols(fresh, syms)
        before = dict(data.get("adopted") or {})
        # absolute: adopt_into opens this path from wherever the caller
        # stands, and a relative one silently falls back to the filed
        # symbol with a note nobody reads
        data["adopted"] = adoptions_after_pull(before, set(syms), set(own), str(sheet.resolve()),
                                               {r: fresh.parts[r].ident for r in own})
        if own:
            print(f"adopted: {len(own)} part(s) keep the sheet's own symbol: {', '.join(sorted(own))}",
                  file=sys.stderr)
        dropped = sorted(r for r in before if r not in data["adopted"])
        if dropped:
            print(f"adopted: {len(dropped)} part(s) the sheet draws with the filed symbol leave their old adoption: {', '.join(dropped)}",
                  file=sys.stderr)
        layout.write_text(json.dumps(data, indent=1))
    except Exception as e:
        print(f"blocks:  layout not updated ({e})", file=sys.stderr)
    sync.record(layout, sheet, circ)
    _restage(pj, sheet)
    staged = pj.work / sheet.name
    if staged.exists():
        sync.record(layout, staged, circ)       # after staging: recorded before it, the next --replay
                                                # read its own staged copy as an edit (divider)
    if pages:
        print(f"{len(pages)} page(s): {', '.join(n for n, _, _ in pages)}; no PDF of a project yet (the writer draws one page)")
        return 0
    try:
        print(f"wrote {render_sheet(sheet, pj.pdf)}")
    except SystemExit as e:
        print(e, file=sys.stderr)
    return 0


def cmd_adopt(a) -> int:
    """A KiCad sheet or project sch never built becomes a design in place:
docs/NAME.txt from what the sheets draw, layout.json seeded
    with a frame per page at the sheet's own coordinates, then pulled
    twice, the second pull being what says the first settled. The folder
    holding kicad/ is the design; --name for the circuit's name (default:
    the root sheet's stem).

    ERC on a sheet sch never built reports embedded symbols, unlinked
    footprints and wire ends off KiCad's grid; those are the foreign
    file's, triaged before a finding is read as a design fault."""
    import re
    from . import kicad_in
    from .project import Project
    if Path(a.sheet).is_dir():
        return _onboard(Path(a.sheet).resolve(), a)
    sheet = Path(a.sheet).resolve()
    if sheet.suffix.lower() != ".kicad_sch":
        print("sch adopt takes a design folder, or the root .kicad_sch of a project sch never built", file=sys.stderr)
        return 2
    root = sheet.parent.parent if sheet.parent.name == "kicad" else sheet.parent
    name = a.name or re.sub(r"[^A-Za-z0-9_-]", "_", sheet.stem)
    pj = Project(root, name)
    (pj.docs).mkdir(parents=True, exist_ok=True); pj.make_work()
    pages = kicad_in.sheets_of(sheet)
    def paper(p: Path):
        m = re.search(r'\(paper "([^"]+)"', p.read_text(encoding="utf-8"))
        size = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A": (279.4, 215.9), "B": (431.8, 279.4),
                "USLetter": (279.4, 215.9)}.get(m.group(1) if m else "A4", (297.0, 210.0))
        return [(m.group(1) if m else "A4"), *size]
    lay = pj.layout
    if lay.exists() and (json.loads(lay.read_text()).get("placements")):
        print(f"{lay} already has placements; this is a design already. `sch pull {sheet}` brings a KiCad save in, "
              f"`sch adopt {root}` brings the folder into shape", file=sys.stderr)
        return 2
    seed = {"circuit": str(pj.circuit.resolve()), "placements": {}, "blocks": {}, "pinned_ports": [], "wires": [], "target": "kicad"}
    if pages:
        seed["kicad_frames"] = {pn: [0.0, 0.0, paper(sub)] for pn, sub, _ in pages}
        seed["root_sheet"] = sheet.name
    else:
        seed["kicad_frame"] = [0.0, 0.0, paper(sheet)]
    lay.write_text(json.dumps(seed, indent=1))
    print(f"seeded {lay}: {len(pages) or 1} page(s) at the sheet's own coordinates")
    import argparse as _ap
    for i in (1, 2):
        rc = cmd_pull(_ap.Namespace(sheet=str(sheet), layout=None, force=(i == 1)))
        if rc:
            return rc
    print(f"next: sch status {root}")
    return 0


def _onboard(root: Path, a) -> int:
    """`sch adopt FOLDER`: bring a design folder into the shape the tools
    expect, one safe step at a time, then say what is still out of shape
    (odd projects are brought into shape, never accommodated).

    - several circuit .txt: keep the one whose name has no dot in its stem
      (NAME.before-x.txt is a backup) and move the others to build/stale/;
      refuse, naming them, when that does not leave one
    - no circuit file and a KiCad root sheet in kicad/ or at the root:
      adopt that sheet (circuit file, layout seeded, pulled twice)
    - a root out of shape: sch tidy
    Each move is printed with its undo; nothing is deleted."""
    import shutil
    from . import project as pjm, tidy, status as stt
    txts = pjm._circuit_in(root)
    if len(txts) > 1:
        keep = [t for t in txts if "." not in t.stem]
        if len(keep) != 1:
            print(f"refused: several circuit files and no one plain name among them: {', '.join(t.name for t in txts)}; "
                  f"move the ones that are not this design's circuit to build/stale/, then sch adopt {root} again", file=sys.stderr)
            return 2
        stale = root / "build" / "stale"; stale.mkdir(parents=True, exist_ok=True)
        for t in txts:
            if t == keep[0]:
                continue
            dest = stale / t.name
            shutil.move(str(t), dest)
            print(f"moved {t.relative_to(root)} -> build/stale/{t.name}   undo: mv '{dest}' '{t}'")
        txts = keep
    if not txts:
        roots = sorted((root / "kicad").glob("*.kicad_sch")) + sorted(root.glob("*.kicad_sch"))
        tops = [r for r in roots if kicad_in.sheets_of(r)] or roots
        if len(tops) != 1:
            print(f"refused: no circuit file, and {'no' if not tops else 'more than one'} KiCad root sheet to adopt"
                  + (f" ({', '.join(r.name for r in tops)})" if tops else "") + "; sch adopt ROOT.kicad_sch names it", file=sys.stderr)
            return 2
        import argparse as _ap
        rc = cmd_adopt(_ap.Namespace(sheet=str(tops[0]), name=getattr(a, "name", None)))
        if rc:
            return rc
    pj = project(root)
    moves = tidy.plan(pj)
    if moves:
        for line in tidy.lines(pj, moves):
            print("  " + line)
        tidy.apply(pj, moves)
        print(f"tidied: moved {len(moves)}")
    for line in tidy.hand_over(pj, False):
        print("  " + line)
    pj = project(root)
    left = stt.shape(pj)
    for o in left:
        print(f"still out of shape: {o['what']}\n  do: {o['do']}")
    if not left:
        print(f"in shape: {stt.kind(pj)}")
    s = stt.status(pj)
    print(f"next: {s['next']}")
    return 0

def _page_of_sheet(sheet: Path):
    """The page a KiCad sheet is printed on, with its free text, for the
    picture beside the design; None for another CAD's or when unreadable."""
    if Path(sheet).suffix.lower() != ".kicad_sch":
        return None
    try:
        from .kicad_in import page
        return page(Path(sheet))
    except Exception:
        return None


def render_sheet(src: Path, out: Path) -> Path:
    """Draw the sheet as it is in the file, through the tool's own
    renderer, whichever target saved it: SVG, or PDF through rsvg-convert
    when `out` ends in .pdf (the SVG goes to build/sch)."""
    import shutil, subprocess
    from . import render, scene
    sc, nets, wire_errs = _read(src)
    svg = project(src).svg if out.suffix.lower() == ".pdf" else out
    svg.parent.mkdir(parents=True, exist_ok=True)
    svg.write_text(render.to_svg(sc, scene.collisions(sc)[:12], page=_page_of_sheet(src)))
    if out.suffix.lower() == ".pdf":
        conv = shutil.which("rsvg-convert")
        if not conv:
            raise SystemExit("rsvg-convert is not installed; the SVG is written, no PDF")
        subprocess.run([conv, "-f", "pdf", str(svg), "-o", str(out)], check=True)
    return out


def cmd_design_block(a) -> int:
    """A design into a KiCad design block library, both halves."""
    import os
    from . import design_block as db
    pj = project(Path(a.design))
    sheet = pj.sheet("kicad")
    if not sheet.exists():
        sheet = pj.work / f"{pj.name}.kicad_sch"
    if not sheet.exists():
        print(f"no KiCad sheet for {pj.name}: `sch build ... --for kicad` first", file=sys.stderr)
        return 2
    board = pj.board("kicad")
    if not board.exists():
        board = pj.work / f"{pj.name}.kicad_pcb"
    # tools' own library (library/PARTS.kicad_blocks, beside blocks/ and pins/;
    # $TOOLS_LIBRARY overrides, as for blocks): the Design Blocks library
    # stays in tools when the parts library moves to its own repo
    from .card import main_library
    into = Path(a.into) if a.into else main_library() / "PARTS.kicad_blocks"
    folder, notes = db.export(sheet, board if board.exists() else None, pj.card, into,
                              a.as_ or pj.root.resolve().name)
    for n in notes:
        print(f"  {n}")
    print(f"wrote {folder}")
    print(f"  `parts library register` names {into.name} to KiCad, then it is in the Design Blocks panel")
    return 0


def cmd_symbol(a) -> int:
    """Draw a filed part's symbol, as `parts render` does."""
    from . import library, render
    from .scene import Scene, item_from_symbol
    comp = library.load(Path(a.part_json))
    sc = Scene(title=comp.mpn or comp.lcsc_id)
    sc.items.append(item_from_symbol(comp.ref_des or "U1", "ic", comp, 0.0, 0.0, 0.0, False, comp.value or ""))
    out = Path(a.out) if a.out else Path(a.part_json).parent / "symbol" / "symbol.svg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render.to_svg(sc, px=8.0))
    print(f"wrote {out}")
    return 0


def cmd_footprint(a) -> int:
    """Draw a filed part's footprint: pads, outline, pin 1 marked."""
    from . import library, render
    comp = library.load(Path(a.part_json))
    out = Path(a.out) if a.out else Path(a.part_json).parent / "footprint" / "footprint.svg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render.footprint_svg(comp))
    print(f"wrote {out}")
    return 0


def cmd_add(a) -> int:
    if Path(a.sheet).suffix.lower() == ".txt":
        # the pair: circuit file and layout.json, no CAD in the mix
        from .design_add import add as add_pair
        pj = project(a.sheet)
        try:
            from . import circuit as cf
            pages = cf.parse(pj.circuit).pages if pj.circuit.is_file() else []
        except ValueError:
            pages = []
        if pages:
            # the pair writes the circuit file and layout.json, and sch build draws no pages: the
            # part would land everywhere but the sheets (a client board's zeners)
            print(f"{pj.circuit.name} is a design of pages ({', '.join(n for n, _ in pages)}); its drawing is the KiCad sheets, "
                  f"and nothing was written. A part swapped in place: sch fix PAGE.kicad_sch --parts --swap --only REF, the part line "
                  f"changed first. A new part: sch add PAGE.kicad_sch PART --ref REF --at X Y; sch edit PAGE.kicad_sch "
                  f"\"tag REF PIN NET; rail REF PIN GND\"; sch pull PAGE.kicad_sch", file=sys.stderr)
            return 2
        if len(a.lcsc) != 2:
            print("sch add DESIGN.txt REF PART --net NET=PIN ...: a ref and one part", file=sys.stderr)
            return 2
        from .design_add import net_spec
        nets = []
        for spec in a.net or []:
            pair = net_spec(spec)
            if pair is None:
                print(f"--net {spec}: want NET=PIN", file=sys.stderr)
                return 2
            nets.append(pair)
        if not nets:
            print("--net NET=PIN names where each pin goes; a part on no net is not a design change", file=sys.stderr)
            return 2
        # no gate here: an add is a change to the circuit and the look comes
        # after it. The add opens the tile it lands on and the drafter sees
        # the new parts with the rest; the svf block's 100k pull-downs were
        # refused by an open tile
        return add_pair(pj, a.lcsc[0], a.lcsc[1], nets, value=a.value or "", kind=a.kind or "", label=a.label or "",
                        block=a.block or "", with_=a.with_ or "", near=a.near or "", at=tuple(a.at) if a.at else None,
                        radius=a.radius, build=not a.no_build, fetch=_fetch)
    why = _raw_refusal(Path(a.sheet), "add", "sch add {design}/docs/NAME.txt REF PART --net NET=PIN ..., which places and routes it")
    if why:
        print(why, file=sys.stderr)
        return 2
    if Path(a.sheet).suffix.lower() != ".kicad_sch":
        print(f"sch add takes a .kicad_sch or the circuit file; {Path(a.sheet).name} is neither", file=sys.stderr)
        return 2
    from .kicad_add import add, block_of
    pj = project(a.sheet)
    if a.block and a.with_:
        print("--block names a block and --with names a part in one; give one of them", file=sys.stderr)
        return 2
    block = a.block or ""
    if a.with_:
        cblocks = None
        if pj.circuit.exists():
            try:
                from . import circuit as cf
                cblocks = cf.load(pj.circuit, _fetch).blocks
            except Exception:
                cblocks = None
        block = block_of(Path(a.sheet), a.with_, cblocks)
        print(f"block {block} ({a.with_}'s)")
    rc = add(Path(a.sheet), a.lcsc, tuple(a.at) if a.at else None, a.ref, a.label or "", block)
    if rc == 0:
        from . import sync
        sync.record(pj.layout, Path(a.sheet), pj.circuit)
    return rc


def cmd_header(a) -> int:
    from .header import header
    if Path(a.design).suffix.lower() != ".txt":
        print("sch header takes the circuit file, DESIGN.txt", file=sys.stderr)
        return 2
    return header(project(a.design), a.ref, a.part, a.signals, label=a.label or "", block=a.block or "", fetch=_fetch, supply=a.supply or "")


def cmd_remove(a) -> int:
    sheet = Path(a.sheet)
    if sheet.suffix.lower() != ".kicad_sch":
        print("sch remove takes a .kicad_sch", file=sys.stderr)
        return 2
    from .kicad_remove import remove
    pj = project(sheet)
    import shutil
    pj.make_work()
    kept = pj.work / f"{sheet.stem}.before-remove{sheet.suffix}"
    shutil.copy2(sheet, kept)
    if a.prune:
        from .kicad_remove import remove_pruned
        rc = remove_pruned(sheet, a.refs)         # the parts off, the leftovers cleared, the project's netlist the judge
    else:
        rc = remove(sheet, a.refs)
    if rc in (0, 1):
        print(f"undo:    cp '{kept}' '{sheet}'")
    if rc in (0, 1):                              # 1: the parts went, the prune was refused
        from . import sync
        sync.record(pj.layout, sheet, pj.circuit)
    return rc


def _page_of(sheet: Path) -> tuple[Path, str, set[str]] | None:
    """A sub-sheet of a project sch adopted: the design's circuit file, the
    page this sheet is, and the refs the circuit file puts on that page.
    None for a sheet that is its own design, or a project with no circuit
    file yet (`sch adopt` writes one)."""
    if sheet.suffix.lower() != ".kicad_sch":
        return None
    from .kicad_edit import _root_sheet
    from . import kicad_in, circuit as cf
    root = _root_sheet(sheet)
    if root.resolve() == sheet.resolve():
        return None
    name = next((n for n, f, _ in kicad_in.sheets_of(root) if f.resolve() == sheet.resolve()), None)
    if name is None:
        return None
    circ = project(root).circuit                    # docs/<root name>.txt, else the folder's one circuit file
    if not circ.exists():
        try:
            circ = project(root.parent).circuit
        except SystemExit:
            return None
        if not circ.exists():
            return None
    said = cf.parse(circ)
    blocks = dict(said.pages).get(name)
    if blocks is None:
        return None
    by_block = dict(said.blocks)
    return circ, name, {r for b in blocks for r in by_block.get(b, [])}


def cmd_fix(a) -> int:
    from . import sync
    from .kicad_add import fix_parts
    dch = Path(a.sheet)
    if dch.suffix.lower() != ".kicad_sch":
        print(f"sch fix takes a .kicad_sch; {dch.name} is not one", file=sys.stderr)
        return 2
    pj = project(dch)
    before = sync.sha(dch)
    if getattr(a, "tables", False):
        from .kicad_out import parts_shadows, unshadow_parts
        pros = sorted(dch.parent.glob("*.kicad_pro"))
        name = pros[0].stem if pros else dch.stem
        done = unshadow_parts(dch.parent, name)
        if done:
            from . import parts_repo
            parts_repo.stamp(dch.parent)
        print(f"{' and '.join(done)}: the design's own copy is now {name}; PARTS is the main library. Reopen the project in KiCad"
              if done else "the library tables already leave PARTS to the main library")
        if a.parts is None and not (a.rails or a.text or getattr(a, "nc", False)):
            return 0
    if a.rails or a.text or getattr(a, "nc", False):
        why = _raw_refusal(dch, "fix", "the build draws rails, text and no-connects from the circuit file; sch build {design}")
        if why:
            print(why, file=sys.stderr)
            return 2
        from .kicad_edit import rails, texts, no_connects
        rc = 0
        if a.rails:
            rc = rails(dch)
        if a.text:
            rc = rc or texts(dch, [r.strip() for r in a.text.split(",") if r.strip()])
        if getattr(a, "nc", False):
            page = _page_of(dch)
            rc = rc or no_connects(dch, page[0] if page else (pj.circuit if pj.circuit.exists() else None))
        if a.parts is None:
            return rc
    elif a.parts is None:
        print("sch fix wants --parts, --rails, --text REF, --nc or --tables", file=sys.stderr)
        return 2
    circ = Path(a.parts) if a.parts else pj.circuit
    only = {r.strip() for r in a.only.split(",") if r.strip()} if a.only else None
    page = _page_of(dch) if not a.parts else None
    if page:                                    # one page of a design: its circuit file, its refs
        circ, name, refs = page
        pj = project(circ)
        gone = (only or set()) - refs
        if gone:
            print(f"{', '.join(sorted(gone))}: not on page {name} (the circuit file's page line says where)", file=sys.stderr)
            return 2
        only = only or refs
    if not circ.exists():
        print(f"{circ}: no circuit file; `sch pull` writes one from the sheet", file=sys.stderr)
        return 2
    if a.swap and not page and pj.layout.exists() \
            and not __import__("sch.kicad_edit", fromlist=["x"]).foreign(dch):
        # a sheet sch builds: the swap is the build's replay, which draws each
        # part as the circuit file names it on the kept drawing. The raw swap
        # left svf's VREF symbols flipped through their pins and the staged
        # sheet apart from layout.json
        print(f"{dch.name} is a sheet sch builds: the swap is `sch build {pj.circuit} --for kicad --replay`", file=sys.stderr)
        return main(["build", str(pj.circuit), "--for", "kicad", "--replay"])
    if a.swap:
        # one part at a time, each under its own netlist guard; a part whose best turn joins nets
        # tries the next turn, and one that fails them all keeps its drawing
        from . import circuit as cf
        refs = sorted(only or {line[0] for line in cf.parse(circ).parts})
        rc = 0; tally = {0: 0, 1: 0, 3: 0}
        for ref in refs:
            for rank in range(4):
                r = fix_parts(dch, circ, {ref}, swap=True, rank=rank, summary=False)
                if r != 3:
                    break
                print(f"  {ref}: trying the next turn", file=sys.stderr)
            if r == 4:                                  # the carry made the drawing worse: the drawn symbol stays if the pins allow
                print(f"  {ref}: keeping its drawing instead", file=sys.stderr)
                r = fix_parts(dch, circ, {ref}, swap=True, summary=False, carry=False)
            tally[r if r in tally else 1] += 1
            rc = rc or r
        print(f"{len(refs)} part(s): {tally[0]} as the circuit file says, {tally[1]} refused, {tally[3]} kept their drawing (every turn joined nets)")
    else:
        rc = fix_parts(dch, circ, only, swap=a.swap, reseat=getattr(a, "reseat", False))
    if rc == 0 or sync.sha(dch) != before:          # the sheet now carries what the circuit file says
        sync.record(pj.layout, dch, pj.circuit)
    return rc


def cmd_connector(a) -> int:
    sheet = Path(a.sheet)
    if sheet.suffix.lower() != ".kicad_sch":
        print("sch connector takes a .kicad_sch", file=sys.stderr)
        return 2
    from .kicad_edit import connector
    why = _raw_refusal(sheet, 'connector', "a connector's pins are its part line and its nets in the circuit file; sch build {design}")
    if why:
        print(why, file=sys.stderr)
        return 2
    return connector(sheet, a.ref, list(a.specs), orient=a.orient, at=tuple(a.at) if a.at else None,
                     old=a.old.split(",") if a.old else None, bus=a.bus, force=a.force)


def cmd_help_format(a) -> int:
    """circuit.py's docstring, then every placement line the parser takes
    (circuit.RULES) with its one-line form from docs/vocabulary.md's table.
    Read from the two, so a new line kind shows up here the day it is
    parsed (bypass, tuck, near, tap and draw were missing)."""
    import re
    from . import circuit
    print(circuit.__doc__)
    voc = Path(__file__).resolve().parent.parent / "docs" / "vocabulary.md"
    from .templates import DRAW_NAMES
    table = {}
    last = None
    if voc.is_file():
        for line in voc.read_text().splitlines():
            m = re.match(r"^    (\w+) (.*)$", line)
            if m and m.group(1) in circuit.RULES:
                last = table.setdefault(m.group(1), [])
                last.append(f"{m.group(1)} {m.group(2).rstrip()}")
            elif last is not None and re.match(r"^ {10,}\S", line):
                # a row wrapped onto an indented line goes on the same row
                last[-1] += " " + line.strip()
            else:
                last = None
    if "draw" in table:
        table["draw"] = [r + f"; NAME is one of {', '.join(sorted(DRAW_NAMES))}" for r in table["draw"]]
    print("Placement lines (docs/vocabulary.md has the why of each):")
    for kw in circuit.RULES:
        for row in table.get(kw) or [f"{kw} ...   (no line for it in docs/vocabulary.md yet)"]:
            print(f"    {row}")
    print("    block NAME REF ...                 these parts are one block: one tile, one rebuild --block NAME")
    return 0


def _manual(verb: str) -> str:
    """The verb's entries in MANUAL: every `sch VERB ...` line and the
    continuation lines under it. `sch VERB --help` prints them; the module
    docstring (`sch --help`, `tools sch`) is one line per verb."""
    out, take = [], False
    for line in MANUAL.splitlines():
        s = line.strip()
        if s.startswith(f"sch {verb} ") or s == f"sch {verb}":
            take = True
            out.append(line)
        elif take and line.startswith("        ") and not s.startswith("sch "):
            out.append(line)
        else:
            take = False
    return "\n".join(out)

def main(argv=None) -> int:
    logging.disable(logging.WARNING)
    p = argparse.ArgumentParser(prog="sch", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="circuit file -> the target's sheet + .svg + report")
    b.add_argument("circuit")
    b.add_argument("--for", dest="target", required=True, choices=list(TARGETS),
                   help="EDA to write for (required): " + ", ".join(f"{k} ({v})" for k, v in TARGETS.items()))
    b.add_argument("-o", "--out"); b.add_argument("--name")
    b.add_argument("--keep", help="a layout.json to keep placements and pinned ports from (default: the design's own build/sch/layout.json when it exists)")
    b.add_argument("--rewire", action="store_true", help="keep placements, ports and the placer's wires; draw the router's wires again")
    b.add_argument("--fresh", action="store_true", help="ignore the existing layout: place from scratch")
    b.add_argument("--redraw-pasted", action="store_true", help="with --fresh on a design with pasted blocks: redraw them too, on purpose")
    b.add_argument("--rebuilt", help=argparse.SUPPRESS)          # sch rebuild --block: the block's drawn record says rebuild
    b.add_argument("--replay", action="store_true", help="write layout.json back as it is (the default right after a pull); no placer, no router")
    b.add_argument("--why", help="comma-separated refs: print every slot tried for them and the rule that said no")
    b.add_argument("--force", action="store_true", help="draw over a sheet saved in the editor since the last build or pull (its edits are lost; sch pull keeps them)")
    b.set_defaults(fn=cmd_build)
    e = sub.add_parser("edit", help="change a built drawing by command", description=__import__("sch.edit", fromlist=["x"]).__doc__,
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    e.add_argument("layout", help="the design: its sheet, .txt, folder, or build/sch/layout.json")
    e.add_argument("commands", nargs="*", help="commands; separated")
    e.add_argument("-c", dest="more", action="append", default=[], help="one command (repeatable)")
    e.add_argument("--dry", action="store_true", help="route, check, score and print the findings; write nothing (exit 1 when the edit would be refused)")
    e.add_argument("--force", action="store_true", help="write even when the edit changes the netlist (it refuses by default)")
    e.set_defaults(fn=cmd_edit)
    gd = sub.add_parser("grade", help="is this block awesome yet, and which of the four is missing",
                        description=__import__("sch.grade", fromlist=["x"]).__doc__,
                        formatter_class=argparse.RawDescriptionHelpFormatter)
    gd.add_argument("design", nargs="?", default=".")
    gd.add_argument("--all", action="store_true", help="every block under ~/tools/library/blocks")
    gd.add_argument("--json", action="store_true")
    gd.set_defaults(fn=cmd_grade)
    ga = sub.add_parser("gather", help="put a group of parts at their best spots around one pin",
                        description=__import__("sch.cli", fromlist=["x"]).cmd_gather.__doc__,
                        formatter_class=argparse.RawDescriptionHelpFormatter)
    ga.add_argument("design"); ga.add_argument("refs", nargs="+", metavar="REF")
    ga.add_argument("--near", required=True, metavar="REF.PIN", help="the pin the group gathers around")
    ga.add_argument("--radius", type=int, default=10, help="grids to search (default 10)")
    ga.add_argument("--limit", type=int, default=40, help="spots to route and score per part (default 40)")
    ga.add_argument("--force", action="store_true", help="write even if the netlist changed")
    ga.set_defaults(fn=cmd_gather)
    w = sub.add_parser("where", help="every spot a part fits and routes, ranked; writes nothing",
                       description=__import__("sch.where", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    w.add_argument("layout", help="the design: its sheet, .txt, folder, or build/sch/layout.json")
    w.add_argument("ref")
    w.add_argument("--near", help="REF.PIN: search around this pin and rank by distance to it")
    w.add_argument("--at", nargs=2, type=float, metavar=("X", "Y"), help="sheet mm: search around this point (the spot a refusal would not take)")
    w.add_argument("--radius", type=int, default=6, help="grids each way from the origin (default 6)")
    w.add_argument("--limit", type=int, default=60, help="route at most this many fitting spots, nearest first (default 60)")
    w.add_argument("--top", type=int, default=12, help="rows to print (default 12)")
    w.add_argument("--map", action="store_true", help="draw the ranking on a tile: NAME.where-REF.svg")
    w.set_defaults(fn=cmd_where)
    t = sub.add_parser("trace", help="each net's drawn path as text, from the sheet",
                       description=__import__("sch.trace", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    t.add_argument("sheet", metavar="SHEET"); t.add_argument("nets", nargs="*")
    t.set_defaults(fn=cmd_trace)
    pn_ = sub.add_parser("pins", help="the MCU's pin assignment: before a board, its pins by function and the nets on them; on the board, which face away, the best turn, --apply",
                         description=__import__("sch.pins", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    pn_.add_argument("design", nargs="?", help="the design: its folder or any of its files (default: here)")
    pn_.add_argument("--part", help="the MCU's ref (default: the one MCU in the circuit)")
    pn_.add_argument("--db", help="an STM32's pin database file (default: $STM32_DB)")
    pn_.add_argument("--search", action="store_true",
                     help="propose moves inside each net's `needs` line that cut the crossings (or, with none cut, save 3 mm of line), and score the chip at each quarter turn, the fixed pins against their connectors first (pinsearch.py); a part still at the seed's spot is no line's end; writes nothing")
    pn_.add_argument("--apply", action="store_true",
                     help="search, then write the moves into the circuit file's net lines (pinapply.py); rebuild and look after")
    pn_.set_defaults(fn=cmd_pins)
    lk = sub.add_parser("look", help="one PNG of a window onto the drawing: a block, a part, or x,y,w,h in mm")
    lk.add_argument("layout"); lk.add_argument("what", help="BLOCK | REF | X,Y,W,H")
    lk.add_argument("--px", type=float, default=10.0, help="pixels per mm (default 10)")
    lk.add_argument("-o", "--out")
    lk.add_argument("--saved", action="store_true", help="a .kicad_sch drawn as saved, through kicad-cli, though sch built it: what a sheet-side verb (fix --reseat) left before any build")
    lk.set_defaults(fn=cmd_look)
    rv = sub.add_parser("review", help="the packet for the look: the tiles still open, pictures only, with their round",
                        description="The packet for the look: the tiles still open, pictures only, with their round. "
                                    "`--from FILE` files the answer. A tile is signed only by "
                                    "`beautiful: yes` with a closed `move first`; a question is not a move.")
    rv.add_argument("layout")
    rv.add_argument("tiles", nargs="*", help="only these tiles (default: every tile not yet fresh)")
    rv.add_argument("--from", dest="from_file", default=None, help="file the drafter's report (a file, or - for stdin) into review.txt; an entry whose hash is not the tile's now is refused")
    rv.add_argument("--carry", metavar="REV", default=None, help="answers whose tile SVG at git revision REV is the picture the tile draws now become current (answers left stale by a reorder)")
    rv.add_argument("--fact", action="append", default=[], metavar="TEXT",
                    help="a board fact the picture cannot show (a pin left open on purpose, a part not fitted), one line in the packet; "
                         "refused when it names a command or opens on tried, ruling, the tools; repeatable")
    rv.set_defaults(fn=cmd_review)
    ac = sub.add_parser("accept", help="the author accepts one tile as drawn, over the drafter's open answer",
                        description="the author's own word on one drawing: the tile reads signed, its look line saying he accepted it, "
                                    "when, and in what words, with the drafter's answer kept above it. For this picture only: "
                                    "a changed tile goes back to the drafter. Run it only when the author has said so about this "
                                    "drawing; --words quotes him. Refused on a tile the drafter has not looked at, and on a signed one.")
    ac.add_argument("layout"); ac.add_argument("tile")
    ac.add_argument("--words", required=True, help="what the author said about this drawing, quoted")
    ac.add_argument("--date", default=None, help="the day he said it, YYYY-MM-DD (default: today)")
    ac.set_defaults(fn=cmd_accept)
    stt = sub.add_parser("status", help="where a design stands: the gate per tile, the stages, what is open, the next command; exit 0 only when a deliverable exists",
                         description=__import__("sch.status", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    stt.add_argument("layout", nargs="?", help="the design: its .txt, folder, or any of its files (default: here)")
    stt.add_argument("--json", action="store_true", help="one object instead of text")
    stt.add_argument("--all", action="store_true", help="every design in ~/tools/designs, one line each")
    stt.set_defaults(fn=cmd_status)
    ht = sub.add_parser("heat", help="each pass element's and resistor's watts from the stated volts and load, and its junction against the limit; exit 1 when one runs past it",
                        description=__import__("sch.heat", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ht.add_argument("design", nargs="?", help="the design or block: its .txt, folder, or any of its files (default: here)")
    ht.add_argument("--ambient", type=float, default=25.0, help="ambient in C (default 25)")
    ht.add_argument("--volts", action="append", default=[], metavar="NET=V", help="a net's volts the files do not state; repeatable")
    ht.add_argument("--load", action="append", default=[], metavar="NET=AMPS", help="a draw the files do not state (+3V3=300mA); repeatable")
    ht.add_argument("--json", action="store_true", help="one object instead of text")
    ht.set_defaults(fn=lambda a: __import__("sch.heat", fromlist=["x"]).main(a))
    c = sub.add_parser("check", help="verify a sheet: part numbers, unplaced parts, the board, wires, overlaps (and nets, against its circuit file)")
    c.add_argument("sheet", metavar="SHEET"); c.add_argument("circuit", nargs="?")
    c.set_defaults(fn=cmd_check)
    rl = sub.add_parser("rules", help="the pin-blocks rules on the built drawing: per tile, per rule, pass or fail with the evidence, and the score",
                        description=__import__("sch.pinrules", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    rl.add_argument("design", nargs="?", metavar="DESIGN"); rl.add_argument("--tile", help="one tile (block NAME or block-NAME)")
    rl.add_argument("--audit", action="store_true", help="the library against the rules: every block's sealed drawing and a fresh build, a report under -o, never a gate; writes nothing under library/")
    rl.add_argument("-o", "--out", help="--audit: the report folder (default: a fresh temp folder)")
    rl.add_argument("--only", nargs="*", help="--audit: just these blocks")
    rl.add_argument("--json", action="store_true")
    rl.set_defaults(fn=lambda a: __import__("sch.pinaudit", fromlist=["x"]).main(a) if a.audit
                    else __import__("sch.pinrules", fromlist=["x"]).main(a))
    bm = sub.add_parser("bom", help="the BOM from the sheet, one row per part number (NAME-bom.xlsx beside it)", description=cmd_bom.__doc__)
    bm.add_argument("sheet", metavar="SHEET"); bm.add_argument("-o", "--out", help="NAME-bom.xlsx (default) or a .csv")
    bm.add_argument("--force", action="store_true", help="write it even when a part number is not its value")
    bm.set_defaults(fn=cmd_bom)
    td = sub.add_parser("tidy", help="a design folder into its shape: a folder per target, docs/, build/; prints each move",
                        description=__import__("sch.tidy", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    td.add_argument("design", nargs="?", help="the design folder or any of its files")
    td.add_argument("--all", action="store_true", help="every design in ~/tools/designs")
    td.add_argument("--dry", action="store_true", help="print the moves, move nothing")
    td.add_argument("--hand-over", action="store_true",
                    help="hand a sheet that waits only for the look over into its target folder unsigned, for hand edits; it stays open and is no deliverable")
    td.set_defaults(fn=cmd_tidy)
    r = sub.add_parser("render", help="sheet -> .svg, or .pdf with -o NAME.pdf")
    r.add_argument("sheet", metavar="SHEET"); r.add_argument("-o", "--out", help="NAME.svg (default) or NAME.pdf")
    r.set_defaults(fn=cmd_render)
    lv = sub.add_parser("live", help="the built KiCad sheet drawn into the open KiCad 11 editor through the API door, left unsaved there (--save has KiCad write it); checked against the file writer's sheet",
                        description=__import__("sch.live", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    lv.add_argument("design", help="the design folder or any of its files")
    lv.add_argument("--socket", default="ipc:///tmp/kicad/api.sock",
                    help="the editor's API socket: the window's is ipc:///tmp/kicad/api.sock, a headless `kicad-cli api-server --socket /tmp/k11.sock SHEET` is ipc:///tmp/k11.sock")
    lv.add_argument("--save", action="store_true",
                    help="have KiCad write the design's sheet after the draw (in the 11 format); default: the window holds it unsaved")
    lv.set_defaults(fn=lambda a: __import__("sch.live", fromlist=["x"]).run(Path(a.design), a.socket, a.save))
    pu = sub.add_parser("pull", help="a sheet saved from its EDA: parts and nets into the circuit file, placements into build/sch/layout.json; --live reads the open KiCad 11 editor instead and writes nothing",
                        description=__import__("sch.pull_report", fromlist=["x"]).__doc__ + "\n" + __import__("sch.sync", fromlist=["x"]).__doc__
                        + __import__("sch.live", fromlist=["x"]).PULL_LIVE,
                        formatter_class=argparse.RawDescriptionHelpFormatter)
    pu.add_argument("sheet", metavar="SHEET", help="the saved sheet; with --live, the design folder or any of its files")
    pu.add_argument("--layout", help="default: the design's build/sch/layout.json")
    pu.add_argument("--force", action="store_true", help="the sheet wins: write over a circuit file that also changed since they last agreed")
    pu.add_argument("--live", action="store_true",
                    help="read the sheet from the open pinned KiCad 11 editor through the API door, saved or not, and report what a pull would change; nothing of the design is written, the file stays the source of truth")
    pu.add_argument("--socket", default="ipc:///tmp/kicad/api.sock",
                    help="with --live, the editor's API socket: the window's is ipc:///tmp/kicad/api.sock, a headless `kicad-cli api-server --socket /tmp/k11.sock SHEET` is ipc:///tmp/k11.sock")
    pu.add_argument("--verbose", "-v", action="store_true",
                    help="also print the pull's working lines (placements, ports pinned, wires, files written) before the report")
    pu.set_defaults(fn=cmd_pull)
    cd = sub.add_parser("card", help="a library block's card: drafted from the block, then ratified",
                        description=__import__("sch.card", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cd.add_argument("design"); cd.add_argument("--note", help="the card's note, kept verbatim")
    cd.add_argument("--ok", action="store_true", help="the draft is ratified")
    cd.set_defaults(fn=cmd_card)
    ps = sub.add_parser("paste", help="a library block into a design, as a block: sch paste DESIGN BLOCK IN=NET OUT=NET; or onto a sheet sch never built: sch paste FILE.kicad_sch BLOCK IN=NET --at X Y",
                        description=__import__("sch.paste", fromlist=["x"]).__doc__ + "\n" + __import__("sch.kicad_paste", fromlist=["x"]).__doc__ + "\n" + __import__("sch.blocklines", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ps.add_argument("design"); ps.add_argument("block", nargs="?"); ps.add_argument("wiring", nargs="*", help="TERMINAL=NET, one per terminal; TERMINAL=nc leaves it open (on a net the block's own parts share, the net stays, the copy's own); RAIL=NET renames a power net")
    ps.add_argument("--lines", action="store_true", help="no block: bring the board lines (near, bypass, tuck, tap, put, class) of the blocks the design already pasted from their library blocks, renamed; names after DESIGN limit it to those blocks (sch.blocklines)")
    ps.add_argument("--dry", action="store_true", help="with --lines: say what would come, write nothing")
    ps.add_argument("--as", dest="as_", metavar="NAME", help="what the design calls this copy: its block line and the prefix of its internal nets (default: the block's first word, uppercase)")
    ps.add_argument("--at", nargs=2, type=float, metavar=("X", "Y"), help="(FILE.kicad_sch only) where the block's top-left corner lands, page mm, Y down; default beside the drawing")
    ps.set_defaults(fn=cmd_paste)
    bl = sub.add_parser("blocks", help="every card in ~/tools/library/blocks, headline and envelope")
    bl.set_defaults(fn=cmd_blocks)
    pk = sub.add_parser("pluck", help="a group of parts out of a sheet the tool never built, into a one-block design folder",
                        description=_pluck_kicad.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    pk.add_argument("sheet", metavar="SHEET"); pk.add_argument("refs", nargs="*", help="the parts; none means the whole sheet")
    pk.add_argument("-o", "--out", required=True, help="the design folder to make (its name is the block's)")
    pk.set_defaults(fn=cmd_pluck)
    pk_ = sub.add_parser("pack", help="the sheet's blocks set out again in reading order on the smallest landscape page, each moved whole",
                         description=__import__("sch.cli", fromlist=["x"]).cmd_pack.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    pk_.add_argument("design", help="the design: its folder, circuit file or sheet")
    pk_.add_argument("--dry", action="store_true", help="say what would move and what the checks find; write nothing")
    pk_.add_argument("--figures", action="store_true", help="also set each block's unwired figures out again inside it, "
                     "each whole, where the block stands taller or emptier than a landscape page wants; those blocks' tiles "
                     "change and are open for a look again")
    pk_.add_argument("--force", action="store_true", help="write even where the checks find the page draws more symbols than before")
    pk_.set_defaults(fn=cmd_pack)
    rb = sub.add_parser("rebuild", help="redraw one block and freeze the rest: drops that block's placements, ports and wires, then builds",
                        description=__import__("sch.cli", fromlist=["x"]).cmd_rebuild.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    rb.add_argument("circuit"); rb.add_argument("--block", action="append", required=True, metavar="NAME", help="the block line's name (repeatable or comma-separated)")
    rb.add_argument("--for", dest="target", default="kicad", help="which CAD to write (default kicad)")
    rb.set_defaults(fn=cmd_rebuild)
    rnp = sub.add_parser("rename", help="one net's name, in the circuit file, the sheet's labels and the layout: all three or none; --ref: a part's refdes",
                         description=__import__("sch.rename", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    rnp.add_argument("design"); rnp.add_argument("old", metavar="OLD", nargs="?"); rnp.add_argument("new", metavar="NEW", nargs="?")
    rnp.add_argument("more", nargs="*", metavar="OLD NEW", help="more pairs, renamed as one step (a raw KiCad sheet or a page of an adopted design: every page of the project)")
    rnp.add_argument("--design", dest="design_name", metavar="NEW", help="the design itself: docs/OLD.txt and its title, every OLD.* file under the folder "
                     "(kicad, pdf, bom, build copies), KiCad's references inside the project, sheet and board, the review records (signatures stand), "
                     "and the dated folder when it ends in -OLD; fab/ waits for pcb fab. Then the designs registry, sch build, pcb silk --name, pcb fab (the four small boards named)")
    rnp.add_argument("--ref", nargs="+", metavar="OLD NEW", help="parts, not nets: each refdes in the circuit file, layout.json and the review record; the next build writes the sheet. Refused onto a ref the design keeps. Keeps build/sch/before-rename/")
    rnp.set_defaults(fn=cmd_rename)
    dbp = sub.add_parser("design-block", help="a design into a KiCad design block library: its sheet, its board, its card",
                         description=__import__("sch.design_block", fromlist=["x"]).__doc__,
                         formatter_class=argparse.RawDescriptionHelpFormatter)
    dbp.add_argument("design", help="the design folder or any of its files")
    dbp.add_argument("--into", help="the .kicad_blocks library folder (default: tools' library/PARTS.kicad_blocks)")
    dbp.add_argument("--as", dest="as_", help="the block's name in the panel (default: the design folder's)")
    dbp.set_defaults(fn=cmd_design_block)
    sy = sub.add_parser("symbol", help="part.json -> symbol.svg (what `parts render` calls)")
    sy.add_argument("part_json"); sy.add_argument("-o", "--out")
    sy.set_defaults(fn=cmd_symbol)
    fp = sub.add_parser("footprint", help="part.json -> footprint.svg")
    fp.add_argument("part_json"); fp.add_argument("-o", "--out")
    fp.set_defaults(fn=cmd_footprint)
    ad = sub.add_parser("add", help="a part into the design: DESIGN.txt REF PART --net NET=PIN (the pair, placed and routed), or onto a sheet unwired",
                        description=__import__("sch.design_add", fromlist=["x"]).__doc__ + "\n\n" + __import__("sch.kicad_add", fromlist=["x"]).__doc__,
                        formatter_class=argparse.RawDescriptionHelpFormatter)
    ad.add_argument("sheet", metavar="SHEET"); ad.add_argument("lcsc", nargs="+", metavar="PART", help="the maker\'s part number, e.g. NE556DR")
    ad.add_argument("--at", nargs=2, type=float, metavar=("X", "Y"), help="sheet mm (default: beside the drawing)")
    ad.add_argument("--ref", help="refdes (one part only; default: next free for its kind)")
    ad.add_argument("--label", help="a name for the part (CHAIN_A, BLUE), shown where it has no value of its own; the value is the filed part's and cannot be given")
    ad.add_argument("--block", help="the block the part belongs to, by name (KiCad sheet: its Block property, which a pull writes into the block line)")
    ad.add_argument("--with", dest="with_", metavar="REF", help="the block the part REF is in (KiCad sheet, or the pair)")
    ad.add_argument("--net", action="append", metavar="NET=PIN", help="the pair (DESIGN.txt): this pin onto this net; one per pin")
    ad.add_argument("--near", metavar="REF[.PIN]", help="the pair: look for the spot around this part or pin (default: the pin it shares its first signal net with)")
    ad.add_argument("--value", help="the pair: the value the part line says (must agree with the filed part's)")
    ad.add_argument("--kind", help="the pair: kind=... on the part line (ic, connector, ...)")
    ad.add_argument("--radius", type=int, default=None, help="the pair: grids around the origin to try (default 8, widened once by the part's own reach when nothing fits there)")
    ad.add_argument("--no-build", action="store_true", help="the pair: write the circuit file and layout, do not build the sheet")
    ad.set_defaults(fn=cmd_add)
    hd = sub.add_parser("header", help="a dev-board header into the circuit file: pin 1 GND, pin 2 the supply, then --signals in the order given",
                        description=__import__("sch.header", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    hd.add_argument("design", metavar="DESIGN.txt"); hd.add_argument("ref", metavar="REF"); hd.add_argument("part", metavar="PART", help="the header, e.g. 61300811121 (1x8 2.54 mm)")
    hd.add_argument("--signals", nargs="+", required=True, metavar="NET",
                    help="nets for pins 3 on, in the order the chip's pins leave the package toward the header")
    hd.add_argument("--label", help="the header's name on the sheet (PORTA)")
    hd.add_argument("--supply", metavar="NET", help="pin 2's rail (default: a rail the signals' chips are on, else one made on the board)")
    hd.add_argument("--block", help="the block a new ref joins (default: a block of its own, named for --label, else HDR); a ref already in a block stays there")
    hd.set_defaults(fn=cmd_header)
    rm = sub.add_parser("remove", help="take parts off an existing sheet by refdes",
                        description=__import__("sch.kicad_remove", fromlist=["x"]).__doc__,
                        formatter_class=argparse.RawDescriptionHelpFormatter)
    rm.add_argument("sheet", metavar="SHEET"); rm.add_argument("refs", nargs="+", metavar="REF")
    rm.add_argument("--prune", action="store_true", help="after the parts go, clear what a block removal leaves: wire runs with an end in the air, rail symbols and junction dots touching nothing, round after round; a wire under a hierarchical or global label stays, and a prune that would change any net of the project (kicad-cli on the root sheet) is refused")
    rm.set_defaults(fn=cmd_remove)
    fx = sub.add_parser("fix", help="--parts: swap parts in place, each taking the number and value its circuit line names, the drawing untouched")
    fx.add_argument("sheet", metavar="SHEET")
    fx.add_argument("--parts", nargs="?", const="", metavar="CIRCUIT", help="every part takes the number and value its circuit line names, its filed ratings (`parts ratings`) as fields, the DNP flag when the line says dnp, and in_bom no when it says holes (default: the design's circuit file)")
    fx.add_argument("--swap", action="store_true", help="with --parts on a KiCad sheet: a part whose footprint changes takes it too; `pcb update --swap` carries it to the board")
    fx.add_argument("--reseat", action="store_true", help="with --parts on a KiCad sheet: a drawn part whose filed symbol's pins grew or shrank along their own axes takes it; the part stays, each wire end slides with its pin's tip, a pin that would run into anything is refused by name. Keeps build/sch/NAME.before-fix.kicad_sch")
    fx.add_argument("--only", metavar="REF[,REF]", help="with --parts: touch these parts and no others. Without it every part that differs from its line is rewritten, a pasted block's own symbols included")
    fx.add_argument("--rails", action="store_true", help="(KiCad) every rail symbol upright whichever way its library drew it, value text beside it, #PWR reference unique")
    fx.add_argument("--text", metavar="REF[,REF]", help="(KiCad) seat these parts' reference and value beside the body, level")
    fx.add_argument("--nc", action="store_true", help="(KiCad) a no-connect mark on every pin the circuit file puts on no net, as the writer draws them")
    fx.add_argument("--tables", action="store_true", help="(KiCad) the library tables beside the sheet: a row naming the design's own copy PARTS is renamed to the design's name, so PARTS is the main library")
    fx.set_defaults(fn=cmd_fix)
    ad = sub.add_parser("adopt", help="bring a design into shape: a folder (one circuit file, tidy, a KiCad project adopted) or a KiCad root sheet sch never built",
                        description=cmd_adopt.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ad.add_argument("sheet", metavar="FOLDER|ROOT.kicad_sch"); ad.add_argument("--name", help="the design's name (default: the root sheet's stem)")
    ad.set_defaults(fn=cmd_adopt)
    cn = sub.add_parser("connector", help="redraw a connector's pin wiring on a KiCad sheet sch never built: a rail, GND, a label or open per pin",
                        description=__import__("sch.kicad_edit", fromlist=["x"]).__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cn.add_argument("sheet", metavar="FILE.kicad_sch"); cn.add_argument("ref", metavar="REF")
    cn.add_argument("specs", nargs="+", metavar="SPEC", help="per pin, in pin-number order: VBAT | +12V | GND | NAME | NAME/ | open")
    cn.add_argument("--down", dest="orient", action="store_const", const="down", help="turn the part so its pins point down")
    cn.add_argument("--right", dest="orient", action="store_const", const="right")
    cn.add_argument("--left", dest="orient", action="store_const", const="left")
    cn.add_argument("--at", nargs=2, type=float, metavar=("X", "Y"), help="move the part's anchor there first (mm)")
    cn.add_argument("--from", dest="old", metavar="OLD,OLD,..", help="the old pin order's nets, when pins are renumbered: a wire cut at another part takes the old pin's name")
    cn.add_argument("--bus", type=int, default=10, help="grids from a sideways pin's tip to the shared ground bus (default 10)")
    cn.add_argument("--force", action="store_true", help="write even when a cut stub or new wire changes a net beyond the connector's pins (it refuses by default)")
    cn.set_defaults(fn=cmd_connector)
    h = sub.add_parser("help-format", help="describe the circuit file")
    h.set_defaults(fn=cmd_help_format)
    for name, sp in sub.choices.items():     # VERB --help opens with the verb's manual entries
        m = _manual(name)
        if m:
            sp.description = m + ("\n\n" + sp.description if sp.description else "")
            sp.formatter_class = argparse.RawDescriptionHelpFormatter
    sub.metavar = "VERB"
    sub._choices_actions = []     # `sch --help` is the docstring's table, one line per verb; argparse's own list under it said each verb twice
    a, extra = p.parse_known_args(argv)
    if extra and a.cmd == "paste" and not any(x.startswith("-") for x in extra):
        # argparse fills DESIGN BLOCK WIRING in one go, so `sch paste . BLOCK --as ADC SDA=SDA` left
        # the wiring after --as unrecognized: words after an option are the block (if not yet
        # given) and the wiring, as they are before it
        if a.block is None:
            a.block, extra = extra[0], extra[1:]
        a.wiring = list(a.wiring) + extra
    elif extra:
        p.error(f"unrecognized arguments: {' '.join(extra)}")
    # the design argument, the first positional, may be a registered name:
    # one resolver for every verb (project.resolve)
    from .project import resolve
    first = next((x.dest for x in sub.choices[a.cmd]._actions if not x.option_strings), None)
    if first and isinstance(getattr(a, first, None), str):
        setattr(a, first, resolve(getattr(a, first)))
    rc = a.fn(a)
    if a.cmd in WRITES and not _SHAPE_SAID and rc == 0 and not getattr(a, "dry", False):
        _shape_line(a)                           # a refusal or a dry run wrote nothing: its own line stays last
    return rc


WRITES = {"build", "edit", "pack", "gather", "paste", "rebuild", "rename", "pull", "add", "remove", "fix", "connector", "adopt", "header"}


_SHAPE_SAID = False


def _shape_note(pj) -> str | None:
    """While the folder is out of shape, the line that says tidy is not
    optional; None when it is in shape. A sheet whose checks
    pass and that waits only for the look is not tidy's yet: the look comes
    first and the build after the sign promotes it. Every build said
    "tidy: REQUIRED" beside `next: sch review`, and a tidy then handed the
    unsigned sheet over (block#6, block#11, board#11)."""
    from . import tidy
    root = [f"{p.name} at the root" for p in pj.untidy()]
    staged = [f"{t}/ has no {st.name}; it waits in build/sch" for t, st in tidy.unpromoted(pj)]
    looking = tidy.waits_for_look(pj)
    now = root + ([] if looking else staged)
    lines = [f"tidy: REQUIRED, not optional -- {'; '.join(now)}. Run: sch tidy {pj.root}"] if now else []
    if looking:
        lines.append(f"tidy: not yet for the sheet -- {'; '.join(staged)} for the look: sch review first;"
                     f"the build after the sign promotes it into its folder")
    return "\n".join(lines) or None


def _shape_line(a) -> None:
    """The same line as a writing verb's last, for a verb that prints no next: line."""
    where = next((getattr(a, k) for k in ("circuit", "design", "layout", "sheet") if getattr(a, k, None)), None)
    if where is None:
        return
    try:
        note = _shape_note(project(where))
    except SystemExit:
        return
    if note:
        print(note)


if __name__ == "__main__":
    sys.exit(main())
