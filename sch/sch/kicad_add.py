# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch add on a KiCad sheet: a part from the parts library onto an
existing NAME.kicad_sch, wired to nothing. The symbol goes into the
sheet's lib_symbols and into PARTS.kicad_sym beside it (the design's own
library); its Footprint names the part's own footprint in the shared
library (PARTS:<part>, ${PARTS_LIB}/PARTS.pretty, the parts repo), which is where
Update PCB finds it and its STEP: a design carries no PARTS.pretty or
PARTS.3dshapes. The instance carries LCSC and MPN, which is how a later `sch pull`
knows the part. The part lands at --at (KiCad page mm, Y down, what the
editor's cursor reads) or beside the drawing, on the 1.27 mm grid, with
the next free refdes for its kind. Its value is the filed part's and
cannot be given; `--label` names it (a connector's CHAIN_A, an LED's
BLUE), shown where the part has no value. `--block NAME` sets the Block
property the pull reads, and is always a name; `--with U4` means U4's
block and is always a part. Without either, a wired part joins the
block its neighbours share at the pull."""
from __future__ import annotations

import re

import shutil
import sys
from pathlib import Path

from lcsc2kicad.writers.kicad import LIB, symbol_name, symbol_node

from . import parts_repo, sexpr
from .kicad_out import _Ids, _property
from .model import GRID, RATING_FIELDS
from .scene import MARK_H, marking_positions, rating_positions
from .sexpr import Str, dump


def _rating_props(ratings: dict, x: float, y: float, spot=None) -> list:
    """The filed ratings as symbol fields: Voltage at `spot` (page mm and
    justify) when it is to be printed, every other one hidden."""
    out = []
    for key, name in RATING_FIELDS:
        v = ratings.get(key, "")
        if v and key == "voltage" and spot:
            out.append(_property(name, v, spot[0], spot[1], just=spot[2]))
        elif v:
            out.append(_property(name, v, x, y, hide=True))
    return out


def _next_line(value_prop: list, ref_prop: list | None, sym_deg: float) -> tuple:
    """A drawn Value field's next line, away from the Reference, as (x, y,
    justify) in page mm: where `sch fix --parts` prints a rating on a
    sheet that has none. The value reads at its own angle plus the
    symbol's; across one that reads upward the line steps in x."""
    vx, vy, vrot = sexpr.floats(value_prop, "at", 3)
    ax = 1 if round((vrot + sym_deg) / 90) % 2 == 0 else 0
    v = [vx, vy]
    r = sexpr.floats(ref_prop, "at")[:2] if ref_prop is not None else None
    away = (v[ax] - r[ax]) if r else 1.0                   # page Y is down: no reference, the line goes below
    v[ax] = round(v[ax] + (MARK_H * 1.3 if away >= 0 else -MARK_H * 1.3), 4)
    eff = sexpr.get(value_prop, "effects")
    jst = sexpr.get(eff, "justify") if eff else None
    return v[0], v[1], [str(j) for j in jst[1:]] if jst else None, vrot


def _refs(top: list) -> list[tuple[str, float, float]]:
    out = []
    for n in top:
        if isinstance(n, list) and n and n[0] == "symbol":
            ref = ""
            for p in sexpr.find(n, "property"):
                if len(p) > 2 and str(p[1]) == "Reference":
                    ref = str(p[2])
            at = sexpr.floats(n, "at")
            if ref and not ref.startswith("#") and at:
                out.append((ref, at[0], at[1]))
    return out


def _next_ref(refs: list[str], prefix: str) -> str:
    import re
    used = {int(m.group(1)) for r in refs for m in [re.match(rf"^{re.escape(prefix)}(\d+)$", r)] if m}
    n = 1
    while n in used:
        n += 1
    return f"{prefix}{n}"


def _beside(placed: list[tuple[str, float, float]]) -> tuple[float, float]:
    """Right of the rightmost part, level with the topmost, on the grid."""
    if not placed:
        return 25.4, 25.4
    x = max(p[1] for p in placed) + 8 * GRID
    y = min(p[2] for p in placed)
    return round(round(x / GRID) * GRID, 4), round(round(y / GRID) * GRID, 4)


def library_add(folder: Path, lib: str, comp, kind: str, sym: list) -> list[str]:
    """The design's own symbol library beside the sheet (PARTS.kicad_sym, on
    the design's row of its sym-lib-table) grows by this part's symbol,
    under its bare name; a symbol already there is kept. No footprint and
    no STEP is copied: the Footprint field names the part's own in
    the shared library, and what that library lacks is said. The design's
    kicad/ folder gets its parts.lock. Returns notes."""
    # the symbol library's own reader and writer, as `parts library` files it
    from lcsc2kicad.sx import Str as LStr, dump as ldump, parse as lparse
    from lcsc2kicad.writers.kicad import GENERATOR, SYM_VERSION, _with_identity
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    symfile = folder / f"{lib}.kicad_sym"
    doc = lparse(symfile.read_text(encoding="utf-8"))[0] if symfile.exists() else \
        ["kicad_symbol_lib", ["version", SYM_VERSION], ["generator", LStr(GENERATOR[0])], ["generator_version", LStr(GENERATOR[1])]]
    node = list(sym)
    node[1] = LStr(str(node[1]).split(":", 1)[-1])
    name = str(node[1])
    at = [i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] == "symbol" and str(n[1]) == name]
    if not at:
        _with_identity(node, comp)
        doc.append(node)
        symfile.write_text(ldump(doc) + "\n", encoding="utf-8")
    elif _with_identity(doc[at[0]], comp):
        symfile.write_text(ldump(doc) + "\n", encoding="utf-8")      # filed before its LCSC and MPN rode on it
    else:
        notes.append(f"{name}: symbol already in {lib}.kicad_sym")
    if comp.footprint.pads:
        fn = parts_repo.own_footprint(comp)
        shared = parts_repo.kicad_dir() / f"{lib}.pretty" / f"{fn}.kicad_mod"
        if not shared.is_file():
            notes.append(f"{lib}:{fn} is not in the shared library ({shared.parent}): `parts library add {comp.mpn or comp.lcsc_id}`, "
                         "or Update PCB finds no footprint")
    else:
        notes.append(f"{comp.mpn or comp.lcsc_id}: no footprint filed")
    parts_repo.stamp(folder)
    return notes


def block_of(path: Path, ref: str, circuit_blocks: dict | None = None) -> str:
    """`--with U4`: U4's block, from its Block property on the sheet,
    else from the circuit file's block lines. A part that is not on the
    sheet, or is in no block, is a refusal; nothing is guessed."""
    if not ref:
        return ""
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else []
    props_of: dict[str, dict] = {}
    for n in top:
        if isinstance(n, list) and n and n[0] == "symbol":
            props = {str(p[1]): str(p[2]) for p in sexpr.find(n, "property") if len(p) > 2}
            if props.get("Reference"):
                props_of[props["Reference"]] = props
    if ref not in props_of:
        raise SystemExit(f"--with {ref}: no part {ref} on the sheet")
    b = props_of[ref].get("Block", "").strip()
    if not b and circuit_blocks:
        b = next((name for name, refs in circuit_blocks.items() if ref in refs), "")
    if not b:
        raise SystemExit(f"{ref} is in no block; --block NAME names one, or give {ref} one first")
    return b


def add(path: Path, lcscs: list[str], at: tuple[float, float] | None, ref: str | None, label: str = "", block: str = "") -> int:
    from . import library
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else None
    if top is None:
        print(f"{path}: not a KiCad schematic", file=sys.stderr)
        return 2
    lib = LIB
    from .kicad_out import nickname
    nick = nickname(path.parent, path.stem)      # placed from the design's own library
    libs = sexpr.get(top, "lib_symbols")
    if libs is None:
        print(f"{path}: no lib_symbols", file=sys.stderr)
        return 2
    root = str(sexpr.get(top, "uuid")[1])
    placed = _refs(top)
    # a refdes is unique across the project, not the sheet: on the client control board an
    # add on the dash sheet handed out U1, the MCU's name on the mcu sheet
    from .kicad_paste import _project_refs
    refs = sorted(set(p[0] for p in placed) | _project_refs(Path(path).resolve().parent))
    x0, y0 = at if at else _beside(placed)
    guessed = at is None
    ids = _Ids(f"add:{lib}:{len(placed)}:{':'.join(lcscs)}")
    embedded = {str(n[1]) for n in libs if isinstance(n, list) and n and n[0] == "symbol"}
    for i, lcsc in enumerate(lcscs):
        comp = library.fetch(lcsc)
        kind = "passive" if len(comp.symbol.pins) == 2 else "ic"
        name = symbol_name(comp)
        mpn = comp.mpn or comp.lcsc_id or lcsc
        refdes = ref if (ref and len(lcscs) == 1) else _next_ref(refs, comp.ref_des or "U")
        value = comp.value or ""                                 # the part's own; nothing else is a value
        shown = value or label
        sym = symbol_node(comp, name, kind, shown or mpn, lib=nick)
        if f"{nick}:{name}" not in embedded:
            libs.append(sym); embedded.add(f"{nick}:{name}")
        notes = library_add(path.parent, lib, comp, kind, sym)
        if i == 0:
            from .kicad_out import parts_shadows
            if parts_shadows(path.parent):
                notes.append("the design's library tables name its own copy PARTS, hiding the main library: "
                             f"`sch fix {path.name} --tables`")
        refs.append(refdes)
        x, y = round(x0 + i * 8 * GRID, 4), y0
        rat = library.ratings(lcsc)
        show_v = kind == "passive" and bool(shown) and bool(rat.get("voltage"))
        if show_v:
            (rx, ry, rh), (vx, vy, vh), (gx, gy, gh) = rating_positions(comp, 0.0, False, 1)
        else:
            (rx, ry, rh), (vx, vy, vh) = marking_positions(comp, 0.0, False, 1)
        just = {"Left": "left", "Right": "right", "Center": None}
        props = [_property("Reference", refdes, round(x + rx, 4), round(y - ry, 4), just=just[rh]),
                 _property("Value", shown or mpn, round(x + vx, 4), round(y - vy, 4), hide=not shown, just=just[vh]),
                 _property("Footprint", f"{lib}:{parts_repo.own_footprint(comp)}" if comp.footprint.pads else "", x, y, hide=True),
                 _property("Datasheet", comp.datasheet_url or "", x, y, hide=True),
                 _property("Description", comp.description or "", x, y, hide=True),
                 _property("LCSC", comp.lcsc_id or (lcsc if re.match(r"^C\d+$", lcsc or "") else ""), x, y, hide=True),
                 _property("MPN", mpn, x, y, hide=True),
                 _property("Block", block or "", x, y, hide=True),
                 _property("Label", label or "", x, y, hide=True)]
        props += _rating_props(rat, x, y, (round(x + gx, 4), round(y - gy, 4), just[gh]) if show_v else None)
        node = ["symbol", ["lib_id", Str(f"{nick}:{name}")], ["at", x, y, 0], ["unit", 1],
                ["exclude_from_sim", "no"], ["in_bom", "yes"], ["on_board", "yes"], ["dnp", "no"], ["uuid", ids()]]
        node += props
        node += [["pin", Str(p.number), ["uuid", ids()]] for p in comp.symbol.pins]
        node.append(["instances", ["project", Str(lib), ["path", Str(f"/{root}"), ["reference", Str(refdes)], ["unit", 1]]]])
        # after the last symbol, before wires and the sheet_instances tail
        last = max((k for k, n in enumerate(top) if isinstance(n, list) and n and n[0] == "symbol"), default=None)
        if last is None:
            last = max((k for k, n in enumerate(top) if isinstance(n, list) and n and n[0] == "lib_symbols"), default=len(top) - 1)
        top.insert(last + 1, node)
        print(f"{refdes}  {mpn} ({lcsc}){'  ' + value if value else ''}{'  label ' + label if label else ''}  at {x:g} {y:g}{' (guessed: beside the drawing)' if guessed else ''}"
              f"  {lib}:{name}, {lib}:{parts_repo.own_footprint(comp) if comp.footprint.pads else 'no footprint'}"
              + (f"  block {block}" if block else "  no block: give it one with --block, or its Block property in KiCad, or wire it and the pull joins it to its neighbours' block")
              + ("  " + "; ".join(notes) if notes else ""))
    path.write_text(dump(doc[0]) + "\n", encoding="utf-8")
    return 0


def _pads(sheet_dir: Path, lib_id: str) -> list | None:
    """A footprint's pads as (number, shape, x, y, w, h) from LIB.pretty beside
    the sheet (a packaged design, or one not yet repointed), else the shared
    library (the parts repo's kicad/); None when neither has it."""
    lib, _, name = lib_id.partition(":")
    main_lib = parts_repo.kicad_dir()
    for d in (sheet_dir, main_lib):
        f = d / f"{lib}.pretty" / f"{name}.kicad_mod"
        if f.exists():
            node = sexpr.parse(f.read_text(encoding="utf-8"))[0]
            out = []
            for pd in (n for n in node if isinstance(n, list) and n and n[0] == "pad"):
                at = sexpr.floats(pd, "at") or [0.0, 0.0]
                size = sexpr.floats(pd, "size") or [0.0, 0.0]
                out.append((str(pd[1]), str(pd[3]) if len(pd) > 3 else "", round(at[0], 2), round(at[1], 2), round(size[0], 2), round(size[1], 2)))
            return sorted(out)
    return None


def _set_ratings(node: list, props: dict, ratings: dict, kind: str) -> list[str]:
    """The filed ratings onto one placed symbol: a field already there
    takes the filed text where it stands; a new Voltage on a passive
    whose value shows prints on the value's next line, any other new
    field goes in hidden. Returns what it set, as "Voltage 25V"."""
    x, y, deg = sexpr.floats(node, "at", 3)
    done = []
    for key, name in RATING_FIELDS:
        v = ratings.get(key, "")
        if not v:
            continue
        if name in props:
            if str(props[name][2]) == v:
                continue
            props[name][2] = Str(v)
        else:
            val = props.get("Value")
            if key == "voltage" and kind == "passive" and val is not None and not sexpr.hidden(val) and str(val[2]):
                gx, gy, gj, grot = _next_line(val, props.get("Reference"), deg)
                prop = _property(name, v, gx, gy, just=gj, rot=int(grot))
            else:
                prop = _property(name, v, x, y, hide=True)
            last = max(k for k, c in enumerate(node) if isinstance(c, list) and c and c[0] == "property")
            node.insert(last + 1, prop)
            props[name] = prop
        done.append(f"{name} {v}")
    return done


def _turn_onto(node: list, old_pins, new_pins) -> float | None:
    """The instance angle at which the new symbol's pins land where the
    old symbol's pins sit now, pin by pin, under the instance's own
    mirror; None when no quarter turn does it."""
    import math
    from .kicad_in import instance_point
    angle = sexpr.floats(node, "at", 3)[2]
    mirror = sexpr.get(node, "mirror")
    mx = bool(mirror and str(mirror[1]) == "x"); my = bool(mirror and str(mirror[1]) == "y")

    def place(pins, deg):
        cs, sn = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        return {p.number: instance_point(0.0, 0.0, cs, sn, mx, my, p.x, -p.y) for p in pins}   # Y as kicad_in.read passes it

    want = place(old_pins, angle)
    if len(want) != len(new_pins):
        return None
    for d in (90.0, 180.0, 270.0):
        got = place(new_pins, (angle + d) % 360)
        if set(got) == set(want) and all(math.dist(got[n], want[n]) < 1e-3 for n in want):
            return (angle + d) % 360
    return None


_ALIAS = {"A": "A", "ANODE": "A", "+": "A", "K": "K", "C": "K", "CATHODE": "K", "-": "K"}


def _pin_map(old_names: dict, new_names: dict, ref: str) -> dict | None:
    """Old pin number -> new pin number, by pin name: a diode's anode is
    its anode whatever number the filed part gives it (the imported 1N4148WS
    had 1 = A, JLC's has 1 = K). Identity when the names carry no
    information (1, 2) or agree. None when the names cannot be matched."""
    def norm(n: str) -> str:
        n = (n or "").strip().upper()
        return _ALIAS.get(n, n) if ref[:1] == "D" else n
    if all(norm(v) in ("", k) for k, v in old_names.items()) or all(norm(v) in ("", k) for k, v in new_names.items()):
        return {k: k for k in old_names}
    by_new = {}
    for k, v in new_names.items():
        by_new.setdefault(norm(v), []).append(k)
    out = {}
    for k, v in old_names.items():
        cands = by_new.get(norm(v), [])
        if len(cands) == 1:
            out[k] = cands[0]
        elif k in cands:
            out[k] = k
        elif cands:
            out[k] = cands.pop(0)
        elif set(old_names) == set(new_names):
            return {k: k for k in old_names}         # the same numbers, named in other words (GND_1 / VSS: the STM32)
        else:
            return None
    return out


def _swap_map(ref: str, old_names: dict, new_names: dict, filed_old, sheet_nets: dict, said_nets: list) -> tuple[dict | None, str, dict]:
    """Old pin number -> new pin number for a swap, how it was found, and
    the old pins' names it went by.
    A drawn symbol whose pins carry no names (the import's BZX84: 1, 2, 3
    and nothing else) borrows them from the filed part it was,
    `filed_old`. A circuit file whose net lines already name REF by the new
    part's numbers rules: each drawn pin goes to the number that shares its
    net-mates there, and names that say otherwise are refused, since which
    end is the cathode is a person's call. An old pin on no net (the SOT-23
    zener's NC 2) may drop out. (None, why) when no map places every wired
    pin."""
    def bare(names):
        return all((v or "").strip() in ("", k) for k, v in names.items())
    if bare(old_names) and filed_old is not None:
        filed = {p.number: p.name for p in filed_old.symbol.pins}
        if set(filed) == set(old_names) and not bare(filed):
            old_names = filed
    mates = {p: (frozenset(x for x in k if x[0] != ref), name) for k, name in sheet_nets.items() for r, p in k if r == ref}
    wired = set(mates)
    # per drawn pin, the circuit file's net it is on, design-wide: the one holding all its
    # net-mates on this page (a page's GND is part of the file's GND, never the whole of it
    # ), else the one of its name; and REF's numbers on that net there
    said = []
    for name, pins in said_nets:
        members = [tuple(m.rsplit(".", 1)) for m in pins if "." in m]
        said.append((name, {x for x in members if x[0] != ref}, {p for r, p in members if r == ref}))
    by_nets = {}
    for p, (m, name) in mates.items():
        on = [s for s in said if m and m <= s[1]] or [s for s in said if s[0] == name]
        if len(on) != 1 or len(on[0][2]) != 1 or next(iter(on[0][2])) not in new_names:
            by_nets = None
            break
        by_nets[p] = next(iter(on[0][2]))
    if not by_nets or len(set(by_nets.values())) != len(by_nets) or all(p == q for p, q in by_nets.items()):
        by_nets = None                               # unplaced, or the old numbers still: the names decide

    def fits(m):
        return m is not None and all(m.get(p) in new_names for p in wired)
    by_names = _pin_map(old_names, new_names, ref)
    if not fits(by_names):
        by_names = _pin_map({k: v for k, v in old_names.items() if k in wired}, new_names, ref)
    if not fits(by_names):
        by_names = None
    else:                                            # an unwired pin keeps a number only no wired pin took
        taken = {by_names[p] for p in wired}
        by_names = {k: v for k, v in by_names.items() if k in wired or (v in new_names and v not in taken)}
    if by_nets is not None:
        named = not (bare(old_names) or bare(new_names))
        if by_names is not None and named and any(by_names[p] != q for p, q in by_nets.items()):
            def say(m):
                return ", ".join(f"{old_names.get(p) or p} {p} -> {q}" for p, q in sorted(m.items()) if p in wired)
            return None, f"the circuit file's nets say {say(by_nets)}; the pin names say {say(by_names)}. Which end is which is yours to say", old_names
        return by_nets, "by the circuit file's nets", old_names
    if by_names is None:
        return None, (f"the pins ({', '.join(f'{k}={v}' for k, v in new_names.items())}) do not match the drawn "
                      f"({', '.join(f'{k}={v}' for k, v in old_names.items())}) by name"), old_names
    return by_names, "by name", old_names


def _worse(before: Path, after: Path) -> str:
    """What the drawing lost between two sheets, by the drafter's numbers
    (sch score): more wire crossings or more snakes. Empty when no worse."""
    from .cli import _read
    from .score import score
    a, b = score(_read(before)[0]), score(_read(after)[0])
    out = []
    for k in ("crossings", "snakes"):
        if b.get(k, 0) > a.get(k, 0):
            out.append(f"{k} {a.get(k, 0)} -> {b.get(k, 0)}")
    return ", ".join(out)


def _renumber_circuit(circuit_path: Path, ref: str, pmap: dict) -> None:
    """REF.old -> REF.new on the circuit file's net lines, all at once."""
    import re
    text = circuit_path.read_text(encoding="utf-8")
    hold = {}
    for i, (a, b) in enumerate(pmap.items()):
        if a == b:
            continue
        token = f"\x00{i}\x00"
        text = re.sub(rf"(?<![\w-]){re.escape(ref)}\.{re.escape(a)}(?![\w])", f"{ref}.{token}", text)
        hold[token] = b
    for token, b in hold.items():
        text = text.replace(f"{ref}.{token}", f"{ref}.{b}")
    circuit_path.write_text(text, encoding="utf-8")


def _carry_plan(node: list, libs: list, old_id: str, lib_id: str, new_sym: list, ids, rank: int = 0, pmap: dict | None = None) -> tuple[float | None, dict | None]:
    """The turn and the old pin tips for a swap that keeps the wires: the
    new symbol tried at each quarter turn, the one whose pins move least
    taken when every pin slides along its own axis or the part has at most
    four pins. (None, None) when neither holds."""
    import math
    from . import kicad_edit as ke
    at = sexpr.get(node, "at")
    was = float(at[3]) if len(at) > 3 else 0.0
    old_out = dict(zip(ke.pin_numbers(node, libs), ke.outward(node, libs)))
    added = not any(x is new_sym for x in libs)     # by identity: an equal symbol of another part is not this one
    if added:
        libs.append(new_sym)
    lid = sexpr.get(node, "lib_id"); lid[1] = Str(lib_id)
    cands = []
    for d in (0.0, 90.0, 180.0, 270.0):
        if len(at) > 3:
            at[3] = (was + d) % 360
        else:
            at.append((was + d) % 360)
        new_out = dict(zip(ke.pin_numbers(node, libs), ke.outward(node, libs)))
        m = pmap if pmap is not None else {n: n for n in old_out}     # a pin the map leaves out (an NC one) goes nowhere
        moves = [(n, new_out[m.get(n)][0][0] - t[0], new_out[m.get(n)][0][1] - t[1], o) for n, (t, o) in old_out.items() if m.get(n) in new_out]
        turned = sum(1 for n, _dx, _dy, o in moves if new_out[m.get(n)][1] != o)     # pins no longer pointing the way they did
        total = sum(math.hypot(dx, dy) for _n, dx, dy, _o in moves)
        along = all(abs(dx * o[1] - dy * o[0]) < 0.01 for _n, dx, dy, o in moves)
        cands.append((turned, round(total, 3), d, (was + d) % 360, along))
    cands.sort()
    if rank >= len(cands):
        if added:
            libs[:] = [x for x in libs if x is not new_sym]
        return None, None
    _turned, total, _d, turn, along = cands[rank]
    if len(at) > 3:
        at[3] = was
    lid[1] = Str(old_id)
    # the new body centred where the old pins were: its origin is its centre, the import's was pin 1
    if len(at) > 3:
        at[3] = turn
    else:
        at.append(turn)
    lid[1] = Str(lib_id)
    tips = dict(zip(ke.pin_numbers(node, libs), ke.pin_tips(node, libs)))
    shared = [n for n in old_out if m.get(n) in tips]
    cx = sum(tips[m.get(n)][0] - old_out[n][0][0] for n in shared) / len(shared)
    cy = sum(tips[m.get(n)][1] - old_out[n][0][1] for n in shared) / len(shared)
    cx, cy = round(cx / 1.27) * 1.27, round(cy / 1.27) * 1.27          # on the half grid, pins stay on grid
    if len(at) > 3:
        at[3] = was
    lid[1] = Str(old_id)
    if added:
        libs[:] = [x for x in libs if x is not new_sym]
    if cx or cy:
        ke._shift(node, -cx, -cy)
    what = f"turned {was:g} -> {turn:g} deg, " if turn != was else ""
    what += "every pin slid along its own axis" if along else "wires bent to its pins"
    return turn, {"tips": {n: t for n, (t, _o) in old_out.items()}, "what": what, "along": along}


def _hits(a, b, c, d) -> bool:
    """Segments a-b and c-d touch or cross."""
    def o(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(v) < 1e-4 else (1 if v > 0 else -1)
    from .kicad_edit import _on
    o1, o2, o3, o4 = o(a, b, c), o(a, b, d), o(c, d, a), o(c, d, b)
    if o1 != o2 and o3 != o4:
        return True
    return any(_on(p, *seg) for p, seg in ((c, (a, b)), (d, (a, b)), (a, (c, d)), (b, (c, d))))


def _reseat_plan(top, node, libs, old_lib, new_sym, ref: str):
    """`--reseat`: the filed symbol in place of the drawn one, the part at
    its place and turn, every wire end on a pin's old tip slid to its new
    one. Holds when each pin points the way it did and moved only along
    its own axis (J1's pins grown from one grid to three). Returns
    None when no pin moved, a string naming what is in the way, or the
    moves: (number, old tip, new tip, the wires on the old tip, the
    marks on it, the rails standing on it, wires to delete)."""
    import math
    from . import kicad_edit as ke
    from .kicad_edit import LABELS, _on, _same, _wire_pts
    from .kicad_paste import _ref
    lid = sexpr.get(node, "lib_id"); was_id = str(lid[1])
    old = dict(zip(ke.pin_numbers(node, libs), ke.outward(node, libs)))
    old_box = ke.bbox(node, libs)
    k = next(i for i, x in enumerate(libs) if x is old_lib)
    libs[k] = new_sym; lid[1] = Str(str(new_sym[1]))
    try:
        new = dict(zip(ke.pin_numbers(node, libs), ke.outward(node, libs)))
        new_box = ke.bbox(node, libs)
    finally:
        libs[k] = old_lib; lid[1] = Str(was_id)
    if set(old) != set(new):
        return f"the filed symbol's pins ({len(new)}) are not the drawn one's ({len(old)}); --reseat moves pins, it does not add them"
    tips = [t for t, _o in old.values()]
    hull = (min([old_box[0]] + [t[0] for t in tips]), min([old_box[1]] + [t[1] for t in tips]),
            max([old_box[2]] + [t[0] for t in tips]), max([old_box[3]] + [t[1] for t in tips]))
    if not (hull[0] - 0.01 <= new_box[0] and hull[1] - 0.01 <= new_box[1] and new_box[2] <= hull[2] + 0.01 and new_box[3] <= hull[3] + 0.01):
        return "the filed symbol's body reaches past the drawn one and its pins; that is a redraw, not a reseat"
    sh = ke.Sheet(top)
    others = [n for n in sh.syms if n is not node]
    marks = [n for n in top if isinstance(n, list) and n and n[0] in LABELS + ("junction", "no_connect")]
    moves, why = [], []
    for num in sorted(old, key=lambda q: (len(q), q)):
        (ot, oo), (nt, no) = old[num], new[num]
        if oo != no:
            why.append(f"pin {num} points another way"); continue
        dx, dy = nt[0] - ot[0], nt[1] - ot[1]
        if _same(ot, nt):
            continue
        if abs(dx * oo[1] - dy * oo[0]) > 0.01:
            why.append(f"pin {num} moves sideways"); continue
        grow = dx * oo[0] + dy * oo[1]                  # > 0: the pin reaches further out
        on, gone, allowed = [], [], set()
        for w in sh.wires_at(ot):
            far = sh.other(w, ot)
            ux, uy = far[0] - ot[0], far[1] - ot[1]; L = math.hypot(ux, uy)
            if L < 1e-6 or abs(ux * oo[1] - uy * oo[0]) > 0.01 or ux * oo[0] + uy * oo[1] < 0:
                why.append(f"pin {num}'s wire leaves its tip sideways, toward ({far[0]:g}, {far[1]:g})"); break
            if L < grow - 0.01:
                why.append(f"pin {num}'s wire to ({far[0]:g}, {far[1]:g}) is shorter than the pin grows ({grow:g} mm)"); break
            (gone if abs(L - grow) < 0.01 else on).append(w)
            if abs(L - grow) < 0.01:
                allowed.add((round(far[0], 2), round(far[1], 2)))
        else:
            at_tip = [m for m in marks if _same(tuple(sexpr.floats(m, "at", 2)), ot)]
            rails = [n for n in sh.parts_at(ot) if n is not node and _ref(n).startswith("#")]
            parts = [n for n in sh.parts_at(ot) if n is not node and not _ref(n).startswith("#")]
            if parts:
                why.append(f"pin {num} meets {_ref(parts[0])} pin to pin; a wire between them first")
                continue
            if grow > 0:
                ok_at = lambda p: (round(p[0], 2), round(p[1], 2)) in allowed and _same(p, nt)
                mine = {id(w) for w in on + gone}
                for w in sh.wires:
                    if id(w) in mine:
                        continue
                    a, b = _wire_pts(w)
                    if _hits(ot, nt, a, b) and not (ok_at(a) or ok_at(b)):
                        why.append(f"pin {num} would run into the wire ({a[0]:g}, {a[1]:g})-({b[0]:g}, {b[1]:g})"); break
                for m in marks:
                    p = tuple(sexpr.floats(m, "at", 2))
                    if m not in at_tip and _on(p, ot, nt) and not ok_at(p):
                        why.append(f"pin {num} would run into a {m[0]} at ({p[0]:g}, {p[1]:g})"); break
                for n in others:
                    if n in rails:
                        continue
                    x0, y0, x1, y1 = ke.bbox(n, libs)
                    box = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
                    in_box = x0 - 0.01 <= nt[0] <= x1 + 0.01 and y0 - 0.01 <= nt[1] <= y1 + 0.01
                    if in_box or any(_hits(ot, nt, box[i], box[(i + 1) % 4]) for i in range(4)) \
                            or any(_on(t, ot, nt) and not ok_at(t) for t in sh.tips[id(n)]):
                        why.append(f"pin {num} would run into {_ref(n)}"); break
            moves.append((num, ot, nt, on, at_tip, rails, gone))
    if why:
        return "; ".join(why[:4]) + (" ..." if len(why) > 4 else "")
    return moves or None


def _reseat(top, libs, old_lib, new_sym, moves) -> tuple[int, int, int]:
    """Carry out a _reseat_plan: the filed symbol into lib_symbols, each
    wire end, mark and rail on an old tip onto the new one. Returns
    (wires slid, wires dropped, marks and rails moved)."""
    from . import kicad_edit as ke
    from .kicad_edit import _same
    if str(old_lib[1]) == str(new_sym[1]):
        libs[next(i for i, x in enumerate(libs) if x is old_lib)] = new_sym
    elif not any(x is new_sym for x in libs):
        libs.append(new_sym)
    slid = dropped = moved = 0
    for _num, ot, nt, on, at_tip, rails, gone in moves:
        for w in on:
            for xy in sexpr.find(sexpr.get(w, "pts"), "xy"):
                if _same((float(xy[1]), float(xy[2])), ot):
                    xy[1], xy[2] = round(nt[0], 4), round(nt[1], 4)
            slid += 1
        for w in gone:
            top.remove(w); dropped += 1
        for m in at_tip:
            at = sexpr.get(m, "at"); at[1], at[2] = round(nt[0], 4), round(nt[1], 4); moved += 1
        for r in rails:
            ke._shift(r, nt[0] - ot[0], nt[1] - ot[1]); moved += 1
    return slid, dropped, moved


def fix_parts(path: Path, circuit_path: Path, only: set[str] | None = None, swap: bool = False, rank: int = 0, summary: bool = True, carry: bool = True,
              reseat: bool = False) -> int:
    """sch fix FILE.kicad_sch --parts: every symbol on the sheet takes the
    identity its circuit-file line names, the filed part's own library
    symbol (its lib_id, into lib_symbols and the library beside the
    sheet), footprint, value, LCSC and MPN, KiCad's DNP flag as the
    line's `dnp` says, and in_bom no where the line says `holes`. The drawing stays: position,
    turn, mirror, wires, uuids. A part whose new symbol puts its pins
    elsewhere, or whose footprint would change, is refused by name,
    since the wires on it would come off. Two exceptions: a part whose new
    symbol is the old one turned (R77's 1206 drawn across where the 2512
    stood) turns to put every pin back on its wire, and `swap` lets
    a footprint change through, for `pcb update --swap` to carry. A stale lib id is never left
    behind a field edit. Exit 1 while
    anything was refused.

    `only` names the refs to touch. Without it a sheet whose block was
    pasted with its own symbols loses them: the display board's R11 swap
 also rewrote J3, R1 and R2, and J3's label with them.

    `reseat` takes the filed symbol for a drawn part whose pins only grew
    or shrank along their own axes, the stale embedded copy of the same
    name included: the part stays, each wire end slides with its pin's
    tip, and a pin that would run into anything is refused by name
    (_reseat_plan). Exit 3, nothing written, if a net changed."""
    from . import circuit as cf, library, values
    from .kicad_in import _symbol
    said = cf.parse(circuit_path)
    part_lines, dnp_refs, holes_refs = said.parts, set(said.dnp), set(said.holes)
    if only:
        missing = only - {line[0] for line in part_lines}
        if missing:
            print(f"{', '.join(sorted(missing))}: no part line in {circuit_path.name}", file=sys.stderr)
            return 2
        part_lines = [line for line in part_lines if line[0] in only]
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else None
    if top is None:
        print(f"{path}: not a KiCad schematic", file=sys.stderr)
        return 2
    from . import kicad_edit as ke
    kept = ke._keep(path, "fix") if swap or reseat else None
    before_nets = ke._partition(path) if swap or reseat else None
    reseated = []
    ids = ke._ids(path, "fix")
    libs = sexpr.get(top, "lib_symbols")
    if libs is None:
        print(f"{path}: no lib_symbols", file=sys.stderr)
        return 2
    lib_nodes = {str(n[1]): n for n in libs if isinstance(n, list) and n and n[0] == "symbol"}
    from .kicad_out import nickname
    own = nickname(path.parent, path.stem)
    insts: dict[str, list] = {}
    for n in top:
        if isinstance(n, list) and n and n[0] == "symbol":
            for p in sexpr.find(n, "property"):
                if len(p) > 2 and str(p[1]) == "Reference" and not str(p[2]).startswith("#"):
                    insts[str(p[2])] = n
    refused, changed, notes, carried, renumbers, judged = [], [], [], [], [], []
    for ref, ident, value, _kind, _side, _label in part_lines:
        node = insts.get(ref)
        if node is None:
            refused.append(f"{ref}: in {circuit_path.name}, not on the sheet (sch add puts it there)")
            continue
        # dnp on the part line is KiCad's DNP flag on the symbol: drawn, placed, never fitted
        dn = sexpr.get(node, "dnp")
        want_dnp = "yes" if ref in dnp_refs else "no"
        if dn is None:
            at_ = next((i for i, c in enumerate(node) if isinstance(c, list) and c and c[0] == "uuid"), len(node))
            node.insert(at_, ["dnp", want_dnp])
            changed.append(f"{ref}: dnp {want_dnp}")
        elif str(dn[1]) != want_dnp:
            dn[1] = want_dnp
            changed.append(f"{ref}: dnp {want_dnp}")
        # holes on the part line is in_bom no: the footprint is on the board, nothing fitted, not DNP
        ib = sexpr.get(node, "in_bom")
        want_bom = "no" if ref in holes_refs else "yes"
        if ib is None:
            at_ = next((i for i, c in enumerate(node) if isinstance(c, list) and c and c[0] == "uuid"), len(node))
            node.insert(at_, ["in_bom", want_bom])
            changed.append(f"{ref}: in_bom {want_bom}")
        elif str(ib[1]) != want_bom:
            ib[1] = want_bom
            changed.append(f"{ref}: in_bom {want_bom}")
        props = {str(p[1]): p for p in sexpr.find(node, "property") if len(p) > 2}
        # an import's per-instance variant (`lib_name`, CMP-001-00000-1_1) is what KiCad draws
        # and connects; a filed part's symbol has none, so it goes with the swap (C14's pins)
        variant = sexpr.get(node, "lib_name")
        if variant is not None and str(sexpr.get(node, "lib_id")[1]).startswith((f"{LIB}:", f"{own}:")):
            node.remove(variant); changed.append(f"{ref}: the import's lib_name variant dropped, the {LIB} symbol is the drawing")
        have_lcsc = str(props["LCSC"][2]) if "LCSC" in props else ""
        have_mpn = str(props["MPN"][2]) if "MPN" in props else ""
        have_val = str(props["Value"][2]) if "Value" in props else ""
        comp = library.fetch(ident)
        kind = "passive" if len(comp.symbol.pins) == 2 else "ic"
        mpn = comp.mpn or comp.lcsc_id or ident
        lib_val = comp.value or ""
        if kind == "passive" and value and values.parse(value) and values.parse(lib_val) and not values.same(value, lib_val):
            refused.append(f"{ref}: {ident} is {mpn}, a {lib_val}; the line says {value}")
            continue
        shown = value or lib_val
        if not value and _label and (have_val == _label or not lib_val):
            shown = _label                              # a connector shows its label (USB-C), not the MPN; a part with no value of its own shows its label (F3's 4A)
        same_ident = ident.upper() in {have_lcsc.upper(), have_mpn.upper()} - {""} or (have_mpn and comp.mpn.upper() == have_mpn.upper())
        if have_lcsc and not comp.lcsc_id and not re.match(r"^C\d+$", have_lcsc):
            props["LCSC"][2] = Str("")                  # a name, not an LCSC number: a BOM would send it to JLC
            changed.append(f"{ref}: LCSC field held {have_lcsc}, which is no LCSC number; cleared")
        name = symbol_name(comp)
        old_id = str(sexpr.get(node, "lib_id")[1])
        # the design's own nickname; a sheet built says PARTS: for
        # the same symbol, and that is the same part, not a swap
        old_nick, _, old_name = old_id.partition(":")
        nk = (old_nick if old_name == name and old_nick in (LIB, own)
              else LIB if f"{LIB}:{name}" in lib_nodes and f"{own}:{name}" not in lib_nodes else own)
        lib_id = f"{nk}:{name}"
        rat = library.ratings(ident)
        moved = keep = carry_from = None
        if reseat and lib_nodes.get(old_id) is not None:
            # a drawn entry with its turn baked in (NAME_r0f, as the writer names them) takes
            # the filed symbol baked the same way, so the part keeps its turn
            from .kicad_pull import _VAR
            from .variants import transform
            import math
            bake = _VAR.search(old_id)
            baked = transform(comp, int(bake.group(1)) * math.pi / 2, bool(bake.group(2))) if bake else comp
            rname = f"{name}{bake.group(0)}" if bake else name
            new_sym = symbol_node(baked, rname, kind, shown or mpn, lib=nk)
            others = [r for r, n in insts.items() if r != ref and str(sexpr.get(n, "lib_id")[1]) == old_id]
            plan = _reseat_plan(top, node, libs, lib_nodes[old_id], new_sym, ref)
            if isinstance(plan, str):
                refused.append(f"{ref}: {plan}"); continue
            if plan and others and lib_nodes[old_id] is not None and old_id == lib_id:
                refused.append(f"{ref}: {', '.join(sorted(others))} draw the same {old_id.split(':', 1)[-1]}; --only {','.join([ref] + sorted(others))} reseats them together")
                continue
            if plan:
                moved = _reseat(top, libs, lib_nodes[old_id], new_sym, plan)
                lib_nodes[f"{nk}:{rname}"] = new_sym
                if bake:
                    keep = f"{nk}:{rname}"
                reseated.append(ref)
                notes.append(f"{ref}: reseated on {name}: {len(plan)} pin(s) moved, {moved[0]} wire end(s) slid, "
                             f"{moved[1]} wire(s) dropped, {moved[2]} mark(s) and rail(s) moved")
        # --swap: a part whose filed footprint changed under the same symbol takes it (the
        # headlight's wire rows lost their relief holes)
        fp_moves = bool(swap and comp.footprint.pads and "Footprint" in props
                        and str(props["Footprint"][2]) != f"{LIB}:{parts_repo.own_footprint(comp)}")
        if moved is None and same_ident and old_id == lib_id and not fp_moves and (not shown or values.same(have_val, shown)):
            got = _set_ratings(node, props, rat, kind)
            if got:
                changed.append(f"{ref}: {', '.join(got)}")
            continue
        new_sym = symbol_node(comp, name, kind, shown or mpn, lib=nk)
        old_lib = lib_nodes.get(old_id)
        if old_lib is not None and old_id != lib_id and moved is None:
            unit_n = sexpr.get(node, "unit")
            unit = int(unit_n[1]) if unit_n else 0
            old_pins = {(p.number, round(p.x, 3), round(p.y, 3)) for p in _symbol(old_lib, unit)[0].pins}
            new_pins = {(p.number, round(p.x, 3), round(p.y, 3)) for p in _symbol(new_sym, unit)[0].pins}
            carry_from = None
            old_names = {p.number: p.name for p in _symbol(old_lib, unit)[0].pins}
            new_names = {p.number: p.name for p in comp.symbol.pins}
            if before_nets is None:
                before_nets = ke._partition(path)
            try:
                filed_old = library.fetch(have_lcsc or have_mpn) if (have_lcsc or have_mpn) and not same_ident else None
            except Exception:
                filed_old = None
            pmap, how, old_names = _swap_map(ref, old_names, new_names, filed_old, before_nets, said.nets)
            if pmap is None:
                refused.append(f"{ref}: {ident}: {how}")
                continue
            circuit_says = how == "by the circuit file's nets"
            renumbered = {k: v for k, v in pmap.items() if k != v}
            if renumbered and not swap:
                refused.append(f"{ref}: {ident} numbers its pins differently ({', '.join(f'{k}={old_names.get(k) or k} is {v} on {mpn}' for k, v in renumbered.items())}); "
                               f"--swap rewires it and renumbers the circuit file")
                continue
            if old_pins != new_pins or renumbered:
                turn = None if renumbered else _turn_onto(node, _symbol(old_lib, unit)[0].pins, _symbol(new_sym, unit)[0].pins)
                old_nums = {n for n, _x, _y in old_pins}; new_nums = {n for n, _x, _y in new_pins}
                if turn is None and swap and set(pmap.values()) <= new_nums:
                    # --swap: the drawn symbol gives way to the filed one and the wires follow its pins
                    # (kicad_edit.carry), turned the quarter that moves them least. The result is judged
                    # by the drawing's own score, not a pin count:
                    # a carry that adds a crossing or a snake is undone, and the part keeps its
                    # drawing when its pins match by number, or is refused when it renumbers them.
                    turn, carry_from = (None, None) if not carry else _carry_plan(node, libs, old_id, lib_id, new_sym, ids, rank, pmap)
                    if carry_from is not None:
                        carry_from["map"] = pmap; carry_from["said"] = circuit_says
                        notes.append(f"{ref}: the drawn {old_id.split(':', 1)[-1]} gives way to {name}; "
                                     f"{carry_from['what']}")
                        if renumbered:
                            notes.append(f"{ref}: pins renumbered {how}, {', '.join(f'{old_names.get(k) or k} {k} -> {v}' for k, v in renumbered.items())}"
                                         f"{'' if circuit_says else '; the circuit file follows'}")
                        if new_nums - set(pmap.values()):
                            notes.append(f"{ref}: pins {', '.join(sorted(new_nums - set(pmap.values()), key=lambda q: (len(q), q)))} were not drawn before; nothing is wired to them")
                if turn is None and carry_from is None and old_nums == new_nums and not renumbered:
                    # the same pin numbers drawn elsewhere: the drawn symbol stays and every wire with it;
                    # only the part behind it changes (J4's side-entry PH-4: a remove and re-add
                    # redrew a clean connector worse)
                    keep = old_id
                    notes.append(f"{ref}: kept the drawn {old_id.split(':', 1)[-1]} symbol; {name} has the same pins 1-{len(new_pins)} (--reseat takes it when they only grew)")
                elif turn is None and carry_from is None:
                    if renumbered:
                        refused.append(f"{ref}: {mpn} numbers its pins differently ({', '.join(f'{old_names.get(k) or k} {k} -> {v}' for k, v in renumbered.items())}) "
                                       f"and the carried drawing came out worse; redraw it (sch remove, sch add)")
                    else:
                        refused.append(f"{ref}: {ident}'s symbol puts its pins elsewhere than {old_id.split(':', 1)[-1]}'s; the wires on {ref} would come off")
                    continue
                if keep is None and turn is not None:
                    at = sexpr.get(node, "at")
                    was = float(at[3]) if len(at) > 3 else 0.0
                    if len(at) > 3:
                        at[3] = turn
                    else:
                        at.append(turn)
                    # KiCad reads a field's angle against the symbol's: turned back so the text reads as before,
                    # and kept to 0 or 90 as KiCad keeps it (180 reads upside down: C6's 100nF)
                    for f in sexpr.find(node, "property"):
                        fa = sexpr.get(f, "at")
                        if fa is not None and len(fa) > 3:
                            a = (float(fa[3]) - (turn - was)) % 360
                            if a >= 180:
                                a -= 180
                                eff = sexpr.get(f, "effects"); j = sexpr.get(eff, "justify") if eff is not None else None
                                if j is not None:
                                    j[1:] = [{"left": "right", "right": "left"}.get(str(w), str(w)) for w in j[1:]]
                            fa[3] = a
                    if carry_from is None:
                        notes.append(f"{ref}: turned {was:g} -> {turn:g} deg, every pin back on its wire")
        old_fp = str(props["Footprint"][2]) if "Footprint" in props else ""
        new_fp = f"{LIB}:{parts_repo.own_footprint(comp)}" if comp.footprint.pads else ""
        if (old_id != lib_id or fp_moves) and old_fp and new_fp and old_fp != new_fp:
            # a new name on the same land is no change to the board: C9's 5.4 mm cap on the
            # 7.7 mm one's pads; pcb update swaps such a footprint in place
            a, b = _pads(path.parent, old_fp), _pads(path.parent, new_fp)
            if a is None or a != b:
                if not swap:
                    refused.append(f"{ref}: {ident} is {new_fp}; the sheet has {old_fp} -- the footprint would change (--swap takes it)")
                    continue
                notes.append(f"{ref}: {old_fp.split(':', 1)[-1]} -> {new_fp.split(':', 1)[-1]}, a new footprint; pcb update --swap puts it on the board")
            else:
                notes.append(f"{ref}: {old_fp.split(':', 1)[-1]} -> {new_fp.split(':', 1)[-1]}, the same pads")
        if keep is None and lib_id not in lib_nodes:
            libs.append(new_sym)
            lib_nodes[lib_id] = new_sym
        notes += [f"{ref}: {n}" for n in library_add(path.parent, LIB, comp, kind, new_sym)]
        sexpr.get(node, "lib_id")[1] = Str(keep or lib_id)
        if keep is None and sexpr.get(node, "lib_name") is not None:
            node.remove(sexpr.get(node, "lib_name"))
        if carry_from is not None:
            sh = ke.Sheet(top)
            outs = dict(zip(ke.pin_numbers(node, libs), ke.outward(node, libs)))
            m = carry_from["map"]
            deltas = [(t, outs[m[n]][0][0] - t[0], outs[m[n]][0][1] - t[1], outs[m[n]][1]) for n, t in carry_from["tips"].items() if m.get(n) in outs]
            if any(k != v for k, v in m.items()):
                renumbers.append((ref, m, carry_from["said"]))
            _names, nrails, nw, ns, nb = ke.carry(top, sh, node, deltas, ids)
            for n, t in carry_from["tips"].items():
                if n not in m:                       # the old NC pin's X would float where the pin was
                    for x in [x for x in top if isinstance(x, list) and x and x[0] == "no_connect"
                              and ke._same(tuple(sexpr.floats(x, "at")[:2]), t)]:
                        top.remove(x); notes.append(f"{ref}: pin {n} is gone, and the no-connect on it")
            notes.append(f"{ref}: {nw} wire(s) along, {ns} stretched, {nb} bend(s){f', {nrails} rail(s) moved' if nrails else ''}")
            carried.append(ref)
            if not carry_from["along"]:
                judged.append(ref)
        x, y = sexpr.floats(node, "at")[:2]

        def setp(key: str, text: str) -> None:
            if key in props:
                props[key][2] = Str(text)
            else:
                last = max(k for k, c in enumerate(node) if isinstance(c, list) and c and c[0] == "property")
                node.insert(last + 1, _property(key, text, x, y, hide=True))

        setp("Value", shown or mpn)                     # a part with no value shows its MPN, not the import's
        if _label and "Label" in props:
            setp("Label", _label)                       # the field the pull reads label= back from
        if new_fp:
            setp("Footprint", new_fp)
        # an adopted part has no LCSC number; its name in the field would go to JLC on a BOM
        setp("LCSC", comp.lcsc_id or (ident if re.match(r"^C\d+$", ident) else ""))
        setp("MPN", mpn)
        if comp.datasheet_url:
            setp("Datasheet", comp.datasheet_url)
        if comp.description:
            setp("Description", comp.description)
        props = {str(p[1]): p for p in sexpr.find(node, "property") if len(p) > 2}
        _set_ratings(node, props, rat, kind)
        changed.append(f"{ref}: {old_id.split(':', 1)[-1]} {have_val} -> {name} {shown or mpn}")
    if changed:
        path.write_text(dump(doc[0]) + "\n", encoding="utf-8")
        if reseated and not swap and ke._partition(path) != before_nets:
            shutil.copy(kept, path)
            print(f"refused: the reseat of {', '.join(reseated)} changes a net; nothing was written", file=sys.stderr)
            return 3
        if swap:
            ke.rails(path, quiet=True)
            after = ke._partition(path)
            for r, m, _said in renumbers:                # the old numbering, read as the new part numbers it
                before_nets = {frozenset((q, m.get(n, n) if q == r else n) for q, n in k): v for k, v in before_nets.items()}
            # a short (two nets now one) or a loss (a net split, a pin off it) is refused; a pin that
            # was on nothing joining a net is a repair, reported (the import's lib_name variants)
            home = {}
            for k in before_nets:
                a = next((q for q in after if k <= q), None)
                if a is None:
                    lost = k
                    shutil.copy(kept, path)
                    print(f"refused: the swap takes a pin off its net ({', '.join(sorted(f'{r}.{p}' for r, p in lost)[:4])}); "
                          f"nothing was written", file=sys.stderr)
                    return 3
                if a in home:
                    shutil.copy(kept, path)
                    j = sorted(f"{r}.{p}" for r, p in a)
                    print(f"refused: the swap joins nets ({', '.join(j[:4])}{' ...' if len(j) > 4 else ''}); nothing was written", file=sys.stderr)
                    return 3
                home[a] = k
            for a, k in home.items():
                if a != k:
                    notes.append(f"{', '.join(sorted(f'{r}.{p}' for r, p in a - k))}: on {before_nets[k]} now, was on nothing")
            if judged:
                worse = _worse(kept, path)
                if worse:
                    shutil.copy(kept, path)
                    print(f"refused: the carried drawing is worse than before ({worse}); nothing was written", file=sys.stderr)
                    return 4
            for r, m, said_already in renumbers:
                if not said_already:
                    _renumber_circuit(circuit_path, r, m)
            if carried:
                ke.texts(path, carried)                     # reference and value beside the new body, level
    for c in changed:
        print(f"fixed: {c}")
    for n in notes:
        print(f"  {n}")
    for r in refused:
        print(f"refused: {r}", file=sys.stderr)
    swapped = [r.split(":")[0] for r in refused if any(w in r for w in ("pins elsewhere", "by name", "yours to say", "came out worse"))]
    if swapped:
        # out and back in, on the sheet itself: a page of a design has no layout for `sch add CIRCUIT` to
        # draw into (a client board's zeners), and a lone sheet is wired the same way
        for r in swapped:
            x, y = sexpr.floats(insts[r], "at")[:2]
            line = next((l for l in part_lines if l[0] == r), None)
            print(f"next: sch remove {path.name} {r}; sch add {path.name} {line[1] if line else 'PART'} --ref {r} --at {x:g} {y:g}; "
                  f"sch edit {path.name} \"tag {r} PIN NET; rail {r} PIN GND\" for each pin, by the new part's numbers; "
                  f"then the circuit file's net lines name {r} by those numbers", file=sys.stderr)
    if reseated and changed:
        print(f"next: sch build the design; its tiles show the new pins")
        print(f"undo: cp {kept} {path}")
    if summary:
        print(f"{len(changed)} part(s) rewritten, {len(refused)} refused, {len(part_lines) - len(changed) - len(refused)} already as the circuit file says")
    return 1 if refused else 0
