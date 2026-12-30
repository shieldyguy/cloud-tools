# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""`pcb live BOARD [--save] [--socket URL] [--take-window | --force]`: the open
KiCad 11 PCB editor made to match the board file through the API door, for
every kind a board holds, instead of the editor reloading the file.

The file stays the source of truth; the window is where a person looks and points.
Both are read as s-expressions (the window by KiCad's SaveDocumentToString) and
described the same way, kind by kind: footprint poses, tracks, arcs, vias,
zones and rule areas, the Edge.Cuts outline and every graphic on every layer,
text, text boxes, dimensions, groups. The diff is keyed on uuid (a footprint on
its reference), then on content. What the window lacks is created under the
file's uuid, what the file lacks deleted, what differs updated from the
window's own item (so what this door does not carry stays as the window has
it), all in one commit named `pcb live`: one Edit > Undo takes it back. A
second run finds nothing and says so. The zones are refilled after (the fill
is KiCad's). The window is read back after the commit and every item compared
again. What the pin's API cannot carry is said on cannot: and not carried:
lines (pcb/docs/live.md), never skipped silently.

Two writers: before a push the window is read against what pcb live last left
there (build/pcb/live/NAME.synced.kicad_pcb) and KiCad's unsaved flag. An item
the window changed, added or deleted since, that the file does not have, is an
edit made in the window: the verb stops and lists them. --take-window writes
those into the file first and pushes the rest; --force overwrites them. With
no record and unsaved changes in the window, every difference counts.

The window holds the push unsaved; Cmd+S there or --save has KiCad write
BOARD, in the 11 format (10.0.6 does not open it). The window as it stands
after is at build/pcb/NAME.window.kicad_pcb, the report as JSON at
build/pcb/live/NAME.live.json.

`pcb pull --live BOARD [--write] [--socket URL]` reads the other way: every
difference, window against file, in the same kinds: a footprint's pose (from,
to, and the `pcb put` line), one line for any other item (the window's value,
the file's in brackets, or which side alone has it), and what the editor has
selected (references, nets of selected pads and tracks, so a person can point by
clicking). Nothing is written. --write takes the window's items into the file
by the house writer: a differing node replaced by the window's, one only the
window has added, one only the file has taken out, poses by put. The file's
own version line is kept, so a 10.0.6 board still opens in 10.0.6.
`pcb selected BOARD` is the selection alone.

The editor: the pinned KiCad 11 window (socket ipc:///tmp/kicad/api.sock, or
ipc:///tmp/kicad/api-PID.sock for a second instance) or `kicad-cli api-server
--socket /tmp/k11.sock BOARD` headless, with BOARD open. Any other board open
there is refused by name. The selection is the window's: headless, KiCad has
none to report.

kipy is read from vendor/kipy-venv (cloud/bootstrap.sh --only kipy builds it).
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from lcsc2kicad import sx

from . import kicad

# kipy is imported into this process, so its site-packages must be this Python's version (kipy's
# pynng and zstandard are compiled per version): the installed Braid build's Python (3.12) first when
# this one is 3.12 too, else the kipy venv built for this Python (cloud/bootstrap.sh --only kipy).
_PYV = f"python{sys.version_info.major}.{sys.version_info.minor}"
KIPY_VENV = next((v for v in [t / "python" for t in kicad.BRAID_TREES] +
                             [Path(__file__).resolve().parents[2] / "vendor" / "kipy-venv", Path.home() / "tools" / "vendor" / "kipy-venv"]
                  if (v / "lib" / _PYV / "site-packages").is_dir()),
                 Path(__file__).resolve().parents[2] / "vendor" / "kipy-venv")   # a worktree without vendor/ links reads the checkout's
PREFS = (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")   # the pinned build's settings; its API server switch is here
         ) / "kicad" / "10.99"    # (Linux: ~/.config/kicad)
MM = 1_000_000
WINDOW = "ipc:///tmp/kicad/api.sock"
SOCKET_HELP = ("the editor's API socket: the window's is ipc:///tmp/kicad/api.sock (a second instance serves "
               "ipc:///tmp/kicad/api-PID.sock), a headless `kicad-cli api-server --socket /tmp/k11.sock BOARD` is ipc:///tmp/k11.sock")

Pose = tuple[float, float, float, str]          # x, y (mm, KiCad's frame, Y down), rotation (degrees CCW), "top" | "bottom"


def _kipy():
    """kipy and its protos, from this venv when it has them, else vendor/kipy-venv."""
    try:
        import kipy  # noqa: F401
    except ImportError:
        sites = sorted((KIPY_VENV / "lib").glob("python3*/site-packages")) if KIPY_VENV.is_dir() else []
        if not sites:
            raise SystemExit(f"pcb: no kipy; {KIPY_VENV} is missing (cloud/bootstrap.sh --only kipy builds it)")
        sys.path.append(str(sites[-1]))
    from kipy import KiCad
    from kipy.geometry import Vector2, Angle
    from kipy.proto.board.board_types_pb2 import BoardLayer
    return KiCad, Vector2, Angle, BoardLayer


def available() -> bool:
    """The door is here: the pinned build's kicad-cli, kipy, and the API server switched on in its settings."""
    import json
    try:
        on = bool(json.loads((PREFS / "kicad_common.json").read_text())["api"]["enable_server"])
    except (OSError, ValueError, KeyError, TypeError):
        on = False
    return bool(kicad.pinned_cli()) and KIPY_VENV.is_dir() and on


# ---- poses, from the file and from the editor -------------------------------------

def file_poses(board: Path) -> dict[str, Pose]:
    """reference -> pose as the file has it, either form (fp_at)."""
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    out: dict[str, Pose] = {}
    for fp in doc:
        if isinstance(fp, list) and fp and fp[0] == "footprint" and kicad._prop(fp, "Reference"):
            at = kicad.fp_at(fp)
            if at is None:
                continue
            lay = sx.get(fp, "layer")
            side = "bottom" if lay is not None and str(lay[1]) == "B.Cu" else "top"
            out[kicad._prop(fp, "Reference")] = (float(at[0]), float(at[1]), float(at[2]), side)
    return out


def same(a: Pose, b: Pose, mm: float = 0.002, deg: float = 0.01) -> bool:
    """One pose: within 2 um and a hundredth of a degree, same side. The file keeps four decimals; KiCad saves an angle in (-180, 180]."""
    return (abs(a[0] - b[0]) <= mm and abs(a[1] - b[1]) <= mm and a[3] == b[3]
            and min((a[2] - b[2]) % 360, (b[2] - a[2]) % 360) <= deg)


def fmt(p: Pose) -> str:
    return f"{p[0]:g},{p[1]:g} {p[2] % 360:g} {p[3]}"


def put_line(ref: str, p: Pose) -> str:
    """The `pcb put` command for this pose: board frame, so KiCad's Y negated."""
    return f"put {ref} {p[0]:g} {-p[1]:g} {p[2] % 360:g} {p[3]}"


class Door:
    def __init__(self, socket: str, board: Path, verb: str = "pcb live"):
        self.KiCad, self.Vector2, self.Angle, self.BoardLayer = _kipy()
        kicad.kicad_lock().tidy(board)                        # a lock nobody holds would stop the window with "already open"
        self.k = self.KiCad(socket_path=socket)
        for n in range(50):                                   # an editor just launched answers "not ready" for a few seconds
            try:
                self.b = self.k.get_board()
                break
            except Exception as e:
                if "not ready" not in str(e) or n == 49:
                    raise
                time.sleep(0.2)
        if self.b.name != board.name:
            raise SystemExit(f"{verb}: the editor on {socket} has {self.b.name} open, not {board.name}")
        self.board = board
        self.socket = socket

    def items(self) -> dict:
        """reference -> FootprintInstance, read now; one with no reference as uuid:ID."""
        return {f.reference_field.text.value or f"uuid:{f.id.value}": f for f in self.b.get_footprints()}

    def pose(self, f) -> Pose:
        side = "bottom" if f.layer == self.BoardLayer.BL_B_Cu else "top"
        return (round(f.position.x / MM, 4), round(f.position.y / MM, 4), float(f.orientation.degrees), side)

    def poses(self) -> dict[str, Pose]:
        return {ref: self.pose(f) for ref, f in self.items().items()}

    def save_copy(self, out: Path) -> None:
        """What the editor holds, written to `out`. Through a scratch folder:
        save_as beside a .kicad_pro or .kicad_dru is refused by the editor."""
        d = Path(tempfile.mkdtemp(prefix="pcb-live-"))
        try:
            p = d / out.name
            self.b.save_as(str(p), overwrite=True, include_project=False)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(p, out)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def selection(self) -> list[str] | None:
        """What the editor has selected, one line each: a footprint by
        reference; a pad as REF.N with its net; a track, arc or via by its
        net; anything else by kind. None headless, where KiCad keeps no
        selection to report."""
        try:
            sel = self.b.get_selection()
        except Exception as e:
            if "headless" in str(e):
                return None
            raise
        refs = {f.id.value: ref for ref, f in self.items().items()} if sel else {}
        out = []
        for it in sel:
            kind = type(it).__name__
            if kind == "FootprintInstance":
                out.append(it.reference_field.text.value)
            elif kind == "Pad":
                parent = getattr(it, "parent", None)
                ref = refs.get(parent.value, "?") if parent is not None else "?"
                out.append(f"{ref}.{it.number} ({it.net.name or 'no net'})")
            elif kind in ("Track", "ArcTrack", "Via"):
                out.append(f"{kind.lower()} {it.net.name or 'no net'}")
            elif kind == "Zone":
                out.append(f"zone {getattr(getattr(it, 'net', None), 'name', '') or ''}".strip())
            else:
                out.append(kind)
        return out


# ---- the verbs --------------------------------------------------------------------

def place(door: Door, want: dict[str, Pose], say) -> dict:
    """Every pose in `want` onto the editor's footprint of that reference,
    one commit. A side that differs is KiCad's own flip (left-right about
    the position) first, inside the commit, then the position and turn;
    the item is read again after the flip so the update carries the
    flipped pads. Returns what was placed, flipped, and the references
    only one side has."""
    b = door.b
    have = door.items()
    only_file = sorted(r for r in want if r not in have)
    only_editor = sorted(r for r in have if r not in want)
    changed = [r for r in want if r in have and not same(want[r], door.pose(have[r]))]
    flipped = [r for r in changed if want[r][3] != door.pose(have[r])[3]]
    if not changed:
        say("placed:  every footprint already where the file has it; nothing to commit")
        return {"placed": 0, "flipped": [], "only_file": only_file, "only_editor": only_editor, "refused": []}
    c = b.begin_commit()
    if flipped:
        b.flip_items([have[r] for r in flipped])
        have = door.items()                                   # the flipped pads, as the commit now holds them
    items = []
    for r in changed:
        f = have[r]
        x, y, rot, _side = want[r]
        f.position = door.Vector2.from_xy_mm(x, y)
        f.orientation = door.Angle.from_degrees(rot)
        items.append(f)
    done = {f.reference_field.text.value for f in b.update_items(items)}
    b.push_commit(c, "pcb live: placement from the file")
    refused = [r for r in changed if r not in done]
    say(f"placed:  {len(done)} footprints moved to the file's pose" + (f", {len(flipped)} flipped ({' '.join(flipped)})" if flipped else "")
        + "; one commit, Edit > Undo takes it back")
    return {"placed": len(done), "flipped": flipped, "only_file": only_file, "only_editor": only_editor, "refused": refused}


# ---- every kind, read the same way from the file and from the window ---------------
#
# Both sides are s-expressions: the file as it is, the window as KiCad writes it
# (SaveDocumentToString). `describe` turns one top-level node into the fields this
# door carries, in nanometres and degrees, so the two compare field by field; a
# field one side leaves out (KiCad's default) is not compared. `_build` turns
# those fields into the API's proto. A field the API has no slot for is not in
# `describe`, and NOT_CARRIED names it.

KINDS = ("footprint", "track", "arc", "via", "zone", "shape", "text", "textbox", "dimension", "group")
SHAPE_HEADS = {"gr_line": "line", "gr_arc": "arc", "gr_circle": "circle", "gr_rect": "rect", "gr_poly": "poly", "gr_curve": "curve"}
KIND_OF = {"footprint": "footprint", "segment": "track", "arc": "arc", "via": "via", "zone": "zone", "gr_text": "text",
           "gr_text_box": "textbox", "dimension": "dimension", "group": "group", **{h: "shape" for h in SHAPE_HEADS}}
SETUP_HEADS = {"version", "generator", "generator_version", "general", "paper", "title_block", "layers", "setup", "net",
               "property", "embedded_fonts", "embedded_files", "net_class", "variants"}
NOT_CARRIED = [
    ("board setup: stackup, design rules, netclasses, title block, page", "this door carries items; GetBoardStackup has no setter, SetBoardDesignRules and SetTitleBlockInfo are not wired here"),
    ("embedded files and fonts", "not wired here (SetEmbeddedFiles exists)"),
    ("a footprint's contents: pads, fields, its graphics, 3D models", "a footprint is its pose; one the window lacks comes from the project library by PlaceFootprintFromLibrary, the file's own copy cannot be sent (ParseAndCreateItemsFromString is a stub in the pin)"),
    ("zone fill", "KiCad's: refilled after the commit"),
    ("a zone's lock", "ZONE::Deserialize does not read Zone.locked"),
    ("a text box's border width and style", "TextBox has border_enabled and margins, no stroke"),
    ("a via's padstack beyond one size on every layer, its tenting, covering, plugging, capping, filling", "kept as the window has them on an update, KiCad's defaults on a create"),
    ("a dimension's text", "KiCad computes it from the points and format"),
    ("a board text at an angle", "the pin's PCB_TEXT::Deserialize sets EDA_TEXT attributes and leaves m_libTextAngle at 0, so the API lands any text at 0 degrees; such a text is named, not sent"),
]


def cannot(kind: str, f: "Item | None", g: "Item | None") -> str | None:
    """Why the pin's API cannot carry this item as the file has it, or None. A
    board text at an angle: PCB_TEXT::Deserialize sets the angle through
    EDA_TEXT::SetAttributes and leaves m_libTextAngle, which GetTextAngle (the
    drawing and the writer) reads, at 0; any create or update through the API
    lands it at 0 degrees, so one turned on either side is not sent."""
    if kind == "footprint" and f is not None and g is not None and f.desc.get("lib") != g.desc.get("lib"):
        return (f"the file's footprint is {f.desc.get('lib')}, the window's {g.desc.get('lib')}: a footprint's contents are not "
                f"carried (ParseAndCreateItemsFromString is a stub in the pin); Update Footprint from Library or File > Revert in the window")
    if kind == "text" and any(it is not None and it.desc.get("angle") for it in (f, g)):
        return "a board text at an angle: the pin's PCB_TEXT::Deserialize lands it at 0 degrees (m_libTextAngle); turn it in the window"
    return None


class Item:
    __slots__ = ("kind", "key", "desc", "node")

    def __init__(self, kind: str, key: str, desc: dict, node: list):
        self.kind, self.key, self.desc, self.node = kind, key, desc, node


def _nm(v) -> int:
    return round(float(v) * MM)


def _xy(n, head):
    c = sx.get(n, head) if n else None
    return (_nm(c[1]), _nm(c[2])) if c is not None and len(c) >= 3 else None


def _deg(v) -> float:
    a = round(float(v) % 360.0, 3)
    return 0.0 if a >= 360.0 else a


def _atoms(n) -> list[str]:
    return [str(a) for a in n[1:] if not isinstance(a, list)] if n else []


def _yes(n, head) -> bool:
    """(head yes), (head), or a bare `head` atom, as KiCad's older forms wrote it."""
    if not n:
        return False
    c = sx.get(n, head)
    if c is not None:
        return len(c) < 2 or str(c[1]) not in ("no", "false")
    return head in _atoms(n)


def _str(n, head):
    c = sx.get(n, head) if n else None
    return str(c[1]) if c is not None and len(c) > 1 and not isinstance(c[1], list) else None


def _num(n, head):
    c = sx.get(n, head) if n else None
    try:
        return _nm(c[1]) if c is not None and len(c) > 1 else None
    except (TypeError, ValueError):
        return None


def _uuid(n) -> str:
    for h in ("uuid", "tstamp", "id"):
        c = sx.get(n, h)
        if c is not None and len(c) > 1:
            return str(c[1])
    return ""


def _pts(n) -> tuple:
    out = []
    for p in (sx.get(n, "pts") or [])[1:]:
        if isinstance(p, list) and p and p[0] == "xy":
            out.append((_nm(p[1]), _nm(p[2])))
        elif isinstance(p, list) and p and p[0] == "arc":
            out.append(("arc", _xy(p, "start"), _xy(p, "mid"), _xy(p, "end")))
    return tuple(out)


class Ctx:
    """What a node needs from its board to be read: net numbers, the copper layers."""

    def __init__(self, doc: list):
        self.nets = {}
        self.copper = []
        for c in doc:
            if isinstance(c, list) and c and c[0] == "net" and len(c) >= 3:
                self.nets[str(c[1])] = str(c[2])
            if isinstance(c, list) and c and c[0] == "layers":
                self.copper = [str(l[1]) for l in c[1:] if isinstance(l, list) and len(l) > 1 and str(l[1]).endswith(".Cu")]
        self.copper = self.copper or ["F.Cu", "B.Cu"]

    def net(self, n) -> str:
        """(net "NAME"), (net N "NAME"), or (net N) with the file's table; a zone's (net_name "NAME") too."""
        name = _str(n, "net_name")
        if name is not None:
            return name
        c = sx.get(n, "net")
        if c is None or len(c) < 2:
            return ""
        if len(c) >= 3:
            return str(c[2])
        a = c[1]
        return str(a) if isinstance(a, sx.Str) else self.nets.get(str(a), str(a))

    def layers(self, n) -> tuple:
        c = sx.get(n, "layers") or sx.get(n, "layer")
        out = []
        for a in (c[1:] if c else []):
            if isinstance(a, list) or str(a) in ("knockout",):
                continue
            a = str(a)
            if a == "F&B.Cu":
                out += [self.copper[0], self.copper[-1]]
            elif a == "*.Cu":
                out += self.copper
            else:
                out.append(a)
        return tuple(out)


def _stroke(n) -> tuple:
    s = sx.get(n, "stroke")
    return (_num(s, "width") if s else _num(n, "width"), (_str(s, "type") if s else None) or "default")


FILLS = {None: "no", "none": "no", "no": "no", "yes": "yes", "solid": "yes", "hatch": "hatch",
         "reverse_hatch": "reverse_hatch", "cross_hatch": "cross_hatch"}


def _effects(n) -> dict:
    e = sx.get(n, "effects") or []
    font = sx.get(e, "font") or []
    size = sx.get(font, "size")
    j = _atoms(sx.get(e, "justify"))
    return {"size": (_nm(size[1]), _nm(size[2])) if size is not None and len(size) >= 3 else None,
            "thickness": _num(font, "thickness"), "face": _str(font, "face") or "",
            "bold": _yes(font, "bold"), "italic": _yes(font, "italic"),
            "h": "left" if "left" in j else "right" if "right" in j else "center",
            "v": "top" if "top" in j else "bottom" if "bottom" in j else "center",
            "mirror": "mirror" in j, "hide": _yes(e, "hide") or _yes(n, "hide")}


def _text_of(n) -> str:
    return next((str(a) for a in n[1:] if isinstance(a, sx.Str)), "")


def describe(n: list, ctx: Ctx, refs: dict | None = None) -> Item | None:
    """One top-level node as an Item, or None for a head this door does not carry.
    `refs`: uuid -> reference of the board's footprints, so a group names its
    footprints by reference on both sides."""
    kind = KIND_OF.get(n[0]) if isinstance(n, list) and n else None
    if kind is None:
        return None
    key = _uuid(n)
    locked = _yes(n, "locked")
    if kind == "footprint":
        at = kicad.fp_at(n)
        lay = sx.get(n, "layer")
        ref = kicad._prop(n, "Reference") or (f"uuid:{key}" if key else "")   # a mounting hole has no reference
        if at is None or not ref:
            return None
        side = "bottom" if lay is not None and str(lay[1]) == "B.Cu" else "top"
        return Item(kind, ref, {"at": (_nm(at[0]), _nm(at[1])), "rot": _deg(at[2]), "side": side,
                                "lib": str(n[1]) if len(n) > 1 and not isinstance(n[1], list) else ""}, n)
    if kind in ("track", "arc"):
        d = {"layer": (ctx.layers(n) or ("",))[0], "net": ctx.net(n), "width": _num(n, "width"),
             "start": _xy(n, "start"), "end": _xy(n, "end"), "locked": locked}
        if kind == "arc":
            d["mid"] = _xy(n, "mid")
        return Item(kind, key, d, n)
    if kind == "via":
        a = _atoms(n)
        vt = "micro" if "micro" in a else "blind" if "blind" in a else "buried" if "buried" in a else _str(n, "type") or "through"
        return Item(kind, key, {"at": _xy(n, "at"), "size": _num(n, "size"), "drill": _num(n, "drill"),
                                "layers": ctx.layers(n), "type": vt, "net": ctx.net(n), "locked": locked,
                                "free": _yes(n, "free")}, n)
    if kind == "shape":
        shape = SHAPE_HEADS[n[0]]
        width, stroke = _stroke(n)
        d = {"shape": shape, "layer": (ctx.layers(n) or ("",))[0], "net": ctx.net(n), "width": width, "stroke": stroke,
             "locked": locked}
        if shape in ("circle", "rect", "poly"):
            d["fill"] = FILLS.get(_str(n, "fill"), _str(n, "fill"))
        if shape == "line":
            d.update(start=_xy(n, "start"), end=_xy(n, "end"))
        elif shape == "arc":
            d.update(start=_xy(n, "start"), mid=_xy(n, "mid"), end=_xy(n, "end"))
        elif shape == "circle":
            d.update(center=_xy(n, "center"), end=_xy(n, "end"))
        elif shape == "rect":
            d.update(start=_xy(n, "start"), end=_xy(n, "end"))
        else:
            d["pts"] = _pts(n)
        return Item(kind, key, d, n)
    if kind == "text":
        at = sx.get(n, "at")
        lay = sx.get(n, "layer")
        return Item(kind, key, {"text": _text_of(n), "at": _xy(n, "at"), "angle": _deg(at[3]) if at is not None and len(at) > 3 else 0.0,
                                "layer": (ctx.layers(n) or ("",))[0], "knockout": "knockout" in _atoms(lay),
                                "locked": locked, **_effects(n)}, n)
    if kind == "textbox":
        m = sx.get(n, "margins")
        return Item(kind, key, {"text": _text_of(n), "start": _xy(n, "start"), "end": _xy(n, "end"),
                                "pts": _pts(n) or None, "angle": _deg((sx.floats(n, "angle", 1) or [0.0])[0]),
                                "margins": tuple(_nm(v) for v in m[1:5]) if m is not None and len(m) >= 5 else None,
                                "layer": (ctx.layers(n) or ("",))[0], "border": _yes(n, "border"),
                                "knockout": _yes(n, "knockout") or "knockout" in _atoms(sx.get(n, "layer")),
                                "locked": locked, **_effects(n)}, n)
    if kind == "dimension":
        f = sx.get(n, "format") or []
        st = sx.get(n, "style") or []
        t = sx.get(n, "gr_text") or []
        key = _uuid(t) or key                                   # KiCad reads a dimension's uuid from its text's
        prec = _str(f, "precision")
        d = {"type": _str(n, "type") or "aligned", "layer": (ctx.layers(n) or ("",))[0], "pts": _pts(n),
             "height": _num(n, "height"), "orientation": _str(n, "orientation"), "leader_length": _num(n, "leader_length"),
             "prefix": _str(f, "prefix") or "", "suffix": _str(f, "suffix") or "", "units": _str(f, "units"),
             "units_format": _str(f, "units_format"), "precision": int(prec) if prec is not None else None,
             "override": _str(f, "override_value"), "suppress_zeroes": _yes(f, "suppress_zeroes"),
             "thickness": _num(st, "thickness"), "arrow_length": _num(st, "arrow_length"),
             "text_position_mode": _str(st, "text_position_mode") or "0", "arrow_direction": _str(st, "arrow_direction") or "outward",
             "extension_height": _num(st, "extension_height"), "extension_offset": _num(st, "extension_offset"),
             "keep_text_aligned": _yes(st, "keep_text_aligned"), "text_frame": _str(st, "text_frame"), "locked": locked}
        if d["text_position_mode"] == "2":
            d["text_at"] = _xy(t, "at")
        return Item(kind, key, d, n)
    if kind == "zone":
        keep = sx.get(n, "keepout")
        place = sx.get(n, "placement")
        fill = sx.get(n, "fill") or []
        hatch = sx.get(n, "hatch")
        cp = sx.get(n, "connect_pads")
        mode = next((a for a in _atoms(cp) if a in ("yes", "no", "thru_hole_only")), "thermal") if cp is not None else "thermal"
        island = _str(fill, "island_removal_mode") or "0"
        d = {"net": ctx.net(n), "layers": tuple(sorted(ctx.layers(n))), "name": _str(n, "name") or "",
             "priority": int(_str(n, "priority") or 0), "outline": tuple(_pts(p) for p in n if isinstance(p, list) and p and p[0] == "polygon"),
             "hatch": (str(hatch[1]), _nm(hatch[2])) if hatch is not None and len(hatch) >= 3 else None,
             "rule_area": keep is not None or place is not None,
             "teardrop": sx.get(n, "attr") is not None and sx.find(sx.get(n, "attr"), "teardrop") != []}
        if d["rule_area"]:
            d["net"] = ""
            for k in ("tracks", "vias", "pads", "copperpour", "footprints"):
                d["keepout_" + k] = _str(keep, k) == "not_allowed"
            d["placement"] = (_yes(place, "enabled"), next((h for h in ("sheetname", "component_class", "group", "design_block") if place and sx.get(place, h) is not None), "sheetname"),
                              next((_str(place, h) for h in ("sheetname", "component_class", "group", "design_block") if place and sx.get(place, h) is not None), ""))
        else:
            d.update(connect=mode, clearance=_num(cp, "clearance"), min_thickness=_num(n, "min_thickness"),
                     thermal_gap=_num(fill, "thermal_gap"), thermal_bridge_width=_num(fill, "thermal_bridge_width"),
                     island=island, fill_mode="hatch" if _str(fill, "mode") == "hatch" else "solid",
                     smoothing=_str(fill, "smoothing") or "none", radius=_num(fill, "radius") if _str(fill, "smoothing") else None)
            if island == "2":
                d["island_area_min"] = round(float(_str(fill, "island_area_min") or 0), 4)
            if d["fill_mode"] == "hatch":
                d.update(hatch_thickness=_num(fill, "hatch_thickness"), hatch_gap=_num(fill, "hatch_gap"),
                         hatch_orientation=_deg(_str(fill, "hatch_orientation") or 0))
        return Item(kind, key, d, n)
    if kind == "group":
        mem = sx.get(n, "members")
        refs = refs or {}
        return Item(kind, key, {"name": next((str(a) for a in n[1:2] if isinstance(a, sx.Str)), ""), "locked": locked,
                                "members": tuple(sorted(refs.get(str(m), str(m)) for m in (mem[1:] if mem else [])))}, n)
    return None


def read_items(doc: list) -> tuple[dict[str, list[Item]], list[str]]:
    """kind -> Items of a parsed board, and the heads it holds that no kind carries."""
    ctx = Ctx(doc)
    refs = {}
    for c in doc:
        if isinstance(c, list) and c and c[0] == "footprint":
            refs[_uuid(c)] = kicad._prop(c, "Reference") or f"uuid:{_uuid(c)}"
    out: dict[str, list[Item]] = {k: [] for k in KINDS}
    other = []
    for c in doc[1:]:
        if not isinstance(c, list) or not c:
            continue
        it = describe(c, ctx, refs)
        if it is not None:
            out[it.kind].append(it)
        elif c[0] not in SETUP_HEADS:
            other.append(str(c[0]))
    return out, other


def differs(a: dict, b: dict) -> list[str]:
    """The fields two descriptions disagree on; a field one side leaves out is not compared."""
    return [k for k in a if k in b and a[k] is not None and b[k] is not None and a[k] != b[k]]


def _canon(d: dict) -> tuple:
    return tuple(sorted((k, v) for k, v in d.items() if v is not None))


class Diff:
    """One kind, file against window: pairs by key (uuid, a footprint's reference),
    then what is left paired by content (the same item under another uuid)."""

    def __init__(self, kind: str, have: list[Item], got: list[Item]):
        self.kind = kind
        self.same, self.changed, self.only_file, self.only_window = [], [], [], []
        gk = {}
        for g in got:
            gk.setdefault(g.key, []).append(g)
        rest_f, used = [], set()
        for f in have:
            cands = [g for g in gk.get(f.key, []) if id(g) not in used] if f.key else []
            if cands:
                g = cands[0]
                used.add(id(g))
                fields = differs(f.desc, g.desc)
                (self.changed if fields else self.same).append((f, g, fields))
            else:
                rest_f.append(f)
        rest_g = [g for g in got if id(g) not in used]
        pool: dict[tuple, list[Item]] = {}
        for g in rest_g:
            pool.setdefault(_canon(g.desc), []).append(g)
        for f in rest_f:
            hit = pool.get(_canon(f.desc))
            if hit:
                g = hit.pop(0)
                used.add(id(g))
                self.same.append((f, g, []))
            else:
                self.only_file.append(f)
        self.only_window = [g for g in rest_g if id(g) not in used]

    def counts(self) -> dict:
        return {"same": len(self.same), "changed": len(self.changed), "only_file": len(self.only_file), "only_window": len(self.only_window)}

    def empty(self) -> bool:
        return not (self.changed or self.only_file or self.only_window)


def diff_all(have: dict, got: dict) -> dict[str, Diff]:
    return {k: Diff(k, have[k], got[k]) for k in KINDS}


def file_items(board: Path):
    return read_items(sx.parse(board.read_text(encoding="utf-8"))[0])


def window_text(door: "Door") -> str:
    return door.b.get_as_string()


# ---- the words: one line per item, in the file's frame (mm, KiCad's Y down) --------

def _mm(v) -> str:
    return f"{v / MM:g}"


def _p(xy) -> str:
    return f"{_mm(xy[0])},{_mm(xy[1])}" if xy else "?"


def label(it: Item) -> str:
    d = it.desc
    k = it.kind
    if k == "footprint":
        return f"{it.key} at {_p(d['at'])} {d['rot']:g} {d['side']}"
    if k in ("track", "arc"):
        return f"{k} {d['net'] or 'no net'} {d['layer']} {_p(d['start'])} -> {_p(d['end'])} w{_mm(d['width'] or 0)}"
    if k == "via":
        return f"via {d['net'] or 'no net'} at {_p(d['at'])} {_mm(d['size'] or 0)}/{_mm(d['drill'] or 0)}"
    if k == "shape":
        where = d.get("start") or d.get("center") or (d.get("pts") or [None])[0]
        n = f" {len(d['pts'])} points" if d.get("pts") else ""
        return f"{d['shape']} on {d['layer']} from {_p(where) if isinstance(where, tuple) and len(where) == 2 and not isinstance(where[0], str) else '?'}{n}"
    if k == "text":
        return f"text {d['text']!r} on {d['layer']} at {_p(d['at'])}"
    if k == "textbox":
        return f"text box {d['text']!r} on {d['layer']}"
    if k == "dimension":
        return f"{d['type']} dimension on {d['layer']}"
    if k == "zone":
        what = "rule area" if d["rule_area"] else f"zone {d['net'] or 'no net'}"
        return f"{what} {'+'.join(d['layers'])}" + (f" {d['name']!r}" if d["name"] else "") + f", {sum(len(p) for p in d['outline'])} corners"
    if k == "group":
        return f"group {d['name']!r} of {len(d['members'])}"
    return k


def _val(k, v) -> str:
    if isinstance(v, tuple) and v and isinstance(v[0], (tuple, list)):
        return f"{sum(len(p) if isinstance(p, tuple) and p and isinstance(p[0], tuple) else 1 for p in v)} points"
    if isinstance(v, tuple) and len(v) == 2 and all(isinstance(x, int) for x in v) and k not in ("hatch",):
        return _p(v)
    if isinstance(v, int) and not isinstance(v, bool) and k not in ("priority", "precision"):
        return _mm(v)
    return str(v)


def change_words(f: Item, g: Item, fields: list[str], window_first: bool = True) -> str:
    """`field window (file file)`, joined; for a pull the window is the news."""
    a, b = (g, f) if window_first else (f, g)
    return "; ".join(f"{k} {_val(k, a.desc[k])} ({'file' if window_first else 'window'} {_val(k, b.desc[k])})" for k in fields)


# ---- the protos -------------------------------------------------------------------

def _pb():
    _kipy()
    from kipy.proto.board import board_types_pb2 as bt
    from kipy.proto.common import types as ct
    return bt, ct


def _L(name: str):
    bt, _ = _pb()
    try:
        return bt.BoardLayer.Value("BL_" + name.replace(".", "_"))
    except ValueError:
        raise SystemExit(f"pcb live: layer {name} has no API name (BoardLayer BL_{name.replace('.', '_')})")


def _v(p, xy) -> None:
    p.x_nm, p.y_nm = int(xy[0]), int(xy[1])


def _lock(proto, locked: bool) -> None:
    _, ct = _pb()
    proto.locked = ct.LS_LOCKED if locked else ct.LS_UNLOCKED


def _net(proto_net, name: str) -> None:
    proto_net.Clear()
    proto_net.name = name


def _polyline(pl, pts) -> None:
    del pl.nodes[:]
    for p in pts:
        node = pl.nodes.add()
        if isinstance(p[0], str):                            # ("arc", start, mid, end)
            _v(node.arc.start, p[1]); _v(node.arc.mid, p[2]); _v(node.arc.end, p[3])
        else:
            _v(node.point, p)
    pl.closed = True


def _polyset(ps, polys) -> None:
    """The first polygon the outline, the rest its holes: how KiCad reads (polygon) nodes."""
    del ps.polygons[:]
    if not polys:
        return
    pwh = ps.polygons.add()
    _polyline(pwh.outline, polys[0])
    for h in polys[1:]:
        _polyline(pwh.holes.add(), h)


def _text_attrs(a, d: dict, angle: float) -> None:
    _, ct = _pb()
    a.font_name = d.get("face") or ""
    a.horizontal_alignment = {"left": ct.HA_LEFT, "right": ct.HA_RIGHT}.get(d["h"], ct.HA_CENTER)
    a.vertical_alignment = {"top": ct.VA_TOP, "bottom": ct.VA_BOTTOM}.get(d["v"], ct.VA_CENTER)
    a.angle.value_degrees = angle
    if d.get("size"):
        a.size.y_nm, a.size.x_nm = d["size"]               # the file says (size HEIGHT WIDTH)
    if d.get("thickness") is not None:
        a.stroke_width.value_nm = d["thickness"]
    elif not a.stroke_width.value_nm and d.get("size"):
        a.stroke_width.value_nm = round(min(d["size"]) * 0.15)
    a.italic, a.bold, a.mirrored = d["italic"], d["bold"], d["mirror"]
    a.visible = not d["hide"]
    a.multiline = "\n" in d.get("text", "")


STROKES = {"default": "SLS_DEFAULT", "solid": "SLS_SOLID", "dash": "SLS_DASH", "dot": "SLS_DOT",
           "dash_dot": "SLS_DASHDOT", "dash_dot_dot": "SLS_DASHDOTDOT"}
FILL_TYPES = {"no": "GFT_UNFILLED", "yes": "GFT_FILLED", "hatch": "GFT_HATCH", "reverse_hatch": "GFT_REVERSE_HATCH",
              "cross_hatch": "GFT_CROSS_HATCH"}
VIA_TYPES = {"through": "VT_THROUGH", "blind": "VT_BLIND", "buried": "VT_BURIED", "micro": "VT_MICRO"}


def build(it: Item, uuid: str, base=None, ids: dict | None = None):
    """The API proto for a file Item: `base` (the window's own proto, for an update)
    keeps what this door does not carry; else a fresh one. `ids`: a group member's
    token (a reference or a uuid) -> the window's uuid."""
    bt, ct = _pb()
    d = it.desc
    k = it.kind
    if k in ("track", "arc"):
        p = base if base is not None else (bt.Track() if k == "track" else bt.Arc())
        _v(p.start, d["start"]); _v(p.end, d["end"])
        if k == "arc":
            _v(p.mid, d["mid"])
        p.width.value_nm = d["width"] or 0
        p.layer = _L(d["layer"])
        _net(p.net, d["net"])
    elif k == "via":
        p = base if base is not None else bt.Via()
        _v(p.position, d["at"])
        ps = p.pad_stack
        ps.type = bt.PST_NORMAL
        if not ps.copper_layers:
            cl = ps.copper_layers.add()
            cl.layer = bt.BL_F_Cu
            cl.shape = bt.PSS_CIRCLE
        for cl in ps.copper_layers:
            cl.size.x_nm = cl.size.y_nm = d["size"] or 0
        ps.drill.diameter.x_nm = ps.drill.diameter.y_nm = d["drill"] or 0
        ps.drill.shape = bt.DS_CIRCLE
        lays = d["layers"] or ("F.Cu", "B.Cu")
        ps.drill.start_layer, ps.drill.end_layer = _L(lays[0]), _L(lays[-1])
        if base is None:
            ps.unconnected_layer_removal = bt.ULR_KEEP
        p.type = getattr(bt, VIA_TYPES.get(d["type"], "VT_THROUGH"))
        _net(p.net, d["net"])
        p.is_free = d["free"]
    elif k == "shape":
        p = base if base is not None else bt.BoardGraphicShape()
        p.layer = _L(d["layer"])
        if d["net"]:
            _net(p.net, d["net"])
        else:
            p.ClearField("net")
        a = p.shape.attributes
        a.stroke.width.value_nm = d["width"] or 0
        a.stroke.style = getattr(ct, STROKES.get(d["stroke"], "SLS_DEFAULT"))
        a.fill.fill_type = getattr(ct, FILL_TYPES.get(d.get("fill") or "no", "GFT_UNFILLED"))
        s = p.shape
        if d["shape"] == "line":
            _v(s.segment.start, d["start"]); _v(s.segment.end, d["end"])
        elif d["shape"] == "arc":
            _v(s.arc.start, d["start"]); _v(s.arc.mid, d["mid"]); _v(s.arc.end, d["end"])
        elif d["shape"] == "circle":
            _v(s.circle.center, d["center"]); _v(s.circle.radius_point, d["end"])
        elif d["shape"] == "rect":
            _v(s.rectangle.top_left, d["start"]); _v(s.rectangle.bottom_right, d["end"])
        elif d["shape"] == "poly":
            _polyset(s.polygon, [d["pts"]])
        else:
            pts = d["pts"]
            _v(s.bezier.start, pts[0]); _v(s.bezier.control1, pts[1]); _v(s.bezier.control2, pts[2]); _v(s.bezier.end, pts[3])
    elif k == "text":
        p = base if base is not None else bt.BoardText()
        p.text.text = d["text"]
        _v(p.text.position, d["at"])
        _text_attrs(p.text.attributes, d, d["angle"])
        p.layer = _L(d["layer"])
        p.knockout = d["knockout"]
    elif k == "textbox":
        p = base if base is not None else bt.BoardTextBox()
        tb = p.textbox
        tb.text = d["text"]
        corners = [q for q in (d.get("pts") or ()) if not isinstance(q[0], str)]
        a, b = (d["start"], d["end"]) if d["start"] else (corners[0], corners[2] if len(corners) > 2 else corners[-1])
        _v(tb.top_left, a); _v(tb.bottom_right, b)
        _text_attrs(tb.attributes, d, d["angle"])
        tb.border_enabled = d["border"]
        if d["margins"]:
            tb.margin_left.value_nm, tb.margin_top.value_nm, tb.margin_right.value_nm, tb.margin_bottom.value_nm = d["margins"]
        p.layer = _L(d["layer"])
        p.knockout = d["knockout"]
    elif k == "dimension":
        p = base if base is not None else bt.Dimension()
        p.layer = _L(d["layer"])
        pts = list(d["pts"]) + [(0, 0)] * 2
        t = d["type"]
        if t == "aligned":
            _v(p.aligned.start, pts[0]); _v(p.aligned.end, pts[1])
            p.aligned.height.value_nm = d["height"] or 0
            p.aligned.extension_height.value_nm = d["extension_height"] or 0
        elif t == "orthogonal":
            _v(p.orthogonal.start, pts[0]); _v(p.orthogonal.end, pts[1])
            p.orthogonal.height.value_nm = d["height"] or 0
            p.orthogonal.extension_height.value_nm = d["extension_height"] or 0
            p.orthogonal.alignment = ct.AA_Y_AXIS if d["orientation"] == "1" else ct.AA_X_AXIS
        elif t == "radial":
            _v(p.radial.center, pts[0]); _v(p.radial.radius_point, pts[1])
            p.radial.leader_length.value_nm = d["leader_length"] or 0
        elif t == "leader":
            _v(p.leader.start, pts[0]); _v(p.leader.end, pts[1])
            p.leader.border_style = {"1": bt.DTBS_RECTANGLE, "2": bt.DTBS_CIRCLE, "3": bt.DTBS_ROUNDRECT}.get(d["text_frame"] or "0", bt.DTBS_NONE)
        else:
            _v(p.center.center, pts[0]); _v(p.center.end, pts[1])
        p.prefix, p.suffix = d["prefix"], d["suffix"]
        p.override_text_enabled = d["override"] is not None
        p.override_text = d["override"] or ""
        if d["units"] is not None:
            p.unit = int(d["units"]) + 1                       # file 0 in, 1 mil, 2 mm, 3 auto; DU_ counts from 1
        if d["units_format"] is not None:
            p.unit_format = int(d["units_format"]) + 1
        if d["precision"] is not None:
            p.precision = d["precision"] + 1
        p.suppress_trailing_zeroes = d["suppress_zeroes"]
        if d["thickness"] is not None:
            p.line_thickness.value_nm = d["thickness"]
        if d["arrow_length"] is not None:
            p.arrow_length.value_nm = d["arrow_length"]
        if d["extension_offset"] is not None:
            p.extension_offset.value_nm = d["extension_offset"]
        p.text_position = int(d["text_position_mode"]) + 1
        p.arrow_direction = bt.DAD_INWARD if d["arrow_direction"] == "inward" else bt.DAD_OUTWARD
        p.keep_text_aligned = d["keep_text_aligned"]
        tn = sx.get(it.node, "gr_text")
        if tn is not None:
            td = describe(tn, Ctx([]))
            if td is not None:
                if td.desc["at"]:
                    _v(p.text.position, td.desc["at"])
                _text_attrs(p.text.attributes, td.desc, td.desc["angle"])
    elif k == "zone":
        p = base if base is not None else bt.Zone()
        del p.layers[:]
        p.layers.extend(_L(l) for l in d["layers"])
        _polyset(p.outline, d["outline"])
        p.name = d["name"]
        p.priority = d["priority"]
        p.filled = False
        del p.filled_polygons[:]
        if d["hatch"]:
            style, pitch = d["hatch"]
            p.border.style = {"edge": bt.ZBS_DIAGONAL_EDGE, "full": bt.ZBS_DIAGONAL_FULL}.get(style, bt.ZBS_SOLID)
            p.border.pitch.value_nm = pitch
        if d["rule_area"]:
            p.type = bt.ZT_RULE_AREA
            r = p.rule_area_settings
            r.keepout_tracks, r.keepout_vias, r.keepout_pads = d["keepout_tracks"], d["keepout_vias"], d["keepout_pads"]
            r.keepout_copper, r.keepout_footprints = d["keepout_copperpour"], d["keepout_footprints"]
            en, src, name = d["placement"]
            r.placement_enabled = en
            r.placement_source_type = {"component_class": bt.PRST_COMPONENT_CLASS, "group": bt.PRST_GROUP,
                                       "design_block": bt.PRST_DESIGN_BLOCK}.get(src, bt.PRST_SHEET_NAME)
            r.placement_source = name or ""
        else:
            p.type = bt.ZT_TEARDROP if d["teardrop"] else bt.ZT_COPPER
            c = p.copper_settings
            c.connection.zone_connection = {"yes": bt.ZCS_FULL, "no": bt.ZCS_NONE, "thru_hole_only": bt.ZCS_PTH_THERMAL}.get(d["connect"], bt.ZCS_THERMAL)
            if d["thermal_bridge_width"] is not None:
                c.connection.thermal_spokes.width.value_nm = d["thermal_bridge_width"]
            if d["thermal_gap"] is not None:
                c.connection.thermal_spokes.gap.value_nm = d["thermal_gap"]
            if d["clearance"] is not None:
                c.clearance.value_nm = d["clearance"]
            if d["min_thickness"] is not None:
                c.min_thickness.value_nm = d["min_thickness"]
            c.island_mode = {"1": bt.IRM_NEVER, "2": bt.IRM_AREA}.get(d["island"], bt.IRM_ALWAYS)
            if "island_area_min" in d:
                c.min_island_area = round(d["island_area_min"] * MM * MM)
            c.fill_mode = bt.ZFM_HATCHED if d["fill_mode"] == "hatch" else bt.ZFM_SOLID
            if d["fill_mode"] == "hatch":
                c.hatch_settings.thickness.value_nm = d["hatch_thickness"] or 0
                c.hatch_settings.gap.value_nm = d["hatch_gap"] or 0
                c.hatch_settings.orientation.value_degrees = d["hatch_orientation"] or 0
            c.corner_smoothing = {"chamfer": bt.ZCSM_CHAMFER, "fillet": bt.ZCSM_FILLET}.get(d["smoothing"], bt.ZCSM_NONE)
            if d["radius"] is not None:
                c.corner_radius.value_nm = d["radius"]
            _net(c.net, d["net"])
    elif k == "group":
        p = base if base is not None else bt.Group()
        p.name = d["name"]
        del p.items[:]
        for m in d["members"]:
            u = (ids or {}).get(m)
            if u:
                p.items.add().value = u
    else:
        raise ValueError(k)
    p.id.value = uuid
    if k != "zone":
        _lock(p, d["locked"])
    return p


# ---- the window: items by id, sent in batches with each refusal named -------------

KOT = {"track": "KOT_PCB_TRACE", "arc": "KOT_PCB_ARC", "via": "KOT_PCB_VIA", "zone": "KOT_PCB_ZONE", "shape": "KOT_PCB_SHAPE",
       "text": "KOT_PCB_TEXT", "textbox": "KOT_PCB_TEXTBOX", "dimension": "KOT_PCB_DIMENSION", "group": "KOT_PCB_GROUP",
       "footprint": "KOT_PCB_FOOTPRINT"}


def _protos_by_id(door: "Door", ids: list[str]) -> dict:
    """uuid -> the window's raw proto (unpacked from its Any), for updates."""
    from kipy.proto.common.commands import editor_commands_pb2 as ec
    from kipy.proto.common.types import KIID
    from kipy.wrapper import Wrapper  # noqa: F401
    if not ids:
        return {}
    cmd = ec.GetItemsById()
    cmd.header.document.CopyFrom(door.b._doc)
    cmd.items.extend(KIID(value=u) for u in ids)
    r = door.b._kicad.send(cmd, ec.GetItemsResponse)
    bt, _ = _pb()
    out = {}
    for anyp in r.items:
        name = anyp.type_url.rsplit(".", 1)[-1]
        cls = {"Track": bt.Track, "Arc": bt.Arc, "Via": bt.Via, "Zone": bt.Zone, "BoardGraphicShape": bt.BoardGraphicShape,
               "BoardText": bt.BoardText, "BoardTextBox": bt.BoardTextBox, "Dimension": bt.Dimension, "Group": bt.Group,
               "FootprintInstance": bt.FootprintInstance}.get(name)
        if cls is None:
            continue
        p = cls()
        anyp.Unpack(p)
        out[p.id.value] = p
    return out


def _send(door: "Door", create: bool, protos: list) -> list[str]:
    """Create or update `protos` inside the open commit; returns one refusal line per
    item KiCad would not take (its own words), empty when all went in. A request
    KiCad refuses whole is tried again item by item, to name the one."""
    from kipy.proto.common.commands import editor_commands_pb2 as ec
    from kipy.util import pack_any
    if not protos:
        return []

    def go(batch):
        cmd = ec.CreateItems() if create else ec.UpdateItems()
        cmd.header.document.CopyFrom(door.b._doc)
        cmd.items.extend(pack_any(p) for p in batch)
        r = door.b._kicad.send(cmd, ec.CreateItemsResponse if create else ec.UpdateItemsResponse)
        res = r.created_items if create else r.updated_items
        return [f"{type(p).__name__} {p.id.value}: {x.status.error_message or ec.ItemStatusCode.Name(x.status.code)}"
                for p, x in zip(batch, res) if x.status.code != ec.ISC_OK]

    try:
        return go(protos)
    except Exception:
        out = []
        for p in protos:
            try:
                out += go([p])
            except Exception as e:
                out.append(f"{type(p).__name__} {p.id.value}: {str(e).strip()[:200]}")
        return out


def _place_from_library(door: "Door", it: Item):
    """A footprint the window lacks, from the project's library by the file's lib id,
    at the file's pose; then its reference, value and pad nets set from the file.
    Returns a refusal line or None."""
    from kipy.proto.board import board_commands_pb2 as bc
    from kipy.proto.board.board_types_pb2 import FootprintInstance
    d = it.desc
    lib = d.get("lib") or ""
    if ":" not in lib:
        return f"footprint {it.key}: the file names no library ({lib!r}); the API places a footprint only from a library"
    cmd = bc.PlaceFootprintFromLibrary()
    cmd.header.document.CopyFrom(door.b._doc)
    cmd.lib_id.library_nickname, cmd.lib_id.entry_name = lib.split(":", 1)
    _v(cmd.position, d["at"])
    cmd.orientation.value_degrees = d["rot"]
    cmd.layer = _L("B.Cu" if d["side"] == "bottom" else "F.Cu")
    try:
        from kipy.proto.common.commands import library_commands_pb2 as lc
        r = door.b._kicad.send(cmd, lc.PlaceFromLibraryResponse)
    except Exception as e:
        return f"footprint {it.key}: {str(e).strip()[:200]}"
    fp = FootprintInstance()
    r.item.Unpack(fp)
    from kipy.board_types import FootprintInstance as FI, Pad
    f = FI(proto=fp)
    f.reference_field.text.value = it.key
    val = kicad._prop(it.node, "Value")
    if val:
        f.value_field.text.value = val
    nets = {}
    for pad in sx.find(it.node, "pad"):
        num = str(pad[1]) if len(pad) > 1 else ""
        nn = sx.get(pad, "net")
        if nn is not None and len(nn) >= 2:
            nets[num] = str(nn[2]) if len(nn) >= 3 else str(nn[1])
    for pad in f.definition.pads:
        if pad.number in nets:
            from kipy.board_types import Net
            pad.net = Net(name=nets[pad.number])
    bad = _send(door, False, [f.proto])
    return bad[0] if bad else None


# ---- push: the window made to match the file ----------------------------------------

def push(door: "Door", diffs: dict[str, Diff], say) -> dict:
    """Every difference in `diffs` (file against window) applied to the window in
    one commit named `pcb live`: what the window lacks created (under the file's
    uuid), what the file lacks deleted, what differs updated from the window's own
    proto. Footprints by pose (flipped first when the side differs), one the window
    lacks from the project library. Groups last, since they name their members.
    Returns counts and refusals per kind."""
    from kipy.proto.common.types import KIID
    b = door.b
    out = {k: {"created": 0, "deleted": 0, "updated": 0, "unchanged": len(diffs[k].same), "refused": [], "cannot": []} for k in KINDS}
    for k in KINDS:                                            # what the API would get wrong is named and left out
        dk = diffs[k]
        keep_c, keep_f = [], []
        for f, g, x in dk.changed:
            why = cannot(k, f, g)
            if why:
                out[k]["cannot"].append(f"{label(f)}: {why}")
            if not why or k == "footprint" and set(x) - {"lib"}:         # a swapped footprint still takes its pose
                keep_c.append((f, g, x))
        for f in dk.only_file:
            why = cannot(k, f, None)
            (out[k]["cannot"].append(f"{label(f)}: {why}") if why else keep_f.append(f))
        dk.changed, dk.only_file = keep_c, keep_f
    if all(d.empty() for d in diffs.values()):
        return out
    c = b.begin_commit()
    try:
        gone = [g.key for k in KINDS for g in diffs[k].only_window if k != "footprint"]
        gone += [door.items()[g.key].id.value for g in diffs["footprint"].only_window if g.key in door.items()]
        if gone:
            b.remove_items_by_id([KIID(value=u) for u in gone])
        for k in KINDS:
            out[k]["deleted"] = len(diffs[k].only_window)
        fd = diffs["footprint"]
        if fd.changed:
            want = {f.key: (f.desc["at"][0] / MM, f.desc["at"][1] / MM, f.desc["rot"], f.desc["side"]) for f, _g, _x in fd.changed}
            have = door.items()
            flipped = [r for r in want if r in have and want[r][3] != door.pose(have[r])[3]]
            if flipped:
                b.flip_items([have[r] for r in flipped])
                have = door.items()
            items = []
            for r, (x, y, rot, _s) in want.items():
                f = have[r]
                f.position = door.Vector2.from_xy_mm(x, y)
                f.orientation = door.Angle.from_degrees(rot)
                items.append(f)
            # update_items on a footprint turns its reference label by the footprint's own rotation 
            # (128 of 292 labels on the client board when only `bold` changed; DRC showed silk overlaps, nothing
            # errored). Compare every Reference (at ...) after a push; a field or text change goes by the
            # file, resaved headless with door.open_board / door.save, not through here.
            done = {f.reference_field.text.value or f"uuid:{f.id.value}" for f in b.update_items(items)}
            out["footprint"]["updated"] = len(done)
            out["footprint"]["flipped"] = flipped
            out["footprint"]["refused"] += [f"footprint {r}: the editor would not move it" for r in want if r not in done]
        for f in fd.only_file:
            bad = _place_from_library(door, f)
            if bad:
                out["footprint"]["refused"].append(bad)
            else:
                out["footprint"]["created"] += 1
        win_ids = {g.key for k in KINDS if k != "footprint" for g in [x[1] for x in diffs[k].same + diffs[k].changed] + diffs[k].only_window}
        ids: dict[str, str] = {}                                   # a file uuid -> the window's, for the groups' members
        for k in KINDS:
            if k == "footprint":
                continue
            for f, g, _x in diffs[k].same + diffs[k].changed:
                ids[f.key] = g.key
        for k in KINDS:
            if k in ("footprint", "group"):
                continue
            dk = diffs[k]
            if dk.changed:
                base = _protos_by_id(door, [g.key for _f, g, _x in dk.changed])
                protos = [build(f, g.key, base.get(g.key)) for f, g, _x in dk.changed]
                bad = _send(door, False, protos)
                out[k]["refused"] += bad
                out[k]["updated"] = len(protos) - len(bad)
            if dk.only_file:
                import uuid as _u
                protos = []
                for f in dk.only_file:
                    u = f.key if f.key and f.key not in win_ids else str(_u.uuid4())
                    ids[f.key] = u
                    protos.append(build(f, u))
                bad = _send(door, True, protos)
                out[k]["refused"] += bad
                out[k]["created"] = len(protos) - len(bad)
        gd = diffs["group"]
        if gd.changed or gd.only_file:
            ids.update({ref: f.id.value for ref, f in door.items().items()})
            ids.update({f.key: f.key for f in gd.only_file})
            if gd.changed:
                base = _protos_by_id(door, [g.key for _f, g, _x in gd.changed])
                protos = [build(f, g.key, base.get(g.key), ids) for f, g, _x in gd.changed]
                bad = _send(door, False, protos)
                out["group"]["refused"] += bad
                out["group"]["updated"] = len(protos) - len(bad)
            if gd.only_file:
                protos = [build(f, f.key, None, ids) for f in gd.only_file]
                bad = _send(door, True, protos)
                out["group"]["refused"] += bad
                out["group"]["created"] = len(protos) - len(bad)
    except BaseException:
        b.drop_commit(c)
        raise
    b.push_commit(c, "pcb live")
    return out


# ---- the two writers ----------------------------------------------------------------

def _synced(work: Path, board: Path) -> Path:
    """The window as pcb live or pcb pull --live --write last left it: the baseline
    that tells an edit in the window from a change in the file."""
    return work / "live" / f"{board.stem}.synced{board.suffix}"


def live_edits(diffs: dict[str, Diff], base: dict | None, modified: bool) -> list[tuple[str, Item | None, Item | None]]:
    """What the window holds that the file does not and that came from the window:
    (kind, file item or None, window item or None). An unmodified window holds no
    edit (it is the board as last loaded or saved). A modified one is read against
    the baseline: an item the window changed, added or deleted since. With no
    baseline every difference is a possible edit."""
    if not modified:
        return []
    out = []
    for k, dk in diffs.items():
        if base is None:
            out += [(k, f, g) for f, g, _x in dk.changed] + [(k, f, None) for f in dk.only_file] + [(k, None, g) for g in dk.only_window]
            continue
        bk = {b.key: b for b in base.get(k, [])}
        bc = {_canon(b.desc) for b in base.get(k, [])}
        for f, g, _x in dk.changed:
            was = bk.get(g.key)
            if was is None or differs(was.desc, g.desc):
                out.append((k, f, g))
        for g in dk.only_window:
            if g.key not in bk and _canon(g.desc) not in bc:
                out.append((k, None, g))
        for f in dk.only_file:
            if f.key in bk or _canon(f.desc) in bc:            # the window had it at the last sync and dropped it
                out.append((k, f, None))
    return out


def _edit_line(k: str, f: Item | None, g: Item | None) -> str:
    if f is None:
        return f"{label(g)}: added in the window"
    if g is None:
        return f"{label(f)}: deleted in the window"
    return f"{label(f)}: {change_words(f, g, differs(f.desc, g.desc))}"


# ---- pull --write: the window's items into the file, by the house writer ------------

def take(board: Path, have: dict, diffs: dict[str, Diff], only: list | None = None) -> dict:
    """The window's version of the (kind, file item, window item) triples in `only`
    written into `board` (every difference when `only` is None): a node that differs is
    replaced by the window's node, one only the window has is added, one only the
    file has is taken out. A footprint keeps its own node and takes the window's
    pose (pcb put's way, so a side change flips it); one only the window has comes
    in as the window wrote it. The file's header and version stay as they are.
    Returns counts per kind."""
    from . import edit
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    pairs = []
    if only is None:
        for k, dk in diffs.items():
            pairs += [(k, f, g) for f, g, _x in dk.changed] + [(k, None, g) for g in dk.only_window] + [(k, f, None) for f in dk.only_file]
    else:
        pairs = list(only)
    counts = {k: {"replaced": 0, "added": 0, "removed": 0} for k in KINDS}
    puts = []
    drop = set()
    swap = {}
    add = []
    for k, f, g in pairs:
        if k == "footprint" and f is not None and g is not None:
            x, y = g.desc["at"]
            puts.append(f"put {g.key} {x / MM:g} {-y / MM:g} {g.desc['rot']:g} {g.desc['side']}")
            counts[k]["replaced"] += 1
        elif f is not None and g is not None:
            swap[id(f.node)] = g.node
            counts[k]["replaced"] += 1
        elif g is not None:
            add.append(g.node)
            counts[k]["added"] += 1
        else:
            drop.add(id(f.node))
            counts[k]["removed"] += 1
    # `have` was read from this same file: its items, in order, are the fresh parse's
    fresh, _ = read_items(doc)
    ident = {}
    for k in KINDS:
        if len(have[k]) != len(fresh[k]):
            raise SystemExit(f"pcb live: {board.name} changed while this ran ({k}); run it again")
        for a, b in zip(have[k], fresh[k]):
            ident[id(a.node)] = b
    drop = {id(ident[i].node) for i in drop if i in ident}
    swap = {id(ident[i].node): n for i, n in swap.items() if i in ident}
    body = []
    for c in doc:
        if isinstance(c, list) and id(c) in drop:
            continue
        body.append(swap.get(id(c), c) if isinstance(c, list) else c)
    body += add
    board.write_text(sx.dump(body) + "\n", encoding="utf-8")
    if puts:
        kicad.apply_moves(board, edit.parse("; ".join(puts)), board)
    return counts


# ---- the verbs --------------------------------------------------------------------

def _report(diffs: dict[str, Diff], pushed: dict | None) -> dict:
    rep = {}
    for k in KINDS:
        c = diffs[k].counts()
        if pushed:
            p = pushed[k]
            rep[k] = {"created": p["created"], "deleted": p["deleted"], "updated": p["updated"], "unchanged": p["unchanged"],
                      "refused": p["refused"], "cannot": p["cannot"]}
        else:
            rep[k] = {"only_file": c["only_file"], "only_window": c["only_window"], "differ": c["changed"], "same": c["same"]}
    return rep


def _count_line(k: str, r: dict) -> str:
    if "created" in r:
        return (f"  {k:10s} {r['created']} created, {r['deleted']} deleted, {r['updated']} updated, {r['unchanged']} unchanged"
                + (f", {len(r['refused'])} refused" if r["refused"] else "") + (f", {len(r['cannot'])} the API cannot carry" if r.get("cannot") else ""))
    return f"  {k:10s} {r['differ']} differ, {r['only_window']} only in the window, {r['only_file']} only in the file, {r['same']} same"


def run(board: Path, socket: str, save: bool = False, work: Path | None = None, say=print,
        force: bool = False, take_window: bool = False) -> int:
    """`pcb live`. `work` is where the kept file, the window copy and the baseline go (cli: build/pcb)."""
    import json
    board = Path(board)
    if board.suffix.lower() != ".kicad_pcb" or not board.is_file():
        say(f"pcb live is for a KiCad board; {board} is not one")
        return 2
    work = work or board.parent / "build" / "pcb"
    keep = work / "live" / board.name
    keep.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(board, keep)                                  # the file as it was, for the comparison
    have, other = file_items(board)
    say(f"board:   {board.name}: " + ", ".join(f"{len(have[k])} {k}" for k in KINDS if have[k]))
    door = Door(socket, board)
    modified = door.b.is_document_modified()
    wtext = window_text(door)
    wdoc = sx.parse(wtext)[0]
    got, _ = read_items(wdoc)
    say(f"editor:  {socket} has {door.b.name} open, {'with unsaved changes' if modified else 'saved'}; "
        + ", ".join(f"{len(got[k])} {k}" for k in KINDS if got[k]))
    diffs = diff_all(have, got)
    base_path = _synced(work, board)
    base = read_items(sx.parse(base_path.read_text(encoding="utf-8"))[0])[0] if base_path.is_file() else None
    edits = live_edits(diffs, base, modified)
    if edits and not force:
        if take_window:
            counts = take(board, have, diffs, edits)
            n = sum(sum(v.values()) for v in counts.values())
            say(f"taken:   {n} items the window changed are written into {board.name} first (--take-window)")
            for k, f, g in edits[:40]:
                say(f"  {_edit_line(k, f, g)}")
            have, other = file_items(board)
            diffs = diff_all(have, got)
        else:
            why = ("the window has unsaved changes and no record of what pcb live last left there"
                   if base is None else "the window changed these since pcb live last left it")
            say(f"stopped: {len(edits)} items in the window differ from {board.name} and {why}; nothing pushed")
            for k, f, g in edits[:60]:
                say(f"  {_edit_line(k, f, g)}")
            if len(edits) > 60:
                say(f"  ... {len(edits) - 60} more")
            say(f"next:    pcb pull --live {board} --write takes them into the file; pcb live {board} --take-window takes "
                f"these and pushes the rest; --force overwrites them")
            return 1
    from collections import Counter
    for h, n in sorted(Counter(other).items()):
        say(f"not carried: {n} {h} (no kind for it here)")
    pushed = push(door, diffs, say)
    total = sum(p["created"] + p["deleted"] + p["updated"] for p in pushed.values())
    rc = 0
    if not total and not any(p["refused"] for p in pushed.values()):
        n = sum(len(p["cannot"]) for p in pushed.values())
        say("pushed:  nothing; the window already matches the file in every kind carried"
            + (f", but for {n} the API cannot carry" if n else ""))
    else:
        say(f"pushed:  one commit, `pcb live`: Edit > Undo there takes it all back")
        fl = pushed["footprint"].get("flipped")
        if fl:
            say(f"flipped: {' '.join(fl)} (KiCad's own flip inside the commit)")
    rep = _report(diffs, pushed)
    for k in KINDS:
        if have[k] or got[k]:
            say(_count_line(k, rep[k]))
        for r in rep[k]["refused"]:
            rc = 1
            say(f"refused: {r}")
        for r in rep[k]["cannot"]:
            say(f"cannot:  {r}")
    zones = door.b.get_zones()
    if zones and total:
        t = time.time()
        door.b.refill_zones()
        say(f"refill:  {len(zones)} zones, {time.time() - t:.1f} s; the fill is KiCad's")
    after_text = window_text(door)
    after = read_items(sx.parse(after_text)[0])[0]
    base_path.parent.mkdir(parents=True, exist_ok=True)
    base_path.write_text(after_text, encoding="utf-8")
    left = diff_all(have, after)
    bad = [(k, f, g, x) for k, dk in left.items() for f, g, x in dk.changed] + \
          [(k, f, None, []) for k, dk in left.items() for f in dk.only_file] + \
          [(k, None, g, []) for k, dk in left.items() for g in dk.only_window]
    known = [t for t in bad if cannot(t[0], t[1], t[2])]
    bad = [t for t in bad if not cannot(t[0], t[1], t[2])]
    if bad:
        rc = 1
        say(f"differs: {len(bad)} items still differ between the file and the window after the commit")
        for k, f, g, x in bad[:40]:
            if f is not None and g is not None:
                say(f"  {label(f)}: {change_words(f, g, x)}")
            else:
                say(f"  {label(f or g)}: only in the {'file' if g is None else 'window'}")
    else:
        say("same:    the window matches the file in every kind carried" + (", read back after the commit" if total else "")
            + (f", but for the {len(known)} the API cannot carry (cannot: above)" if known else ""))
    if save:
        door.b.save()
        held = board
        say(f"saved:   {board} by KiCad, in the 11 format (10.0.6 does not open it)")
        base_path.write_text(after_text, encoding="utf-8")
    else:
        held = work / f"{board.stem}.window{board.suffix}"
        held.write_text(after_text, encoding="utf-8")
        if door.b.is_document_modified():
            say(f"window:  holds it unsaved; a copy at {held}; Cmd+S there or `pcb live --save` writes {board.name} (the 11 format)")
        else:
            say(f"window:  saved, nothing changed there; a copy at {held}")
    for what, why in NOT_CARRIED:
        say(f"not carried: {what}: {why}")
    js = work / "live" / f"{board.stem}.live.json"
    js.write_text(json.dumps({"board": str(board), "socket": socket, "window_modified_before": modified, "pushed": rep,
                              "differs_after": len(bad), "saved": save, "rc": rc,
                              "not_carried": [{"what": a, "why": b} for a, b in NOT_CARRIED]}, indent=1) + "\n")
    say(f"json:    {js}")
    say(f"kept:    {keep} (the file before this run)")
    if not save:
        say(f"next:    look; edit in the window, then pcb pull --live {board} says what changed; Edit > Undo there, {board.name} is untouched")
    return rc


def pull_live(board: Path, socket: str, say=print, write: bool = False, work: Path | None = None) -> int:
    """`pcb pull --live [--write]`: the window against the file, every kind; with --write the window's items into the file."""
    import json
    board = Path(board)
    if board.suffix.lower() != ".kicad_pcb" or not board.is_file():
        say(f"pcb pull --live is for a KiCad board; {board} is not one")
        return 2
    work = work or board.parent / "build" / "pcb"
    have, _ = file_items(board)
    door = Door(socket, board, verb="pcb pull --live")
    modified = door.b.is_document_modified()
    wtext = window_text(door)
    wdoc = sx.parse(wtext)[0]
    got, _ = read_items(wdoc)
    say(f"editor:  {socket} has {door.b.name} open, {'with unsaved changes' if modified else 'saved'}, read as it stands")
    diffs = diff_all(have, got)
    lines = []
    fd = diffs["footprint"]
    moved = [(f, g) for f, g, _x in fd.changed]
    if moved:
        say(f"moved:   {len(moved)} footprints differ from the file (x,y mm in KiCad's frame, degrees, side)")
        for f, g in moved:
            fp = (f.desc["at"][0] / MM, f.desc["at"][1] / MM, f.desc["rot"], f.desc["side"])
            gp = (g.desc["at"][0] / MM, g.desc["at"][1] / MM, g.desc["rot"], g.desc["side"])
            say(f"  {f.key}: {fmt(fp)} -> {fmt(gp)}")
    else:
        say("moved:   none; every footprint is where the file has it")
    for f in fd.only_file:
        say(f"missing: {f.key} is in the file and not in the editor")
    for g in fd.only_window:
        say(f"missing: {g.key} is in the editor and not in the file")
    for k in KINDS[1:]:
        dk = diffs[k]
        for f, g, x in dk.changed:
            lines.append(f"{label(f)}: {change_words(f, g, x)}")
        for g in dk.only_window:
            lines.append(f"{label(g)}: only in the window")
        for f in dk.only_file:
            lines.append(f"{label(f)}: only in the file")
    if lines:
        say(f"differs: {len(lines)} items besides footprints differ, the window's value first")
        for l in lines[:200]:
            say(f"  {l}")
        if len(lines) > 200:
            say(f"  ... {len(lines) - 200} more")
    else:
        say("differs: nothing besides footprints; copper, zones, outline, graphics, text and groups agree")
    rep = _report(diffs, None)
    say("counts:")
    for k in KINDS:
        if have[k] or got[k]:
            say(_count_line(k, rep[k]))
    _say_selection(door, say)
    any_diff = not all(d.empty() for d in diffs.values())
    js = work / "live" / f"{board.stem}.pull.json"
    js.parent.mkdir(parents=True, exist_ok=True)
    js.write_text(json.dumps({"board": str(board), "socket": socket, "window_modified": modified, "counts": rep,
                              "lines": [f"{f.key}: moved" for f, _ in moved] + lines, "written": write and any_diff}, indent=1) + "\n")
    say(f"json:    {js}")
    base_path = _synced(work, board)
    base = read_items(sx.parse(base_path.read_text(encoding="utf-8"))[0])[0] if base_path.is_file() else None
    edits = live_edits(diffs, base, modified)
    ndiff = sum(len(d.changed) + len(d.only_file) + len(d.only_window) for d in diffs.values())
    if any_diff:
        say(f"edits:   {len(edits)} of the {ndiff} differences were made in the window "
            + ("(against what pcb live last left there)" if base is not None else
               "(no record of what pcb live left there and unsaved changes: every difference counts)" if modified else
               "(the window is saved: none)")
            + (f"; the other {ndiff - len(edits)} came from the file, pcb live pushes them" if ndiff - len(edits) else ""))
    if write and edits:
        before = work / "live" / f"{board.stem}.before-pull{board.suffix}"
        shutil.copy2(board, before)
        counts = take(board, have, diffs, edits)
        say("written: " + ", ".join(f"{k} {v['replaced']} replaced {v['added']} added {v['removed']} removed"
                                    for k, v in counts.items() if sum(v.values())))
        say(f"         into {board.name} by the house writer, its own version line kept (not KiCad's save)")
        again = diff_all(file_items(board)[0], got)
        left = live_edits(again, base, modified) if base is not None else []
        rest = sum(len(d.changed) + len(d.only_file) + len(d.only_window) for d in again.values())
        say("same:    the file now holds every edit made in the window" if not left
            else f"differs: {len(left)} window edits still differ after the write")
        if rest:
            say(f"left:    {rest} differences from the file's side; pcb live {board} pushes them")
        _synced(work, board).write_text(wtext, encoding="utf-8")
        say(f"undo:    cp {before} {board}")
        return 0 if not left else 1
    if write:
        say("written: nothing; the window holds no edit the file lacks" + ("" if not any_diff else f" (pcb live {board} pushes the file's)"))
        return 0
    say("nothing written: the file is the source of truth")
    if any_diff:
        nxt = f"next:    pcb pull --live {board} --write takes the window's items into the file in its own format"
        if moved:
            nxt += f"; or pcb put {board} \"" + "; ".join(
                put_line(g.key, (g.desc['at'][0] / MM, g.desc['at'][1] / MM, g.desc['rot'], g.desc['side'])) for _f, g in moved) + "\" for the poses alone"
        say(nxt)
    return 0


def _say_selection(door: Door, say) -> None:
    sel = door.selection()
    if sel is None:
        say("selected: nothing to read headless; the selection is the window's")
    elif not sel:
        say("selected: nothing")
    else:
        say(f"selected: {len(sel)} items: " + "; ".join(sel))


def highlight(board: Path, nets: list[str], socket: str, say=print) -> int:
    """`pcb highlight`: the named nets lit in the open editor, the rest dimmed; none clears it.
    KiCad's own cross-probe message, so an open schematic editor on the same project lights them too."""
    board = Path(board)
    door = Door(socket, board, verb="pcb highlight")
    from kipy.proto.common.commands import cross_probe_commands_pb2 as cp
    have = {n.name for n in door.b.get_nets()}
    missing = [n for n in nets if n not in have]
    if missing:
        near = sorted(h for h in have if any(m.lower().strip("/") in h.lower() for m in missing))[:12]
        raise SystemExit(f"pcb highlight: no net {', '.join(missing)} on {board.name}" + (f"; near: {', '.join(near)}" if near else ""))
    msg = cp.HighlightNets()
    msg.net_name.extend(nets)
    r = door.k._client.send(msg, cp.HighlightNetsResponse)
    if r.status != cp.CPS_OK:
        raise SystemExit(f"pcb highlight: KiCad said {cp.CrossProbeStatus.Name(r.status)} {r.message}")
    pads = {}
    for f in door.b.get_footprints():
        for pad in f.definition.pads:
            if pad.net.name in nets:
                pads.setdefault(pad.net.name, []).append(f"{f.reference_field.text.value}.{pad.number}")
    if not nets:
        say("highlight: cleared")
    for n in nets:
        say(f"highlight: {n}  {' '.join(sorted(pads.get(n, [])))}")
    say(f"next: pcb highlight {board} NET...  (no nets clears)")
    return 0


def select(board: Path, items: list[str], socket: str, say=print) -> int:
    """`pcb select`: the named pads and vias selected in the open editor, alone, so a pin can be
    pointed at without lighting its whole net. ITEM is REF.PAD (a pad), REF (a footprint) or
    via:NET (every via on that net); none clears the selection."""
    board = Path(board)
    door = Door(socket, board, verb="pcb select")
    fps = door.items()
    want, said = [], []
    pads = None
    for it in items:
        if it.startswith("via:"):
            net = it[4:]
            vs = [v for v in door.b.get_vias() if v.net.name == net]
            if not vs:
                raise SystemExit(f"pcb select: no via on net {net}")
            want += vs
            said += [f"via {net} at ({v.position.x / 1e6:.2f}, {v.position.y / 1e6:.2f})" for v in vs]
        elif "." in it:
            ref, num = it.rsplit(".", 1)
            if ref not in fps:
                raise SystemExit(f"pcb select: no footprint {ref}")
            if pads is None:
                pads = door.b.get_pads()
            fid = fps[ref].id.value
            hit = [p for p in pads if p.number == num and getattr(p, "parent", None) is not None and p.parent.value == fid]
            if not hit:
                raise SystemExit(f"pcb select: {ref} has no pad {num}")
            want += hit
            said += [f"{ref}.{num} ({hit[0].net.name or 'no net'})"]
        else:
            if it not in fps:
                raise SystemExit(f"pcb select: no footprint {it}")
            want.append(fps[it])
            said.append(it)
    door.b.clear_selection()
    if want:
        door.b.add_to_selection(want)
    say("select: " + ("; ".join(said) if said else "cleared"))
    say(f"next: pcb select {board} ITEM...  (no items clears)")
    return 0


def selected(board: Path, socket: str, say=print) -> int:
    """`pcb selected`: what the editor has selected, alone."""
    board = Path(board)
    door = Door(socket, board, verb="pcb selected")
    _say_selection(door, say)
    return 0

