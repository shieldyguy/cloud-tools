# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""What a drawn sheet says about the circuit: the parts on it with their
numbers and values, and the nets wired on it. These are the reads that
pull, check and bom make once the file has been saved from the editor.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import _PASSIVE, _SMALL
from . import values

@dataclass
class SheetPart:
    ref: str
    mpn: str
    value: str
    lcsc: str
    fields: dict[str, str] = field(default_factory=dict)
    style: str = ""
    pid: int = -1
    label: str = ""          # the Label property

    @property
    def ident(self) -> str:
        """What a circuit file names this part by: the LCSC id when the
        instance carries one, else the MPN."""
        return self.lcsc or self.mpn

    @property
    def package(self) -> str:
        return self.fields.get("Package", "")


def net_name(raw: str) -> str:
    """A circuit file's net is one word: spaces in a sheet's net name
    become underscores, and every comparison goes through here, so the
    two are one name."""
    return re.sub(r"\s+", "_", (raw or "").strip()) or "?"


def is_passive(ref: str) -> bool:
    m = re.match(r"[A-Za-z]+", ref)
    return (m.group(0).upper() if m else "") in _PASSIVE | _SMALL


def identity_findings(sheet_parts: dict[str, SheetPart], lookup) -> tuple[list[str], list[str]]:
    """(wrong, unfiled). *lookup(ident) -> ComponentData | None* is the
    parts library. Wrong: a passive whose value text is a quantity the
    filed part is not (R4 says 100k, its part number is the 1 kΩ).
    Unfiled: nothing in the library to check against."""
    wrong, unfiled = [], []
    for ref, sp in sorted(sheet_parts.items(), key=ref_key):
        if not is_passive(ref):
            continue
        comp = lookup(sp.ident) if sp.ident else None
        if comp is None:
            unfiled.append(f"{ref} {sp.ident or '(no part number)'}")
            continue
        lib_val = getattr(comp, "value", "") or ""
        if values.parse(sp.value) is None or values.parse(lib_val) is None:
            continue
        if not values.same(sp.value, lib_val):
            wrong.append(f"{ref}: value {sp.value} but its part number {sp.ident} ({comp.mpn}) is {lib_val}")
    return wrong, unfiled


def library_lookup():
    """ident -> ComponentData from the parts library, None when not filed;
    nothing fetched."""
    from . import library
    idx = library._index()
    cache: dict[str, object] = {}
    def look(ident: str):
        key = (ident or "").upper()
        if key not in cache:
            cache[key] = library.load(idx[key]) if key in idx else None
        return cache[key]
    return look


def ref_key(item):
    ref = item[0] if isinstance(item, tuple) else item
    m = re.match(r"([A-Za-z]*)(\d*)", ref)
    return (m.group(1).upper(), int(m.group(2) or 0), ref)


def bom_parts(sheet_parts: dict[str, SheetPart]) -> dict:
    """The sheet's parts in the shape cli.bom_rows reads: ref -> object
    with .ident, .lcsc_id, .value, .comp.mpn/.package/.description. The
    id is the filed part's, looked up by what the sheet names; a sheet
    field is not read for it, since a sheet may carry the MPN there. Package and description are the sheet's fields when it
    has them, else the filed part's: a KiCad sheet carries no Package,
    and the build's BOM has one."""
    import json
    from types import SimpleNamespace as NS
    from . import library
    idx = library._index()

    def filed(sp: SheetPart) -> dict:
        pj = idx.get(sp.ident.upper()) or idx.get(sp.mpn.upper())
        return json.loads(pj.read_text()) if pj else {}

    out = {}
    for ref, sp in sheet_parts.items():
        f = filed(sp)
        out[ref] = NS(ident=sp.ident, lcsc_id=f.get("lcsc_id") or "", value=sp.value,
                      comp=NS(mpn=sp.mpn, package=sp.package or f.get("package") or "",
                              description=sp.fields.get("Description") or f.get("description") or ""))
    return out
