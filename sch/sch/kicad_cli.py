# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""kicad-cli as the second opinion on a written .kicad_sch: KiCad's own
ERC and its own netlist, neither of which shares a line of code with
the writer. Absent kicad-cli (env KICAD_CLI, PATH, the app bundle) the
build says so and checks nothing here.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import sexpr

# ERC types left out of sch's lines: none. The library classes were here
# while the sheet named PARTS: for symbols only the design's library has, and
# sch build printed 6 lines where KiCad showed 36.
# Every symbol now comes from the design's own row: what KiCad says, sch says
NOISE: set[str] = set()


def available() -> str | None:
    """kicad-cli wherever it is installed, whatever SCH_NO_KICAD_CLI says."""
    cands = [os.environ.get("KICAD_CLI"), shutil.which("kicad-cli")]
    return next((c for c in cands if c and os.path.isfile(c) and os.access(c, os.X_OK)), None)


def find() -> str | None:
    """kicad-cli for this process, or None. SCH_NO_KICAD_CLI=1 (sch's pytest
    sets it) takes it away: each launch is a whole KiCad, 0.35 s, and the
    suite asked about ~200 sheets no test reads KiCad's answer for.
    A build without it says so in its report and checks with its own readers."""
    if os.environ.get("SCH_NO_KICAD_CLI") == "1":
        return None
    return available()


_CONFIG: str | None = None


def parts_lib() -> Path:
    """What ${PARTS_LIB} names for every kicad-cli launch: the shared KiCad
    library in the parts repo (parts_repo.kicad_dir(), $PARTS_REPO else
    ~/parts), never a library folder inside tools, which went with the split.
    Missing, it is a SystemExit with the clone command: an ERC or netlist
    against no library finds 30 lib_symbol issues and a render no bodies,
    each with exit 0 (review B4)."""
    from . import parts_repo
    return parts_repo.require()


def env() -> dict[str, str]:
    """The environment for every kicad-cli (and pcbnew) launch: a KiCad
    settings folder of this process's own, removed at exit. kicad-cli
    rewrites kicad_common.json in its settings folder on every run; on
    parallel builds that share one folder read each other's half-written
    file and saved defaults back, and PARTS_LIB, the API server, the mouse
    buttons and every dialog size went with it. PARTS_LIB is passed as a
    plain variable, which KiCad expands like one of its own, and is always
    the parts repo's kicad/ (parts_lib()): a PARTS_LIB left in the shell from
    before the split named the old library and is not inherited."""
    global _CONFIG
    if _CONFIG is None:
        import atexit
        _CONFIG = tempfile.mkdtemp(prefix="sch-kicad-config-")
        atexit.register(shutil.rmtree, _CONFIG, True)
    e = dict(os.environ)
    e["KICAD_CONFIG_HOME"] = _CONFIG
    e["PARTS_LIB"] = str(parts_lib())
    return e


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, timeout=300, env=env())


# kicad-cli's answers by the bytes they were asked about: an edit writes the
# same sheet for its trial and its real pass, and a test suite asks about the
# same sheets many times; each launch is ~0.36 s of a whole KiCad
_ASKED: dict[tuple, object] = {}


def _key(kind: str, sheet: Path, *beside: str) -> tuple:
    import hashlib
    h = hashlib.sha256(sheet.read_bytes())
    for name in beside:
        f = sheet.parent / name
        if f.exists():
            h.update(f.read_bytes())
    return (kind, sheet.name, h.hexdigest())


def erc(sheet: Path) -> tuple[list[tuple[str, str, str]], str | None]:
    """[(severity, type, text)] for every violation not in NOISE, and a
    line of why when it could not run. `text` names the items."""
    cli = find()
    if not cli:
        return [], "kicad-cli not found: ERC not run"
    key = _key("erc", sheet, "PARTS.kicad_sym", "sym-lib-table")
    rep = _ASKED.get(key)
    if rep is None:
        with tempfile.TemporaryDirectory(prefix="sch-erc-") as tmp:
            out = Path(tmp) / "erc.json"
            r = _run([cli, "sch", "erc", "--format", "json", "--severity-all", "-o", str(out), sheet.name], sheet.parent)
            if not out.exists():
                return [], f"kicad-cli sch erc failed: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['no output']}"
            rep = json.loads(out.read_text())
        _ASKED[key] = rep
    found = []
    for sh in rep.get("sheets", []):
        for v in sh.get("violations", []):
            if v.get("type") in NOISE:
                continue
            items = "; ".join(i.get("description", "") for i in v.get("items", []))
            found.append((v.get("severity", "error"), v.get("type", ""), v.get("description", "") + (f" [{items}]" if items else "")))
    return found, None


# KiCad's escapes in a net name (EscapeString, CTX_NETNAME): a label's
# "/" is the sheet-path separator, so "I/O" comes back as "I{slash}O"
_ESCAPES = {"slash": "/", "backslash": "\\", "lt": "<", "gt": ">", "colon": ":",
            "dblquote": '"', "quote": "'", "tab": "\t", "return": "\n", "space": " ", "bar": "|"}


def unescape(name: str) -> str:
    """A KiCad net name as the circuit wrote it: {slash} back to /, and the rest."""
    return re.sub(r"\{(\w+)\}", lambda m: _ESCAPES.get(m.group(1), m.group(0)), name)


def netlist(sheet: Path, circuit=None) -> tuple[dict[str, set[tuple[str, str]]] | None, str | None]:
    """KiCad's nets, name -> {(ref, pin)}, power symbols (#PWR, #FLG)
    left out. A local label's net is "/NAME" (the sheet path): the slash
    goes. A net KiCad had to name itself (Net-(R1-Pad2), unconnected-…)
    takes the circuit's name for one of its pins, as the geometry
    readers do; without a circuit it stays as KiCad named it."""
    cli = find()
    if not cli:
        return None, "kicad-cli not found: netlist not compared"
    # a root sheet's netlist is every page's: the key takes the sibling
    # sheets too, or an edit on a page answers with the root's stale nets
    key = _key("netlist", sheet, *sorted(p.name for p in sheet.parent.glob("*.kicad_sch") if p != sheet))
    text = _ASKED.get(key)
    if text is None:
        with tempfile.TemporaryDirectory(prefix="sch-net-") as tmp:
            out = Path(tmp) / "sheet.net"
            r = _run([cli, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), sheet.name], sheet.parent)
            if not out.exists():
                return None, f"kicad-cli sch export netlist failed: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['no output']}"
            text = out.read_text()
        _ASKED[key] = text
    doc = sexpr.parse(text)
    # KiCad names a net after a component, and a split part's component
    # is U1, not the unit U1A the circuit wired: look a pin up under both
    net_of = {}
    if circuit is not None:
        for n in circuit.nets:
            for r, num in n.pins:
                p = circuit.parts.get(r)
                net_of[(r, num)] = n
                if p is not None and p.unit:
                    net_of[(p.base_ref, num)] = n
    # KiCad's nets stay KiCad's nets, pin for pin: two of its nets are never
    # joined here. A net KiCad named itself takes the circuit's name only when
    # no other net of the netlist answers to that name; on the dock-mini-battery
    # F1.2 and D2.2 sat alone on Net-(D2-Pad2), renamed VBUS_F and folded into
    # the labelled VBUS_F, and "netlist agrees" passed a sheet with two open nets
    found: list[tuple[str, str, set]] = []               # (KiCad's name, the name to compare under, pins)
    for net in sexpr.find(doc, "net"):
        name = str(sexpr.get(net, "name")[1]) if sexpr.get(net, "name") else ""
        pins = set()
        for node in sexpr.find(net, "node"):
            ref = str(sexpr.get(node, "ref")[1]); pin = str(sexpr.get(node, "pin")[1])
            if not ref.startswith("#"):
                pins.add((ref, pin))
        if not pins:
            continue
        if name.startswith("/"):
            name = name[1:]
        name = unescape(name)                         # KiCad writes a label's / as {slash} (I/O, INT/SQW)
        if circuit is not None and getattr(circuit, "labels", None):
            name = circuit.label_net(name)            # a label's text, the circuit's net (`label SVF_LP LP`)
        raw = name
        if name.startswith("Net-(") and circuit is not None:
            n = net_of.get(sorted(pins)[0])
            if n is not None:
                name = n.name
        if name.startswith("unconnected-(") and circuit is not None and net_of.get(sorted(pins)[0]) is None:
            continue                                  # on no net in the circuit either: the build's own `bare` line
        # a pin KiCad found unconnected that the circuit puts on a net stays under KiCad's name,
        # so the circuit's net shows it missing (node board's C1: a pin 0.0001 mm off its wire)
        found.append((raw, name, pins))
    claims: dict[str, int] = {}
    for _raw, name, _p in found:
        claims[name] = claims.get(name, 0) + 1
    nets: dict[str, set[tuple[str, str]]] = {}
    for raw, name, pins in found:
        if claims[name] > 1 and raw != name:
            name = raw                                # a piece of a split net keeps KiCad's own name
        nets.setdefault(name, set()).update(pins)
    return nets, None


def root_sheet(sheet: Path) -> Path:
    """The project's root sheet: the one named like the .kicad_pro beside
    it, else the sheet itself."""
    pro = next(iter(sheet.parent.glob("*.kicad_pro")), None)
    if pro is not None and pro.with_suffix(".kicad_sch").exists():
        return pro.with_suffix(".kicad_sch")
    return sheet


def project_nets(sheet: Path, without: tuple[str, ...] | list[str] = ()) -> tuple[set[frozenset] | None, str | None]:
    """Every net of the project `sheet` is a page of, as the set of
    (ref, pin) it joins, from KiCad's netlist of the root sheet. A net that
    leaves a page through a hierarchical label splits on the root's
    netlist and nowhere else (LO_BEAM_EN and ACCENT_EN off the client
    MCU page, unnoticed by a check that read the one page). The pins of
    the refs in `without` are left out, and a net left with one pin is no
    net. (None, why) without kicad-cli."""
    nets, why = netlist(root_sheet(sheet))
    if nets is None:
        return None, why
    out: set[frozenset] = set()
    for pins in nets.values():
        kept = frozenset(p for p in pins if p[0] not in without)
        if len(kept) > 1:
            out.add(kept)
    return out, None


def nets_text(nets) -> str:
    """Nets as a person reads them: `R1.1, U2.3; C3.2, U2.5`."""
    return "; ".join(", ".join(f"{r}.{p}" for r, p in sorted(k)) for k in sorted(nets, key=sorted)) or "no net"


def svg(sheet: Path, out_dir: Path) -> Path | None:
    """KiCad's own drawing of the sheet, in its colours, no frame, on white.
    Colour is how the eye tells a symbol's own pin (red) from a wire (green):
    in black and white the drafter read a switch's long pins as wire stubs."""
    cli = find()
    if not cli:
        return None
    _run([cli, "sch", "export", "svg", "-e", "-n", "-o", str(out_dir), sheet.name], sheet.parent)
    p = out_dir / f"{sheet.stem}.svg"
    if not p.exists():
        return None
    text = p.read_text(encoding="utf-8")
    clean = drop_repeated_text(drop_name_specks(text))
    if clean != text:
        p.write_text(clean, encoding="utf-8")
    return p


# A hidden net-name label (kicad_out.NAME_LABEL) as KiCad's SVG draws it:
# its text, invisible, then the text again as strokes at the 0.01 mm size,
# then the flag's outline. KiCad strokes every glyph segment 0.254 mm wide
# with round caps, so "drawn too small to see" came out a 0.3 mm blob
# hanging off the pin tip, and at tile scale the eye read the pin line
# under it as a wire that stops there: the drafter saw "a gap between the
# wire and the pin" on every button of faders-b. The SVG and the PNG
# both had the pin line; the blob is what went.
_SPECK = re.compile(
    r'<text\b[^>]*\bfont-size="(?P<fs>[\d.]+)"[^>]*>[^<]*</text>\s*'
    r'<g class="stroked-text">(?:(?!</g>).)*</g>'
    r'(?P<box>\s*<path\s+style="[^"]*"\s*d="(?P<d>[^"]*)"\s*/>)?', re.S)
SPECK_FONT = 0.1      # mm: the label is drawn at NAME_SIZE (0.01); real text is 1.27 and up
SPECK_BOX = 0.5       # mm: the flag outline drawn around a speck is no wider than this


def drop_name_specks(text: str) -> str:
    """KiCad's SVG without the hidden net-name labels' specks (above):
    any stroked text drawn under SPECK_FONT, and the flag outline right
    after it. Everything else is left byte for byte."""
    def cut(m):
        if float(m.group("fs")) >= SPECK_FONT:
            return m.group(0)
        if m.group("box"):
            nums = [float(v) for v in re.findall(r"-?\d+\.?\d*", m.group("d"))]
            xs, ys = nums[0::2], nums[1::2]
            if xs and (max(xs) - min(xs) > SPECK_BOX or max(ys) - min(ys) > SPECK_BOX):
                return m.group("box")      # not the speck's flag: keep it
        return ""
    return _SPECK.sub(cut, text)


# KiCad's plot draws a symbol's fields a second time, byte for byte, when that symbol's box (its
# body, pins and fields together) overlaps another symbol's: an input row's series resistor against
# the divider foot standing a column in from it. Stroked twice, the reference and value came out
# heavier than their neighbours', and the drafter read it as bold or doubled text on tile after tile
# (voice-backend's SVF, the VCA library block). The sheet holds one copy; the picture shows one.
_TEXT_BLOCK = re.compile(r'<text\b[^>]*>[^<]*</text>\s*<g class="stroked-text">(?:(?!</g>).)*</g>\s*', re.S)


def drop_repeated_text(text: str) -> str:
    """KiCad's SVG with each stroked text drawn once: a text block identical to one already drawn, at
    the same place, is dropped. Everything else is left byte for byte."""
    seen: set = set()
    def cut(m):
        key = m.group(0).strip()
        if key in seen:
            return ""
        seen.add(key)
        return m.group(0)
    return _TEXT_BLOCK.sub(cut, text)


# The picture the drafter reads. Its Read tool hands the model an image of
# at most about 1.15 megapixels and 1568 px on the long side, shrinking
# anything bigger: thermo's CH32 tile went out at 10 px/mm, 2313 x 2193 px,
# and arrived at half that, its 1.27 mm pin names 6 px tall.
# 
# So each picture is drawn at the size it arrives at, and a block too big
# to keep its smallest text legible in one is cut into windows.
VIEW_PX = 1_150_000          # pixels in one picture as the model receives it
VIEW_LONG = 1568             # px, its long side
TEXT_MM = 1.27               # KiCad's text, the smallest on every sheet sch writes
TEXT_PX = 12                 # px a line of text needs to be read
MIN_PX_MM = TEXT_PX / TEXT_MM
MAX_PX_MM = 14.0             # px/mm past which a picture only costs more


def fit(w: float, h: float) -> float:
    """px per mm for a window of w x h mm: as large as one received picture
    allows, no larger than MAX_PX_MM."""
    return min(MAX_PX_MM, (VIEW_PX / max(w * h, 1e-6)) ** 0.5, VIEW_LONG / max(w, h, 1e-6))


def windows(layout, refs: list[str]) -> list[list[str]]:
    """A block cut into the windows its text stays legible in: [refs] when
    one picture holds it at MIN_PX_MM. Otherwise each chip or connector
    (U, IC, J, P, CN or X, more than three pins) with the parts wired to it, a chain of small
    parts followed to the end (R2 then D1 off a chip's pin), a part on
    power nets alone going to the nearest; then windows merged, smallest
    union first, while the union still fits."""
    from . import blocks as bl

    def size(rs):
        x0, y0, x1, y1 = bl.block_extent(layout, rs)
        return x1 - x0, y1 - y0
    placed = [r for r in refs if r in layout.placements]
    if not placed or fit(*size(placed)) >= MIN_PX_MM:
        return [placed or list(refs)]
    parts = layout.circuit.parts
    anchors = [r for r in placed if re.match(r"(U|IC|J|P|CN|X)\d", r) and len(parts[r].comp.symbol.pins) > 3]
    if not anchors:
        return [placed]
    owner = {a: a for a in anchors}
    nets = [[r for r, _n in n.pins if r in placed] for n in layout.circuit.nets if not n.power]
    grew = True
    while grew:                                    # out from the chips along signal nets
        grew = False
        for members in nets:
            held = [owner[r] for r in members if r in owner and owner[r] in anchors]
            if not held:
                continue
            for r in members:
                if r not in owner:
                    owner[r] = held[0]; grew = True
    pos = lambda r: (layout.placements[r].x, layout.placements[r].y)
    for r in placed:
        if r not in owner:
            x, y = pos(r)
            owner[r] = min(anchors, key=lambda a: (pos(a)[0] - x) ** 2 + (pos(a)[1] - y) ** 2)
    wins = [[a] + [r for r in placed if owner[r] == a and r != a] for a in anchors]
    while len(wins) > 1:
        best = None
        for i in range(len(wins)):
            for j in range(i + 1, len(wins)):
                w, h = size(wins[i] + wins[j])
                if fit(w, h) >= MIN_PX_MM and (best is None or w * h < best[0]):
                    best = (w * h, i, j)
        if best is None:
            break
        _a, i, j = best
        wins[i] = wins[i] + wins.pop(j)
    return wins


def block_tiles(sheet: Path, layout, tiles_dir: Path, px: float | None = None) -> list[Path]:
    """One picture per block cut from KiCad's own SVG of the sheet, so
    the look is what the editor shows. KiCad's SVG is the page in mm,
    so a block's window on the page becomes the root viewBox and the
    rest of the file is untouched. Written under tiles/kicad/ (the
    review gate hashes tiles/*.svg only), each at the scale it reaches
    the drafter at (fit). A block whose text would not read in one
    picture gets its windows too, block-NAME.w1 ... (windows), and its
    whole picture is the overview. `px` fixes the scale. Returns the
    PNGs, or the SVGs when rsvg-convert is not here or SCH_NO_PNG=1."""
    import re
    import subprocess
    from . import blocks as bl
    from .kicad_out import sheet_frame
    groups = getattr(layout, "blocks", {}) or {}
    if not groups or not find():
        return []
    with tempfile.TemporaryDirectory(prefix="sch-ksvg-") as tmp:
        src = svg(sheet, Path(tmp))
        if src is None:
            return []
        text = src.read_text(encoding="utf-8")
    m = re.search(r'<svg\b[^>]*viewBox="([\d. ]+)"[^>]*>', text, re.S)
    if not m:
        return []
    ox, oy, _ = sheet_frame(layout)
    out_dir = tiles_dir / "kicad"
    out_dir.mkdir(parents=True, exist_ok=True)
    from .render import tile_rasterizer
    conv = tile_rasterizer()
    made = []

    def cut(refs, out):
        x0, y0, x1, y1 = bl.block_extent(layout, refs)
        X0, X1, Y0, Y1 = ox + x0, ox + x1, oy - y1, oy - y0
        s = px or fit(X1 - X0, Y1 - Y0)
        head = re.sub(r'width="[^"]*" height="[^"]*" viewBox="[^"]*"',
                      f'width="{(X1 - X0) * s:.0f}" height="{(Y1 - Y0) * s:.0f}" viewBox="{X0:.3f} {Y0:.3f} {X1 - X0:.3f} {Y1 - Y0:.3f}"', m.group(0))
        out.write_text(text.replace(m.group(0), head, 1), encoding="utf-8")
        if conv:
            subprocess.run([conv, "-b", "white", str(out), "-o", str(out.with_suffix(".png"))], check=False)
            made.append(out.with_suffix(".png") if out.with_suffix(".png").exists() else out)
        else:
            made.append(out)

    for name, refs in groups.items():
        if len(refs) == 1 and name == refs[0]:
            continue
        for old in out_dir.glob(f"block-{name}.w*.*"):
            old.unlink()
        cut(refs, out_dir / f"block-{name}.svg")
        wins = windows(layout, refs) if px is None else [refs]
        if len(wins) > 1:
            for k, w in enumerate(wins, 1):
                cut(w, out_dir / f"block-{name}.w{k}.svg")
            (out_dir / f"block-{name}.windows.json").write_text(json.dumps(wins))
    return made


def tile_windows(tiles_dir: Path, tile: str) -> list[tuple[Path, list[str]]]:
    """A tile's windows, in order: (tiles/kicad/TILE.wK.png or .svg, the parts in it)."""
    d = tiles_dir / "kicad"
    try:
        wins = json.loads((d / f"{tile}.windows.json").read_text())
    except (OSError, ValueError):
        return []
    out = []
    for k, refs in enumerate(wins, 1):
        pic = next((f for f in (d / f"{tile}.w{k}.png", d / f"{tile}.w{k}.svg") if f.exists()), None)
        if pic is not None:
            out.append((pic, refs))
    return out
