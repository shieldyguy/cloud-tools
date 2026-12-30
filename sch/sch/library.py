# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Symbols come from the parts library ($PARTS_REPO/parts, a view of cloud-parts
written by `parts library import`, or $TOOLS_PARTS), never from the network. A circuit names a part by
its MPN; the library maps it to a part.json; a part the library does not have is said, never fetched. sch never talks to JLC.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from lcsc2kicad.part import ComponentData

def _tools(*parts: str) -> Path:
    """A path in the tools checkout this package sits in, else under
    ~/tools. CI checks the repo out elsewhere, and the MCP server's stdio
    child does not inherit TOOLS_PARTS (the client starts it with a bare
    environment), so a home-relative default found nothing there."""
    here = Path(__file__).resolve().parents[2]
    cand = here.joinpath(*parts)
    return cand if cand.exists() else Path(os.path.expanduser("~/tools")).joinpath(*parts)


PARTS = str(_tools("bin", "parts"))


def root() -> Path:
    """The part folders: $TOOLS_PARTS, else the parts repo's parts/
    (lib/parts_cache.root(), the one answer parts and pcb read too)."""
    env = os.environ.get("TOOLS_PARTS")
    if env:
        return Path(os.path.expanduser(env))
    from .parts_repo import cache
    return Path(cache().root())


def _is_lcsc(ident: str) -> bool:
    return ident.upper().startswith("C") and ident[1:].isdigit()


_INDEX: tuple = ()      # (library folder, its stamp, the index)


def _index(fresh: bool = False) -> dict[str, Path]:
    """lcsc id or MPN -> part.json, over the whole library. An id wins a
    collision; `parts` takes either the same way. Built once per process
    and again when the library folder's mtime or link count moves (a part
    filed or removed): read on every call, one build of the keys fixture
    parsed all 226 part.json files 35 times. The index is shared;
    callers read it, never change it."""
    global _INDEX
    base = root()
    if not base.is_dir():
        return {}
    st = base.stat()
    stamp = (st.st_mtime_ns, st.st_nlink)
    if not fresh and _INDEX and _INDEX[:2] == (base, stamp):
        return _INDEX[2]
    out = {}
    mpns = {}
    for d in sorted(base.iterdir()):
        pj = d / "part.json"
        if pj.is_file():
            try:
                j = json.loads(pj.read_text())
            except json.JSONDecodeError:
                continue
            lcsc = j.get("lcsc_id") or ""
            mpn = j.get("mpn") or ""
            if lcsc:
                out[lcsc.upper()] = pj
            if mpn:
                mpns.setdefault(mpn.upper(), pj)
    for k, v in mpns.items():
        out.setdefault(k, v)
    # the folder name last, so a part whose MPN a part line cannot hold (a
    # space: "B5819W SL", filed as B5819W_SL) is named by its folder; an id
    # or an MPN that happens to read the same always wins
    for pj in list(out.values()):
        out.setdefault(pj.parent.name.upper(), pj)
    _INDEX = (base, stamp, out)
    return out


def same_part(a: str, b: str) -> bool:
    """Two names for one filed part. An LCSC id and an MPN are different
    strings for the same thing, so a sheet that carries only the MPN and a
    circuit file that carries only the id are not disagreeing."""
    if not a or not b:
        return False
    idx = _index()
    pa, pb = idx.get(a.upper()), idx.get(b.upper())
    return pa is not None and pa == pb


def one_word(ident: str) -> str:
    """The ident as a part line can hold it. A part line splits on
    whitespace, so an MPN with a space in it cannot be read back
    ("TYPE-C 16PIN 2MD(073)" loads as "TYPE-C"); the filed part's LCSC id
    says the same thing in one word, and with no id its folder name does
    (B5819W_SL for "B5819W SL"). Unfiled and spaced, it is returned as it
    is and the caller's own report is what says so."""
    if " " not in ident:
        return ident
    pj = _index().get(ident.upper())
    if pj is None:
        return ident
    return json.loads(pj.read_text()).get("lcsc_id") or pj.parent.name


def folders() -> dict[str, Path]:
    """lcsc id or MPN (upper case) -> the filed part's folder, for what
    sits beside part.json (pins.md, spice/)."""
    return {k: v.parent for k, v in _index().items()}


def units():
    """~/tools/lib/units.py, the one copy of the unit split, shared with
    the `parts` tool. Found beside this repo, not by installed name."""
    import importlib.util
    here = Path(__file__).resolve()
    for cand in (_tools("lib", "units.py"),):
        if cand.is_file():
            spec = importlib.util.spec_from_file_location("sch_units", cand)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise RuntimeError("lib/units.py not found beside the sch package or under ~/tools")


def datasheet(folder: Path, url: str) -> str:
    """What the sheet's Datasheet field carries: the filed URL, else the
    datasheet.pdf the library links beside part.json. A cloud-parts view
    files no URL and links every PDF, so the field was coming out
    empty on a library whose datasheets are all right there."""
    if url.strip():
        return url
    pdf = folder / "datasheet.pdf"
    return str(pdf) if pdf.exists() else ""


def load(path: Path, unit: str = "") -> ComponentData:
    d = json.loads(path.read_text())
    d.pop("_filed", None)
    U = units()
    have = U.unit_map(d)
    # No unit asked for means the whole part, split map or not: filing a
    # map never changes a sheet already drawn. U1A is how you opt in.
    if unit:
        if not have:
            raise RuntimeError(f"{d.get('mpn')} is one symbol, so there is no unit {unit}"
                               f" -- `parts split {d.get('mpn')}` to see whether it can be split")
        d = U.derive(d, unit)
    comp = ComponentData.model_validate(d)
    comp.datasheet_url = datasheet(path.parent, comp.datasheet_url)
    step = path.parent / "model"
    if comp.model_3d is not None:
        steps = sorted(step.glob("*.step")) if step.is_dir() else []
        comp.model_3d.step_file_path = str(steps[0]) if steps else None
    return comp


def ratings(part: str) -> dict:
    """The filed part's `ratings` (`parts ratings`): voltage, tolerance,
    tempco, power, current, whichever JLC lists. {} when none are filed."""
    path = _index().get(part.upper())
    if path is None:
        return {}
    return dict(json.loads(path.read_text()).get("ratings") or {})


def unit_order(part: str) -> list[str]:
    """The unit letters of a split part, in the order its map lists them:
    the position is the KiCad unit number."""
    idx = _index()
    path = idx.get(part.upper())
    if path is None:
        return []
    return units().suffixes(json.loads(path.read_text()))


def fetch(part: str, unit: str = "") -> ComponentData:
    """The part for this LCSC id or MPN, from the library. An id that is not
    filed is not filed here: a part is filed with its params, which take a
    filer reading the specs and datasheet (`parts get ID --params`),
    so this says what to run and stops.
    An MPN is a library lookup only — nothing to fetch it from. `unit`
    names one unit of a split part (`parts split`): the ref U1A asks for
    unit A, and what comes back is a symbol of one device."""
    idx = _index()
    if part.upper() in idx:
        return load(idx[part.upper()], unit)
    if not _is_lcsc(part):
        # the whole MPN was on the line and the line split at its space:
        # name the part by its folder, which writes the space as _
        spaced = sorted(k for k in idx if k.startswith(part.upper() + " "))
        if spaced:
            pj = idx[spaced[0]]
            raise RuntimeError(f"{part} is not filed; the library has \"{json.loads(pj.read_text()).get('mpn')}\""
                               f" -- a part line splits on spaces, so write {pj.parent.name}")
        raise RuntimeError(f"{part} is not filed under {root()} "
                           f"-- `parts find` or `cloud-parts find` for one the library has")
    raise RuntimeError(f"{part} is not filed under {root()}: nothing is fetched here, "
                       f"and a part the library does not have has to be added to it")
