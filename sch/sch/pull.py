# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch pull: a hand-saved sheet's placements back into layout.json.

What survives here are the reads a pull shares with a replay: how each
part's own symbol comes from the library entry its instance names
(`sheet_folds`, `derive_folds`), the symbol and the identity the sheet
itself states for every placed part (`sheet_symbols`, `sheet_idents`),
and which of those the circuit file may adopt (`swapped`,
`adopt_symbols`, `adoptions_after_pull`). A pulled drawing is the
person's, and their wires were drawn to the symbols in their file.
"""
from __future__ import annotations

import math

import json
from pathlib import Path


def _entry_comp(sy):
    from lcsc2kicad.part import ComponentData, Footprint
    return ComponentData(lcsc_id="", manufacturer="", mpn=sy.lib_name, description="", package="",
                         ref_des="U", value="", symbol=sy.symbol, footprint=Footprint(name="", pads=[]))


def _pin_shape(sym) -> list:
    return [(q.number, round(q.x, 3), round(q.y, 3), q.orientation) for q in sym.pins]


def sheet_folds(sheet: Path, layout_path: Path | None = None) -> dict[str, tuple[float, bool]]:
    """ref -> (turn, mirrored): how each part's own symbol comes from the
    shared library entry its instance names on a KiCad sheet sch wrote
    (kicad_out._orientations). The writer states it on the instance as a
    Fold property. A sheet written has no such property; for
    it, what a replay worked out while it could (`derive_folds`) is kept
    in layout.json under the sheet's hash, which a fold survives: it is a
    relation between two symbols, and no placement enters it."""
    if sheet.suffix != ".kicad_sch" or not sheet.exists():
        return {}
    from .kicad_in import contents
    from .kicad_out import parse_fold
    from .sync import sha
    kept = {}
    if layout_path is not None:
        try:
            data = json.loads(Path(layout_path).read_text())
        except (OSError, ValueError):
            data = {}
        kept = ((data.get("folds") or {}).get(sha(sheet)) or {})
    out = {}
    for sy in contents(sheet).symbols:
        f = parse_fold(sy.props.get("Fold", "")) or parse_fold(kept.get(sy.ref, ""))
        if f is not None:
            out[sy.ref] = f
    return out


def derive_folds(sheet: Path, layout_path: Path) -> dict[str, tuple[float, bool]]:
    """The folds of a sheet written before the writer stated them, worked
    out from the placements it was written from -- only while those are
    the layout's current ones, i.e. the sheet's bytes are what the layout
    last recorded (`synced`). A part whose instance turns its entry other
    than its placement turns it was folded onto that entry. On the
    client test board C67's adopted cap, pin 1 on the right, became the
    entry, and C80's filed cap, pin 1 on the left, went out as that entry
    at 180 with (mirror y); read back as the entry alone, C80 took C67's
    pins under its own unmirrored placement and CPL's wire ran into the
    CPH pin, on every OUTn. Empty for any other sheet: a placement
    turned since (`sch edit turn`) would read as a fold and be undone."""
    from .kicad_in import contents, drawn_orientation
    from .kicad_pull import _VAR
    from .sync import sha
    from .variants import transform
    try:
        data = json.loads(Path(layout_path).read_text())
    except (OSError, ValueError):
        return {}
    if sheet.suffix != ".kicad_sch" or sha(sheet) not in set(((data.get("synced") or {}).get("sheets") or {}).values()):
        return {}
    places = data.get("placements") or {}
    out = {}
    for sy in contents(sheet).symbols:
        p = places.get(sy.ref)
        if p is None or sy.symbol is None or not sy.symbol.pins or "Fold" in sy.props:
            continue
        if _VAR.search(sy.lib_name):
            continue                             # a baked variant: sheet_symbols un-bakes it
        comp = _entry_comp(sy)
        a, f = drawn_orientation(math.radians(sy.angle), sy.mirror_y, sy.mirror_x)
        pa, pf = float(p.get("angle", 0.0)), bool(p.get("hflip"))
        drawn = _pin_shape(transform(comp, a, f).symbol)
        if _pin_shape(transform(comp, pa, pf).symbol) == drawn:
            continue                             # drawn as placed: no fold
        for k in range(4):
            for m in (False, True):
                if _pin_shape(transform(transform(comp, k * math.pi / 2, m), pa, pf).symbol) == drawn:
                    out[sy.ref] = (k * math.pi / 2, m)
                    break
            if sy.ref in out:
                break
    return out


def sheet_symbols(sheet: Path, folds: dict[str, tuple[float, bool]] | None = None) -> dict[str, object]:
    """Each placed part's symbol as the sheet itself draws it.

    A pulled drawing is the person's, and their wires were drawn to the
    symbols in their file. The parts library may draw the same part
    another way: legacy sheet's MMBT3906 has the emitter and collector swapped
    in Y between the two, so a wire snapped to the library's pin 2 ran
    through the library's pin 3 and shorted the transistor. The
    file carries the answer; `pluck` has always used it, and a replay
    now does too. Only the symbol is taken -- the filed part keeps its
    footprint, its 3D model and its part number.

    `folds` (`sheet_folds`, `derive_folds`): a part the writer drew as
    another part's entry turned comes back as its own symbol, the entry
    turned by its fold.
    """
    if sheet.suffix == ".kicad_sch":
        # the sheet's lib_symbols, as kicad_in parses them into the tool's
        # frame; read() gives a scene whose items carry no symbol, so this
        # came back empty and every replay of a KiCad sheet drew the filed
        # symbol instead (the legacy sheet: jacks, transistors and caps with
        # their pins moved)
        from .kicad_in import contents
        from .kicad_pull import _VAR
        from .variants import transform
        from lcsc2kicad.part import ComponentData, Footprint
        out = {}
        for sy in contents(sheet).symbols:
            if sy.symbol is None or not sy.symbol.pins:
                continue
            if folds and sy.ref in folds:
                turn, mirrored = folds[sy.ref]
                out[sy.ref] = transform(_entry_comp(sy), turn, mirrored).symbol
                continue
            # sch writes one library entry per orientation (NAME_r3, _r2f), and
            # kicad_pull folds that baked turn into the placement's angle. The
            # symbol handed back here must be un-baked to match, or an adopted
            # part turns twice: a node board's upright 5.1k is the filed R baked at
            # 270, the pull says 270, and the baked copy on top of that lay
            # flat with pin 1 a pin's length off its wire (a link board).
            # transform is flip-then-turn, so the inverse is turn back, then flip.
            m = _VAR.search(sy.lib_name)
            sym = sy.symbol
            if m:
                q, f = int(m.group(1)), bool(m.group(2))
                comp = ComponentData(lcsc_id="", manufacturer="", mpn=sy.lib_name, description="", package="",
                                     ref_des="U", value="", symbol=sym, footprint=Footprint(name="", pads=[]))
                sym = transform(transform(comp, -q * math.pi / 2, False), 0.0, f).symbol
            out[sy.ref] = sym
        return out
    return {}


def sheet_idents(sheet: Path) -> dict[str, str]:
    """Each placed part's identity as the sheet states it: the LCSC id,
    or the MPN when the sheet carries no id. `swapped` reads this."""
    if sheet.suffix == ".kicad_sch":
        from .kicad_in import contents
        out = {}
        for sy in contents(sheet).symbols:
            have = (sy.props.get("LCSC") or sy.props.get("MPN") or "").strip()
            if have:
                out[sy.ref] = have
        return out
    return {}


def swapped(circ, idents: dict) -> list[str]:
    """Refs the circuit file has pointed at a different part since the
    pull. The sheet's own symbol must not be adopted for these: the ref
    is the same, the part is not, and adopting would draw the old part
    under the new part's name -- the swap could never land (the sensor
    node's 20 XH connectors, S-series to B-series)."""
    out = []
    for ref, part in circ.parts.items():
        have = (idents.get(ref) or "").upper()
        if not have or getattr(part, "comp", None) is None:
            continue
        names = part_names(part)
        if names and have not in names:
            out.append(ref)
    return out


def part_names(part) -> set[str]:
    """Every name a circuit part answers to, upper-cased: the ident its
    line gives, and the filed LCSC id and MPN."""
    comp = getattr(part, "comp", None)
    return {(getattr(comp, "lcsc_id", "") or "").upper(),
            (getattr(comp, "mpn", "") or "").upper(),
            str(getattr(part, "ident", "") or "").upper()} - {""}


def adopt_symbols(circ, symbols: dict, skip=()) -> list[str]:
    """Give the circuit's parts the sheet's symbols where they differ.
    Returns the refs changed, for the report. `skip` names the refs the
    circuit file has repointed at another part (`swapped`)."""
    import copy
    changed = []
    for ref, part in circ.parts.items():
        if ref in skip:
            continue
        sym = symbols.get(ref)
        if sym is None or part.comp is None or part.comp.symbol is None:
            continue
        def shape(s):
            return [(q.number, round(q.x, 3), round(q.y, 3), q.orientation) for q in s.pins]
        if shape(part.comp.symbol) == shape(sym):
            continue

        fresh = copy.deepcopy(part.comp)
        fresh.symbol = sym
        try:
            object.__setattr__(fresh, "own_shape", True)   # kicad_out names its lib entry for this shape
        except Exception:
            pass
        part.comp = fresh
        changed.append(ref)
    return changed


def adoptions_after_pull(adopted: dict, on_sheet: set, own: set, sheet: str, idents: dict | None = None) -> dict:
    """The layout's adoption map after a pull of `sheet`: a part the sheet
    draws with its own shape adopts that shape, and a part the sheet draws
    with the filed symbol keeps no adoption from anywhere else, since the
    pull read its turn against the filed symbol. Kept, the adoption's own
    turn went on top of the pulled one: four stepper caps adopted from
    stepper-driver's sheet moved their rail symbols two grids off their pins
    on the next build of the test board, in diagonal wires.
    `idents` names the part each adopted ref is, recorded as `part` so
    adopt_into can tell when the circuit file has since swapped it."""
    out = {r: v for r, v in (adopted or {}).items() if r not in on_sheet or r in own}
    for r in own:
        out[r] = {"sheet": sheet, "ref": r}
        if (idents or {}).get(r):
            out[r]["part"] = idents[r]
    return out
