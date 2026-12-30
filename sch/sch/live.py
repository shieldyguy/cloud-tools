# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""`sch live DESIGN [--socket URL]`: the design's KiCad sheet, as the file
writer left it, drawn into the open KiCad 11 editor through the API door
instead of the editor reloading the file.

The file stays the source of truth. `sch build` wrote kicad/NAME.kicad_sch;
this verb reads that file, clears the open sheet, places every symbol by
library id and sets its fields, draws the wires, labels, junctions and
no-connects and pushes the commit. The window holds the drawing unsaved:
It is saved from the window, or `--save` has KiCad write the design's
sheet (no save by default, and a way to save without a person in the window).
A save by KiCad 11 writes the 11 format, which 10.0.6 does not open. The
writer's sheet is kept at build/sch/live/NAME.kicad_sch; what the editor
holds is saved as a copy beside it (NAME.window.kicad_sch, the design's
sheet with --save) and compared with the writer's (kicad_in.compare_sheets:
pin tips, ports, wire cover, nets); both run through `sch check`; the two
must agree or the verb says what differs.

The editor: the pinned KiCad 11 window (socket ipc:///tmp/kicad/api.sock)
or `kicad-cli api-server --socket /tmp/k11.sock SHEET` headless, with the
same sheet open. Any other open sheet is refused by name.

Symbols come from the library beside the sheet (PARTS.kicad_sym, which
`sch build` writes with every symbol the sheet uses, the per-net power
symbols included) under the nickname the design's sym-lib-table gives it,
because that is the one table both the window and the headless server
read; the sheet's own lib_ids say PARTS:, which only resolves where a global
table carries PARTS. KiCad therefore saves the live-drawn symbols as
NICK:NAME; sch reads a lib_id by its name after the colon, so pull, check
and the netlist see the same part.

The door reads too. `sch pull --live DESIGN [--socket URL]` takes the
sheet as the open editor has it, saved or not (read_editor: the same
records read_sheet takes from the file), writes it as a sheet image under
build/sch/live/pull/ with the file's own lib_symbols (sheet_text), and runs
the pull on that image against copies of the circuit file and the layout.
The report says what a pull of the saved file would change; nothing of
the design is written. A symbol the file does not embed is read from the
library the sym-lib-tables name for it, and one no table names is named
in the report and read without pins.

kipy is read from vendor/kipy-venv (cloud/bootstrap.sh --only kipy builds it): sch's
own venv does not carry it.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import time
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

from .pinspace import JUNCTION_DOT
from . import sexpr

# The Braid build's installed trees (the KiCad repo's install.sh, bin/setup-kicad), as pcb's
# kicad.braid_trees(): KICAD_GS (its env.sh), then setup-kicad's own place.
BRAID_TREES = [Path(t) for t in (os.environ.get("KICAD_GS"),
                                 Path.home() / "tools" / "vendor" / "kicad-install-linux" / "kicad-gs")
               if t and (Path(t) / "kicad-cli").is_file()]
# kipy is imported into this process, so its site-packages must be this Python's version: the Braid
# build's Python (3.12) when this one is 3.12, else the kipy venv built for it (cloud/bootstrap.sh --only kipy).
_PYV = f"python{sys.version_info.major}.{sys.version_info.minor}"
KIPY_VENV = next((v for v in [t / "python" for t in BRAID_TREES] + [Path.home() / "tools" / "vendor" / "kipy-venv"]
                  if (v / "lib" / _PYV / "site-packages").is_dir()),
                 Path.home() / "tools" / "vendor" / "kipy-venv")
# The installed Braid build's cli first, the old source build in vendor/kicad after it.
PINNED_CLI = Path(os.environ.get("KICAD11_CLI") or next(
    (c for c in [t / "kicad-cli" for t in BRAID_TREES] +
                [Path.home() / "tools" / "vendor" / "kicad" / "build" / "kicad" / "kicad-cli"] if c.is_file()),
    Path.home() / "tools" / "vendor" / "kicad" / "build" / "kicad" / "kicad-cli"))
PIN_CLI = PINNED_CLI
MM = 1_000_000
ORIENT = {0: 1, 90: 2, 180: 3, 270: 4}                       # degrees -> SchematicSymbolOrientation
SPIN = {0: 3, 90: 2, 180: 1, 270: 4}                         # a label's angle -> spin style: RIGHT, UP, LEFT, BOTTOM
SHAPE = {"input": 1, "output": 2, "bidirectional": 3, "tri_state": 4, "passive": 5,
         "dot": 6, "round": 7, "diamond": 8, "rectangle": 9}
HALIGN = {"left": 1, "center": 2, "right": 3}
VALIGN = {"top": 1, "center": 2, "bottom": 3}
MANDATORY = ("Reference", "Value", "Footprint", "Datasheet", "Description")
DEGREES = {v: k for k, v in ORIENT.items()}                  # and back, for what the editor reports
LABEL_ANGLE = {v: k for k, v in SPIN.items()}
SHAPE_NAME = {v: k for k, v in SHAPE.items()}
LABEL_KIND = {"LocalLabel": "label", "GlobalLabel": "global_label", "HierarchicalLabel": "hierarchical_label"}
PREFS = (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")   # the pinned build's tables and settings
         ) / "kicad" / "10.99"   # (Linux: ~/.config/kicad)
RELEASE_SYMBOLS = Path(os.environ.get("KICAD10_SYMBOL_DIR") or "/usr/share/kicad/symbols")
PULL_LIVE = """
--live reads the sheet from the open pinned KiCad 11 editor through the
API door (the one sch live draws through), saved or not, and runs the
same pull on an image of it under build/sch/live/pull/ against copies of
the circuit file and the layout. The report says what a pull of the saved
file would change; nothing of the design is written. The file stays the
source of truth: KiCad's save is what a pull reads. The editor is the
window (ipc:///tmp/kicad/api.sock) or `kicad-cli api-server --socket
/tmp/k11.sock SHEET` headless; another sheet open there is refused by name.
"""


def _kipy():
    """kipy and its protos, from sch's venv when it has them, else vendor/kipy-venv."""
    try:
        import kipy  # noqa: F401
    except ImportError:
        sites = sorted((KIPY_VENV / "lib").glob("python3*/site-packages")) if KIPY_VENV.is_dir() else []
        if not sites:
            raise SystemExit(f"sch: no kipy; {KIPY_VENV} is missing (cloud/bootstrap.sh --only kipy builds it)")
        sys.path.append(str(sites[-1]))
    import kipy  # noqa: F401
    from kipy import KiCad
    from kipy import schematic_types as st
    from kipy.proto.schematic import schematic_types_pb2 as pb
    from kipy.proto.schematic import schematic_commands_pb2 as sc
    from kipy.proto.common.commands.library_commands_pb2 import PlaceFromLibraryResponse
    return KiCad, st, pb, sc, PlaceFromLibraryResponse


def kicad_lock():
    """lib/kicad_lock.py: KiCad's lock files and our orphaned headless servers."""
    import importlib.util
    here = Path(__file__).resolve()
    src = next(p for p in (here.parents[2] / "lib" / "kicad_lock.py", Path.home() / "tools" / "lib" / "kicad_lock.py") if p.is_file())
    spec = importlib.util.spec_from_file_location("sch_kicad_lock", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _nm(v: float) -> int:
    return int(round(float(v) * MM))


# ---- the writer's sheet, read ------------------------------------------------

def _effects(node: list) -> dict:
    """size, justify, hide from a property's or label's (effects ...)."""
    out = {"size": 1.27, "justify": (), "hide": sexpr.hidden(node)}
    eff = sexpr.get(node, "effects")
    if eff is None:
        return out
    font = sexpr.get(eff, "font")
    if font is not None and sexpr.get(font, "size") is not None:
        out["size"] = float(sexpr.get(font, "size")[1])
    j = sexpr.get(eff, "justify")
    if j is not None:
        out["justify"] = tuple(str(a) for a in j[1:])
    return out


def read_sheet(path: Path) -> dict:
    """Symbols, wires, junctions, no-connects and labels as plain records."""
    doc = sexpr.parse(path.read_text(encoding="utf-8"))[0]
    out = {"symbols": [], "wires": [], "junctions": [], "no_connects": [], "labels": []}
    for n in doc:
        if not (isinstance(n, list) and n):
            continue
        kind = n[0]
        if kind == "symbol" and sexpr.get(n, "lib_id") is not None:
            at = sexpr.floats(n, "at", 3) or sexpr.floats(n, "at", 2) + (0,)
            mirror = sexpr.get(n, "mirror")
            flags = {k: (sexpr.get(n, k) or [k, "no"])[1] for k in ("exclude_from_sim", "in_bom", "on_board", "dnp")}
            props = []
            for p in sexpr.find(n, "property"):
                pat = sexpr.floats(p, "at", 3) or (at[0], at[1], 0)
                props.append({"name": str(p[1]), "value": str(p[2]), "at": pat, **_effects(p)})
            out["symbols"].append({
                "lib_id": str(sexpr.get(n, "lib_id")[1]), "at": at, "mirror": str(mirror[1]) if mirror else "",
                "unit": int((sexpr.get(n, "unit") or ["unit", 1])[1]), "flags": flags,
                "uuid": str((sexpr.get(n, "uuid") or ["uuid", ""])[1]), "props": props})
        elif kind == "wire":
            pts = [(float(p[1]), float(p[2])) for p in sexpr.find(sexpr.get(n, "pts"), "xy")]
            out["wires"].append({"pts": pts, "uuid": str((sexpr.get(n, "uuid") or ["uuid", ""])[1])})
        elif kind == "junction":
            out["junctions"].append({"at": sexpr.floats(n, "at", 2), "uuid": str((sexpr.get(n, "uuid") or ["uuid", ""])[1])})
        elif kind == "no_connect":
            out["no_connects"].append({"at": sexpr.floats(n, "at", 2), "uuid": str((sexpr.get(n, "uuid") or ["uuid", ""])[1])})
        elif kind in ("label", "global_label", "hierarchical_label"):
            at = sexpr.floats(n, "at", 3) or sexpr.floats(n, "at", 2) + (0,)
            shape = sexpr.get(n, "shape")
            out["labels"].append({"kind": kind, "text": str(n[1]), "at": at, "shape": str(shape[1]) if shape else "passive",
                                  "uuid": str((sexpr.get(n, "uuid") or ["uuid", ""])[1]), **_effects(n)})
    return out


def field_diffs(a: Path, b: Path) -> list[str]:
    """Fields whose hide flag differs between two sheets, by reference and name:
    the electrical comparison does not look at text, and a sheet with every
    hidden field shown passed it."""
    def flags(path):
        out = {}
        for sym in read_sheet(path)["symbols"]:
            ref = next((p["value"] for p in sym["props"] if p["name"] == "Reference"), sym["uuid"])
            for p in sym["props"]:
                out[(ref, p["name"])] = p["hide"]
        return out
    fa, fb = flags(a), flags(b)
    diffs = []
    for key in sorted(fa.keys() | fb.keys()):
        if fa.get(key) != fb.get(key):
            how = lambda f: "missing" if f is None else ("hidden" if f else "shown")
            diffs.append(f"{key[0]} {key[1]}: {how(fa.get(key))} in the writer's sheet, {how(fb.get(key))} in the other")
    return diffs


def library_nickname(sheet: Path) -> str:
    """The design's own row in the sym-lib-table beside the sheet."""
    table = sheet.parent / "sym-lib-table"
    if not table.is_file():
        raise SystemExit(f"sch live: no sym-lib-table beside {sheet.name}; `sch build` writes it")
    for row in sexpr.find(sexpr.parse(table.read_text(encoding="utf-8"))[0], "lib"):
        name = sexpr.get(row, "name")
        if name is not None:
            return str(name[1])
    raise SystemExit(f"sch live: {table} has no library row")


# ---- the door ----------------------------------------------------------------

def _text(t, value: str, at, size: float, justify=(), hide: bool = False) -> None:
    """A kiapi Text proto from a property's words: value, place, angle, size, justify, shown or hidden."""
    t.text = value
    t.position.x_nm, t.position.y_nm = _nm(at[0]), _nm(at[1])
    t.attributes.angle.value_degrees = float(at[2]) if len(at) > 2 else 0.0
    t.attributes.size.x_nm = t.attributes.size.y_nm = _nm(size)
    t.attributes.horizontal_alignment = next((HALIGN[j] for j in justify if j in HALIGN), 2)
    t.attributes.vertical_alignment = next((VALIGN[j] for j in justify if j in VALIGN), 2)
    t.attributes.visible = not hide


def _field(f, rec: dict) -> None:
    f.name = rec["name"]
    f.visible = not rec["hide"]
    _text(f.text, rec["value"], rec["at"], rec["size"], rec["justify"], rec["hide"])


class Door:
    def __init__(self, socket: str, sheet: Path, verb: str = "sch live"):
        self.KiCad, self.st, self.pb, self.sc, self.PlaceResp = _kipy()
        kicad_lock().tidy(sheet)                              # a lock nobody holds would stop the window with "already open"
        self.k = self.KiCad(socket_path=socket)
        for n in range(50):                                  # an editor just launched answers "not ready" for a few seconds
            try:
                self.s = self.k.get_schematic()
                break
            except Exception as e:
                if "not ready" not in str(e) or n == 49:
                    raise
                time.sleep(0.2)
        if self.s.name != sheet.name:
            raise SystemExit(f"{verb}: the editor on {socket} has {self.s.name} open, not {sheet.name}")
        self.sheet = sheet

    def counts(self) -> str:
        s = self.s
        return (f"symbols {len(s.get_symbols())} wires {len(s.get_lines())} labels {len(s.get_labels())} "
                f"junctions {len(s.get_junctions())} no-connects {len(s.get_no_connects())}")

    def clear(self) -> int:
        s = self.s
        items = (list(s.get_symbols()) + list(s.get_lines()) + list(s.get_labels()) + list(s.get_junctions())
                 + list(s.get_no_connects()) + list(s.get_text()) + list(s.get_shapes()) + list(s.get_images())
                 + list(s.get_bus_entries()) + list(s.get_sheet_symbols()))
        if items:
            c = s.begin_commit()
            s.remove_items(items)
            s.push_commit(c, "sch live: clear")
        return len(items)

    def place_symbol(self, nick: str, rec: dict):
        """PlaceSymbolFromLibrary brings the definition in. Its fields and
        transform are set by `dress` in a later commit: an item staged in an
        open commit is not on the screen yet, so an update in the same commit
        finds nothing to update."""
        sc, st = self.sc, self.st
        name = rec["lib_id"].split(":", 1)[-1]
        x, y, deg = rec["at"]
        cmd = sc.PlaceSymbolFromLibrary()
        cmd.header.document.CopyFrom(self.s.document)
        cmd.lib_id.library_nickname = nick
        cmd.lib_id.entry_name = name
        cmd.position.x_nm, cmd.position.y_nm = _nm(x), _nm(y)
        cmd.orientation = ORIENT.get(int(deg) % 360, 1)
        cmd.unit.unit = rec["unit"]
        ref = next((p["value"] for p in rec["props"] if p["name"] == "Reference"), "")
        if ref:
            cmd.reference = ref
        resp = self.k._client.send(cmd, self.PlaceResp)
        item = st.SchematicSymbolInstance()
        resp.item.Unpack(item.proto)
        return item

    def dress(self, item, rec: dict) -> None:
        """Everything the file says about a placed symbol, onto the item: place, turn, mirror, unit, flags, fields."""
        x, y, deg = rec["at"]
        p = item.proto
        p.position.x_nm, p.position.y_nm = _nm(x), _nm(y)
        p.transform.orientation = ORIENT.get(int(deg) % 360, 1)
        p.transform.mirror_x = rec["mirror"] == "x"
        p.transform.mirror_y = rec["mirror"] == "y"
        p.unit.unit = rec["unit"]
        fl = rec["flags"]
        p.attributes.exclude_from_simulation = fl["exclude_from_sim"] == "yes"
        p.attributes.exclude_from_bill_of_materials = fl["in_bom"] != "yes"
        p.attributes.exclude_from_board = fl["on_board"] != "yes"
        p.attributes.do_not_populate = fl["dnp"] == "yes"
        p.fields_autoplaced = False
        del p.user_fields[:]
        for prop in rec["props"]:
            if prop["name"] in MANDATORY:
                _field(getattr(p, prop["name"].lower() + "_field"), prop)
            else:
                _field(p.user_fields.add(), prop)

    def draw(self, sheet: dict, nick: str, say) -> dict:
        st, pb = self.st, self.pb
        s = self.s
        missing, placed = [], []
        c = s.begin_commit()
        for rec in sheet["symbols"]:
            try:
                placed.append((self.place_symbol(nick, rec), rec))
            except Exception as e:                       # the library beside the sheet lacks it, or the editor refused
                missing.append(f"{rec['lib_id']}: {str(e)[:120]}")
        s.push_commit(c, "sch live: place symbols")
        c = s.begin_commit()
        for item, rec in placed:
            self.dress(item, rec)
        dressed = s.update_items([item for item, _ in placed]) if placed else []
        if len(dressed) != len(placed):
            missing.append(f"{len(placed) - len(dressed)} placed symbol(s) refused their fields on update")
        items = []
        for w in sheet["wires"]:
            for (x1, y1), (x2, y2) in zip(w["pts"], w["pts"][1:]):
                ln = st.SchematicLine()
                ln.proto.type = pb.SLT_WIRE
                ln.proto.start.x_nm, ln.proto.start.y_nm = _nm(x1), _nm(y1)
                ln.proto.end.x_nm, ln.proto.end.y_nm = _nm(x2), _nm(y2)
                if len(w["pts"]) == 2 and w["uuid"]:
                    ln.proto.id.value = w["uuid"]
                items.append(ln)
        for j in sheet["junctions"]:
            jn = st.Junction()
            jn.proto.position.x_nm, jn.proto.position.y_nm = _nm(j["at"][0]), _nm(j["at"][1])
            if j["uuid"]:
                jn.proto.id.value = j["uuid"]
            items.append(jn)
        for n in sheet["no_connects"]:
            nc = st.NoConnectMarker()
            nc.proto.position.x_nm, nc.proto.position.y_nm = _nm(n["at"][0]), _nm(n["at"][1])
            nc.proto.size.value_nm = _nm(1.27)              # KiCad's own: the file carries none
            if n["uuid"]:
                nc.proto.id.value = n["uuid"]
            items.append(nc)
        for lb in sheet["labels"]:
            cls = {"label": st.LocalLabel, "global_label": st.GlobalLabel, "hierarchical_label": st.HierarchicalLabel}[lb["kind"]]
            it = cls()
            p = it.proto
            p.position.x_nm, p.position.y_nm = _nm(lb["at"][0]), _nm(lb["at"][1])
            _text(p.text, lb["text"], (lb["at"][0], lb["at"][1], 0), lb["size"], lb["justify"])
            p.spin_style = SPIN.get(int(lb["at"][2]) % 360, 3)
            if lb["kind"] != "label":
                p.shape = SHAPE.get(lb["shape"], 5)
            if lb["uuid"]:
                p.id.value = lb["uuid"]
            items.append(it)
        made = s.create_items(items) if items else []
        s.push_commit(c, "sch live: draw")
        say(f"drawn:   {len(placed)} symbols placed and dressed, {len(made)} wires, junctions, no-connects and labels; pushed")
        return {"placed": len(placed), "created": len(made), "missing": missing}


# ---- the editor's sheet, read ------------------------------------------------

def _mm(nm: int) -> float:
    return round(nm / MM, 4)


def _justify(attrs) -> tuple:
    """The file's (justify ...) words from a Text's alignment; centre says nothing."""
    h = {1: "left", 3: "right"}.get(attrs.horizontal_alignment)
    v = {1: "top", 3: "bottom"}.get(attrs.vertical_alignment)
    return tuple(j for j in (h, v) if j)


def _field_rec(f) -> dict:
    t = f.text
    return {"name": f.name, "value": t.text,
            "at": (_mm(t.position.x_nm), _mm(t.position.y_nm), float(t.attributes.angle.value_degrees)),
            "size": _mm(t.attributes.size.x_nm) or 1.27, "justify": _justify(t.attributes), "hide": not f.visible}


def read_editor(door: Door) -> dict:
    """The open sheet's symbols, wires, junctions, no-connects and labels as
    read_sheet's records, so one writer serves both. The editor reports a
    symbol's library id in its definition (the instance's own lib_id comes
    back empty), its fields at sheet positions, and its turn as the
    orientation enum; a symbol mirrored both ways is a half turn."""
    s, pb = door.s, door.pb
    yn = lambda b: "yes" if b else "no"
    out = {"symbols": [], "wires": [], "junctions": [], "no_connects": [], "labels": []}
    for sym in s.get_symbols():
        p = sym.proto
        lid = p.definition.id if p.definition.id.entry_name else p.lib_id
        lib_id = f"{lid.library_nickname}:{lid.entry_name}" if lid.library_nickname else lid.entry_name
        deg = DEGREES.get(p.transform.orientation, 0)
        mx, my = p.transform.mirror_x, p.transform.mirror_y
        if mx and my:
            deg, mx, my = (deg + 180) % 360, False, False
        a = p.attributes
        out["symbols"].append({
            "lib_id": lib_id, "at": (_mm(p.position.x_nm), _mm(p.position.y_nm), deg), "mirror": "x" if mx else "y" if my else "",
            "unit": p.unit.unit or 1, "uuid": p.id.value,
            "flags": {"exclude_from_sim": yn(a.exclude_from_simulation), "in_bom": yn(not a.exclude_from_bill_of_materials),
                      "on_board": yn(not a.exclude_from_board), "dnp": yn(a.do_not_populate)},
            "props": [_field_rec(getattr(p, n.lower() + "_field")) for n in MANDATORY] + [_field_rec(f) for f in p.user_fields]})
    for ln in s.get_lines():
        p = ln.proto
        if p.type != pb.SLT_WIRE:
            continue
        out["wires"].append({"pts": [(_mm(p.start.x_nm), _mm(p.start.y_nm)), (_mm(p.end.x_nm), _mm(p.end.y_nm))], "uuid": p.id.value})
    for j in s.get_junctions():
        out["junctions"].append({"at": (_mm(j.proto.position.x_nm), _mm(j.proto.position.y_nm)), "uuid": j.proto.id.value})
    for n in s.get_no_connects():
        out["no_connects"].append({"at": (_mm(n.proto.position.x_nm), _mm(n.proto.position.y_nm)), "uuid": n.proto.id.value})
    for lb in s.get_labels():
        kind = LABEL_KIND.get(type(lb).__name__)
        if kind is None:                                     # a directive label names a rule, not a net
            continue
        p = lb.proto
        t = p.text
        out["labels"].append({
            "kind": kind, "text": t.text, "at": (_mm(p.position.x_nm), _mm(p.position.y_nm), LABEL_ANGLE.get(p.spin_style, 0)),
            "shape": SHAPE_NAME.get(getattr(p, "shape", 5), "passive") if kind != "label" else "passive", "uuid": p.id.value,
            "size": _mm(t.attributes.size.x_nm) or 1.27, "justify": _justify(t.attributes), "hide": False,
            "props": [_field_rec(f) for f in p.fields]})
    return out


# ---- the records, written as a sheet -------------------------------------------

def _tables(sheet: Path) -> list[tuple[str, Path]]:
    """(nickname, library file) as the editor resolves them: the project's
    sym-lib-table beside the sheet, then the pinned build's global one.
    ${KIPRJMOD} is the sheet's folder; other variables come from the
    build's settings, then the environment; the stock symbols are the
    release app's when nothing else says where they are."""
    env = dict(os.environ)
    try:
        env.update(json.loads((PREFS / "kicad_common.json").read_text()).get("environment", {}).get("vars", {}) or {})
    except (OSError, ValueError):
        pass
    if RELEASE_SYMBOLS.is_dir():
        env.setdefault("KICAD10_SYMBOL_DIR", str(RELEASE_SYMBOLS))
    env["KIPRJMOD"] = str(sheet.parent)
    rows = []
    for table in (sheet.parent / "sym-lib-table", PREFS / "sym-lib-table"):
        if not table.is_file():
            continue
        for row in sexpr.find(sexpr.parse(table.read_text(encoding="utf-8"))[0], "lib"):
            n, u = sexpr.get(row, "name"), sexpr.get(row, "uri")
            if n is not None and u is not None:
                rows.append((str(n[1]), Path(re.sub(r"\$\{(\w+)\}", lambda m: env.get(m.group(1), m.group(0)), str(u[1])))))
    return rows


_LIB_CACHE: dict[Path, dict[str, list]] = {}


def _library_symbols(path: Path) -> dict[str, list]:
    if path not in _LIB_CACHE:
        try:
            doc = sexpr.parse(path.read_text(encoding="utf-8"))[0]
            _LIB_CACHE[path] = {str(n[1]): n for n in doc if isinstance(n, list) and len(n) > 1 and n[0] == "symbol"}
        except (OSError, ValueError):
            _LIB_CACHE[path] = {}
    return _LIB_CACHE[path]


def _flat(sym: list, lib: dict[str, list]) -> list:
    """A derived symbol (extends PARENT) as KiCad draws it: the parent's
    bodies and pins under the child's name and properties."""
    ext = sexpr.get(sym, "extends")
    if ext is None or str(ext[1]) not in lib:
        return sym
    parent = _flat(lib[str(ext[1])], lib)
    mine = {str(c[1]) for c in sym if isinstance(c, list) and c and c[0] == "property"}
    out = [parent[0], sym[1]] + [c for c in sym[2:] if isinstance(c, list) and c and c[0] != "extends"]
    out += [c for c in parent[2:] if isinstance(c, list) and c and not (c[0] == "property" and str(c[1]) in mine)]
    return out


def _definition(lib_id: str, raw: dict[str, list], sheet: Path) -> tuple[str, list | None]:
    """The lib_id an instance reads under and its lib_symbols entry: the
    file's own entry; the file's entry of that name under another nickname,
    or the one a saved variant (NAME_3, which the editor makes of a symbol
    it updated) stands for, read as the file's symbol; else the library the
    tables name for the nickname, then any table row. None when no one has
    it."""
    nick, _, name = lib_id.rpartition(":")
    if lib_id in raw:
        return lib_id, raw[lib_id]
    base = re.sub(r"_\d+$", "", name)
    for key, node in raw.items():
        if key.rpartition(":")[2] in (name, base):
            return key, node
    for n, path in sorted(_tables(sheet), key=lambda r: r[0] != nick):
        lib = _library_symbols(path) if path.is_file() else {}
        if name in lib:
            node = list(_flat(lib[name], lib))
            node[1] = sexpr.Str(lib_id)
            return lib_id, node
    return lib_id, None


def _text_effects(size: float, justify=(), hide: bool = False) -> list:
    node = ["effects", ["font", ["size", size, size]]]
    if justify:
        node.append(["justify", *justify])
    if hide:
        node.append(["hide", "yes"])
    return node


def _property(prop: dict) -> list:
    x, y, ang = prop["at"]
    return ["property", sexpr.Str(prop["name"]), sexpr.Str(prop["value"]), ["at", x, y, int(round(ang)) % 360],
            _text_effects(prop["size"], prop["justify"], prop["hide"])]


def sheet_text(template: Path, rec: dict, name: str) -> tuple[str, list[str]]:
    """The records as a .kicad_sch, in the template's frame: its header,
    its lib_symbols (plus any the records need and it lacks), then the
    items. Returns the text and the symbols no library could define, one
    line each; those are drawn without pins."""
    doc = sexpr.parse(template.read_text(encoding="utf-8"))[0]
    head = [n for n in doc if isinstance(n, list) and n and n[0] in ("version", "generator", "generator_version", "uuid", "paper", "title_block")]
    tail = [n for n in doc if isinstance(n, list) and n and n[0] in ("sheet_instances", "embedded_fonts")] \
        or [["sheet_instances", ["path", sexpr.Str("/"), ["page", sexpr.Str("1")]]]]
    root = str((sexpr.get(doc, "uuid") or ["uuid", ""])[1])
    raw = {str(n[1]): n for n in (sexpr.get(doc, "lib_symbols") or []) if isinstance(n, list) and len(n) > 1 and n[0] == "symbol"}
    libs = dict(raw)
    named: list[str] = []
    items: list = []
    for sy in rec["symbols"]:
        ref = next((p["value"] for p in sy["props"] if p["name"] == "Reference"), "?")
        lib_id = sy["lib_id"]
        if lib_id not in libs:
            lib_id, node = _definition(lib_id, raw, template)
            if node is not None:
                libs[lib_id] = node
            else:
                named.append(f"{ref} ({lib_id}): in no library the sym-lib-tables name; read without pins")
        x, y, deg = sy["at"]
        node = ["symbol", ["lib_id", sexpr.Str(lib_id)], ["at", x, y, int(deg) % 360]]
        if sy["mirror"]:
            node.append(["mirror", sy["mirror"]])
        node += [["unit", int(sy["unit"])]] + [[k, sy["flags"][k]] for k in ("exclude_from_sim", "in_bom", "on_board", "dnp")]
        node.append(["uuid", sexpr.Str(sy["uuid"])])
        node += [_property(p) for p in sy["props"]]
        node.append(["instances", ["project", sexpr.Str(name), ["path", sexpr.Str("/" + root), ["reference", sexpr.Str(ref)], ["unit", int(sy["unit"])]]]])
        items.append(node)
    for w in rec["wires"]:
        for (x1, y1), (x2, y2) in zip(w["pts"], w["pts"][1:]):
            items.append(["wire", ["pts", ["xy", x1, y1], ["xy", x2, y2]], ["stroke", ["width", 0], ["type", "default"]], ["uuid", sexpr.Str(w["uuid"])]])
    for j in rec["junctions"]:
        items.append(["junction", ["at", *j["at"]], ["diameter", JUNCTION_DOT], ["color", 0, 0, 0, 0], ["uuid", sexpr.Str(j["uuid"])]])
    for n in rec["no_connects"]:
        items.append(["no_connect", ["at", *n["at"]], ["uuid", sexpr.Str(n["uuid"])]])
    for lb in rec["labels"]:
        x, y, deg = lb["at"]
        node = [lb["kind"], sexpr.Str(lb["text"])]
        if lb["kind"] != "label":
            node.append(["shape", lb["shape"]])
        node += [["at", x, y, int(deg) % 360], _text_effects(lb["size"], lb["justify"]), ["uuid", sexpr.Str(lb["uuid"])]]
        node += [_property(p) for p in lb.get("props", [])]
        items.append(node)
    out = ["kicad_sch", *head, ["lib_symbols", *libs.values()], *items, *tail]
    return sexpr.dump(out) + "\n", named


def image(pj, sheet: Path, socket: str) -> tuple[Path, list[str], str]:
    """The open editor's sheet as a design image under build/sch/live/pull/:
    the circuit file and the layout copied beside it, so a pull runs there
    and touches nothing of the design. Returns the image, the symbols no
    library defined, and what the editor had open."""
    door = Door(socket, sheet, verb="sch pull --live")
    rec = read_editor(door)
    scratch = pj.work / "live" / "pull"
    shutil.rmtree(scratch, ignore_errors=True)
    for d in ("docs", "kicad", "build/sch"):
        (scratch / d).mkdir(parents=True)
    if pj.circuit.is_file():
        shutil.copy2(pj.circuit, scratch / "docs" / f"{pj.name}.txt")
    else:
        (scratch / "docs" / f"{pj.name}.txt").write_text("")
    if pj.layout.is_file():
        shutil.copy2(pj.layout, scratch / "build" / "sch" / "layout.json")
    text, named = sheet_text(sheet, rec, pj.name)
    out = scratch / "kicad" / sheet.name
    out.write_text(text, encoding="utf-8")
    return out, named, door.counts()


# ---- the verb ----------------------------------------------------------------

def run(design: Path, socket: str, save: bool = False, say=lambda m: print(m, file=sys.stderr)) -> int:
    from .project import project
    from . import kicad_in
    pj = project(design)
    sheet = pj.sheet("kicad")
    if not sheet.is_file():
        say(f"no KiCad sheet for {pj.name}: `sch build {pj.circuit} --for kicad` first")
        return 2
    keep = pj.work / "live" / sheet.name
    keep.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(sheet, keep)                            # the writer's sheet, for the comparison after KiCad saves
    nick = library_nickname(sheet)
    rec = read_sheet(sheet)
    say(f"sheet:   {sheet.name}: {len(rec['symbols'])} symbols, {len(rec['wires'])} wires, {len(rec['labels'])} labels, "
        f"{len(rec['junctions'])} junctions, {len(rec['no_connects'])} no-connects; library {nick}:")
    door = Door(socket, sheet)
    say(f"editor:  {socket} has {door.s.name} open ({door.counts()})")
    cleared = door.clear()
    say(f"cleared: {cleared} items in one commit")
    result = door.draw(rec, nick, say)
    for m in result["missing"]:
        say(f"missing: {m}")
    if save:
        door.s.save()
        held = sheet
        say(f"saved:   {sheet} by KiCad, in the 11 format ({door.counts()})")
    else:
        held = keep.with_name(sheet.stem + ".window" + sheet.suffix)
        door.s.save_as(str(held), overwrite=True, include_project=False)
        say(f"window:  holds it unsaved ({door.counts()}); a copy at {held}; "
            f"Cmd+S there or `sch live --save` writes {sheet.name}")

    rc = 0
    circ = None
    if pj.circuit.is_file():
        from . import circuit as cf
        from .cli import _fetch
        try:
            circ = cf.load(pj.circuit, lambda l, u="": _fetch(l, u, with_3d=False))
        except Exception as e:                           # the comparison still runs, nameless nets and all
            say(f"circuit: not loaded ({str(e)[:80]}); comparing without it")
    diffs = kicad_in.compare_sheets(keep, held, circ) + field_diffs(keep, held)
    what = "saved" if save else "window's"
    if diffs:
        rc = 1
        say(f"differs: {len(diffs)} between the writer's sheet and the {what}")
        for d in diffs[:30]:
            say(f"  {d}")
    else:
        say(f"same:    the {what} sheet and the writer's agree (pin tips, ports, wire cover, nets, fields shown and hidden)")
    if result["missing"]:
        rc = 1
    checks = {}
    for label, path in (("writer", keep), ("saved", held)):
        from .cli import main as sch_main
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = sch_main(["check", str(path)] + ([str(pj.circuit)] if circ else []))
        checks[label] = (code, sorted(l for l in (out.getvalue() + err.getvalue()).splitlines() if l.strip()))
    if checks["writer"][1] == checks["saved"][1] and checks["writer"][0] == checks["saved"][0]:
        say(f"check:   agrees on both ({checks['saved'][0]}, {len(checks['saved'][1])} lines)")
    else:
        rc = 1
        a, b = set(checks["writer"][1]), set(checks["saved"][1])
        say(f"check:   differs (writer rc {checks['writer'][0]}, saved rc {checks['saved'][0]})")
        for l in sorted(a - b)[:15]:
            say(f"  writer only: {l}")
        for l in sorted(b - a)[:15]:
            say(f"  saved only:  {l}")
    say(f"kept:    {keep} (the writer's sheet)")
    if save:
        say(f"next:    sch pull {sheet} should report no electrical change; undo: cp {keep} {sheet}")
    else:
        say(f"next:    look; Cmd+S in the window or `sch live --save` writes it; undo: Edit > Undo there, {sheet.name} is untouched")
    return rc
