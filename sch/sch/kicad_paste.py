# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""sch paste on a KiCad sheet: a library block's drawing onto an existing
NAME.kicad_sch the tool never built (an import, a sheet
someone drew), the way `sch add FILE.kicad_sch` puts one part there. The
block's own KiCad sheet (library/blocks/BLOCK/kicad/BLOCK.kicad_sch) is
copied in as drawn: symbols, wires, junctions, no-connects, with fresh
uuids and the next free refdes per kind across every sheet of the
project, landed with its top-left corner at --at (page mm, Y down) or
beside the drawing. Nothing already on the sheet moves.

    sch paste FILE.kicad_sch powerin-12v-testb VIN=VBAT VOUT=+12V [--at 20 40] [--as POWERIN]

Wiring, TERMINAL=NET: a block flag (VIN) becomes the sheet's own rail
symbol for NET when the project draws NET as a rail anywhere, else a
label NET; a block rail (VOUT, GND) becomes the project's rail symbol
for NET, its own name when not renamed. A flag not wired stays a label
named COPY_TERMINAL, so two copies never short. The symbols the block
brings go into lib_symbols under their PARTS names; a power symbol the
project has no rail for is the block's own, renamed to NET. The sheet
as it was is kept in build/sch/NAME.before-paste.kicad_sch.
"""
from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

from . import sexpr
from .card import LIBRARY
from .kicad_out import _Ids, _property
from .model import GRID
from .sexpr import Str, dump

LABELS = ("label", "global_label", "hierarchical_label")
COPIED = ("symbol", "wire", "junction", "no_connect") + LABELS


def _top(path: Path) -> tuple[list, list]:
    doc = sexpr.parse(path.read_text(encoding="utf-8"))
    top = doc[0] if doc and doc[0] and doc[0][0] == "kicad_sch" else None
    if top is None:
        raise ValueError(f"{path}: not a KiCad schematic")
    return doc, top


def _props(node: list) -> dict[str, list]:
    return {str(p[1]): p for p in sexpr.find(node, "property") if len(p) > 2}


def _ref(node: list) -> str:
    p = _props(node).get("Reference")
    return str(p[2]) if p is not None else ""


def _walk(node: list, fn) -> None:
    for c in node:
        if isinstance(c, list) and c:
            fn(c)
            _walk(c, fn)


def _shift(node: list, dx: float, dy: float) -> None:
    def go(c):
        if c[0] in ("at", "xy") and len(c) >= 3:
            c[1] = round(float(c[1]) + dx, 4); c[2] = round(float(c[2]) + dy, 4)
    if node[0] in ("at", "xy"):
        go(node)
    _walk(node, go)


def _reuuid(node: list, ids: _Ids) -> None:
    def go(c):
        if c[0] == "uuid" and len(c) > 1:
            c[1] = ids()
    if node[0] == "uuid":
        go(node)
    _walk(node, go)


def _bbox(nodes: list) -> tuple[float, float, float, float]:
    xs, ys = [], []
    for n in nodes:
        if n[0] == "symbol":
            at = sexpr.floats(n, "at")
            xs.append(at[0]); ys.append(at[1])
        elif n[0] == "wire":
            for p in sexpr.find(sexpr.get(n, "pts") or [], "xy"):
                xs.append(float(p[1])); ys.append(float(p[2]))
        elif n[0] in ("junction", "no_connect") + LABELS:
            at = sexpr.floats(n, "at")
            xs.append(at[0]); ys.append(at[1])
    return min(xs), min(ys), max(xs), max(ys)


def _project_refs(folder: Path) -> set[str]:
    refs: set[str] = set()
    for f in folder.glob("*.kicad_sch"):
        for m in re.finditer(r'\(property "Reference" "([^"]*)"', f.read_text(encoding="utf-8")):
            refs.add(m.group(1))
    return refs


def _next(refs: set[str], prefix: str) -> str:
    used = {int(m.group(1)) for r in refs for m in [re.match(rf"^{re.escape(prefix)}(\d+)$", r)] if m}
    n = 1
    while n in used:
        n += 1
    return f"{prefix}{n}"


def _instance_home(path: Path, top: list) -> tuple[str, str]:
    """(project, path) for a symbol instance on this sheet: what the root
    sheet says about this sheet (a sub-sheet's path runs root uuid then
    sheet-symbol uuid), else what its neighbours carry, else the sheet's
    own name and uuid (a root's path is its own uuid). The root comes
    first: a neighbour pasted from a block carries the block's own sheet
    uuid and project, and copying it spread 22 unfollowable instance paths
    over two client headlight pages (KiCad's parity check failed on
    every one; the netlist exporter fell back to references and hid it)."""
    for f in sorted(path.parent.glob("*.kicad_sch")):
        if f.resolve() == path.resolve():
            continue
        try:
            _d, rtop = _top(f)
        except ValueError:
            continue
        for s in rtop:
            if isinstance(s, list) and s and s[0] == "sheet":
                props = _props(s)
                if "Sheetfile" in props and str(props["Sheetfile"][2]) == path.name:
                    ruuid = str(sexpr.get(rtop, "uuid")[1]); suuid = str(sexpr.get(s, "uuid")[1])
                    project = next((str(pj[1]) for inst in sexpr.find(s, "instances") for pj in sexpr.find(inst, "project")), f.stem)
                    # KiCad walks the hierarchy by the path the sheet block's own instance records, which
                    # outlives a root re-saved with a fresh uuid (a client board's root: every pasted
                    # part pathed under the root's uuid was "repaired" on each load)
                    above = next((str(pa[1]) for inst in sexpr.find(s, "instances") for pj in sexpr.find(inst, "project")
                                  for pa in sexpr.find(pj, "path")), None)
                    return project, f"{above.strip('/') if above else ruuid}/{suuid}"
    for n in top:
        if isinstance(n, list) and n and n[0] == "symbol":
            for inst in sexpr.find(n, "instances"):
                for pj in sexpr.find(inst, "project"):
                    for pth in sexpr.find(pj, "path"):
                        return str(pj[1]), str(pth[1]).lstrip("/")
    me = str(sexpr.get(top, "uuid")[1])
    return path.stem, me


def _rail_template(folder: Path, sheet_top: list, net: str, libs: list, have_libs: set) -> list | None:
    """A rail symbol instance for NET as this project draws it: one on the
    sheet, else on a sibling sheet, whose lib symbol then comes into this
    sheet's lib_symbols too. A deep copy, ready to place."""
    for n in sheet_top:
        if isinstance(n, list) and n and n[0] == "symbol" and _ref(n).startswith("#"):
            v = _props(n).get("Value")
            if v is not None and str(v[2]) == net:
                return copy.deepcopy(n)
    for f in sorted(folder.glob("*.kicad_sch")):
        try:
            _doc, top = _top(f)
        except ValueError:
            continue
        for n in top:
            if isinstance(n, list) and n and n[0] == "symbol" and _ref(n).startswith("#"):
                v = _props(n).get("Value")
                if v is not None and str(v[2]) == net:
                    lib_id = str(sexpr.get(n, "lib_id")[1])
                    if lib_id not in have_libs:
                        for ln in sexpr.get(top, "lib_symbols") or []:
                            if isinstance(ln, list) and ln and ln[0] == "symbol" and str(ln[1]) == lib_id:
                                libs.append(copy.deepcopy(ln)); have_libs.add(lib_id)
                    return copy.deepcopy(n), f
    return None


def _place_rail(tmpl: list, x: float, y: float, rot: float, ref: str, ids: _Ids, project: str, root: str) -> list:
    """The template rail symbol moved so its pin (its origin) sits at (x, y)."""
    node = copy.deepcopy(tmpl)
    at = sexpr.get(node, "at")
    ox, oy = float(at[1]), float(at[2])
    _shift(node, x - ox, y - oy)
    at = sexpr.get(node, "at")
    # on top of the template's own turn: an import draws some rails upside
    # down in the library and stands them at 180 on the page
    if len(at) > 3:
        at[3] = (float(at[3]) + rot) % 360
    else:
        at.append(rot)
    _reuuid(node, ids)
    _props(node)["Reference"][2] = Str(ref)
    node[:] = [c for c in node if not (isinstance(c, list) and c and c[0] == "instances")]
    node.append(["instances", ["project", Str(project), ["path", Str(f"/{root}"), ["reference", Str(ref)], ["unit", 1]]]])
    return node


def _rail_instance(lib_id: str, net: str, x: float, y: float, ref: str, ids: _Ids, project: str, root: str) -> list:
    """A rail symbol instance of lib_id for NET with its pin at (x, y): the
    value printed above it, the reference hidden."""
    node = ["symbol", ["lib_id", Str(lib_id)], ["at", x, y, 0], ["unit", 1],
            ["exclude_from_sim", "no"], ["in_bom", "no"], ["on_board", "no"], ["dnp", "no"], ["uuid", ids()],
            _property("Reference", ref, x, y, hide=True),
            _property("Value", net, x, round(y - 2 * GRID, 4)),
            _property("Footprint", "", x, y, hide=True),
            _property("Datasheet", "", x, y, hide=True),
            _property("Description", f'Power symbol creates a global label with name "{net}"', x, y, hide=True),
            ["pin", Str("1"), ["uuid", ids()]],
            ["instances", ["project", Str(project), ["path", Str(f"/{root}"), ["reference", Str(ref)], ["unit", 1]]]]]
    return node


def _rename_gs_rail(lib_node: list, net: str) -> list:
    """The block's own PARTS power symbol as a symbol for NET: its name, its
    unit names, its Value and its pin name all say NET."""
    node = copy.deepcopy(lib_node)
    old = str(node[1]).split(":", 1)[-1]
    new = re.sub(r"[^A-Za-z0-9_+.-]", "_", f"PWR_{'GND' if net.upper() == 'GND' else 'VCC'}_{net}")
    node[1] = Str(f"PARTS:{new}")

    def go(c):
        if c[0] == "symbol" and len(c) > 1 and str(c[1]).startswith(old):
            c[1] = Str(str(c[1]).replace(old, new, 1))
        if c[0] == "property" and len(c) > 2 and str(c[1]) in ("Value", "Description"):
            c[2] = Str(str(c[2]).replace(old.split("_", 2)[-1], net) if str(c[1]) == "Description" else net)
        if c[0] == "name" and len(c) > 1:
            c[1] = Str(net)
    _walk(node, go)
    return node



def _wire_segments(nodes) -> list[tuple[float, float, float, float]]:
    """Every wire on the sheet and in the pasted block, as (x1, y1, x2, y2)."""
    segs = []
    for n in nodes:
        if isinstance(n, list) and n and n[0] == "wire":
            pts = sexpr.get(n, "pts") or []
            xy = [(float(c[1]), float(c[2])) for c in pts if isinstance(c, list) and c and c[0] == "xy"]
            segs += [(a[0], a[1], b[0], b[1]) for a, b in zip(xy, xy[1:])]
    return segs


def _on(x: float, y: float, s) -> bool:
    x1, y1, x2, y2 = s
    eps = 1e-3
    return (min(x1, x2) - eps <= x <= max(x1, x2) + eps and min(y1, y2) - eps <= y <= max(y1, y2) + eps
            and abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) < eps)


def _rail_spot(lx: float, ly: float, rot: float, segs) -> tuple[float, float] | None:
    """Where a rail stands for the flag at (LX, LY): two grids up, right, left
    or down, the first whose stub touches no wire but at the flag's own spot."""
    g = 2 * GRID
    order = [(0, -g), (g, 0), (-g, 0), (0, g)]
    if round(rot) % 360 == 270:
        order = [(g, 0), (-g, 0), (0, -g), (0, g)]
    for ox, oy in order:
        rx, ry = round(lx + ox, 4), round(ly + oy, 4)
        steps = [(round(lx + ox * k / 4, 4), round(ly + oy * k / 4, 4)) for k in (1, 2, 3, 4)]
        if not any(_on(px, py, s) for px, py in steps for s in segs):
            return rx, ry
    return None

def _renick(top: list, old: str, new: str) -> None:
    """Every lib_id and lib_symbols entry named OLD:NAME renamed NEW:NAME."""
    pre = f"{old}:"
    for n in sexpr.get(top, "lib_symbols") or []:
        if isinstance(n, list) and n and n[0] == "symbol" and str(n[1]).startswith(pre):
            n[1] = Str(new + ":" + str(n[1])[len(pre):])
    for n in top:
        if isinstance(n, list) and n and n[0] == "symbol":
            lid = sexpr.get(n, "lib_id")
            if lid is not None and str(lid[1]).startswith(pre):
                lid[1] = Str(new + ":" + str(lid[1])[len(pre):])


def paste(path: Path, block: str, wiring: dict[str, str], at: tuple[float, float] | None = None, name: str | None = None) -> int:
    path = path.resolve()
    folder = LIBRARY / block                       # an absolute BLOCK is the folder itself
    src = folder / "kicad" / f"{Path(block).name}.kicad_sch"
    if not src.exists():
        # older blocks were built under an underscored name (ldo_lp5907_3v3.kicad_sch)
        found = sorted((folder / "kicad").glob("*.kicad_sch")) if (folder / "kicad").exists() else []
        if len(found) == 1:
            src = found[0]
        else:
            print(f"no KiCad sheet for block {block!r}: {src} (sch build it --for kicad first)", file=sys.stderr)
            return 2
    copy_name = (name or block.split("-")[0]).upper()
    try:
        doc, top = _top(path)
        _bdoc, btop = _top(src)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    libs = sexpr.get(top, "lib_symbols")
    if libs is None:
        print(f"{path}: no lib_symbols", file=sys.stderr)
        return 2
    project, root = _instance_home(path, top)
    ids = _Ids(f"paste:{block}:{path.name}:{len(top)}")
    # a block built places its symbols under its own nickname,
    # which this sheet's tables do not name: they come in under PARTS, as
    # every block sheet built before then carried them
    from .kicad_out import nickname
    bnick = nickname(src.parent, src.stem)
    if bnick != "PARTS":
        _renick(btop, bnick, "PARTS")
    blibs = {str(n[1]): n for n in (sexpr.get(btop, "lib_symbols") or []) if isinstance(n, list) and n and n[0] == "symbol"}
    have_libs = {str(n[1]) for n in libs if isinstance(n, list) and n and n[0] == "symbol"}
    nodes = [copy.deepcopy(n) for n in btop if isinstance(n, list) and n and n[0] in COPIED]
    if not nodes:
        print(f"{src}: nothing to paste", file=sys.stderr)
        return 2

    # where it lands: the block's top-left corner at --at, else beside the drawing
    x0, y0, x1, y1 = _bbox(nodes)
    if at is None:
        placed = [sexpr.floats(n, "at") for n in top if isinstance(n, list) and n and n[0] == "symbol" and not _ref(n).startswith("#")]
        ax = max((p[0] for p in placed), default=17.78) + 8 * GRID
        ay = min((p[1] for p in placed), default=25.4)
        at = (round(round(ax / GRID) * GRID, 4), round(round(ay / GRID) * GRID, 4))
    dx, dy = round(at[0] - x0, 4), round(at[1] - y0, 4)
    for n in nodes:
        _shift(n, dx, dy)

    refs = _project_refs(path.parent)
    # the kind of label the sheet already uses for a net: a hierarchical label
    # reaches the parent's sheet pin, a global one the whole project; a local
    # label of the same name would stop at the sheet's edge
    kinds: dict[str, tuple[str, list | None]] = {}
    for n in top:
        if isinstance(n, list) and n and n[0] in ("hierarchical_label", "global_label"):
            kinds.setdefault(str(n[1]), (n[0], copy.deepcopy(sexpr.get(n, "shape"))))
    # a net this page no longer labels (its labels pruned with the part they
    # served) but another page reaches with a global label: global here too,
    # or the pasted output stops at this page's edge
    for f in sorted(path.parent.glob("*.kicad_sch")):
        if f.resolve() == path:
            continue
        try:
            _d, other = _top(f)
        except ValueError:
            continue
        for n in other:
            if isinstance(n, list) and n and n[0] == "global_label":
                kinds.setdefault(str(n[1]), ("global_label", copy.deepcopy(sexpr.get(n, "shape"))))
    notes: list[str] = []
    out: list = []
    renamed: dict[str, str] = {}
    segs = _wire_segments(list(top) + nodes)
    for n in nodes:
        if n[0] == "symbol":
            ref = _ref(n)
            props = _props(n)
            value = str(props["Value"][2]) if "Value" in props else ""
            ax_, ay_, *rest = sexpr.floats(n, "at", 3)
            rot = rest[0] if rest else 0.0
            if ref.startswith("#"):
                net = wiring.get(value, value)
                new = _next(refs, "#PWR"); refs.add(new)
                found = _rail_template(path.parent, top, net, libs, have_libs)
                if found is not None:
                    tmpl = found[0] if isinstance(found, tuple) else found
                    out.append(_place_rail(tmpl, ax_, ay_, rot, new, ids, project, root))
                    where = "the project's rail symbol" + (f" from {found[1].name}" if isinstance(found, tuple) else "")
                else:
                    lib_id = str(sexpr.get(n, "lib_id")[1])
                    lib_node = _rename_gs_rail(blibs[lib_id], net) if net != value and lib_id in blibs else blibs.get(lib_id)
                    if lib_node is not None and str(lib_node[1]) not in have_libs:
                        libs.append(copy.deepcopy(lib_node)); have_libs.add(str(lib_node[1]))
                    if lib_node is not None:
                        sexpr.get(n, "lib_id")[1] = Str(str(lib_node[1]))
                    props["Value"][2] = Str(net)
                    props["Reference"][2] = Str(new)
                    _reuuid(n, ids)
                    n[:] = [c for c in n if not (isinstance(c, list) and c and c[0] == "instances")]
                    n.append(["instances", ["project", Str(project), ["path", Str(f"/{root}"), ["reference", Str(new)], ["unit", 1]]]])
                    out.append(n)
                    where = "the block's own rail symbol"
                if value not in renamed:
                    notes.append(f"{value} -> {net} ({where})" if net != value else f"{value}: {where}")
                    renamed[value] = net
                continue
            prefix = re.match(r"^[A-Za-z_]+", ref).group(0) if re.match(r"^[A-Za-z_]+", ref) else "U"
            new = _next(refs, prefix); refs.add(new)
            props["Reference"][2] = Str(new)
            lib_id = str(sexpr.get(n, "lib_id")[1])
            if lib_id in blibs and lib_id not in have_libs:
                libs.append(copy.deepcopy(blibs[lib_id])); have_libs.add(lib_id)
            if "Block" in props:
                props["Block"][2] = Str(copy_name)
            else:
                last = max(k for k, c in enumerate(n) if isinstance(c, list) and c and c[0] == "property")
                n.insert(last + 1, _property("Block", copy_name, ax_, ay_, hide=True))
            _reuuid(n, ids)
            n[:] = [c for c in n if not (isinstance(c, list) and c and c[0] == "instances")]
            n.append(["instances", ["project", Str(project), ["path", Str(f"/{root}"), ["reference", Str(new)], ["unit", 1]]]])
            out.append(n)
            notes.append(f"{ref} -> {new}  {value}  at {ax_:g} {ay_:g}")
        elif n[0] in LABELS:
            term = str(n[1])
            lx, ly, *rest = sexpr.floats(n, "at", 3)
            rot = rest[0] if rest else 0.0
            if term in wiring and wiring[term].lower() != "nc":
                net = wiring[term]
                if net.startswith("global:"):
                    # TERMINAL=global:NET, a net that crosses sheets without a sheet pin
                    net = net[len("global:"):]
                    n[0] = "global_label"; n[1] = Str(net)
                    n[:] = [c for c in n if not (isinstance(c, list) and c and c[0] in ("shape", "property"))]
                    n.insert(2, ["shape", "bidirectional"])
                    _reuuid(n, ids)
                    out.append(n)
                    notes.append(f"{term} -> {net} (global label)")
                    continue
                found = _rail_template(path.parent, top, net, libs, have_libs)
                # a rail stands two grids off the flag's spot, on a stub, the way a
                # rail is drawn; on the spot itself its bar lies along the wire.
                # Up first (right first for a flag pointing down, which hangs
                # under its wire), and never a stub along or across another
                # wire: a paste without it stands rails across signal wires
                spot = _rail_spot(lx, ly, rot, segs)
                if spot is None:
                    n[0] = "label"; n[1] = Str(net)
                    n[:] = [c for c in n if not (isinstance(c, list) and c and c[0] in ("shape", "property"))]
                    _reuuid(n, ids)
                    out.append(n)
                    notes.append(f"{term} -> label {net} (every rail spot round the flag crosses a wire)")
                    continue
                rx, ry = spot
                segs.append((lx, ly, rx, ry))
                stub = ["wire", ["pts", ["xy", lx, ly], ["xy", rx, ry]], ["stroke", ["width", 0], ["type", "default"]], ["uuid", ids()]]
                if found is not None:
                    tmpl = found[0] if isinstance(found, tuple) else found
                    new = _next(refs, "#PWR"); refs.add(new)
                    out.append(stub)
                    out.append(_place_rail(tmpl, rx, ry, 0.0, new, ids, project, root))
                    notes.append(f"{term} -> {net} (the project's rail symbol, a grid above the flag's spot)")
                else:
                    # the project draws no such rail yet: the block's own rail symbol,
                    # renamed, so the net is global the way a rail is (a label would
                    # stop at this sheet's edge)
                    gs = next((v for k, v in blibs.items() if ("PWR_GND" if net.upper() == "GND" else "PWR_VCC") in k), None)
                    if net in kinds:
                        kind, shape = kinds[net]
                        n[0] = kind; n[1] = Str(net)
                        n[:] = [c for c in n if not (isinstance(c, list) and c and c[0] in ("shape", "property"))]
                        if shape is not None:
                            n.insert(2, shape)
                        _reuuid(n, ids)
                        out.append(n)
                        notes.append(f"{term} -> {net} ({kind.replace('_', ' ')}, as the sheet draws that net)")
                        continue
                    if gs is None:
                        n[0] = "label"; n[1] = Str(net)
                        n[:] = [c for c in n if not (isinstance(c, list) and c and c[0] in ("shape", "property"))]
                        _reuuid(n, ids)
                        out.append(n)
                        notes.append(f"{term} -> label {net} (the block brings no rail symbol to rename)")
                        continue
                    lib_node = _rename_gs_rail(gs, net)
                    if str(lib_node[1]) not in have_libs:
                        libs.append(lib_node); have_libs.add(str(lib_node[1]))
                    new = _next(refs, "#PWR"); refs.add(new)
                    out.append(stub)
                    out.append(_rail_instance(str(lib_node[1]), net, rx, ry, new, ids, project, root))
                    notes.append(f"{term} -> {net} (a new rail symbol, the block's own renamed, a grid above the flag's spot; the project drew none)")
            elif term in wiring:
                out.append(["no_connect", ["at", lx, ly], ["uuid", ids()]])
                notes.append(f"{term}: left open (nc), a no-connect marker on the flag's spot")
            else:
                n[0] = "label"; n[1] = Str(f"{copy_name}_{term}")
                n[:] = [c for c in n if not (isinstance(c, list) and c and c[0] in ("shape", "property"))]
                _reuuid(n, ids)
                out.append(n)
                notes.append(f"{term}: not wired; label {copy_name}_{term} marks it")
        else:
            _reuuid(n, ids)
            out.append(n)

    # a label already on the sheet with a wired net's name and nothing on it (the
    # stub of a part since removed) goes: the block's flag is that label now
    wired_nets = {v.replace("global:", "") for v in wiring.values() if v.lower() != "nc"}
    wire_pts = [p for n in top if isinstance(n, list) and n and n[0] == "wire" for p in ((float(q[1]), float(q[2])) for q in sexpr.find(sexpr.get(n, "pts") or [], "xy"))]
    def on_a_wire(pt) -> bool:
        for n in top:
            if isinstance(n, list) and n and n[0] == "wire":
                ps = [(float(q[1]), float(q[2])) for q in sexpr.find(sexpr.get(n, "pts") or [], "xy")]
                for i in range(len(ps) - 1):
                    (ax, ay), (bx, by) = ps[i], ps[i + 1]
                    if min(ax, bx) - 0.02 <= pt[0] <= max(ax, bx) + 0.02 and min(ay, by) - 0.02 <= pt[1] <= max(ay, by) + 0.02 \
                            and abs((bx - ax) * (pt[1] - ay) - (by - ay) * (pt[0] - ax)) < 0.02 * max(1.0, abs(bx - ax) + abs(by - ay)):
                        return True
        return False
    orphans = [k for k, n in enumerate(top) if isinstance(n, list) and n and n[0] in LABELS and str(n[1]) in wired_nets
               and not on_a_wire(tuple(sexpr.floats(n, "at", 2)))]
    for k in sorted(orphans, reverse=True):
        notes.append(f"{str(top[k][1])}: the sheet's own {top[k][0].replace('_', ' ')} at {sexpr.floats(top[k], 'at', 2)[0]:g} {sexpr.floats(top[k], 'at', 2)[1]:g} stood on nothing; gone, the block's flag is it now")
        del top[k]

    before_dir = path.parent.parent / "build" / "sch" if (path.parent.parent / "build").exists() else path.parent / "build" / "sch"
    before_dir.mkdir(parents=True, exist_ok=True)
    before = before_dir / f"{path.stem}.before-paste.kicad_sch"
    before.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")

    last = max((k for k, n in enumerate(top) if isinstance(n, list) and n and n[0] in COPIED), default=None)
    if last is None:
        last = max(k for k, n in enumerate(top) if isinstance(n, list) and n and n[0] == "lib_symbols")
    for i, n in enumerate(out):
        top.insert(last + 1 + i, n)
    path.write_text(dump(doc[0]) + "\n", encoding="utf-8")
    # a design that still carries its own PARTS.pretty (packaged, or not yet
    # repointed) takes the block's footprints into it, or KiCad's Update PCB
    # finds the parts with no footprint there (client). A design on the
    # shared library has none, and PARTS: resolves in ${PARTS_LIB}
    import shutil
    from . import parts_repo
    try:
        from lcsc2kicad.writers.kicad import LIB
    except ImportError:
        LIB = "PARTS"
    local = path.parent / f"{LIB}.pretty"
    if local.is_dir():
        main_lib = parts_repo.kicad_dir() / f"{LIB}.pretty"
        for n in out:
            if n[0] != "symbol" or _ref(n).startswith("#"):
                continue
            fp = str(_props(n).get("Footprint", [None, None, ""])[2])
            lib, _, name = fp.rpartition(":")
            if lib != LIB or not name or (local / f"{name}.kicad_mod").exists():
                continue
            src = next((d / f"{name}.kicad_mod" for d in (folder / "kicad" / f"{LIB}.pretty", main_lib)
                        if (d / f"{name}.kicad_mod").exists()), None)
            if src is None:
                notes.append(f"{_ref(n)}: footprint {fp} in neither the block's library nor the shared library; KiCad will want it")
                continue
            shutil.copy(src, local / src.name)
            notes.append(f"{fp}: copied into {local.name}")
    parts_repo.stamp(path.parent)
    w = x1 - x0; h = y1 - y0
    print(f"{block} as {copy_name} onto {path.name}: {len([n for n in out if n[0] == 'symbol' and not _ref(n).startswith('#')])} parts, "
          f"{len([n for n in out if n[0] == 'wire'])} wires, corner at {at[0]:g} {at[1]:g}, {w:g} x {h:g} mm")
    for s in notes:
        print(f"  {s}")
    print(f"before: {before}")
    print(f"next: sch look '{path}' (the rails where they landed), then sch pull '{path}' so the circuit file "
          f"carries the block, then Update PCB from Schematic in KiCad; the board gets the new parts unplaced")
    print(f"undo: cp '{before}' '{path}'")
    return 0
