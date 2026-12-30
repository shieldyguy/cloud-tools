# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Give a design folder its shape: a folder per target, the writing in
docs/, the tool's leavings in build/, the root left with what a person
recognises (philosophy.md).

    sch tidy DESIGN [--dry]     move what sits at the root into its folder; each move printed
    sch tidy --all [--dry]      every design in ~/tools/designs

Not optional: every sch verb that writes ends with `tidy: REQUIRED` while
the folder is out of shape. That is a target file at the root, or a sheet
that never passed the gate and so lives only in build/sch. tidy hands such
a sheet over into its target folder so it can be fixed by hand, writes
build/sch/handed-over.txt with the date and what failed, and sch status
lists it as open until a build passes the gate and removes the file.
A sheet whose checks pass and that waits only for the look is not
tidy's: tidy leaves it in build/sch and says so; a filed look signs it
first, and the build after the sign promotes it (process order: review,
then tidy). `sch tidy --hand-over` hands it over unsigned anyway, for hand
edits in the EDA; it is then not a deliverable: status keeps it open and
pcb seed refuses it without --open.

The rule is a table of names and suffixes, applied to the root's own
entries only, the same for every design:

    NAME.pdf, NAME-bom.xlsx, docs/, build/, kicad/, dotfiles                       stay
    design/ (the brief, process.md stage 0)                                       stay
    sim/ (ngspice decks and their scripts are source, not leavings)               stay
    any other folder: a design's own, not a leaving                               stay
    BRIEF.md: up into design/ when the folder is a dated one inside it and
       design/ has no brief yet (process.md, stage 0); else it stays             ../ or stay
    fab/ (pcb fab's order set: gerbers, BOM, placement)                         stay
    .kicad_* , fp-lib-table, sym-lib-table, *.pretty/, *.3dshapes/                  kicad/
       a library no lib table names (a per-design one PARTS replaced)                  build/stale/
    .txt .md .docx .xlsx .csv .step .stp .pdf, board-review/, ref/                  docs/
    *.tiles/, __pycache__/ (old tiles, bytecode)                                    build/stale/
    any other file (scripts, test boards)                                           build/stale/

A destination that already holds a different file of that name: the
root copy goes to build/stale/ instead, and the line says so. Nothing
is deleted, nothing is renamed, and a second run moves nothing.
"""
from __future__ import annotations

import filecmp
import os
import re
import shutil
from pathlib import Path

from .project import Project, TARGETS

STAY = {"docs", "build", "stale", "sim", "fab", "design"} | set(TARGETS)          # fab/: pcb fab's order set, uploaded from there
# the folders tidy knows as leavings; any other folder is the design's own.
# Every unknown folder went to build/stale: sim/ (211 decks), and
# design/ with the brief (night run, sensor-mcu)
PRODUCT_DIRS = {"__pycache__"}
PRODUCT_DIR_SUFFIXES = (".tiles",)
KICAD_NAMES = {"fp-lib-table", "sym-lib-table"}
DOCS = (".txt", ".md", ".docx", ".xlsx", ".csv", ".step", ".stp", ".pdf")
DOCS_DIRS = {"board-review", "ref"}


def _strip_backup(name: str) -> str:
    """`~x.kicad_sch~` sorts by its real suffix."""
    return name.strip("~")


def destination(pj: Project, entry: Path, lib_named: set[str]) -> str | None:
    """Where one root entry belongs, as a folder name relative to the
    root; None when it stays. `lib_named` holds the library nicknames the
    lib tables reference (PARTS), so a per-design library nobody names goes
    to build/stale."""
    n = entry.name
    if n.startswith(".") or n in STAY:
        return None
    if n == "BRIEF.md":
        # the brief lives in design/ beside the dated folder; tidy sent one
        # placed inside the folder to docs/ (svf)
        up = pj.root.parent
        return ".." if up.name == "design" and not (up / n).exists() else None
    if n in (pj.pdf.name, pj.bom.name):
        return None
    low = _strip_backup(n).lower()
    suf = Path(low).suffix
    if n in KICAD_NAMES or suf.startswith(".kicad_"):
        if suf == ".kicad_sym" and Path(n).stem not in lib_named:
            return "build/stale"
        return "kicad"
    if entry.is_dir() and suf in (".pretty", ".3dshapes"):
        return "kicad" if Path(n).stem in lib_named else "build/stale"
    if entry.is_dir():
        if n in DOCS_DIRS:
            return "docs"
        return "build/stale" if n in PRODUCT_DIRS or suf in PRODUCT_DIR_SUFFIXES else None
    if suf in DOCS:
        return "docs"
    return "build/stale"


def _lib_named(root: Path) -> set[str]:
    names = set()
    for t in ("sym-lib-table", "fp-lib-table"):
        for f in (root / t, root / "kicad" / t):
            if f.exists():
                names |= set(re.findall(r'\(name "([^"]+)"\)', f.read_text(errors="replace")))
    return names


def plan(pj: Project) -> list[tuple[Path, Path, str]]:
    """[(source, destination, note)] for everything at the root that moves."""
    lib_named = _lib_named(pj.root)
    moves = []
    for entry in sorted(pj.root.iterdir(), key=lambda e: e.name.lower()):
        where = destination(pj, entry, lib_named)
        if where is None:
            continue
        dst = pj.root.parent / entry.name if where == ".." else pj.root / where / entry.name
        note = ""
        if dst.exists():
            same = (filecmp.cmp(entry, dst, shallow=False) if entry.is_file() and dst.is_file()
                    else entry.is_dir() and dst.is_dir() and not filecmp.dircmp(entry, dst).diff_files and not filecmp.dircmp(entry, dst).left_only)
            if same:
                note = f"already in {where}/, identical; the root copy goes to build/stale/"
            else:
                note = f"{where}/{entry.name} exists and differs; the root copy goes to build/stale/"
            dst = pj.root / "build" / "stale" / entry.name
            if dst.exists():
                k = 1
                while (dst.parent / f"{dst.stem}.{k}{dst.suffix}").exists():
                    k += 1
                dst = dst.parent / f"{dst.stem}.{k}{dst.suffix}"
        moves.append((entry, dst, note))
    return moves


def apply(pj: Project, moves: list[tuple[Path, Path, str]]) -> None:
    for src, dst, _ in moves:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))


def lines(pj: Project, moves: list[tuple[Path, Path, str]]) -> list[str]:
    out = []
    for src, dst, note in moves:
        out.append(f"{src.name:40} -> {os.path.relpath(dst, pj.root)}" + (f"   ({note})" if note else ""))
    return out


# A design whose sheet never passed the gate has it only in build/sch: the
# folder a person opens is empty, and nobody can fix what the placer could not
# (ch32x035g8u6-usb-3v3). tidy hands that sheet over, marked, and
# status keeps it open until a build promotes a sheet that passes.
MARK = "handed-over.txt"


def unpromoted(pj: Project) -> list[tuple[str, Path]]:
    """(target, staged sheet) for each target whose sheet is only in build/sch."""
    from .project import SHEET_SUFFIX
    out = []
    for t, suf in SHEET_SUFFIX.items():
        st = pj.work / f"{pj.name}{suf}"
        if st.exists() and not (pj.target_dir(t) / st.name).exists() and not (pj.root / st.name).exists():
            out.append((t, st))
    return out


def waits_for_look(pj: Project) -> bool:
    """A staged-only sheet whose checks pass and that waits only for the
    drafter's look, not tidy's (process order: review, then
    tidy). Status, the writing verbs' tidy line and tidy itself read this."""
    from . import review
    fails = pj.report.exists() and any(l.startswith("FAIL") for l in pj.report.read_text(errors="replace").splitlines())
    return bool(unpromoted(pj)) and not fails and bool(review.gate(pj))


def shape(pj: Project) -> list[str]:
    """What is out of shape; empty when the folder is tidy. A sheet waiting
    for the look is not out of shape: it waits for the look (block2#14)."""
    staged = [] if waits_for_look(pj) else unpromoted(pj)
    return ([f"{p.name} at the root" for p in pj.untidy()]
            + [f"{t}/ has no {st.name}; it waits in build/sch" for t, st in staged])


def hand_over(pj: Project, dry: bool, force: bool = False) -> list[str]:
    """Each staged-only sheet into its target's folder with its library and
    project, as the gate would copy it, and the marker saying why it is there.
    A sheet whose checks pass and that waits only for the look stays, unless
    `force` (sch tidy --hand-over): tidy handed such sheets over and got round
    the drafter's gate (block2#14, board2#10). The hand-over itself is
    kept for a sheet a person must fix by hand."""
    import datetime
    from .cli import _promote
    from . import review
    out = []
    fails = [ln.strip() for ln in pj.report.read_text(errors="replace").splitlines() if ln.startswith("FAIL")] if pj.report.exists() else []
    # the gate sch status reads: the build's checks and the drafter's look.
    # Signed tiles with no build since are promoted, not handed over (svf run 4)
    passed = not fails and review.drawn_by_sch(pj) and not review.gate(pj)
    looking = not fails and bool(review.gate(pj))
    for t, st in unpromoted(pj):
        if passed:
            out.append(f"build/sch/{st.name:29} -> {t}/{st.name}   (passed the gate: every tile signed and the checks clean)")
            if not dry:
                _promote(pj, st)
            continue
        if looking and not force:
            out.append(f"build/sch/{st.name} stays: its checks pass and only the look is owed. "
                       f"{review.call(pj.root)} signs it, and the build after the sign promotes it into {t}/. "
                       f"(sch tidy --hand-over puts it in {t}/ unsigned anyway, for hand edits in the EDA)")
            continue
        out.append(f"build/sch/{st.name:29} -> {t}/{st.name}   (has not passed the gate: handed over UNSIGNED for hand edits, "
                   f"marked in build/sch/{MARK}. It is not a deliverable: status keeps it open, pcb seed refuses it "
                   f"without --open, and only a build that passes the gate promotes it)")
        if dry:
            continue
        _promote(pj, st, by="tidy")
        (pj.work / MARK).write_text(
            f"{t}/{st.name} was handed over by sch tidy on {datetime.date.today():%Y-%m-%d} before it passed the gate.\n"
            f"Fix it in the EDA, then sch pull {t}/{st.name} and sch build; a build that passes removes this file.\n"
            + ("At hand-over the checks said:\n" + "\n".join(f"  {f}" for f in fails[:20]) + "\n" if fails
               else "At hand-over the checks passed; the look (sch review) was still owed.\n"))
    return out
