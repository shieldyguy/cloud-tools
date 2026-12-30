# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The look, on the record — and the gate on the record.

A build ends by naming its tiles and asking two questions of each: is
this beautiful, what would you move first. Asking was not enough 
(a build with every tile blank went straight to the board tool, and
nobody had looked). Reminding was not enough either (seven blocks
handed over with every answer blank; the builder had filtered the
reminder out of its own terminal). So:

- the build writes build/sch/review.txt, one entry per tile with the
  tile's content hash and the two answers;
- an answer written for an older tile is kept and marked stale, so the
  worklist survives an edit and one look at the final drawing closes
  it, not one look per move;
- the deliverable — the sheet, .pdf, BOM — is written only
  when `gate` returns nothing: every tile answered against its current
  hash, `beautiful: yes`, every "move first" closed with nothing left to
  move, and the closing answer naming at least one part in that tile;
  a fault no
  command reaches is an `outside:` line; the drafter's yes is filed as it said it;
- every consumer of a sheet — pcb seed, sch add, export — calls the
  same `gate` and refuses on the same list.

The banner a drawing wears while unreviewed (render.stamp) and the
claims map drawn under a tile are stripped before hashing, so neither
review state nor the engine's bookkeeping changes the hash.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

HEAD = ("# One tile per entry. Look at the picture, then answer all three lines. The hash is the tile's\n"
        "# content: a changed tile keeps its answers and marks them (stale: HASH); look again and rewrite.\n"
        "# A closing answer says `move first: nothing` and names a part in the tile; a fault no\n"
        "# command reaches is an `outside:` line, and a tile it keeps from beautiful stays open.\n"
        "# `looked by` is who looked. The gate is here so that\n"
        "# somebody actually looked, and the record could not tell a drafter's look from the\n"
        "# builder writing its own pass.\n")

UNRECORDED = "unrecorded (answered before this line was asked for)"

STALE = re.compile(r"\s*\(stale: ([0-9a-f]{8})\)\s*$")
CLOSED = re.compile(r"^(nothing|none|no)\b", re.I)
YES = re.compile(r"^yes\b", re.I)
# a move the builder cannot apply because it is a question: "ask the designer: ...",
# "is the ground above J1 one I can move?" (svf block-IO)
ASK = re.compile(r"^(?:(?:nothing|none|no)\s*[:,-]?\s*)?ask\b", re.I)
QUESTION = re.compile(r"^(?:can|could|may|shall|should|is|are|do|does|which|what|why|how|would|will)\b", re.I)
RULE = "sign the tile, or name the one move you are sure of; a question is not a move"
# The drafter's yes is a yes. A word filter here once read its prose and filed a yes as a no
# ("SW1 is fine" on dock-h503's POWER tile, after four patches for the same fault): the filer
# files what the drafter said and never disagrees with it (the author, 12/13).
STALL = "stall: the drafter asked instead of naming a move"


CLAIMS = re.compile(r'<g class="claims">.*?</g>\n?', re.S)
# a zero printed with a sign: a coordinate that rounds to zero reads
# "-0.0" or "0.0" by which side it came from, and a block grown elsewhere
# moved the sheet's origin enough to flip one in KEYS (microj)
NEG_ZERO = re.compile(r'(?<![\w.])-(0(?:\.0+)?)(?![\d.])')


# the tile's corner caption, the design's name: not drawing, so a rename does
# not stale a filed answer (buttons, pots, dock-mini)
CAPTION = re.compile(r'^\s*<text x="6" y="14" font-size="11" fill="#666">[^<]*</text>\s*$')

# the direction a flag is drawn with: render writes it on the flag's name (data-shape="input"),
# since KiCad draws the label's shape by it and the tile's own picture draws one box for all. A
# `flag NET in` turned to `out` is a new hash. Answers filed before 12/28 were hashed without it,
# so every older form of the hash is read with it off (PR 24)
FLAG_SHAPE = re.compile(r' data-shape="[^"]*"')


PIN_BLOCKS = Path(__file__).resolve().parent.parent / "docs" / "pin-blocks.md"


def pin_blocks() -> str:
    """pin-blocks.md as a builder is pointed at it: the rules a sheet is drawn and judged by 
    (before any drafting, and whenever a tile fails)."""
    home = str(Path.home())
    s = str(PIN_BLOCKS)
    return "~" + s[len(home):] if s.startswith(home) else s


def before_drafting() -> str:
    """The line ahead of the first drawing line of a design."""
    return (f"read {pin_blocks()}'s opening and the first steps of The procedure first, and the drawing lines in "
            f"`sch help-format`: how the sheet is drawn and changed; `sch rules DESIGN --tile NAME` names any rule a tile breaks")


def fix_no(pj, tile: str) -> str:
    """What a builder does with a tile the drafter said no to: the rule it breaks, then the drawing fixed by
    pin-blocks.md's way (the circuit file's drawing lines and a rebuild), then the look again."""
    block = tile[len("block-"):] if tile.startswith("block-") else tile
    return (f"sch rules {pj.root} --tile {tile} names the pin-blocks rule it breaks; fix it the way {pin_blocks()} "
            f"draws (the circuit file's drawing lines, then sch rebuild {pj.circuit} --block {block}; never "
            f"coordinate moves), then {call(pj.root)}")


def tool_call(tool: str, root=None, **kw) -> str:
    """The look as a gate line names it: the verb that makes the packet, then the one that files
    the answer."""
    if tool == "sch_review":
        return f"sch review {kw['design']} -- look at every open tile, then sch review {kw['design']} --from FILE"
    return f"pcb review {kw['board']}" + (" --copper" if kw.get("copper") else "")


def call(design, windows: str = "") -> str:
    """The review step as an agent takes it (tool_call): the MCP tool and its
    shell form. Every gate message ends with this. The folder is
    absolute: the tool wants one, and `design="."` was printed (board#7)."""
    if Path(design).exists():
        design = Path(design).resolve()
    return tool_call("sch_review", design=str(design), **({"windows": [windows]} if windows else {}))

def _canon(text: str, claims: bool = False, signed: bool = False, named: bool = False, cut: bool = False, shaped: bool = True) -> str:
    """The drawing as the review sees it: the banner off, the grid off (its
    phase follows the tile's clip, not the block), the claims map off, and
    the elements in sorted order. Emitted in the order the sheet lists them,
    a pull of a KiCad save reordered wires and pin strokes in 24 tiles
    that drew the same picture, and every answer filed for them went stale.
    The claims map titles each port cell with the port's ref, which
    a --fresh build numbers differently from the plain build after it, so
    the same drawing hashed two ways and a filed answer went stale
    (summer-tlv9002-3v3). `claims=True` keeps the map: the hash
    answers were filed under. A zero's sign is not
    drawing; `signed=True` keeps it, the hash answers were filed under.
Nor is where a wire's run is cut: each net's runs are
    merged (wirecanon); `cut=True` keeps the pieces, the hash answers were
    filed under. A flag's direction is drawing; `shaped=False` leaves it
    out, the hash answers were filed under."""
    from .render import unstamp
    text = unstamp(text)
    if not claims:
        text = CLAIMS.sub("", text)
    if not signed:
        text = NEG_ZERO.sub(r"\1", text)
    if not shaped:
        text = FLAG_SHAPE.sub("", text)
    lines = [l for l in text.splitlines() if 'stroke="#eef"' not in l]
    if not named:
        lines = [l for l in lines if not CAPTION.match(l)]
    if not cut:
        from .wirecanon import canon
        lines = canon(lines)
    return "\n".join(sorted(lines))


def tile_hash(svg: Path) -> str:
    return hashlib.sha256(_canon(svg.read_text()).encode()).hexdigest()[:8]


def unshaped_hash(svg: Path) -> str:
    """An older hash answers were filed under: no flag's direction in it."""
    return hashlib.sha256(_canon(svg.read_text(), shaped=False).encode()).hexdigest()[:8]


def cut_hash(svg: Path) -> str:
    """An older hash answers were filed under: wires as cut."""
    return hashlib.sha256(_canon(svg.read_text(), cut=True, shaped=False).encode()).hexdigest()[:8]


def named_hash(svg: Path, text: str | None = None) -> str:
    """An older hash answers were filed under: the design's name
    caption in. `text` stands in for the file (a rename re-keys with the old
    name written back)."""
    return hashlib.sha256(_canon(text if text is not None else svg.read_text(), named=True, cut=True, shaped=False).encode()).hexdigest()[:8]


def claims_hash(svg: Path) -> str:
    """An older hash answers were filed under: the claims map in."""
    return hashlib.sha256(_canon(svg.read_text(), claims=True, signed=True, named=True, cut=True, shaped=False).encode()).hexdigest()[:8]


def signed_hash(svg: Path) -> str:
    """An older hash answers were filed under: zeros signed."""
    return hashlib.sha256(_canon(svg.read_text(), signed=True, named=True, cut=True, shaped=False).encode()).hexdigest()[:8]


def legacy_hash(svg: Path) -> str:
    """The hash answers were filed under: the whole SVG, in order."""
    from .render import unstamp
    return hashlib.sha256(FLAG_SHAPE.sub("", unstamp(svg.read_text())).encode()).hexdigest()[:8]


def _is_for(filed: str | None, svg: Path, h: str) -> bool:
    """An answer filed for the picture this tile shows, under any of its hashes. One filed under an
    older form says nothing of the flags' directions: it stands for the drawing, and review.txt's
    line moves onto today's hash at the next build (_write), which holds it to them from then on."""
    return bool(filed) and filed in (h, unshaped_hash(svg), cut_hash(svg), named_hash(svg), signed_hash(svg), claims_hash(svg), legacy_hash(svg))


def carry(pj, old_svg) -> list[str]:
    """Answers filed for a picture the tile still draws, moved onto its hash
    now. `old_svg(tile)` is the tile's SVG as it stood when the answers were
    filed (a git revision, from the CLI), or None. An answer moves only when
    its filed hash is that old SVG's own, in any form, and the old picture
    is the one the tile draws now. For the test board, whose 24 unchanged
    tiles went stale when a pull reordered them under the whole-file hash.
    Returns the tiles whose answers moved."""
    from .render import unstamp
    sha8 = lambda s: hashlib.sha256(s.encode()).hexdigest()[:8]
    entries = parse(pj.review) if pj.review.exists() else {}
    moved = []
    for tile, e in entries.items():
        svg = pj.tiles / f"{tile}.svg"
        was_for = e.get("stale") or e.get("hash")
        if not svg.exists() or not was_for or not (e["beautiful"] and e["move"]):
            continue
        h = tile_hash(svg)
        if not e.get("stale") and _is_for(was_for, svg, h):
            continue                                    # current already
        old = old_svg(tile)
        if old is None:
            continue
        same = sha8(_canon(old)) == h or (not FLAG_SHAPE.search(old) and sha8(_canon(old)) == unshaped_hash(svg))
        if was_for in (sha8(unstamp(old)), sha8(_canon(old, claims=True, signed=True, cut=True)), sha8(_canon(old, signed=True, cut=True)),
                       sha8(_canon(old, cut=True)), sha8(_canon(old))) and same:
            e["hash"], e["stale"] = h, None
            moved.append(tile)
    if moved:
        _write(pj, entries)
    return moved


# ---- a tile's own drawing ----
#
# A block's tile is a window: it shows the block and whatever else stands in the window, at
# the place the window has on the sheet. Its hash is of that picture, so a neighbour's flag
# moved inside the window, or the block's frame grown a grid by an edit elsewhere, made a new
# hash and the tile's answer went stale: on the 4x4 audio interface's ten blocks 102 of 289
# looks were at a tile already signed once, 35 of them signed again as drawn. The answer
# follows the tile while the block's own drawing is what was looked at: its parts as the
# sheet draws them, the ports on their pins, the wires that reach them, each measured from
# the block's own corner.

def own_path(pj) -> Path:
    return pj.work / "tile-own.json"


def own_drawing(sc, layout, refs) -> str:
    """A block's own drawing, hashed: every stroke, pin and text of its parts as the sheet
    scene `sc` has them, and from the layout its ports (the ones on its pins and the ones its
    wires end on) and its wires (an end on one of its pins or ports, or joined onto one that
    has). The parts are measured from their own lowest corner and the ports and wires from
    the parts' lowest placement, so the block moved whole on the sheet is the same drawing.

    Returned as DRAWING+FLAGS: after the plus, the direction each flag on the block's nets is
    drawn with (the scene's, read from the sheet: every flag of such a net, wherever it
    stands). Without it a flag turned from in to out left the own drawing as it was, and the
    answer followed the tile onto its new hash. A record kept before 12/28 has no plus (_own_same)."""
    refs = set(refs)
    n = lambda v: f"{round(v, 2) + 0.0:.2f}"
    items = sorted((it for it in sc.items if it.ref in refs), key=lambda it: it.ref)
    xs = [v for it in items for g in (it.segs, it.pins) for q in g for v in (q[0], q[2])]
    ys = [v for it in items for g in (it.segs, it.pins) for q in g for v in (q[1], q[3])]
    ax, ay = (min(xs), min(ys)) if xs else (0.0, 0.0)
    lines = []
    for it in items:
        lines.append(f"part {it.ref} {it.kind}")
        lines += sorted("seg " + " ".join(n(v) for v in (q[0] - ax, q[1] - ay, q[2] - ax, q[3] - ay)) for q in it.segs)
        lines += sorted("pin " + " ".join(n(v) for v in (q[0] - ax, q[1] - ay, q[2] - ax, q[3] - ay)) for q in it.pins)
        lines += sorted("arc " + " ".join(n(v) for v in (q[0] - ax, q[1] - ay, q[2] - ax, q[3] - ay, q[4])) + f" {q[5]} {q[6]}" for q in it.arcs)
        lines += sorted("circle " + " ".join(n(v) for v in (q[0] - ax, q[1] - ay, q[2])) for q in it.circles)
        lines += sorted(f"text {t.s!r} {n(t.x - ax)} {n(t.y - ay)} {n(t.h)} {t.anchor} {n(t.angle)}" for t in it.texts)
    here = [layout.placements[r] for r in refs if r in layout.placements]
    bx, by = (min(p.x for p in here), min(p.y for p in here)) if here else (0.0, 0.0)
    pin_of = {pid: pin for pin, pid in layout.port_for.items()}
    mine: set = set()
    while True:
        more = {i for i, w in enumerate(layout.wires) if i not in mine and any(
            (e[0] == "pin" and e[1] in refs) or (e[0] == "port" and pin_of.get(e[1], ("",))[0] in refs)
            or (e[0] == "wire" and e[1] in mine) for e in (w.end1, w.end2))}
        if not more:
            break
        mine |= more
    pids = {pid for pin, pid in layout.port_for.items() if pin[0] in refs}
    pids |= {e[1] for i in mine for e in (layout.wires[i].end1, layout.wires[i].end2) if e[0] == "port"}
    lines += sorted(f"port {po.net} {po.kind} {n(po.x - bx)} {n(po.y - by)} {n(po.angle)} {int(bool(getattr(po, 'box', False)))}"
                    for po in layout.ports if po.id in pids)
    lines += sorted(f"wire {layout.wires[i].net} " + " ".join(f"{n(x - bx)},{n(y - by)}" for x, y in layout.wires[i].points) for i in mine)
    nets = {po.net for po in layout.ports if po.id in pids}
    flags = sorted(f"{it.net} {it.flag_shape}" for it in sc.items
                   if it.kind == "port" and getattr(it, "flag_shape", "") and getattr(it, "net", None) in nets)
    return (hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16] + "+"
            + hashlib.sha256("\n".join(flags).encode()).hexdigest()[:8])


def _own_same(kept: str, now: str) -> bool:
    """A kept own drawing against the one drawn now. One kept before the flags' directions were
    part of it (no plus) is held to the drawing alone."""
    return bool(kept) and (kept == now or ("+" not in kept and kept == now.split("+")[0]))


def _owns(pj) -> dict:
    try:
        return json.loads(own_path(pj).read_text())
    except (OSError, ValueError):
        return {}


def carry_own(pj) -> list[str]:
    """Answers filed for a block tile whose own drawing is the one that was looked at
    (own_drawing, kept at the filing), moved onto the hash the tile has now. Returns the tiles
    whose answers moved; a tile whose answer was filed before its own drawing was kept is
    not among them."""
    entries = parse(pj.review) if pj.review.exists() else {}
    own = _owns(pj)
    try:
        seen = json.loads(seen_path(pj).read_text())
    except (OSError, ValueError):
        seen = {}
    moved, synced = [], False
    for tile, e in entries.items():
        svg = pj.tiles / f"{tile}.svg"
        was_for = e.get("stale") or e.get("hash")
        old = seen.get(tile) or {}
        if not svg.exists() or not was_for or not (e["beautiful"] or e["move"] or e["note"]):
            continue
        h = tile_hash(svg)
        if _is_for(was_for, svg, h):
            # current already. Under an older form of the hash, review.txt's line moves onto today's
            # (_write), and the record of what was looked at goes with it: left on the old hash it
            # matched no later answer, and the tile lost its carry from then on. Its own drawing is
            # the one looked at, so the flags' directions as drawn now are kept with it
            if was_for != h and old.get("hash") == was_for:
                old["hash"] = h
                if _own_same(old.get("own") or "", own.get(tile) or ""):
                    old["own"] = own[tile]
                synced = True
            continue
        if old.get("hash") == was_for and _own_same(old.get("own") or "", own.get(tile) or ""):
            e["hash"], e["stale"] = h, None
            old["hash"], old["own"] = h, own[tile]
            moved.append(tile)
    if moved:
        _write(pj, entries)
    if moved or synced:
        seen_path(pj).write_text(json.dumps(seen, indent=1) + "\n")
    return moved


NUM = re.compile(r"-?\d+(?:\.\d+)?")


def same_print(a: str, b: str, tol: float = 0.1) -> bool:
    """Two tile SVGs that draw one picture: every element the same but for
    numbers a print's last digit apart. Before render rounded a tile's
    offsets a frame that moved printed a .x5 either way, and the
    faders' tile hashed two ways on one drawing."""
    if not FLAG_SHAPE.search(a):
        b = FLAG_SHAPE.sub("", b)                       # a print from before flags carried their direction: the drawing alone
    def groups(text):
        out: dict = {}
        for line in _canon(text).splitlines():
            out.setdefault(NUM.sub("N", line), []).append([float(v) for v in NUM.findall(line)])
        return out
    ga, gb = groups(a), groups(b)
    if ga.keys() != gb.keys():
        return False
    for k, va in ga.items():
        vb = gb[k]
        if len(va) != len(vb):
            return False
        for x, y in zip(sorted(va), sorted(vb)):
            if any(abs(p - q) > tol + 1e-9 for p, q in zip(x, y)):
                return False
    return True


def carry_print(pj, before: dict[str, str]) -> list[str]:
    """Answers filed for a tile's picture as this build found it, moved to
    the hash it has now when the new SVG is the same picture printed a
    digit apart (same_print). `before`: tile -> its SVG text before the
    build. A one-time move for every tile the rounding fix reprints, and a
    guard on any print noise after it. Returns the tiles whose answers moved."""
    entries = parse(pj.review) if pj.review.exists() else {}
    moved = []
    for tile, e in entries.items():
        svg = pj.tiles / f"{tile}.svg"
        old = before.get(tile)
        was_for = e.get("stale") or e.get("hash")
        if old is None or not svg.exists() or not was_for or not (e["beautiful"] or e["move"]):
            continue
        h = tile_hash(svg)
        if _is_for(was_for, svg, h):
            continue                                    # current already
        sha8 = lambda s: hashlib.sha256(s.encode()).hexdigest()[:8]
        from .render import unstamp
        if was_for not in (sha8(_canon(old)), sha8(_canon(old, shaped=False)), sha8(_canon(old, cut=True, shaped=False)),
                           sha8(FLAG_SHAPE.sub("", unstamp(old)))):
            continue                                    # the answer was for another picture than the one on disk
        if same_print(old, svg.read_text()):
            e["hash"], e["stale"] = h, None
            moved.append(tile)
    if moved:
        _write(pj, entries)
    return moved


def asks(move: str) -> bool:
    """A `move first` that is a question, not a move the builder can apply."""
    m = (move or "").strip()
    if ASK.match(m):
        return True
    return not CLOSED.match(m) and ("?" in m or bool(QUESTION.match(m)))


def answer(e: dict, refs: list[str]) -> tuple[str, str]:
    """(state, detail) for an answer filed at the tile's current hash: the
    one place that says what signs a tile. Signed (`fresh`) is `beautiful:
    yes` with a part of the tile named: the drafter's yes is a yes, and what
    it names beside a yes is a note, not a no (dock-h503's POWER tile: three
    looks, three yeses, each held open on a different aside; the author, 12/13).
    Under `beautiful: no` the tile is open on the move it names."""
    yes = bool(YES.match(e["beautiful"]))
    if not yes:
        if e.get("note", "").startswith("stall:") and not e["move"]:
            return "open", e["note"]
        if asks(e["move"]):
            return "open", f"{STALL}: {e['move']}"
        if not CLOSED.match(e["move"]):
            return "open", e["move"]
    said = e["beautiful"] + " " + e["move"]
    # an answer closed by the ruled check named something the rules could be held to: it looked,
    # whether or not it wrote a refdes (the summer's "the downward VREF symbol on pin 3")
    named = (not refs or any(re.search(rf"\b{re.escape(r)}\b", said) for r in refs)
             or bool(e.get("ruled")) or e.get("note", "").startswith("ruled:"))
    if not YES.match(e["beautiful"]):
        return "open", (f"beautiful: no, no move named (beautiful: {e['beautiful']} / move first: {e['move']}); a tile signs "
                        "only on `beautiful: yes`; a fault no command reaches is an `outside:` line for the builder, "
                        "and the tile stays open until a tool reaches it")
    if not named:
        return "thin", f"names none of {', '.join(refs)}"
    return "fresh", e["move"]


def parse(path: Path) -> dict[str, dict]:
    """tile -> {hash, beautiful, move, looked, note, stale}: `stale` is the hash
    the answers were written for when it is not the tile's, else None."""
    out: dict[str, dict] = {}
    cur = None
    for line in path.read_text().splitlines() if path.exists() else []:
        m = re.match(r"^tile (\S+) ([0-9a-f]{8,})\s*$", line)
        if m:
            cur = out.setdefault(m.group(1), {"hash": m.group(2), "beautiful": "", "move": "", "looked": "", "note": "", "stale": None})
            cur["hash"] = m.group(2)
            continue
        if cur is None:
            continue
        for key, pat in (("beautiful", r"^\s+beautiful:\s*(.*)$"), ("move", r"^\s+move first:\s*(.*)$"),
                         ("looked", r"^\s+looked by:\s*(.*)$"), ("note", r"^\s+note:\s*(.*)$")):
            m = re.match(pat, line)
            if m:
                text = m.group(1).strip()
                sm = STALE.search(text)
                if sm:
                    cur["stale"] = sm.group(1)
                    text = STALE.sub("", text).strip()
                cur[key] = text
    return out


def _line(key: str, text: str, stale: str | None) -> str:
    return f"  {key}: {text}" + (f" (stale: {stale})" if stale and text else "")


def rounds_path(pj) -> Path:
    return pj.work / "review-rounds.json"


def rounds(pj) -> dict[str, int]:
    """How many times each tile's answer has been written or rewritten.
    Round three on one tile is the third of a kind: defend or one move,
    not a fourth sweep (one tile has gone four rounds)."""
    try:
        return {k: int(v["n"]) for k, v in json.loads(rounds_path(pj).read_text()).items()}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _count_rounds(pj, old: dict[str, dict]) -> None:
    """An answer that differs from the one last seen, and is not empty, is
    a new round: kept under the tile's `rounds`, in order, with the hash it
    answered and who looked. `n` and `last` stay for the readers of the
    count. Until only the last answer was kept, and thermo's earlier
    rounds survived only as quotes in its LOG. Called by write_template
    before it rewrites, and by file_answers after it files."""
    try:
        seen = json.loads(rounds_path(pj).read_text())
    except (OSError, ValueError):
        seen = {}
    from datetime import datetime
    for tile, e in old.items():
        text = (e["beautiful"] + " | " + (e["move"] or e.get("note", ""))).strip(" |")
        if not text:
            continue
        rec = seen.get(tile) or {"n": 0, "last": ""}
        rec.setdefault("rounds", [])
        if text != rec["last"]:
            rec["n"] += 1
            rec["last"] = text
            rec["rounds"].append({"n": rec["n"], "hash": e.get("stale") or e.get("hash"), "beautiful": e["beautiful"],
                                  "move": e["move"], "note": e.get("note", ""), "looked": e.get("looked", ""),
                                  "filed": datetime.now().isoformat(timespec="seconds")})
        seen[tile] = rec
    rounds_path(pj).write_text(json.dumps(seen, indent=1))


def write_template(pj) -> Path:
    old = parse(pj.review)
    _count_rounds(pj, old)
    return _write(pj, old)


REPORT_TILE = re.compile(r"^tile (\S+)(?: ([0-9a-f]{8}))?\s*$")


def plain(line: str) -> str:
    """A report line with the markdown taken off: bold, a bullet or heading
    mark, backticks round the line (pcb's copper round 2 on the svf,
    came back as `**copper svf ...**` and the round was lost to the parse)."""
    s = line.strip().replace("**", "")
    s = re.sub(r"^(?:[-*>]\s+|#+\s*)", "", s).strip()
    return s.strip("`").strip()


# The drafter's report as it writes it, not as the form spells it: keys in
# any case, wrapped in bold or backticks, a dash for the colon, and a bare
# `nothing:` line for the closing answer. The night run's block-SENSOR
# answered `beautiful: yes` and `nothing: SENSOR stands because.
# ..` three times and was refused each time as "move first=''"; the
# same empty move made the second ask get a legible answer on 5 of 6 calls.
_EM = "`*_"
REPORT_KEY = re.compile(r"^[`*_]*(beautiful|wrong[ -]first|move[ -]first|nothing|also|outside|defect|ruled)[`*_]*"
                        r"\s*(?::|\u2014|\u2013|\s-\s)[`*_]*\s*(.*)$", re.I)
# a block name may hold an underscore (CHAIN_A, the blind node): the name
# stops at a space, backtick or star, and only a closing _ of italics comes off
REPORT_TILE_ANY = re.compile(r"^[`*_#\s]*tile:?\s+_?([^\s`*]*[^\s`*_])_?[`*]*(?:\s+[`*_]*([0-9a-f]{8})\b)?", re.I)
TILE_NAME = re.compile(r"^(?:block-\S+|[A-Z]+\d+\w*)$")


def _clean(v: str) -> str:
    return v.strip().strip(_EM).strip()


def parse_report(text: str) -> dict[str, dict]:
    """A drafter's report: tile -> {hash, beautiful, move, defect, outside,
    also}. A tile line, then key lines in any order. `wrong first:` is the
    drafter's line, a description the builder turns into a
    verb; its closing answer comes as `wrong first: nothing: WHY`, `wrong
    first: nothing`, or a bare `nothing: WHY` line, and all three file as
    the closed move. `move first:` is read too, for answers written before."""
    got: dict[str, dict] = {}
    cur = None
    for raw in (text or "").splitlines():
        line = plain(raw)
        m = REPORT_TILE_ANY.match(line)
        if m and (m.group(2) or TILE_NAME.match(m.group(1).rstrip(":"))):
            cur = got.setdefault(m.group(1).rstrip(":"), {"hash": m.group(2), "beautiful": "", "move": "", "defect": [],
                                                          "outside": [], "also": [], "ruled": []})
            continue
        if cur is None:
            continue
        k = REPORT_KEY.match(line)
        if not k:
            continue
        key, val = k.group(1).lower().replace("-", " "), _clean(k.group(2))
        if key == "beautiful":
            cur["beautiful"] = val
        elif key in ("wrong first", "move first"):
            cur["move"] = val
        elif key == "nothing":
            if not cur["move"]:
                cur["move"] = f"nothing: {val}" if val else "nothing"
        elif val:
            cur[key].append(val)
    return got


# The drafter's no, held to the house rules once before it is filed:
# A reviewer that finds something ugly is asked whether the rules already
# cover it; the rules stay out of its context until it has looked.
# The first look has no rules; a no gets one more call with its own answer
# and pin-blocks.md's Every block section, read fresh. Without it a correct
# ground bus gets called a fault.
RULED_Q = ("Is what you named already how we draw, by these rules? Answer the tile line again: for each thing you "
           "named, `ruled: <it>` if the rules cover it, else keep it; then your beautiful line and wrong first line "
           "as they stand after that. You are not shown the picture again: rule or keep only what your first answer "
           "named, and name nothing new.")


# One look, the rules in hand (17 December). The second call ran on 193 of 289 looks on the 4x4
# audio interface's blocks and turned 46 noes to yes; the packet carries the same rules text now,
# under the pictures, and the drafter strikes what they settle itself, in the same `ruled:` lines,
# filed by the same apply_ruled. The drawing has passed the rules program before anyone looks
# (state: `rules`), which the packet says: the rules are there to strike with, not to check by.
RULES_HEAD = ("How we draw. A program has held this drawing to every rule below and it passes: they are not a list "
              "to check it by. They are here so that a thing you would name that is already how we draw is not "
              "named as a fault.")
ONE_LOOK_Q = ("Look at the pictures first: beautiful or no, and what you would name. Then, for each thing you would "
              "name, read the rules above: if they cover it, write `ruled: <it>` and it is not a fault. For each tile, "
              "answer: the tile line copied; `beautiful: yes|no: why, naming a part`, as it stands with the ruled things "
              "left out; `wrong first: <the part and how it should look instead>`, or `wrong first: nothing: <a part that "
              "stands and why>`; `ruled:` one line each, only for what you would otherwise have named; `also:` other things wrong, one line each, optional.")


def as_report(entries: dict[str, dict]) -> str:
    """Parsed entries written back in the drafter's form."""
    out = []
    for tile, e in entries.items():
        out.append(f"tile {tile} {e.get('hash') or ''}".rstrip())
        out.append(f"  beautiful: {e['beautiful']}")
        out.append(f"  wrong first: {e['move']}")
        out += [f"  also: {a}" for a in e.get("also", []) + e.get("outside", [])]
        out += [f"  ruled: {r}" for r in e.get("ruled", [])]
    return "\n".join(out) + "\n"


def nos(entries: dict[str, dict]) -> dict[str, dict]:
    """The entries that hold their tile open: each gets the ruled check. A
    `beautiful: no`, and a yes that still names something wrong first: that
    files as open too, and went unchecked (the integrator's downward
    VREF was faulted under a yes while the summer's, under a no, was ruled)."""
    return {t: e for t, e in entries.items()
            if e["beautiful"] and (not YES.match(e["beautiful"]) or (e["move"] and not CLOSED.match(e["move"])))}


def ruled_packet(first: dict[str, dict], rules: list[str], templates: list[str] = ()) -> str:
    """The second call for a no: its own answer, the rules, the Templates
    paragraphs its parts are drawn to, one question."""
    tmpl = ("\nThe templates this tile's parts are drawn to (sch/docs/pin-blocks.md, Templates):\n\n"
            + "\n\n".join(templates) + "\n") if templates else ""
    return ("Your first answer:\n\n" + as_report(first) + "\nHow we draw (sch/docs/pin-blocks.md, Every block):\n\n"
            + "\n".join(rules) + "\n" + tmpl + "\n" + RULED_Q + "\n")


def apply_ruled(first: dict[str, dict], second: dict[str, dict]) -> dict[str, dict]:
    """What is filed for each no after the ruled check: a no whose every
    finding the rules cover files as yes, the note naming what was ruled;
    a no with a finding left stands, as the second answer has it. A tile
    the second answer does not readably cover keeps its first answer."""
    out = dict(first)
    for tile, e in first.items():
        s = second.get(tile)
        if not s or not (s["beautiful"] or s["ruled"]):
            continue
        left = ([s["move"]] if s["move"] and not CLOSED.match(s["move"]) else []) + s["also"] + s["outside"]
        if s["ruled"] and not left and (not s["beautiful"] or YES.match(s["beautiful"]) or not s["move"] or CLOSED.match(s["move"])):
            said = s["beautiful"] if YES.match(s["beautiful"] or "") else "yes: what was named is how we draw"
            out[tile] = {**e, "beautiful": said, "move": "nothing: ruled by pin-blocks.md: " + "; ".join(s["ruled"]),
                         "also": [], "outside": [], "ruled": s["ruled"]}
        elif s["beautiful"] and s["move"]:
            out[tile] = {**s, "hash": e["hash"] or s["hash"]}
        else:
            out[tile] = {**e, "ruled": s["ruled"]}
    return out


FORM = ("tile NAME HASH (copied) / `beautiful: yes|no: why, naming a part` / "
        "`wrong first: <the part and how it should look instead>`, or `wrong first: nothing: <a part that stands and why>` / "
        "`also:` other things wrong, optional")


def unread(packet: str, report: str) -> list[str]:
    """The packet's tiles the report gives no readable answer for: no
    entry, or a beautiful or wrong-first line missing. The one case the
    drafter is asked again."""
    got = parse_report(report)
    tiles = re.findall(r"^tile (\S+) [0-9a-f]{8}\s*$", packet, re.M)
    return [t for t in tiles if t not in got or not got[t]["beautiful"] or not got[t]["move"]]


def reform(tiles: list[str]) -> str:
    """The second ask for an answer the filing could not read."""
    return (f"Your answer could not be read for {', '.join(tiles)}. Answer again for these tiles only, in this form: {FORM}.")


def questions(text: str) -> dict[str, dict]:
    """The report's entries whose `move first` is a question."""
    return {t: e for t, e in parse_report(text).items() if asks(e["move"])}


def reask(asked: dict[str, dict]) -> str:
    """What the drafter is told, once, when its move was a question."""
    lines = ["Your answer put a question where the move goes:"]
    for t, e in asked.items():
        lines += [f"tile {t} {e['hash'] or ''}".rstrip(), f"  move first: {e['move']}"]
    lines += ["", f"The rule: {RULE}. Answer again for these tiles only, in the same format "
              "(the `tile NAME HASH` line, beautiful, move first)."]
    return "\n".join(lines)


def file_answers(pj, text: str, by_drafter: bool = False, again: str | None = None) -> tuple[list[str], list[str], list[str]]:
    """A drafter's report filed into review.txt: each `tile NAME HASH`
    entry's two answers written against the tile, looked by the drafter
    agent at the tile's next round. Refused, not filed: a tile that is
    not here; an entry with no hash, since the packet prints it and
    without it a rebuild between the look and the filing goes unseen
    (twice); a hash that is not the tile's now: this tile
    changed, look again. `defect:` lines are handed back, not filed:
    review.txt has no place for them and the builder traces them.
    Returns (filed, refused, defects), rather than having answers
    retyped by hand. A closing answer (`move first: nothing`) is
    the look's to give, and `by_drafter` says the report is a look's.

    A question is not a move: without by_drafter it is refused; with it
    the tile is filed open with the STALL note and no move.
    `again` is the answer after the question was re-asked once; its
    entries replace the first report's, and the note keeps the first
    answer's question."""
    entries = parse(pj.review) if pj.review.exists() else {}
    rn = rounds(pj)
    got = parse_report(text)
    first = {t: e["move"] for t, e in got.items() if asks(e["move"])}
    if again is not None:
        loose = {t for t, e in got.items() if not e["beautiful"] or not e["move"]}
        got.update({t: e for t, e in parse_report(again).items() if t in first or t in loose or t not in got})
    filed, refused, defects = [], [], []
    for tile, e in got.items():
        svg = pj.tiles / f"{tile}.svg"
        if not svg.exists():
            refused.append(f"{tile}: no such tile"); continue
        h = tile_hash(svg)
        if not e["hash"]:
            refused.append(f"{tile}: no hash in the report; the packet prints `tile {tile} {h}`, copy that line"); continue
        if not _is_for(e["hash"], svg, h):
            refused.append(f"{tile}: this tile changed, look again (the report is for {e['hash']}, the tile is {h})"); continue
        if not e["beautiful"] or not e["move"]:
            refused.append(f"{tile}: both answers are wanted; got beautiful={e['beautiful']!r}, move first={e['move']!r}"); continue
        who = "the drafter's look" if by_drafter else "a report filed from the shell"
        looked = f"{who}, round {rn.get(tile, 0) + 1}"
        q1 = first.get(tile)
        if asks(e["move"]):
            if not by_drafter:
                refused.append(f"{tile}: a question is not a move ({e['move']!r}); {RULE}"); continue
            said = f"asked: {q1 or e['move']}" + (f"; asked again: {e['move']}" if again is not None and q1 else "")
            entries[tile] = {"hash": h, "beautiful": e["beautiful"], "move": "", "looked": looked,
                             "note": f"{STALL} ({said})", "stale": None}
            filed.append(tile)
            defects += [f"{tile}: {d}" for d in e["defect"]]
            continue
        if (CLOSED.match(e["move"]) or YES.match(e["beautiful"])) and not by_drafter:
            refused.append(f"{tile}: `beautiful: yes` signs the tile off, and only a look signs; "
                           f"apply the move, then look again"); continue
        note = f"re-asked once; the first answer asked: {q1}" if q1 else ""
        also = e["also"] + e["outside"]
        beautiful = e["beautiful"]
        if also:
            note = "also: " + "; ".join(also) + (f"; {note}" if note else "")
        if e.get("ruled"):
            note = "ruled: " + "; ".join(e["ruled"]) + (f"; {note}" if note else "")
        entries[tile] = {"hash": h, "beautiful": beautiful, "move": e["move"], "looked": looked,
                         "note": note, "stale": None}
        filed.append(tile)
        defects += [f"{tile}: {d}" for d in e["defect"]]
    if filed:
        _write(pj, entries)
        _remember(pj, filed)
        _count_rounds(pj, {t: entries[t] for t in filed})
    return filed, refused, defects


def _write(pj, old: dict[str, dict]) -> Path:
    """review.txt from the tiles as they are and the answers given:
    an answer for another hash is kept and marked stale."""
    tiles = sorted(pj.tiles.glob("*.svg"))
    path = pj.review
    sealed = {k: v["sealed"] for k, v in seals(pj).items() if "sealed" in v}
    lines = [HEAD]
    for t in tiles:
        h = tile_hash(t)
        prev = old.get(t.stem) or {"hash": h, "beautiful": "", "move": "", "looked": "", "stale": None}
        # an answer from before this line existed says so rather than going
        # blank: the record is explicit about what it does not know
        if (prev["beautiful"] or prev["move"]) and not prev.get("looked"):
            prev["looked"] = UNRECORDED
        # answers written for this hash are current; for another, they are
        # kept and marked with the hash they were for (the oldest, if already stale).
        # A tile back at that hash is the picture they were written for: the
        # test board's frame shrank back a grid and 18 tiles returned to their
        # answered pictures, still marked stale
        was_for = prev["stale"] or prev["hash"]
        stale = None if _is_for(was_for, t, h) else was_for
        lines.append(f"tile {t.stem} {h}")
        if t.stem in sealed:
            lines.append(f"  sealed: {sealed[t.stem]}; the drafter does not look")
        lines.append(_line("beautiful", prev["beautiful"], stale))
        lines.append(_line("move first", prev["move"], stale))
        lines.append(_line("looked by", prev.get("looked", ""), None))
        if prev.get("note"):
            lines.append(_line("note", prev["note"], stale))
    path.write_text("\n".join(lines) + "\n")
    return path


def seen_path(pj) -> Path:
    return pj.work / "review-seen.json"


def _pose(pj, tile: str) -> dict:
    """What a tile draws, as the filing remembers it: each part's place,
    turn and mirror, and each wire on a net that reaches one of its parts."""
    try:
        lay = json.loads(pj.layout.read_text())
    except (OSError, ValueError):
        return {}
    refs = set(tile_refs(pj, tile))
    pl = lay.get("placements") or {}
    parts = {r: [round(p.get("x", 0.0), 2), round(p.get("y", 0.0), 2), round(p.get("angle", 0.0), 3), bool(p.get("hflip"))]
             for r, p in pl.items() if r in refs}
    wires: dict = {}
    for w in lay.get("wires") or []:
        ends = [e[1] for e in (w.get("end1"), w.get("end2")) if isinstance(e, list) and len(e) > 1]
        if refs & set(ends):
            wires.setdefault(w.get("net", "?"), []).append([[round(x, 2), round(y, 2)] for x, y in w.get("points") or []])
    return {"parts": parts, "wires": {n: sorted(v) for n, v in wires.items()}}


def _remember(pj, tiles: list[str]) -> None:
    """The drawing each filed answer was for, so the next packet can say what changed."""
    p = seen_path(pj)
    try:
        seen = json.loads(p.read_text())
    except (OSError, ValueError):
        seen = {}
    own = _owns(pj)
    for t in tiles:
        seen[t] = {"hash": tile_hash(pj.tiles / f"{t}.svg"), **_pose(pj, t), **({"own": own[t]} if t in own else {})}
    p.write_text(json.dumps(seen, indent=1) + "\n")


def since(pj, tile: str) -> list[str]:
    """The packet's lines under a tile: the drafter's last answer on it and
    what changed in the drawing since. Each look starts with no memory, and
    on the svf the same drawing drew a yes on one round and four
    different moves on four looks after it."""
    e = (parse(pj.review) if pj.review.exists() else {}).get(tile)
    if not e or not (e["beautiful"] or e["move"] or e["note"]):
        return []
    m = re.search(r"round (\d+)", e.get("looked") or "")
    svg = pj.tiles / f"{tile}.svg"
    now = tile_hash(svg) if svg.exists() else ""
    was = e["stale"] or e["hash"]
    out = [f"    your last answer{f', round {m.group(1)}' if m else ''}, for {was}"
           + (" (this drawing):" if was == now else ":"),
           f"      beautiful: {e['beautiful']}",
           f"      move first: {e['move'] or e['note']}"]
    try:
        old = json.loads(seen_path(pj).read_text()).get(tile)
    except (OSError, ValueError):
        old = None
    if was == now:
        out.append("      since then: nothing; the tile is the drawing you answered")
    elif old and old.get("hash") == was:
        cur = _pose(pj, tile)
        moved = sorted(r for r in set(old.get("parts", {})) | set(cur.get("parts", {}))
                       if old.get("parts", {}).get(r) != cur.get("parts", {}).get(r))
        wired = sorted(n for n in set(old.get("wires", {})) | set(cur.get("wires", {}))
                       if old.get("wires", {}).get(n) != cur.get("wires", {}).get(n))
        said = ([f"moved {', '.join(moved)}"] if moved else []) + ([f"wires redrawn on {', '.join(wired)}"] if wired else [])
        out.append("      since then: " + ("; ".join(said) if said else "no part moved and no wire was redrawn (labels or symbols only)"))
    else:
        out.append("      since then: changed; what moved was not recorded")
    return out


def tile_refs(pj, tile: str) -> list[str]:
    """The parts a tile shows: a block's members, or the one part an IC
    tile is named for."""
    if tile.startswith("block-"):
        try:
            blocks = json.loads(pj.layout.read_text()).get("blocks") or {}
        except (OSError, ValueError):
            blocks = {}
        return list(blocks.get(tile[len("block-"):], []))
    return [tile]


def seals(pj) -> dict[str, dict]:
    """tile -> {"sealed": detail} or {"changed": [refs new or moved]} for
    each tile that is a block pasted from the library. Sealed blocks are
    not re-judged.
    A tile is sealed when the
    library block is signed in its own folder and the tile is still its
    drawing: every one of the block's parts at one common offset from
    the library's layout, its turn and mirror unchanged, every
    pin-to-pin wire of the library's drawing still there at that offset
    (a tee counts: a pin's wire into another wire joins two pins), and
    no part in the tile the library does not have. Ports and the
    wires to other blocks may differ. Otherwise the tile is open and
    "changed" names the parts the drafter has not seen in the library."""
    import math
    from . import paste
    from .pull_report import _runs
    try:
        copies = paste.pasted(pj.circuit)
        lay = json.loads(pj.layout.read_text())
    except (OSError, ValueError, SystemExit, AttributeError):
        return {}
    out = {}
    for c in copies:
        tile = f"block-{c['name']}"
        if not (pj.tiles / f"{tile}.svg").exists():
            continue
        try:
            lib = json.loads((c["folder"] / "build" / "sch" / "layout.json").read_text())
            from .project import project as _project
            lpj = _project(c["folder"])
            # signed on the shelf: its tiles pass its own gate, or it is a block
            # drawn by hand and signed on the shelf page (usb-c-esd-5v)
            signed_there = not gate(lpj) or any(l.startswith("# Signed:") for l in
                                                (lpj.review.read_text().splitlines() if lpj.review.exists() else []))
        except (OSError, ValueError, SystemExit):
            continue
        lp, dp = lib.get("placements") or {}, lay.get("placements") or {}
        refs = c["refs"]
        offs, moved = {}, []
        for br, dr in refs.items():
            a, b = lp.get(br), dp.get(dr)
            if a is None or b is None:
                moved.append(dr); continue
            da = (float(a.get("angle", 0)) - float(b.get("angle", 0))) % (2 * math.pi)
            if min(da, 2 * math.pi - da) > 1e-3 or bool(a.get("hflip")) != bool(b.get("hflip")):
                moved.append(dr); continue
            offs[dr] = (round(b["x"] - a["x"], 2), round(b["y"] - a["y"], 2))
        if offs:
            common = max(set(offs.values()), key=list(offs.values()).count)
            moved += [r for r, o in offs.items() if o != common]
        else:
            common = (0.0, 0.0)
        new = sorted(set(tile_refs(pj, tile)) - set(refs.values()))
        lib_runs = _runs([[(x + common[0], y + common[1]) for x, y in w.get("points") or []]
                          for w in lib.get("wires") or []
                          if all(isinstance(e, list) and e and e[0] in ("pin", "wire") for e in (w.get("end1"), w.get("end2")))])
        have = _runs([[tuple(q) for q in w.get("points") or []] for w in lay.get("wires") or []])
        lost = [r for r in lib_runs if not any(h[0] == r[0] and abs(h[1] - r[1]) < 0.01 and h[2] <= r[2] + 0.01 and h[3] >= r[3] - 0.01
                                               for h in have if h[0] in ("v", "h"))] if lib_runs else []
        if signed_there and not moved and not new and not lost:
            out[tile] = {"sealed": f"sealed by the library block {c['block']}: its own drawing, signed in the library"}
        else:
            out[tile] = {"changed": sorted(set(moved)) + new, "rewired": bool(lost), "signed_there": signed_there}
    return out


# ---- the rules are part of the gate ----
#
# the author, 9 December 2026, on the dock: "we have pin blocks and drafter rules
# to address this kind of stuff, that part of the process can't be skipped!"
# The sheet had been promoted with nine rule failures on it: `sch rules`
# was a report beside the gate, and a sealed tile skipped the drafter too
# (the load switch's 5V symbol on its row's end, the LDO's input cap off its
# pin). A tile that fails a rule now reads `rules`: no seal covers it, no
# drafter's yes signs it, and the drafter is not asked to look at it until
# `sch rules` passes. His own acceptance of one picture (`sch accept`)
# still stands over it: those are his words on that drawing.

_RULE_FAILS: dict = {}


def rule_fails(pj) -> dict[str, list[str]]:
    """tile -> the pin-blocks rules its built drawing fails (pinrules), read
    once per layout.json as written. Empty when the rules cannot read the
    drawing at all (no layout, a circuit file `sch rules` refuses): that
    is `sch rules`' own error to say, not a tile's."""
    import os
    try:
        key = (str(pj.layout), pj.layout.stat().st_mtime_ns, pj.circuit.stat().st_mtime_ns,
               os.environ.get("SCH_SYMBOL_LEAD_ALONG", ""))
    except (OSError, AttributeError):
        return {}
    if key not in _RULE_FAILS:
        import contextlib
        import io
        from . import pinrules
        out: dict[str, list[str]] = {}
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rep = pinrules.check_design(pj.root)
            for f in rep.findings:
                if not f.ok and f.rule not in out.setdefault(f.tile, []):
                    out[f.tile].append(f.rule)
        except (Exception, SystemExit):
            out = {}
        # one reading kept for each design: `seals` asks the gate of every pasted block's
        # library folder between two asks about the design itself, and one slot for all of
        # them had the design's rules run again on every ask (the last minutes of a `sch pack`
        # on a sheet of 13 pasted blocks). A design's older reading goes when its files change
        for old in [k for k in _RULE_FAILS if k[0] == key[0]]:
            del _RULE_FAILS[old]
        _RULE_FAILS[key] = out
    return _RULE_FAILS[key]


def state(pj) -> list[tuple[str, str, str]]:
    """(tile, state, detail) per tile: fresh | stale | empty | open |
    thin | rules. `fresh` is the only state the gate lets through; `answer`
    says what an answer at the current hash comes to. `rules` is a drawing
    that fails a pin-blocks rule: fixed before anyone looks, sealed or not."""
    got = parse(pj.review) if pj.review.exists() else {}
    pasted = seals(pj)
    sealed = {k: v["sealed"] for k, v in pasted.items() if "sealed" in v}
    broken = rule_fails(pj)
    rn = rounds(pj)
    out = []
    for t in sorted(pj.tiles.glob("*.svg")):
        e = got.get(t.stem)
        h = tile_hash(t)
        if t.stem in broken and not (e and _ACCEPTED.match(e.get("looked") or "") and _is_for(e["hash"], t, h)
                                     and not (e["stale"] and not _is_for(e["stale"], t, h))):
            rs = broken[t.stem]
            out.append((t.stem, "rules", f"fails {len(rs)} pin-blocks rule{'s' if len(rs) != 1 else ''} ({', '.join(rs)}): "
                        f"`sch rules {pj.root} --tile {t.stem}` names each; the drawing is fixed before anyone looks"
                        + ("; a block pasted from the library: its drawing is fixed in the library, or this copy is drawn here "
                           "by the placer" if t.stem in pasted else ""))); continue
        if t.stem in sealed:
            out.append((t.stem, "fresh", sealed[t.stem])); continue
        if e is None:
            out.append((t.stem, "empty", "not in the review")); continue
        if not _is_for(e["hash"], t, h):
            out.append((t.stem, "stale", "tile changed since the review was written")); continue
        if not e["beautiful"] or not (e["move"] or e.get("note", "").startswith("stall:")):
            out.append((t.stem, "empty", "unanswered")); continue
        if not e.get("looked"):
            out.append((t.stem, "empty", "answered, but the record does not say who looked")); continue
        if e["stale"] and not _is_for(e["stale"], t, h):
            out.append((t.stem, "stale", f"answers were for {e['stale']}: " + e["move"])); continue
        if _PERSON.match(e.get("looked") or ""):
            out.append((t.stem, "open", "filed as the person's look by a pull; no person signs a tile, the drafter has not looked")); continue
        if _ACCEPTED.match(e.get("looked") or ""):
            out.append((t.stem, "fresh", f"{e['looked']}; the drafter's answer stands above it: {e['move']}")); continue
        st, d = answer(e, tile_refs(pj, t.stem))
        if st == "open" and rn.get(t.stem, 0) >= STOP_AT and (e.get("looked") or "").startswith(("drafter", "the drafter's look")):
            d = f"{STOPPED} {rn[t.stem]}, left open on the drafter's words: {d}"
        out.append((t.stem, st, d))
    return out


# The stop. From round 3 the look printed a line (apply the no, or leave the tile open) and
# looked again whenever it was called: on the 4x4 audio interface's ten blocks 110 of 289 looks
# were round 4 or later, 35 at a picture identical to the one before, and 11 of those changed the
# answer on an unchanged drawing. A tile the drafter has answered STOP_AT times and still says no
# to is left open on its words, and that drawing is not shown to it again: the look comes back
# when the tile's own drawing changes. `sch accept` is the author's, as before.
STOP_AT = 3
STOPPED = "stopped at round"


def stopped(pj) -> dict[str, str]:
    """tile -> its state line, for each tile the stop holds (state)."""
    return {t: d for t, st, d in state(pj) if st == "open" and d.startswith(STOPPED)}


def ruled_call() -> bool:
    """SCH_RULED_CALL=1: the rules reach the drafter in a second call on a no, as they did, and
    the look's own packet carries none."""
    import os
    return os.environ.get("SCH_RULED_CALL", "") == "1"


# the stamp sign_as_person wrote after a pull: a review.txt
# that still carries one reads open
_PERSON = re.compile(r"^the person, in KiCad, pulled (\S+)")


# the author's own word on one drawing (11/24): expo-ss-3v3 stood open at round 13 on a
# pair the drafter wanted side by side and the author wanted as drawn ("I like it drawn
# that way. It helps me understand the circuit better"). The drafter's answer is
# kept; the look line says who accepted it, when, and in what words, for this hash
# only: a changed tile is stale like any other and goes back to the drafter.
_ACCEPTED = re.compile(r"^accepted by the author, (\d{4}-\d{2}-\d{2}), over ")


def accept(pj, tile: str, words: str, date: str) -> str:
    """the author accepts one tile as drawn, over the drafter's open answer:
    `sch accept DESIGN TILE --words "..."`. Refused unless the drafter has
    looked at this very picture and left it open (a signed tile needs no
    acceptance, an unlooked one has nothing to accept over), and unless his
    words are given: they are the record. Returns the look line written."""
    words = " ".join((words or "").split())
    if len(words) < 8:
        raise ValueError("--words is what the author said about this drawing, quoted; it is the record of the acceptance")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or ""):
        raise ValueError(f"--date is YYYY-MM-DD, the day he said it; got {date!r}")
    got = dict((t, (st, d)) for t, st, d in state(pj))
    if tile not in got:
        raise ValueError(f"{tile}: no such tile; the tiles are {', '.join(sorted(got)) or 'none'}")
    st, d = got[tile]
    entries = parse(pj.review)
    e = entries.get(tile) or {}
    if st == "fresh":
        raise ValueError(f"{tile} is signed already ({d}); nothing to accept")
    if st != "open" or not (e.get("looked") or "").startswith(("drafter", "the drafter's look")):
        raise ValueError(f"{tile} is {st} ({d}): the drafter looks first (sch review, then --from FILE); the author accepts over its answer, "
                         "not in place of a look")
    e["looked"] = f'accepted by the author, {date}, over {e["looked"] if e["looked"].startswith("the ") else "the " + e["looked"]}: "{words}"'
    _write(pj, entries)
    return e["looked"]


def signed(pj, tile: str) -> bool:
    """The tile's answer at its current hash signs it (`answer` says fresh)."""
    return any(t == tile and st == "fresh" for t, st, _d in state(pj))


def drawn_by_sch(pj) -> bool:
    """sch drew tiles for this sheet, and they are what the look is of. A
    sheet drawn by hand and read back by `sch pull` has a layout and no
    tiles -- nothing here to gate (the legacy sheet). A pulled sheet that a
    replay drew is gated like any other, by the drafter
    (after_pull says what a pull leaves signed)."""
    return pj.tiles.is_dir() and any(pj.tiles.glob("*.svg"))


def fresh(pj) -> set[str]:
    """The tiles signed now."""
    return {t for t, st, _d in state(pj) if st == "fresh"}


def after_pull(pj, was_fresh: set[str], pulled: dict) -> tuple[list[str], dict[str, list[str]]]:
    """The replay right after a pull, with `was_fresh` the tiles signed
    before it redrew them: (carried, reopened). A tile the pull moved
    nothing in keeps the drafter's answer, moved onto the hash it draws
    now; a tile where it moved a part, a flag or a wire stays open, with
    what moved. No person signs a tile: until then this
    stamped every unsigned tile "looked by: the person, in KiCad", and a
    kicad-cli resave that moved nothing did that to thermo's signed TC
    tile, whose hash had changed with a wire split at a junction."""
    moved = pulled.get("moved")
    if moved is None:
        return [], {}
    parts = set(moved.get("parts") or ()) | set(moved.get("wired") or ())
    nets = set(moved.get("nets") or ())
    entries = parse(pj.review) if pj.review.exists() else {}
    try:
        lay = json.loads(pj.layout.read_text())
    except (OSError, ValueError):
        lay = {}
    carried, reopened = [], {}
    for tile in sorted(was_fresh):
        e, svg = entries.get(tile), pj.tiles / f"{tile}.svg"
        if e is None or not svg.exists():
            continue
        h = tile_hash(svg)
        if _is_for(e["hash"], svg, h) and not e["stale"]:
            continue
        refs = set(tile_refs(pj, tile))
        here = sorted(refs & parts) + sorted(
            n for n in nets & {w.get("net") for w in lay.get("wires") or []
                               if refs & {x[1] for x in (w.get("end1"), w.get("end2")) if isinstance(x, list) and len(x) > 1 and x[0] in ("pin", "port")}})
        if here:
            reopened[tile] = here
            e["note"] = f"the pull of {str(pulled.get('when', ''))[:16]} moved {', '.join(here)}"
            continue
        was = e["stale"] or e["hash"]
        e["hash"], e["stale"] = h, None
        e["note"] = e.get("note") or f"carried from {was} across the pull of {str(pulled.get('when', ''))[:16]}: nothing in the tile moved"
        carried.append(tile)
    if carried or reopened:
        _write(pj, entries)
    if carried:
        _remember(pj, carried)
    return carried, reopened


def pages_edited(pj) -> list[Path]:
    """A pulled design's pages an agent drew on after the pull: each sch
    verb keeps build/sch/PAGE.before-VERB.kicad_sch, so a before-copy
    newer than the pull is the trail. The person's own saves leave none
    and ask for nothing. a client board's pages were edited for three days
    under `review: done ... the look is the person's`."""
    try:
        pulled = json.loads(pj.layout.read_text()).get("pulled") if pj.layout.exists() else None
    except (OSError, ValueError):
        pulled = None
    if not pulled or not pulled.get("when"):
        return []
    from datetime import datetime
    try:
        t0 = datetime.fromisoformat(pulled["when"]).timestamp()
    except ValueError:
        return []
    pages = sorted(pj.target_dir("kicad").glob("*.kicad_sch")) if pj.target_dir("kicad").is_dir() else []
    return [p for p in pages if any(b.stat().st_mtime > t0 + 60 for b in pj.work.glob(f"{p.stem}.before-*.kicad_sch"))]


def window_gate(pj, pages: list[Path]) -> list[str]:
    """Each edited page needs a whole-page window (`sch review PAGE
    NAME=sheet`) answered by the drafter at the hash the page draws now.
    An imported drawing is the person's: the gate asks that an agent's
    marks on it were looked at, never that the page be redrawn until the
    drafter has nothing to move. Open moves are notes for
    the person (window_notes). A page written after its window was taken
    is stale: the hash on file is of an older drawing."""
    rounds_f = pj.work / "windows.json"
    rounds = json.loads(rounds_f.read_text()) if rounds_f.exists() else {}
    got = parse(pj.review) if pj.review.exists() else {}
    out = []
    for p in pages:
        wins = [(n, r) for n, r in rounds.items() if r.get("sheet") == p.name and r.get("what") == "sheet"]
        if not wins:
            out.append(f"{p.name}: edited after the pull; no drafter has looked: {call(p, f'tl-{p.stem}=sheet')}")
            continue
        name, r = wins[-1]
        if p.stat().st_mtime > r.get("at", 0) + 1:
            out.append(f"{p.name}: drawn on since window {name} was taken: {call(p, f'{name}=sheet')}")
            continue
        e = got.get(name)
        if e is None or e["hash"] != r.get("hash"):
            out.append(f"{name}: not answered at {r.get('hash')}")
        elif not e.get("looked"):
            out.append(f"{name}: answered, but not by the drafter (`sch review --from FILE` files the look's answer)")
    return out


def window_notes(pj, pages: list[Path]) -> list[str]:
    """The drafter's open moves on looked-at windows: the person's to take or leave."""
    rounds_f = pj.work / "windows.json"
    rounds = json.loads(rounds_f.read_text()) if rounds_f.exists() else {}
    got = parse(pj.review) if pj.review.exists() else {}
    names = {n for n, r in rounds.items() if r.get("sheet") in {p.name for p in pages}}
    return [f"{n}: {got[n]['move']}" for n in sorted(names)
            if n in got and got[n]["hash"] == rounds[n].get("hash") and got[n]["move"] and not CLOSED.match(got[n]["move"])]


def gate(pj) -> list[str]:
    """What stands between this drawing and a deliverable. Empty means go.
    One list, one wording, for build, edit, add, export and pcb seed."""
    if not pj.review.exists():
        return [f"no {pj.review.name}: run sch build (it writes the template), then look and answer"]
    return [f"{t}: {st} — {d}" for t, st, d in state(pj) if st != "fresh"]


check = gate        # pcb's name for it, kept


# ---- the board's gate: the change, not the whole sheet ----
#
# A sheet change reaches the board once every tile the change touched is
# signed; open tiles it never touched stay open, listed loudly, and do not
# block. On the faders a pin change waited on twenty tiles it never
# touched, and the builder pointed `pcb update` at build/sch by hand. The
# baseline is the sheet sch last promoted into the target's folder: its
# sha and who promoted it are kept in build/sch/promoted.json, so a sheet
# copied or saved there by hand is not taken for a signed one.

PROMOTED = "promoted.json"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _key(sheet: Path) -> str:
    return f"{sheet.parent.name}/{sheet.name}"


def promotions(pj) -> dict:
    try:
        return json.loads((pj.work / PROMOTED).read_text())
    except (OSError, ValueError):
        return {}


def record_promotion(pj, sheet: Path, by: str, still_open: list[str] = ()) -> None:
    """Who put `sheet` (the promoted copy) in its folder, and its sha:
    "gate" (every tile signed), "tidy" (handed over unsigned), or "pcb
    update" (every tile its change touched signed, `still_open` not)."""
    import datetime
    d = promotions(pj)
    d[_key(sheet)] = {"sha": _sha(sheet), "by": by, "when": datetime.datetime.now().isoformat(timespec="seconds"),
                      "open": list(still_open),
                      "tiles": {t.stem: tile_hash(t) for t in sorted(pj.tiles.glob("*.svg"))} if pj.tiles.is_dir() else {}}
    pj.work.mkdir(parents=True, exist_ok=True)
    (pj.work / PROMOTED).write_text(json.dumps(d, indent=1) + "\n")


def baseline(pj, sheet: Path) -> tuple[bool, str]:
    """(signed, why): is the promoted `sheet` the one sch promoted on a
    signature (the gate's, or pcb update's on the change's tiles)? A sheet
    promoted before the record was kept is taken as the gate's
    unless sch tidy handed it over."""
    rec = promotions(pj).get(_key(sheet))
    if rec is None:
        from .tidy import MARK
        if (pj.work / MARK).exists():
            return False, (pj.work / MARK).read_text(errors="replace").splitlines()[0]
        return True, "promoted before sch kept a record of who promoted it"
    if rec.get("sha") != _sha(sheet):
        return False, (f"{_key(sheet)} is not the sheet sch promoted ({rec.get('by')}, {rec.get('when')}): it was saved or "
                       f"copied there since; sch pull {_key(sheet)} brings a KiCad save back, then sch build")
    if rec.get("by") == "tidy":
        return False, f"{_key(sheet)} was handed over by sch tidy on {str(rec.get('when'))[:10]} before it passed the gate"
    return True, f"promoted by {rec.get('by')} on {str(rec.get('when'))[:16]}"


def _cover(wires) -> set:
    """The points the polylines cover, on the half grid (compare_sheets' cover)."""
    from .model import GRID
    pts = set()
    for w in wires:
        for (x1, y1), (x2, y2) in zip(w, w[1:]):
            n = max(1, int(round((abs(x2 - x1) + abs(y2 - y1)) / (GRID / 2))))
            pts.update((round(x1 + (x2 - x1) * i / n, 2), round(y1 + (y2 - y1) * i / n, 2)) for i in range(n + 1))
    return pts


def _islands(wires) -> list[set]:
    """Wires that touch, joined: the points of each connected run."""
    covers = [_cover([w]) for w in wires]
    parent = list(range(len(covers)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    at: dict = {}
    for i, c in enumerate(covers):
        for p in c:
            j = at.setdefault(p, i)
            if j != i:
                parent[find(i)] = find(j)
    out: dict = {}
    for i, c in enumerate(covers):
        out.setdefault(find(i), set()).update(c)
    return list(out.values())


def changed_refs(A, B, drawing: bool = True) -> dict[str, list[str]]:
    """ref -> what changed about it from sheet view A to B (kicad_in.SheetView):
    the part (added, removed, MPN, value, LCSC, footprint), its nets (a pin
    on another net), and with `drawing` its drawing on the sheet (a pin
    moved, a wire or flag redrawn on a run that reaches one of its pins).
    The tiles' own hashes say the drawing better (`touched`): a tile grown
    on the sheet moves every tile after it here."""
    out: dict[str, list[str]] = {}

    def add(r, why):
        if not r.startswith("#") and why not in out.get(r, []):
            out.setdefault(r, []).append(why)
    pa, pb = A.parts(), B.parts()
    for r in set(pa) ^ set(pb):
        add(r, "added" if r in pb else "removed")
    for r in set(pa) & set(pb):
        x, y = pa[r], pb[r]
        if (x.mpn, x.value, x.lcsc, x.fields.get("Footprint")) != (y.mpn, y.value, y.lcsc, y.fields.get("Footprint")):
            add(r, "part changed")

    # each net of A matched to B's: by name, or (an N$ name is the reader's
    # own) to the net holding most of its pins when that net's pins came
    # mostly from it; a pin changed when it is not on its net's match. A cap
    # joined to GND touches the cap, not every GND pin
    na = {p: n for n, ps in A.c.nets.items() for p in ps}
    nb = {p: n for n, ps in B.c.nets.items() for p in ps}
    import collections

    def best(nets, other, same):
        out = {}
        for n, ps in nets.items():
            if not n.startswith("N$") and n in same:
                out[n] = n
            else:
                votes = collections.Counter(other[p] for p in ps if p in other)
                out[n] = votes.most_common(1)[0][0] if votes else None
        return out
    ab, ba = best(A.c.nets, nb, B.c.nets), best(B.c.nets, na, A.c.nets)
    match = {n: m for n, m in ab.items() if m is not None and ba.get(m) == n}
    for p in set(na) | set(nb):
        if p[0] in pa and p[0] in pb and (match.get(na.get(p)) if p in na else None) != nb.get(p):
            add(p[0], f"net on pin {p[1]}")
    if not drawing:
        return out
    rt = lambda t: (round(t[0], 2), round(t[1], 2)) if t else None
    ta, tb = A.c.pin_tips, B.c.pin_tips
    for k in set(ta) | set(tb):
        if rt(ta.get(k)) != rt(tb.get(k)) and k[0] in pa and k[0] in pb:
            add(k[0], "moved")
    ports = lambda V: {(p.net, p.kind, round(p.x, 2), round(p.y, 2)) for p in V.c.ports}
    qa, qb = ports(A), ports(B)
    delta = (_cover(A.c.wires) ^ _cover(B.c.wires)) | {(x, y) for _n, _k, x, y in qa ^ qb}
    if not delta:
        return out
    for V, q in ((A, qa), (B, qb)):
        tips: dict = {}
        for (r, _pin), t in V.c.pin_tips.items():
            tips.setdefault(rt(t), set()).add(r)
        for pt in delta & set(tips):                       # a flag set right on a pin
            for r in tips[pt]:
                add(r, "redrawn")
        for isl in _islands(V.c.wires):
            if not isl & delta:
                continue
            hit = {r for pt in isl & set(tips) for r in tips[pt]}
            if not hit:
                # a run that reaches no pin: every part on the nets its flags name
                for n in {n for n, _k, x, y in q if (x, y) in isl}:
                    hit |= {r for r, _p in V.c.nets.get(n, ())}
            for r in hit:
                add(r, "redrawn")
    return out


def touched(pj, base: Path, new: Path) -> tuple[dict[str, list[str]], list[str]]:
    """The tiles the change from sheet `base` to sheet `new` touched, each
    with what changed in it, and the changes no tile shows. The drawing is
    each tile's hash against the one recorded when `base` was promoted; a
    sheet promoted before that record is compared on the sheet."""
    from .kicad_in import SheetView
    was = (promotions(pj).get(_key(base)) or {}).get("tiles")
    refs = changed_refs(SheetView(base), SheetView(new), drawing=was is None)
    owner: dict[str, list[str]] = {}
    tiles: dict[str, list[str]] = {}
    for t in sorted(pj.tiles.glob("*.svg")):
        for r in tile_refs(pj, t.stem):
            owner.setdefault(r, []).append(t.stem)
        if was is not None and was.get(t.stem) != tile_hash(t):
            tiles[t.stem] = [f"drawn anew since {_key(base)} was promoted" if t.stem in was else "a new tile"]
    untiled = []
    for r in sorted(refs):
        line = f"{r} {', '.join(refs[r])}"
        for t in owner.get(r, []):
            tiles.setdefault(t, []).append(line)
        if r not in owner:
            untiled.append(line)
    return tiles, untiled


def change_gate(pj, base: Path, new: Path | None) -> dict:
    """The board's gate on the change from `base` (the promoted sheet) to
    `new` (the staged build; None, no change). `blocking`: the touched
    tiles not signed, in gate's words with what changed; `untouched`: the
    open tiles the change did not touch, which do not block; `touched`:
    tile -> what changed in it; `untiled`: changes no tile shows."""
    tiles, untiled = touched(pj, base, new) if new is not None else ({}, [])
    rows = state(pj)
    return {"blocking": [f"{t}: {st} — {d}   (the change: {'; '.join(tiles[t])})" for t, st, d in rows if st != "fresh" and t in tiles],
            "untouched": [f"{t}: {st} — {d}" for t, st, d in rows if st != "fresh" and t not in tiles],
            "touched": tiles, "untiled": untiled}

