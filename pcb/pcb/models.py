# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""`pcb models BOARD MAP [--write]`: every footprint its 3D model, from a map.

The map is a text file, one line per footprint name (the part after the
library nickname) or per reference set, the model and its seat as KiCad's
model line states them:

    # FOOTPRINT       MODEL                                   [offset X,Y,Z] [rotate X,Y,Z]  # why
    0805R-Altek       ${KICAD10_3DMODEL_DIR}/Resistor_SMD.3dshapes/R_0805_2012Metric.step
    SOIC_8            ${KICAD10_3DMODEL_DIR}/Package_SO.3dshapes/SOIC-8_3.9x4.9mm_P1.27mm.step  rotate 0,0,90
    ref=FB5,FB14      ${KICAD10_3DMODEL_DIR}/Inductor_SMD.3dshapes/L_0805_2012Metric.step
    Header1Wall4Pin   640456-4.step  offset 0,-3.81,0 rotate 0,0,-90
    ArduinoDueTopDown -   # no model: why

offset is mm and rotate degrees, both in the model's frame (Y up, Z CCW
seen from the top), exactly what KiCad writes. A ref= line wins over its
footprint's line. `-` is no model, on purpose; the text after # says why
and is printed.

A model that is a ${VAR} path stays one; ${KICAD10_3DMODEL_DIR} is checked
against the stock library here. Any other path is a STEP file (relative to
the map): it is copied into the project's 3d/ and written as
${KIPRJMOD}/3d/NAME, so the project carries it to another machine.

Only (model ...) lines change: on the board, and in the project's own
footprint library when the footprint's nickname points into the project,
so an update from the library keeps them. The open KiCad 11 window is the
other writer: refused while it has unsaved changes; with it open and
saved, the file is written and the window reverted to it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

STOCK = Path(os.environ.get("KICAD10_3DMODEL_DIR", "/usr/share/kicad/3dmodels"))


@dataclass
class Entry:
    key: str                         # footprint name, or ref=A,B
    model: str | None                # None: no model, on purpose
    offset: tuple = (0.0, 0.0, 0.0)
    rotate: tuple = (0.0, 0.0, 0.0)
    why: str = ""
    refs: set = field(default_factory=set)
    line: int = 0


def _triple(s: str, what: str, n: int) -> tuple:
    v = [float(x) for x in s.split(",")]
    if len(v) != 3:
        raise SystemExit(f"pcb models: map line {n}: {what} wants X,Y,Z, got {s}")
    return tuple(v)


def read_map(path: Path) -> list[Entry]:
    out = []
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        body, _, why = raw.partition("#")
        w = body.split()
        if not w:
            continue
        if len(w) < 2:
            raise SystemExit(f"pcb models: map line {n}: FOOTPRINT MODEL [offset X,Y,Z] [rotate X,Y,Z], got: {raw.strip()}")
        e = Entry(w[0], None if w[1] == "-" else w[1], why=why.strip(), line=n)
        if e.key.startswith("ref="):
            e.refs = {r for r in e.key[4:].split(",") if r}
        rest = w[2:]
        while rest:
            k = rest.pop(0)
            if k not in ("offset", "rotate") or not rest:
                raise SystemExit(f"pcb models: map line {n}: '{k}' is not offset X,Y,Z or rotate X,Y,Z")
            setattr(e, k, _triple(rest.pop(0), k, n))
        out.append(e)
    return out


def _resolve(e: Entry, mapfile: Path, project: Path, copies: dict) -> str:
    """The path written into the model line; a local STEP copied into 3d/."""
    m = e.model
    if m.startswith("${"):
        if m.startswith("${KICAD10_3DMODEL_DIR}/"):
            p = STOCK / m.split("/", 1)[1]
            if not p.is_file():
                raise SystemExit(f"pcb models: map line {e.line}: {m} is not in the stock library ({STOCK})")
        return m
    src = Path(m) if Path(m).is_absolute() else (mapfile.parent / m)
    if not src.is_file():
        raise SystemExit(f"pcb models: map line {e.line}: no file {src}")
    dest = project / "3d" / src.name
    copies[src.resolve()] = dest
    return "${KIPRJMOD}/3d/" + src.name


def _fmt(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def model_text(path: str, off: tuple, rot: tuple, tabs: int) -> str:
    t = "\t" * tabs
    x = lambda v: " ".join(_fmt(a) for a in v)
    return (f'{t}(model "{path}"\n{t}\t(offset\n{t}\t\t(xyz {x(off)})\n{t}\t)\n'
            f'{t}\t(scale\n{t}\t\t(xyz 1 1 1)\n{t}\t)\n{t}\t(rotate\n{t}\t\t(xyz {x(rot)})\n{t}\t)\n{t})\n')


def _close(s: str, i: int) -> int:
    """Index just past the paren closing the one that opens at s[i]."""
    depth, q, j = 0, False, i
    while j < len(s):
        c = s[j]
        if q:
            if c == "\\":
                j += 1
            elif c == '"':
                q = False
        elif c == '"':
            q = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    raise ValueError("unbalanced")


def _set_models(block: str, models: str, tabs: int) -> str:
    """A footprint's text with its (model ...) children replaced by `models`."""
    t = "\t" * tabs
    pat = re.compile(r"\n" + t + r"\(model ")
    while True:
        m = pat.search(block)
        if not m:
            break
        end = _close(block, m.start() + 1 + tabs)
        block = block[:m.start()] + block[end:]
    # before (embedded_fonts ...) when the footprint has one, else before its closing paren
    k = block.rfind("\n" + t + "(embedded_fonts")
    if k < 0:
        k = block.rstrip().rfind("\n")          # the line holding the footprint's own ")"
    return block[:k + 1] + models + block[k + 1:]


FP = re.compile(r'\n\t\(footprint "([^"]*)"')


def footprints(text: str):
    """(start, end, lib_id, ref, dnp) for each board footprint."""
    for m in FP.finditer(text):
        a = m.start() + 1
        b = _close(text, a + 1)
        blk = text[a:b]
        r = re.search(r'\(property "Reference" "([^"]*)"', blk)
        at = re.search(r"\n\t\t\(attr ([^)]*)\)", blk)
        yield a, b, m.group(1), r.group(1) if r else "", bool(at and "dnp" in at.group(1).split())


def plan(board: Path, mapfile: Path):
    text = board.read_text(encoding="utf-8")
    project = board.parent
    entries = read_map(mapfile)
    by_fp = {e.key: e for e in entries if not e.refs}
    by_ref = {r: e for e in entries for r in e.refs}
    copies: dict = {}
    paths = {id(e): _resolve(e, mapfile, project, copies) for e in entries if e.model}
    rows = []          # (ref, lib_id, dnp, entry or None)
    for a, b, lib, ref, dnp in footprints(text):
        name = lib.split(":", 1)[-1]
        rows.append((ref, lib, dnp, by_ref.get(ref) or by_fp.get(name), (a, b)))
    return text, entries, paths, copies, rows


def apply(text: str, rows, paths) -> tuple[str, int]:
    out, last, n = [], 0, 0
    for ref, lib, dnp, e, (a, b) in rows:
        if e is None:
            continue
        models = model_text(paths[id(e)], e.offset, e.rotate, 2) if e.model else ""
        blk = _set_models(text[a:b], models, 2)
        if blk != text[a:b]:
            n += 1
        out.append(text[last:a])
        out.append(blk)
        last = b
    out.append(text[last:])
    return "".join(out), n


def library_files(board: Path, rows, entries, paths) -> list[tuple[Path, str]]:
    """The project's own footprint files given the same model lines: (path, new text) for each that changes."""
    table = board.parent / "fp-lib-table"
    libs = {}
    if table.is_file():
        for m in re.finditer(r'\(lib \(name "([^"]+)"\)\(type "KiCad"\)\(uri "\$\{KIPRJMOD\}/([^"]+)"\)', table.read_text()):
            libs[m.group(1)] = board.parent / m.group(2)
    out = []
    for e in entries:
        if e.refs:
            continue
        for nick, d in libs.items():
            f = d / f"{e.key}.kicad_mod"
            if not f.is_file():
                continue
            s = f.read_text(encoding="utf-8")
            if not s.startswith("(footprint"):
                continue
            models = model_text(paths[id(e)], e.offset, e.rotate, 1) if e.model else ""
            new = _set_models(s, models, 1)
            if new != s:
                out.append((f, new))
    return out


def _window(board: Path, socket: str, say):
    """The KiCad 11 window holding this board, or None. Refuses one with unsaved changes."""
    from . import live
    try:
        door = live.Door(socket, board, verb="pcb models")
    except SystemExit as e:                     # another board is open there
        say(f"window:  {e}; this board is not open there")
        return None
    except Exception:
        return None
    if door.b.is_document_modified():
        raise SystemExit(f"pcb models refused: the KiCad window has {board.name} open with unsaved changes; "
                         f"save or revert it there (or `pcb pull --live {board} --write`), then run this again")
    return door


def run(board: Path, mapfile: Path, write: bool, socket: str, work: Path, say=print) -> int:
    text, entries, paths, copies, rows = plan(board, mapfile)
    from collections import Counter, defaultdict
    groups = defaultdict(list)
    for ref, lib, dnp, e, _ in rows:
        groups[e.key if e else "(not in the map) " + lib.split(":", 1)[-1]].append((ref, dnp))
    say(f"board:   {board.name}: {len(rows)} footprints, {sum(not r[2] for r in rows)} fitted, {sum(r[2] for r in rows)} dnp")
    for e in entries:
        g = groups.get(e.key, [])
        fit = sum(not d for _, d in g)
        what = paths.get(id(e), "-") if e.model else "no model"
        seat = []
        if any(e.offset):
            seat.append("offset " + ",".join(_fmt(v) for v in e.offset))
        if any(e.rotate):
            seat.append("rotate " + ",".join(_fmt(v) for v in e.rotate))
        say(f"  {e.key:34s} {len(g):3d} ({fit} fitted)  {what.replace('${KICAD10_3DMODEL_DIR}/', 'stock:')}"
            + (f"  {' '.join(seat)}" if seat else "") + (f"  # {e.why}" if e.why else ""))
    unmapped = {k: v for k, v in groups.items() if k.startswith("(not")}
    for k, v in sorted(unmapped.items()):
        say(f"  {k:34s} {len(v):3d} ({sum(not d for _, d in v)} fitted)  untouched")
    bare_fit = sorted(r for r, lib, dnp, e, _ in rows if not dnp and (e is None or not e.model))
    bare_dnp = Counter(lib.split(":", 1)[-1] for r, lib, dnp, e, _ in rows if dnp and (e is None or not e.model))
    say(f"no model, fitted: {len(bare_fit)}: {' '.join(bare_fit) or 'none'}")
    say(f"no model, dnp:    {sum(bare_dnp.values())}" + (": " + ", ".join(f"{k} {n}" for k, n in sorted(bare_dnp.items())) if bare_dnp else ""))
    new, n = apply(text, rows, paths)
    libs = library_files(board, rows, entries, paths)
    rep = {"board": str(board), "map": str(mapfile), "footprints": len(rows), "changed": n,
           "library_files": [str(f) for f, _ in libs], "copied": [str(d) for d in copies.values()],
           "no_model_fitted": bare_fit, "no_model_dnp": dict(bare_dnp), "written": False}
    if not write:
        say(f"plan:    {n} footprints' model lines would change, {len(libs)} library footprint(s), {len(copies)} STEP(s) into 3d/; nothing written")
        say(f"next:    pcb models {board} {mapfile} --write")
        return 0
    door = _window(board, socket, say)
    keep = work / f"{board.stem}.before-models{board.suffix}"
    keep.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(board, keep)
    for src, dest in copies.items():
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src != dest.resolve():
            shutil.copy2(src, dest)
    board.write_text(new, encoding="utf-8")
    for f, s in libs:
        f.write_text(s, encoding="utf-8")
    rep["written"] = True
    say(f"wrote:   {n} footprints' model lines in {board.name}; {len(libs)} in the project library; {len(copies)} STEP(s) in {board.parent / '3d'}")
    if door is not None:
        # a big board takes longer to reload than kipy's default 2 s reply window (9000UB2, 7 MB: timed out, reloaded fine)
        from kipy import KiCad
        KiCad(socket_path=socket, timeout_ms=180000).get_board().revert()
        say(f"window:  reverted to the file (it was open and saved)")
    js = work / "models.json"
    js.write_text(json.dumps(rep, indent=1) + "\n")
    say(f"json:    {js}")
    say(f"next:    pcb render {board} --side top / --side bottom, and look: every model on its pads")
    say(f"undo:    cp {keep} {board}")
    return 0
