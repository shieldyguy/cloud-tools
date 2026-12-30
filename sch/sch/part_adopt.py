# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A part JLC does not carry, filed from a KiCad sheet's own drawing of it:
the symbol is the sheet's lib_symbols entry, the footprint the
.kicad_mod in a .pretty beside the sheet, both in the part.json shape
`parts get` writes. `parts adopt SHEET REF` runs this through sch's own
python and files what it prints; the quarantine mark is the filer's.

    python -m sch.part_adopt SHEET.kicad_sch REF [--name MPN] [--step]   -> part.json on stdout
"""
from __future__ import annotations

import datetime
import json
import re
import sys
from pathlib import Path

from . import sexpr
from .kicad_in import _symbol

S = 0.254        # mm per part unit (10 mil): part.json geometry is in these


def _footprint_file(sheet: Path, fp_ref: str) -> Path | None:
    """LIB:NAME or a bare NAME, in a .pretty beside the sheet, else the shared
    library (the parts repo's kicad/, what ${PARTS_LIB} names)."""
    from .parts_repo import kicad_dir
    lib, _, name = fp_ref.rpartition(":")
    if not name:
        return None
    main_lib = kicad_dir()
    for d in (sheet.parent, main_lib):
        if not d.is_dir():
            continue
        for pretty in sorted(d.glob("*.pretty")):
            if lib and pretty.name != lib + ".pretty":
                continue
            f = pretty / f"{name}.kicad_mod"
            if f.is_file():
                return f
    return None


def read_footprint(path: Path) -> dict:
    """Pads and outline lines of a .kicad_mod in part.json's shape."""
    fp = sexpr.parse(path.read_text(encoding="utf-8"))[0]
    pads, lines = [], []
    for pd in (n for n in fp if isinstance(n, list) and n and n[0] == "pad"):
        at = sexpr.floats(pd, "at") or [0.0, 0.0]
        size = sexpr.floats(pd, "size") or [0.0, 0.0]
        hole, hole_len = 0.0, 0.0
        drill = sexpr.get(pd, "drill")
        if drill is not None:
            nums = [float(x) for x in drill[1:] if not isinstance(x, list) and re.match(r"^-?[\d.]+$", str(x))]
            if nums:
                # KiCad's oval drill is X then Y; part.json's hole_diameter is the slot's width and
                # hole_length its length (the writer lays the length along the pad's longer side)
                hole, hole_len = (min(nums[:2]), max(nums[:2])) if len(nums) > 1 else (nums[0], 0.0)
        kind = str(pd[2]) if len(pd) > 2 else "smd"
        shape = str(pd[3]) if len(pd) > 3 else "rect"
        shape = {"circle": "circle", "oval": "oval", "rect": "rect", "roundrect": "rect"}.get(shape, "rect")   # the model's four
        pads.append({"number": str(pd[1]), "x": at[0] / S, "y": at[1] / S, "width": size[0] / S, "height": size[1] / S,
                     "shape": shape, "hole_diameter": hole / S, "hole_length": hole_len / S,
                     "rotation": float(at[2]) if len(at) > 2 else 0.0, "layer": {"thru_hole": "tht", "np_thru_hole": "npth"}.get(kind, "smd"),
                     "plated": kind != "np_thru_hole", "polygon_points": None, "paste_expansion": None, "mask_expansion": None})
    # F.Fab is "assembly" and Dwgs.User "document": the names lcsc2kicad writes back to those layers
    # (top_fab and top_courtyard are names it does not know, and came back on Dwgs.User)
    layers = {"F.SilkS": "top_silk", "F.Fab": "assembly", "Dwgs.User": "document"}
    width = lambda n: (lambda st: float(sexpr.get(st, "width")[1]) if st is not None and sexpr.get(st, "width") is not None else 0.12)(sexpr.get(n, "stroke"))
    circles = []
    for ln in (n for n in fp if isinstance(n, list) and n and n[0] in ("fp_line", "fp_circle")):
        layer = sexpr.get(ln, "layer")
        if layer is None or str(layer[1]) not in layers:
            continue
        if ln[0] == "fp_circle":
            c, e = sexpr.floats(ln, "center"), sexpr.floats(ln, "end")
            circles.append({"cx": c[0] / S, "cy": c[1] / S, "radius": ((e[0] - c[0]) ** 2 + (e[1] - c[1]) ** 2) ** 0.5 / S,
                            "layer": layers[str(layer[1])], "line_width": width(ln) / S})
            continue
        s, e = sexpr.floats(ln, "start"), sexpr.floats(ln, "end")
        lines.append({"x1": s[0] / S, "y1": s[1] / S, "x2": e[0] / S, "y2": e[1] / S,
                      "layer": layers[str(layer[1])], "width": width(ln) / S})
    return {"name": path.stem, "pads": pads, "lines": lines, "arcs": [], "circles": circles, "polygons": [], "text": []}


def adopt(sheet: Path, ref: str, name: str | None = None, with_step: bool = False) -> dict:
    sheet = sheet.resolve()
    doc = sexpr.parse(sheet.read_text(encoding="utf-8")); top = doc[0]
    libs = sexpr.get(top, "lib_symbols") or []
    node = props = None
    for n in top:
        if isinstance(n, list) and n and n[0] == "symbol":
            p = {str(x[1]): str(x[2]) for x in sexpr.find(n, "property") if len(x) > 2}
            if p.get("Reference") == ref:
                node, props = n, p; break
    if node is None:
        raise SystemExit(f"{sheet.name}: no part {ref} on the sheet")
    lib_id = str(sexpr.get(node, "lib_id")[1])
    lib = next((l for l in libs if isinstance(l, list) and l and l[0] == "symbol" and str(l[1]) == lib_id), None)
    if lib is None:
        raise SystemExit(f"{ref}: the sheet has no lib_symbols entry for {lib_id}")
    mpn = name or props.get("MPN") or props.get("Value") or lib_id.split(":", 1)[-1]
    sym, _power, _val = _symbol(lib)
    fp_file = _footprint_file(sheet, props.get("Footprint", ""))
    if fp_file is None:
        raise SystemExit(f"{ref}: footprint {props.get('Footprint') or '(none)'!r} is in no .pretty beside the sheet nor in the shared library; "
                         "the footprint is the part, so nothing is filed")
    footprint = read_footprint(fp_file)
    if not footprint["pads"]:
        raise SystemExit(f"{ref}: {fp_file.name} has no pads")
    prefix = re.match(r"[A-Za-z]+", ref)
    today = datetime.date.today().isoformat()
    home = Path.home()
    src = str(sheet.relative_to(home)) if sheet.is_relative_to(home) else str(sheet)
    ds = props.get("Datasheet", "")
    return {"lcsc_id": "", "manufacturer": props.get("Manufacturer", ""), "mpn": mpn,
            "description": f"adopted from {sheet.name} {ref} ({lib_id}); quarantined: no datasheet, no envelope"
                           + ("" if with_step else ", no STEP"),
            "datasheet_url": ds if ds.startswith("http") else "", "jlcpcb_part_number": "", "jlcpcb_basic_part": False,
            "package": footprint["name"], "ref_des": prefix.group(0) if prefix else "U", "component_type": "", "category": "",
            "value": "", "part_count": 1,
            "symbol": json.loads(sym.model_dump_json()), "footprint": footprint, "model_3d": None,
            "_filed": {"from": f"{src}:{ref}", "by": "parts adopt", "converter": "sheet",
                       "quarantine": f"{today}: geometry from the sheet's own library ({fp_file.name}); no datasheet, no envelope"
                                     + ("" if with_step else ", no STEP")
                                     + ". Cleared by `parts get` when JLC carries it, or by a person filing pins.md and a STEP."},
            "specs": {}, "ratings": {}}


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 2:
        raise SystemExit(__doc__)
    nm = a[a.index("--name") + 1] if "--name" in a else None
    print(json.dumps(adopt(Path(a[0]), a[1], nm, "--step" in a), indent=1))
