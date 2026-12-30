# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The parts library (a cloud-parts view, `parts library import`), as sch reaches it: the
shared KiCad library is its kicad/ folder (PARTS.kicad_sym, PARTS.pretty,
PARTS.3dshapes), which KiCad's ${PARTS_LIB} names. Since a design carries
no copy of PARTS.pretty or PARTS.3dshapes: its footprints and models come from
here, and kicad/parts.lock beside its sheet records which commit it was
built against (a record, never a gate).

Everything here is lib/parts_cache.py, loaded by file path the way pcb
loads it (pcb/pcb/kicad.py), so sch, parts and pcb agree on one answer.
Blocks, pin sheets and PARTS.kicad_blocks stay in tools' library/
(card.main_library()); nothing here names them.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

_PC = None


def cache():
    """lib/parts_cache.py of the tools checkout this package sits in, else ~/tools/lib."""
    global _PC
    if _PC is None:
        here = Path(__file__).resolve().parents[2] / "lib" / "parts_cache.py"
        cand = here if here.is_file() else Path(os.path.expanduser("~/tools/lib/parts_cache.py"))
        if not cand.is_file():
            raise RuntimeError("lib/parts_cache.py not found beside the sch package or under ~/tools")
        spec = importlib.util.spec_from_file_location("sch_parts_cache", cand)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PC = mod
    return _PC


def kicad_dir() -> Path:
    """The shared KiCad library: <parts repo>/kicad ($PARTS_REPO, else ~/parts)."""
    return Path(cache().kicad_dir())


def require() -> Path:
    """kicad_dir(), or SystemExit naming the clone command when the parts
    repo is not checked out here. A missing library is said, never worked around."""
    cache().require_parts_repo()
    return kicad_dir()


def footprint_name(part: str) -> str:
    """A part's own footprint in the shared PARTS.pretty (one per part)."""
    return cache().footprint_name(part)


def own_footprint(comp) -> str:
    """The footprint a placed part names, without the PARTS: prefix: the
    part's own, by its part number (the folder it is filed under), never
    a package footprint shared with other parts (PARTS:R0603 gave every 0603
    resistor its first filer's Value and STEP). A part with no MPN takes
    the name of the folder its LCSC number is filed in."""
    mpn = (getattr(comp, "mpn", "") or "").strip()
    if not mpn:
        from .library import _index
        pj = _index().get((getattr(comp, "lcsc_id", "") or "").upper())
        mpn = pj.parent.name if pj is not None else (getattr(comp, "lcsc_id", "") or "")
    return footprint_name(mpn)


def write_lock(design_kicad_dir: Path, packaged: bool = False) -> Path | None:
    """kicad/parts.lock in a design's kicad/ folder: the parts repo commit
    it was written against. A record, never a gate: a folder that is not a
    design's kicad/ (build/sch staging, a test's scratch) gets none, and a
    failure to write it never fails the verb that wrote the sheet."""
    folder = Path(design_kicad_dir)
    if folder.name != "kicad" or not folder.is_dir():
        return None
    try:
        return Path(cache().write_parts_lock(str(folder), packaged=packaged))
    except Exception:                              # a record: never the reason a write failed
        return None


def packaged(design_kicad_dir: Path) -> bool:
    """The design carries its own PARTS.pretty and PARTS.3dshapes on purpose
    (`pcb package` wrote it so, and its parts.lock says packaged): its
    fp-lib-table and copies are its own and sch leaves them be."""
    import json
    lock = Path(design_kicad_dir) / "parts.lock"
    try:
        return bool(json.loads(lock.read_text(encoding="utf-8")).get("packaged"))
    except (OSError, ValueError, AttributeError):
        return False


def stamp(design_kicad_dir: Path) -> Path | None:
    """write_lock with the design's packaged flag kept as it was."""
    return write_lock(design_kicad_dir, packaged=packaged(design_kicad_dir))
