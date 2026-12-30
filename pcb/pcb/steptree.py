# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The assembly tree of a STEP file, from its text: which product each
occurrence is, and the name of every solid. gmsh keeps occurrence
labels only sometimes and never a solid's own name, and Fusion puts
the body name (the one in its browser) on the solid.

The solids come out in the order OpenCascade loads them - occurrences
in file order, a product's own solids in item order - so entry i is
gmsh volume i+1 when the counts agree. `solids()` says when they do
not, and the caller falls back to gmsh's labels.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Solid:
    name: str          # MANIFOLD_SOLID_BREP name: the Fusion body name
    path: str          # Assembly/Occurrence:1/Body
    occurrence: str    # the innermost occurrence name, '' at the root
    top: str = ""      # the top-level occurrence's label: KiCad's export puts the reference there (D3), Fusion the component


def _entities(text: str) -> dict[int, tuple[str, str]]:
    data = text[text.index("DATA;"):]
    out = {}
    for m in re.finditer(r"#(\d+)\s*=\s*([A-Z_0-9]+)\s*\((.*?)\)\s*;", data, flags=re.S):
        out[int(m.group(1))] = (m.group(2), m.group(3))
    return out


def _refs(s: str) -> list[int]:
    return [int(x) for x in re.findall(r"#(\d+)", s)]


def _args(s: str) -> list[str]:
    """Top-level comma-separated arguments; strings keep their quotes."""
    out, depth, cur, q = [], 0, "", False
    for ch in s:
        if ch == "'":
            q = not q
        if not q:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                out.append(cur.strip()); cur = ""; continue
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _str(a: str) -> str:
    return a[1:-1].replace("''", "'") if a.startswith("'") else ""


def solids(path: Path) -> list[Solid]:
    ents = _entities(path.read_text(encoding="utf-8", errors="replace"))
    pd_name: dict[int, str] = {}
    for i, (t, a) in ents.items():
        if t == "PRODUCT_DEFINITION":
            args = _args(a)
            form = ents.get(_refs(args[2])[0]) if len(args) > 2 and _refs(args[2]) else None
            prod = ents.get(_refs(form[1])[-1]) if form else None   # formation -> product (its last ref)
            pd_name[i] = _str(_args(prod[1])[1]) if prod else _str(args[1])
    # product definition -> its solids, through PDS -> SDR -> SR (-> SRR -> ABSR)
    sr_of_pd: dict[int, list[int]] = {}
    for i, (t, a) in ents.items():
        if t == "SHAPE_DEFINITION_REPRESENTATION":
            pds, sr = _refs(a)[:2]
            pd = _refs(ents[pds][1])[-1]
            sr_of_pd.setdefault(pd, []).append(sr)
    related: dict[int, list[int]] = {}
    for i, (t, a) in ents.items():
        if t == "SHAPE_REPRESENTATION_RELATIONSHIP":
            r = _refs(a)
            if len(r) >= 2:
                related.setdefault(r[0], []).append(r[1])
    def solids_of(pd: int) -> list[str]:
        names = []
        for sr in sr_of_pd.get(pd, []):
            for rep in [sr] + related.get(sr, []):
                for r in _refs(ents[rep][1]):
                    if r in ents and ents[r][0] == "MANIFOLD_SOLID_BREP":
                        names.append(_str(_args(ents[r][1])[0]))
        return names
    children: dict[int, list[tuple[str, int]]] = {}
    child_pds = set()
    for i, (t, a) in sorted(ents.items()):
        if t == "NEXT_ASSEMBLY_USAGE_OCCURRENCE":
            args = _args(a); r = _refs(a)
            parent, child = r[-2], r[-1]
            children.setdefault(parent, []).append((_str(args[0]), child, _str(args[1]) if len(args) > 1 else ""))
            child_pds.add(child)
    roots = [pd for pd in pd_name if pd not in child_pds]
    out: list[Solid] = []
    def walk(pd: int, path: list[str], occ: str, top: str):
        for n in solids_of(pd):
            n = n or pd_name.get(pd, "")          # a solid with no name of its own goes by its product's
            out.append(Solid(n, "/".join(path + [n]), occ, top))
        for occ_name, c, label in children.get(pd, []):
            walk(c, path + [occ_name], occ_name, top or label or occ_name)
    for r in roots:
        walk(r, [pd_name[r]], "", "")
    return out
