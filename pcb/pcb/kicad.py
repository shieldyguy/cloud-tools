# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A KiCad board from a reviewed KiCad sheet: `pcb seed NAME.kicad_sch`.

The board is written here, not by KiCad's Update PCB, from two things
KiCad itself vouches for: the netlist kicad-cli exports from the sheet
(refs, footprints, nets, the sheet path of every symbol) and the
footprints `sch build` wrote beside the sheet. Every part lands at its
sheet position scaled by 1/4, in
a group per block, inside a placeholder outline; KiCad's DRC with
schematic parity is then the check that the board is the sheet, and
`kicad-cli pcb render` the look. Form copied from boards KiCad 10
writes; the file is mm, Y down, footprint rotation counter-clockwise.
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import uuid as _uuid
from dataclasses import dataclass, field
from pathlib import Path

from lcsc2kicad import sx
from lcsc2kicad.sx import Str, dump
from . import units as U
from .nm import xy as nm_xy
from sch.kicad_cli import env as _sch_env    # KiCad's settings folder, never the user's


def parts_cache():
    """lib/parts_cache.py, loaded by file path once: where the parts repo,
    its part folders and its KiCad library (kicad_dir(), what PARTS_LIB names)
    are on this machine, and board_models(). None outside a tools checkout."""
    global _PC
    if _PC is None:
        import importlib.util
        lib = Path(__file__).resolve().parents[2] / "lib" / "parts_cache.py"
        if not lib.exists():
            return None
        spec = importlib.util.spec_from_file_location("pcb_parts_cache", lib)
        _PC = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_PC)
    return _PC


_PC = None


def parts_lib() -> str:
    """What ${PARTS_LIB} means for every kicad-cli run here: $PARTS_LIB when it is
    set, else the parts repo's kicad/ (parts_cache.kicad_dir()). Never a library
    folder inside tools: since the split that folder is not the
    library, and a render resolved against it drew boards without bodies."""
    return os.environ.get("PARTS_LIB") or parts_cache().kicad_dir()


def kicad_env() -> dict[str, str]:
    """sch's kicad-cli environment (its own settings folder), with PARTS_LIB
    the shared library (parts_lib())."""
    e = _sch_env()
    e["PARTS_LIB"] = parts_lib()
    return e

VERSION = 20241229
SCALE = 0.25                 # sheet mm -> board mm
MARGIN = 12.0                # outline past the parts
ORIGIN = (25.0, 25.0)        # where the drawing's top-left lands on the page
SPOKE_GAP = 0.254            # a pour meets every pad by spokes, 10 mil gap, 10 mil spokes (
SPOKE_WIDTH = 0.254          # a through-hole pad joined solid to the top pour will not solder)
LAYERS = [(0, "F.Cu", "signal"), (2, "B.Cu", "signal"), (9, "F.Adhes", "user", "F.Adhesive"), (11, "B.Adhes", "user", "B.Adhesive"),
          (13, "F.Paste", "user"), (15, "B.Paste", "user"), (5, "F.SilkS", "user", "F.Silkscreen"), (7, "B.SilkS", "user", "B.Silkscreen"),
          (1, "F.Mask", "user"), (3, "B.Mask", "user"), (17, "Dwgs.User", "user", "User.Drawings"), (19, "Cmts.User", "user", "User.Comments"),
          (21, "Eco1.User", "user", "User.Eco1"), (23, "Eco2.User", "user", "User.Eco2"), (25, "Edge.Cuts", "user"), (27, "Margin", "user"),
          (31, "F.CrtYd", "user", "F.Courtyard"), (29, "B.CrtYd", "user", "B.Courtyard"), (35, "F.Fab", "user"), (33, "B.Fab", "user")]


# The newest file versions KiCad 10.0 reads. A file past these was saved by
# the pinned master: 10.0.6 refuses it ("upgrade to
# 10.99 or later"), so a verb on such a file runs the pinned build's cli.
TEN_FORMATS = {".kicad_pcb": 20260206, ".kicad_sch": 20260306}     # 10.0.6 saves a sheet as 20260306 and a board as 20260206 (lakespace); sch writes 20250114
_PIN_TAIL = Path("vendor") / "kicad" / "build" / "kicad" / "KiCad.app" / "Contents" / "MacOS" / "kicad-cli"
_PIN_TAIL_LINUX = Path("vendor") / "kicad-install-linux" / "kicad-gs" / "kicad-cli"     # bin/setup-kicad's install (a Linux machine, the cloud)


def braid_trees() -> list[Path]:
    """The Braid build's installed trees (kicad-gs/: kicad-cli, kicad-python,
    on a Mac KiCad Braid.app too), as the KiCad repo's install.sh and
    bin/setup-kicad lay them, in the order looked: KICAD_GS (its env.sh sets
    it) and vendor/kicad-install-linux/kicad-gs (setup-kicad's place) in this
    checkout and in ~/tools. Only trees with a kicad-cli count."""
    root = Path(__file__).resolve().parents[2]
    seen, out = set(), []
    for c in (os.environ.get("KICAD_GS"),
              root / _PIN_TAIL_LINUX.parent, Path.home() / "tools" / _PIN_TAIL_LINUX.parent):
        if c and (Path(c) / "kicad-cli").is_file() and Path(c).resolve() not in seen:
            seen.add(Path(c).resolve())
            out.append(Path(c))
    return out


BRAID_TREES = braid_trees()
# The installed Braid build first; the old source build in vendor/kicad after it.
PINNED_CLI = next((c for c in [t / "kicad-cli" for t in BRAID_TREES] +
                   [Path(__file__).resolve().parents[2] / _PIN_TAIL, Path.home() / "tools" / _PIN_TAIL] if c.is_file()),
                  Path(__file__).resolve().parents[2] / _PIN_TAIL)    # a worktree without vendor/ reads the checkout's, as live.KIPY_VENV does


def file_version(path: Path) -> int | None:
    """The (version N) a .kicad_sch or .kicad_pcb opens with, or None."""
    try:
        head = Path(path).open("rb").read(400).decode("utf-8", "replace")
    except OSError:
        return None
    m = re.search(r"\(version\s+(\d+)\)", head)
    return int(m.group(1)) if m else None


def pinned_cli() -> str | None:
    """The pinned master build's kicad-cli (KICAD11_CLI, else the installed
    Braid build's, braid_trees(), else vendor/kicad/build), when it is here."""
    for c in (os.environ.get("KICAD11_CLI"), str(PINNED_CLI)):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def house_braid() -> bool:
    """The house file format is the Braid build's (10.99), not 10.0's.
    HW_KICAD_FORMAT=braid says so; unset or 10 keeps 10.0 (the Mac today:
    a release KiCad 10 opens what a verb writes). With braid, every
    kicad-cli call runs the pinned build and a kipy script's output is not
    downgraded back to 10.0. A machine whose only KiCad is the Braid build
    (the cloud) gets braid's files either way: cli() finds nothing else."""
    return os.environ.get("HW_KICAD_FORMAT", "10").strip().lower() in ("braid", "11", "10.99")


def cli(path: Path | str | None = None) -> str | None:
    """kicad-cli: the release (KICAD_CLI, PATH, /Applications) for every
    file 10.0 reads; for a file saved by the pinned master, that build's
    own cli (KICAD11_CLI, else vendor/kicad/build) when it is here. With
    the house format braid (house_braid()), the pinned build's for all."""
    if house_braid() and pinned_cli():
        return pinned_cli()
    if path is not None:
        v = file_version(Path(path))
        limit = TEN_FORMATS.get(Path(path).suffix.lower())
        if v and limit and v > limit and pinned_cli():
            return pinned_cli()
    for c in (os.environ.get("KICAD_CLI"), shutil.which("kicad-cli")):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


@dataclass
class Comp:
    ref: str
    value: str
    footprint: str            # LIB:NAME
    tstamp: str               # the symbol's uuid on the sheet
    sheetpath: str            # "/" for the root
    lcsc: str = ""
    mpn: str = ""
    description: str = ""
    datasheet: str = ""
    fields: dict = None       # every other symbol field (Block, Label, ...): parity wants each on the footprint
    dnp: bool = False         # the symbol's DNP flag: the footprint carries (attr ... dnp), fab leaves it off
    holes: bool = False       # the symbol is in_bom no and not DNP: the footprint carries exclude_from_bom and exclude_from_pos_files


@dataclass
class Netlist:
    comps: list[Comp] = field(default_factory=list)
    nets: dict[str, list[tuple[str, str, str]]] = field(default_factory=dict)   # name -> [(ref, pin, pintype)], in KiCad's order
    pinfunction: dict[tuple[str, str], str] = field(default_factory=dict)      # (ref, pin) -> the symbol pin's name
    renamed: dict[str, str] = field(default_factory=dict)                       # KiCad's own net name -> the one the nets carry here


# pins.md's closed set of types (lib/parts_cache.TYPES) in KiCad's words.
# "power" (a charge pump's VCP) and anything outside the set map to nothing,
# and the symbol's own type stands.
_PINS_MD_TYPE = {"power_in": "power_in", "ground": "power_in", "power_out": "power_out",
                 "logic_in": "input", "digital_in": "input", "analog_in": "input",
                 "tri_level_in": "input", "quad_level_in": "input",
                 "logic_out": "output", "analog_out": "output",
                 "logic_od": "open_collector", "open_drain": "open_collector",
                 "logic_io": "bidirectional", "passive": "passive",
                 "led_anode": "passive", "led_cathode": "passive", "nc": "no_connect"}


def _pins_md_types(mpn: str) -> dict[str, str]:
    """{pin number: KiCad pin type} from the parts repo's <MPN>/pins.md, the
    table written from the datasheet; {} when the part has none."""
    if not mpn:
        return {}
    pc = parts_cache()
    if pc is None:
        return {}
    path = pc.cached(mpn)
    if not os.path.isfile(os.path.join(path, "pins.md")):
        return {}
    out = {}
    for row in pc.load(path)["rows"]:
        kt = _PINS_MD_TYPE.get(row["type"])
        if kt:
            for n in row["pins"]:
                out[str(n)] = kt
    return out


def pad_types(nl: Netlist) -> tuple[dict[tuple[str, str], str], dict[str, int]]:
    """{(ref, pin): pintype} for every pad on a net, the way KiCad writes
    it on the pad ("power_in", "input+no_connect"). The part's pins.md,
    when it has one, gives the type; the symbol's type (the netlist's)
    stands for a pin it does not cover. Filed symbols type most pins
    unspecified, which KiCad reads as passive, and anything that traces
    power follows power_in and power_out. Also returns the count by source."""
    by_mpn: dict[str, dict[str, str]] = {}
    mpn_of = {c.ref: c.mpn for c in nl.comps}
    out: dict[tuple[str, str], str] = {}
    counts = {"pins.md": 0, "symbol": 0}
    for nodes in nl.nets.values():
        for ref, pin, pt in nodes:
            mpn = mpn_of.get(ref, "")
            if mpn not in by_mpn:
                by_mpn[mpn] = _pins_md_types(mpn)
            base, plus, rest = pt.partition("+")
            md = by_mpn[mpn].get(pin)
            if md and md != "no_connect":
                out[(ref, pin)] = md + plus + rest
                counts["pins.md"] += 1
            else:
                out[(ref, pin)] = pt
                counts["symbol"] += 1
    return out, counts


# kicad-cli's netlist by the sheet's bytes: seed and update ask about the same
# sheet over and over in one process, a whole KiCad each time
_NETLISTS: dict[tuple[str, str], str] = {}


def netlist(sheet: Path) -> Netlist:
    """What KiCad says the sheet is. kicad-cli's export when it is here;
    sch's own geometry reader otherwise (then the uuids come from the
    sheet file directly)."""
    exe = cli(sheet)
    nl = Netlist()
    if exe:
        import hashlib
        key = (sheet.name, hashlib.sha256(sheet.read_bytes()).hexdigest())
        text = _NETLISTS.get(key)
        if text is None:
            with tempfile.TemporaryDirectory(prefix="pcb-net-") as tmp:
                out = Path(tmp) / "sheet.net"
                subprocess.run([exe, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), sheet.name], cwd=str(sheet.parent), capture_output=True, text=True, timeout=300, env=kicad_env())
                if not out.exists():
                    raise SystemExit(f"kicad-cli could not export a netlist from {sheet.name}")
                text = out.read_text(encoding="utf-8")
            _NETLISTS[key] = text
        doc = sx.parse(text)[0]
        for c in sx.get(doc, "components") or []:
            if not (isinstance(c, list) and c and c[0] == "comp"):
                continue
            g = lambda h: str(sx.get(c, h)[1]) if sx.get(c, h) and len(sx.get(c, h)) > 1 else ""
            props = {str(sx.get(p, "name")[1]): str(sx.get(p, "value")[1]) if sx.get(p, "value") and len(sx.get(p, "value")) > 1 else ""
                     for p in sx.find(c, "property") if sx.get(p, "name")}
            sp = sx.get(c, "sheetpath")
            # (field (name "Block") "OSC"): the value is the first atom after the name
            fields = {str(sx.get(f, "name")[1]): next((str(x) for x in f[1:] if not isinstance(x, list)), "")
                      for f in sx.find(c, "field") if sx.get(f, "name")}
            extra = {k: v for k, v in fields.items() if k not in ("Reference", "Value", "Footprint", "Datasheet", "Description", "LCSC", "MPN")}
            extra.update({k: "" for k in ("LCSC", "MPN") if k in fields and not props.get(k)})   # on the symbol, empty: parity still wants it
            nl.comps.append(Comp(g("ref"), g("value"), g("footprint"), g("tstamps"),
                                 str(sx.get(sp, "tstamps")[1]) if sp and sx.get(sp, "tstamps") else "/", props.get("LCSC", ""), props.get("MPN", ""),
                                 g("description"), fields.get("Datasheet", ""), extra, "dnp" in props,
                                 "exclude_from_bom" in props and "dnp" not in props))
        for n in sx.get(doc, "nets") or []:
            if not (isinstance(n, list) and n and n[0] == "net"):
                continue
            name = str(sx.get(n, "name")[1])
            nodes = [(str(sx.get(d, "ref")[1]), str(sx.get(d, "pin")[1]), str(sx.get(d, "pintype")[1]) if sx.get(d, "pintype") else "passive")
                     for d in sx.find(n, "node")]
            for d in sx.find(n, "node"):
                pf = sx.get(d, "pinfunction")
                if pf and len(pf) > 1:
                    ref, pin, fn = str(sx.get(d, "ref")[1]), str(sx.get(d, "pin")[1]), str(pf[1])
                    # the netlist writes a pin's name with its number on the end
                    # (VM_11); the pad carries the symbol pin's own name (VM)
                    if fn.endswith("_" + pin) and len(fn) > len(pin) + 1:
                        fn = fn[:-len(pin) - 1]
                    nl.pinfunction[(ref, pin)] = fn
            nodes = [d for d in nodes if not d[0].startswith("#")]
            if nodes:
                nl.nets[name] = nodes                       # KiCad's own spelling ("/TRI" for a local label): parity compares names
        _name_nets(sheet, nl)
        return nl
    from sch import kicad_in                                        # no kicad-cli: sch's geometry reader
    c = kicad_in.contents(sheet)
    view = kicad_in.SheetView(sheet)
    doc = sx.parse(sheet.read_text(encoding="utf-8"))[0]
    uuids = {}
    for node in sx.find(doc, "symbol", "lib_id"):
        props = {str(p[1]): str(p[2]) for p in sx.find(node, "property") if len(p) > 2}
        uuids[props.get("Reference", "")] = str(sx.get(node, "uuid")[1]) if sx.get(node, "uuid") else ""
    for sy in c.symbols:
        extra = {k: v for k, v in sy.props.items() if k not in ("Reference", "Value", "Footprint", "Datasheet", "Description", "LCSC", "MPN")}
        nl.comps.append(Comp(sy.ref, "" if "Value" in sy.hidden else sy.props.get("Value", ""), sy.props.get("Footprint", ""), uuids.get(sy.ref, ""), "/",
                             sy.props.get("LCSC", ""), sy.props.get("MPN", ""), sy.props.get("Description", ""), sy.props.get("Datasheet", ""), extra))
    for name, pins, _power in view.nets():          # (name, pins, power); only a machine
        nl.nets[name] = [(r, p, "passive") for r, p in pins]    # with no kicad-cli comes here, so the
                                                                # unpack went wrong unnoticed
    _name_nets(sheet, nl)
    return nl


AUTO_NET = ("Net-(", "unconnected-(")


def _circuit_nets(sheet: Path) -> list | None:
    """The design's circuit nets as [(name, ["REF.PIN", ...])], pins by
    number and a split part's units under its board ref (U1A.4 is U1.4), as
    sch reads them; None when the sheet has no design around it. A pin named
    by function (D3.K) needs the parts library to number it; without it the
    file's own spelling stands and the board's pin name may still match."""
    try:
        from sch.project import project, circuit_of
        from sch import circuit as cf
        pj = project(sheet)
        c = pj.circuit
        if not c.exists():
            c = circuit_of(Path(pj.root))
        if not (c and c.exists()):
            return None
    except (SystemExit, ImportError, OSError, ValueError):
        return None
    try:
        from sch.cli import _fetch
        circ = cf.load(c, _fetch)
        return [(n.name, [f"{circ.parts[r].base_ref if r in circ.parts and circ.parts[r].unit else r}.{num}" for r, num in n.pins])
                for n in circ.nets]
    except (SystemExit, Exception):           # a part the library has not filed: the file as written
        try:
            return cf.parse(c).nets
        except (SystemExit, OSError, ValueError):
            return None


def _circuit_labels(sheet: Path) -> dict[str, str]:
    """text -> net from the circuit file's `label NET TEXT` lines: the
    sheet's label reads TEXT, the board carries NET."""
    try:
        from sch.project import project, circuit_of
        from sch import circuit as cf
        pj = project(sheet)
        c = pj.circuit if pj.circuit.exists() else circuit_of(Path(pj.root))
        return {t: n for n, t in cf.parse(c).labels.items() if t != n} if c and c.exists() else {}
    except (SystemExit, ImportError, OSError, ValueError):
        return {}


def _name_nets(sheet: Path, nl: Netlist) -> None:
    """The circuit's names on the nets KiCad had to name itself. The sheet
    labels only the nets it flags; every other net comes out of kicad-cli as
    Net-(C3-Pad1), and the board, the router and every report after it then call
    the svf's band-pass output that. A net whose pins the circuit
    file puts on one net takes that net's name. A part's pin on no net
    whose footprint has the pad twice (a pot's two frame lugs, both pad 4)
    is one pin that KiCad 10 wants joined, and a router skips every
    unconnected-* net: it takes the name REF-PadN, so the router joins it.
    nl.renamed keeps the map; drc reads it to judge parity. A label the
    circuit file says reads other than its net (`label SVF_LP LP`, a
    pasted block's own text) gives the board the net's name."""
    said = _circuit_nets(sheet)
    refs = {c.ref for c in nl.comps}
    pins_on = {(r, p) for nodes in nl.nets.values() for r, p, _ in nodes}
    by_fn = {(ref, fn.lower().replace(" ", "").replace("_", "")): pin for (ref, pin), fn in nl.pinfunction.items()}
    circ: dict[tuple[str, str], str] = {}
    for cname, pins in (said or []):
        for q in pins:
            ref, _, pin = q.partition(".")
            if ref not in refs and ref[:-1] in refs:          # a unit, U1A: the board's U1
                ref = ref[:-1]
            if (ref, pin) not in pins_on:
                pin = by_fn.get((ref, pin.lower().replace(" ", "").replace("_", "")), pin)
            circ[(ref, pin)] = cname
    taken = set(nl.nets)
    fp_of = {c.ref: c.footprint for c in nl.comps}
    new: dict[str, str] = {}
    for name, nodes in nl.nets.items():
        if not name.startswith(AUTO_NET):
            continue
        names = {circ.get((r, p)) for r, p, _ in nodes} - {None}
        if len(names) == 1:
            to = names.pop()
        elif (not names and name.startswith("unconnected-(") and len(nodes) == 1
              and _pad_count(sheet, fp_of.get(nodes[0][0], ""), nodes[0][1]) > 1):
            to = f"{nodes[0][0]}-Pad{nodes[0][1]}"
        else:
            continue
        if to not in taken:
            new[name] = to
            taken.add(to)
    labels = _circuit_labels(sheet)
    for name in nl.nets:
        to = labels.get(name.lstrip("/")) if not name.startswith(AUTO_NET) else None
        if to and to not in taken:
            new[name] = to
            taken.add(to)
    if new:
        nl.nets = {new.get(n, n): nodes for n, nodes in nl.nets.items()}
        nl.renamed = new


def _pad_count(sheet: Path, footprint: str, number: str) -> int:
    """How many pads of `footprint` (LIB:NAME, from the libraries beside the
    sheet) carry the number; 0 when it cannot be read."""
    if not footprint:
        return 0
    try:
        fp = _footprint_node(sheet, footprint)
    except (SystemExit, OSError, ValueError, KeyError):
        return 0
    return sum(1 for n in (fp or []) if isinstance(n, list) and n and n[0] == "pad" and len(n) > 1 and str(n[1]) == number)


def _uuids(node, out: set | None = None) -> set:
    """Every uuid written anywhere under `node`."""
    out = set() if out is None else out
    if isinstance(node, list):
        if len(node) > 1 and node[0] in ("uuid", "tstamp") and not isinstance(node[1], list):
            out.add(str(node[1]))
        for n in node:
            if isinstance(n, list):
                _uuids(n, out)
    return out


class _Ids:
    """Fresh uuids from a seed, so a verb run twice on one input writes the
    same file. Given the board `doc`, never one the board already has: a
    seed taken from the board's length dealt a uuid again in a later run,
    two tracks shared it, and cleanup's drop of one took its twin, a net's
    only run (a7d5ea3a, svf)."""

    def __init__(self, seed: str, doc: list | None = None):
        self.rng = random.Random(seed)
        self.taken = _uuids(doc) if doc is not None else set()

    def __call__(self) -> Str:
        while True:
            u = str(_uuid.UUID(int=self.rng.getrandbits(128), version=4))
            if u not in self.taken:
                self.taken.add(u)
                return Str(u)


def _same_pads(fp: list, lib_fp: list, tol: float = 0.01) -> bool:
    """Two footprints with the same land, pad by pad in the footprint's own
    frame within `tol` mm: number, type, shape, place, size, the pad's angle
    less the footprint's turn, drill and slot orientation, layers, corner
    ratio and custom shape (pcb/fpgeom.py). Number, place and size alone
    took an RK09 whose lug slots had turned 90 degrees for the same land and
    rebuilt it from the library unasked (drift report R4a)."""
    from . import fpgeom
    try:
        return fpgeom.same_pads(fp, lib_fp, tol)
    except ValueError:
        return False


def _windowed(fp: list) -> dict[str, list]:
    """{pad number: the window nodes on it} of the pads `pcb thermal` cut into paste windows
    (paste_windows): a numbered copper pad off its paste layer with unnumbered paste-only pads on it.
    {} for a footprint as the library draws it."""
    wins = [n for n in fp if isinstance(n, list) and len(n) > 3 and n[0] == "pad" and str(n[1]) == "" and _paste_only(n)]
    if not wins:
        return {}
    T = _fp_frame(fp)
    out: dict[str, list] = {}
    for pad in (n for n in fp if isinstance(n, list) and len(n) > 3 and n[0] == "pad" and str(n[1]) != ""
                and not _paste_only(n) and not any(l.endswith(".Paste") for l in _layer_names(n))):
        to_pad, _to_fp, (w, h), _a = _pad_frame(fp, pad)
        mine = [wn for wn in wins if _on(to_pad, w, h, [T(*(sx.floats(wn, "at", 2) or (0.0, 0.0)))])]
        if mine:
            out.setdefault(str(pad[1]), []).extend(mine)
    return out


def _stencil_off(fp: list, lib_fp: list) -> tuple[list, list]:
    """The board's footprint and the library's with the paste left out of the pads `pcb thermal`
    windowed, so the land is compared and the tool's own stencil cut is not taken for a redraw (Tally,
    12/18: "U1: PARTS:CH32X035G8U6 was redrawn in the library (its pads moved)" offered --swap, which put
    the paste back over four open vias). On those pads the board's windows come out, and the library's
    paste layer and the paste-only pads it draws on them; every other pad is compared as it is. Copies:
    neither node is changed."""
    win = _windowed(fp)
    if not win:
        return fp, lib_fp
    drop = {id(n) for ns in win.values() for n in ns}
    board = [n for n in fp if id(n) not in drop]
    shapes = _paste_shapes(lib_fp)
    lib_pads = [n for n in lib_fp if isinstance(n, list) and len(n) > 3 and n[0] == "pad" and str(n[1]) in win and not _paste_only(n)]
    gone = set()
    for pad in lib_pads:
        to_pad, _to_fp, (w, h), _a = _pad_frame(lib_fp, pad)
        gone |= {id(n) for n, _l, poly in shapes if n[0] == "pad" and _on(to_pad, w, h, poly)}
    lib = []
    for n in lib_fp:
        if id(n) in gone:
            continue
        if any(n is q for q in lib_pads):
            n = [["layers", *[Str(l) for l in _layer_names(n) if not l.endswith(".Paste")]]
                 if isinstance(q, list) and q and q[0] == "layers" else q for q in n]
        lib.append(n)
    return board, lib


def _same_model(fp: list, lib_fp: list, tol: float = 0.001) -> bool:
    """The same 3D model: path, offset and rotation, within `tol` mm/deg."""
    def model(node):
        m = sx.get(node, "model")
        if m is None:
            return None
        nums = lambda key: (sx.floats(sx.get(m, key) or [], "xyz") or [0.0, 0.0, 0.0]) if sx.get(m, key) else [0.0, 0.0, 0.0]
        return str(m[1]), nums("offset"), nums("rotate")
    a, b = model(fp), model(lib_fp)
    if a is None or b is None:
        return a is None and b is None
    return a[0] == b[0] and all(abs(u - v) <= tol for u, v in zip(a[1] + a[2], b[1] + b[2]))


def _same_attrs(fp: list, lib_fp: list) -> bool:
    """The same footprint attributes: its (attr ...) and whether duplicate
    pad numbers are one piece of metal (an RK09's two frame lugs, both "4",
    Micro J). An absent jumper flag is KiCad's default, no."""
    def attrs(node):
        a = sx.get(node, "attr")
        if a is not None:
            a = [v for v in a if str(v) not in OFF_FAB]     # the sheet's DNP and in_bom, not the library's: update sets them
        j = sx.get(node, "duplicate_pad_numbers_are_jumpers")
        return (tuple(str(v) for v in a[1:]) if a else (), str(j[1]) if j else "no")
    return attrs(fp) == attrs(lib_fp)


def fp_table_rows(folder: Path) -> dict[str, str]:
    """{nickname: uri} from the fp-lib-table in `folder`, {} without one."""
    table = Path(folder) / "fp-lib-table"
    if not table.is_file():
        return {}
    return {m.group(1): m.group(2) for m in re.finditer(r'\(lib\s*\(name\s*"([^"]+)"\)\s*\(type\s*"[^"]*"\)\s*\(uri\s*"([^"]+)"\)',
                                                         table.read_text(encoding="utf-8"))}


def _expand(uri: str, folder: Path) -> Path:
    """A library uri as KiCad expands it here: ${KIPRJMOD} the project folder, ${PARTS_LIB} parts_lib()."""
    def var(m):
        name = m.group(1)
        return str(folder) if name == "KIPRJMOD" else parts_lib() if name == "PARTS_LIB" else os.environ.get(name, m.group(0))
    return Path(re.sub(r"\$\{([A-Za-z0-9_]+)\}", var, uri))


def _footprint_node(pretty_dir: Path, footprint: str) -> list:
    """LIB:NAME as KiCad finds it for the sheet: the project's fp-lib-table
    row for LIB first (a packaged design's PARTS row is ${KIPRJMOD}/PARTS.pretty,
    a repointed one's ${PARTS_LIB}/PARTS.pretty); with no row, a LIB.pretty beside
    the sheet (a design from before the split, as built); then the shared
    library, ${PARTS_LIB}/PARTS.pretty (the parts repo's kicad/)."""
    lib, _, name = footprint.partition(":")
    folder = Path(pretty_dir).parent
    rows = fp_table_rows(folder)
    tried = []
    if lib in rows:
        tried.append(_expand(rows[lib], folder) / f"{name}.kicad_mod")
    else:
        tried.append(folder / f"{lib}.pretty" / f"{name}.kicad_mod")
    tried.append(Path(parts_lib()) / f"{lib}.pretty" / f"{name}.kicad_mod")
    for path in tried:
        if path.exists():
            return sx.parse(path.read_text(encoding="utf-8"))[0]
    tried = list(dict.fromkeys(tried))
    raise SystemExit(f"footprint {footprint} not found at {' or '.join(map(str, tried))}; "
                     "`parts library add` files it in the shared library (${PARTS_LIB}/PARTS.pretty)")


def _units_in(pos: dict) -> dict[str, list[tuple[str, str]]]:
    """base ref -> [(suffix, ref)] for the split parts a layout places,
    by the one rule for what a unit refdes looks like (lib/units.py)."""
    import importlib.util
    here = Path(__file__).resolve()
    src = next((p for p in (here.parents[2] / "lib" / "units.py",
                            Path(os.path.expanduser("~/tools/lib/units.py"))) if p.is_file()), None)
    if src is None:
        return {}
    spec = importlib.util.spec_from_file_location("pcb_units", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out: dict[str, list[tuple[str, str]]] = {}
    for r in pos:
        base, suffix = mod.split_ref(r)
        if suffix:
            out.setdefault(base, []).append((suffix, r))
    return out


def _ident(c: Comp, ids) -> list[list]:
    """The part's identity as hidden F.Fab properties on the instance,
    the way KiCad's Update PCB copies symbol fields: LCSC, MPN and every
    other field the sheet carries, empty or not, since the parity check
    wants each one; Block and Label go on even when empty."""
    stamp = [("LCSC", c.lcsc), ("MPN", c.mpn)] + sorted((k, v) for k, v in (c.fields or {}).items() if k not in ("LCSC", "MPN"))
    return [["property", Str(k), Str(v), ["at", 0, 0, 0], ["unlocked", "yes"], ["layer", Str("F.Fab")], ["hide", "yes"], ["uuid", ids()],
             ["effects", ["font", ["size", 1.27, 1.27], ["thickness", 0.15]]]] for k, v in stamp
            if v or k in ("Block", "Label") or k in (c.fields or {})]   # a symbol field left empty is still one parity counts


OFF_FAB = ("dnp", "exclude_from_bom", "exclude_from_pos_files")   # footprint attrs the sheet's symbol flags set
HOLES_ATTRS = ("exclude_from_pos_files", "exclude_from_bom")   # in the order KiCad writes them


def _set_holes(fp: list, holes: bool, keep: tuple = ()) -> bool:
    """A holes part's footprint attrs: exclude_from_bom and
    exclude_from_pos_files in its (attr ...), its through_hole or smd
    kept. holes False takes them off; exclude_from_pos_files stays when
    it is in `keep` (the library footprint's own attrs), exclude_from_bom
    follows the symbol's in_bom always, as KiCad's Update PCB does.
    Returns whether it changed."""
    a = sx.get(fp, "attr")
    if a is None:
        if not holes:
            return False
        at = next((i for i, c in enumerate(fp) if isinstance(c, list) and c and c[0] in ("pad", "fp_line", "fp_text", "model")), len(fp))
        fp.insert(at, ["attr", *HOLES_ATTRS])
        return True
    have = [str(v) for v in a[1:]]
    if holes:
        add = [k for k in HOLES_ATTRS if k not in have]
        a.extend(add)
        return bool(add)
    drop = [k for k in HOLES_ATTRS if k in have and (k == "exclude_from_bom" or k not in keep)]
    if drop:
        a[1:] = [v for v in a[1:] if str(v) not in drop]
    return bool(drop)


def _set_dnp(fp: list, dnp: bool) -> bool:
    """KiCad's DNP flag on a footprint, in its (attr ...) as Update PCB
    writes it from the symbol. Returns whether it changed."""
    a = sx.get(fp, "attr")
    if a is None:
        if not dnp:
            return False
        at = next((i for i, c in enumerate(fp) if isinstance(c, list) and c and c[0] in ("pad", "fp_line", "fp_text", "model")), len(fp))
        fp.insert(at, ["attr", "dnp"])
        return True
    have = any(str(v) == "dnp" for v in a[1:])
    if have == dnp:
        return False
    if dnp:
        a.append("dnp")
    else:
        a[1:] = [v for v in a[1:] if str(v) != "dnp"]
    return True


def _instance(sheet: Path, c: Comp, x: float, y: float, rot: float, net_id: dict, net_of: dict, pintype: dict, ids,
              pinfunction: dict | None = None) -> tuple[list, float, float, Str]:
    """One placed footprint node for the part `c` at (x, y) in the file's
    frame (mm, Y down), turned `rot` degrees: the library footprint with
    the part's identity stamped on, every pad on its net, pads and texts
    carrying the turn in their own angle, the sheet path KiCad matches
    by. Returns (node, width, height, uuid), the extent in mm. seed
    builds every footprint here and so does update."""
    node = _footprint_node(sheet, c.footprint)
    node = [n for n in node if not (isinstance(n, list) and n and n[0] in ("version", "generator", "generator_version"))]
    node[1] = Str(c.footprint)
    _set_dnp(node, bool(getattr(c, "dnp", False)))
    if getattr(c, "holes", False):
        _set_holes(node, True)
    u = ids()
    head = ["footprint", Str(c.footprint), ["layer", Str("F.Cu")], ["uuid", u], ["at", x, y, rot] if rot else ["at", x, y]]
    rest = []
    w = h = 0.0
    # the part's identity, from the symbol, onto this instance (KiCad's Update PCB does the same with symbol fields)
    last_prop = max((i for i, n in enumerate(node) if isinstance(n, list) and n and n[0] == "property"), default=None)
    if last_prop is not None:
        node[last_prop + 1:last_prop + 1] = _ident(c, ids)
    for n in node[2:]:
        if isinstance(n, list) and n and n[0] == "layer":
            continue
        if isinstance(n, list) and n and n[0] == "property" and len(n) > 2:
            if str(n[1]) == "Reference":
                n[2] = Str(c.ref)
            elif str(n[1]) == "Value":
                n[2] = Str(c.value or str(n[2]))
            elif str(n[1]) == "Description":
                n[2] = Str(c.description)
            elif str(n[1]) == "Datasheet":
                n[2] = Str(c.datasheet)
        # a placed footprint's pads and texts carry the footprint's rotation
        # in their own angle, coordinates left in the footprint's frame
        # (the demo board: a part at 90 has its pads at (5 0 90))
        if rot and isinstance(n, list) and n and n[0] in ("pad", "property", "fp_text"):
            atn = sx.get(n, "at")
            if atn is not None:
                vals = [float(v) for v in atn[1:4]] + [0.0] * (3 - len(atn[1:4]))
                atn[1:] = [vals[0], vals[1], (vals[2] + rot) % 360]
        if isinstance(n, list) and n and n[0] == "pad":
            num = str(n[1])
            net = net_of.get((c.ref, num))
            at = sx.floats(n, "at"); size = sx.floats(n, "size")
            if at and size:
                w = max(w, abs(at[0]) + size[0] / 2); h = max(h, abs(at[1]) + size[1] / 2)
            insert_at = next((i for i, cc in enumerate(n) if isinstance(cc, list) and cc and cc[0] == "uuid"), len(n))
            fn = (pinfunction or {}).get((c.ref, num))
            extra = ([["net", net_id[net], Str(net)]] if net else []) + ([["pinfunction", Str(fn)]] if fn else []) \
                + [["pintype", Str(pintype.get((c.ref, num), "passive"))]]
            n[insert_at:insert_at] = extra
        if isinstance(n, list) and n and n[0] == "fp_line":
            for k in ("start", "end"):
                q = sx.floats(n, k)
                if q:
                    w = max(w, abs(q[0])); h = max(h, abs(q[1]))
        rest.append(n)
    _restamp(rest, ids)                     # the library's own uuids, else every instance of a footprint shares its pads'
    node = head + [["path", Str(f"{c.sheetpath.rstrip('/')}/{c.tstamp}")], ["sheetname", Str("Root")], ["sheetfile", Str(sheet.name)]] + rest
    _xform_fp_zones(node, (0.0, 0.0, 0.0), (x, y, rot))
    return node, w * 2, h * 2, u


def _xform_fp_zones(fp: list, old: tuple[float, float, float], new: tuple[float, float, float]) -> None:
    """Transform any footprint-embedded (zone (polygon (pts ...))) from pose `old`
    to pose `new` in KiCad page coordinates (Y down, CCW rot deg). Only applies to
    `(at x y [rot])` footprints: KiCad 10.99 `(transform ...)` footprints keep
    their embedded zones in footprint-local coordinates."""
    if sx.get(fp, "transform") is not None and sx.get(fp, "at") is None:
        return
    if old == new:
        return
    ox, oy, od = old
    nx, ny, nd = new
    ro = math.radians(od)
    co, so = math.cos(ro), math.sin(ro)
    rn = math.radians(nd)
    cn, sn = math.cos(rn), math.sin(rn)
    for z in fp:
        if not (isinstance(z, list) and z and z[0] == "zone"):
            continue
        for ptag in ("polygon", "filled_polygon"):
            for pg in sx.find(z, ptag):
                pts = sx.get(pg, "pts")
                if not pts:
                    continue
                for q in pts[1:]:
                    if isinstance(q, list) and len(q) >= 3 and q[0] == "xy":
                        bx, by = float(q[1]) - ox, float(q[2]) - oy
                        # inverse of old rotation (x' = lx*co + ly*so, y' = -lx*so + ly*co)
                        lx = bx * co - by * so
                        ly = bx * so + by * co
                        q[1] = round(nx + lx * cn + ly * sn, 4)
                        q[2] = round(ny - lx * sn + ly * cn, 4)


def _restamp(nodes: list, ids) -> int:
    """Every (uuid ...) inside these nodes given a fresh one. A footprint
    built from the library carries the .kicad_mod's own pad, line and text
    uuids; nine SOT-23s built that way share 27 pad uuids, and KiCad's DRC
    then names the wrong part (the client headlight: a K1 coil conflict
    reported on Q5, a short between two pads of one capacitor)."""
    n = 0
    for x in nodes:
        if not isinstance(x, list) or not x:
            continue
        if x[0] == "uuid" and len(x) > 1:
            x[1] = ids(); n += 1
        else:
            n += _restamp(x, ids)
    return n


def fresh_uuids(doc: list, ids) -> int:
    """A uuid the board carries twice, inside its footprints, made unique:
    the first keeps it, each later one takes a fresh one. A footprint's own
    uuid is left alone (groups name it). Returns how many were restamped."""
    seen: set[str] = set()
    n = 0

    def walk(node):
        nonlocal n
        for x in node:
            if not isinstance(x, list) or not x:
                continue
            if x[0] == "uuid" and len(x) > 1:
                k = str(x[1])
                if k in seen:
                    x[1] = ids(); n += 1
                seen.add(str(x[1]))
            else:
                walk(x)
    for fp in doc:
        if isinstance(fp, list) and fp and fp[0] == "footprint":
            own = sx.get(fp, "uuid")
            if own is not None:
                seen.add(str(own[1]))
            walk([x for x in fp if x is not own])
    return n


def seed(sheet: Path, layout_path: Path, out: Path, islands: bool = False) -> tuple[list[dict], list[tuple[str, list[str]]], list[str]]:
    """Write NAME.kicad_pcb beside the sheet. Returns (parts placed, blocks, notes)."""
    nl = netlist(sheet)
    L = json.loads(layout_path.read_text())
    pos = {r: (v["x"], v["y"], v.get("angle", 0.0)) for r, v in L["placements"].items()}
    raw = L.get("blocks", {})
    raw = raw.items() if isinstance(raw, dict) else raw
    refs_on_sheet = {c.ref for c in nl.comps}
    # a block line names the sheet's refs, and a split part's are its units:
    # U1A and U1B are both the board's U1, once
    units_of = _units_in(pos)
    base_of = {r: b for b, us in units_of.items() for _, r in us}
    def _board(refs):
        out, seen = [], set()
        for r in refs:
            b = base_of.get(r, r)
            if b in refs_on_sheet and b not in seen:
                seen.add(b); out.append(b)
        return out
    blocks = [(name, _board(refs)) for name, refs in raw]
    if not any(refs for _, refs in blocks):
        raise SystemExit(f"{layout_path.name} has no blocks: an old build, or a circuit file without `block` lines. Rebuild the sheet with blocks; seed and tuck work by block.")
    loose = [c.ref for c in nl.comps if not any(c.ref in refs for _, refs in blocks)]
    blocks += [(r, [r]) for r in loose]
    notes: list[str] = []
    ids = _Ids(f"seed:{out.stem}")
    net_id = {name: i + 1 for i, name in enumerate(nl.nets)}
    net_of: dict[tuple[str, str], str] = {}
    pintype, typed = pad_types(nl)
    for name, nodes in nl.nets.items():
        for ref, pin, pt in nodes:
            net_of[(ref, pin)] = name
    if typed["pins.md"]:
        notes.append(f"pin types: {typed['pins.md']} pads from the parts' pins.md, {typed['symbol']} from their symbols")
    # positions: the sheet's, scaled, y turned over into KiCad's frame
    placed: list[dict] = []
    xs, ys = [], []
    for c in nl.comps:
        if c.ref not in pos and c.ref in units_of:
            # A split part is one footprint and several symbols: the sheet
            # places U1A and U1B, the netlist calls both U1. Sit it between
            # its units, turned like the first -- an average of angles means
            # nothing. Without this both duals landed on the origin, one on
            # top of the other, and DRC read it as a solder mask bridge.
            us = [pos[r] for _, r in sorted(units_of[c.ref])]
            x = sum(p[0] for p in us) / len(us)
            y = sum(p[1] for p in us) / len(us)
            ang = us[0][2]
        else:
            if c.ref not in pos:
                notes.append(f"{c.ref}: on the sheet but not in the layout; left at the origin")
            x, y, ang = pos.get(c.ref, (0.0, 0.0, 0.0))
        placed.append({"ref": c.ref, "x": x * SCALE, "y": -y * SCALE, "rot": (math.degrees(ang)) % 360, "comp": c})
        xs.append(x * SCALE); ys.append(-y * SCALE)
    dx, dy = ORIGIN[0] - min(xs, default=0), ORIGIN[1] - min(ys, default=0)
    for p in placed:
        p["x"], p["y"] = round(p["x"] + dx, 4), round(p["y"] + dy, 4)
    body: list[list] = []
    fp_uuid: dict[str, str] = {}
    extents = []
    for p in placed:
        c: Comp = p["comp"]
        if not c.footprint:
            notes.append(f"{c.ref}: no footprint on the sheet; not placed"); continue
        node, w, h, u = _instance(sheet, c, p["x"], p["y"], p["rot"], net_id, net_of, pintype, ids, nl.pinfunction)
        fp_uuid[c.ref] = u
        extents.append((p["x"], p["y"], w, h))
        p["w"], p["h"] = w, h
        body.append(node)
    over = sum(1 for i, a in enumerate(extents) for b in extents[i + 1:] if abs(a[0] - b[0]) < (a[2] + b[2]) / 2 and abs(a[1] - b[1]) < (a[3] + b[3]) / 2)
    if over:
        notes.append(f"{over} footprint pairs overlap at 1/4 scale; tuck and put sort them out, seed does not")
    x0 = min(e[0] - e[2] / 2 for e in extents) - MARGIN; x1 = max(e[0] + e[2] / 2 for e in extents) + MARGIN
    y0 = min(e[1] - e[3] / 2 for e in extents) - MARGIN; y1 = max(e[1] + e[3] / 2 for e in extents) + MARGIN
    notes.append(f"outline is a placeholder rectangle {x1 - x0:.0f} x {y1 - y0:.0f} mm; bring the real one with pcb outline --into")
    groups = [["group", Str(name), ["uuid", ids()], ["members"] + [Str(fp_uuid[r]) for r in refs if r in fp_uuid]] for name, refs in blocks if len(refs) > 1]
    doc = ["kicad_pcb", ["version", VERSION], ["generator", Str("pcb")], ["generator_version", Str("0.1")],
           ["general", ["thickness", 1.6], ["legacy_teardrops", "no"]], ["paper", Str("A4")],
           ["layers"] + [[str(l[0]), Str(l[1]), l[2]] + ([Str(l[3])] if len(l) > 3 else []) for l in LAYERS],
           ["setup", ["pad_to_mask_clearance", 0], ["allow_soldermask_bridges_in_footprints", "no"], ["tenting", "front", "back"]],
           ["net", 0, Str("")]] + [["net", i, Str(n)] for n, i in net_id.items()]
    doc += body
    doc.append(["gr_rect", ["start", round(x0, 3), round(y0, 3)], ["end", round(x1, 3), round(y1, 3)], ["stroke", ["width", 0.1], ["type", "default"]],
                ["fill", "no"], ["layer", Str("Edge.Cuts")], ["uuid", ids()]])
    doc += groups
    doc.append(["embedded_fonts", "no"])
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    circ = Path(L.get("circuit", "")) if L.get("circuit") else None
    if not (circ and circ.exists()):
        # the layout's path from another machine or folder (a node board's named ~/...:
        # blocks.json went out with no power and no connectors): the design's own circuit file
        try:
            from .cli import circuit_file
            circ = circuit_file(out) or circ
        except (Exception, SystemExit):
            pass
    below = [r for r in bottom_refs(circ) if r in fp_uuid]
    if below:
        flipped = set_sides(out, {r: "Bottom" for r in below}, out)
        notes.append(f"on the bottom, as the circuit file says: {', '.join(flipped)}")
    # blocks.json for tuck and put
    power, connectors = [], []
    if circ and circ.exists():
        for line in circ.read_text().splitlines():
            w = line.split("#")[0].split()
            if w and w[0] == "power":
                power += w[1:]
            if w and w[0] == "part" and "kind=connector" in w:
                connectors.append(w[1])
    root = out.parent.parent if out.parent.name == "kicad" else out.parent   # cli._work's rule
    work = root / "build" / "pcb"
    work.mkdir(parents=True, exist_ok=True)
    (work / "blocks.json").write_text(json.dumps({"blocks": {n: r for n, r in blocks if r}, "power": power, "connectors": connectors}, indent=1))
    return placed, [(n, r) for n, r in blocks if r], notes


def drc(board: Path, parity: bool = True, refill: bool = False, items: bool = False) -> tuple[list[tuple], str | None]:
    """KiCad's DRC on the board, with schematic parity when asked:
    [(severity, type, text)], and why when it could not run. With items, each
    finding carries a fourth field, the uuids of the items it names (cleanup's
    batched gates tell by them which change brought a finding)."""
    exe = cli(board)
    if not exe:
        return [], "kicad-cli not found: DRC not run"
    with tempfile.TemporaryDirectory(prefix="pcb-drc-") as tmp:
        rep = Path(tmp) / "drc.json"
        r = subprocess.run(_drc_args(exe, rep, Path(board), parity, refill, True), cwd=str(board.parent), capture_output=True, text=True,
                           timeout=600, env=kicad_env())
        if not rep.exists():
            return [], f"kicad-cli pcb drc failed: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['no output']}"
        d = json.loads(rep.read_text())
    return _drc_read(d, Path(board), parity, items), None


def _drc_args(exe: str, rep: Path, board: Path, parity: bool, refill: bool, save: bool, every: bool = False) -> list[str]:
    # every: KiCad reports each track's every error, not its first alone. Which error of a track comes
    # first follows the order KiCad meets the items in, so two states of one board, or a board and a cut
    # of it, are compared with every error reported
    return ([exe, "pcb", "drc", "--format", "json", "--severity-all"] + (["--schematic-parity"] if parity else [])
            + (["--all-track-errors"] if every else [])
            + (["--refill-zones"] + (["--save-board"] if save else []) if refill else [])   # refill: the pours are copper only once filled, and the board is saved filled
            + ["-o", str(rep), board.name])


def _drc_read(d: dict, board: Path, parity: bool, items: bool) -> list[tuple]:
    """kicad-cli's JSON report as drc() returns it."""
    out = []
    # a net the board carries under the circuit's name (_name_nets) where the
    # sheet has KiCad's own name for it is the same net: parity holds
    renamed = {}
    if parity and board.with_suffix(".kicad_sch").exists():
        renamed = netlist(board.with_suffix(".kicad_sch")).renamed
    for key in ("violations", "unconnected_items", "schematic_parity"):
        for v in d.get(key, []):
            if v.get("type") == "net_conflict" and renamed:
                m = re.match(r"Pad net \((.*)\) doesn't match net given by schematic \((.*)\)$", v.get("description", ""))
                if m and renamed.get(m.group(2)) == m.group(1):
                    continue
            # a short says where (faders-b route-4: "Via [DOWN_RX]; Track [DOWN_TX]" sent a builder
            # hunting a 1.6 mm track on a 200 mm board); the other kinds keep KiCad's words alone
            at = lambda i: (f" at ({i['pos']['x']:.3f}, {i['pos']['y']:.3f})"
                            if v.get("type") == "shorting_items" and isinstance(i.get("pos"), dict) and "x" in i["pos"] else "")
            names = "; ".join(i.get("description", "") + at(i) for i in v.get("items", []))
            f = (v.get("severity", "error"), v.get("type", key), v.get("description", "") + (f" [{names}]" if names else ""))
            if items == "at":
                # where each item it names is, in the board frame (the report's y is the file's, down)
                out.append(f + (tuple((i["pos"]["x"], -i["pos"]["y"]) for i in v.get("items", [])
                                      if isinstance(i.get("pos"), dict) and "x" in i["pos"] and "y" in i["pos"]),))
            else:
                out.append(f + (tuple(i.get("uuid", "") for i in v.get("items", [])),) if items else f)
    return out


class DrcRun:
    """One kicad-cli DRC under way (drc_begin): result() waits for it and reads its report as drc()
    returns it. cleanup runs two at once, the trial asked and the one most likely asked next."""

    def __init__(self, board: Path, parity: bool, refill: bool, items: bool, save: bool, every: bool = False):
        self.board, self.parity, self.items = Path(board), parity, items
        self.proc = self.tmp = self.got = None
        exe = cli(board)
        if not exe:
            self.got = ([], "kicad-cli not found: DRC not run")
            return
        self.tmp = tempfile.TemporaryDirectory(prefix="pcb-drc-")
        self.rep = Path(self.tmp.name) / "drc.json"
        args = _drc_args(exe, self.rep, self.board, parity, refill, save, every)
        self.proc = subprocess.Popen(args, cwd=str(self.board.parent), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                     env=kicad_env())

    def done(self) -> bool:
        return self.got is not None or self.proc.poll() is not None

    def end(self) -> None:
        """Stopped and its scratch gone, its answer not wanted."""
        if self.got is None:
            self.proc.kill()
            self.proc.communicate()
            self.tmp.cleanup()
            self.got = ([], "kicad-cli pcb drc stopped")

    def result(self) -> tuple[list[tuple], str | None]:
        if self.got is None:
            try:
                try:
                    so, se = self.proc.communicate(timeout=600)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.communicate()
                    raise
                if not self.rep.exists():
                    self.got = ([], f"kicad-cli pcb drc failed: {(se or so).strip().splitlines()[-1:] or ['no output']}")
                else:
                    self.got = (_drc_read(json.loads(self.rep.read_text()), self.board, self.parity, self.items), None)
            finally:
                self.tmp.cleanup()
        return self.got


def crop(path: Path, out: Path, box: tuple[float, float, float, float], follow: frozenset = frozenset()) -> tuple[int, int]:
    """The board cut to a window, written to `out`: the footprints, tracks and vias that reach into
    `box` (x0, y0, x1, y1, the board frame), each whole; every pour and rule area with its outline as
    drawn and no fill (KiCad fills them: `kicad-cli pcb drc --refill-zones`); the outline, the
    drawings, the setup, the nets and the layers as they are; no groups. For KiCad's DRC on a few
    square cm of a large board: (footprints kept, tracks and vias kept).

    What was cut away is not there, so a net that leaves the window reads open in the cut board. `follow`
    (net names): each pad of those nets on a footprint the cut keeps is followed out of the window
    along its own copper: every track, via and pad of its net met going out from it, one touching the
    next (their boxes, each grown by its half width, overlapping: never fewer than KiCad joins), is
    kept with the footprints of those pads, and their pads of the net are followed in turn. Every pad
    of such a net in the cut then carries all the copper it has on the board, and reads joined or open
    as it does there, up to its pour: a pour is filled in the cut over its whole outline, and an island
    that other nets' copper cuts off outside the window is not seen."""
    doc = _doc(path)
    b = load(path)
    x0, y0, x1, y1 = box
    hit = lambda ax, ay, bx, by: ax <= x1 and bx >= x0 and ay <= y1 and by >= y0
    names = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    def net_of(node) -> str:
        n = sx.get(node, "net")
        return names.get(int(n[1]), "") if n and str(n[1]).lstrip("-").isdigit() else (str(n[1]) if n else "")
    boxes: dict[int, tuple] = {}                    # doc index -> the box of a track or via
    for i, n in enumerate(doc):
        if not (isinstance(n, list) and n):
            continue
        if n[0] in ("segment", "arc"):
            pts = [sx.floats(n, q) for q in ("start", "mid", "end")]
            xs, ys = [q[0] for q in pts if q], [-q[1] for q in pts if q]
            w = (sx.floats(n, "width", 1) or (0.0,))[0] / 2
            boxes[i] = (min(xs) - w, min(ys) - w, max(xs) + w, max(ys) + w)
        elif n[0] == "via":
            x, y = sx.floats(n, "at")
            r = (sx.floats(n, "size", 1) or (0.0,))[0] / 2
            boxes[i] = (x - r, -y - r, x + r, -y + r)
    more_cu: set[int] = set()
    fp_in = {k for k, c in enumerate(b.components) if hit(*c.bbox())}
    if follow:
        from .board import pad_box
        for net in sorted(follow):
            gid = next((i for i, nm in b.nets.items() if nm == net), None)
            # the net's things: ("c", doc index) a track or via, ("p", component index, pad index) a pad
            things = [(("c", i), boxes[i]) for i in boxes if net_of(doc[i]) == net]
            things += [(("p", k, m), pad_box(p)) for k, c in enumerate(b.components) for m, p in enumerate(c.pads) if p.net == gid]
            cells: dict[tuple, list] = {}
            for t, (ax, ay, bx, by) in things:
                for cx in range(int(ax // 1.0), int(bx // 1.0) + 1):
                    for cy in range(int(ay // 1.0), int(by // 1.0) + 1):
                        cells.setdefault((cx, cy), []).append((t, (ax, ay, bx, by)))
            todo = [(t, bx_) for t, bx_ in things if t[0] == "p" and t[1] in fp_in]
            seen = {t for t, _bx in todo}
            while todo:
                t, (ax, ay, bx, by) = todo.pop()
                if t[0] == "c":
                    more_cu.add(t[1])
                elif t[1] not in fp_in:
                    # a footprint the chain reached: kept, and its other pads of the net are followed too
                    fp_in.add(t[1])
                    for o, bx_ in things:
                        if o[0] == "p" and o[1] == t[1] and o not in seen:
                            seen.add(o)
                            todo.append((o, bx_))
                for cx in range(int(ax // 1.0), int(bx // 1.0) + 1):
                    for cy in range(int(ay // 1.0), int(by // 1.0) + 1):
                        for o, (ox0, oy0, ox1, oy1) in cells.get((cx, cy), ()):
                            if o not in seen and ox0 <= bx and ox1 >= ax and oy0 <= by and oy1 >= ay:
                                seen.add(o)
                                todo.append((o, (ox0, oy0, ox1, oy1)))
    keep, fps, cu, k = [], 0, 0, 0
    for i, n in enumerate(doc):
        if not (isinstance(n, list) and n):
            keep.append(n)
            continue
        h = n[0]
        if h == "footprint":
            if k in fp_in:
                keep.append(n)
                fps += 1
            k += 1
        elif h in ("segment", "arc", "via"):
            if hit(*boxes[i]) or i in more_cu:
                keep.append(n)
                cu += 1
        elif h == "zone":
            keep.append([c for c in n if not (isinstance(c, list) and c and c[0] == "filled_polygon")])
        elif h != "group":
            keep.append(n)
    Path(out).write_text(dump(keep) + "\n", encoding="utf-8")
    return fps, cu


def drc_begin(board: Path, parity: bool = True, refill: bool = False, items: bool = False, save: bool = True, every: bool = False) -> DrcRun:
    """drc() started and not waited for: its DrcRun's result() is drc()'s answer. save=False fills the
    pours for the check without writing the filled board back (a scratch copy nobody reads again).
    every: each track's every error (kicad-cli's --all-track-errors), where drc() has its first alone."""
    return DrcRun(board, parity, refill, items, save, every)


def refill(board: Path) -> tuple[list[tuple[str, str, int]], str | None]:
    """KiCad fills every pour and saves the board filled (kicad-cli's DRC
    with --refill-zones --save-board, its report thrown away): [(net, layer,
    filled pieces)] per pour as saved, and why when it could not run."""
    exe = cli(board)
    if not exe:
        return [], "kicad-cli not found: nothing filled"
    with tempfile.TemporaryDirectory(prefix="pcb-refill-") as tmp:
        r = subprocess.run([exe, "pcb", "drc", "--refill-zones", "--save-board", "-o", str(Path(tmp) / "drc.rpt"), board.name],
                           cwd=str(board.parent), capture_output=True, text=True, timeout=600, env=kicad_env())
        if r.returncode not in (0, 5) and not (Path(tmp) / "drc.rpt").exists():
            return [], f"kicad-cli failed: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['no output']}"
    from lcsc2kicad import sx
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    out = []
    for z in doc:
        if not (isinstance(z, list) and z and z[0] == "zone") or sx.get(z, "keepout") is not None:
            continue
        net = sx.get(z, "net_name") or sx.get(z, "net")
        net = str(net[-1]) if net else ""
        lay = sx.get(z, "layer") or sx.get(z, "layers")
        lay = " ".join(str(x) for x in lay[1:]) if lay else ""
        out.append((net, lay, sum(1 for n in z if isinstance(n, list) and n and n[0] == "filled_polygon")))
    return out, None


def _stock_models() -> list[Path]:
    """KiCad's own 3D library folders on this machine, for ${KICADn_3DMODEL_DIR}."""
    return [p for p in (Path(os.environ.get("KICAD10_3DMODEL_DIR") or "/usr/share/kicad/3dmodels"),
                        Path("/usr/local/share/kicad/3dmodels")) if p.is_dir()]


def missing_models(board: Path) -> list[str]:
    """Every model line on the board that names no file here, as written:
    the bodies a render would leave out. ${PARTS_LIB} is parts_lib(), ${KIPRJMOD}
    the board's folder, KiCad's own ${KICADn_3DMODEL_DIR} any stock library
    here (parts_cache._model_file)."""
    pc = parts_cache()
    if pc is None:
        return []
    return [raw for raw, path in pc.board_models(str(board), parts_lib=parts_lib()) if path is None]


def models_refusal(board: Path) -> str:
    """'' when every part on the board has a body here, else the refusal
    naming each by ref and footprint (parts_cache.bodies_refusal): a model
    line naming no file, or a footprint with no model line at all, unless
    KiCad marks it as no body by design (board_only, or out of both BOM and
    placement file). "It is never okay to not have model files" (the author, 12/14)."""
    pc = parts_cache()
    if pc is None:
        return ""
    return pc.bodies_refusal(str(board), parts_lib=parts_lib())


def machine_refusal() -> str:
    """'' when every KiCad settings folder here names the tools' PARTS_LIB, else
    what is wrong and the fix (parts_cache.kicad_gs_lib_refusal). Our verbs
    pass PARTS_LIB themselves and never see it; KiCad opened by hand does."""
    pc = parts_cache()
    if pc is None:
        return ""
    return pc.kicad_gs_lib_refusal(parts_lib())


def say_machine(where: str = "") -> str:
    """machine_refusal(), printed loudly to stderr when there is one; returned."""
    why = machine_refusal()
    if why:
        import sys
        print(f"WARNING{(' (' + where + ')') if where else ''}: {why}", file=sys.stderr)
    return why


def render(board: Path, png: Path, zoom: float = 1.0) -> Path | None:
    """kicad-cli's top render, or None. A board naming a model that does
    not resolve is not rendered: the refusal goes to stderr, by name."""
    exe = cli(board)
    if not exe:
        return None
    why = models_refusal(Path(board))
    if why:
        import sys
        print(f"  render refused: {why}", file=sys.stderr)
        return None
    png = Path(png).resolve()                    # kicad-cli runs in the board's folder: a relative -o landed there and the wrapper returned None
    png.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([exe, "pcb", "render", "-o", str(png), "--side", "top", "--zoom", str(zoom), "--width", "1600", "--height", "1200", "--background", "opaque", board.name],
                   cwd=str(board.parent), capture_output=True, text=True, timeout=600, env=kicad_env())
    return png if png.exists() else None


# --- the board as pcb.board.Board, and back --------------------------------

_SHAPE = {"rect": "Rectangle", "roundrect": "Rectangle", "oval": "Obround", "circle": "Ellipse", "custom": "Polygon", "trapezoid": "Rectangle"}
_LAYER_NAME = {"F.SilkS": "TopSilk", "B.SilkS": "BottomSilk", "F.Fab": "TopAssy", "B.Fab": "BottomAssy", "F.CrtYd": "TopCourtyard", "B.CrtYd": "BottomCourtyard",
               "F.Cu": "Top", "B.Cu": "Bottom", "Edge.Cuts": "BoardOutline"}


def _arc_pts(a, m, b, n: int = 8) -> list[tuple[float, float]]:
    (x1, y1), (xm, ym), (x2, y2) = a, m, b
    d = 2 * (x1 * (ym - y2) + xm * (y2 - y1) + x2 * (y1 - ym))
    if abs(d) < 1e-9:
        return [a, b]
    ux = ((x1 * x1 + y1 * y1) * (ym - y2) + (xm * xm + ym * ym) * (y2 - y1) + (x2 * x2 + y2 * y2) * (y1 - ym)) / d
    uy = ((x1 * x1 + y1 * y1) * (x2 - xm) + (xm * xm + ym * ym) * (x1 - x2) + (x2 * x2 + y2 * y2) * (xm - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1, am, a2 = (math.atan2(y - uy, x - ux) for x, y in (a, m, b))
    ccw = ((am - a1) % (2 * math.pi)) < ((a2 - a1) % (2 * math.pi))
    span = (a2 - a1) % (2 * math.pi) if ccw else -((a1 - a2) % (2 * math.pi))
    return [(ux + r * math.cos(a1 + span * t / n), uy + r * math.sin(a1 + span * t / n)) for t in range(n + 1)]


def _prop(node: list, key: str) -> str:
    for c in node:
        if isinstance(c, list) and c and c[0] == "property" and len(c) > 2 and str(c[1]) == key:
            return str(c[2])
    return ""


def copper_index(doc: list) -> dict[str, int]:
    """The board's copper layers by name, as the loaded Board numbers them:
    F.Cu 0 and B.Cu 1 as always, an inner layer InN.Cu N + 1 (In1.Cu 2,
    In2.Cu 3). A 2-layer board has only the first two."""
    out = {"F.Cu": 0, "B.Cu": 1}
    for l in (sx.get(doc, "layers") or [])[1:]:
        if isinstance(l, list) and len(l) > 1 and str(l[1]).startswith("In") and str(l[1]).endswith(".Cu"):
            out[str(l[1])] = int(str(l[1])[2:-3]) + 1
    return out


def copper_name(lay: int) -> str:
    """The KiCad layer name for a Board copper index: 0 F.Cu, 1 B.Cu, 2 In1.Cu."""
    return "F.Cu" if lay == 0 else "B.Cu" if lay == 1 else f"In{lay - 1}.Cu"


_DOCS: dict = {}


def _doc(path: Path) -> list:
    """The board parsed once per file state (path, size, the text's hash), for the
    readers that only look: load, groups, pad_functions, footprint_refs. A
    tuck of a client board parsed its 17 MB file twelve times, 1.5 s each, and
    the tuck itself took 4 of its 37 s. Never handed to a
    writer: a doc one caller changed would be the next reader's."""
    p = Path(path)
    if _PINNED:
        got = _PINNED.get(str(p.resolve()))
        if got is not None:
            return got
    text = p.read_text(encoding="utf-8")
    key = _doc_key(p, text)
    doc = _DOCS.get(key)
    if doc is None:
        doc = _doc_put(key, sx.parse(text)[0])
    return doc


def _doc_key(p: Path, text: str) -> tuple:
    import hashlib
    # the text's own hash, not the mtime: two writes of one size within a tick would read as one
    return (str(p.resolve()), len(text), hashlib.blake2b(text.encode("utf-8"), digest_size=16).hexdigest())


def _doc_put(key: tuple, doc: list) -> list:
    while len(_DOCS) >= 3:
        _DOCS.pop(next(iter(_DOCS)))
    _DOCS[key] = doc
    return doc


def write_parsed(path: Path, doc: list) -> None:
    """doc written to path as dump writes it, and kept as that text's parse (_settled) for _doc's
    readers: a writer that holds the tree it wrote spares them parsing it again. The writer hands
    it over: it changes doc no more."""
    text = dump(doc) + "\n"
    Path(path).write_text(text, encoding="utf-8")
    _doc_put(_doc_key(Path(path), text), _settled(doc))


def _settled(n: list) -> list:
    """The tree sx.parse reads from dump's text of n, without the text: a number, yes or no a writer
    set is the token dump writes for it (a float at four places), and a node's atoms stand before
    its child lists, as dump lays them. The same list where nothing under it differs, a new one
    round what does; n is not changed."""
    out, kid, mixed = None, False, False
    for i, c in enumerate(n):
        t = type(c)
        if t is list:
            kid = True
            s = _settled(c)
        else:
            mixed = mixed or kid
            if t is str or t is Str:
                continue
            s = sx.atom(c)
        if s is not c:
            if out is None:
                out = list(n)
            out[i] = s
    if mixed:
        out = n if out is None else out
        out = [c for c in out if type(c) is not list] + [c for c in out if type(c) is list]
    return n if out is None else out


def _take(path: Path) -> list:
    """The file's parse for a writer to change: the one _doc holds for this text, forgotten there
    (a later reader of the same text parses it), else parsed here."""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    doc = _DOCS.pop(_doc_key(p, text), None)
    return sx.parse(text)[0] if doc is None else doc


def move_parsed(src: Path, dst: Path) -> None:
    """src moved to dst, and the parse _doc holds for src's text kept as dst's."""
    text = Path(src).read_text(encoding="utf-8")
    doc = _DOCS.pop(_doc_key(Path(src), text), None)
    shutil.move(str(src), str(dst))
    if doc is not None:
        _doc_put(_doc_key(Path(dst), text), doc)


def _edit(path: Path, out: Path | None = None) -> list:
    """The board's tree for a writer to change and write (write_parsed) to `out`, else to path: the tree
    kept for the file as it reads now, taken out of the keep (_take), when the file itself is written. A
    verb that writes a 15 MB board a dozen times (pcb reroute: the lift, the near runs, each via step)
    parsed it before every write; the writer before it left this tree. Written elsewhere (`out` another
    path) the file read stays as it is and keeps its tree: a parse of its own."""
    p = Path(path)
    if not _PINNED and (out is None or Path(out).resolve() == p.resolve()):
        return _take(p)
    return sx.parse(p.read_text(encoding="utf-8"))[0]


#: load's boards by file state, kept only inside `with sharing():` (below)
_BOARDS: dict = {}
_SHARING = [0]


class sharing:
    """with sharing(): load hands every caller the one Board it built for a file state (path, size, the
    text's hash) instead of building one each call, 0.3 to 0.6 s on a 547-part board. For a verb whose
    steps each load the board and only read it (pcb reroute: a dozen loads between its writes). A caller
    that changes the Board it loaded (tuck, put) is not run inside it."""

    def __enter__(self):
        _SHARING[0] += 1
        return self

    def __exit__(self, *exc):
        _SHARING[0] -= 1
        if not _SHARING[0]:
            _BOARDS.clear()
        return False


_PINNED: dict = {}


class pinned:
    """with pinned(path, doc): _doc's readers handed doc for path, the file unread, as if doc were
    written there: a caller asking a reader of many states of one board (cleanup's ground check, a
    fix at a time) spares writing each one. The caller changes doc no more while it is pinned."""

    def __init__(self, path: Path, doc: list):
        self.key, self.doc = str(Path(path).resolve()), doc

    def __enter__(self):
        _PINNED[self.key] = self.doc
        return self

    def __exit__(self, *exc):
        _PINNED.pop(self.key, None)
        return False


def forget_parsed(path: Path) -> None:
    """The tree kept for path's text now (write_parsed) dropped: its writer goes on changing it after all,
    and no later reader may be handed it for a file that reads the same again."""
    p = Path(path)
    _DOCS.pop(_doc_key(p, p.read_text(encoding="utf-8")), None)


def footprint_refs(path: Path) -> set[str]:
    """Every footprint's reference on the board, pads named or not."""
    doc = _doc(path)
    return {_prop(fp, "Reference") for fp in doc if isinstance(fp, list) and fp and fp[0] == "footprint"} - {""}


def footprint_pads(path: Path) -> dict[str, dict[str, str]]:
    """Every footprint's reference -> {pad number: its net's name ("" for none)}, named or not."""
    doc = _doc(path)
    table = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    def name(pad):
        n = sx.get(pad, "net")
        if n is None or len(n) < 2:
            return ""
        if len(n) > 2:
            return str(n[2])
        v = n[1]
        return table.get(int(v), "") if not isinstance(v, sx.Str) and str(v).lstrip("-").isdigit() else str(v)
    out: dict[str, dict[str, str]] = {}
    for fp in (n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        ref = _prop(fp, "Reference")
        if ref:
            pads = out.setdefault(ref, {})
            for g in fp:
                if isinstance(g, list) and len(g) > 1 and g[0] == "pad":
                    pads[str(g[1])] = pads.get(str(g[1])) or name(g)
    return out


def pad_functions(path: Path) -> dict[tuple[str, str], str]:
    """(ref, pad number) -> the pad's pinfunction, as seed wrote it from the symbol."""
    doc = _doc(path)
    out = {}
    for fp in (n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        ref = _prop(fp, "Reference")
        for p in (g for g in fp if isinstance(g, list) and g and g[0] == "pad"):
            f = sx.get(p, "pinfunction")
            if ref and f and len(f) > 1:
                out[(ref, str(p[1]))] = str(f[1])
    return out



def fp_at(fp: list, n: int = 3):
    """A footprint's position on the page as (x, y, rot): 10.0 writes
    `(at x y [rot])`, 10.99 (the pinned master, 20261017) writes
    `(transform (translate x y) (rotate rot) (scale 1 1))`. Both are read;
    `n` as sx.floats takes it (2 for x y alone). None when neither is there."""
    at = sx.floats(fp, "at", n)
    if at is not None:
        return at
    tr = sx.get(fp, "transform")
    if tr is None:
        return None
    xy = sx.floats(tr, "translate") or [0.0, 0.0]
    rot = (sx.floats(tr, "rotate") or [0.0])[0]
    vals = [float(xy[0]), float(xy[1]), float(rot)]
    return vals[:n] if n else vals


def fp_xy(fp: list, n: int = 3):
    """fp_at where the caller takes the numbers straight: a footprint in
    neither form is a file this reader does not know, said by name rather
    than unpacked into a TypeError."""
    at = fp_at(fp, n)
    if at is None:
        who = _prop(fp, "Reference") or (str(fp[1]) if len(fp) > 1 and not isinstance(fp[1], list) else "?")
        raise SystemExit(f"footprint {who}: neither (at ...) nor (transform ...) — not a board file this reader knows")
    return at


def set_fp_at(fp: list, x: float, y: float, rot: float) -> None:
    """Write a footprint's position in the form the file already carries:
    the 10.0 `at` node, or the 10.99 transform block's translate and rotate."""
    atn = sx.get(fp, "at")
    if atn is not None:
        atn[1:] = [round(x, 4), round(y, 4)] + ([round(rot % 360, 4)] if rot % 360 else [])
        return
    tr = sx.get(fp, "transform")
    if tr is None:
        raise SystemExit("footprint carries neither (at ...) nor (transform ...): not a board file this reader knows")
    t = sx.get(tr, "translate")
    r = sx.get(tr, "rotate")
    if t is not None:
        t[1:] = [round(x, 4), round(y, 4)]
    else:
        tr.append([sx.Sym("translate"), round(x, 4), round(y, 4)]) if hasattr(sx, "Sym") else tr.append(["translate", round(x, 4), round(y, 4)])
    if r is not None:
        r[1:] = [round(rot % 360, 4)]
    else:
        tr.append([sx.Sym("rotate"), round(rot % 360, 4)]) if hasattr(sx, "Sym") else tr.append(["rotate", round(rot % 360, 4)])

def load(path: Path, doc: list | None = None):
    """The .kicad_pcb as a pcb.board.Board: mm, Y up (the file is Y down),
    angles radians counter-clockwise, pads and shapes in board
    coordinates, traces as two-point segments. Pad and component ids are
    their positions in the file. `doc`: that tree read in place of the
    file's, a writer's own before it is written (_settled)."""
    from . import board as B
    doc = _doc(path) if doc is None else doc
    if not doc or doc[0] != "kicad_pcb":
        raise SystemExit(f"{path}: not a KiCad board")
    if _SHARING[0] and not _PINNED:
        key = next((k for k, d in _DOCS.items() if d is doc), None)
        if key is not None:
            if key not in _BOARDS:
                while len(_BOARDS) >= 3:
                    _BOARDS.pop(next(iter(_BOARDS)))
                _BOARDS[key] = _load_doc(path, doc)
            return _BOARDS[key]
    return _load_doc(path, doc)


def _load_doc(path: Path, doc: list):
    """load's Board from the parsed file."""
    from . import board as B
    guesses: list[str] = []
    cu = copper_index(doc)
    inner = tuple(sorted(i for i in cu.values() if i >= 2))
    nets = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    by_name = {v: k for k, v in nets.items()}
    def net_id(node) -> int:
        """(net N "NAME") or (net N) by id; (net "NAME") by name, given an id here when the file has no table (KiCad 10's own save)."""
        n = sx.get(node, "net")
        if n is None or len(n) < 2:
            return -1
        v = n[1]
        if isinstance(v, sx.Str) or (isinstance(v, str) and not v.lstrip("-").isdigit()):
            name = str(v)
            if name == "":
                return 0
            if name not in by_name:
                by_name[name] = max(nets, default=0) + 1; nets[by_name[name]] = name
            return by_name[name]
        return int(v)
    comps, patterns = [], {}
    for i, fp in enumerate(n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        name = str(fp[1])
        x, y, rot = fp_xy(fp)
        bottom = bool(sx.get(fp, "layer")) and str(sx.get(fp, "layer")[1]) == "B.Cu"
        ref = _prop(fp, "Reference") or f"#{i}"
        a = math.radians(rot)
        c, s = math.cos(a), math.sin(a)
        # local (Y down) turned counter-clockwise on screen, placed, then Y turned up
        def T(lx: float, ly: float) -> tuple[float, float]:
            bx, by = x + lx * c + ly * s, y - lx * s + ly * c
            return bx, -by
        pads, shapes = [], []
        for j, p in enumerate(cc for cc in fp if isinstance(cc, list) and cc and cc[0] == "pad"):
            kind, shape = str(p[2]), str(p[3])
            px, py, pa = sx.floats(p, "at", 3)
            w, h = sx.floats(p, "size") or (0.0, 0.0)
            drill = sx.get(p, "drill")
            hole = hole_h = 0.0
            if drill is not None:
                vals = [v for v in drill[1:] if not isinstance(v, list) and v != "oval"]
                nums = [float(v) for v in vals if str(v).replace(".", "").replace("-", "").isdigit()]
                if "oval" in [str(v) for v in drill[1:]] and len(nums) >= 2:
                    hole, hole_h = nums[0], nums[1]
                elif nums:
                    hole = nums[0]
            st = B.PadStyle(shape, kind != "smd", _SHAPE.get(shape, "Rectangle"), w, h, hole, hole_h)
            side = "Both" if kind != "smd" else ("Bottom" if bottom else "Top")
            bx, by = T(px, py)
            lay = sx.get(p, "layers")
            copper = lay is None or any(str(v).endswith(".Cu") for v in lay[1:])
            pads.append(B.Pad(j, str(p[1]), st, bx, by, math.radians(pa), side, net_id(p), numbered=bool(str(p[1])),
                              copper=copper))
        for g in fp:
            if not (isinstance(g, list) and g and g[0] in ("fp_line", "fp_arc", "fp_circle", "fp_poly", "fp_rect")):
                continue
            layer = str(sx.get(g, "layer")[1]) if sx.get(g, "layer") else ""
            width = float(sx.get(sx.get(g, "stroke") or [], "width")[1]) if sx.get(g, "stroke") and sx.get(sx.get(g, "stroke"), "width") else 0.0
            lname = _LAYER_NAME.get(layer, layer)
            if g[0] == "fp_line":
                pts = [sx.floats(g, "start"), sx.floats(g, "end")]
                shapes.append(B.Shape("Line", lname, width, [T(*q) for q in pts]))
            elif g[0] == "fp_rect":
                (x0, y0), (x1, y1) = sx.floats(g, "start"), sx.floats(g, "end")
                shapes.append(B.Shape("Polyline", lname, width, [T(*q) for q in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]))
            elif g[0] == "fp_arc":
                pts = _arc_pts(sx.floats(g, "start"), sx.floats(g, "mid"), sx.floats(g, "end"))
                shapes.append(B.Shape("Arc", lname, width, [T(*q) for q in pts]))
            elif g[0] == "fp_circle":
                (cx, cy), (ex, ey) = sx.floats(g, "center"), sx.floats(g, "end")
                r = math.hypot(ex - cx, ey - cy)
                shapes.append(B.Shape("Polyline", lname, width, [T(cx + r * math.cos(t * math.pi / 8), cy + r * math.sin(t * math.pi / 8)) for t in range(17)]))
            elif g[0] == "fp_poly":
                pts = [(float(q[1]), float(q[2])) for q in sx.find(sx.get(g, "pts") or [], "xy")]
                shapes.append(B.Shape("Polygon", lname, width, [T(*q) for q in pts]))
        # a footprint on B.Cu stores its geometry as KiCad flipped it (x mirrored, rotation 180 - r) and
        # places it with the same transform as a top one; measured against pcbnew's own pad positions
        patterns.setdefault(name, B.Pattern(name, name.split(":", 1)[-1], "", "", [], [], [], (0.0, 0.0), {}))
        comps.append(B.Component(i, ref, name.split(":", 1)[-1], _prop(fp, "Value"), name, x, -y, a, "Bottom" if bottom else "Top",
                                 pads, shapes, [], sx.get(fp, "locked") is not None and str(sx.get(fp, "locked")[1]) == "yes"))
    traces = []
    for seg in (n for n in doc if isinstance(n, list) and n and n[0] == "segment"):
        (ax, ay), (bx, by) = sx.floats(seg, "start"), sx.floats(seg, "end")
        w = sx.floats(seg, "width", 1)[0] if sx.get(seg, "width") else 0.2
        lay = cu.get(str(sx.get(seg, "layer")[1]) if sx.get(seg, "layer") else "F.Cu", 0)
        traces.append(B.Trace(net_id(seg), [(ax, -ay, lay, w, -1), (bx, -by, lay, w, -1)]))
    # an arc track is copper too: a chain of chords along it, or its pads read as open
    for arc in (n for n in doc if isinstance(n, list) and n and n[0] == "arc" and sx.get(n, "mid")):
        w = sx.floats(arc, "width", 1)[0] if sx.get(arc, "width") else 0.2
        lay = cu.get(str(sx.get(arc, "layer")[1]) if sx.get(arc, "layer") else "F.Cu", 0)
        pts = _arc_pts(sx.floats(arc, "start"), sx.floats(arc, "mid"), sx.floats(arc, "end"))
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):          # two-point traces, as every reader expects
            traces.append(B.Trace(net_id(arc), [(x0, -y0, lay, w, -1), (x1, -y1, lay, w, -1)]))
    # a via is copper on every layer: a zero-length trace per layer as wide
    # as the via, so the claims grid keeps the next via off it
    via_holes = []
    for v in (n for n in doc if isinstance(n, list) and n and n[0] == "via"):
        vx, vy = sx.floats(v, "at")
        size = sx.floats(v, "size", 1)[0] if sx.get(v, "size") else 0.8
        via_holes.append((vx, -vy, sx.floats(v, "drill", 1)[0] if sx.get(v, "drill") else size / 2))
        for lay in (0, 1) + inner:
            traces.append(B.Trace(net_id(v), [(vx, -vy, lay, size, -1), (vx, -vy, lay, size, -1)]))
    # every Edge.Cuts run, chained by its ends into loops: a board is one loop, a
    # panel one loop with its tabs; a board no tab reaches is a loop of its own,
    # and the look draws it as an island (hall satellite)
    prims = _edge_prims(doc)
    loops = _chains(prims)
    outline = [(x, y, False) for pts, _closed in loops for x, y in pts]
    # zones: a pour on each copper layer it names, drawn by its outline (the fill is
    # KiCad's to redo); a keepout forbids what it lists there. The dock's antenna
    # keepout went unread and its via spots and routes ran over it
    pours, keepouts = [], []
    for z in (n for n in doc if isinstance(n, list) and n and n[0] == "zone"):
        lays = [str(v) for v in (sx.get(z, "layers") or sx.get(z, "layer") or [])[1:]]
        zl = tuple(sorted(set(cu.values()) if "*.Cu" in lays else
                          {0, 1} if "F&B.Cu" in lays else {cu[l] for l in lays if l in cu}))
        poly = sx.get(z, "polygon")
        pts = [(float(q[1]), -float(q[2])) for q in sx.find(sx.get(poly, "pts") or [], "xy")] if poly else []
        if not pts or not zl:
            continue
        ko = sx.get(z, "keepout")
        if ko is not None:
            what = frozenset(str(k[0]) for k in ko[1:] if isinstance(k, list) and len(k) > 1 and str(k[1]) == "not_allowed")
            name = sx.get(z, "name")
            keepouts.append(B.Keepout(str(name[1]) if name else "keepout", zl, what, pts))
        else:
            # the copper KiCad filled, per layer: a picture drawn from the
            # outline alone read "no ground plane" on power-buck-2
            fills: dict[int, list] = {lay: [] for lay in zl}
            for f in (c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"):
                fl = sx.get(f, "layer")
                lay = cu.get(str(fl[1])) if fl else (zl[0] if len(zl) == 1 else None)
                fp = [(float(q[1]), -float(q[2])) for q in (sx.get(f, "pts") or [])[1:] if isinstance(q, list) and q and q[0] == "xy"]
                if lay in fills and len(fp) >= 3:
                    fills[lay].append(fp)
            for lay in zl:
                pours.append(B.Pour(net_id(z), lay, pts, fills[lay]))
    for fp in (n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        local = sx.get(fp, "transform") is not None and sx.get(fp, "at") is None
        fx, fy, frot = fp_xy(fp) if local else (0.0, 0.0, 0.0)
        fr = math.radians(frot)
        fc, fs = math.cos(fr), math.sin(fr)
        for z in (n for n in fp if isinstance(n, list) and n and n[0] == "zone"):
            ko = sx.get(z, "keepout")
            if ko is None:
                continue
            lays = [str(v) for v in (sx.get(z, "layers") or sx.get(z, "layer") or [])[1:]]
            zl = tuple(sorted(set(cu.values()) if "*.Cu" in lays else
                              {0, 1} if "F&B.Cu" in lays else {cu[l] for l in lays if l in cu}))
            poly = sx.get(z, "polygon")
            raw = [(float(q[1]), float(q[2])) for q in sx.find(sx.get(poly, "pts") or [], "xy")] if poly else []
            pts = [(fx + lx * fc + ly * fs, -(fy - lx * fs + ly * fc)) for lx, ly in raw] if local else [(lx, -ly) for lx, ly in raw]
            if not pts or not zl:
                continue
            what = frozenset(str(k[0]) for k in ko[1:] if isinstance(k, list) and len(k) > 1 and str(k[1]) == "not_allowed")
            name = sx.get(z, "name")
            keepouts.append(B.Keepout(str(name[1]) if name else "keepout", zl, what, pts))
    names = {0: "Top", 1: "Bottom"} | {i: f"In{i - 1}" for i in inner}
    b = B.Board(path, "kicad", "mm", outline, names, 0.0, nets, patterns, comps, traces, pours, _board_silk(doc), guesses)
    # the silk's text as the fab prints it: the look draws it where it is, the part named once
    from .silk import silk_texts
    b.silk_text = silk_texts(doc)
    b.keepouts = keepouts
    b.inner = inner
    b.via_holes = via_holes
    b.edge_loops = loops
    return b


def _board_silk(doc: list) -> list:
    """The board's own silk drawings (gr_line, gr_rect, gr_arc, gr_circle, gr_poly on F.SilkS or
    B.SilkS) as Shapes, board frame: a logo or a box the look draws with the parts' silk."""
    from . import board as B
    out = []
    for g in doc:
        if not (isinstance(g, list) and g and g[0] in ("gr_line", "gr_rect", "gr_arc", "gr_circle", "gr_poly")):
            continue
        lay = sx.get(g, "layer")
        lname = {"F.SilkS": "TopSilk", "B.SilkS": "BottomSilk"}.get(str(lay[1]) if lay else "")
        if lname is None:
            continue
        st = sx.get(g, "stroke")
        w = float(sx.get(st, "width")[1]) if st and sx.get(st, "width") else (sx.floats(g, "width", 1) or [0.12])[0]
        Y = lambda q: (q[0], -q[1])
        if g[0] == "gr_line":
            out.append(B.Shape("Line", lname, w, [Y(sx.floats(g, "start")), Y(sx.floats(g, "end"))]))
        elif g[0] == "gr_rect":
            (x0, y0), (x1, y1) = sx.floats(g, "start"), sx.floats(g, "end")
            out.append(B.Shape("Polyline", lname, w, [Y(q) for q in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]))
        elif g[0] == "gr_arc":
            out.append(B.Shape("Arc", lname, w, [Y(q) for q in _arc_pts(sx.floats(g, "start"), sx.floats(g, "mid"), sx.floats(g, "end"))]))
        elif g[0] == "gr_circle":
            (cx, cy), (ex, ey) = sx.floats(g, "center"), sx.floats(g, "end")
            r = math.hypot(ex - cx, ey - cy)
            out.append(B.Shape("Polyline", lname, w, [(cx + r * math.cos(t * math.pi / 16), -(cy + r * math.sin(t * math.pi / 16))) for t in range(33)]))
        else:
            pts = [(float(q[1]), -float(q[2])) for q in sx.find(sx.get(g, "pts") or [], "xy")]
            if len(pts) >= 2:
                out.append(B.Shape("Polygon", lname, w, pts))
    return out


def _edge_prims(doc: list) -> list:
    """Every Edge.Cuts item as a run of points, board frame (Y up): what _chains joins into loops."""
    prims = []
    for g in doc:
        if not (isinstance(g, list) and g and g[0] in ("gr_rect", "gr_line", "gr_arc", "gr_poly", "gr_circle")):
            continue
        if not (sx.get(g, "layer") and str(sx.get(g, "layer")[1]) == "Edge.Cuts"):
            continue
        if g[0] == "gr_rect":
            (x0, y0), (x1, y1) = sx.floats(g, "start"), sx.floats(g, "end")
            prims.append([(x0, -y0), (x1, -y0), (x1, -y1), (x0, -y1), (x0, -y0)])
        elif g[0] == "gr_line":
            a, b = sx.floats(g, "start"), sx.floats(g, "end")
            prims.append([(a[0], -a[1]), (b[0], -b[1])])
        elif g[0] == "gr_arc":
            prims.append([(q[0], -q[1]) for q in _arc_pts(sx.floats(g, "start"), sx.floats(g, "mid"), sx.floats(g, "end"))])
        elif g[0] == "gr_circle":
            (cx, cy), (ex, ey) = sx.floats(g, "center"), sx.floats(g, "end")
            r = math.hypot(ex - cx, ey - cy)
            prims.append([(cx + r * math.cos(t * math.pi / 16), -(cy + r * math.sin(t * math.pi / 16))) for t in range(33)])
        elif g[0] == "gr_poly":
            pts = [(float(q[1]), -float(q[2])) for q in sx.find(sx.get(g, "pts") or [], "xy")]
            if pts:
                prims.append(pts + pts[:1])
    return prims


def _chains(prims: list) -> list[tuple[list, bool]]:
    """Edge.Cuts runs (lists of points) joined end to end into (points, closed)
    chains, in the order they touch rather than the order the file lists them.
    KiCad writes an outline's four sides in whatever order it likes; taken as
    written, the point list closed corner to corner and the board drew with a
    diagonal across it (hall satellite). A run no chain's end wants starts
    a chain of its own; nothing is dropped. A closed chain drops its repeated
    last point: the renderer closes it."""
    todo = [list(p) for p in prims if len(p) >= 2]
    out = []
    near = lambda a, b: abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6
    while todo:
        chain = todo.pop(0)
        grew = True
        while grew and todo:
            grew = False
            for i, run in enumerate(todo):
                if near(chain[-1], run[0]):
                    chain += run[1:]
                elif near(chain[-1], run[-1]):
                    chain += run[-2::-1]
                elif near(chain[0], run[-1]):
                    chain[:0] = run[:-1]
                elif near(chain[0], run[0]):
                    chain[:0] = run[:0:-1]
                else:
                    continue
                todo.pop(i); grew = True
                break
        closed = len(chain) > 2 and near(chain[0], chain[-1])
        if closed:
            chain.pop()
        out.append((chain, closed))
    return out


def _chained(segs: list) -> list:
    """The chains of `_chains` flattened to outline points (x, y, arc flag)."""
    return [(x, y, False) for pts, _closed in _chains(segs) for x, y in pts]


def groups(path: Path) -> dict[str, list[str]]:
    """The board's groups as blocks: name to member refs, footprints
    only, in file order. What a regrouping done in KiCad looks like
    from here."""
    doc = _doc(path)
    ref_of: dict[str, str] = {}
    for fp in doc:
        if isinstance(fp, list) and fp and fp[0] == "footprint":
            u = sx.get(fp, "uuid")
            if u:
                ref_of[str(u[1])] = _prop(fp, "Reference")
    out: dict[str, list[str]] = {}
    for g in doc:
        if isinstance(g, list) and g and g[0] == "group":
            name = str(g[1]) if len(g) > 1 and not isinstance(g[1], list) else ""
            m = sx.get(g, "members")
            refs = [ref_of[str(u)] for u in (m[1:] if m else []) if str(u) in ref_of]
            if refs:
                out[name or f"group{len(out) + 1}"] = refs
    return out


def set_group(path: Path, name: str, refs: list[str]) -> list[str]:
    """One named group holding exactly these parts: a section laid out off
    by itself and moved in whole. Each part leaves the group
    it was in, a group left empty is dropped, a group of that name is
    replaced. Returns the refs not on the board and writes nothing then."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    uuid_of = {_prop(fp, "Reference"): str(sx.get(fp, "uuid")[1]) for fp in doc
               if isinstance(fp, list) and fp and fp[0] == "footprint" and sx.get(fp, "uuid")}
    missing = [r for r in refs if r not in uuid_of]
    if missing:
        return missing
    moving = {uuid_of[r] for r in refs}
    kept = []
    for n in doc:
        if isinstance(n, list) and n and n[0] == "group":
            if len(n) > 1 and not isinstance(n[1], list) and str(n[1]) == name:
                continue
            m = sx.get(n, "members")
            if m:
                m[1:] = [u for u in m[1:] if str(u) not in moving]
                if len(m) == 1:
                    continue
        kept.append(n)
    ids = _Ids(f"group:{name}:{' '.join(refs)}")
    tail = next((i for i, n in enumerate(kept) if isinstance(n, list) and n and n[0] == "embedded_fonts"), len(kept))
    kept.insert(tail, ["group", Str(name), ["uuid", ids()], ["members"] + [Str(uuid_of[r]) for r in refs]])
    doc[:] = kept
    path.write_text(dump(doc) + "\n", encoding="utf-8")
    return []


def rules(path: Path):
    """Track width and clearance as KiCad's DRC will hold them: the
    clearance is the largest clearance rule in NAME.kicad_dru that binds
    any track (conditions on object types only), else the Default net
    class, and never under the board's own minimum (Board Setup,
    Constraints); the width is the class's, at least the board's minimum. Clearance is kept in the constraints and rules,
    not in net classes, so reading the class alone is wrong. The note
    names which one set each number."""
    from .route import Rules
    import json
    pro, dru = path.with_suffix(".kicad_pro"), path.with_suffix(".kicad_dru")
    cands, widths, notes = [], [], []
    try:
        d = json.loads(pro.read_text())
    except (OSError, ValueError):
        d = {}
    r = (d.get("board") or {}).get("design_settings", {}).get("rules", {})
    if r.get("min_clearance"):
        cands.append((float(r["min_clearance"]), "board constraint min_clearance"))
    if r.get("min_track_width"):
        widths.append((float(r["min_track_width"]), "board constraint min_track_width"))
    cls = next((c for c in (d.get("net_settings") or {}).get("classes", []) if c.get("name") == "Default"), None)
    if cls:
        cands.append((float(cls.get("clearance", 0) or 0), "Default net class"))
        widths.append((float(cls.get("track_width", 0) or 0), "Default net class"))
    if dru.exists():
        # a rule conditioned only on object types (Track, Via, Pad, Zone) binds
        # every run the router lays; one naming a net or class does not
        try:
            doc = sx.parse("(dru " + dru.read_text() + ")")[0]
        except Exception:
            doc = []
            notes.append(f"{dru.name} did not parse; its rules are not counted")
        for rule in (n for n in doc if isinstance(n, list) and n and n[0] == "rule"):
            cond = sx.get(rule, "condition")
            text = str(cond[1]) if cond else ""
            if re.sub(r"[AB]\.(Type|Pad_Type)\s*==\s*'[\w-]+'|&&|\s", "", text):
                continue
            for con in sx.find(rule, "constraint"):
                if len(con) > 1 and str(con[1]) == "clearance":
                    m = sx.get(con, "min")
                    if m:
                        cands.append((float(str(m[1]).removesuffix("mm")), f"rule {str(rule[1])!r} in {dru.name}"))
    # KiCad's order: a custom rule that matches overrides the net class; the
    # board's minimum is a floor under both
    ruled = [c for c in cands if c[1].startswith("rule ")]
    if ruled:
        cands = [c for c in cands if c[1] != "Default net class"]
    if not cands:
        notes.append(f"no clearance in {pro.name} or {dru.name}: KiCad's {U.kicad(0.2)} assumed")
        cands.append((0.2, "KiCad default"))
    if not widths or max(widths)[0] <= 0:
        notes.append(f"no track width in {pro.name}: {U.kicad(0.2)} assumed")
        widths = [(0.2, "KiCad default")]
    c, w = max(cands), max(widths)
    notes.append(f"clearance {U.mil(c[0])} ({c[1]}), track {U.mil(w[0])} ({w[1]})")
    return Rules(w[0], c[0], notes)


class NetClasses:
    """The net classes in the .kicad_pro beside a board, read as KiCad
    resolves them: a net's classes are its netclass_assignments and every
    netclass_patterns glob it matches, and the one with the lowest priority
    number wins; a net in none is Default. The circuit file's `class` lines
    land here at `pcb seed` and `pcb update` (apply_classes)."""

    def __init__(self, board: Path):
        import fnmatch
        self._match = fnmatch.fnmatchcase
        try:
            ns = json.loads(Path(board).with_suffix(".kicad_pro").read_text()).get("net_settings") or {}
        except (OSError, ValueError):
            ns = {}
        self.classes = {c.get("name"): c for c in ns.get("classes") or []}
        self.default = float((self.classes.get("Default") or {}).get("track_width") or 0.2)
        self.assign = dict(ns.get("netclass_assignments") or {})
        self.patterns = [(pe.get("pattern", ""), pe.get("netclass", "Default")) for pe in ns.get("netclass_patterns") or []]

    def of(self, net: str) -> str:
        a = self.assign.get(net)
        names = list(a) if isinstance(a, list) else ([str(a)] if a else [])
        names += [cls for pat, cls in self.patterns if self._match(net, pat)]
        names = [n for n in names if n in self.classes and n != "Default"]
        if not names:
            return "Default"
        return min(names, key=lambda n: (int(self.classes[n].get("priority", 2**31 - 1)), names.index(n)))

    def width(self, net: str) -> float:
        return float((self.classes.get(self.of(net)) or {}).get("track_width") or self.default)

    def via(self, net: str) -> tuple[float, float]:
        """(diameter, drill) of the net's class via, the Default class's where its own names none, else 0.6 / 0.3."""
        own, dflt = self.classes.get(self.of(net)) or {}, self.classes.get("Default") or {}
        return (float(own.get("via_diameter") or dflt.get("via_diameter") or 0.6),
                float(own.get("via_drill") or dflt.get("via_drill") or 0.3))


def edge_clearance(path: Path) -> float | None:
    """Board Setup's copper-to-edge clearance (rules.min_copper_edge_clearance
    in the .kicad_pro beside the board), or None with no project or no value."""
    import json
    try:
        r = json.loads(path.with_suffix(".kicad_pro").read_text())["board"]["design_settings"]["rules"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    v = r.get("min_copper_edge_clearance")
    return float(v) if v else None


def min_track_width(path: Path) -> float | None:
    """Board Setup's minimum track width (rules.min_track_width in the
    .kicad_pro beside the board), or None with no project or no value: a
    class narrower than it is still held to it by KiCad's DRC."""
    import json
    try:
        r = json.loads(path.with_suffix(".kicad_pro").read_text())["board"]["design_settings"]["rules"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    v = r.get("min_track_width")
    return float(v) if v else None


def footprint_clearances(path: Path) -> dict[str, float]:
    """REF -> mm for every rule in NAME.kicad_dru whose condition is a
    footprint's membership (A.memberOfFootprint('U1'), either side, or-ed)
    and whose constraint is a clearance: the control board's "U1 escape" rule holds
    everything 0.15 mm off U1's pads. The largest rule naming a part wins.
    A rule with any other term in its condition is not read here."""
    dru = path.with_suffix(".kicad_dru")
    if not dru.exists():
        return {}
    try:
        doc = sx.parse("(dru " + dru.read_text() + ")")[0]
    except Exception:
        return {}
    out: dict[str, float] = {}
    for rule in (n for n in doc if isinstance(n, list) and n and n[0] == "rule"):
        cond = sx.get(rule, "condition")
        text = str(cond[1]) if cond else ""
        refs = re.findall(r"[AB]\.memberOfFootprint\('([^']+)'\)", text)
        if not refs or re.sub(r"[AB]\.memberOfFootprint\('[^']+'\)|\|\||\s", "", text):
            continue
        for con in sx.find(rule, "constraint"):
            if len(con) > 1 and str(con[1]) == "clearance":
                m = sx.get(con, "min")
                if m:
                    mm = float(str(m[1]).removesuffix("mm"))
                    for ref in refs:
                        out[ref] = max(out.get(ref, 0.0), mm)
    return out


PART_FLOOR = 0.127      # mm: 5 mil, the least a part's own clearance goes (routing-detail.md)


def part_rule(path: Path, ref: str, mm: float) -> str:
    """One part's own clearance into NAME.kicad_dru, the form
    footprint_clearances reads: rule "REF escape", A or B a member of REF's
    footprint, clearance min MM. Again for REF replaces it; the other rules
    are kept; a file without (version 1) gets it, since KiCad drops such a
    file whole. Returns the rule's name."""
    dru = path.with_suffix(".kicad_dru")
    name = f"{ref} escape"
    rule = (f'(rule "{name}"\n'
            f"\t(constraint clearance (min {mm:g}mm))\n"
            f"\t(condition \"A.memberOfFootprint('{ref}') || B.memberOfFootprint('{ref}')\"))\n")
    text = dru.read_text(encoding="utf-8") if dru.exists() else ""
    text = re.sub(r'\(rule "' + re.escape(name) + r'"\n(?:\t[^\n]*\n)*', "", text)
    if not re.search(r"^\(version 1\)", text, re.M):
        text = "(version 1)\n" + text
    dru.write_text(text.rstrip("\n") + "\n\n" + rule, encoding="utf-8")
    return name


def _fp_by_ref(doc: list) -> dict[str, list]:
    return {_prop(fp, "Reference"): fp for fp in doc if isinstance(fp, list) and fp and fp[0] == "footprint"}


PAD_FIT = 0.15          # mm: pads this close to the old ones are the same land


def _pad_spots(fp: list, netted: bool = False) -> dict[str, tuple[float, float]]:
    """Each numbered pad's centre on the page, by number (the first of a
    repeated number): KiCad's frame, Y down, a turn counter-clockwise.
    `netted`: only pads on a net, so a peg two libraries number the other
    way round (the TE switch's 3 and 4) does not spoil the fit."""
    at = fp_xy(fp)
    r = math.radians(at[2])
    c, s = math.cos(r), math.sin(r)
    out: dict[str, tuple[float, float]] = {}
    for n in fp:
        if isinstance(n, list) and n and n[0] == "pad" and str(n[1]):
            if netted:
                nn = sx.get(n, "net")
                if nn is None or not str(nn[-1]) or str(nn[-1]).startswith("unconnected-"):
                    continue
            pa = sx.floats(n, "at", 2)
            out.setdefault(str(n[1]), (at[0] + pa[0] * c + pa[1] * s, at[1] - pa[0] * s + pa[1] * c))
    return out


def _pad_fit(old: dict, new: dict) -> tuple[float, float, float]:
    """(dx, dy, worst): the shift taking `new`'s pads onto `old`'s by
    number, and the largest miss left after it."""
    common = [k for k in old if k in new]
    if not common:
        return 0.0, 0.0, math.inf
    dx = sum(old[k][0] - new[k][0] for k in common) / len(common)
    dy = sum(old[k][1] - new[k][1] for k in common) / len(common)
    return dx, dy, max(math.hypot(old[k][0] - new[k][0] - dx, old[k][1] - new[k][1] - dy) for k in common)


def _turn(fp: list, x: float, y: float, rot: float) -> None:
    """Put the footprint at (x, y) on the page, turned to `rot` degrees:
    pads and texts carry the footprint's rotation in their own angle, and
    footprint-embedded zones on `(at ...)` footprints move in board coords."""
    old = fp_xy(fp)
    d = (rot - old[2]) % 360
    set_fp_at(fp, x, y, rot)
    _xform_fp_zones(fp, old, (x, y, rot))
    if d:
        for n in fp:
            if isinstance(n, list) and n and n[0] in ("pad", "property", "fp_text"):
                a = sx.get(n, "at")
                if a is not None:
                    vals = [float(v) for v in a[1:4]] + [0.0] * (3 - len(a[1:4]))
                    a[1:] = [vals[0], vals[1], round((vals[2] + d) % 360, 4)]


def apply_moves(path: Path, commands: list[tuple], out: Path, blocks: dict[str, list[str]] | None = None, b=None):
    """put / move / rot on a KiCad board, commands parsed and expanded by
    pcb.edit (put REF X Y [DEG], move REF DX DY, rot REF DEG) in the
    board frame, mm, Y up, degrees counter-clockwise. Copper follows the parts that moved
    (`carry`): a moved pad's own-net copper that reaches no part
    that stayed moves whole; where it does reach one, only the pad's stubs
    and the via at their end go, and each track left hanging is named,
    not dropped. `side` is refused: a flip in KiCad mirrors every item,
    which is KiCad's to do. `b`: path as loaded, when the caller holds it (read, not changed)."""
    from .edit import Move
    b = load(path) if b is None else b
    # one parse and one write a call: the tree b was read from is this writer's own from here, the
    # board after the footprints turn is read from the tree, not from a file written for it, and the
    # tree written is kept as the written text's parse. On the 547-part routed interface board that
    # was three parses of 16 MB and two writes of it, 4 s of a put
    doc = _take(path)
    fps = _fp_by_ref(doc)
    stale = frozenset(_seg_key(n) for n in _dangling(doc, b))     # hanging before this verb: not its to drop
    moves = []
    flips: dict[str, str] = {}
    for cmd in commands:
        kind = cmd[0]
        if kind == "drag":
            n_moved = drag(doc, b, cmd[1], cmd[2], cmd[3], cmd[4])
            print(f"  drag ({cmd[1]:g}, {cmd[2]:g}) by ({cmd[3]:g}, {cmd[4]:g}): {n_moved} via and track end(s) moved")
            continue
        if kind == "locknet":
            n = lock_net(doc, cmd[1], cmd[2])
            print(f"  {'lock' if cmd[2] else 'unlock'} net {cmd[1]}: {n} track(s) and via(s)")
            continue
        ref = cmd[1]
        fp = fps.get(ref)
        if fp is None:
            raise SystemExit(f"no component {ref!r}")
        if kind == "lock":
            # KiCad's own lock: put refuses it, tuck leaves it -- a panel
            # connector stays where it was put while its block is tucked
            # around it (output-board)
            node = sx.get(fp, "locked")
            if cmd[2]:
                if node is None:
                    fp.insert(next(i for i, n in enumerate(fp) if isinstance(n, list) and n and n[0] == "at"), ["locked", "yes"])
                else:
                    node[1:] = ["yes"]
            elif node is not None:
                fp.remove(node)
            x, y, rot = fp_xy(fp)
            side_now = "Bottom" if sx.get(fp, "layer") is not None and str(sx.get(fp, "layer")[1]) == "B.Cu" else "Top"
            moves.append(Move(ref, (x, -y, rot, side_now), (x, -y, rot, side_now + (" locked" if cmd[2] else " unlocked"))))
            continue
        if sx.get(fp, "locked") is not None and str(sx.get(fp, "locked")[1]) == "yes":
            raise SystemExit(f"{ref} is locked; `pcb put ... \"unlock {ref}\"` if it is meant to move")
        x, y, rot = fp_xy(fp)
        side_now = "Bottom" if sx.get(fp, "layer") is not None and str(sx.get(fp, "layer")[1]) == "B.Cu" else "Top"
        before = (x, -y, rot, side_now)
        want_side = side_now
        if kind == "put":
            nx, ny, deg = cmd[2], -cmd[3], (cmd[4] if cmd[4] is not None else rot)
            if cmd[5]:
                want_side = cmd[5].capitalize()
        elif kind == "move":
            nx, ny, deg = x + cmd[2], y - cmd[3], rot
        elif kind == "rot":
            nx, ny, deg = x, y, cmd[2]
        elif kind == "side":
            nx, ny, deg = x, y, rot
            want_side = cmd[2].capitalize()
        else:
            raise SystemExit(f"unknown command {kind!r}")
        _turn(fp, nx, ny, deg)
        if want_side != side_now:
            flips[ref] = want_side
        moves.append(Move(ref, before, (nx, -ny, deg % 360, want_side)))
    moved_refs = {m.ref for m in moves if m.before[:3] != m.after[:3]}
    if moved_refs:
        rep = carry(doc, b, load(out, _settled(doc)), moved_refs)
        if rep["segments"] or rep["vias"]:
            print(f"  copper followed on the moved pads' own nets: {rep['segments']} track(s) and {rep['vias']} via(s) moved whole")
        if rep["tees"]:
            print(f"  {rep['tees']} track(s) split where another ended on them, so the T moves as a joint")
        if rep.get("keepouts"):
            print(f"  {rep['keepouts']} keepout(s) inside the block moved with it")
        if rep["left"]:
            print(f"  DANGLES: {len(rep['left'])} track(s) left where they were, cut off from copper that moved; lay each again (pcb wire, or strip and route):")
            for net, lay, (ax, ay), (bx, by) in rep["left"]:
                print(f"    [{net}] {lay} ({ax:.3f}, {ay:.3f}) to ({bx:.3f}, {by:.3f})")
    write_parsed(out, doc)
    if stale:
        print(f"  {len(stale)} track(s) were hanging before this move and are left as they were")
    if flips:
        set_sides(out, flips, out)                # KiCad's own flip, about each part's position
    return moves


def apply_tuck(path: Path, results, width_mm: float, out: Path) -> None:
    """Each tucked part to its result; a segment per wire, KiCad's own
    form for a routed track."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    fps = _fp_by_ref(doc)
    stale = frozenset(_seg_key(n) for n in _dangling(doc, load(path)))     # hanging before this verb: not its to drop
    ids = _Ids(f"tuck:{out.stem}:{len(doc)}", doc)
    for x in results:
        if not x.moved or x.ref not in fps:
            continue
        _turn(fps[x.ref], x.where[0], -x.where[1], x.where[2])
    last = max((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] in ("footprint", "segment")), default=len(doc) - 1)
    # the net in the board's own form: by id under a net table, by name where
    # KiCad 10's own save left none. By id on the dock, the tucked wires read
    # as nets "23", "28", "29" and "38", to be deleted by hand
    has_table = any(isinstance(n, list) and n and n[0] == "net" and len(n) > 2 for n in doc)
    names = _net_table(doc)
    new = []
    for x in results:
        for w in x.wires:
            net, lay, pts = w[0], w[5], w[7]
            net_node = ["net", int(net)] if has_table else ["net", Str(names.get(int(net), ""))]
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                # unlocked: a router may move the run
                new.append(["segment", ["start", *nm_xy(ax, -ay)], ["end", *nm_xy(bx, -by)], ["width", round(width_mm, 4)],
                            ["layer", Str("F.Cu" if lay == 0 else "B.Cu")], net_node, ["uuid", ids()]])
    doc[last + 1:last + 1] = new
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    if _drop_dangling(doc, load(out), keep=stale):
        out.write_text(dump(doc) + "\n", encoding="utf-8")


def _net_table(doc: list) -> dict[int, str]:
    """Net id -> name. A board KiCad 10 saved itself has no table and names nets on the pads; those get ids here."""
    nets = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    by_name = {v: k for k, v in nets.items()}
    for fp in doc:
        if isinstance(fp, list) and fp and fp[0] == "footprint":
            for pnode in fp:
                if isinstance(pnode, list) and pnode and pnode[0] == "pad":
                    n = sx.get(pnode, "net")
                    if n is not None and len(n) > 1 and isinstance(n[1], sx.Str) and str(n[1]) and str(n[1]) not in by_name:
                        by_name[str(n[1])] = max(nets, default=0) + 1
                        nets[by_name[str(n[1])]] = str(n[1])
    return nets


def _local_pads(fp: list) -> dict[str, tuple[float, float]]:
    """Pad number -> (x, y) in the footprint's own frame (KiCad Y down)."""
    out = {}
    for pnode in fp:
        if isinstance(pnode, list) and pnode and pnode[0] == "pad" and str(pnode[1]):
            at = sx.floats(pnode, "at")
            if at:
                out[str(pnode[1])] = (at[0], at[1])
    return out


def _fit(local: dict[str, tuple[float, float]], target: dict[str, tuple[float, float]], deg: float) -> tuple[float, float, float]:
    """(x, y, worst) placing the footprint turned `deg` so its pads land
    on `target` (page frame, Y down), matched by pad number: the
    translation is the mean offset, worst the largest pad miss."""
    common = [n for n in local if n in target]
    a = math.radians(deg); c, s = math.cos(a), math.sin(a)
    R = lambda lx, ly: (lx * c + ly * s, -lx * s + ly * c)
    if not common:
        return 0.0, 0.0, float("inf")
    mx = sum(target[n][0] - R(*local[n])[0] for n in common) / len(common)
    my = sum(target[n][1] - R(*local[n])[1] for n in common) / len(common)
    worst = max(math.hypot(mx + R(*local[n])[0] - target[n][0], my + R(*local[n])[1] - target[n][1]) for n in common)
    return mx, my, worst


RULES_DIR = Path(__file__).resolve().parents[1] / "rules"


def rules_template(name: str) -> dict:
    """A rules template by name (pcb/rules/NAME.json) or by path."""
    import json
    p = Path(name)
    if not p.exists():
        p = RULES_DIR / f"{name}.json"
    if not p.exists():
        have = ", ".join(q.stem for q in sorted(RULES_DIR.glob("*.json")))
        raise SystemExit(f"no rules template {name!r}; in {RULES_DIR}: {have or 'none'}")
    return json.loads(p.read_text())


def empty_board(path: Path) -> None:
    """A board with nothing on it, for KiCad's "Import Settings from
    Another Board", which picks a .kicad_pcb and reads the project beside
    it (a .kicad_pro alone cannot be picked)."""
    doc = ["kicad_pcb", ["version", VERSION], ["generator", Str("pcb")], ["generator_version", Str("0.1")],
           ["general", ["thickness", 1.6], ["legacy_teardrops", "no"]], ["paper", Str("A4")],
           ["layers"] + [[str(l[0]), Str(l[1]), l[2]] + ([Str(l[3])] if len(l) > 3 else []) for l in LAYERS],
           ["setup", ["pad_to_mask_clearance", 0], ["allow_soldermask_bridges_in_footprints", "no"], ["tenting", "front", "back"]],
           ["net", 0, Str("")], ["embedded_fonts", "no"]]
    path.write_text(dump(doc) + "\n", encoding="utf-8")


def set_mask_expansion(board: Path, mm: float) -> bool:
    """Board Setup's solder mask expansion (the board's setup
    pad_to_mask_clearance) set to `mm`, the rest of the file untouched.
    True when the file changed."""
    text = board.read_text(encoding="utf-8")
    val = f"{mm:g}"
    pat = re.compile(r"\(pad_to_mask_clearance\s+[-0-9.eE]+\)")
    if pat.search(text):
        new = pat.sub(f"(pad_to_mask_clearance {val})", text, count=1)
    elif re.search(r"\(setup\b", text):
        new = re.sub(r"\(setup\b", f"(setup\n    (pad_to_mask_clearance {val})", text, count=1)
    else:
        raise SystemExit(f"{board.name}: no setup section to hold the mask expansion")
    if new == text:
        return False
    board.write_text(new, encoding="utf-8")
    return True


def floors(pro: Path) -> dict:
    """The copper minimums KiCad's DRC will read out of this project:
    board.design_settings.rules. Empty when the file is missing, is not
    JSON, or carries no track floor -- KiCad then falls back to its own
    defaults and judges the copper by those."""
    import json
    try:
        r = json.loads(pro.read_text()).get("board", {}).get("design_settings", {}).get("rules", {})
    except (OSError, ValueError, AttributeError):
        return {}
    return r if isinstance(r, dict) and r.get("min_track_width") else {}


def apply_rules(pro: Path, t: dict, said: dict | None = None) -> list[str]:
    """The template's floors, severities and default net class into the
    project beside the board, everything else in it kept; a project that
    is not there yet is made. `said`: the circuit file's own Default class
    numbers, laid over the template's (thermo's 0.15 clearance for a 0.4 mm
    QFN). Returns what was set, one line each."""
    import json
    d = json.loads(pro.read_text()) if pro.exists() else {"meta": {"filename": pro.name, "version": 3}}
    ds = d.setdefault("board", {}).setdefault("design_settings", {})
    ds.setdefault("rules", {}).update(t.get("rules", {}))
    ds.setdefault("rule_severities", {}).update(t.get("rule_severities", {}))
    if "solder_mask_min_width" in t:
        ds.setdefault("defaults", {})["solder_mask_min_width"] = t["solder_mask_min_width"]
    ns = d.setdefault("net_settings", {})
    classes = ns.setdefault("classes", [])
    dflt = next((c for c in classes if c.get("name") == "Default"), None)
    if dflt is None:
        dflt = {"name": "Default", "bus_width": 12, "wire_width": 6, "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1,
                "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647}
        classes.insert(0, dflt)
    dflt.update(t.get("default_class", {}))
    dflt.update(said or {})
    # a class whose via is under the template's floor takes the Default class's
    # via: the control board's classes kept a hand-set 0.45 / 0.2 under a 0.6 / 0.3 floor
    r = t.get("rules", {})
    raised = []
    for c in classes:
        if c is dflt or "via_diameter" not in c:
            continue
        if (c["via_diameter"] < r.get("min_via_diameter", 0) - 1e-9
                or c.get("via_drill", 0) < r.get("min_through_hole_diameter", 0) - 1e-9):
            raised.append(f"{c.get('name')} {U.via(c['via_diameter'], c.get('via_drill', 0))}")
            c["via_diameter"], c["via_drill"] = dflt.get("via_diameter"), dflt.get("via_drill")
    ns.setdefault("meta", {})["version"] = 4
    pro.write_text(json.dumps(d, indent=2) + "\n")
    m = lambda v: U.mil(v) if isinstance(v, (int, float)) else "unset"
    vm = lambda d, h: U.via(d, h) if isinstance(d, (int, float)) and isinstance(h, (int, float)) else f"{d} / {h} mm"
    return [f"rules: under the via floor, given the Default class's via: {', '.join(raised)}"] * bool(raised) + [f"rules {t.get('name', pro.stem)}: clearance {m(r.get('min_clearance'))}, track {m(r.get('min_track_width'))}, hole clearance {m(r.get('min_hole_clearance'))}, "
            f"edge {m(r.get('min_copper_edge_clearance'))}, via {vm(r.get('min_via_diameter'), r.get('min_through_hole_diameter'))} (diameter/hole), ring {m(r.get('min_via_annular_width'))}, spokes {r.get('min_resolved_spokes')}",
            f"rules: Default class {m(dflt.get('track_width'))} track, {m(dflt.get('clearance'))} clearance, "
            f"via {vm(dflt.get('via_diameter'), dflt.get('via_drill'))}" + (" (the circuit file's)" if said else ""),
            "rules: ignored: " + ", ".join(sorted(k for k, v in t.get("rule_severities", {}).items() if v == "ignore"))]


def _board_names(nl: Netlist, circuit_nets: list) -> dict[str, str]:
    """{circuit net name: the board's name for it}, found by a pin the two
    share. A net the sheet draws as wire alone has no label, and KiCad
    names it after a pin (POWERIN_VIN_RAW is Net-(J5-Pad1))."""
    pin_net = {(ref, pin): name for name, nodes in nl.nets.items() for ref, pin, _ in nodes}
    by_fn = {(ref, fn.lower().replace(" ", "").replace("_", "")): pin for (ref, pin), fn in nl.pinfunction.items()}
    out = {}
    for cname, pins in circuit_nets:
        for p in pins:
            ref, _, pin = p.partition(".")
            if (ref, pin) not in pin_net:
                pin = by_fn.get((ref, pin.lower().replace(" ", "").replace("_", "")), pin)
            if (ref, pin) in pin_net:
                out[cname] = pin_net[(ref, pin)]
                break
    return out


def apply_classes(pro: Path, classes: list, nl: Netlist, circuit_nets: list) -> list[str]:
    """The circuit file's `class` lines into the project beside the board:
    each class in net_settings.classes (Default's other settings as the
    base), its nets and globs in netclass_patterns. A circuit net the board
    knows by another name is written under the board's name too. A class
    line naming no nets sets that class's numbers only (Default). Patterns
    for other classes are kept. Returns what was written, one line each."""
    import fnmatch
    if not classes:
        return []
    d = json.loads(pro.read_text()) if pro.exists() else {"meta": {"filename": pro.name, "version": 3}}
    ns = d.setdefault("net_settings", {})
    have = ns.setdefault("classes", [])
    dflt = next((c for c in have if c.get("name") == "Default"), None)
    if dflt is None:
        dflt = {"name": "Default", "bus_width": 12, "wire_width": 6, "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1,
                "clearance": 0.1778, "track_width": 0.1778, "via_diameter": 0.6, "via_drill": 0.3,
                "diff_pair_gap": 0.25, "diff_pair_width": 0.2, "diff_pair_via_gap": 0.25,
                "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647}
        have.insert(0, dflt)
    alias = _board_names(nl, circuit_nets)
    board = set(nl.nets)
    ours = {name for name, _, _ in classes}
    pats = [pe for pe in (ns.get("netclass_patterns") or []) if pe.get("netclass") not in ours]
    lines = []
    for prio, (name, nums, nets) in enumerate(classes):
        cl = next((c for c in have if c.get("name") == name), None)
        if cl is None:
            cl = {k: v for k, v in dflt.items() if k != "name"}
            cl["name"] = name
            have.append(cl)
        was = (cl.get("via_diameter"), cl.get("via_drill"))
        cl.update(nums)
        if name != "Default":
            cl["priority"] = prio
        # a class via under the board's floor never stands (routing.md, the rules template): Default keeps the
        # via it had (the house's), another class takes Default's (buttons r1: the circuit file's
        # Default via 17.7/7.9 mil printed after "rules: Default class ... via 32/16 mil", under a 23.6/11.8 floor)
        fl = (d.get("board", {}).get("design_settings", {}).get("rules", {}) or {})
        vd, vh = cl.get("via_diameter", 0) or 0, cl.get("via_drill", 0) or 0
        if ("via_diameter" in nums or "via_drill" in nums) and (vd < fl.get("min_via_diameter", 0) - 1e-9
                                                                or vh < fl.get("min_through_hole_diameter", 0) - 1e-9):
            to = was if name == "Default" else (dflt.get("via_diameter"), dflt.get("via_drill"))
            if to[0] and to[1]:
                lines.append(f"class {name}: via {U.via(vd, vh)} is under the board's floor "
                             f"{U.via(fl.get('min_via_diameter', 0), fl.get('min_through_hole_diameter', 0))}: "
                             f"{'it keeps the via it had' if name == 'Default' else 'given the Default class via'}, {U.via(*to)}; "
                             f"the circuit file's class line wants a via at the floor or over")
                cl["via_diameter"], cl["via_drill"] = to
                nums = {k: v for k, v in nums.items() if k not in ("via_diameter", "via_drill")}
        got, missing = [], []
        for w in nets:
            hits = {alias[c] for c in alias if fnmatch.fnmatchcase(c, w)} | {b for b in board if fnmatch.fnmatchcase(b, w)}
            if not hits:
                missing.append(w)
            writes = [w] + sorted(h for h in hits if not fnmatch.fnmatchcase(h, w))
            for q in writes:
                pats.append({"netclass": name, "pattern": q})
            got += sorted(hits)
        via = (f", via {U.via(nums['via_diameter'], nums['via_drill'])}" if "via_drill" in nums else f", via {U.mil(nums['via_diameter'])}") if "via_diameter" in nums else ""
        clr = f", clearance {U.mil(nums['clearance'])}" if "clearance" in nums else ""
        lines.append(f"class {name}: {U.mil(nums['track_width'])} track{clr}{via}" + (f"; {len(got)} net(s): " + " ".join(got) if nets else ""))
        if missing:
            lines.append(f"class {name}: no net on the board matches " + " ".join(missing))
    ns["netclass_patterns"] = pats
    ns.setdefault("meta", {})["version"] = 4
    pro.write_text(json.dumps(d, indent=2) + "\n")
    return lines


# ---------------------------------------------------------------- side: KiCad's own flip

KICAD_PY = Path(os.environ.get("KICAD_PYTHON") or "/usr/lib/kicad/bin/python3")


_TEN_COPIES: dict[str, Path] = {}
_TEN_SAID: set[str] = set()


def for_kicad_python(board: Path) -> Path:
    """The board as KiCad 10.0.6's own Python (pcbnew) can load it. A board
    saved by the pinned 10.99 build is refused by 10.0.6, so it goes through
    the pinned cli's `pcb downgrade --target 10.0` into a scratch copy, which
    is what the script reads (the downgrade was lossless on pots:
    token for token the 10 file's shape, the same DRC). What such a script
    writes out is a 10.0-format board, said once per file. The bridge for
    what still runs pcbnew: cleanup's snap (connectivity anchors, which the
    API does not give) and KiKit (fab, panel); the rest run on kipy."""
    board = Path(board)
    v = file_version(board)
    if not (v and v > TEN_FORMATS[".kicad_pcb"]):
        return board
    key = str(board.resolve())
    try:
        st = board.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        return board
    hit = _TEN_COPIES.get(key)
    if hit and hit[1] == stamp and hit[0].exists():
        return hit[0]
    exe = pinned_cli()
    if not exe:
        raise SystemExit(f"{board.name} was saved by KiCad 10.99 (version {v}); KiCad 10.0.6's Python cannot read it and the pinned "
                         f"build's kicad-cli is not here to downgrade a copy (KICAD11_CLI names it)")
    d = Path(tempfile.mkdtemp(prefix="pcb-ten-"))
    copy = d / board.name
    for sfx in (".kicad_pro", ".kicad_prl", ".kicad_dru"):
        side = board.with_suffix(sfx)
        if side.exists():
            shutil.copy(side, copy.with_suffix(sfx))
    r = subprocess.run([exe, "pcb", "downgrade", "--target", "10.0", "-o", str(copy), str(board)],
                       capture_output=True, text=True, timeout=300, env=kicad_env())
    if r.returncode != 0 or not copy.exists():
        raise SystemExit(f"pcb downgrade failed on {board.name}: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['no output']}")
    if key not in _TEN_SAID:
        _TEN_SAID.add(key)
        print(f"  {board.name} was saved by KiCad 10.99: KiCad 10.0.6's Python works on a downgraded copy; what it writes is in the 10.0 format")
    _TEN_COPIES[key] = (copy, stamp)
    return copy


def kicad_python() -> Path | None:
    """KiCad 10's bundled Python with pcbnew: the board editor's own code
    (cleanup's snap, KiKit). The Braid build has no pcbnew (upstream removed
    the SWIG bindings), so its kicad-python (kicad-gs/, kipy only) is never
    this one; None on a machine whose only KiCad is the Braid build."""
    import os
    for c in (os.environ.get("KICAD_PYTHON"), str(KICAD_PY), shutil.which("kicad10-python"), shutil.which("kicad-python")):   # the cloud's AppImage shims
        if c and Path(c).exists() and not _braid_python(Path(c)):
            return Path(c)
    return None


def _braid_python(p: Path) -> bool:
    """The Braid build's kicad-python: kicad-cli and python/ beside it."""
    d = p.resolve().parent
    return (d / "kicad-cli").exists() and (d / "python" / "bin").is_dir()


# The installed Braid build carries its own kipy (kicad-gs/kicad-python, built from its protos): first.
# The old kipy venv (cloud/bootstrap.sh --only kipy) after it.
KIPY_PY = next((c for c in [t / "kicad-python" for t in BRAID_TREES] +
                           [Path(__file__).resolve().parents[2] / "vendor" / "kipy-venv" / "bin" / "python",
                            Path.home() / "tools" / "vendor" / "kipy-venv" / "bin" / "python"] if c.exists()),
               Path(__file__).resolve().parents[2] / "vendor" / "kipy-venv" / "bin" / "python")   # a worktree reads the checkout's
NO_KIPY = ("kipy not found: the Braid build and its kipy do the editor's own work here (bin/setup-kicad installs both: "
           "kicad-gs/kicad-cli and kicad-gs/kicad-python); KIPY_PYTHON and KICAD11_CLI name them")


def kipy_python() -> Path | None:
    """The kipy venv's python (KIPY_PYTHON, else vendor/kipy-venv): kicad-python
    built against the pinned master's protos (kipy).
    None when it or the pinned build's kicad-cli is missing."""
    for c in (os.environ.get("KIPY_PYTHON"), str(KIPY_PY)):
        if c and Path(c).exists() and pinned_cli():
            return Path(c)
    return None


def kipy_run(script: str, board: Path, *args, writes: Path | None = None, timeout: int = 900) -> subprocess.CompletedProcess:
    """A kicad_py script run with kipy's python on the pinned build's headless
    server: `script BOARD ARGS...`, the editor's own settings folder (kicad_env).
    The pinned build saves in its own format, so a board the script `writes`
    is downgraded back to 10.0 when `board` came in as a 10.0 file: a verb
    never changes a design's format. Raises when kipy is not here."""
    py = kipy_python()
    if py is None:
        # No pinned build (a machine with only the 10.0 release, the cloud
        # workspace): a script with a pcbnew twin, kicad_py/NAME_pcbnew.py,
        # runs on KiCad 10's own Python on a 10.0-format board instead.
        twin = Path(__file__).parent / "kicad_py" / script.replace(".py", "_pcbnew.py")
        kpy = kicad_python()
        if twin.exists() and kpy is not None:
            cmd = [str(kpy), str(twin), str(for_kicad_python(Path(board)))] + [str(a) for a in args]
            return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        raise SystemExit(NO_KIPY)
    v = file_version(board)
    env = kicad_env()
    env["KICAD11_CLI"] = pinned_cli()
    cmd = [str(py), str(Path(__file__).parent / "kicad_py" / script), str(board)] + [str(a) for a in args]
    # Its own process group: a timeout or a Ctrl-C ends the script and the
    # api-server it started together, so no server lives on holding the lock
    # beside the board (lib/kicad_lock.py).
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except BaseException:
        _end_group(p)
        kicad_lock().clear(board)
        raise
    r = subprocess.CompletedProcess(cmd, p.returncode, out, err)
    if writes is not None and writes.exists() and v and v <= TEN_FORMATS[".kicad_pcb"] and not house_braid():
        ten_format(writes)
    return r


def _end_group(p: subprocess.Popen) -> None:
    """SIGTERM to the process group `p` leads (its api-server closes cleanly
    and takes its locks), SIGKILL after 5 s."""
    import signal
    import time
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 2)):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        end = time.monotonic() + wait
        while time.monotonic() < end:
            p.poll()                                           # reap the script, so only live members count
            try:
                os.killpg(p.pid, 0)
            except (ProcessLookupError, PermissionError):
                return
            time.sleep(0.05)


def kicad_lock():
    """lib/kicad_lock.py: KiCad's lock files and our orphaned headless servers."""
    import importlib.util
    here = Path(__file__).resolve()
    src = next(p for p in (here.parents[2] / "lib" / "kicad_lock.py",
                           Path(os.path.expanduser("~/tools/lib/kicad_lock.py"))) if p.is_file())
    spec = importlib.util.spec_from_file_location("pcb_kicad_lock", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ten_format(board: Path) -> None:
    """`board` rewritten in 10.0's format when the pinned build saved it (the
    pinned cli's pcb downgrade --target 10.0; lossless on pots)."""
    v = file_version(board)
    if not (v and v > TEN_FORMATS[".kicad_pcb"]):
        return
    d = Path(tempfile.mkdtemp(prefix="pcb-ten-"))
    try:
        copy = d / board.name
        r = subprocess.run([pinned_cli(), "pcb", "downgrade", "--target", "10.0", "-o", str(copy), str(board)],
                           capture_output=True, text=True, timeout=300, env=kicad_env())
        if r.returncode != 0 or not copy.exists():
            raise SystemExit(f"pcb downgrade failed on {board.name}: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['no output']}")
        shutil.copy(copy, board)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def flip(board: Path, refs: list[str], out: Path) -> list[str]:
    """Put each ref on the other side with KiCad's own flip (FOOTPRINT::Flip
    about the footprint's position, left-right, through the pinned build's
    FlipItems), so the file holds exactly what the editor would have
    written: layer B.Cu, the geometry mirrored in x, the rotation turned to
    180 - r, every layer swapped front for back. Measured against
    pcbnew's pad positions; the IPC flip matched it pad for pad on pots.
    Returns the refs flipped. Refuses without kipy: a flip
    re-implemented here would be a guess at the editor."""
    if not refs:
        if out != board:
            out.write_bytes(board.read_bytes())
        return []
    r = kipy_run("flip.py", board, out, *refs, writes=out, timeout=300)
    if r.returncode != 0:
        raise SystemExit(f"KiCad's flip failed: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['no output']}")
    missing = [l for l in r.stderr.splitlines() if l.startswith("no footprint")]
    if missing:
        raise SystemExit("; ".join(missing))
    return r.stdout.strip().split()





def stackup_node(st: dict) -> list:
    """The template's stackup as KiCad's (stackup ...) node, field for
    field as pcbnew writes one: (layer NAME (type ...) (thickness ...)
    (material ...) (epsilon_r ...) (loss_tangent ...))."""
    node = ["stackup"]
    for l in st["layers"]:
        row = ["layer", Str(l["name"]), ["type", Str(l["type"])]]
        for k in ("thickness", "material", "epsilon_r", "loss_tangent"):
            if k in l:
                row.append([k, Str(l[k]) if isinstance(l[k], str) else l[k]])
        node.append(row)
    node += [["copper_finish", Str(st.get("copper_finish", "None"))], ["dielectric_constraints", "no"]]
    return node


def set_layers(path: Path, out: Path, count: int, template: dict) -> dict:
    """The board to `count` copper layers in place with KiCad's own model
    (kicad_py/layers.py on the pinned build's API), then the template's
    stackup written into its setup. SetBoardEnabledLayers adds In1.Cu and
    In2.Cu to the layers table and leaves every track, via, pad and zone
    where it was; a through-hole pad not on every copper layer is put on all
    of them (KiCad's *.Cu pads already are), and a through via spans them by
    definition. The stackup has no write in the API, so it goes in as the
    (stackup ...) node pcbnew writes, and KiCad reads the board back to
    check: the layer count, every through pad and via on every copper layer;
    the thickness is the file's. Refuses a count its stackup does not have."""
    import json
    st = template.get("stackup")
    if not st:
        raise SystemExit(f"layers: rules template {template.get('name')!r} carries no stackup; jlc-4layer does")
    n_cu = sum(1 for l in st["layers"] if l["type"] == "copper")
    if n_cu != count:
        raise SystemExit(f"layers {count}: the {st.get('name')} stackup has {n_cu} copper layers")
    r = kipy_run("layers.py", path, out, count, writes=out, timeout=300)
    if r.returncode != 0 or not r.stdout.strip():
        raise SystemExit(f"KiCad's layer change failed: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['no output']}")
    rep = json.loads(r.stdout.strip().splitlines()[-1])
    doc = sx.parse(out.read_text(encoding="utf-8"))[0]
    setup = sx.get(doc, "setup")
    old = sx.get(setup, "stackup")
    if old is not None:
        setup.remove(old)
    setup.insert(1, stackup_node(st))
    gen = sx.get(doc, "general")
    th = sx.get(gen, "thickness") if gen is not None else None
    if th is not None:
        th[1] = st["thickness"]
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    r = kipy_run("layers.py", out, "--check", timeout=300)
    if r.returncode != 0 or not r.stdout.strip():
        raise SystemExit(f"KiCad could not read the board back: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['no output']}")
    rep["check"] = json.loads(r.stdout.strip().splitlines()[-1])
    rep["check"]["thickness"] = float(th[1]) if th is not None else None
    rep["stackup"] = st
    return rep


def sides(board: Path) -> dict[str, str]:
    """ref -> 'Top' | 'Bottom' from the footprint layer."""
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    out = {}
    for fp in doc:
        if isinstance(fp, list) and fp and fp[0] == "footprint":
            lay = sx.get(fp, "layer")
            out[_prop(fp, "Reference")] = "Bottom" if lay is not None and str(lay[1]) == "B.Cu" else "Top"
    return out


def set_sides(board: Path, want: dict[str, str], out: Path) -> list[str]:
    """Flip whichever refs are not on the side asked for. Returns them."""
    have = sides(board)
    todo = [r for r, s in want.items() if r in have and have[r] != s.capitalize()]
    return flip(board, todo, out)


def bottom_refs(circuit: Path | None) -> list[str]:
    """Refs whose part line says side=bottom."""
    out = []
    if circuit and Path(circuit).exists():
        for line in Path(circuit).read_text().splitlines():
            w = line.split("#")[0].split()
            if w and w[0] == "part" and "side=bottom" in w[2:]:
                out.append(w[1])
    return out


def fit_rect(path: Path, margin: float = 0.0) -> tuple[float, float, float, float]:
    """The rectangle round every footprint's courtyard plus `margin` mm, file
    frame (x0, y0, x1, y1), each side rounded out to 0.01 mm."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    ext = [e for fp in _fp_by_ref(doc).values() if (e := _fp_courtyard(fp)) is not None]
    if not ext:
        raise SystemExit(f"{path.name}: no footprint has a courtyard to fit the outline round")
    x0, y0 = min(e[0] for e in ext) - margin, min(e[1] for e in ext) - margin
    x1, y1 = max(e[2] for e in ext) + margin, max(e[3] for e in ext) + margin
    return (math.floor(x0 * 100 + 1e-6) / 100, math.floor(y0 * 100 + 1e-6) / 100,
            math.ceil(x1 * 100 - 1e-6) / 100, math.ceil(y1 * 100 - 1e-6) / 100)


def lock_net(doc: list, net: str, lock: bool = True) -> int:
    """KiCad's lock on every segment, arc and via of `net`, or off again;
    how many. The lock goes after a track's width, where KiCad writes it.
    pcb cleanup leaves locked copper. The control board's
    horns, routed alone on their own layers before the near runs."""
    ids = {str(n[2]): int(n[1]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    if net not in ids and not any(isinstance(n, list) and n and n[0] in ("segment", "arc", "via")
                                  and sx.get(n, "net") is not None and str(sx.get(n, "net")[1]) == net for n in doc):
        raise SystemExit(f"no net {net!r} with copper on this board")
    count = 0
    for n in doc:
        if not (isinstance(n, list) and n and n[0] in ("segment", "arc", "via")):
            continue
        nn = sx.get(n, "net")
        if nn is None or not (str(nn[1]) == net or (net in ids and str(nn[1]) == str(ids[net]))):
            continue
        old = sx.get(n, "locked")
        if old is not None:
            n.remove(old)
        if lock:
            at = next(i for i, q in enumerate(n) if isinstance(q, list) and q and q[0] == ("width" if n[0] != "via" else "layers")) + 1
            n.insert(at, ["locked", "yes"])
        count += 1
    return count


def lock_laid(path: Path, out: Path) -> dict[str, int]:
    """KiCad's lock on every track, arc and via not yet locked (lock_net);
    {net: how many}. An explicit ask (pcb wire --lock)."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    names = _net_table(doc)
    count: dict[str, int] = {}
    for n in doc:
        if not (isinstance(n, list) and n and n[0] in ("segment", "arc", "via")) or sx.get(n, "locked") is not None:
            continue
        nn = sx.get(n, "net")
        v = str(nn[1]) if nn is not None and len(nn) > 1 else ""
        name = names.get(int(v), v) if v.lstrip("-").isdigit() else v
        at = next((i for i, q in enumerate(n) if isinstance(q, list) and q and q[0] == ("width" if n[0] != "via" else "layers")), None)
        if at is None:
            continue
        n.insert(at + 1, ["locked", "yes"])
        count[name or "(no net)"] = count.get(name or "(no net)", 0) + 1
    if count or out != path:
        out.write_text(dump(doc) + "\n", encoding="utf-8")
    return count


def rect(path: Path, out: Path, w: float, h: float, x0: float = 0.0, y0: float = 0.0) -> None:
    """A plain rectangle outline on a KiCad board, W x H mm from (x0, y0),
    default (0, 0), in KiCad's own frame (Y down, so the board spans y
    y0..y0+H); every other Edge.Cuts item goes. Parts and tracks are left
    where they are (the output-board board: the seed's
    placeholder replaced before the first put; a hand-drawn
    loose lines replaced by one rectangle round the parts, --fit)."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    def on_edge(n):
        if not (isinstance(n, list) and n and str(n[0]).startswith("gr_")):
            return False
        lay = sx.get(n, "layer")
        return lay is not None and str(lay[1]) == "Edge.Cuts"
    kept = [n for n in doc if not on_edge(n)]
    ids = _Ids(f"rect:{w}:{h}")
    new = ["gr_rect", ["start", round(x0, 3), round(y0, 3)], ["end", round(x0 + w, 3), round(y0 + h, 3)], ["stroke", ["width", 0.1], ["type", "default"]],
           ["fill", "no"], ["layer", Str("Edge.Cuts")], ["uuid", ids()]]
    # before the groups and the trailing embedded_fonts, where the seed puts it
    tail = next((i for i, n in enumerate(kept) if isinstance(n, list) and n and n[0] in ("group", "embedded_fonts")), len(kept))
    kept.insert(tail, new)
    doc[:] = kept
    out.write_text(dump(doc) + "\n", encoding="utf-8")

def outline_loops(path: Path, out: Path, outer, cutouts=(), holes=()) -> dict:
    """A STEP body's outline (step.Outline: the outer loop, the cutouts,
    the round holes) on a KiCad board in place of every Edge.Cuts item:
    lines and arcs, a sampled edge as its chords, a hole as an Edge.Cuts
    circle. The STEP's X and Y are the board frame (Y up), so a point of
    the CAD model is the same point on the board. Parts and tracks are
    left where they are."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    def on_edge(n):
        if not (isinstance(n, list) and n and str(n[0]).startswith("gr_")):
            return False
        lay = sx.get(n, "layer")
        return lay is not None and str(lay[1]) == "Edge.Cuts"
    kept = [n for n in doc if not on_edge(n)]
    ids = _Ids(f"step-outline:{path.name}")
    stroke = ["stroke", ["width", 0.1], ["type", "default"]]
    k = lambda q: [round(q[0], 4), round(-q[1], 4)]
    new, count = [], {"line": 0, "arc": 0, "chord": 0}
    for loop in [outer, *cutouts]:
        for e in loop.edges:
            if e.kind == "arc":
                a, m, b = e.pts
                new.append(["gr_arc", ["start", *k(a)], ["mid", *k(m)], ["end", *k(b)], stroke, ["layer", Str("Edge.Cuts")], ["uuid", ids()]])
                count["arc"] += 1
            else:
                for a, b in zip(e.pts, e.pts[1:]):
                    new.append(["gr_line", ["start", *k(a)], ["end", *k(b)], stroke, ["layer", Str("Edge.Cuts")], ["uuid", ids()]])
                    count["line" if e.kind == "line" else "chord"] += 1
    for (cx, cy), d in holes:
        new.append(["gr_circle", ["center", *k((cx, cy))], ["end", round(cx + d / 2, 4), round(-cy, 4)], stroke, ["fill", "no"],
                    ["layer", Str("Edge.Cuts")], ["uuid", ids()]])
    tail = next((i for i, n in enumerate(kept) if isinstance(n, list) and n and n[0] in ("group", "embedded_fonts")), len(kept))
    kept[tail:tail] = new
    doc[:] = kept
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {**count, "holes": len(holes), "cutouts": len(cutouts)}


def _hole_screw(doc: list, ref: str) -> str:
    """M2, M2.5, M3 or M4 from a MountingHole footprint's library name."""
    for fp in doc:
        if isinstance(fp, list) and fp and fp[0] == "footprint" and _prop(fp, "Reference") == ref:
            m = re.search(r"_M(\d(?:\.\d)?)$", str(fp[1]))
            return f"M{m.group(1)}" if m else "M3"
    return "M3"


def chamfer(path: Path, out: Path, legs: float | None = None) -> dict:
    """The four corners of a rectangular outline cut at 45 degrees, each
    chamfer a `legs` mm leg along both edges; with no legs given, the leg is
    set from the corner mounting holes so the hole centre is as far from
    the diagonal as from its two edges, on the board side of it: legs =
    inset * (2 - sqrt 2), 2.34 for a 4 mm inset (;
    the other root, inset *
    (2 + sqrt 2), puts the hole in the cut-off triangle: thwart).
    Refused on an outline that is not one plain rectangle, on a corner with
    no hole (or holes at unequal insets) when legs is not given, on a leg
    longer than half the shorter side, and on a diagonal that reaches a
    hole's courtyard. The rectangle
    (gr_rect or four gr_lines) is replaced by eight Edge.Cuts lines; parts,
    tracks and pours stay, and KiCad clips the pours to the new edge."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    edges = [n for n in doc if isinstance(n, list) and n and str(n[0]).startswith("gr_")
             and (lay := sx.get(n, "layer")) is not None and str(lay[1]) == "Edge.Cuts"]
    kinds = [n[0] for n in edges]
    if not (kinds == ["gr_rect"] or (len(edges) == 4 and all(k == "gr_line" for k in kinds))):
        raise SystemExit(f"chamfer wants one plain rectangle, and this outline is {len(edges)} Edge.Cuts item(s) ({', '.join(kinds)}); "
                         "a board with ears: pcb outline --ears none, then the holes, then --chamfer")
    x0, y0, x1, y1 = _outline_rect(doc)
    W, H = x1 - x0, y1 - y0
    corners = {"tl": (x0, y0, 1, 1), "tr": (x1, y0, -1, 1), "bl": (x0, y1, 1, -1), "br": (x1, y1, -1, -1)}
    holes = []
    for fp in doc:
        if (isinstance(fp, list) and fp and fp[0] == "footprint" and str(fp[1]).startswith("MountingHole:")
                and re.fullmatch(r"H\d+", _prop(fp, "Reference") or "")):
            hx, hy = fp_at(fp, 2)
            holes.append((_prop(fp, "Reference"), hx, hy))
    if legs is None:
        insets = {}
        for name, (cx, cy, sx_, sy_) in corners.items():
            near = [(abs(hx - cx), abs(hy - cy), ref) for ref, hx, hy in holes
                    if (hx - cx) * sx_ >= 0 and (hy - cy) * sy_ >= 0 and abs(hx - cx) < W / 2 and abs(hy - cy) < H / 2]
            near.sort(key=lambda t: t[0] + t[1])
            if not near:
                raise SystemExit(f"chamfer: no mounting hole in the {name} corner; give --chamfer LEGS mm instead, or pcb outline --holes {name}")
            dx, dy, ref = near[0]
            if abs(dx - dy) > 0.05:
                raise SystemExit(f"chamfer: {ref} sits {dx:.2f} mm from one edge and {dy:.2f} from the other; a concentric chamfer wants equal insets")
            insets[name] = dx
        if max(insets.values()) - min(insets.values()) > 0.05:
            raise SystemExit("chamfer: the corner holes have different insets (" + ", ".join(f"{k} {v:.2f}" for k, v in insets.items()) + "); one leg fits one inset")
        inset = sum(insets.values()) / 4
        legs = inset * (2 - math.sqrt(2))
    if legs <= 0 or legs > min(W, H) / 2 - 1e-6:
        raise SystemExit(f"chamfer: a {legs:.2f} mm leg does not fit a {W:g} x {H:g} board (half the shorter side is {min(W, H) / 2:g})")
    L = round(legs, 3)
    # the diagonal x + y = L (corner frame) must stay a hole's courtyard away from every corner hole
    for name, (cx, cy, sx_, sy_) in corners.items():
        for ref, hx, hy in holes:
            u, v = abs(hx - cx), abs(hy - cy)
            if u < W / 2 and v < H / 2:
                d = (u + v - L) / math.sqrt(2)
                r = EAR_CRTYD.get(_hole_screw(doc, ref), 3.45)
                if d < r - 1e-6:
                    raise SystemExit(f"chamfer: a {L:g} mm leg brings the {name} diagonal {d:.2f} mm from {ref}'s centre, {r:g} wanted (its courtyard); "
                                     f"concentric is inset x (2 - sqrt 2) = {(u + v) / 2 * (2 - math.sqrt(2)):.2f} here")
    pts = [(x0 + L, y0), (x1 - L, y0), (x1, y0 + L), (x1, y1 - L), (x1 - L, y1), (x0 + L, y1), (x0, y1 - L), (x0, y0 + L)]
    ids = _Ids(f"chamfer:{path.name}:{L}")
    r3 = lambda v: round(v, 3)
    def seg(a, b):
        return ["gr_line", ["start", r3(a[0]), r3(a[1])], ["end", r3(b[0]), r3(b[1])],
                ["stroke", ["width", 0.1], ["type", "default"]], ["layer", Str("Edge.Cuts")], ["uuid", ids()]]
    new = [seg(pts[i], pts[(i + 1) % 8]) for i in range(8)]
    kept = [n for n in doc if n not in edges]
    tail = next((i for i, n in enumerate(kept) if isinstance(n, list) and n and n[0] in ("group", "embedded_fonts")), len(kept))
    kept[tail:tail] = new
    doc[:] = kept
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"legs": L, "rect": (x0, y0, x1, y1), "holes": len(holes)}


def round_corners(path: Path, out: Path, radius: float) -> dict:
    """The outline's outer corners rounded at `radius` mm: each of the four
    corners of the outline's bounding box where two straight Edge.Cuts lines
    meet at a right angle. The two lines are drawn back by the radius and an
    arc joins them. Works on a plain rectangle (a gr_rect is made four lines
    first) and on one a notch or a bite has already been cut from; a corner a
    bite took is not there to round and is passed over. Refused on a radius
    longer than a line it would shorten, and on a corner hole's courtyard the
    arc reaches (the arc is nearest the hole on the corner's diagonal). Parts,
    tracks and pours stay; KiCad clips the pours to the new edge."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    if radius <= 0:
        raise SystemExit("--round wants a radius above 0, mm")
    edges = [n for n in doc if isinstance(n, list) and n and str(n[0]).startswith("gr_")
             and (lay := sx.get(n, "layer")) is not None and str(lay[1]) == "Edge.Cuts"]
    ids = _Ids(f"round:{path.name}:{radius}")
    stroke = ["stroke", ["width", 0.1], ["type", "default"]]
    r4 = lambda v: round(v, 4)
    def line(a, b):
        return ["gr_line", ["start", r4(a[0]), r4(a[1])], ["end", r4(b[0]), r4(b[1])], stroke, ["layer", Str("Edge.Cuts")], ["uuid", ids()]]
    if len(edges) == 1 and edges[0][0] == "gr_rect":
        x0, y0, x1, y1 = _outline_rect(doc)
        four = [line((x0, y0), (x1, y0)), line((x1, y0), (x1, y1)), line((x1, y1), (x0, y1)), line((x0, y1), (x0, y0))]
        i = doc.index(edges[0])
        doc[i:i + 1] = four
        edges = four
    lines = [n for n in edges if n[0] == "gr_line"]
    x0, y0, x1, y1 = _edge_bbox(doc)
    near = lambda p, q: abs(p[0] - q[0]) < 1e-3 and abs(p[1] - q[1]) < 1e-3
    holes = [(_prop(fp, "Reference"), *fp_at(fp, 2)) for fp in doc
             if isinstance(fp, list) and fp and fp[0] == "footprint" and str(fp[1]).startswith("MountingHole:")]
    new, done = [], []
    for name, c in (("tl", (x0, y0)), ("tr", (x1, y0)), ("br", (x1, y1)), ("bl", (x0, y1))):
        meet = [(n, k) for n in lines for k in ("start", "end") if near(sx.floats(n, k)[:2], c)]
        if len(meet) != 2:
            continue                                  # no square corner here: a bite took it
        ends = []
        for n, k in meet:
            o = sx.floats(n, "end" if k == "start" else "start")[:2]
            L = math.hypot(o[0] - c[0], o[1] - c[1])
            if radius > L - 1e-6:
                raise SystemExit(f"--round: a {radius:g} mm radius is longer than the {L:.2f} mm line it shortens at the {name} corner")
            u = ((o[0] - c[0]) / L, (o[1] - c[1]) / L)
            p = (c[0] + u[0] * radius, c[1] + u[1] * radius)
            ends.append((n, k, u, p))
        (n1, k1, u1, p1), (n2, k2, u2, p2) = ends
        if abs(u1[0] * u2[0] + u1[1] * u2[1]) > 1e-6:
            continue                                  # not a right angle
        centre = (c[0] + (u1[0] + u2[0]) * radius, c[1] + (u1[1] + u2[1]) * radius)
        d = math.hypot(u1[0] + u2[0], u1[1] + u2[1])
        mid = (centre[0] - (u1[0] + u2[0]) / d * radius, centre[1] - (u1[1] + u2[1]) / d * radius)
        for ref, hx, hy in holes:
            gap = math.hypot(hx - mid[0], hy - mid[1])
            r = EAR_CRTYD.get(_hole_screw(doc, ref), 3.45)
            if math.hypot(hx - c[0], hy - c[1]) < 4 * r and gap < r - 1e-6:
                raise SystemExit(f"--round: a {radius:g} mm radius brings the {name} corner's arc {gap:.2f} mm from {ref}'s centre, {r:g} wanted (its courtyard)")
        for n, k, _, p in ends:
            sx.get(n, k)[1:3] = [r4(p[0]), r4(p[1])]
        new.append(["gr_arc", ["start", r4(p1[0]), r4(p1[1])], ["mid", r4(mid[0]), r4(mid[1])], ["end", r4(p2[0]), r4(p2[1])], stroke, ["layer", Str("Edge.Cuts")], ["uuid", ids()]])
        done.append(name)
    if not done:
        raise SystemExit("--round: no square outer corner found on this outline")
    tail = next((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] in ("group", "embedded_fonts")), len(doc))
    doc[tail:tail] = new
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"radius": radius, "corners": done, "rect": (x0, y0, x1, y1)}


def grow(path: Path, out: Path, side: str, mm: float) -> dict:
    """The board edge on one side moved out by `mm` (in, when negative):
    every Edge.Cuts point on that side's extreme moves. Nothing else
    does: parts, tracks and pours stay, since a pour vertex that happens
    to sit on the edge line may belong to a pour that has nothing to do
    with the edge. `pcb pour --fit NAME` refits a named
    pour afterwards. Refused when the side's extreme holds an arc's end,
    since moving one end of an arc bends it. side: left, right, top or
    bottom, top being the page's top (file Y down).
    """
    side = side.lower()
    if side not in ("left", "right", "top", "bottom"):
        raise SystemExit(f"grow: side is left, right, top or bottom, not {side!r}")
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    box = _edge_bbox(doc)
    if box is None:
        raise SystemExit(f"{path.name} has no Edge.Cuts outline to grow; pcb outline --rect W H --into draws one")
    axis = 0 if side in ("left", "right") else 1
    edge = {"left": box[0], "right": box[2], "top": box[1], "bottom": box[3]}[side]
    d = mm if side in ("right", "bottom") else -mm
    on = lambda v: abs(v - edge) < 1e-3
    rep = {"edge_points": 0, "from": edge, "to": round(edge + d, 4)}
    def shift(node, key):
        q = sx.get(node, key)
        if q is not None and len(q) > axis + 1 and on(float(q[axis + 1])):
            q[axis + 1] = round(float(q[axis + 1]) + d, 4)
            return 1
        return 0
    for n in doc:
        if not (isinstance(n, list) and n and str(n[0]).startswith("gr_")):
            continue
        lay = sx.get(n, "layer")
        if lay is None or str(lay[1]) != "Edge.Cuts":
            continue
        if n[0] == "gr_arc" and any(sx.get(n, k) is not None and on(float(sx.get(n, k)[axis + 1])) for k in ("start", "end")):
            raise SystemExit(f"grow {side}: an arc ends on that edge; moving one end would bend it. Redraw that corner in KiCad, or outline --rect")
        for k in ("start", "end", "center"):
            rep["edge_points"] += shift(n, k)
        pts = sx.get(n, "pts")
        for xy in (pts[1:] if pts else []):
            if isinstance(xy, list) and xy and xy[0] == "xy" and on(float(xy[axis + 1])):
                xy[axis + 1] = round(float(xy[axis + 1]) + d, 4); rep["edge_points"] += 1
    if not rep["edge_points"]:
        raise SystemExit(f"grow {side}: no Edge.Cuts point sits on the {side} extreme at {edge:g}")
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return rep


def pour_fit(path: Path, out: Path, name: str) -> dict:
    """The pour named `name` redrawn as the board outline's rectangle,
    inset by nothing: KiCad keeps a pour its edge clearance off Edge.Cuts
    on its own. Its stale fill is dropped for KiCad to refill. Only the
    named pour changes. Refused when no pour or several carry the name,
    or when the outline is not one rectangle, since a rectangle is all
    this draws. (pour vertices do not belong in outline.)"""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    every = [z for z in doc if isinstance(z, list) and z and z[0] == "zone"]

    def net_layer(z) -> str:
        # an unnamed pour by NET:LAYER: a router's ground planes carry no name (Micro J)
        nn = sx.get(z, "net_name")
        n = sx.get(z, "net")
        net = str(nn[1]) if nn is not None else (str(n[1]) if n is not None else "")
        lay = sx.get(z, "layer") or sx.get(z, "layers")
        return f"{net}:{str(lay[1]) if lay is not None else ''}"
    zones = [z for z in every if sx.get(z, "name") is not None and str(sx.get(z, "name")[1]) == name]
    if not zones and ":" in name:
        zones = [z for z in every if sx.get(z, "name") is None and net_layer(z) == name]
    if len(zones) != 1:
        have = [str(sx.get(z, "name")[1]) if sx.get(z, "name") is not None else net_layer(z) for z in every]
        raise SystemExit(f"pour --fit: {len(zones)} pour(s) named {name!r}; the board has: " + (", ".join(have) or "no pours"))
    edges = [n for n in doc if isinstance(n, list) and n and str(n[0]).startswith("gr_") and sx.get(n, "layer") is not None and str(sx.get(n, "layer")[1]) == "Edge.Cuts"]
    if len(edges) != 1 or edges[0][0] != "gr_rect":
        raise SystemExit(f"pour --fit draws a rectangle, and this outline is {len(edges)} Edge.Cuts item(s), not one rectangle; reshape {name} in KiCad")
    x0, y0, x1, y1 = _edge_bbox(doc)
    z = zones[0]
    polys = [c for c in z if isinstance(c, list) and c and c[0] == "polygon"]
    if len(polys) != 1:
        raise SystemExit(f"pour --fit: {name} has {len(polys)} outlines; reshape it in KiCad")
    was = [(float(q[1]), float(q[2])) for q in sx.get(polys[0], "pts")[1:]]
    sx.get(polys[0], "pts")[1:] = [["xy", round(x0, 4), round(y0, 4)], ["xy", round(x1, 4), round(y0, 4)], ["xy", round(x1, 4), round(y1, 4)], ["xy", round(x0, 4), round(y1, 4)]]
    fills = [c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"]
    for f in fills:
        z.remove(f)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"name": name, "was": was, "now": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], "fills_dropped": len(fills)}


def solid_pours(path: Path) -> list[tuple[str, str, str]]:
    """Every copper pour that meets its pads any way but spokes, as (name or
    net, layer, mode): solid ("yes"), through-hole-only, or none.
    a pour always meets its pads by thermal spokes. Vias are not asked: KiCad
    joins a via to its pour solid whatever the pour says. Keepouts are not pours."""
    nodes = sx.parse(path.read_text(encoding="utf-8"))
    if not nodes:
        return []
    doc, out = nodes[0], []
    for z in (z for z in doc if isinstance(z, list) and z and z[0] == "zone"):
        if sx.get(z, "keepout") is not None:
            continue
        cp = sx.get(z, "connect_pads")
        mode = next((str(v) for v in (cp or [])[1:] if not isinstance(v, list)), "thermal")
        if mode != "thermal":
            name = sx.get(z, "name")
            lay = sx.get(z, "layer") or sx.get(z, "layers")
            out.append((str(name[1]) if name is not None else _zone_net(z), " ".join(str(l) for l in lay[1:]) if lay else "?", mode))
    return out


def empty_pours(path: Path) -> list[tuple[str, str]]:
    """Every copper pour with no fill saved, as (name or net, layers).
    Keepouts are not pours. Read on a filled copy, one listed here fills
    to nothing: a pour with no pad or via of its net inside it, or one
    whose clearance swallows it."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    out = []
    for z in (z for z in doc if isinstance(z, list) and z and z[0] == "zone"):
        if sx.get(z, "keepout") is not None:
            continue
        if any(isinstance(c, list) and c and c[0] == "filled_polygon" for c in z):
            continue
        name = sx.get(z, "name")
        lay = sx.get(z, "layer") or sx.get(z, "layers")
        out.append((str(name[1]) if name is not None else _zone_net(z), " ".join(str(l) for l in lay[1:]) if lay else "?"))
    return out


def pour_spokes(path: Path, out: Path, gap: float = SPOKE_GAP, width: float = SPOKE_WIDTH,
                nets: list[str] | None = None) -> dict:
    """Every pour on the board set to the house rule (
): pads joined by spokes, `gap` and `width` mm, a cross (KiCad's
    90 degree default, never an X), clearance to other nets raised to 0.2 mm
    where a pour had less, islands always removed; the stale fill dropped
    for KiCad to refill. Vias stay solid: KiCad gives a zone no via
    thermals. Outline and priority are untouched. A pad with its own zone
    connection keeps it. `nets` limits it to those nets' pours, the rest
    untouched: wider spokes on a pour that carries amps. Returns the pours
    that were solid or through-hole-only before, as (name or net, layer)."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    was, zones = [], [z for z in doc if isinstance(z, list) and z and z[0] == "zone"]
    if nets is not None:
        zones = [z for z in zones if _zone_net(z) in nets]
        missing = sorted(set(nets) - {_zone_net(z) for z in zones})
        if missing:
            raise SystemExit(f"pour --spokes --nets: no pour on {', '.join(missing)}")
    for z in zones:
        cp = sx.get(z, "connect_pads")
        mode = next((str(v) for v in (cp or [])[1:] if not isinstance(v, list)), "thermal")
        if mode != "thermal":
            name = sx.get(z, "name")
            lay = sx.get(z, "layer") or sx.get(z, "layers")
            was.append((str(name[1]) if name is not None else _zone_net(z), " ".join(str(l) for l in lay[1:]) if lay else "?", mode))
        if cp is None:
            z.append(["connect_pads", ["clearance", 0.2]])
        else:
            cp[1:] = [v for v in cp[1:] if isinstance(v, list)]
            cl = sx.get(cp, "clearance")
            if cl is None:
                cp.append(["clearance", 0.2])
            elif float(cl[1]) < 0.2:
                cl[1:] = [0.2]
        fill = sx.get(z, "fill")
        if fill is None:
            fill = ["fill"]
            z.append(fill)
        for key, val in (("thermal_gap", gap), ("thermal_bridge_width", width), ("island_removal_mode", 0)):
            node = sx.get(fill, key)
            if node is None:
                fill.append([key, val])
            else:
                node[1:] = [val]
        for key in ("island_area_min", "thermal_bridge_angle"):
            node = sx.get(fill, key)
            if node is not None:
                fill.remove(node)
        for f in [c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"]:
            z.remove(f)
    # KiCad spokes a round or oval pad as an X unless the pad says 90: the
    # rule is a cross on every pad, so every such pad says so
    crossed = 0
    for fp in (n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        for p in (n for n in fp if isinstance(n, list) and n and n[0] == "pad" and len(n) > 3 and str(n[3]) in ("circle", "oval")):
            node = sx.get(p, "thermal_bridge_angle")
            if node is None:
                p.append(["thermal_bridge_angle", 90])
                crossed += 1
            elif float(node[1]) != 90:
                node[1:] = [90]
                crossed += 1
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    # a board-rule clearance under 0.2 mm beats the pour's own: the fill then
    # sits at the rule's distance from other nets (9000UB2). The pour
    # rule goes into the .kicad_dru beside the board, once
    dru, rule_added = out.with_suffix(".kicad_dru"), False
    if dru.exists():
        text = dru.read_text(encoding="utf-8")
        weak = [float(m) for m in re.findall(r"constraint clearance \(min ([0-9.]+)mm\)", text)]
        if any(v < 0.2 for v in weak) and "pours 0.2 mm to other nets" not in text:
            dru.write_text(text.rstrip("\n") + "\n\n(rule \"pours 0.2 mm to other nets\"\n"
                           "\t(condition \"A.Type == 'Zone' || B.Type == 'Zone'\")\n"
                           "\t(constraint clearance (min 0.2mm))\n\t(constraint hole_clearance (min 0.2mm)))\n", encoding="utf-8")
            rule_added = True
    return {"pours": len(zones), "was_solid": was, "gap": gap, "width": width, "crossed": crossed, "dru_rule": rule_added}


def pour_min_width(path: Path, out: Path, mm: float = 0.2) -> list[tuple[str, str, float]]:
    """Every pour whose minimum width is under `mm` raised to it, its stale
    fill dropped for KiCad to refill. A pour left at 0.1 mm (the imported
    import's line width) fills necks the board's min_connection rule then
    flags as "copper connection too narrow" (client client board).
    Returns the pours raised, as (name or net, layer, old width)."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    raised = []
    for z in [z for z in doc if isinstance(z, list) and z and z[0] == "zone"]:
        node = sx.get(z, "min_thickness")
        if node is None or float(node[1]) >= mm:
            continue
        name = sx.get(z, "name")
        lay = sx.get(z, "layer") or sx.get(z, "layers")
        raised.append((str(name[1]) if name is not None else _zone_net(z), " ".join(str(l) for l in lay[1:]) if lay else "?", float(node[1])))
        node[1:] = [mm]
        for f in [c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"]:
            z.remove(f)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return raised


def pad_spokes(path: Path, out: Path, pads: list[str], width: float, gap: float = SPOKE_GAP) -> list[str]:
    """Each REF.PIN pad's own thermal spoke width and gap, written on the
    pad, so every pour it meets joins it by `width` mm spokes: a 15 A
    connector pin on the ground pour, whose other pads keep 0.254. The
    pad stays on spokes (fab's rule). Returns the pads written; refuses
    a REF.PIN the board does not have."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    want = {p: False for p in pads}
    for fp in doc:
        if not (isinstance(fp, list) and fp and fp[0] == "footprint"):
            continue
        ref = _prop(fp, "Reference")
        for pad in fp:
            if not (isinstance(pad, list) and pad and pad[0] == "pad" and len(pad) > 1):
                continue
            key = f"{ref}.{pad[1]}"
            if key not in want:
                continue
            want[key] = True
            for k, v in (("thermal_bridge_width", width), ("thermal_gap", gap)):
                node = sx.get(pad, k)
                if node is None:
                    pad.append([k, v])
                else:
                    node[1:] = [v]
    missing = [p for p, hit in want.items() if not hit]
    if missing:
        raise SystemExit(f"pour --pads: no pad {', '.join(missing)} on the board")
    for z in [z for z in doc if isinstance(z, list) and z and z[0] == "zone"]:
        for f in [c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"]:
            z.remove(f)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return list(want)


def pour_add(path: Path, out: Path, net: str, layer: str, rect: tuple[float, float, float, float] | None,
             clearance: float = 0.2, name: str | None = None) -> dict:
    """A pour for `net` on `layer`, pads joined by spokes, over a rectangle x, y, w, h in the
    board frame (look's window: (x, y) the bottom-left corner, KiCad's Y
    negated), or over the outline's extent when rect is None (a plane on
    In1.Cu), unfilled for KiCad to fill. Its fill priority is one above
    every pour already on the layer, so a ground sheet poured first pulls
    back around it. A split pour's hull per pad cluster was a
    wedge per driver reaching under its thermal pad on the H-bridge board,
    where a bus below the drivers was wanted. Refused for a net no pad carries or
    a layer the board lacks.

    "island" is True when the net has other pours on the layer and none
    overlaps or touches this one: its copper reaches the net only through
    a via that lands in it (two such pockets on the client test
    board's In2.Cu joined nothing)."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    nets = {str(v[-1]) for fp in doc if isinstance(fp, list) and fp and fp[0] == "footprint"
            for p in fp if isinstance(p, list) and p and p[0] == "pad" for v in p if isinstance(v, list) and v and v[0] == "net"}
    if net not in nets:
        raise SystemExit(f"pour --add: no pad on the board carries {net!r}")
    layers = {str(l[1]) for l in (sx.get(doc, "layers") or [])[1:] if isinstance(l, list) and len(l) > 1}
    if layer not in layers:
        raise SystemExit(f"pour --add: no layer {layer!r}; the board has " + ", ".join(sorted(x for x in layers if x.endswith(".Cu"))))
    if rect is None:
        # the outline's extent: KiCad fills a pour only inside Edge.Cuts, its edge clearance off it
        box = _edge_bbox(doc)
        if box is None:
            raise SystemExit("pour --add with no --rect covers the outline, and the board has none yet; pcb outline --rect W H --into BOARD")
        x0, y0, x1, y1 = box
    else:
        x, y, w, h = rect
        x0, x1, y0, y1 = x, x + w, -(y + h), -y          # board frame to file frame
    on_layer = [z for z in doc if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "layer") is not None and str(sx.get(z, "layer")[1]) == layer]
    prio = max([int(sx.get(z, "priority")[1]) for z in on_layer if sx.get(z, "priority") is not None] + [0 if on_layer else -1]) + 1
    names = {str(sx.get(z, "name")[1]) for z in doc if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "name") is not None}
    base = name or f"{net.lower().replace('+', '')}_{layer.split('.')[0].lower()}"
    name, k = base, 2
    while name in names:
        name, k = f"{base}_{k}", k + 1
    zone = ["zone", ["net", Str(net)], ["layer", Str(layer)], ["uuid", Str(str(_uuid.uuid4()))], ["name", Str(name)],
            ["hatch", "edge", 0.5]] + ([["priority", prio]] if prio else []) + [
            ["connect_pads", ["clearance", clearance]], ["min_thickness", 0.2],
            ["fill", "yes", ["thermal_gap", SPOKE_GAP], ["thermal_bridge_width", SPOKE_WIDTH], ["island_removal_mode", 0]],
            ["polygon", ["pts", ["xy", round(x0, 4), round(y0, 4)], ["xy", round(x1, 4), round(y0, 4)],
                         ["xy", round(x1, 4), round(y1, 4)], ["xy", round(x0, 4), round(y1, 4)]]]]
    new_pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    kin = [_zone_pts(z) for z in doc if isinstance(z, list) and z and z[0] == "zone" and _zone_net(z) == net and layer in _zone_layers(z)]
    kin = [pts for pts in kin if pts]
    doc.append(zone)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    # an island: other pours of the net on this layer, none meeting this one (KiCad merges same-net fills that meet)
    island = bool(kin) and not any(_polys_meet(new_pts, pts) for pts in kin)
    return {"name": name, "net": net, "layer": layer, "priority": prio, "over": len(on_layer), "rect": (x0, y0, x1, y1),
            "island": island}


def pour_priority(path: Path, out: Path, name: str, prio: int) -> dict:
    """The fill priority of the pour named `name` set to `prio`, or of every
    pour of NET on LAYER for NET:LAYER (a pour may carry no name). Where
    pours overlap on a layer the highest priority takes the copper.
    route_planes lays its plane above the pours already on the layer, and
    on the OnBoard hub its GND F.Cu pour went to 4 over the 15 A
    PACK_RAW, PACK and BUS pours and ate them; the router set them back
    with a pcbnew script. Fills on the layer are dropped for KiCad to
    refill: every pour there may fill differently now. Rule areas are not
    pours and never match. Returns the layer's pours after, highest first."""
    if prio < 0:
        raise SystemExit(f"pour --priority: {prio} is below 0, KiCad's lowest")
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    pours = [z for z in doc if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is None]
    label = lambda z: str(sx.get(z, "name")[1]) if sx.get(z, "name") is not None else f"{_zone_net(z)}:{','.join(_zone_layers(z))}"
    hit = [z for z in pours if sx.get(z, "name") is not None and str(sx.get(z, "name")[1]) == name]
    if not hit and ":" in name:
        net, lay = name.rsplit(":", 1)
        hit = [z for z in pours if _zone_net(z) == net and lay in _zone_layers(z)]
    if not hit:
        raise SystemExit(f"pour --priority: no pour {name!r}; the board has: " + (", ".join(sorted({label(z) for z in pours})) or "no pours"))
    layers = {l for z in hit for l in _zone_layers(z)}
    for z in hit:
        old = sx.get(z, "priority")
        if old is not None:
            z.remove(old)
        if prio:
            at = next((i for i, c in enumerate(z) if isinstance(c, list) and c and c[0] in ("hatch", "name")), 1)
            z.insert(at + 1, ["priority", prio])
    dropped = 0
    for z in pours:
        if set(_zone_layers(z)) & layers:
            fills = [c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"]
            for f in fills:
                z.remove(f)
            dropped += len(fills)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    pri = lambda z: int(sx.get(z, "priority")[1]) if sx.get(z, "priority") is not None else 0
    table = sorted(((label(z), _zone_net(z), pri(z)) for z in pours if set(_zone_layers(z)) & layers), key=lambda t: -t[2])
    return {"set": len(hit), "layers": sorted(layers), "table": table, "fills_dropped": dropped}


def pour_keepout(path: Path, out: Path, refs: list[str], margin: float = 1.5, radius: float | None = None) -> list[dict]:
    """A circle no pour may fill, on every copper layer, around each part in
    `refs`: centred on the footprint's origin, its radius the farthest pad
    edge plus `margin`. Tracks, vias and pads stay allowed, so the part's
    own nets still reach it. For capacitive touch electrodes: a ground pour
    hugging a spring key is a capacitor in parallel with the finger (the
    client display board's H4-H6)."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    fps = _fp_by_ref(doc)
    missing = [r for r in refs if r not in fps]
    if missing:
        raise SystemExit("pour --keepout: no part " + " ".join(missing))
    cu = [str(l[1]) for l in (sx.get(doc, "layers") or [])[1:] if isinstance(l, list) and len(l) > 1 and str(l[1]).endswith(".Cu")]
    reps = []
    for ref in refs:
        fp = fps[ref]
        cx, cy = fp_at(fp, 2)
        r = 0.0
        for p in fp:
            if not (isinstance(p, list) and p and p[0] == "pad"):
                continue
            pa, ps = sx.get(p, "at"), sx.get(p, "size")
            if pa is None or ps is None:
                continue
            r = max(r, math.hypot(float(pa[1]), float(pa[2])) + max(float(ps[1]), float(ps[2])) / 2)
        r = radius if radius is not None else r + margin
        pts = [["xy", round(cx + r * math.cos(2 * math.pi * k / 48), 4), round(cy + r * math.sin(2 * math.pi * k / 48), 4)] for k in range(48)]
        doc.append(["zone", ["net", 0], ["net_name", Str("")], ["layers", *[Str(l) for l in cu]], ["uuid", Str(str(_uuid.uuid4()))],
                    ["name", Str(f"nopour-{ref}")], ["hatch", "edge", 0.5], ["connect_pads", ["clearance", 0]], ["min_thickness", 0.25],
                    ["filled_areas_thickness", "no"],
                    ["keepout", ["tracks", "allowed"], ["vias", "allowed"], ["pads", "allowed"], ["copperpour", "not_allowed"], ["footprints", "allowed"]],
                    ["fill", ["thermal_gap", 0.5], ["thermal_bridge_width", 0.5]], ["polygon", ["pts", *pts]]])
        reps.append({"ref": ref, "name": f"nopour-{ref}", "center": (cx, cy), "radius": round(r, 3), "layers": cu})
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return reps


def pour_remove(path: Path, out: Path, net: str) -> dict:
    """Every pour of `net` off the board, keepouts and the copper untouched:
    {"removed": n, "layers": [...]}. For a chain that lays ground vias
    against a pour and then wants the router to trace ground instead of
    welding pads to it (Micro J: ground first, bottom layer only, 40
    mil, the pour poured over it at the end). Refused when the board has
    no pour of that net."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    gone, layers = 0, []
    for i in range(len(doc) - 1, -1, -1):
        z = doc[i]
        if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is None and _zone_net(z) == net:
            layers += _zone_layers(z)
            del doc[i]
            gone += 1
    if not gone:
        raise SystemExit(f"pour --remove: no pour of {net} on the board")
    Path(out).write_text(sx.dump(doc) + "\n", encoding="utf-8")
    return {"removed": gone, "layers": sorted(set(layers))}


def _zone_net(z: list) -> str:
    """A zone's net name: KiCad 9 writes (net 3) (net_name "GND"), 10 writes (net "GND")."""
    nn, n = sx.get(z, "net_name"), sx.get(z, "net")
    if nn is not None and len(nn) > 1:
        return str(nn[1])
    return str(n[-1]) if n is not None and len(n) > 1 else ""


def _zone_layers(z: list) -> list[str]:
    lay = sx.get(z, "layer") or sx.get(z, "layers")
    return [str(l) for l in lay[1:]] if lay is not None else []


def _zone_pts(z: list) -> list[tuple[float, float]]:
    poly = sx.get(z, "polygon")
    pts = sx.get(poly, "pts") if poly is not None else None
    return [(float(q[1]), float(q[2])) for q in (pts or [])[1:] if isinstance(q, list) and q and q[0] == "xy"]


def _polys_meet(a: list, b: list, eps: float = 1e-6) -> bool:
    """Two outlines overlap or touch: an edge of one crosses or lies on an
    edge of the other, or one sits wholly inside the other. Edge contact
    counts."""
    def orient(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(v) <= eps else (1 if v > 0 else -1)

    def on_seg(p, q, r):          # r on segment pq, given collinear
        return min(p[0], q[0]) - eps <= r[0] <= max(p[0], q[0]) + eps and min(p[1], q[1]) - eps <= r[1] <= max(p[1], q[1]) + eps

    def cross(p1, p2, q1, q2):
        o1, o2, o3, o4 = orient(p1, p2, q1), orient(p1, p2, q2), orient(q1, q2, p1), orient(q1, q2, p2)
        if o1 != o2 and o3 != o4 and 0 not in (o1, o2, o3, o4):
            return True
        return ((o1 == 0 and on_seg(p1, p2, q1)) or (o2 == 0 and on_seg(p1, p2, q2))
                or (o3 == 0 and on_seg(q1, q2, p1)) or (o4 == 0 and on_seg(q1, q2, p2)))

    def inside(poly, x, y):
        hit = False
        for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
            if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                hit = not hit
        return hit
    ea, eb = list(zip(a, a[1:] + a[:1])), list(zip(b, b[1:] + b[:1]))
    if any(cross(p, q, r, s) for p, q in ea for r, s in eb):
        return True
    return inside(b, *a[0]) or inside(a, *b[0])


def _seg_key(n: list):
    """A segment's identity across a verb: its uuid, else its geometry."""
    u = sx.get(n, "uuid")
    if u is not None and len(u) > 1:
        return str(u[1])
    lay = sx.get(n, "layer")
    return (tuple(sx.floats(n, "start")), tuple(sx.floats(n, "end")), str(lay[1]) if lay else "")


def _dangling(doc: list, b, segs: list | None = None) -> list:
    """The segments hanging right now: an end on no pad's metal, no via,
    no other segment's end and no other segment's length. `b` is the
    board loaded from `doc`'s file, so pads are where they are now.
    Writes nothing; _drop_dangling removes what this names."""
    # an end inside a pad's metal is on that pad, wherever on it a hand
    # left it: a centre-only test dropped 32 hand-routed tracks
    # on the dock, most of them nowhere near the parts that moved
    metal = []
    for c in b.components:
        for p in c.pads:
            hw, hh = p.style.width / 2 + 0.01, (p.style.height or p.style.width) / 2 + 0.01
            metal.append((p.x, -p.y, math.cos(p.angle), math.sin(p.angle), hw, hh))
    # a via is an end too: the bus drops end on vias, and an unlock through put
    # deleted every one of them
    vias = []
    for v in (n for n in doc if isinstance(n, list) and n and n[0] == "via"):
        vx, vy = sx.floats(v, "at")
        r = (sx.floats(v, "size") or [0.6])[0] / 2 + 0.01
        vias.append((vx, vy, r))
    def on_metal(x, y, half: float = 0.0) -> bool:
        # a track's end copper on a via's ring joins it, as KiCad reads it (faders-b: an end
        # 0.41 mm off a 0.81 mm via's centre, KiCad joined, a centre-in-ring test called it hanging)
        if any(math.hypot(x - vx, y - vy) <= r + half for vx, vy, r in vias):
            return True
        for px, py, c_, s_, hw, hh in metal:
            dx, dy = x - px, y - py
            if abs(dx) > hw + hh or abs(dy) > hw + hh:
                continue
            u, w = dx * c_ + dy * s_, -dx * s_ + dy * c_
            if abs(u) <= hw and abs(w) <= hh:
                return True
        return False
    if segs is None:
        segs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment"]
    ends: dict[tuple, int] = {}
    for n in segs:
        for key in ("start", "end"):
            x, y = sx.floats(n, key)
            ends[(round(x, 3), round(y, 3))] = ends.get((round(x, 3), round(y, 3)), 0) + 1
    # each segment's geometry read once, and filed under the 1 mm cells its copper covers: an end is
    # held to the segments of its own cell alone. Every end against every segment, each one's numbers
    # parsed again, was 25 s of a put on a 547-part routed board
    geo, cell = [], {}
    for i, m in enumerate(segs):
        (ax, ay), (bx, by) = sx.floats(m, "start"), sx.floats(m, "end")
        w2 = (sx.floats(m, "width") or [0.2])[0] / 2 + 0.005
        geo.append((ax, ay, bx, by, w2))
        for cx in range(math.floor(min(ax, bx) - w2), math.floor(max(ax, bx) + w2) + 1):
            for cy in range(math.floor(min(ay, by) - w2), math.floor(max(ay, by) + w2) + 1):
                cell.setdefault((cx, cy), []).append(i)

    def on_a_track(pt, me):
        # a T onto another segment's length is a join too (a bottom drop meeting the bus mid-span);
        # an end inside another track's copper joins it, as KiCad reads it: the dock's D+ bridge is
        # tiny hand-drawn segments whose ends miss by a hundredth of a millimetre
        px, py = pt
        for i in cell.get((math.floor(px), math.floor(py)), ()):
            if segs[i] is me:
                continue
            ax, ay, bx, by, w2 = geo[i]
            L = math.hypot(bx - ax, by - ay)
            if L < 1e-9:
                if math.hypot(ax - px, ay - py) <= w2:
                    return True
                continue
            t = min(1.0, max(0.0, ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / (L * L)))
            if math.hypot(ax + t * (bx - ax) - px, ay + t * (by - ay) - py) <= w2:
                return True
        return False
    out = []
    for n in segs:
        ok = True
        for key in ("start", "end"):
            x, y = sx.floats(n, key)
            pt = (round(x, 3), round(y, 3))
            if ends.get(pt, 0) < 2 and not on_metal(x, y, (sx.floats(n, "width") or [0.2])[0] / 2) and not on_a_track(pt, n):
                ok = False
        if not ok:
            out.append(n)
    return out


def _drop_dangling(doc: list, b, keep: frozenset = frozenset()) -> int:
    """Drop every segment left hanging by a part that moved or left, until
    nothing more goes: a tuck's track from a pad that has since been put
    elsewhere is a stub to delete by hand (output-board:
    26 of them after the first pass). Returns how many went.
    `keep` is _seg_key of every segment that was hanging BEFORE the verb
    ran: those are not its to drop. Without it the sweep was board-wide,
    and putting R114 -- a new part with no copper on it -- took 18 of
    the stepper tracks off the test board, every one hanging before
    the move and nowhere near it."""
    segs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment"]
    dropped = 0
    while True:
        gone = [n for n in _dangling(doc, b, segs) if _seg_key(n) not in keep]
        if not gone:
            return dropped
        for n in gone:
            doc.remove(n); segs.remove(n)
        dropped += len(gone)

def _covers(node, at) -> bool:
    """Does this segment's or via's copper cover `at` (board frame)?"""
    px, py = at[0], -at[1]
    if node[0] == "via":
        (x, y), = [sx.floats(node, "at")]
        return math.hypot(x - px, y - py) <= (sx.floats(node, "size", 1) or [0.6])[0] / 2
    return _edge_off(node, at) <= 1e-9


def _width(node) -> float:
    return sx.floats(node, "width", 1)[0] if sx.get(node, "width") else 0.2


def _edge_off(node, at) -> float:
    """How far `at` (board frame) lies outside this segment's or arc's copper, 0 inside.
    An arc is read as its two chords through its mid point: the stray fanout arcs
    beside the dock's codec (0.3 mm long) were out of strip --at's reach (12/13)."""
    px, py = at[0], -at[1]
    pts = [sx.floats(node, "start")[:2]] + ([sx.floats(node, "mid")[:2]] if node[0] == "arc" else []) + [sx.floats(node, "end")[:2]]
    best = float("inf")
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
        best = min(best, math.hypot(ax + t * dx - px, ay + t * dy - py))
    return max(0.0, best - _width(node) / 2)


def strip_fences(cut: list, gap: float) -> list[tuple[list[str], list[tuple[float, float]], set[str], str]]:
    """A fence (a keepout forbidding tracks, on the cut track's layer) along the
    middle of each track strip --at took, for keepouts_add: routed again
    with the rest kept, a router fills the gap with its shortest copper, which is
    the track just cut (svf: the layout agent's fix never changed the
    board). The fence stops `gap` short of each end, so the pads and joints
    there stay reachable; a track too short for that gets none."""
    out = []
    for kind, _net, _lay, _off, geo in cut:
        if kind != "segment" or geo is None:
            continue
        ax, ay, bx, by, w, layer = geo
        L = math.hypot(bx - ax, by - ay)
        if L <= 2 * gap + w:
            continue
        ux, uy = (bx - ax) / L, (by - ay) / L
        h = w / 2
        p0 = (ax + ux * gap, ay + uy * gap)
        p1 = (bx - ux * gap, by - uy * gap)
        pts = [(p0[0] - uy * h, p0[1] + ux * h), (p1[0] - uy * h, p1[1] + ux * h),
               (p1[0] + uy * h, p1[1] - ux * h), (p0[0] + uy * h, p0[1] - ux * h)]
        out.append(([layer], [(x, -y) for x, y in pts], {"tracks"}, "strip-fence"))
    return out


def _ends_at(node, at, tol: float = 0.01) -> bool:
    """Does this segment end at `at` (board frame), or this via sit on it?
    strip --at --end: a stub laid over a bus is covered wherever the bus
    is; only its own end tells it apart (control board VBAT)."""
    px, py = at[0], -at[1]
    pts = [sx.floats(node, "at")[:2]] if node[0] == "via" else [sx.floats(node, "start")[:2], sx.floats(node, "end")[:2]]
    return any(math.hypot(x - px, y - py) <= tol for x, y in pts)


def _section(doc: list, refs: set[str], margin: float = 1.0) -> tuple[tuple[float, float, float, float], set[str]]:
    """A block's area on the board (KiCad frame: the box around its parts'
    pads, rotation-free, plus `margin` mm) and the nets on its pads."""
    names = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    xs, ys, nets = [], [], set()
    for fp in doc:
        if not (isinstance(fp, list) and fp and fp[0] == "footprint"):
            continue
        ref = next((str(q[2]) for q in fp if isinstance(q, list) and q and q[0] == "property" and str(q[1]) == "Reference"), "")
        if ref not in refs:
            continue
        at = fp_xy(fp)
        for pad in fp:
            if not (isinstance(pad, list) and pad and pad[0] == "pad"):
                continue
            px, py = sx.floats(pad, "at")[:2]
            sz = sx.floats(pad, "size")[:2] if sx.get(pad, "size") else (0.0, 0.0)
            r = math.hypot(px, py) + max(sz) / 2
            xs += [at[0] - r, at[0] + r]; ys += [at[1] - r, at[1] + r]
            nn = sx.get(pad, "net")
            if nn is not None and len(nn) > 1:
                nets.add(str(nn[2]) if len(nn) > 2 else (names.get(int(nn[1]), "") if str(nn[1]).lstrip("-").isdigit() else str(nn[1])))
    if not xs:
        raise SystemExit(f"no part of {', '.join(sorted(refs))} on the board")
    return (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin), nets - {""}


def strip(path: Path, out: Path, nets: set[str] = frozenset(), at: tuple[float, float] | None = None,
          keep_refs: set[str] = frozenset(), zones: bool = True, only_zones: bool = False,
          layer: str | None = None, cut: list | None = None, end: bool = False,
          bare: bool = False) -> tuple[int, int, int]:
    """`bare` takes only the vias no track or arc ends in (a stitching lattice
    from `pcb via --stitch`), every track, pour and stubbed via kept.
    Every free track, via and pour off the board, parts and keepouts untouched; `nets`
    limits it to those nets. (segments, vias, zones) removed. The copper
    verbs are rerun from a hand-moved placement. `at`, in
    the board frame (KiCad's Y negated), takes only the tracks and vias
    whose copper covers that point: one bad run off a hand-laid net, as the
    stretched +3V3 leg after the dock's amp moved. zones=False
    leaves every pour.
    only_zones takes the pours alone.
    `layer` limits `at` to the copper on that layer (a via counts when it
    spans it): on the headlight `--at` cut a B.Cu track under the point
    when the F.Cu one was meant. Each item `at` takes is appended
    to `cut` as (kind, net, layer), a via's layer its span. `end` narrows
    `at` to the copper that ends there: a stub over a bus, not the bus.
    A track `at` takes goes with the rest of its run, both ways, to the next
    pad, via or branch."""
    kinds = ("zone",) if only_zones else (("segment", "arc", "via", "zone") if zones else ("segment", "arc", "via"))
    doc = _edit(path, out)
    names = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    def net_of(node) -> str:
        n = sx.get(node, "net")
        return names.get(int(n[1]), "") if n and str(n[1]).lstrip("-").isdigit() else (str(n[1]) if n else "")
    gone = {"segment": 0, "via": 0, "zone": 0}
    keep = []
    box, own = _section(doc, set(keep_refs)) if keep_refs else (None, set())

    def inside(node) -> bool:
        # a track or via of the section's own nets, wholly inside its area: the hand-won routing stays.
        # A via on no net is one an import left in a pad (the client module's ground vias): kept too
        if box is None or (net_of(node) not in own and not (node[0] == "via" and net_of(node) == "")):
            return False
        pts = [sx.floats(node, "at")[:2]] if node[0] == "via" else [sx.floats(node, "start")[:2], sx.floats(node, "end")[:2]]
        return all(box[0] <= x <= box[2] and box[1] <= y <= box[3] for x, y in pts)
    cu = list(copper_index(doc))
    def lays_of(node) -> str:
        ls = [str(q) for q in (sx.get(node, "layers") or sx.get(node, "layer") or [None])[1:]]
        if node[0] == "via" and ("F.Cu" in ls and "B.Cu" in ls or not ls):
            return "-".join((cu[0], cu[1])) + " (through)"
        return "-".join(ls)
    def on_layer(node) -> bool:
        if layer is None:
            return True
        if node[0] in ("segment", "arc"):
            return str(sx.get(node, "layer")[1]) == layer
        ls = [str(q) for q in (sx.get(node, "layers") or [])[1:]]
        if not ls or ("F.Cu" in ls and "B.Cu" in ls):
            return True                         # a through via spans every layer
        order = {"F.Cu": 0, "B.Cu": len(cu)}
        order.update({l: int(l[2:-3]) for l in cu if l.startswith("In")})
        lo, hi = sorted(order.get(l, 0) for l in ls[:2])
        return lo <= order.get(layer, -1) <= hi
    chosen, off = set(), 0.0
    if at is not None:
        pick = lambda n: (isinstance(n, list) and n and n[0] in ("segment", "arc", "via") and on_layer(n)
                          and (not end or _ends_at(n, at)) and (not nets or net_of(n) in nets))
        chosen = {id(n) for n in doc if pick(n) and _covers(n, at)}
        if not chosen:
            # a point read off a picture misses a 0.2 mm track by 0.1-0.2 mm (svf: strip
            # cut nothing, round after round): the nearest track whose copper edge is within its
            # own width of the point is the one meant
            near_ = sorted((_edge_off(n, at), id(n)) for n in doc if pick(n) and n[0] in ("segment", "arc"))
            if near_ and near_[0][0] <= _width(next(n for n in doc if id(n) == near_[0][1])) + 1e-9:
                off = near_[0][0]
                chosen = {near_[0][1]}
        if not chosen:
            # a bend standing alone, its run gone from both ends (pos-charging, R5's ground
            # stub re-laid): no track or via is at the point, and the arc is the one meant
            # when its start, middle or end is within its own width of it
            px, py = at[0], -at[1]
            reach = lambda n: min(math.hypot(x - px, y - py) for x, y in (sx.floats(n, k)[:2] for k in ("start", "mid", "end")))
            lone = sorted((reach(n), id(n)) for n in doc if isinstance(n, list) and n and n[0] == "arc"
                          and on_layer(n) and (not nets or net_of(n) in nets))
            if lone and lone[0][0] <= _width(next(n for n in doc if id(n) == lone[0][1])) + 1e-9:
                chosen = {lone[0][1]}
        if chosen and not end:
            # the whole run the point is on, to the next pad, via or branch, as pcb
            # move takes a run up: --at took the horizontal run alone and left the
            # leg down to it hanging (svf run 3, row 32)
            from . import move as M
            run_cu, run_pads, taken = M.Copper(doc), M.Pads(load(path)), set()
            for n in doc:
                if id(n) in chosen and isinstance(n, list) and n and n[0] == "segment":
                    M._run(run_cu, run_pads, n, None, taken, float("inf"))
            byid = {id(n): n for n in run_cu.items}
            # an arc on the run goes with it: astar bends with arcs, and a run cut
            # round them left each bend behind as loose copper (pos-charging, U2)
            bend = lambda n: n[0] == "arc" and (layer is None or str(sx.get(n, "layer")[1]) == layer) and (not nets or net_of(n) in nets)
            chosen |= {i for i in taken if i in byid and (pick(byid[i]) or bend(byid[i]))}
    lone = set()
    if bare:
        kinds = ("via",)
        # a via standing in a pad is the pad's own way down (a QFN's ground pad), not stitching
        pads = [q for c in load(path).components for q in c.pads if q.copper]
        def in_pad(x: float, y: float) -> bool:
            for q in pads:
                dx, dy = x - q.x, y - q.y
                u = dx * math.cos(-q.angle) - dy * math.sin(-q.angle)
                v = dx * math.sin(-q.angle) + dy * math.cos(-q.angle)
                if abs(u) <= q.style.width / 2 and abs(v) <= q.style.height / 2:
                    return True
            return False
        ends = [xy for n in doc if isinstance(n, list) and n and n[0] in ("segment", "arc")
                for xy in (sx.floats(n, "start")[:2], sx.floats(n, "end")[:2])]
        for n in doc:
            if isinstance(n, list) and n and n[0] == "via":
                x, y = sx.floats(n, "at")[:2]
                r = (sx.floats(n, "size") or [0.6])[0] / 2
                if not any(math.hypot(ex - x, ey - y) <= r for ex, ey in ends) and not in_pad(x, -y):
                    lone.add(id(n))
    for n in doc:
        if bare and id(n) not in lone:
            keep.append(n)
            continue
        if box is not None and isinstance(n, list) and n and n[0] in ("segment", "arc", "via") and inside(n):
            keep.append(n)
            continue
        # a rule area is a zone with a keepout: not copper, and stripping the
        # dock took its antenna keepout with the pours
        if at is not None and id(n) not in chosen:
            keep.append(n)
            continue
        if isinstance(n, list) and n and n[0] in kinds and sx.get(n, "keepout") is None and (not nets or net_of(n) in nets):
            gone["segment" if n[0] == "arc" else n[0]] += 1
            if at is not None and cut is not None:
                geo = ((*sx.floats(n, "start")[:2], *sx.floats(n, "end")[:2], _width(n), str(sx.get(n, "layer")[1]))
                       if n[0] == "segment" else None)
                cut.append((n[0], net_of(n), lays_of(n), off, geo))
            continue
        keep.append(n)
    doc[:] = keep
    write_parsed(out, doc)
    return gone["segment"], gone["via"], gone["zone"]


def graft(path: Path, src: Path, nets: set[str]) -> tuple[int, int]:
    """The tracks, arcs and vias `src` (another state of this board) carries on these nets, written
    onto the board after its last track or via, as they stand in src: (tracks, vias) added. The nets
    are read by name in both files. For copper taken off that goes back (pcb reroute: a net that came
    out open gets the copper it had)."""
    def named(doc):
        names = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
        def net_of(node) -> str:
            n = sx.get(node, "net")
            return names.get(int(n[1]), "") if n and str(n[1]).lstrip("-").isdigit() else (str(n[1]) if n else "")
        return net_of
    old = sx.parse(Path(src).read_text(encoding="utf-8"))[0]       # its own tree: the nodes move into the board's
    net_old = named(old)
    add = [n for n in old if isinstance(n, list) and n and n[0] in ("segment", "arc", "via") and net_old(n) in nets]
    doc = _edit(path)
    if {str(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2} \
            != {str(n[1]): str(n[2]) for n in old if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}:
        raise SystemExit(f"{Path(path).name} and {Path(src).name} number their nets differently: no copper carried between them")
    last = max((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] in ("footprint", "segment", "arc", "via")), default=len(doc) - 1)
    doc[last + 1:last + 1] = add
    write_parsed(path, doc)
    return sum(1 for n in add if n[0] != "via"), sum(1 for n in add if n[0] == "via")


def set_widths(path: Path, out: Path, width: float, points: list[tuple[float, float]]) -> list[dict]:
    """Every track segment whose copper covers a point set to `width`;
    points in the board frame (KiCad's Y negated), as strip's `at`. A
    point on a joint takes both segments. Refused when a point has no
    track under it, and nothing is written then. One entry per segment
    changed: net, layer, old width, both ends in the board frame. The
    hall satellite's VCC, hand-laid at 0.381 between an 0603's pads on a
    0.254 clearance rule; at 0.1778 it clears by 7 um each side."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    names = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    def net_of(node) -> str:
        n = sx.get(node, "net")
        return names.get(int(n[1]), "") if n and str(n[1]).lstrip("-").isdigit() else (str(n[1]) if n else "")
    segs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment"]
    changed, done = [], set()
    for x, y in points:
        under = [s for s in segs if _covers(s, (x, y))]
        if not under:
            raise SystemExit(f"widths --at {x:g},{y:g}: no track under that point (board frame, KiCad's Y negated); pcb near BOARD {x:g},{y:g} says what is there")
        for s in under:
            if id(s) in done:
                continue
            done.add(id(s))
            old = sx.floats(s, "width", 1)[0] if sx.get(s, "width") else 0.2
            (ax, ay), (bx, by) = sx.floats(s, "start"), sx.floats(s, "end")
            lay = sx.get(s, "layer")
            changed.append({"net": net_of(s), "layer": str(lay[1]) if lay else "", "old": old,
                            "a": (ax, -ay), "b": (bx, -by), "at": (x, y)})
            w = sx.get(s, "width")
            if w is None:
                s.append(["width", round(width, 4)])
            else:
                w[1] = round(width, 4)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return changed


def snap_outline(path: Path, out: Path, tol: float = 0.05) -> tuple[list[dict], list[tuple[float, float]]]:
    """Each Edge.Cuts line end within `tol` mm of another edge item's end,
    but not on it, moved onto that end. Of a pair, the end that moves is
    the one whose line stays horizontal or vertical afterwards, if it was;
    an arc's end is a target and never moves. (moves, gaps still open:
    an end, the nearest other end, the distance), in KiCad's frame (Y
    down) as its editor shows them. A top edge
    dragged in KiCad ended 12 um short of both side lines: DRC's
    invalid_outline, and KiKit's panel would have failed on it."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    items = [n for n in doc if isinstance(n, list) and n and n[0] in ("gr_line", "gr_arc")
             and sx.get(n, "layer") is not None and str(sx.get(n, "layer")[1]) == "Edge.Cuts"]
    ends = [(n, k) for n in items for k in ("start", "end") if sx.get(n, k) is not None]
    def at(e):
        return sx.floats(e[0], e[1])
    def keeps_line(e, target) -> bool:
        node, key = e
        if node[0] != "gr_line":
            return False
        o = sx.floats(node, "end" if key == "start" else "start")
        x, y = at(e)
        was_h, was_v = abs(o[1] - y) < 1e-6, abs(o[0] - x) < 1e-6
        return (was_h and abs(o[1] - target[1]) < 1e-6) or (was_v and abs(o[0] - target[0]) < 1e-6) or not (was_h or was_v)
    moves = []
    for i, e in enumerate(ends):
        if e[0][0] != "gr_line":
            continue
        x, y = at(e)
        near = []
        for j, f in enumerate(ends):
            if f[0] is e[0]:
                continue
            fx, fy = at(f)
            d = math.hypot(fx - x, fy - y)
            if d <= tol:
                near.append((d, j, f))
        if not near or min(near)[0] < 1e-6:
            continue                                                    # open past tol, or already on another end
        d, j, f = min(near)
        tx, ty = at(f)
        # the other end could move instead: let it, when this line would leave its axis and the other would not
        if not keeps_line(e, (tx, ty)) and f[0][0] == "gr_line" and keeps_line(f, (x, y)):
            continue
        q = sx.get(e[0], e[1])
        q[1], q[2] = round(tx, 4), round(ty, 4)
        moves.append({"from": (x, y), "to": (tx, ty), "gap": d})
    still, seen = [], set()
    for i, e in enumerate(ends):
        x, y = at(e)
        others = [(math.hypot(at(f)[0] - x, at(f)[1] - y), j) for j, f in enumerate(ends) if f[0] is not e[0]]
        if not others or min(others)[0] < 1e-6 or i in seen:
            continue
        d, j = min(others)
        seen.add(j)                                                     # the pair once, not from each end
        still.append(((x, y), at(ends[j]), d))
    if moves:
        out.write_text(dump(doc) + "\n", encoding="utf-8")
    return moves, still


def notch(path: Path, out: Path, ref: str, width: float, depth: float, radius: float = 0.5,
          chamfer: float = 0.0, side: str | None = None, mouth: float = 0.0) -> dict:
    """A notch cut into the straight Edge.Cuts line nearest a part's origin,
    for a mid-mount part whose body drops into the board (Alps SKSN):
    `width` along the edge, centred on the origin's foot on that line,
    `depth` into the board, its two inner corners rounded at `radius` (a
    1 mm router bit leaves 0.5). The edge line is split around the notch;
    nothing else moves. KiCad's frame, Y down. Refused when the part has no
    straight edge line under its origin, or the notch would pass that
    line's ends. A notch that reaches exactly one end of its edge is a bite out
    of that corner: one wall, the floor run out to the next edge. `chamfer` > 0 cuts all four corners at 45 degrees with
    that leg instead of rounding the inner two: the mouth's pair widen the
    opening by a leg each side, so `width` stays wall to wall (Micro J's
    keybed cutout: 38.227 wide, 11.53 deep, 2 mm legs). `mouth` > 0 rounds the
    two outside corners too, where the walls meet the edge, at that radius:
    the opening is `mouth` wider each side at the edge, `width` stays wall
    to wall (the eurorack power cutout, 11/27: R2 inside and out)."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    fp = _fp_by_ref(doc).get(ref)
    if fp is None:
        raise SystemExit(f"--notch: no {ref} on {path.name}")
    if chamfer:
        if not (0 < chamfer < min(width / 2, depth / 2)):
            raise SystemExit(f"--notch: chamfer {chamfer:g} must be under half the width and half the depth")
        radius = 0.0
    if not (0 <= radius < min(width / 2, depth)):
        raise SystemExit(f"--notch: radius {radius:g} must be under half the width and under the depth")
    if mouth and chamfer:
        raise SystemExit("--notch: --mouth rounds the outside corners; --chamfer already cuts all four")
    ox, oy = fp_at(fp, 2)
    # `outline --rect` writes one gr_rect: split it into its four lines so it can be notched
    for i, n in enumerate(list(doc)):
        if (isinstance(n, list) and n and n[0] == "gr_rect" and sx.get(n, "layer") is not None
                and str(sx.get(n, "layer")[1]) == "Edge.Cuts"):
            (x0, y0), (x1, y1) = sx.floats(n, "start", 2), sx.floats(n, "end", 2)
            stroke0 = sx.get(n, "stroke") or ["stroke", ["width", 0.1], ["type", "default"]]
            rid = _Ids(f"rect:{path.name}:{x0}:{y0}:{x1}:{y1}")
            corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            lines = [["gr_line", ["start", *p], ["end", *q], stroke0, ["layer", Str("Edge.Cuts")], ["uuid", rid()]]
                     for p, q in zip(corners, corners[1:] + corners[:1])]
            k = next(j for j, m in enumerate(doc) if m is n)
            doc[k:k + 1] = lines
    best = None
    for n in doc:
        if not (isinstance(n, list) and n and n[0] == "gr_line" and sx.get(n, "layer") is not None
                and str(sx.get(n, "layer")[1]) == "Edge.Cuts"):
            continue
        s, e = sx.floats(n, "start", 2), sx.floats(n, "end", 2)
        L = math.hypot(e[0] - s[0], e[1] - s[1])
        if L < 1e-9:
            continue
        ux, uy = (e[0] - s[0]) / L, (e[1] - s[1]) / L
        t = (ox - s[0]) * ux + (oy - s[1]) * uy
        if not (0 <= t <= L):
            continue
        d = abs((ox - s[0]) * uy - (oy - s[1]) * ux)
        if side:                                                        # only the edge on that side of the part (board frame, Y up)
            fx, fy = s[0] + ux * t - ox, s[1] + uy * t - oy             # origin to its foot on the line, KiCad's frame
            if {"top": fy < -1e-6 and abs(fy) >= abs(fx), "bottom": fy > 1e-6 and abs(fy) >= abs(fx),
                "left": fx < -1e-6 and abs(fx) > abs(fy), "right": fx > 1e-6 and abs(fx) > abs(fy)}[side] is False:
                continue
        if best is None or d < best[0]:
            best = (d, n, s, e, L, ux, uy, t)
    if best is None:
        raise SystemExit(f"--notch: no straight Edge.Cuts line runs past {ref}'s origin ({ox:g}, {oy:g})" + (f" on its {side}" if side else ""))
    d, line, s, e, L, ux, uy, t = best
    lo, hi = t - width / 2 - chamfer < 1e-6, t + width / 2 + chamfer > L - 1e-6
    if (lo and hi) or (chamfer and (lo or hi)):
        raise SystemExit(f"--notch: a {width + 2 * chamfer:g} mm notch at {t:.3f} mm along a {L:.3f} mm edge passes its end")
    nx, ny = -uy, ux                                                    # toward the origin: into the board
    if (ox - s[0]) * nx + (oy - s[1]) * ny < 0:
        nx, ny = -nx, -ny
    P = lambda tt, dd: (s[0] + ux * tt + nx * dd, s[1] + uy * tt + ny * dd)
    a, b = t - width / 2, t + width / 2
    r4 = lambda q: [round(q[0], 4), round(q[1], 4)]
    stroke = sx.get(line, "stroke") or ["stroke", ["width", 0.1], ["type", "default"]]
    ids = _Ids(f"notch:{path.name}:{ref}:{width}:{depth}:{radius}")
    raw = {id(s): list(sx.get(line, "start")[1:3]), id(e): list(sx.get(line, "end")[1:3])}
    def seg(p, q):                                                      # the edge's own ends as written: the loop stays closed
        p, q = raw.get(id(p)) or r4(p), raw.get(id(q)) or r4(q)
        return ["gr_line", ["start", *p], ["end", *q], stroke, ["layer", Str("Edge.Cuts")], ["uuid", ids()]]
    def arc(p, q, c):
        mx, my = (p[0] - c[0]) + (q[0] - c[0]), (p[1] - c[1]) + (q[1] - c[1])
        m = math.hypot(mx, my)
        mid = (c[0] + radius * mx / m, c[1] + radius * my / m)
        return ["gr_arc", ["start", *r4(p)], ["mid", *r4(mid)], ["end", *r4(q)], stroke, ["layer", Str("Edge.Cuts")], ["uuid", ids()]]
    if chamfer:
        C = chamfer
        pts = [P(a - C, 0), P(a, C), P(a, depth - C), P(a + C, depth), P(b - C, depth), P(b, depth - C), P(b, C), P(b + C, 0)]
        new = [seg(s, pts[0])] + [seg(p, q) for p, q in zip(pts, pts[1:])] + [seg(pts[-1], e)]
        i = next(k for k, n in enumerate(doc) if n is line)
        doc[i:i + 1] = new
        out.write_text(dump(doc) + "\n", encoding="utf-8")
        return {"line": (s, e), "from": pts[0], "to": pts[-1], "back": (P(a, depth), P(b, depth)), "offset": d}
    if lo or hi:
        # A notch that reaches the edge's end is a bite out of the board's corner (a link board corner, 11/14, the author: "lose
        # the ear"): one wall, one rounded inner corner, the floor run out to the next edge, which is cut back to meet it.
        corner = s if lo else e
        nxt = None
        for n in doc:
            if n is line or not (isinstance(n, list) and n and n[0] == "gr_line" and sx.get(n, "layer") is not None
                                 and str(sx.get(n, "layer")[1]) == "Edge.Cuts"):
                continue
            for key in ("start", "end"):
                q = sx.floats(n, key, 2)
                if math.hypot(q[0] - corner[0], q[1] - corner[1]) < 1e-4:
                    nxt = (n, key)
        if nxt is None:
            raise SystemExit("--notch: the notch reaches the edge's end and no straight edge leaves that corner")
        n2, key = nxt
        far = sx.floats(n2, "end" if key == "start" else "start", 2)
        if math.hypot(far[0] - corner[0], far[1] - corner[1]) <= depth + 1e-6:
            raise SystemExit(f"--notch: the edge round that corner is shorter than the notch is deep ({depth:g} mm)")
        foot = P(0 if lo else L, depth)                                 # where the floor meets the next edge
        sx.get(n2, key)[1:3] = r4(foot)
        if lo:
            new = [seg(foot, P(b - radius, depth))]
            if radius > 0:
                new.append(arc(P(b - radius, depth), P(b, depth - radius), P(b - radius, depth - radius)))
            new += [seg(P(b, depth - radius), P(b, 0)), seg(P(b, 0), e)]
        else:
            new = [seg(s, P(a, 0)), seg(P(a, 0), P(a, depth - radius))]
            if radius > 0:
                new.append(arc(P(a, depth - radius), P(a + radius, depth), P(a + radius, depth - radius)))
            new.append(seg(P(a + radius, depth), foot))
        i = next(k for k, n in enumerate(doc) if n is line)
        doc[i:i + 1] = new
        out.write_text(dump(doc) + "\n", encoding="utf-8")
        return {"line": (s, e), "from": P(0, 0) if lo else P(a, 0), "to": P(b, 0) if lo else P(L, 0),
                "back": (P(0 if lo else a, depth), P(b if lo else L, depth)), "offset": d, "corner": True}
    m = mouth
    if m and not (0 < m <= depth - radius + 1e-9 and a - m > 1e-6 and b + m < L - 1e-6):
        raise SystemExit(f"--notch: a {m:g} mm mouth radius needs {m:g} mm of edge each side of the notch and a wall at least that long")
    def marc(p, q, c):                                                  # the mouth's arc at its own radius
        mx, my = (p[0] - c[0]) + (q[0] - c[0]), (p[1] - c[1]) + (q[1] - c[1])
        k = math.hypot(mx, my)
        mid = (c[0] + m * mx / k, c[1] + m * my / k)
        return ["gr_arc", ["start", *r4(p)], ["mid", *r4(mid)], ["end", *r4(q)], stroke, ["layer", Str("Edge.Cuts")], ["uuid", ids()]]
    new = [seg(s, P(a - m, 0))]
    if m:
        new.append(marc(P(a - m, 0), P(a, m), P(a - m, m)))
    new.append(seg(P(a, m), P(a, depth - radius)))
    if radius > 0:
        new.append(arc(P(a, depth - radius), P(a + radius, depth), P(a + radius, depth - radius)))
    new.append(seg(P(a + radius, depth), P(b - radius, depth)))
    if radius > 0:
        new.append(arc(P(b - radius, depth), P(b, depth - radius), P(b - radius, depth - radius)))
    new.append(seg(P(b, depth - radius), P(b, m)))
    if m:
        new.append(marc(P(b, m), P(b + m, 0), P(b + m, m)))
    new.append(seg(P(b + m, 0), e))
    i = next(k for k, n in enumerate(doc) if n is line)
    doc[i:i + 1] = new
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"line": (s, e), "from": P(a - m, 0), "to": P(b + m, 0), "back": (P(a, depth), P(b, depth)), "offset": d}


def slot(path: Path, out: Path, a: tuple, b: tuple, width: float) -> dict:
    """A routed slot through the board: a closed stadium on Edge.Cuts from
    point `a` to point `b` (its centre line), `width` wide, both ends round
    (a router bit of that diameter). Points are in the board frame, Y up,
    as `pcb put` takes them; KiCad's frame is Y down. For cutting a part off
    thermally from its neighbours (the temp node's AHT20): copper
    cannot cross a slot, so its heat path is what is left of the board.
    Refused when the slot is shorter than its width or leaves the board."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    (ax, ay), (bx, by) = (a[0], -a[1]), (b[0], -b[1])
    L = math.hypot(bx - ax, by - ay)
    if width <= 0 or L < 1e-6:
        raise SystemExit("--slot: the two ends must differ and the width be over 0")
    xs, ys = [], []                    # the outer outline bounds every Edge.Cuts item: a rectangle or its lines
    for n in doc:
        if isinstance(n, list) and n and n[0] in ("gr_line", "gr_rect") and sx.get(n, "layer") is not None \
                and str(sx.get(n, "layer")[1]) == "Edge.Cuts":
            for k in ("start", "end"):
                q = sx.floats(n, k, 2); xs.append(q[0]); ys.append(q[1])
    r = width / 2
    if xs and (min(ax, bx) - r <= min(xs) or max(ax, bx) + r >= max(xs)
               or min(ay, by) - r <= min(ys) or max(ay, by) + r >= max(ys)):
        raise SystemExit("--slot: the slot reaches the board's edge; a cut to the edge is --notch")
    ux, uy = (bx - ax) / L, (by - ay) / L
    nx, ny = -uy, ux
    r4 = lambda x, y: [round(x, 4), round(y, 4)]
    ids = _Ids(f"slot:{path.name}:{a}:{b}:{width}")
    stroke = ["stroke", ["width", 0.1], ["type", "default"]]
    lay = ["layer", Str("Edge.Cuts")]
    p1, p2 = r4(ax + nx * r, ay + ny * r), r4(bx + nx * r, by + ny * r)
    p3, p4 = r4(bx - nx * r, by - ny * r), r4(ax - nx * r, ay - ny * r)
    m_b, m_a = r4(bx + ux * r, by + uy * r), r4(ax - ux * r, ay - uy * r)
    new = [["gr_line", ["start", *p1], ["end", *p2], stroke, lay, ["uuid", ids()]],
           ["gr_arc", ["start", *p2], ["mid", *m_b], ["end", *p3], stroke, lay, ["uuid", ids()]],
           ["gr_line", ["start", *p3], ["end", *p4], stroke, lay, ["uuid", ids()]],
           ["gr_arc", ["start", *p4], ["mid", *m_a], ["end", *p1], stroke, lay, ["uuid", ids()]]]
    i = max((k for k, n in enumerate(doc) if isinstance(n, list) and n
             and n[0] in ("gr_line", "gr_arc", "gr_rect", "footprint")), default=len(doc) - 1) + 1
    doc[i:i] = new
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"length": L + width, "width": width}


# screw -> (clearance hole, tab half-width): KiCad's MountingHole_*_M* drills (ISO 273
# medium fit) and a DIN 912 socket head's diameter for the tab. M3 is Keys Mini's,
# measured: a 3.2 hole in a 5.5 tab (2026-08-28-keys-mini)
EAR_SCREWS = {"M2": (2.2, 1.9), "M2.5": (2.7, 2.25), "M3": (3.2, 2.75), "M4": (4.3, 3.5)}
EAR_CLEAR = 3.0              # a hole centre this far from any keepout
# a hole centre this far from any courtyard: KiCad's MountingHole_*_M* courtyard radius, so the
# hole's own courtyard overlaps nothing (thwart: a hole 3.0 from a pot passed here, then
# failed KiCad's courtyard DRC at 3.45)
EAR_CRTYD = {"M2": 2.45, "M2.5": 2.95, "M3": 3.45, "M4": 4.55}
EAR_HEAD_CLEAR = 1.0         # the screw head this far from any top-side copper pad (the dock's
                             # M3 head reached the board edge, 0.3 mm from the ESP32's castellations)


def _head_clearance(pads, cx: float, cy: float, r: float) -> tuple[float, str]:
    """The gap from a screw head (a disc of radius r at (cx, cy), board
    frame) to the nearest top-side copper pad, and that pad's name. A pad
    with no ring (an unplated hole) is no copper."""
    best, who = math.inf, ""
    for ref, p in pads:
        w, hh = p.style.width, p.style.height
        if p.style.hole and p.style.hole >= min(w, hh) - 1e-6:
            continue
        dx, dy = cx - p.x, cy - p.y
        c, s_ = math.cos(-p.angle), math.sin(-p.angle)
        lx, ly = dx * c - dy * s_, dx * s_ + dy * c
        d = math.hypot(max(abs(lx) - w / 2, 0.0), max(abs(ly) - hh / 2, 0.0)) - r
        if d < best:
            best, who = d, f"{ref}.{p.number}"
    return best, who


def _kicad_footprint(lib: str, name: str) -> list:
    """LIB:NAME, a stock KiCad footprint (a fiducial, a mounting hole): the
    parts library's copy by the same NAME first (PARTS.pretty under ${PARTS_LIB}),
    then KiCad's own footprint library where an app keeps one. The Braid
    build ships no stock library, so a machine with only it needs the parts
    library's copy."""
    try:
        gs = Path(parts_lib()) / "PARTS.pretty" / f"{name}.kicad_mod"
        if gs.exists():
            return sx.parse(gs.read_text(encoding="utf-8"))[0]
    except SystemExit:
        pass
    dirs = [os.environ.get(k) for k in ("KICAD10_FOOTPRINT_DIR", "KICAD9_FOOTPRINT_DIR", "KICAD_FOOTPRINT_DIR")]
    dirs += [os.environ.get("KICAD_FOOTPRINT_DIR") or "/usr/share/kicad/footprints",
             "/usr/share/kicad/footprints"]
    for d in filter(None, dirs):
        p = Path(d) / f"{lib}.pretty" / f"{name}.kicad_mod"
        if p.exists():
            return sx.parse(p.read_text(encoding="utf-8"))[0]
    raise SystemExit(f"{lib}:{name} is in neither the parts library (PARTS.pretty/{name}.kicad_mod under PARTS_LIB) "
                     f"nor a KiCad footprint library here; add it to the parts library")


def _fp_courtyard(fp: list) -> tuple[float, float, float, float] | None:
    """A footprint's courtyard extent in the file's frame (Y down), None without one."""
    at = fp_at(fp) or [0.0, 0.0, 0.0]
    X, Y = at[0], at[1]
    a = math.radians(at[2] if len(at) > 2 else 0.0)
    c, s = math.cos(a), math.sin(a)
    pts = []
    for n in fp:
        if not (isinstance(n, list) and n and str(n[0]).startswith("fp_")):
            continue
        lay = sx.get(n, "layer")
        if lay is None or str(lay[1]) not in ("F.CrtYd", "B.CrtYd"):
            continue
        local = [tuple(sx.floats(n, k)[:2]) for k in ("start", "mid", "end") if sx.get(n, k) is not None]
        if n[0] == "fp_circle" and sx.get(n, "center") is not None:
            (cx, cy), (ex, ey) = sx.floats(n, "center")[:2], sx.floats(n, "end")[:2]
            r = math.hypot(ex - cx, ey - cy)
            local = [(cx - r, cy - r), (cx + r, cy - r), (cx + r, cy + r), (cx - r, cy + r)]
        elif n[0] == "fp_rect" and len(local) == 2:
            (ax, ay), (bx, by) = local
            local = [(ax, ay), (bx, ay), (bx, by), (ax, by)]
        pp = sx.get(n, "pts")
        local += [(float(q[1]), float(q[2])) for q in (pp[1:] if pp else []) if isinstance(q, list) and q and q[0] == "xy"]
        # KiCad turns a footprint counter-clockwise on screen, Y down
        pts += [(X + x * c + y * s, Y - x * s + y * c) for x, y in local]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _dist_to_poly(p: tuple[float, float], poly: list[tuple[float, float]]) -> float:
    """0 inside or on the polygon, else the distance to its nearest edge."""
    x, y = p
    inside = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    if inside:
        return 0.0
    best = math.inf
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        dx, dy = bx - ax, by - ay
        t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def _outline_rect(doc: list) -> tuple[float, float, float, float]:
    """The outline as (x0, y0, x1, y1), file frame, when it is one plain
    rectangle: a gr_rect, or four axis-parallel lines around one."""
    edges = [n for n in doc if isinstance(n, list) and n and str(n[0]).startswith("gr_")
             and sx.get(n, "layer") is not None and str(sx.get(n, "layer")[1]) == "Edge.Cuts"]
    if len(edges) == 1 and edges[0][0] == "gr_rect":
        (ax, ay), (bx, by) = sx.floats(edges[0], "start")[:2], sx.floats(edges[0], "end")[:2]
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)
    if len(edges) == 4 and all(e[0] == "gr_line" for e in edges):
        x0, y0, x1, y1 = _edge_bbox(doc)
        on = lambda v, *ws: any(abs(v - w) < 1e-3 for w in ws)
        ok = all((on(a[0], x0, x1) and on(b[0], a[0]) and on(a[1], y0, y1) and on(b[1], y0, y1) and not on(a[1], b[1]))
                 or (on(a[1], y0, y1) and on(b[1], a[1]) and on(a[0], x0, x1) and on(b[0], x0, x1) and not on(a[0], b[0]))
                 for a, b in ((sx.floats(e, "start")[:2], sx.floats(e, "end")[:2]) for e in edges))
        if ok:
            return x0, y0, x1, y1
    raise SystemExit(f"ears go on a plain rectangle, and this outline is {len(edges)} Edge.Cuts item(s); "
                     "a rounded rectangle: pcb outline --rect W H --into BOARD (its size from pcb info) makes it plain, parts untouched, "
                     "--holes none first if it carries corner holes, pcb pour --fit after the ears; "
                     "a board with ears already: pcb outline --ears none --into BOARD, then every ear in one --ears")


def ears(path: Path, out: Path, specs: list[str], screw: str = "M3") -> dict:
    """Mounting ears on a rectangular board, Keys Mini's drawn to a
    spec: a tab 2h wide standing off one edge, straight for h then a
    half-round of radius h, the screw hole at the half-round's centre, h
    out from the edge. SPEC is SIDE or SIDE@POS: POS mm along the edge from
    its lower or left end (the board frame's) to the tab's centre, or
    start / end for a tab whose outer flank runs on in line with the
    adjacent edge; a bare SIDE is both. +OUT on any of them lengthens the
    tab's straight part by OUT mm, the hole then h + OUT from the edge. The outline is rewritten as one
    closed loop of lines and arcs, collinear runs merged. A KiCad
    MountingHole goes at each hole, H<n> past the board's highest, hidden
    reference, board-only so parity does not ask the sheet for it. A pour
    whose outline is the old rectangle grows to the new extent, its fill
    dropped: Keys Mini's GND fills each tab and rings the hole at the
    board clearance. Refused before anything is written: a tab past a
    corner, two tabs that meet, a hole inside the outline or within 3 mm
    of a keepout or a part's courtyard, a screw head (the tab's width)
    within 1 mm of a top-side pad, each named, the head with the +OUT
    that clears it."""
    if screw not in EAR_SCREWS:
        raise SystemExit(f"--screw is one of {', '.join(EAR_SCREWS)}, not {screw!r}")
    drill, h = EAR_SCREWS[screw]
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    x0, y0, x1, y1 = _outline_rect(doc)
    W, H = x1 - x0, y1 - y0
    # each side walked clockwise on screen (file Y down): its start, direction, outward normal, length
    walk = {"top": ((x0, y0), (1, 0), (0, -1), W), "right": ((x1, y0), (0, 1), (1, 0), H),
            "bottom": ((x1, y1), (-1, 0), (0, 1), W), "left": ((x0, y1), (0, -1), (-1, 0), H)}
    tabs: dict[str, list[tuple[float, str, float]]] = {k: [] for k in walk}
    for spec in specs:
        spec_, _, out_s = spec.partition("+")
        try:
            stand = float(out_s) if out_s else 0.0
        except ValueError:
            raise SystemExit(f"--ears {spec}: +OUT is mm added to the tab's length")
        if stand < 0:
            raise SystemExit(f"--ears {spec}: +OUT is 0 or more")
        side, _, pos = spec_.partition("@")
        side = side.lower()
        if side not in walk:
            raise SystemExit(f"--ears {spec}: SIDE is left, right, top or bottom")
        L = walk[side][3]
        for p in ([pos] if pos else ["start", "end"]):
            if p == "start":
                along = h
            elif p == "end":
                along = L - h
            else:
                try:
                    along = float(p)
                except ValueError:
                    raise SystemExit(f"--ears {spec}: POS is mm along the edge, start or end")
            # POS runs from the lower or left end; the walk runs clockwise
            s = along if side in ("top", "left") else L - along
            name = f"{side}@{p}" + (f"+{stand:g}" if stand else "")
            if s - h < -1e-6 or s + h > L + 1e-6:
                raise SystemExit(f"--ears {name}: the {2 * h:g} mm tab runs {max(h - s, s + h - L):.2f} mm past the corner; "
                                 f"{side}@{'start' if along < L / 2 else 'end'} puts it flush")
            tabs[side].append((s, name, stand))
    for side, ts in tabs.items():
        ts.sort()
        for (sa, na, _), (sb, nb, _) in zip(ts, ts[1:]):
            if sb - sa < 2 * h + 1e-3:
                raise SystemExit(f"--ears {na} and {nb}: the tabs meet ({sb - sa:.2f} mm apart, {2 * h:g} wide); one tab or space them")
    # what stands in the way of a hole
    keepouts = [(str((sx.get(z, "name") or [None, "unnamed"])[1]), _zone_pts(z)) for z in doc
                if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is not None]
    yards = [(_prop(fp, "Reference"), _fp_courtyard(fp)) for fp in doc if isinstance(fp, list) and fp and fp[0] == "footprint"]
    top_pads = [(c.ref, p) for c in load(path).components for p in c.pads if p.side in ("Top", "Both")]
    holes, refused = [], []
    for side, ts in tabs.items():
        (sx0, sy0), (tx, ty), (nx, ny), _L = walk[side]
        for s, name, stand in ts:
            cx, cy = sx0 + tx * s + nx * (h + stand), sy0 + ty * s + ny * (h + stand)
            gap, who = _head_clearance(top_pads, cx, -cy, h)
            if gap < EAR_HEAD_CLEAR - 1e-6:
                more = stand
                while more < stand + 40 and _head_clearance(top_pads, sx0 + tx * s + nx * (h + more), -(sy0 + ty * s + ny * (h + more)), h)[0] < EAR_HEAD_CLEAR - 1e-6:
                    more += 0.05
                base = name.split("+")[0]
                refused.append(f"{name}: the {screw} head ({2 * h:g} mm) comes {gap:.2f} mm from {who}, {EAR_HEAD_CLEAR:g} wanted; {base}+{math.ceil(more * 20 - 1e-6) / 20:g} clears it")
            where = f"the hole at ({cx:.2f}, {-cy:.2f})"
            if x0 + 1e-6 < cx < x1 - 1e-6 and y0 + 1e-6 < cy < y1 - 1e-6:
                refused.append(f"{name}: {where} is inside the outline")
            for kn, poly in keepouts:
                d = _dist_to_poly((cx, cy), poly)
                if d < EAR_CLEAR - 1e-6:
                    refused.append(f"{name}: {where} is {d:.2f} mm from keepout {kn}, {EAR_CLEAR:g} wanted")
            for ref, box in yards:
                if box is None:
                    continue
                d = math.hypot(max(box[0] - cx, 0, cx - box[2]), max(box[1] - cy, 0, cy - box[3]))
                if d < EAR_CRTYD[screw] - 1e-6:
                    refused.append(f"{name}: {where} is {d:.2f} mm from {ref}'s courtyard, {EAR_CRTYD[screw]:g} wanted (the {screw} hole's own courtyard)")
            holes.append({"name": name, "side": side, "s": s, "at": (cx, cy), "out": stand, "head_gap": gap, "head_pad": who})
    if refused:
        raise SystemExit("ears refused, nothing written (board frame, KiCad's Y negated):\n  " + "\n  ".join(refused))
    # the loop: along each side, out and round each tab, back in
    pieces: list[tuple] = []
    for side in ("top", "right", "bottom", "left"):
        (sx0, sy0), (tx, ty), (nx, ny), L = walk[side]
        pt = lambda s, o: (sx0 + tx * s + nx * o, sy0 + ty * s + ny * o)
        cur = 0.0
        for s, _name, stand in tabs[side]:
            k = h + stand                                       # the straight part; the half-round stays radius h
            pieces.append(("line", pt(cur, 0), pt(s - h, 0)))
            pieces.append(("line", pt(s - h, 0), pt(s - h, k)))
            pieces.append(("arc", pt(s - h, k), pt(s, k + h), pt(s + h, k)))
            pieces.append(("line", pt(s + h, k), pt(s + h, 0)))
            cur = s + h
        pieces.append(("line", pt(cur, 0), pt(L, 0)))
    pieces = [p for p in pieces if p[0] == "arc" or math.hypot(p[2][0] - p[1][0], p[2][1] - p[1][1]) > 1e-6]

    def collinear(a, b):
        if a[0] != "line" or b[0] != "line":
            return False
        (ax, ay), (bx, by) = a[1], a[2]
        (cx, cy), (dx, dy) = b[1], b[2]
        return abs((bx - ax) * (dy - cy) - (by - ay) * (dx - cx)) < 1e-9 and (bx - ax) * (dx - cx) + (by - ay) * (dy - cy) > 0
    merged: list[tuple] = []
    for p in pieces:
        if merged and collinear(merged[-1], p):
            merged[-1] = ("line", merged[-1][1], p[2])
        else:
            merged.append(p)
    if len(merged) > 1 and collinear(merged[-1], merged[0]):
        merged[0] = ("line", merged[-1][1], merged[0][2])
        merged.pop()
    first = next((n for n in doc if isinstance(n, list) and n and str(n[0]).startswith("gr_")
                  and sx.get(n, "layer") is not None and str(sx.get(n, "layer")[1]) == "Edge.Cuts"), None)
    width = 0.1
    if first is not None and sx.get(first, "stroke") is not None and sx.get(sx.get(first, "stroke"), "width") is not None:
        width = float(sx.get(sx.get(first, "stroke"), "width")[1])
    ids = _Ids(f"ears:{path.name}:{','.join(specs)}:{screw}")
    r4 = lambda q: [round(q[0], 4), round(q[1], 4)]
    new_edges = []
    for p in merged:
        geo = [["start", *r4(p[1])], ["end", *r4(p[2])]] if p[0] == "line" else [["start", *r4(p[1])], ["mid", *r4(p[2])], ["end", *r4(p[3])]]
        new_edges.append(["gr_line" if p[0] == "line" else "gr_arc", *geo, ["stroke", ["width", width], ["type", "default"]],
                          ["layer", Str("Edge.Cuts")], ["uuid", ids()]])
    on_edge = lambda n: (isinstance(n, list) and n and str(n[0]).startswith("gr_") and sx.get(n, "layer") is not None
                         and str(sx.get(n, "layer")[1]) == "Edge.Cuts")
    doc[:] = [n for n in doc if not on_edge(n)]
    tail = next((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] in ("group", "zone", "embedded_fonts")), len(doc))
    doc[tail:tail] = new_edges
    _add_mounting_holes(doc, holes, screw, ids, after=tail - 1 + len(new_edges))
    # a pour that filled the old rectangle fills the new extent, tabs and all
    nx0, ny0, nx1, ny1 = _edge_bbox(doc)
    grown, left = [], []
    for z in (z for z in doc if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is None):
        pts = _zone_pts(z)
        label = str((sx.get(z, "name") or [None, _zone_net(z)])[1])
        polys = [c for c in z if isinstance(c, list) and c and c[0] == "polygon"]
        if (len(pts) == 4 and len(polys) == 1 and abs(min(p[0] for p in pts) - x0) < 1e-3 and abs(max(p[0] for p in pts) - x1) < 1e-3
                and abs(min(p[1] for p in pts) - y0) < 1e-3 and abs(max(p[1] for p in pts) - y1) < 1e-3):
            sx.get(polys[0], "pts")[1:] = [["xy", round(nx0, 4), round(ny0, 4)], ["xy", round(nx1, 4), round(ny0, 4)],
                                           ["xy", round(nx1, 4), round(ny1, 4)], ["xy", round(nx0, 4), round(ny1, 4)]]
            for f in [c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"]:
                z.remove(f)
            grown.append(label)
        else:
            left.append(label)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"screw": screw, "drill": drill, "half": h, "holes": [{**hh, "at": (hh["at"][0], -hh["at"][1])} for hh in holes],
            "edges": len(new_edges), "arcs": sum(1 for e in new_edges if e[0] == "gr_arc"),
            "body": (x0, y0, x1, y1), "extent": (nx0, ny0, nx1, ny1), "grown": grown, "left": left}



def _add_mounting_holes(doc: list, holes: list[dict], screw: str, ids, after: int | None = None) -> None:
    """A KiCad MountingHole footprint at each hole's `at` (file frame), H<n>
    past the board's highest, hidden reference, board-only so parity does
    not ask the sheet for it; each hole dict gets its `ref`."""
    used = [int(m.group(1)) for r in _fp_by_ref(doc) for m in [re.fullmatch(r"H(\d+)", r or "")] if m]
    n_next = max(used, default=0) + 1
    lib_name = {"M2": "MountingHole_2.2mm_M2", "M2.5": "MountingHole_2.7mm_M2.5", "M3": "MountingHole_3.2mm_M3", "M4": "MountingHole_4.3mm_M4"}[screw]
    r4 = lambda q: [round(q[0], 4), round(q[1], 4)]
    last_fp = max((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] == "footprint"), default=after if after is not None else len(doc) - 1)
    fps = []
    for hole in holes:
        lib = _kicad_footprint("MountingHole", lib_name)
        ref = f"H{n_next}"; n_next += 1
        rest = []
        for n in lib[2:]:
            if not isinstance(n, list) or not n or n[0] in ("version", "generator", "generator_version", "layer"):
                continue
            if n[0] == "property" and len(n) > 2 and str(n[1]) == "Reference":
                n[2] = Str(ref)
                if sx.get(n, "hide") is None:
                    n.insert(next((i for i, c in enumerate(n) if isinstance(c, list) and c and c[0] == "effects"), len(n)), ["hide", "yes"])
            if n[0] == "attr" and "board_only" not in [str(v) for v in n[1:]]:
                n.append("board_only")
            rest.append(n)
        fps.append(["footprint", Str(f"MountingHole:{lib_name}"), ["layer", Str("F.Cu")], ["uuid", ids()], ["at", *r4(hole["at"])]] + rest)
        hole["ref"] = ref
    doc[last_fp + 1:last_fp + 1] = fps


HOLE_CORNERS = {"tl": (0, 0), "tr": (1, 0), "bl": (0, 1), "br": (1, 1)}


def corner_holes(path: Path, out: Path, corners: list[str], screw: str = "M3", inset: float = 4.0) -> dict:
    """Mounting holes inside a rectangular board's corners, the hole centre
    INSET mm from each of the two edges that meet there: a MountingHole
    H<n> per corner, the outline untouched. CORNER is tl, tr, bl, br (on
    screen) or all. Refused before anything is written: a hole within 3 mm
    of a keepout or a part's courtyard, or a screw head (the ears' tab
    width for that screw) within 1 mm of a top-side pad, each named with
    the part in the way, so the part moves or the inset grows."""
    if screw not in EAR_SCREWS:
        raise SystemExit(f"--screw is one of {', '.join(EAR_SCREWS)}, not {screw!r}")
    drill, h = EAR_SCREWS[screw]
    names = []
    for c in corners:
        c = c.lower()
        if c == "all":
            names += list(HOLE_CORNERS)
        elif c in HOLE_CORNERS:
            names.append(c)
        else:
            raise SystemExit(f"--holes {c}: a corner is tl, tr, bl or br, or all")
    names = list(dict.fromkeys(names))
    if inset < h:
        raise SystemExit(f"--inset {inset:g}: the {screw} head is {2 * h:g} mm wide, so the centre is at least {h:g} mm in")
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    x0, y0, x1, y1 = _outline_rect(doc)
    spots = []
    for name in names:
        ix, iy = HOLE_CORNERS[name]
        spots.append((name, x0 + inset if ix == 0 else x1 - inset, y0 + inset if iy == 0 else y1 - inset))
    holes = _holes_checked(path, doc, spots, screw, "move it or widen --inset")
    ids = _Ids(f"holes:{path.name}:{','.join(names)}:{screw}:{inset:g}")
    _add_mounting_holes(doc, holes, screw, ids)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"holes": holes, "screw": screw, "drill": drill, "half": h, "inset": inset}


def _holes_checked(path: Path, doc: list, spots: list[tuple[str, float, float]], screw: str, cure: str) -> list[dict]:
    """Each (name, x, y) spot (file frame) as a hole dict, or SystemExit
    naming every spot that cannot take a hole: within 3 mm of a keepout or
    inside the hole's own courtyard radius of a part's courtyard, or the
    screw head within 1 mm of a top-side pad."""
    h = EAR_SCREWS[screw][1]
    keepouts = [(str((sx.get(z, "name") or [None, "unnamed"])[1]), _zone_pts(z)) for z in doc
                if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is not None]
    yards = [(_prop(fp, "Reference"), _fp_courtyard(fp)) for fp in doc if isinstance(fp, list) and fp and fp[0] == "footprint"]
    top_pads = [(c.ref, p) for c in load(path).components for p in c.pads if p.side in ("Top", "Both")]
    holes, refused = [], []
    for name, cx, cy in spots:
        gap, who = _head_clearance(top_pads, cx, -cy, h)
        where = f"the hole at ({cx:.2f}, {-cy:.2f})"
        if gap < EAR_HEAD_CLEAR - 1e-6:
            refused.append(f"{name}: the {screw} head ({2 * h:g} mm) comes {gap:.2f} mm from {who}, {EAR_HEAD_CLEAR:g} wanted; {cure}")
        for kn, poly in keepouts:
            d = _dist_to_poly((cx, cy), poly)
            if d < EAR_CLEAR - 1e-6:
                refused.append(f"{name}: {where} is {d:.2f} mm from keepout {kn}, {EAR_CLEAR:g} wanted")
        for ref, box in yards:
            if box is None:
                continue
            d = math.hypot(max(box[0] - cx, 0, cx - box[2]), max(box[1] - cy, 0, cy - box[3]))
            if d < EAR_CRTYD[screw] - 1e-6:
                refused.append(f"{name}: {where} is {d:.2f} mm from {ref}'s courtyard, {EAR_CRTYD[screw]:g} wanted (the {screw} hole's own courtyard)")
        holes.append({"name": name, "at": (cx, cy), "head_gap": gap, "head_pad": who})
    if refused:
        raise SystemExit("holes refused, nothing written (board frame, KiCad's Y negated):\n  " + "\n  ".join(refused))
    return holes


HOLE_WEB = 1.0               # board left between a mounting hole's rim and the board edge


def _seg_dist(p, a, b) -> float:
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def holes_at(path: Path, out: Path, points: list[tuple[float, float]], screw: str = "M3") -> dict:
    """A MountingHole H<n> at each (x, y), board frame (Y up, mm), on a
    board of any shape: the posts of an enclosure the board is made for,
    which stand where the plastic puts them. The outline is untouched.
    Refused before anything is written: a point outside the outline, or
    its hole's rim less than 1 mm from the board edge; and
    what --holes refuses (a keepout, a part's courtyard, a top-side pad
    under the screw head)."""
    if screw not in EAR_SCREWS:
        raise SystemExit(f"--screw is one of {', '.join(EAR_SCREWS)}, not {screw!r}")
    drill, h = EAR_SCREWS[screw]
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    # every closed Edge.Cuts loop: inside the board is inside an odd count of them (a cutout is a loop too)
    segs = [(a, b_) for pts, closed in _chains(_edge_prims(doc)) if closed and len(pts) >= 3 for a, b_ in zip(pts, pts[1:] + pts[:1])]
    spots, off = [], []
    for i, (x, y) in enumerate(points, 1):
        if segs:
            inside = False
            for (ax, ay), (bx, by) in segs:
                if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                    inside = not inside
            d = min(_seg_dist((x, y), a, b_) for a, b_ in segs)
            if not inside:
                off.append(f"({x:g}, {y:g}) is outside the outline")
            elif d < drill / 2 + HOLE_WEB - 1e-6:
                off.append(f"({x:g}, {y:g}) is {d:.2f} mm from the board edge: a {drill:g} mm hole wants its centre {drill / 2 + HOLE_WEB:g} mm in, {HOLE_WEB:g} mm of board past its rim")
        spots.append((f"({x:g}, {y:g})", x, -y))
    if off:
        raise SystemExit("holes refused, nothing written (board frame):\n  " + "\n  ".join(off))
    holes = _holes_checked(path, doc, spots, screw, "move the part")
    ids = _Ids(f"holes-at:{path.name}:{';'.join(f'{x:g},{y:g}' for x, y in points)}:{screw}")
    _add_mounting_holes(doc, holes, screw, ids)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"holes": holes, "screw": screw, "drill": drill, "half": h}

def _strip_mounting_holes(doc: list) -> list[str]:
    """Every board-only MountingHole H<n> (`pcb outline --holes` or --ears
    wrote it, no sheet part behind it) taken out of doc; their refs."""
    gone = []
    keep = []
    for n in doc:
        if (isinstance(n, list) and n and n[0] == "footprint" and str(n[1]).startswith("MountingHole:")
                and re.fullmatch(r"H\d+", _prop(n, "Reference") or "")
                and any(isinstance(c, list) and c and c[0] == "attr" and "board_only" in [str(v) for v in c[1:]] for c in n)):
            gone.append(_prop(n, "Reference"))
            continue
        keep.append(n)
    doc[:] = keep
    return gone


def remove_corner_holes(path: Path, out: Path) -> list[str]:
    """Every MountingHole footprint `pcb outline --holes` or --ears wrote
    (H<n>, board-only, no sheet part behind it) taken off; the outline and
    everything else untouched. Ears, not corner holes, on every
    dev board; this is how a board drawn with holes takes the ruling."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    gone = _strip_mounting_holes(doc)
    if not gone:
        raise SystemExit("no corner hole to take off: no board-only MountingHole H<n> on this board")
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return gone


def ears_off(path: Path, out: Path) -> dict:
    """The ears `pcb outline --ears` drew taken off: the outline back to the
    body rectangle as four lines, the H<n> holes gone, a pour grown over the
    tabs back on the rectangle with its fill dropped; parts and copper
    untouched. The body is read off the loop: on a side with tabs, the run
    between or beside them is a line parallel to that side touching no arc,
    and a side with no such line has no tabs, so its edge is the extent's.
    A board's ears move from top and bottom to left and
    right; before this verb that took a tarball and a hand frame."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    on_edge = lambda n: (isinstance(n, list) and n and str(n[0]).startswith("gr_") and sx.get(n, "layer") is not None
                         and str(sx.get(n, "layer")[1]) == "Edge.Cuts")
    edges = [n for n in doc if on_edge(n)]
    arcs = [e for e in edges if e[0] == "gr_arc"]
    if not arcs:
        raise SystemExit(f"no ears on this board: the outline is {len(edges)} Edge.Cuts item(s) with no arc; "
                         "corner holes come off with --holes none")
    r3 = lambda q: (round(q[0], 3), round(q[1], 3))
    arc_ends = {r3(sx.floats(a, k)[:2]) for a in arcs for k in ("start", "end")}
    lines = [(sx.floats(e, "start")[:2], sx.floats(e, "end")[:2]) for e in edges if e[0] == "gr_line"]
    free = [(a, b) for a, b in lines if r3(a) not in arc_ends and r3(b) not in arc_ends]
    horiz = [a[1] for a, b in free if abs(a[1] - b[1]) < 1e-6]
    vert = [a[0] for a, b in free if abs(a[0] - b[0]) < 1e-6]
    bx0, by0, bx1, by1 = _edge_bbox(doc)
    x0, x1 = (min(vert), max(vert)) if vert else (bx0, bx1)
    y0, y1 = (min(horiz), max(horiz)) if horiz else (by0, by1)
    if not (x1 - x0 > 1 and y1 - y0 > 1 and x0 >= bx0 - 1e-6 and x1 <= bx1 + 1e-6 and y0 >= by0 - 1e-6 and y1 <= by1 + 1e-6):
        raise SystemExit(f"could not read the body rectangle off this outline ({len(edges)} items, {len(arcs)} arcs): "
                         "pcb outline --rect W H --into BOARD draws a plain one from (0, 0)")
    width = 0.1
    if sx.get(edges[0], "stroke") is not None and sx.get(sx.get(edges[0], "stroke"), "width") is not None:
        width = float(sx.get(sx.get(edges[0], "stroke"), "width")[1])
    ids = _Ids(f"ears-off:{path.name}")
    r4 = lambda q: [round(q[0], 4), round(q[1], 4)]
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    new_edges = [["gr_line", ["start", *r4(a)], ["end", *r4(b)], ["stroke", ["width", width], ["type", "default"]],
                  ["layer", Str("Edge.Cuts")], ["uuid", ids()]] for a, b in zip(corners, corners[1:] + corners[:1])]
    holes = _strip_mounting_holes(doc)
    first = next(i for i, n in enumerate(doc) if on_edge(n))
    doc[:] = [n for n in doc if not on_edge(n)]
    doc[first:first] = new_edges
    shrunk, past = [], []
    for z in (z for z in doc if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is None):
        pts = _zone_pts(z)
        label = str((sx.get(z, "name") or [None, _zone_net(z)])[1])
        polys = [c for c in z if isinstance(c, list) and c and c[0] == "polygon"]
        if (len(pts) == 4 and len(polys) == 1 and abs(min(p[0] for p in pts) - bx0) < 1e-3 and abs(max(p[0] for p in pts) - bx1) < 1e-3
                and abs(min(p[1] for p in pts) - by0) < 1e-3 and abs(max(p[1] for p in pts) - by1) < 1e-3):
            sx.get(polys[0], "pts")[1:] = [["xy", *r4(c)] for c in corners]
            for f in [c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"]:
                z.remove(f)
            shrunk.append(label)
        elif any(p[0] < x0 - 1e-3 or p[0] > x1 + 1e-3 or p[1] < y0 - 1e-3 or p[1] > y1 + 1e-3 for p in pts):
            past.append(label)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return {"body": (x0, y0, x1, y1), "extent": (bx0, by0, bx1, by1), "holes": holes, "shrunk": shrunk, "past": past}


def zone_polys(path: Path) -> list[tuple[str, list[str], list[tuple[float, float]], int]]:
    """Every pour on the board: (net, layers, outline in the board frame, KiCad's Y negated,
    priority). Where pours overlap on a layer the highest priority wins the copper."""
    doc = _doc(path)
    out = []
    for z in (n for n in doc if isinstance(n, list) and n and n[0] == "zone"):
        net = sx.get(z, "net")
        lay = sx.get(z, "layer") or sx.get(z, "layers")
        poly = sx.get(z, "polygon")
        if net is None or lay is None or poly is None:
            continue
        pts = [(float(q[1]), -float(q[2])) for q in sx.get(poly, "pts")[1:] if isinstance(q, list) and q[0] == "xy"]
        nn = sx.get(z, "net_name")                 # KiCad 9 writes (net 3) (net_name "GND"); 10 writes (net "GND")
        pri = sx.get(z, "priority")
        out.append((str(nn[1]) if nn is not None and len(nn) > 1 else str(net[-1]), [str(l) for l in lay[1:]], pts,
                    int(pri[1]) if pri is not None and len(pri) > 1 else 0))
    return out


def fill_islands(path: Path) -> list[tuple[str, int, list[tuple[float, float]]]]:
    """Every filled island as saved: (net, copper index, outline in the board
    frame). KiCad saves each island as one filled_polygon, its holes joined
    to the outline by slits, so even-odd inside works on it as it is."""
    doc = _doc(path)
    idx = copper_index(doc)
    out = []
    for z in (n for n in doc if isinstance(n, list) and n and n[0] == "zone"):
        nn = sx.get(z, "net_name")
        net = sx.get(z, "net")
        if net is None:
            continue
        name = str(nn[1]) if nn is not None and len(nn) > 1 else str(net[-1])
        for f in (c for c in z if isinstance(c, list) and c and c[0] == "filled_polygon"):
            lay = sx.get(f, "layer")
            pts = sx.get(f, "pts")
            if lay is None or pts is None or str(lay[1]) not in idx:
                continue
            out.append((name, idx[str(lay[1])], [(float(q[1]), -float(q[2])) for q in pts[1:] if isinstance(q, list) and q[0] == "xy"]))
    return out


def drc_filled(board: Path) -> tuple[list[tuple[str, str, str]], str | None]:
    """drc() on a copy with its pours refilled (the refill saves the board it
    runs on, so never the board itself), beside its project and rules: the
    findings an order would carry, the board untouched."""
    import shutil
    with tempfile.TemporaryDirectory(prefix="pcb-drc-copy-") as tmp:
        copy = Path(tmp) / board.name
        shutil.copy(board, copy)
        for q in (board.with_suffix(".kicad_pro"), board.with_suffix(".kicad_dru")):
            if q.exists():
                shutil.copy(q, copy.with_suffix(q.suffix))
        return drc(copy, parity=False, refill=True)


def filled_copy(path: Path, work: Path, pro: Path | None = None) -> tuple[Path | None, str | None]:
    """The board copied into `work` beside its .kicad_pro (`pro`, else the
    one beside it) and filled by KiCad (the refill pcb drc uses), the board
    itself untouched: the copy, or None and why."""
    import shutil
    work.mkdir(parents=True, exist_ok=True)
    dst = work / path.name
    shutil.copy(path, dst)
    pro = pro or path.with_suffix(".kicad_pro")
    if pro.exists():
        shutil.copy(pro, dst.with_suffix(".kicad_pro"))
    dru = pro.with_suffix(".kicad_dru")          # custom rules (a thermal or clearance rule on named pads) shape the fill
    if dru.exists():
        shutil.copy(dru, dst.with_suffix(".kicad_dru"))
    _viol, why = drc(dst, parity=False, refill=True)
    if why:
        return None, why
    return dst, None


def add_copper(path: Path, out: Path, copper, drill: float = 0.4, via: float = 0.8, names: dict | None = None,
               open_vias: bool = False, locked: bool = False) -> None:
    """Segments, vias and zones from pcb.power onto the board, in KiCad's
    frame (Y down); a zone is a pour over the polygon on one layer with
    thermal joins to pads. Nets go in the board's own form: by id where
    the file has a net table, by name where KiCad 10's own save left
    none (`names` is the loaded board's id -> name). open_vias writes
    (capping no) (filling no) on each via. locked writes each segment (locked yes): copper a
    router may not rip (pcb wire --near)."""
    if Path(out) == Path(path) and not (copper.segments or copper.vias or copper.zones):
        return                                     # nothing to add to the board itself: it is not written again
    doc = _edit(path, out)
    nets = {int(n[1]): str(n[2]) for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2}
    has_table = bool(nets)
    def net_node(net) -> list:
        return ["net", int(net)] if has_table else ["net", Str((names or {}).get(int(net), nets.get(int(net), "")))]
    ids = _Ids(f"copper:{out.stem}:{len(doc)}", doc)
    last = max((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] in ("footprint", "segment", "via", "zone")), default=len(doc) - 1)
    new = []
    for ax, ay, bx, by, lay, w, net in copper.segments:
        # (locked yes) after the width, where KiCad writes it
        new.append(["segment", ["start", *nm_xy(ax, -ay)], ["end", *nm_xy(bx, -by)], ["width", round(w, 4)]]
                   + ([["locked", "yes"]] if locked else []) + [["layer", Str(copper_name(lay))], net_node(net), ["uuid", ids()]])
    for x, y, net in copper.vias:
        new.append(["via", ["at", *nm_xy(x, -y)], ["size", round(via, 4)], ["drill", round(drill, 4)],
                    ["layers", Str("F.Cu"), Str("B.Cu")]] + ([["capping", "no"], ["filling", "no"]] if open_vias else []) + [net_node(net), ["uuid", ids()]])
    zones = []
    for net, layer, poly in copper.zones:
        layers = layer.split()
        lay_node = ["layers"] + [Str(l) for l in layers] if len(layers) > 1 else ["layer", Str(layer)]
        zones.append(["zone", net_node(net)] + ([["net_name", Str(nets.get(int(net), ""))]] if has_table else []) + [lay_node, ["uuid", ids()],
                      ["hatch", "edge", 0.5], ["connect_pads", ["clearance", 0.3]], ["min_thickness", 0.25], ["filled_areas_thickness", "no"],
                      ["fill", ["thermal_gap", SPOKE_GAP], ["thermal_bridge_width", SPOKE_WIDTH]],          # unfilled: it is filled last
                      ["polygon", ["pts"] + [["xy", round(x, 4), round(-y, 4)] for x, y in poly]]])
    doc[last + 1:last + 1] = new
    # the pour goes last in the file, after everything, and only one of it; an
    # inner-layer plane (pour --add GND In1.Cu) is not ground's to replace and stays
    inner_only = lambda z: all(str(l).startswith("In") for l in (sx.get(z, "layers") or sx.get(z, "layer") or ["", "F.Cu"])[1:])
    doc[:] = [n for n in doc if not (isinstance(n, list) and n and n[0] == "zone") or inner_only(n)] if zones else doc
    tail = next((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] == "embedded_fonts"), len(doc))
    doc[tail:tail] = zones
    write_parsed(out, doc)



#: The windows pcb thermal cuts in an exposed pad's paste. Each:
#window stands PASTE_GAP mm off every via's copper ring; paste over PASTE_COVER:
#of the pad is shrunk to it (50-70 % keeps theta-JA within ~5 % of full:
#coverage and the part from floating); a window narrower than PASTE_MIN is:
#below what a 0.1 mm stencil prints and is dropped; windows under PASTE_FLOOR:
#of the pad starve the joint, and the pad is left as drawn.
PASTE_GAP, PASTE_COVER, PASTE_MIN, PASTE_FLOOR = 0.15, 0.70, 0.25, 0.30


def _fp_frame(fp: list):
    """A footprint-frame point (as its pads and graphics are written) to the board file's frame (Y down)."""
    fx, fy, rf = (fp_at(fp) or (0.0, 0.0, 0.0))
    c, s = math.cos(math.radians(rf)), math.sin(math.radians(rf))
    return lambda lx, ly: (fx + lx * c + ly * s, fy - lx * s + ly * c)


def _pad_frame(fp: list, pad: list):
    """(to_pad, to_fp, size, angle) for a pad: to_pad maps a board-file point (Y down) into the pad's
    own frame (centre 0, axes along its size), to_fp maps a pad-frame point to the footprint's frame
    where a pad's (at) is written, size its (w, h), angle the pad's (at) angle as written."""
    fx, fy, rf = (fp_at(fp) or (0.0, 0.0, 0.0))
    px, py, pa = sx.floats(pad, "at", 3) or (0.0, 0.0, 0.0)
    w, h = sx.floats(pad, "size") or (0.0, 0.0)
    c, s = math.cos(math.radians(rf)), math.sin(math.radians(rf))
    cp, sp = math.cos(math.radians(pa - rf)), math.sin(math.radians(pa - rf))

    def to_pad(X: float, Y: float) -> tuple[float, float]:
        dx, dy = X - fx, Y - fy
        lx, ly = dx * c - dy * s - px, dx * s + dy * c - py
        return lx * cp - ly * sp, lx * sp + ly * cp

    def to_fp(u: float, v: float) -> tuple[float, float]:
        return px + u * cp + v * sp, py - u * sp + v * cp
    return to_pad, to_fp, (w, h or w), pa


def _layer_names(node: list) -> list[str]:
    lay = sx.get(node, "layers") or sx.get(node, "layer")
    return [str(l) for l in lay[1:]] if lay else []


def _paste_only(pad: list) -> bool:
    """A pad that is paste and nothing else: a stencil window (KiCad's windowpanes)."""
    ls = _layer_names(pad)
    return bool(ls) and all(l.endswith(".Paste") for l in ls)


def _paste_shapes(fp: list) -> list[tuple[list, str, list[tuple[float, float]]]]:
    """(node, paste layer, outline in the board file's frame) of every stencil opening a footprint draws
    apart from its copper pads: a paste-only pad (rect or roundrect) or a filled fp_poly / fp_rect on a
    paste layer (a filed footprint draws its paste so, the buttons board's U1)."""
    T = _fp_frame(fp)
    out = []
    for n in fp:
        if not (isinstance(n, list) and n):
            continue
        if n[0] == "pad" and len(n) > 3 and _paste_only(n) and str(n[3]) in ("rect", "roundrect"):
            _tp, to_fp, (w, h), _a = _pad_frame(fp, n)
            out.append((n, _layer_names(n)[0], [T(*to_fp(u, v)) for u, v in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))]))
        elif n[0] in ("fp_poly", "fp_rect") and any(l.endswith(".Paste") for l in _layer_names(n)):
            if n[0] == "fp_poly":
                pts = [(float(q[1]), float(q[2])) for q in sx.find(sx.get(n, "pts") or [], "xy")]
            else:
                (x0, y0), (x1, y1) = sx.floats(n, "start"), sx.floats(n, "end")
                pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            if len(pts) >= 3:
                out.append((n, _layer_names(n)[0], [T(*q) for q in pts]))
    return out


def _on(to_pad, w: float, h: float, poly: list[tuple[float, float]]) -> bool:
    """A paste outline belongs to a pad when its centroid lies on the pad."""
    u, v = to_pad(sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))
    return abs(u) <= w / 2 + 1e-6 and abs(v) <= h / 2 + 1e-6


def _reach(x: float, y: float, poly: list[tuple[float, float]]) -> float:
    """How far a point lies from a polygon: 0 inside, else the distance to its nearest edge."""
    inside = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    if inside:
        return 0.0
    best = math.inf
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def _vias(doc: list) -> list[tuple[float, float, float, str]]:
    """(x, y, diameter, net as written) of every via, the file's frame."""
    out = []
    for v in (n for n in doc if isinstance(n, list) and n and n[0] == "via"):
        at = sx.floats(v, "at", 2)
        size = sx.floats(v, "size", 1)
        net = sx.get(v, "net")
        if at:
            out.append((at[0], at[1], size[0] if size else 0.6, str(net[-1]) if net else ""))
    return out


def _windows(w: float, h: float, holes: list[tuple[float, float, float]], cover: float, least: float) -> list[tuple[float, float, float, float]]:
    """Rectangles (u0, v0, u1, v1) tiling a w x h pad, centre 0, outside each square hole (u, v, half side),
    shrunk each about its own centre until together they cover `cover` of the pad, the narrow ones dropped."""
    us = sorted({-w / 2, w / 2} | {min(max(u + k * r, -w / 2), w / 2) for u, _v, r in holes for k in (-1, 1)})
    vs = sorted({-h / 2, h / 2} | {min(max(v + k * r, -h / 2), h / 2) for _u, v, r in holes for k in (-1, 1)})
    keep = [[not any(abs((a + b) / 2 - u) < r and abs((c + d) / 2 - v) < r for u, v, r in holes)
             for a, b in zip(us, us[1:])] for c, d in zip(vs, vs[1:])]
    runs: list[list] = []                       # [u0, u1, v0, v1]: a row's kept cells joined, then rows of the same span
    for j, (c, d) in enumerate(zip(vs, vs[1:])):
        row, i = [], 0
        while i < len(us) - 1:
            if keep[j][i]:
                k = i
                while k + 1 < len(us) - 1 and keep[j][k + 1]:
                    k += 1
                row.append((us[i], us[k + 1]))
                i = k + 1
            else:
                i += 1
        for a, b in row:
            prev = next((r for r in runs if abs(r[0] - a) < 1e-9 and abs(r[1] - b) < 1e-9 and abs(r[3] - c) < 1e-9), None)
            if prev:
                prev[3] = d
            else:
                runs.append([a, b, c, d])
    rects = [(a, c, b, d) for a, b, c, d in runs if b - a >= least - 1e-9 and d - c >= least - 1e-9]
    area = sum((u1 - u0) * (v1 - v0) for u0, v0, u1, v1 in rects)
    k = math.sqrt(cover * w * h / area) if area > cover * w * h else 1.0
    out = []
    for u0, v0, u1, v1 in rects:
        cu, cv, hu, hv = (u0 + u1) / 2, (v0 + v1) / 2, (u1 - u0) / 2 * k, (v1 - v0) / 2 * k
        if 2 * min(hu, hv) >= least - 1e-9:
            out.append((cu - hu, cv - hv, cu + hu, cv + hv))
    return out


def paste_share(w: float, h: float, holes: list[tuple[float, float, float]], cover: float = PASTE_COVER,
                least: float = PASTE_MIN) -> tuple[list[tuple[float, float, float, float]], float]:
    """The paste windows of a w x h pad round its vias' square holes (_windows) and the share of the pad they
    cover: what paste_windows cuts, and what pcb thermal reads before it lays a via (power.thermal_plan)."""
    rects = _windows(w, h, holes, cover, least)
    return rects, sum((u1 - u0) * (v1 - v0) for u0, v0, u1, v1 in rects) / (w * h)


def paste_windows(path: Path, out: Path, pads: dict[str, set[str]], gap: float = PASTE_GAP, cover: float = PASTE_COVER,
                  least: float = PASTE_MIN, floor: float = PASTE_FLOOR) -> list[str]:
    """Each named exposed pad's solder paste cut into windows clear of the vias
    in it ({ref: {pad numbers}}): the pad comes off its paste layer, the paste
    the footprint draws on it (paste-only pads, paste polygons) comes off, and
    its paste is written as paste-only pads (KiCad's windowpanes), each `gap` mm
    off every via's copper, together at most `cover` of the pad. Windows under
    `floor` of the pad leave the pad as drawn and say why. A pad with no via,
    no paste or a shape other than a rectangle is left as drawn. Returns one
    line per pad."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    vias = _vias(doc)
    ids = _Ids(f"paste:{out.stem}:{len(doc)}", doc)
    said = []
    for fp in (n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        ref = _prop(fp, "Reference")
        if ref not in pads:
            continue
        shapes = _paste_shapes(fp)
        for pad in [p for p in fp if isinstance(p, list) and len(p) > 3 and p[0] == "pad" and str(p[1]) in pads[ref]]:
            to_pad, to_fp, (w, h), pa = _pad_frame(fp, pad)
            ls = _layer_names(pad)
            drawn = [(n, lay) for n, lay, poly in shapes if _on(to_pad, w, h, poly)]
            paste = [l for l in ls if l.endswith(".Paste")] or [lay for _n, lay in drawn][:1]
            here = [(x, y, d) for x, y, d, _n in vias for u, v in [to_pad(x, y)] if abs(u) < w / 2 + d / 2 and abs(v) < h / 2 + d / 2]
            holes = [(u, v, d / 2 + gap) for x, y, d in here for u, v in [to_pad(x, y)]]
            name = f"{ref}.{pad[1]}"
            if not holes or not paste:
                if holes:
                    said.append(f"{name}: no paste on it, nothing to window")
                continue
            if str(pad[3]) not in ("rect", "roundrect"):
                said.append(f"{name}: a {pad[3]} pad, its paste left as drawn")
                continue
            rects, share = paste_share(w, h, holes, cover, least)
            if share < floor:
                sizes = sorted({round(d, 2) for _x, _y, d in here})
                said.append(f"{name}: {len(here)} via(s) of {'/'.join(f'{d:g}' for d in sizes)} mm leave {share:.0%} of the "
                            f"{w:g} x {h:g} pad for paste windows; its paste left as drawn, over the vias. "
                            + "; ".join(f"pcb strip BOARD --at {x:.2f},{-y:.2f}" for x, y, _d in here)
                            + f"; then pcb thermal BOARD {ref} lays the vias this pad's paste has room for (four 0.6 mm at "
                              "its edge, or one, or none), which on a routed board may land on its copper: the board "
                              "before routing takes them clean")
                continue
            lay = sx.get(pad, "layers")
            lay[1:] = [Str(l) for l in ls if not l.endswith(".Paste")]
            for n, _lay in drawn:
                fp.remove(n)
            at = fp.index(pad) + 1
            for u0, v0, u1, v1 in rects:
                lx, ly = to_fp((u0 + u1) / 2, (v0 + v1) / 2)
                fp.insert(at, ["pad", Str(""), "smd", "rect", ["at", round(lx, 4), round(ly, 4), round(pa, 4)],
                               ["size", round(u1 - u0, 4), round(v1 - v0, 4)], ["layers", Str(paste[0])], ["uuid", ids()]])
                at += 1
            said.append(f"{name}: paste in {len(rects)} window(s) clear of {len(holes)} via(s) by {gap:g} mm, "
                        f"{share:.0%} of the pad" + (" (under 50 %: fewer vias, or a larger pad, gives the joint more solder)"
                                                     if share < 0.5 else ""))
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return said


def vias_in_paste(path: Path) -> dict[str, int]:
    """{REF.PAD: count} of the same-net vias whose copper reaches into a
    rectangular pad's paste opening: the pad's own when it is on a paste
    layer, or a stencil opening the footprint draws on it (a paste-only pad,
    a paste polygon). Measured by the
    via's full diameter against the opening (a pad's paste margin not
    applied); a via filled and capped (capping yes, filling yes) is not
    counted."""
    if path.suffix.lower() != ".kicad_pcb" or not path.exists():
        return {}
    doc = _doc(path)
    vias = []
    for v in (n for n in doc if isinstance(n, list) and n and n[0] == "via"):
        cap, fill = sx.get(v, "capping"), sx.get(v, "filling")
        if cap and fill and str(cap[1]) == "yes" and str(fill[1]) == "yes":
            continue
        vias.append(v)
    vs = _vias(vias)
    out: dict[str, int] = {}
    for fp in (n for n in doc if isinstance(n, list) and n and n[0] == "footprint"):
        ref = _prop(fp, "Reference")
        T = _fp_frame(fp)
        shapes = _paste_shapes(fp)
        for pad in (p for p in fp if isinstance(p, list) and len(p) > 3 and p[0] == "pad" and not _paste_only(p)
                    and str(p[3]) in ("rect", "roundrect")):
            net = sx.get(pad, "net")
            if net is None:
                continue
            to_pad, to_fp, (w, h), _a = _pad_frame(fp, pad)
            openings = [poly for _n, _l, poly in shapes if _on(to_pad, w, h, poly)]
            if any(l.endswith(".Paste") for l in _layer_names(pad)):
                openings.append([T(*to_fp(u, v)) for u, v in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))])
            n = sum(1 for x, y, d, vn in vs if vn in (str(net[1]), str(net[-1]))
                    and any(_reach(x, y, poly) < d / 2 - 1e-6 for poly in openings))
            if n:
                out[f"{ref}.{pad[1]}"] = out.get(f"{ref}.{pad[1]}", 0) + n
    return out


def _edge_bbox(doc: list) -> tuple[float, float, float, float] | None:
    """The Edge.Cuts extent in the file's frame, None when the board has no outline yet."""
    xs, ys = [], []
    for n in doc:
        if not (isinstance(n, list) and n and str(n[0]).startswith("gr_")):
            continue
        lay = sx.get(n, "layer")
        if lay is None or str(lay[1]) != "Edge.Cuts":
            continue
        for k in ("start", "end", "mid", "center"):
            q = sx.floats(n, k)
            if q:
                xs.append(q[0]); ys.append(q[1])
        pts = sx.get(n, "pts")
        for xy in (pts[1:] if pts else []):
            if isinstance(xy, list) and xy and xy[0] == "xy":
                xs.append(float(xy[1])); ys.append(float(xy[2]))
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def _pad_bbox(b, refs) -> tuple[float, float, float, float] | None:
    """The pads of `refs` on a loaded board, in the file's frame (Y down)."""
    pts = [(p.x, -p.y) for c in b.components if c.ref in refs for p in c.pads]
    if not pts:
        return None
    return (min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts), max(y for _, y in pts))


def _carry_overrides(ref: str, old_fp: list, node: list) -> list[str]:
    """A rebuilt footprint keeps what the board set on the old one: each
    pad's own clearance, mask, paste and zone-connection overrides (by pad
    number) and the footprint's (drift report R4d: 22 instances on
    the onboard hub and client carry thermal and zone overrides). The jumper
    flag is the library's; a difference is reported. Returns the notes."""
    from . import fpgeom
    notes, lost = [], []
    for k in fpgeom.FP_SETTINGS:
        o = sx.get(old_fp, k)
        if o is None:
            continue
        n = sx.get(node, k)
        if n is not None:
            node[node.index(n)] = o
        else:
            at = next((i for i, c in enumerate(node) if isinstance(c, list) and c and c[0] in ("attr", "pad", "fp_line", "model")), len(node))
            node.insert(at, o)
        notes.append(f"{ref}: the board's footprint {k} carried onto the rebuilt one")
    new_pads: dict[str, list] = {}
    for p in node:
        if isinstance(p, list) and p and p[0] == "pad":
            new_pads.setdefault(str(p[1]), []).append(p)
    carried = []
    for p in old_fp:
        if not (isinstance(p, list) and p and p[0] == "pad"):
            continue
        sets = [c for c in p if isinstance(c, list) and c and c[0] in fpgeom.PAD_SETTINGS]
        if not sets:
            continue
        cands = new_pads.get(str(p[1])) or []
        if not cands:
            lost.append(str(p[1]))
            continue
        oa = sx.floats(p, "at", 2) or [0.0, 0.0]
        q = min(cands, key=lambda q: math.hypot(*(a - b for a, b in zip(sx.floats(q, "at", 2) or [0.0, 0.0], oa))))
        for c in sets:
            have = sx.get(q, c[0])
            if have is not None:
                q[q.index(have)] = c
            else:
                at = next((i for i, cc in enumerate(q) if isinstance(cc, list) and cc and cc[0] in ("net", "pinfunction", "pintype", "uuid")), len(q))
                q.insert(at, c)
        carried.append(str(p[1]))
    if carried:
        notes.append(f"{ref}: the board's pad overrides carried onto pad(s) {' '.join(sorted(set(carried)))}")
    if lost:
        notes.append(f"{ref}: pad override(s) on pad(s) {' '.join(sorted(set(lost)))} not carried: the new footprint has no such pad")
    jo, jn = fpgeom.jumpers(old_fp), fpgeom.jumpers(node)
    if jo != jn:
        notes.append(f"{ref}: duplicate_pad_numbers_are_jumpers was {jo[0]} on the board, {jn[0]} in the library: the library's kept")
    return notes


def _to_transform(node: list) -> None:
    """A footprint built with (at x y [rot]) written in 10.99's (transform ...) form."""
    a = sx.get(node, "at")
    if a is None:
        return
    v = [float(x) for x in a[1:4]] + [0.0] * (3 - len(a[1:4]))
    node[node.index(a)] = ["transform", ["translate", v[0], v[1]], ["rotate", v[2]], ["scale", 1, 1]]


def update(sheet: Path, board: Path, out: Path, layout_path: Path | None = None, remove: bool = False, before=None,
           swap: bool | set | list = False) -> dict:
    """The sheet's changes onto a board that already exists, and nothing
    else touched: KiCad's Update PCB from Schematic, driven from the
    promoted sheet, with a report. A footprint already on the
    board keeps its place, turn, side, tracks and group; only its pad
    nets and identity fields follow the sheet. A part new on the sheet
    is built as seed builds one and parked: beside its block when the
    block is on the board, at the best clear spot `where` finds there
    (the plain column it once took fell on SW1's pads), else in a
    fresh island below the outline, arranged as the sheet arranges it,
    for put and tuck to bring in. A
    part gone from the sheet is reported, and taken off with `remove`,
    its dangling copper after it. Parts match by reference, the
    design's identity (the circuit file's), and the sheet path KiCad
    matches by is restamped: a rebuilt sheet deals its uuids out in
    another order, so the path is bookkeeping here, not identity.
    Refused by name, before anything is written: a ref whose footprint
    changed, since its pads would move under the tracks -- unless `swap`:
    then the new footprint is built where the old one stood, same place,
    turn and side, and the tracks stay; a pad they no longer meet is
    DRC's to show (a swapped part is never parked; the client
    boards had 40 a board). `swap` True takes every such part; a set of
    refs only those (R4c). A rebuilt footprint is laid so its pads
    stand on the old pads when a turn and a shift put them all there, the
    same name redrawn about a new origin included (R4b); it keeps the
    board's pad and footprint overrides (R4d); a 10.99 board's (transform)
    is read and written (R4e). A part on the back is refused: the instance
    is drawn for the front.
    `before` runs once the checks pass and before the write: the cli's
    before-copy. Returns the report."""
    nl = netlist(sheet)
    doc = sx.parse(board.read_text(encoding="utf-8"))[0]
    if not doc or doc[0] != "kicad_pcb":
        raise SystemExit(f"{board}: not a KiCad board")
    stale = frozenset(_seg_key(n) for n in _dangling(doc, load(board)))     # hanging before this verb: not its to drop
    rep: dict = {"added": [], "removed": [], "gone": [], "pads": [], "fields": [], "nets_new": [], "paths": [], "notes": [], "dropped": 0, "retyped": 0,
                 "dnp": [], "holes": []}
    comps = {c.ref: c for c in nl.comps}
    fps = _fp_by_ref(doc)
    # --swap: every part (True), or only the refs named (R4c)
    named = set(swap) if swap and not isinstance(swap, bool) else set()
    may_swap = (lambda r: True) if swap is True or (swap and not named) else (lambda r: r in named)
    # refusals first, all of them
    refused, swapped, inplace, pure = [], [], [], {}
    for r in sorted(named - set(fps)):
        refused.append(f"{r}: --swap names a part the board does not have")
    for ref, fp in fps.items():
        c = comps.get(ref)
        if c is None:
            continue
        if c.footprint and str(fp[1]) != c.footprint:
            try:
                new_fp = _footprint_node(sheet, c.footprint)
            except SystemExit as e:                     # one part's missing footprint is its refusal, not the verb's
                refused.append(f"{ref}: {e}")
                continue
            on_front = str((sx.get(fp, "layer") or [0, "F.Cu"])[1]) == "F.Cu"
            if _same_pads(*_stencil_off(fp, new_fp)) and on_front:
                inplace.append(ref)
            elif may_swap(ref) and on_front:
                inplace.append(ref); swapped.append(ref)
            elif may_swap(ref):
                refused.append(f"{ref}: {fp[1]} is on the back; a swap in place is drawn for the front (flip it in KiCad first)")
            else:
                refused.append(f"{ref}: {fp[1]} on the board, {c.footprint} on the sheet; its pads would move under the tracks. "
                               f"pcb update --swap puts the new one where the old one stands, same place, turn and side, tracks untouched")
        elif c.footprint:
            # the same name, redrawn in the library: a panel part re-origined on its bore
            # (`parts origin`) has new pads around the same place, a re-seated STEP a new offset
            try:
                new_fp = _footprint_node(sheet, c.footprint)
            except SystemExit:
                continue
            pads, model, attrs = _same_pads(*_stencil_off(fp, new_fp)), _same_model(fp, new_fp), _same_attrs(fp, new_fp)
            if pads and model and attrs:
                continue
            what = "its pads moved" if not pads else "its 3D model moved" if not model else "its attributes changed"
            on_front = str((sx.get(fp, "layer") or [0, "F.Cu"])[1]) == "F.Cu"
            if may_swap(ref) and on_front:
                inplace.append(ref)
                if not pads:
                    swapped.append(ref)
            else:
                rep["notes"].append(f"{ref}: {c.footprint} was redrawn in the library ({what}); "
                                    + ("pcb update --swap rebuilds it where it stands" if on_front else "it is on the back: flip it in KiCad first"))
    for c in nl.comps:
        if c.ref not in fps and not c.footprint:
            refused.append(f"{c.ref}: new on the sheet with no footprint")
    if refused:
        raise SystemExit("update refused, nothing written:\n  " + "\n  ".join(refused))
    if before:
        before()
    rep["swapped"] = list(swapped)                       # in place, below, with the same-pad ones (never parked)
    # the net table, in the board's own form: KiCad 10's own save has none and names nets on the pads
    table = [n for n in doc if isinstance(n, list) and n and n[0] == "net" and len(n) > 2]
    has_table = bool(table)
    names = _net_table(doc)
    by_name = {v: k for k, v in names.items()}
    net_of: dict[tuple[str, str], str] = {}
    pintype, typed = pad_types(nl)
    rep["types"] = typed
    for name, nodes in nl.nets.items():
        for ref, pin, pt in nodes:
            net_of[(ref, pin)] = name
        if name not in by_name:
            by_name[name] = max(names, default=0) + 1
            names[by_name[name]] = name
            rep["nets_new"].append(name)
    if has_table and rep["nets_new"]:
        last = max(i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] == "net")
        doc[last + 1:last + 1] = [["net", by_name[n], Str(n)] for n in rep["nets_new"]]
    def net_node(name: str) -> list:
        return ["net", by_name[name], Str(name)] if has_table else ["net", Str(name)]
    def name_of(nn) -> str:
        if nn is None or len(nn) < 2:
            return ""
        if len(nn) > 2:
            return str(nn[2])
        return str(nn[1]) if isinstance(nn[1], Str) or not str(nn[1]).lstrip("-").isdigit() else names.get(int(nn[1]), "")
    import hashlib                                       # seeded by the board as it stands: a second update draws new uuids, not the first run's again
    ids = _Ids(f"update:{out.stem}:{len(fps)}:{hashlib.sha1(board.read_bytes()).hexdigest()}")
    # existing parts: pad nets and identity follow the sheet; place, turn, side and tracks stay
    for ref, fp in fps.items():
        c = comps.get(ref)
        if not ref:
            continue        # no reference: board furniture (a mounting hole, a logo) the sheet never has;
                            # --remove took one of the turn-signal's three holes before this
        if c is None:
            if str(fp[1]).startswith(("MountingHole:", "Fiducial:")):
                # a hole `pcb outline --holes` or --ears drew (H<n>) has no sheet part behind it
                # and is not gone from anything (dock-lite: --remove took the ears' holes)
                continue
            rep["gone"].append(ref)
            continue
        want = f"{c.sheetpath.rstrip('/')}/{c.tstamp}"
        pn = sx.get(fp, "path")
        if pn is None:
            fp.append(["path", Str(want)])
        elif str(pn[1]) != want:
            rep["paths"].append(ref)
            pn[1] = Str(want)
        if _set_dnp(fp, bool(c.dnp)):
            rep["dnp"].append(f"{ref} {'dnp' if c.dnp else 'fitted'}")
        fa = [str(v) for v in (sx.get(fp, "attr") or [None])[1:]]
        if c.holes or any(k in fa for k in HOLES_ATTRS):
            keep = ()
            if not c.holes and "exclude_from_pos_files" in fa:     # the library footprint's own stays
                try:
                    keep = tuple(str(v) for v in (sx.get(_footprint_node(sheet, c.footprint), "attr") or [None])[1:])
                except SystemExit:
                    keep = ()
            if _set_holes(fp, bool(c.holes), keep):
                rep["holes"].append(f"{ref} {'holes' if c.holes else 'on the BOM'}")
        have_props = {str(n[1]): n for n in fp if isinstance(n, list) and n and n[0] == "property" and len(n) > 2}
        for k, v in [("Value", c.value), ("Description", c.description), ("Datasheet", c.datasheet), ("LCSC", c.lcsc), ("MPN", c.mpn)] + sorted((k, v) for k, v in (c.fields or {}).items() if k not in ("LCSC", "MPN")):
            if k == "Value" and not v:
                continue
            if k in have_props:
                if str(have_props[k][2]) != v:
                    have_props[k][2] = Str(v); rep["fields"].append(f"{ref} {k}")
            elif v or k in ("Block", "Label") or k in (c.fields or {}):
                last_prop = max(i for i, n in enumerate(fp) if isinstance(n, list) and n and n[0] == "property")
                fp.insert(last_prop + 1, ["property", Str(k), Str(v), ["at", 0, 0, 0], ["unlocked", "yes"], ["layer", Str("F.Fab")], ["hide", "yes"], ["uuid", ids()],
                                         ["effects", ["font", ["size", 1.27, 1.27], ["thickness", 0.15]]]])
                rep["fields"].append(f"{ref} {k}")
        for pnode in fp:
            if not (isinstance(pnode, list) and pnode and pnode[0] == "pad"):
                continue
            num = str(pnode[1])
            if not num:
                continue
            want_net = net_of.get((ref, num))
            nn = sx.get(pnode, "net")
            have_net = name_of(nn)
            if want_net and have_net != want_net:
                if nn is None:
                    at = next((i for i, cc in enumerate(pnode) if isinstance(cc, list) and cc and cc[0] == "uuid"), len(pnode))
                    pnode.insert(at, net_node(want_net))
                else:
                    nn[:] = net_node(want_net)
                rep["pads"].append(f"{ref}.{num}: {have_net or 'nothing'} -> {want_net}")
            elif not want_net and have_net:
                pnode.remove(nn)
                rep["pads"].append(f"{ref}.{num}: {have_net} -> nothing")
            pt = sx.get(pnode, "pintype")
            if want_net:
                want_type = pintype.get((ref, num), "passive")
                if pt is None:
                    at = next((i for i, cc in enumerate(pnode) if isinstance(cc, list) and cc and cc[0] == "net"), len(pnode) - 1) + 1
                    pnode.insert(at, ["pintype", Str(want_type)])
                    rep["retyped"] += 1
                elif str(pt[1]) != want_type:
                    pt[1] = Str(want_type)
                    rep["retyped"] += 1
                # the pin's name goes just before its type, where KiCad writes it
                fn = nl.pinfunction.get((ref, num))
                pf = sx.get(pnode, "pinfunction")
                if fn and pf is None:
                    at = next(i for i, cc in enumerate(pnode) if isinstance(cc, list) and cc and cc[0] == "pintype")
                    pnode.insert(at, ["pinfunction", Str(fn)])
                    rep["retyped"] += 1
                elif fn and str(pf[1]) != fn:
                    pf[1] = Str(fn)
                    rep["retyped"] += 1
                elif not fn and pf is not None:
                    pnode.remove(pf)
    # parts gone from the sheet
    uuid_of = {ref: str(sx.get(fp, "uuid")[1]) for ref, fp in fps.items() if sx.get(fp, "uuid")}
    if remove:
        for ref in rep["gone"]:
            doc.remove(fps[ref])
            for g in doc:
                if isinstance(g, list) and g and g[0] == "group":
                    m = sx.get(g, "members")
                    if m and Str(uuid_of.get(ref, "")) in m:
                        m.remove(Str(uuid_of[ref]))
            rep["removed"].append(ref)
        rep["gone"] = []
    # a footprint that changed and kept its pads exactly: the new one where the old one stood,
    # its tracks still on its pads (C9's bulk cap, 7.7 mm to 5.4 mm tall on the same land)
    rep["inplace"] = []
    rewindow: dict[str, set[str]] = {}
    for ref in inplace:
        old_fp = fps[ref]
        if _windowed(old_fp):
            rewindow[ref] = set(_windowed(old_fp))           # pcb thermal's paste windows, cut again once it is written
        x0, y0, r0 = fp_at(old_fp)                               # x y turn, (at) or 10.99's (transform): the turn stays (R2 at 180)
        node, _w, _h, _u = _instance(sheet, comps[ref], x0, y0, r0, by_name, net_of, pintype, ids, nl.pinfunction)
        # the pads where the old pads stood, when another turn and a shift put every one of them
        # there: a library that draws the same land from another origin or turned half round
        # (the filed TO-92 against TI's LPG, the TE switch's origin 2.2 mm off) keeps
        # its tracks on its pads instead of crossing them
        # The same name redrawn (`parts origin`, a library re-origined on a shaft) keeps that fit too:
        # placed at the old anchor its pads moved 3.75 to 7.75 mm under their tracks (drift report
        # R4b); a pure shift is reported, never laid on the old anchor
        was = _pad_spots(old_fp, netted=True) or _pad_spots(old_fp)
        same_name = str(old_fp[1]).split(":")[-1] == str(comps[ref].footprint).split(":")[-1]
        best = None
        for turn in (0.0, 180.0, 90.0, 270.0):
            trial = node if turn == 0.0 else _instance(sheet, comps[ref], x0, y0, (r0 + turn) % 360, by_name, net_of, pintype, ids,
                                                    nl.pinfunction)[0]
            fx, fy, fm = _pad_fit(was, _pad_spots(trial))
            if fm <= PAD_FIT and (best is None or fm < best[3] - 1e-9):
                best = ((r0 + turn) % 360, fx, fy, fm)
        if best is not None and (best[0] != r0 or math.hypot(best[1], best[2]) > 0.01):
            node, _w, _h, _u = _instance(sheet, comps[ref], x0 + best[1], y0 + best[2], best[0], by_name, net_of, pintype, ids,
                                         nl.pinfunction)
            if same_name and best[0] == r0 and best[3] <= 0.005:
                rep["notes"].append(f"{ref}: {comps[ref].footprint} redrawn about a new origin, a pure shift of "
                                    f"{best[1]:.3f},{best[2]:.3f} mm on the page: placed so every pad stands where it stood, "
                                    f"not on the old anchor")
                pure[ref] = (best[1], best[2])
            else:
                rep["notes"].append(f"{ref}: its new footprint turned {(best[0] - r0) % 360:g} and shifted "
                                    f"{best[1]:.3f},{best[2]:.3f} mm, so every pad stands where the old one did")
        if not has_table:
            for pnode in node:
                if isinstance(pnode, list) and pnode and pnode[0] == "pad":
                    nn = sx.get(pnode, "net")
                    if nn is not None:
                        nn[:] = ["net", Str(str(nn[2]))]
        rep["notes"] += _carry_overrides(ref, old_fp, node)
        if sx.get(old_fp, "transform") is not None:              # a 10.99 board keeps 10.99's form (R4e)
            _to_transform(node)
        ou = sx.get(old_fp, "uuid")
        if ou is not None:
            sx.get(node, "uuid")[1] = ou[1]                      # its groups name it by uuid
        for k in ("Reference",):                                 # the refdes stays where pcb silk put it, in its font
            o = next((n for n in old_fp if isinstance(n, list) and n and n[0] == "property" and str(n[1]) == k), None)
            i = next((j for j, n in enumerate(node) if isinstance(n, list) and n and n[0] == "property" and str(n[1]) == k), None)
            if o is not None and i is not None:
                node[i] = o
        doc[doc.index(old_fp)] = node
        fps[ref] = node
        rep["inplace"].append(ref)
    rep["shifted"] = pure
    # new parts: beside their block, or in an island below the outline
    new = [c for c in nl.comps if c.ref not in fps]
    L = json.loads(layout_path.read_text()) if layout_path and Path(layout_path).exists() else {}
    pos = {r: (v["x"], v["y"], v.get("angle", 0.0)) for r, v in (L.get("placements") or {}).items()}
    raw = L.get("blocks", {})
    blocks = dict(raw.items() if isinstance(raw, dict) else raw)
    block_of = {r: n for n, refs in blocks.items() for r in refs}
    for n, refs in groups(board).items():            # the board's own groups name the blocks it has
        for r in refs:
            block_of.setdefault(r, n)
    b = load(board) if new else None
    edge = _edge_bbox(doc)
    allpads = _pad_bbox(b, set(fps)) if b else None
    corners = [q for q in (edge, allpads) if q]
    bx0 = min(q[0] for q in corners) if corners else ORIGIN[0]
    by1 = max(q[3] for q in corners) if corners else ORIGIN[1]
    built = {}
    for c in new:
        rot = (math.degrees(pos[c.ref][2]) % 360) if c.ref in pos else 0.0
        node, w, h, u = _instance(sheet, c, 0.0, 0.0, rot, by_name, net_of, pintype, ids, nl.pinfunction)
        if not has_table:
            for pnode in node:
                if isinstance(pnode, list) and pnode and pnode[0] == "pad":
                    nn = sx.get(pnode, "net")
                    if nn is not None:
                        nn[:] = ["net", Str(str(nn[2]))]
        built[c.ref] = (node, w, h, u)
    by_block: dict[str, list[str]] = {}
    for c in new:
        by_block.setdefault(block_of.get(c.ref, c.ref), []).append(c.ref)
    placed_at: dict[str, tuple[float, float]] = {}
    island_x = bx0
    island_y = by1 + MARGIN
    for name, refs in by_block.items():
        on_board = [r for r in blocks.get(name, []) if r in fps] or [r for r in groups(board).get(name, []) if r in fps]
        anchor = _pad_bbox(b, set(on_board)) if on_board else None
        if anchor:
            # a column down the block's right side, top aligned with it
            x = anchor[2] + MARGIN / 2
            y = anchor[1]
            for r in refs:
                _n, w, h, _u = built[r]
                placed_at[r] = (round(x + w / 2, 4), round(y + h / 2, 4))
                y += h + 1.0
                rep["added"].append((r, placed_at[r], f"beside {name}"))
        else:
            # an island: the sheet's arrangement of the block at 1/4 scale, its top-left at the island's
            have = [r for r in refs if r in pos]
            if have:
                minx = min(pos[r][0] for r in have); maxy = max(pos[r][1] for r in have)
                rel = {r: ((pos[r][0] - minx) * SCALE, -(pos[r][1] - maxy) * SCALE) for r in have}
            else:
                rel = {}
            x = 0.0
            for r in refs:
                if r not in rel:
                    rel[r] = (x, 0.0); x += built[r][1] + 1.0
            x0 = min(rel[r][0] - built[r][1] / 2 for r in refs); y0 = min(rel[r][1] - built[r][2] / 2 for r in refs)
            x1 = max(rel[r][0] + built[r][1] / 2 for r in refs)
            for r in refs:
                placed_at[r] = (round(island_x + rel[r][0] - x0, 4), round(island_y + rel[r][1] - y0, 4))
                rep["added"].append((r, placed_at[r], f"island {name}"))
            island_x += (x1 - x0) + MARGIN
    ext = [(placed_at[r][0], placed_at[r][1], built[r][1], built[r][2]) for r in placed_at]
    over = sum(1 for i, a in enumerate(ext) for q in ext[i + 1:] if abs(a[0] - q[0]) < (a[2] + q[2]) / 2 and abs(a[1] - q[1]) < (a[3] + q[3]) / 2)
    if over:
        rep["notes"].append(f"{over} new footprint pair(s) overlap at 1/4 scale in their island; tuck and put sort them out, as after a seed")
    last_fp = max((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] == "footprint"), default=len(doc) - 1)
    for c in new:
        node, w, h, u = built[c.ref]
        x, y = placed_at[c.ref]
        at = sx.get(node, "at")
        at[1:3] = [x, y]
        if any(sx.get(f, "transform") is not None for f in fps.values()):
            _to_transform(node)                                  # a 10.99 board's own form (R4e)
        last_fp += 1
        doc.insert(last_fp, node)
        uuid_of[c.ref] = str(u)
    # groups: a new part joins its block's group; a new block of two or more gets one
    gnodes = {str(g[1]): g for g in doc if isinstance(g, list) and g and g[0] == "group" and len(g) > 1 and not isinstance(g[1], list)}
    for name, refs in by_block.items():
        members = [Str(uuid_of[r]) for r in refs]
        if name in gnodes:
            m = sx.get(gnodes[name], "members")
            if m is None:
                gnodes[name].append(["members"] + members)
            else:
                m.extend(members)
        elif len(refs) + len([r for r in blocks.get(name, []) if r in fps]) > 1:
            g = ["group", Str(name), ["uuid", ids()], ["members"] + [Str(uuid_of[r]) for r in blocks.get(name, []) if r in uuid_of and r in fps] + members]
            tail = next((i for i, n in enumerate(doc) if isinstance(n, list) and n and n[0] == "embedded_fonts"), len(doc))
            doc.insert(tail, g)
    rep["uuids"] = fresh_uuids(doc, ids)
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    # a part parked beside its block lands where the column falls, and on the
    # test board the column fell on SW1's pads: R114's GND pad shorted NRST.
    # Each is moved to the best spot `where` finds around that parking
    # -- clear of other bodies, copper and the edge, ranked by ratline to the
    # pads it connects to -- one at a time, so each sees the one before it. The
    # island is left as laid: nothing is there to hit
    beside = [i for i, (_r, _at, why) in enumerate(rep["added"]) if why.startswith("beside ")]
    if beside:
        from . import where as W
        fps_now = _fp_by_ref(doc)
        for i in beside:
            r, (px, py), why = rep["added"][i]
            b3 = load(out)
            ranked, _n, _o, _nn, _refused = W.spots(b3, rules(out), W.context(doc, b3), r, at=(px, -py), radius=10.0)
            if ranked:
                s = ranked[0]
                _turn(fps_now[r], s.x, -s.y, s.angle)
                out.write_text(dump(doc) + "\n", encoding="utf-8")
                rep["added"][i] = (r, (round(s.x, 4), round(-s.y, 4)), why + ("" if s.now else ", moved clear"))
    if rep["removed"]:
        # only the tracks the removal stranded: --remove on the test board took
        # 18, and 14 were the stepper block's, hanging before and nowhere near
        # D4, R112 or R113
        rep["dropped"] = _drop_dangling(doc, load(out), keep=stale)
        if rep["dropped"]:
            out.write_text(dump(doc) + "\n", encoding="utf-8")
    circ = Path(L.get("circuit", "")) if L.get("circuit") else None
    if circ and circ.exists():
        # the held-connector and power lists tuck reads come from the circuit
        # file, as seed writes them: a jack added by update was not held, and
        # a tuck around its chip carried the jack off the board (the dock)
        power, connectors = [], []
        for line in circ.read_text().splitlines():
            w = line.split("#")[0].split()
            if w and w[0] == "power":
                power += w[1:]
            if w and w[0] == "part" and "kind=connector" in w:
                connectors.append(w[1])
        root = out.parent.parent if out.parent.name == "kicad" else out.parent
        bf = root / "build" / "pcb" / "blocks.json"
        data = json.loads(bf.read_text()) if bf.exists() else {"blocks": {}}
        if data.get("connectors") != connectors or data.get("power") != power:
            data["connectors"], data["power"] = connectors, power
            bf.parent.mkdir(parents=True, exist_ok=True)
            bf.write_text(json.dumps(data, indent=1))
            rep["notes"].append("blocks.json: connectors " + " ".join(connectors) + "; power " + " ".join(power))
    if rewindow:
        # a rebuilt part comes from the library with its paste whole: the windows pcb thermal cut round its
        # open vias are cut again, or the stencil prints over them (Tally, 12/18: 4 via-in-paste on U1.29)
        rep["notes"] += [f"rebuilt with its paste windows: {line}" for line in paste_windows(out, out, rewindow)]
    below = [r for r in bottom_refs(circ) if r in built]
    if below:
        rep["notes"].append("on the bottom, as the circuit file says: " + ", ".join(set_sides(out, {r: "Bottom" for r in below}, out)))
    return rep


def _tee_split(doc: list) -> int:
    """Split every track at a point where another track of its layer, or
    a via, ends on its interior: a T is then a joint that can move.
    Returns how many splits were made."""
    import copy
    segs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment"]
    ids = _Ids(f"tee:{len(doc)}", doc)
    key = lambda x, y: (round(x, 3), round(y, 3))
    ends: dict[str, set] = {}
    for sg in segs:
        lay = str(sx.get(sg, "layer")[1])
        for k in ("start", "end"):
            x, y = sx.floats(sg, k)
            ends.setdefault(lay, set()).add(key(x, y))
    for v in (n for n in doc if isinstance(n, list) and n and n[0] == "via"):
        x, y = sx.floats(v, "at")
        for lay in copper_index(doc):
            ends.setdefault(lay, set()).add(key(x, y))
    # each layer's ends filed under their 1 mm cells: a track is held to the ends of the cells its own
    # length covers, in the order the layer's set gives them. Every track against every end of its layer
    # was 6 s of a put on a 547-part routed board
    order = {lay: {pt: i for i, pt in enumerate(pts)} for lay, pts in ends.items()}
    cells: dict[str, dict] = {}
    for lay, pts in ends.items():
        g = cells.setdefault(lay, {})
        for pt in pts:
            g.setdefault((math.floor(pt[0]), math.floor(pt[1])), []).append(pt)

    def near_ends(lay, ax, ay, bx, by):
        g, rank = cells.get(lay, {}), order.get(lay, {})
        got = [pt for cx in range(math.floor(min(ax, bx) - 0.01), math.floor(max(ax, bx) + 0.01) + 1)
               for cy in range(math.floor(min(ay, by) - 0.01), math.floor(max(ay, by) + 0.01) + 1)
               for pt in g.get((cx, cy), ())]
        return sorted(got, key=rank.__getitem__)

    made = 0
    todo = list(segs)
    cap = 10 * len(segs) + 100
    while todo:
        sg = todo.pop()
        lay = str(sx.get(sg, "layer")[1])
        (ax, ay), (bx, by) = sx.floats(sg, "start"), sx.floats(sg, "end")
        L = math.hypot(bx - ax, by - ay)
        if L < 1e-9:
            continue
        for px, py in near_ends(lay, ax, ay, bx, by):
            # a point within the on-track tolerance of an end is that end: two
            # ends 0.001 mm apart had each split the other's piece forever (the
            # client control board, pack spun 4 h)
            if math.hypot(px - ax, py - ay) < 0.01 or math.hypot(px - bx, py - by) < 0.01:
                continue
            t = ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / (L * L)
            if 1e-6 < t < 1 - 1e-6 and math.hypot(ax + t * (bx - ax) - px, ay + t * (by - ay) - py) < 0.01:
                s2 = copy.deepcopy(sg)
                sx.get(s2, "uuid")[1] = ids()
                sx.get(sg, "end")[1:] = nm_xy(px, py)
                sx.get(s2, "start")[1:] = nm_xy(px, py)
                doc.insert(doc.index(sg) + 1, s2)
                todo += [sg, s2]
                made += 1
                if made > cap:
                    raise SystemExit(f"tee split ran past {cap} splits on {len(segs)} tracks, near ({px:g}, {-py:g}) on {lay}: "
                                     "track ends there sit closer than 0.01 mm; the board is as it was")
                break
    return made


def carry(doc: list, old, new, moved: set[str]) -> dict:
    """Copper follows the parts that moved, on their own nets only. `old`
    and `new` are the board loaded before and after the footprints were
    turned; `doc` is the file with the footprints moved and the copper
    still where it was.

    Copper belongs to a moved pad when it is joined to it on the pad's own
    net: a track end inside the pad's metal, a via under the pad, and
    whatever track and via joins those through same-net ends. A via of
    another net, or one merely near a pad, is never the pad's: a square
    the size of a pad's long side, any net, put a +12V via in a GND pad on
    the client headlight and dragged a GND via across a client board's lamp
    tracks.

    Copper of a moved pad that reaches no part that stayed moves rigidly
    with its part (a fanout, a ground via, the tracks inside a block that
    moved whole). Where it also reaches a part that stayed, only the pad's
    own stubs go: a track with an end on the moved pad and the other end
    on no pad, and the same-net via at that far end. A track from the pad
    straight to a part that stayed, and every track past a carried stub,
    stay where they were; apply_moves names each one that now dangles so
    it is laid again. Nothing stretches. Zones stay."""
    tees = _tee_split(doc)
    oldpads = {(c.ref, p.id): p for c in old.components for p in c.pads}
    disp: dict[tuple, tuple] = {}
    # each moved part's rigid motion, file frame (Y down): turned about its old
    # centre, then moved to its new one. Parts turned together as one island
    # share one motion, so the copper between them turns with them instead of
    # sliding (the client MCU turned to aim its antenna)
    oldc = {c.ref: c for c in old.components}
    for c in new.components:
        if c.ref in moved and c.ref in oldc:
            o = oldc[c.ref]
            ox, oy, nx, ny = o.x, -o.y, c.x, -c.y
            turn = 0.0
            far = max(((p, oldpads.get((c.ref, p.id))) for p in c.pads if oldpads.get((c.ref, p.id)) is not None),
                      key=lambda pq: math.hypot(pq[1].x - o.x, pq[1].y - o.y), default=None)
            if far is not None and math.hypot(far[1].x - o.x, far[1].y - o.y) > 1e-3:
                a0 = math.atan2(-far[1].y - oy, far[1].x - ox)
                a1 = math.atan2(-far[0].y - ny, far[0].x - nx)
                turn = a1 - a0
            for p in c.pads:
                if (c.ref, p.id) in oldpads:
                    disp[(c.ref, p.id)] = (ox, oy, nx, ny, round(turn, 9))
    def moved_to(m, x, y):
        """Where the point (x, y), file frame, goes under the motion m."""
        ox, oy, nx, ny, t = m
        if not t:
            return x + nx - ox, y + ny - oy
        cs, sn = math.cos(t), math.sin(t)
        dx, dy = x - ox, y - oy
        return nx + dx * cs - dy * sn, ny + dx * sn + dy * cs
    names = _net_table(doc)
    def net_name(n) -> str:
        nn = sx.get(n, "net")
        if nn is None or len(nn) < 2:
            return ""
        return str(nn[2]) if len(nn) > 2 else (str(nn[1]) if isinstance(nn[1], Str) else names.get(int(nn[1]), str(nn[1])))
    allcu = tuple(copper_index(doc))            # F.Cu, B.Cu and any inner layers
    def layers_of(p):
        return allcu if p.side == "Both" else (("F.Cu",) if p.side == "Top" else ("B.Cu",))
    pads_by_layer: dict[str, list] = {l: [] for l in allcu}
    for c in old.components:
        for p in c.pads:
            for lay in layers_of(p):
                pads_by_layer[lay].append((c.ref, p, old.nets.get(p.net, "")))
    def pad_at(lay, x, y, net):
        """The pad of `net` whose metal holds (x, y) on `lay`, the nearest
        when two do; the pad's own rectangle, turned as the pad is."""
        best = None
        for ref, p, pn in pads_by_layer.get(lay, ()):
            if pn != net:
                continue
            dx, dy = x - p.x, y + p.y
            hw, hh = p.style.width / 2 + 0.01, (p.style.height or p.style.width) / 2 + 0.01
            if abs(dx) > hw + hh or abs(dy) > hw + hh:
                continue
            ca, sa = math.cos(p.angle), math.sin(p.angle)
            u, w = dx * ca - dy * sa, dx * sa + dy * ca
            if abs(u) <= hw and abs(w) <= hh:
                d = math.hypot(dx, dy)
                if best is None or d < best[0]:
                    best = (d, ref, p)
        return best
    segs = [n for n in doc if isinstance(n, list) and n and n[0] == "segment"]
    vias = [n for n in doc if isinstance(n, list) and n and n[0] == "via"]
    def via_key(v):
        x, y = sx.floats(v, "at")
        return ("via", net_name(v), round(x, 3), round(y, 3))
    via_lays = {}
    for v in vias:
        ls = [str(q) for q in (sx.get(v, "layers") or [])[1:]]
        via_lays[via_key(v)] = allcu if ("F.Cu" in ls and "B.Cu" in ls) or not ls else tuple(l for l in ls if l in allcu)
    def node(lay, net, x, y):
        k = ("via", net, round(x, 3), round(y, 3))
        return k if k in via_lays else (lay, net, round(x, 3), round(y, 3))
    adj: dict[tuple, set] = {}
    length: dict[frozenset, float] = {}
    seg_ends = []
    for sg in segs:
        lay, net = str(sx.get(sg, "layer")[1]), net_name(sg)
        (ax, ay), (bx, by) = sx.floats(sg, "start"), sx.floats(sg, "end")
        a, b_ = node(lay, net, ax, ay), node(lay, net, bx, by)
        adj.setdefault(a, set()).add(b_); adj.setdefault(b_, set()).add(a)
        k = frozenset((a, b_))
        length[k] = min(length.get(k, 1e18), math.hypot(bx - ax, by - ay))
        seg_ends.append((sg, a, b_))
    for k in via_lays:
        adj.setdefault(k, set())
    owner: dict[tuple, tuple] = {}
    for n in adj:
        for lay in (via_lays[n] if n[0] == "via" else (n[0],)):
            hit = pad_at(lay, n[2], n[3], n[1])
            if hit is not None:
                owner[n] = (hit[1], hit[2])
                break
    # a moved pad's copper, flooded along same-net joints and stopped at a
    # pad that stayed; each node remembers the nearest moved pad's motion
    import heapq
    dist, motion, reaches = {}, {}, {}
    pq = []
    for n, (ref, p) in owner.items():
        if ref in moved and (ref, p.id) in disp:
            dist[n] = 0.0; motion[n] = disp[(ref, p.id)]; heapq.heappush(pq, (0.0, n))
    while pq:
        dn, n = heapq.heappop(pq)
        if dn > dist[n]:
            continue
        for m in adj.get(n, ()):
            if m in owner and owner[m][0] not in moved:
                continue
            dm = dn + length.get(frozenset((n, m)), 0.0) + 1e-6
            if dm < dist.get(m, 1e18):
                dist[m] = dm; motion[m] = motion[n]; heapq.heappush(pq, (dm, m))
    # which flooded nodes touch a part that stayed: their whole joined
    # region is then not the part's alone
    in_pad: dict[tuple, list] = {}
    for n, (ref, p) in owner.items():
        in_pad.setdefault((ref, p.id), []).append(n)
    region: dict[tuple, int] = {}
    stayed_regions = set()
    for s in dist:
        if s in region:
            continue
        rid = len(region) + 1
        stack = [s]; region[s] = rid
        while stack:
            n = stack.pop()
            for m in adj.get(n, ()):
                if m in owner and owner[m][0] not in moved:
                    stayed_regions.add(rid)
                    continue
                if m in dist and m not in region:
                    region[m] = rid; stack.append(m)
            if n in owner:                           # the pad joins every node in its metal
                for m in in_pad[(owner[n][0], owner[n][1].id)]:
                    if m in dist and m not in region:
                        region[m] = rid; stack.append(m)
    goes: dict[tuple, tuple] = {}
    for n in dist:
        if n in owner:
            goes[n] = disp[(owner[n][0], owner[n][1].id)]
        elif region.get(n) not in stayed_regions:
            goes[n] = motion[n]
    for sg, a, b_ in seg_ends:
        # a stub of a moved pad into copper that also reaches a part that
        # stayed: the stub and its far end go, the rest stays
        for p_, q_ in ((a, b_), (b_, a)):
            if p_ in owner and owner[p_][0] in moved and q_ not in owner and q_ not in goes:
                goes[q_] = goes[p_]
    rep = {"segments": 0, "vias": 0, "tees": tees, "left": []}
    for sg, a, b_ in seg_ends:
        ga, gb = goes.get(a), goes.get(b_)
        if ga is None or gb is None:
            if ga is not None or gb is not None:
                # one end was on copper that moved: the track stays whole and
                # is cut off there. Two such tracks meeting each other at a
                # via that left still read as joined to a test of loose ends,
                # so they are named here (the headlight's +12V drop)
                (ax, ay), (bx, by) = sx.floats(sg, "start"), sx.floats(sg, "end")
                rep["left"].append((net_name(sg), str(sx.get(sg, "layer")[1]), (ax, -ay), (bx, -by)))
            continue
        st = sx.get(sg, "start"); st[1:3] = nm_xy(*moved_to(ga, float(st[1]), float(st[2])))
        en = sx.get(sg, "end"); en[1:3] = nm_xy(*moved_to(gb, float(en[1]), float(en[2])))
        rep["segments"] += 1
    for v in vias:
        g = goes.get(via_key(v))
        if g is not None:
            x, y = sx.floats(v, "at")
            at = sx.get(v, "at"); at[1:3] = nm_xy(*moved_to(g, x, y))
            rep["vias"] += 1
    # a keepout (an antenna's rule area) goes with the pad nearest its centre
    # when that pad moved and is close: the module carries its own keepout, and
    # a put that moves several blocks at once moves each keepout with its own.
    # Nearest of every pad, moved or not: a switch moved beside a module that
    # stayed took the module's antenna keepout with it (client board route-5)
    moved_pads = [(p.x, -p.y, disp.get((c.ref, p.id)) if c.ref in moved else None) for c in old.components for p in c.pads]
    if any(q[2] is not None for q in moved_pads):
        for z in doc:
            if not (isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is not None):
                continue
            pts = [pt for poly in sx.find(z, "polygon") for pts_ in sx.find(poly, "pts") for pt in pts_ if isinstance(pt, list) and pt and pt[0] == "xy"]
            if not pts:
                continue
            cx = sum(float(pt[1]) for pt in pts) / len(pts); cy = sum(float(pt[2]) for pt in pts) / len(pts)
            near = min(moved_pads, key=lambda q: math.hypot(q[0] - cx, q[1] - cy))
            if near[2] is not None and math.hypot(near[0] - cx, near[1] - cy) <= 6.0:
                for pt in pts:
                    pt[1], pt[2] = [round(q, 4) for q in moved_to(near[2], float(pt[1]), float(pt[2]))]
                rep["keepouts"] = rep.get("keepouts", 0) + 1
    return rep


def drag(doc: list, b, x: float, y: float, dx: float, dy: float, tol: float = 0.01) -> int:
    """The copper joint at (x, y), board frame Y up: every via centred
    there and every track end there, on either layer, moved by (dx, dy)
    together, so the tracks on it stretch and stay joined. Refused when
    nothing is there, and when a pad's metal is there: a pad moves with
    its part, through put. (the simple fixes were a via
    and a track end moved, and no verb could move one.)"""
    fx, fy = x, -y
    for c in b.components:
        for p in c.pads:
            hw, hh = p.style.width / 2, (p.style.height or p.style.width) / 2
            u, w = (fx - p.x) * math.cos(p.angle) + (fy + p.y) * math.sin(p.angle), -(fx - p.x) * math.sin(p.angle) + (fy + p.y) * math.cos(p.angle)
            if abs(u) <= hw and abs(w) <= hh:
                raise SystemExit(f"drag ({x:g}, {y:g}): that is {c.ref}.{p.number}'s pad; a pad moves with its part, `move {c.ref} DX DY`")
    moved = 0
    for n in doc:
        if not (isinstance(n, list) and n):
            continue
        keys = ("at",) if n[0] == "via" else (("start", "end") if n[0] == "segment" else ())
        for key in keys:
            q = sx.get(n, key)
            if q is not None and abs(float(q[1]) - fx) <= tol and abs(float(q[2]) - fy) <= tol:
                q[1:3] = nm_xy(float(q[1]) + dx, float(q[2]) - dy)
                moved += 1
    if not moved:
        raise SystemExit(f"drag ({x:g}, {y:g}): no via or track end within {tol:g} mm; the joint's coordinates are KiCad's with Y negated (board frame, Y up)")
    return moved


def silk_unset(path: Path, face: str, size: float) -> list[str]:
    """Refs whose shown Reference label is not in `face` at `size` mm square:
    the labels `pcb silk` has not set. Hidden labels do not count."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    off = []
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        for pr in (x for x in fp if isinstance(x, list) and x and x[0] == "property" and str(x[1]) == "Reference"):
            eff = sx.get(pr, "effects")
            hide = sx.get(pr, "hide") or (sx.get(eff, "hide") if eff else None)
            if hide is not None and str(hide[1] if len(hide) > 1 else "yes") != "no":
                continue
            font = sx.get(eff, "font") if eff else None
            fc = sx.get(font, "face") if font else None
            sz = sx.get(font, "size") if font else None
            ok = (fc is not None and str(fc[1]) == face and sz is not None
                  and all(abs(float(v) - size) < 1e-3 for v in sz[1:3]))
            if not ok:
                off.append(str(pr[2]))
    return off


def ref_font(path: Path, out: Path, face: str | None, size: float | None = None, refs: set[str] | None = None) -> int:
    """Every footprint's Reference text in the named font (a system TrueType or
    OpenType face, as KiCad's text properties name it), or KiCad's stroke font
    for None; `size` mm square when given; only `refs` when given. pcbnew's Python has no font binding, so the file is edited.
    Returns the labels changed."""
    doc = sx.parse(path.read_text(encoding="utf-8"))[0]
    n = 0
    for fp in (x for x in doc if isinstance(x, list) and x and x[0] == "footprint"):
        for pr in (x for x in fp if isinstance(x, list) and x and x[0] == "property" and str(x[1]) == "Reference"):
            if refs is not None and str(pr[2]) not in refs:
                continue
            eff = sx.get(pr, "effects")
            font = sx.get(eff, "font") if eff else None
            if font is None:
                continue
            font[:] = [f for f in font if not (isinstance(f, list) and f and f[0] == "face")]
            if face:
                font.insert(1, ["face", Str(face)])
            if size is not None:
                font[:] = [f for f in font if not (isinstance(f, list) and f and f[0] == "size")]
                font.insert(2 if face else 1, ["size", size, size])
            n += 1
    out.write_text(dump(doc) + "\n", encoding="utf-8")
    return n


def keepout_grow(path: Path, out: Path, grow: float, to_edge: bool, name: str | None = None,
                 sides: tuple = ("left", "right", "top", "bottom")) -> dict:
    """A keepout (a rule area that forbids copper) made a rectangle grown by
    `grow` mm on every side; with `to_edge`, the side facing the nearest
    edge of the outline's box runs out to that edge, so an antenna's clear
    area meets the board edge (copper further from the antenna,
    the module potted). The zone's layers and rules stay; the outline clips
    nothing past it. {"was": box, "now": box, "side": edge side or None},
    boxes in the board frame (Y up)."""
    doc = sx.parse(Path(path).read_text(encoding="utf-8"))[0]
    zones = [z for z in doc if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is not None]
    def zname(z):
        n = sx.get(z, "name")
        return str(n[1]) if n else ""
    if name:
        zones = [z for z in zones if zname(z) == name]
    if len(zones) != 1:
        have = ", ".join(zname(z) or "(no name)" for z in zones) or "none"
        raise SystemExit(f"keepout: {len(zones)} keepout(s) match ({have}); name one with --name" if zones else "keepout: no keepout on this board" + (f" named {name!r}" if name else ""))
    z = zones[0]
    poly = sx.find(z, "polygon")
    pts = [pt for pg in poly for pl in sx.find(pg, "pts") for pt in pl if isinstance(pt, list) and pt and pt[0] == "xy"]
    xs = [float(p[1]) for p in pts]; ys = [-float(p[2]) for p in pts]
    was = (min(xs), min(ys), max(xs), max(ys))
    g = lambda side: grow if side in sides else 0.0      # the side against the module's pads stays
    x0, y0, x1, y1 = was[0] - g("left"), was[1] - g("bottom"), was[2] + g("right"), was[3] + g("top")
    side = None
    if to_edge:
        b = load(Path(path))
        ox = [p[0] for p in b.outline]; oy = [p[1] for p in b.outline]
        gaps = {"left": was[0] - min(ox), "right": max(ox) - was[2], "bottom": was[1] - min(oy), "top": max(oy) - was[3]}
        side = min(gaps, key=gaps.get)
        if side == "left": x0 = min(ox)
        elif side == "right": x1 = max(ox)
        elif side == "bottom": y0 = min(oy)
        else: y1 = max(oy)
    for pg in poly:
        for pl in sx.find(pg, "pts"):
            pl[1:] = [["xy", round(x, 4), round(-y, 4)] for x, y in ((x0, y0), (x0, y1), (x1, y1), (x1, y0))]
    for f in [q for q in z if isinstance(q, list) and q and q[0] == "filled_polygon"]:
        z.remove(f)
    Path(out).write_text(sx.dump(doc) + "\n", encoding="utf-8")
    return {"was": was, "now": (x0, y0, x1, y1), "side": side}


def lane_polygon(p1: tuple, p2: tuple, width: float) -> list[tuple[float, float]]:
    """The four corners of a straight lane `width` mm wide from p1 to p2
    (board frame): a ground highway laid diagonally under a dense block as a
    keepout the pour fills and no track or via enters (Micro J)."""
    import math
    (x1, y1), (x2, y2) = p1, p2
    d = math.hypot(x2 - x1, y2 - y1)
    if d == 0:
        raise ValueError("a lane needs two different points")
    nx, ny = -(y2 - y1) / d * width / 2, (x2 - x1) / d * width / 2
    return [(x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)]


def keepout_strip(path: Path, out: Path, name: str | None = None, routing: bool = False) -> list[str]:
    """Rule areas taken off the board, their names returned. With `name`, the
    ones of that name; without, every fence: a rule area that forbids tracks
    or vias and nothing else, which only the router ever needed. One that
    forbids copper pours, pads or footprints shapes the design (a pour kept
    off a strip, an antenna's clear area) and stays. The route lays fences
    under its pours; they come off after the last route (they
    hide the pours and block hand edits). `routing` widens the fence to every
    rule area that forbids no pads and no footprints, pour keepouts included:
    a board unrouted whole loses them with its copper, and an antenna's area,
    which forbids pads, stays."""
    doc = _doc(Path(path))            # read first: the tree is taken to change only when an area goes

    def is_fence(z) -> bool:
        ko = sx.get(z, "keepout")
        if ko is None:
            return False
        no = {str(e[0]) for e in ko[1:] if isinstance(e, list) and len(e) > 1 and str(e[1]) == "not_allowed"}
        if routing:
            return bool(no) and not (no & {"pads", "footprints"})
        return bool(no) and no <= {"tracks", "vias"}

    gone = [z for z in doc if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is not None
            and ((str(sx.get(z, "name")[1]) == name) if name is not None and sx.get(z, "name") is not None
                 else (name is None and is_fence(z)))]
    if gone:
        at = [i for i, z in enumerate(doc) if any(z is g for g in gone)]
        doc = None
        doc = _edit(Path(path), Path(out))
        for i in reversed(at):
            del doc[i]
        write_parsed(Path(out), doc)
    return [str(sx.get(z, "name")[1]) if sx.get(z, "name") is not None else "-" for z in gone]


def keepouts_strip(path: Path, out: Path, names: list[str]) -> list[str]:
    """keepout_strip for several names at once, one read and one write: the names of the areas taken
    off. A name no area carries takes nothing (pcb astar: the fence of each tapped pin, after the route)."""
    doc = _doc(Path(path))
    want = set(names)
    at = [i for i, z in enumerate(doc) if isinstance(z, list) and z and z[0] == "zone" and sx.get(z, "keepout") is not None
          and sx.get(z, "name") is not None and str(sx.get(z, "name")[1]) in want]
    gone = [str(sx.get(doc[i], "name")[1]) for i in at]
    if at:
        doc = None
        doc = _edit(Path(path), Path(out))
        for i in reversed(at):
            del doc[i]
        write_parsed(Path(out), doc)
    return gone


def keepout_add(path: Path, out: Path, layers: list[str], rect: tuple | None, forbid: set[str], name: str,
                pts: list[tuple[float, float]] | None = None) -> None:
    """A new keepout (rule area) on `layers`: a rectangle (x, y, w, h: board
    frame, Y up, (x, y) its bottom-left corner) or any polygon `pts` (board
    frame), forbidding each of `forbid` (tracks, vias, pads, copperpour,
    footprints) and allowing the rest. A fence that keeps other nets' tracks
    off a power pour's layer while the pour itself fills (the client control board's horn
    feed); a lane is a ground highway (lane_polygon)."""
    if pts is None:
        x, y, w, h = rect
        pts = [(x, y), (x, y + h), (x + w, y + h), (x + w, y)]
    keepouts_add(path, out, [(layers, pts, forbid, name)])


def keepouts_add(path: Path, out: Path, areas: list[tuple[list[str], list[tuple[float, float]], set[str], str]]) -> None:
    """keepout_add for many at once, one read and one write: (layers,
    board-frame polygon, forbid, name) each. An area the board already
    carries (same name, layers and polygon) is not added twice: a second
    `pcb wire --near` pass (the easy runs after the ground vias, or the
    relay) fences the same taps again."""
    import uuid
    doc = _edit(Path(path), Path(out))
    kinds = ("tracks", "vias", "pads", "copperpour", "footprints")

    def key(name, layers, xys):
        return (str(name), tuple(str(l) for l in layers), tuple((round(float(x), 3), round(float(y), 3)) for x, y in xys))
    have = set()
    for n in doc:
        if isinstance(n, list) and n and n[0] == "zone" and sx.get(n, "keepout") is not None:
            nm, ly, poly = sx.get(n, "name"), sx.get(n, "layers"), sx.get(n, "polygon")
            pts_ = sx.get(poly, "pts") if poly else None
            if nm and ly and pts_:
                have.add(key(nm[1], ly[1:], [(q[1], q[2]) for q in pts_[1:] if isinstance(q, list) and q[0] == "xy"]))
    for layers, pts, forbid, name in areas:
        k = key(name, layers, [(px, -py) for px, py in pts])
        if k in have:
            continue
        have.add(k)
        zone = ["zone", ["net", 0], ["net_name", Str("")], ["layers", *[Str(l) for l in layers]],
                ["uuid", Str(str(uuid.uuid4()))], ["name", Str(name)], ["hatch", "edge", 0.5],
                ["connect_pads", ["clearance", 0]], ["min_thickness", 0.25],
                ["keepout", *[[kd, "not_allowed" if kd in forbid else "allowed"] for kd in kinds]],
                ["fill", ["thermal_gap", 0.5], ["thermal_bridge_width", 0.5]],
                ["polygon", ["pts", *[["xy", round(px, 4), round(-py, 4)] for px, py in pts]]]]
        doc.insert(len(doc) - 1 if isinstance(doc[-1], list) and doc[-1] and doc[-1][0] == "embedded_fonts" else len(doc), zone)
    write_parsed(Path(out), doc)
