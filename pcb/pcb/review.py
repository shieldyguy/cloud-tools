# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""The look, for a board, in two rounds. The placement is signed by the
layout drafter before any copper goes down, as a schematic tile is signed
by the drafter; the copper is signed after the route (docs/routing.md), by the same agent.

    pcb review BOARD                                   the placement packet: picture, outline, the near table, `board NAME HASH round N`
    pcb review BOARD --copper                          the copper packet: both layers, each alone, KiCad's render of the top,
                                                       then 60 px/mm crops per block (the plain picture, each layer with copper alone); `copper NAME HASH silk HASH round N`.
                                                       On a board of two or more blocks: the list of its looks, each with its state and hash
    pcb review BOARD --copper --look ID                one look's packet: `copper NAME HASH silk HASH look ID round N`
    pcb review BOARD [--copper] --from FILE            a report filed from the shell into build/pcb/review.txt; `-` reads stdin

The placement hash is every part's position, turn and side, and the
outline, to 0.01 mm; copper is not in it, so the route does not stale a
signed placement and a move does. The copper hash is the tracks, vias and
pours by net name, to 0.001 mm; parts are not in it. The copper of a board
of two or more blocks (its KiCad groups; with none, build/pcb/blocks.json)
is not one look but one per block and one between the blocks, each with
its own hash and entry (copper_looks, below, says what each is of), and
is signed when every look is; a look answered no is asked again when its
own copper changes. A board signed as one look before that stays signed
until its copper changes. The copper entry
also carries a silk hash, the front silk's texts (labels, the name):
string, position, turn, size, hidden, with the footprint's own position.
A label moved after the copper is signed does not stale the copper entry;
the silk hash is kept for the record. Silk gates the placement instead: a
placement round does not open while a shown reference label stands on a
pad, other silk, another label or the edge (placement_refused). review.txt holds one
entry of each kind (the copper's looks one each), and filing one keeps the others. A copper round on an
unsigned placement is refused: placement first. A board is signed only by
a yes (`tight: yes`, `good: yes`) with a closing answer (`move first:
nothing`, `worst: nothing`), filed with --from; the builder
applies moves and fixes. A question is not a move: it files the board open
as a stall. A no
names one to three moves, worst first, each the part and where it goes
(`move first:`, `move 2:`, `move 3:`; the copper's `worst:`, `worst 2:`,
`worst 3:`), the builder applies them all and asks again, and
a move asked in two rounds running is a stall on that move (a verb line is welcome, not required: the
builder turns it into verbs), and a builder's `ruling:` fact is answered
yes or no with the reason: an answer short of either is re-asked once, then
not filed. `pcb fab` refuses a board
whose placement or copper is not signed. Written after two agents
shipped boards with an empty half: every grade said done, and nobody had
been asked whether it was tight. The copper round the same day, for the
weaves and needless vias no grade counts; the render and the silk hash
the same evening, after labels on pads and a name under a label passed
both gates (`pcb look` draws no silk text). The sch gate's shape
(sch/review.py), one entry per round instead of one per tile.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

HEAD = ("# Two entries: the placement (board NAME HASH) and the copper (copper NAME HASH silk HASH). Look at\n"
        "# the picture, then answer both lines. A board hash is parts and outline; a copper hash is tracks,\n"
        "# vias and pours, its silk hash the front silk's texts. A closing answer says yes and `nothing` and\n"
        "# names a part or net; a question is not a move. Only the drafter files one. The copper of a board\n"
        "# of two or more blocks has an entry per look (`look ID`: a block, or between the blocks).\n")
CLOSED = re.compile(r"^(nothing|none|no)\b", re.I)
YES = re.compile(r"^yes\b", re.I)
# a move the builder cannot apply because it is a question: "ask the designer: ...", "can C3 go left?"
ASK = re.compile(r"^(?:(?:nothing|none|no)\s*[:,-]?\s*)?ask\b", re.I)
QUESTION = re.compile(r"^(?:can|could|may|shall|should|is|are|do|does|which|what|why|how|would|will)\b", re.I)
RULE = "sign the board, or name the moves you are sure of, one to three, worst first; a question is not a move"
# a builder's ruling on a finding, passed as a fact: `ruling: VBUS_C stands, ...`; the agent answers
# each `ruling N: yes|no: <the reason>`; a ruling left unanswered keeps the board open
RULING = re.compile(r"^ruling\s*:\s*", re.I)
ANSWERED = re.compile(r"^(yes|no)\b\s*[:,.;-]?\s*\S.{3,}$", re.I)


def rulings_in(facts) -> list[str]:
    """The builder's rulings among the facts, the `ruling:` taken off."""
    return [RULING.sub("", f).strip() for f in facts or () if RULING.match(f.strip())]
STALL = "stall: the layout agent asked instead of naming a move"
ENTRY = re.compile(r"^(board|copper) (\S+) ([0-9a-f]{8})(?: silk ([0-9a-f]{8}))?(?: look (\S+))?(?:\s+round \d+)?\s*$")  # the packet prints `round N` on the end; the look copies it


def _key(kind: str, look: str = "") -> str:
    """An entry's key in review.txt: the kind, and for one look of the copper `copper LOOK`."""
    return f"{kind} {look}" if look else kind
# kind: (verdict key, first key) as the report writes them
KEYS = {"board": ("tight", "move first"), "copper": ("good", "worst")}
# a no names one to three independent moves, worst first: `move first:`, then `move 2:` and
# `move 3:`; the copper look's `worst:`, `worst 2:`, `worst 3:`. The builder applies all of them and asks
# again: one look per round, not one per move
MAX_MOVES = 3
EXTRA = {"board": "move", "copper": "worst"}
# the copper look's labels before it was the cold eye: entries filed then still read
LEGACY = {"copper": ("clean", "fix first")}
QUESTIONS = """Is this tight? What would you move first? One PNG below; read it once. Answer:
the `board NAME HASH` line as printed here, copied / `tight: yes|no: <names a refdes or a
region in mm>` / `move first: <the part and where it goes: C3 up 2 mm onto U1's pin, or a command: move C3 0 -2,
rot U1 90, put C3 12.5 -8 90, outline --rect W H> | nothing: <names a refdes>`, then, when you are sure of more than one,
`move 2: <...>` and `move 3: <...>`: at most three moves, independent of each other, worst first; the builder applies
them all before the next look. A no names its moves: `tight: no` with nothing to move is not filed. Each builder's ruling printed above gets its line, `ruling N: yes|no: <the reason>`. The picture only: the nets were checked by machine before the board existed. Under the
picture is the near table, the circuit file's `near` lines on this board, each with its longest
link (a line is a chain: each pad to its nearest partner on the line, pad edge to edge), worst first: read it, and
name in `tight:` any line with a cap whose link has grown past the rest; that is a cap off its pin, and its move
comes before any other (a client board's C1 and C2 left U1's VDD pins unnoticed)."""
def placement_hash(b) -> str:
    import math
    z = lambda v, nd: f"{round(v, nd) + 0.0:.{nd}f}"        # -0.0 prints as 0.0: a rewrite of the file flipped the outline's zero
    turn = lambda a: z(math.fmod(math.fmod(a, 2 * math.pi) + 2 * math.pi, 2 * math.pi), 3)   # a router writes 270 where put wrote -90
    rows = sorted(f"{c.ref}:{z(c.x, 2)},{z(c.y, 2)},{turn(getattr(c, 'angle', 0.0))},{getattr(c, 'side', '')}" for c in b.components)
    rows += [f"o:{z(x, 2)},{z(y, 2)}" for x, y, _a in b.outline]
    return hashlib.sha1("\n".join(rows).encode()).hexdigest()[:8]


def _net(b, i) -> str:
    nets = getattr(b, "nets", None)
    return str(nets.get(i, i)) if isinstance(nets, dict) else str(i)


def copper_hash(b) -> str:
    """Tracks, vias and pours as sorted rows: net by name (ids renumber on a
    KiCad save), layer, ends to 0.001 mm with the pair sorted (a track drawn
    the other way is the same track), width. A via is the zero-length track
    per layer pcb.kicad.load makes of it."""
    z = lambda v: f"{round(v, 3) + 0.0:.3f}"
    rows = []
    for t in b.traces:
        for p, q in zip(t.points, t.points[1:]):
            ends = sorted([(z(p[0]), z(p[1])), (z(q[0]), z(q[1]))])
            rows.append(f"t:{_net(b, t.net)}:{p[2]}:{z(p[3])}:{ends}")
    for p in b.pours:
        rows.append(f"p:{_net(b, p.net)}:{p.layer}:" + ";".join(f"{z(x)},{z(y)}" for x, y in p.points))
    return hashlib.sha1("\n".join(sorted(rows)).encode()).hexdigest()[:8]


HASH = {"board": placement_hash, "copper": copper_hash}


def silk_rows(board: Path) -> list[str]:
    """The front silk's texts as sorted rows: a footprint's property or
    fp_text on F.SilkS with the footprint's ref and position (a text's own
    position is relative to it), and every gr_text on F.SilkS. String,
    position and turn to 0.01 mm, size, hidden. A file that does not parse
    has no rows."""
    try:
        from lcsc2kicad import sx
        from .kicad import _doc
        doc = _doc(Path(board))                  # the parse the load made, not a second one of a 14 MB file
    except Exception:
        return []
    z = lambda v: f"{round(float(v), 2) + 0.0:.2f}"
    at = lambda n: ",".join(z(v) for v in ((sx.get(n, "at") or ["at"])[1:4]))

    def text(n) -> str | None:
        lay = sx.get(n, "layer")
        if not lay or str(lay[1]) != "F.SilkS":
            return None
        eff = sx.get(n, "effects")
        font = sx.get(eff, "font") if eff else None
        size = sx.get(font, "size") if font else None
        h = sx.get(n, "hide") or (sx.get(eff, "hide") if eff else None)
        hidden = h is not None and str(h[1] if len(h) > 1 else "yes") != "no"
        s = n[2] if n[0] in ("property", "fp_text") else n[1]
        return f"{n[0]}:{s}@{at(n)}:{','.join(z(v) for v in (size or ['s'])[1:3])}:{'hidden' if hidden else 'shown'}"

    rows = []
    for node in (x for x in doc if isinstance(x, list) and x):
        if node[0] == "gr_text":
            if (r := text(node)):
                rows.append(r)
        elif node[0] == "footprint":
            ref = next((str(p[2]) for p in node if isinstance(p, list) and p and p[0] == "property" and len(p) > 2 and str(p[1]) == "Reference"), "?")
            for c in (x for x in node if isinstance(x, list) and x and x[0] in ("property", "fp_text") and len(x) > 2):
                if (r := text(c)):
                    rows.append(f"{ref}@{at(node)}|{r}")
    return sorted(rows)


def silk_hash(board: Path) -> str:
    return hashlib.sha1("\n".join(silk_rows(board)).encode()).hexdigest()[:8]


def review_path(board: Path) -> Path:
    return board.parent.parent / "build" / "pcb" / "review.txt" if board.parent.name == "kicad" else board.parent / "build" / "pcb" / "review.txt"


def _blocks(path: Path) -> dict:
    """{key: the entry's lines} as filed (_key: board, copper, `copper LOOK`); the header dropped."""
    out: dict = {}
    cur = None
    if path.exists():
        for line in path.read_text().splitlines():
            m = ENTRY.match(line.strip())
            if m:
                cur = _key(m.group(1), m.group(5) or "")
                out[cur] = []
            if cur and line.strip() and not line.startswith("#"):
                out[cur].append(line)
    return out


def _write(p: Path, blocks: dict) -> None:
    """review.txt from its entries: the placement, the copper as one look, then each look of the copper."""
    order = [k for k in ("board", "copper") if k in blocks] + [k for k in blocks if k not in ("board", "copper")]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(HEAD + "".join("\n".join(blocks[k]) + "\n" for k in order))


def parse(path: Path, kind: str = "board", look: str = "") -> dict:
    """{kind, name, hash, verdict, first, looked, round, note} for one entry, or {}
    when it is not filed. A board entry also carries `tight` and `move`, a
    copper entry `clean` and `fix`; `look` names one look of the copper."""
    lines = _blocks(path).get(_key(kind, look))
    if not lines:
        return {}
    m = ENTRY.match(lines[0].strip())
    out: dict = {"kind": kind, "name": m.group(2), "hash": m.group(3), "silk": m.group(4) or "", "look": m.group(5) or ""}
    vk, fk = KEYS[kind]
    ov, of = LEGACY.get(kind, (vk, fk))
    more: list[str] = []
    for line in lines[1:]:
        s = line.strip()
        for key, as_ in ((vk, "verdict"), (fk, "first"), (ov, "verdict"), (of, "first"),
                         ("looked by", "looked"), ("round", "round"), ("note", "note")):
            if s.startswith(key + ":"):
                out[as_] = s[len(key) + 1:].strip()
        m = re.match(rf"^{EXTRA[kind]} ([2-9]):\s*(.*)$", s)
        if m and m.group(2).strip():
            more.append(m.group(2).strip())
    out[vk] = out.get("verdict", "")
    out[{"board": "move", "copper": "fix"}[kind]] = out.get("first", "")
    out["more"] = more[:MAX_MOVES - 1]
    first = out.get("first", "")
    out["moves"] = [first] + out["more"] if first and not CLOSED.match(first) and not asks(first, kind) else []
    return out


def labelled(moves: list[str], kind: str = "board") -> list[str]:
    """Each move with its label as filed: `move first: X`, `move 2: Y`, ..."""
    fk = KEYS[kind][1]
    return [f"{fk if i == 0 else f'{EXTRA[kind]} {i + 1}'}: {m}" for i, m in enumerate(moves)]


def _same(m: str) -> str:
    """A move as compared across rounds: case, spacing, backticks, a closing stop and the put check's mark off."""
    m = re.sub(r"\s+\[UNPLACEABLE.*$", "", m or "")
    return re.sub(r"\s+", " ", m.replace("`", "")).strip().rstrip(".;").lower()


def repeated(before: dict, after: dict, kind: str = "board") -> list[str]:
    """The moves of the entry just filed (`after`) that the entry before it (`before`) named too: each a
    stall on its own, the same move asked twice (up to three moves a round, a stall per move).
    Labelled as the new entry files them."""
    old = {_same(m) for m in before.get("moves") or []}
    return [l for l, m in zip(labelled(after.get("moves") or [], kind), after.get("moves") or []) if _same(m) in old]


def asks(first: str, kind: str = "board") -> bool:
    """A `move first` / `worst` that is a question, not a move the builder can apply.
    The copper look answers in words: only a question mark or an ask reads as one there."""
    m = (first or "").strip()
    if ASK.match(m):
        return True
    return not CLOSED.match(m) and ("?" in m or (kind == "board" and bool(QUESTION.match(m))))


def answer(e: dict, kind: str = "board") -> tuple[str, str]:
    """(state, detail) for an entry filed at the current hash: the one place
    that says what signs a board. Signed (`fresh`) is a yes (`tight: yes`,
    `clean: yes`) and a closed first. A closed first under a no is open: a
    layout agent's "tight: no" with "move first: nothing" signed a board.
A question filed as the move reads as a stall."""
    vk, fk = KEYS[kind]
    first, verdict = e.get("first", ""), e.get("verdict", "")
    if e.get("note", "").startswith("stall:") and not first:
        return "open", e["note"]
    if asks(first, kind):
        return "open", f"{STALL}: {first}"
    if not CLOSED.match(first):
        return "open", "; ".join(labelled([first] + list(e.get("more") or []), kind))
    if not YES.match(verdict):
        return "open", f"{vk}: no, no move named ({vk}: {verdict} / {fk}: {first})"
    return "fresh", f"{vk}: {verdict}"


def state(board: Path, b, kind: str = "board", look=None) -> tuple[str, str]:
    """('fresh'|'open'|'stale'|'empty', the reason); `answer` says what an
    entry at the current hash comes to. The copper of a board with looks
    (copper_looks) is fresh when every look is; `look` is one of them."""
    if kind == "copper" and look is None:
        # a board signed as one look before its copper was looked at by block stays signed while that copper stands
        if (looks := by_look(board, b)):
            return _looks_state(board, b, looks)
    e = parse(review_path(board), kind, look.id if look else "")
    h = look.hash if look else HASH[kind](b)
    cmd = f"pcb review {board}" + (" --copper" if kind == "copper" else "") + (f" --look {look.id}" if look else "")
    what = "placement" if kind == "board" else "copper"
    if look:
        what = look.what
    if not e.get("hash"):
        return "empty", "nobody has looked: " + cmd
    if e["hash"] != h and not (look and e["hash"] == look.was):
        return "stale", f"the last answer was for {e['hash']}; this {what} is {h}, look again: {cmd}"
    # the silk hash is recorded with a copper entry and never stales it: silk gates the placement look, not the copper
    # a board, and a label nudged after the sign-off is a nudge, not a round
    if ACCEPTED.match(e.get("looked") or ""):
        return "fresh", f"{e['looked']}; the layout agent's answer stands above it"
    return answer(e, kind)


# the author's own word on one look (11/24): the combined VCO's copper stood open three rounds on a
# floorplan the cold eye wanted turned round and he did not ("noted, but no"). The agent's answer
# is kept; the look line says who accepted it, when, and in what words, for this hash only: a
# placement or copper that changes is stale like any other and goes back to the layout agent.
ACCEPTED = re.compile(r"^accepted by the author, (\d{4}-\d{2}-\d{2}), over ")


def accept(board: Path, b, kind: str, words: str, date: str, look: str = "") -> tuple[bool, str]:
    """the author accepts the placement or the copper as it is, over the layout agent's open answer:
    `pcb accept BOARD [--copper] --words "..."`. Refused unless the agent has looked at this very
    placement or copper and left it open (a signed look needs no acceptance; one nobody looked at
    has nothing to accept over), and unless his words are given: they are the record."""
    what = "placement" if kind == "board" else "copper"
    lk = None
    if kind == "copper" and (looks := by_look(board, b)):
        # the copper is looked at by block: his word is on one look
        lk = find_look(looks, look)
        if lk is None:
            left = [l.id for l in looks if state(board, b, "copper", l)[0] != "fresh"]
            return False, (f"the copper of {board.stem} is {len(looks)} looks, and an acceptance is of one: --look ID"
                           + (f"; not signed: {', '.join(left)}" if left else "; every look is signed"))
        what = lk.what
    elif look:
        return False, f"--look {look}: this board's {what} is one look"
    words = " ".join((words or "").split())
    if len(words) < 8:
        return False, "--words is what the author said about this board, quoted; it is the record of the acceptance"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or ""):
        return False, f"--date is YYYY-MM-DD, the day he said it; got {date!r}"
    st, why = state(board, b, kind, lk)
    p = review_path(board)
    e = parse(p, kind, lk.id if lk else "")
    if st == "fresh":
        return False, f"the {what} is signed already ({why}); nothing to accept"
    if st != "open" or not (e.get("looked") or "").startswith(("layout agent", "the layout look")):
        return False, (f"the {what} is {st} ({why}): the layout agent looks first (pcb review, then --from FILE); the author accepts over its "
                       "answer, not in place of a look")
    if kind == "copper" and (no := copper_refused(board, b)):
        return False, no
    blocks = _blocks(p)
    key = _key(kind, lk.id if lk else "")
    line = f'accepted by the author, {date}, over {e["looked"] if e["looked"].startswith("the ") else "the " + e["looked"]}, round {e.get("round", "?")}: "{words}"'
    blocks[key] = [f"  looked by: {line}" if x.strip().startswith("looked by:") else x for x in blocks[key]]
    _write(p, blocks)
    _remember(board, b, kind, lk)
    return True, f"{what} {board.stem}: {line}"


def carry_outline(board: Path, before, after, how: str) -> str:
    """An outline drawn round parts that did not move is not a placement change: a placement
    signed before it stays signed after it. The entry is re-filed at the new hash with a note,
    when the answer at the old hash signed and no part moved, turned or flipped; "" otherwise.
    The hash keeps the outline, so an outline cut through the parts still reopens the look
    (the outline of a block laid out alone is drawn just before its route, and
    `outline --fit` reopened the ldo's signed placement)."""
    if state(board, before, "board")[0] != "fresh":
        return ""
    if _pose(before, "board")["parts"] != _pose(after, "board")["parts"]:
        return ""
    old, new = placement_hash(before), placement_hash(after)
    if old == new:
        return ""
    p = review_path(board)
    blocks = _blocks(p)
    lines = [x for x in blocks["board"] if not x.strip().startswith("note: outline")]
    lines[0] = f"board {board.stem} {new}"
    lines.append(f"  note: outline {how} round the signed placement {old}, no part moved: the signature carried by pcb outline")
    blocks["board"] = lines
    _write(p, blocks)
    _remember(board, after, "board")
    return f"placement signed at {old} carried to {new}: the outline changed, no part moved"


def placement_refused(board: Path, island: bool = False) -> str | None:
    """Why a placement round cannot open yet, or None: a part's name is placed with the part. Every
    shown reference label stands clear (off pads, other silk, other text and the edge, labels.crowded,
    the placer's own test) before the layout agent looks; a label with no clear spot is a part with no
    room for its name, and room is placement. A hidden label is not counted; on a block staged alone,
    off any board (`island`), the outline is not either."""
    from . import labels
    bad = labels.crowded(Path(board), edge=not island)
    if not bad:
        return None
    refs = sorted(bad, key=lambda r: (re.sub(r"\d+$", "", r), int(re.search(r"\d+$", r).group()) if re.search(r"\d+$", r) else 0))
    said = ", ".join(f"{r} ({bad[r]})" for r in refs[:12]) + (f" and {len(refs) - 12} more" if len(refs) > 12 else "")
    return (f"silk first: {len(refs)} reference label(s) are not clear where they stand: {said}. A part's name is placed "
            f"with the part: pcb silk {board} --crowded places these beside their parts (a block's own: pcb silk {board} "
            f"{' '.join(refs[:3])}); one left with no spot is named with what blocks it, and its part or its neighbour "
            f"moves (pcb put), then the look")


def copper_refused(board: Path, b) -> str | None:
    """Why a copper round cannot open yet, or None: the placement is signed
    first, and a board with no copper has nothing to look at."""
    st, why = state(board, b, "board")
    if st != "fresh":
        return f"placement first: the placement is not signed ({st}: {why})"
    if not b.traces and not b.pours:
        return f"no copper on {board.name}: route it first (~/tools/pcb/docs/routing.md)"
    return None


def _round(board: Path, kind: str) -> int:
    e = parse(review_path(board), kind)
    return max(1, int(e.get("round", "0") or 0) + (1 if e.get("hash") else 0))


def _round_line(board: Path, b, kind: str) -> str:
    """The packet's round: where this round starts. A stale answer is the
    last round's, so it reads as the reason to look, not as a fault."""
    st, _why = state(board, b, kind)
    return "\n".join([f"round {_round(board, kind)}  ({st})"] + since(board, b, kind))


def seen_path(board: Path) -> Path:
    return review_path(board).with_name("review-seen.json")


def _pose(b, kind: str) -> dict:
    """What a look was of, as the filing remembers it: each part's place,
    turn and side and the outline (placement), or a hash per net of its
    tracks and pours (copper)."""
    import math
    if kind == "board":
        turn = lambda a: round(math.fmod(math.fmod(a, 2 * math.pi) + 2 * math.pi, 2 * math.pi), 3)
        return {"parts": {c.ref: [round(c.x, 2), round(c.y, 2), turn(getattr(c, "angle", 0.0)), getattr(c, "side", "")]
                          for c in b.components},
                "outline": [[round(x, 2), round(y, 2)] for x, y, _a in b.outline]}
    rows: dict = {}
    z = lambda v: f"{round(v, 3) + 0.0:.3f}"
    for t in b.traces:
        for p, q in zip(t.points, t.points[1:]):
            rows.setdefault(_net(b, t.net), []).append(f"t:{p[2]}:{z(p[3])}:{sorted([(z(p[0]), z(p[1])), (z(q[0]), z(q[1]))])}")
    for p in b.pours:
        rows.setdefault(_net(b, p.net), []).append(f"p:{p.layer}:" + ";".join(f"{z(x)},{z(y)}" for x, y in p.points))
    return {"nets": {n: hashlib.sha1("\n".join(sorted(r)).encode()).hexdigest()[:8] for n, r in rows.items()}}


def _remember(board: Path, b, kind: str, look=None) -> None:
    import json
    p = seen_path(board)
    try:
        seen = json.loads(p.read_text())
    except (OSError, ValueError):
        seen = {}
    if look:
        seen[_key(kind, look.id)] = {"hash": look.hash}
    else:
        seen[kind] = {"hash": HASH[kind](b), **_pose(b, kind)}
    p.write_text(json.dumps(seen, indent=1) + "\n")


def since(board: Path, b, kind: str = "board") -> list[str]:
    """The packet's lines under the round: the layout agent's last answer
    and what changed on the board since. Each look starts with no memory;
    on the svf the placement drew yes on rounds 6-8 and `move J1 0
    -4` on round 9 with J1 and its band unchanged."""
    import json
    e = parse(review_path(board), kind)
    if not e.get("hash"):
        return []
    vk, fk = KEYS[kind]
    now = HASH[kind](b)
    out = [f"    your last answer, round {e.get('round') or '?'}, for {e['hash']}" + (" (this board):" if e["hash"] == now else ":"),
           f"      {vk}: {e.get('verdict', '')}", f"      {fk}: {e.get('first') or e.get('note', '')}"]
    out += [f"      {EXTRA[kind]} {i}: {m}" for i, m in enumerate(e.get("more") or [], 2)]
    try:
        old = json.loads(seen_path(board).read_text()).get(kind)
    except (OSError, ValueError):
        old = None
    if e["hash"] == now:
        out.append(f"      since then: nothing; the {'placement' if kind == 'board' else 'copper'} is the one you answered")
    elif old and old.get("hash") == e["hash"]:
        cur = _pose(b, kind)
        if kind == "board":
            a, c = old.get("parts", {}), cur["parts"]
            moved = sorted(r for r in set(a) | set(c) if a.get(r) != c.get(r))
            said = ([f"moved {', '.join(moved)}"] if moved else []) + (["the outline changed"] if old.get("outline") != cur["outline"] else [])
        else:
            a, c = old.get("nets", {}), cur["nets"]
            said = [f"copper changed on {', '.join(sorted(n for n in set(a) | set(c) if a.get(n) != c.get(n)))}"]
        out.append("      since then: " + ("; ".join(said) or "nothing that moves a part"))
    else:
        out.append("      since then: changed; what moved was not recorded")
    return out


def near_pairs(b, lines: list[list[str]]) -> list[tuple[float, str, str, list[str]]]:
    """(distance, pad, pad, the line) for each `near` line's pads joined as a
    tree, each pad to its nearest pad already joined, the line's first pad
    first (the order pcb wire joins them in): pad-to-pad centre distance, mm,
    worst first. A pad not on the board is left out of its line."""
    import math
    at = {}
    for c in b.components:
        for pad in c.pads:
            at.setdefault(f"{c.ref}.{pad.number}", (pad.x, pad.y))
    out = []
    for line in lines:
        pads = [n for n in line if n in at]
        if len(pads) < 2:
            continue
        done, left = [pads[0]], pads[1:]
        while left:
            d, i, j = min((math.dist(at[i], at[j]), i, j) for i in done for j in left)
            out.append((d, i, j, line))
            done.append(j); left.remove(j)
    return sorted(out, key=lambda r: -r[0])


def near_links(b, lines: list[list[str]]) -> list[tuple[float, str, str, list[str]]]:
    """(longest link, pad, its partner, the line's pads on the board) per
    `near` line, worst first. A near line is a chain, not a clique:
    each pad links to its nearest other part's pad on the line, pad
    edge to pad edge, and the line's number is its longest link, as tuck
    places a part (each named pad within 3 mm of its nearest partner down)."""
    from .tuck import _pad_gap
    at = {}
    for c in b.components:
        for pad in c.pads:
            at.setdefault(f"{c.ref}.{pad.number}", pad)
    out = []
    for line in lines:
        pads = [n for n in line if n in at]
        links = [min((_pad_gap(at[i], at[j]), i, j) for j in pads if j.split(".")[0] != i.split(".")[0])
                 for i in pads if any(j.split(".")[0] != i.split(".")[0] for j in pads)]
        if not links:
            continue
        g, i, j = max(links)
        out.append((g, i, j, pads))
    return sorted(out, key=lambda r: -r[0])


def near_table(b, lines: list[list[str]]) -> str:
    """The near table for the placement packet, plain text, worst first: each
    line's longest link and the pad and partner it is between; a line with a
    capacitor in it marked `cap`."""
    rows = near_links(b, lines)
    if not rows:
        return "    near table: no `near` lines in the circuit file"
    cap = lambda n: re.match(r"C\d", n) is not None
    out = [f"    near table, {len(rows)} `near` lines, each its longest link (a pad to its nearest partner on the line, edge to edge, mm), worst first:"]
    for g, i, j, pads in rows:
        out.append(f"    {g:6.2f}  {' '.join(pads):<28} link {i} - {j}{'  cap' if any(cap(n) for n in pads) else ''}")
    return "\n".join(out)


STAGED = ("a block staged alone, off any board ({why}): it has no outline yet, and the picture is cropped to its parts. "
          "Judge the island: the parts as one cluster, {w:.1f} x {h:.1f} mm, x {x0:.1f} to {x1:.1f}, y {y0:.1f} to {y1:.1f} (board frame, Y up). "
          "The outline is drawn round it (`pcb outline --fit`) when it is about to be routed; an outline is not a move here")


# what the placement picture's colours mean, said once under it
PLACEMENT_PICTURE = ("    The picture: top pads light red, the bottom's pale blue, the silk as printed in black (the bottom's grey-blue, "
                     "mirrored), a small grey ref for a part its silk does not name, thin grey lines each connection still to route\n")


def packet(board: Path, b, png: Path, near: list[list[str]] | None = None, staged: str = "", cropped: str = "") -> str:
    xs = [x for x, _y, _a in b.outline]; ys = [y for _x, y, _a in b.outline]
    size = f"outline {max(xs) - min(xs):.1f} x {max(ys) - min(ys):.1f} mm, x {min(xs):.1f} to {max(xs):.1f}, y {min(ys):.1f} to {max(ys):.1f} (board frame, Y up)" if xs else "no outline"
    if cropped:
        size += f"; {cropped}"
    if staged and b.components:
        # blocks are laid out alone, then composed; the outline is a fitting-in-later problem
        bx = [v for c in b.components for v in (c.bbox()[0], c.bbox()[2])]
        by = [v for c in b.components for v in (c.bbox()[1], c.bbox()[3])]
        size = STAGED.format(why=staged, w=max(bx) - min(bx), h=max(by) - min(by), x0=min(bx), x1=max(bx), y0=min(by), y1=max(by))
    holes = [c.ref for c in b.components if c.mounting]
    # the svf's layout agent read its ears as misplaced holes and named a hole as its move, twice
    mech = (f"    {' '.join(holes)}: mounting holes laid with the outline (`pcb outline --ears`, the house mounting): an ear's hole "
            f"stands on a tab past the body edge on purpose. Not parts; they move only with the outline\n") if holes else ""
    return (f"{QUESTIONS}\n\n{png}   board {board.stem} {placement_hash(b)}  {_round_line(board, b, 'board')}\n"
            f"    {size}; {len(b.components) - len(holes)} parts\n" + PLACEMENT_PICTURE + mech
            + near_table(b, near or []))


# The copper round's crops: at the whole board's ~10 px/mm the agent signed a buck whose
# switch node left its pad the wrong way and went down two layers and back; the eye catches it at once in
# KiCad at ~60. A crop's longest side is held to CROP_MM so it reaches the agent unscaled: a Read
# shrinks a picture past ~1568 px, and 25 mm is 1500 px. A block or a board wider than that is cut
# into overlapping tiles, so a run across a seam is whole in one of them.
CROP_PX = 60.0
CROP_MM = 25.0
CROP_OVERLAP = 2.0
CROP_MARGIN = 1.5                     # mm round a block's parts: the run leaving the outermost pad


def layer_word(lay: int) -> str:
    """A Board copper id in a picture's name and caption: 0 top, 1 bottom, 2 in1 (In1.Cu), 3 in2, ..."""
    return "top" if lay == 0 else "bottom" if lay == 1 else f"in{lay - 1}"


def _tiles(clip, side: float = CROP_MM, overlap: float = CROP_OVERLAP) -> list[tuple[float, float, float, float]]:
    """clip cut into even tiles no side longer than `side`, `overlap` mm shared; row-major from the top (+y up)."""
    import math
    x0, y0, x1, y1 = clip
    def cuts(a, z):
        n = max(1, math.ceil((z - a - overlap) / (side - overlap)))
        step = (z - a - overlap) / n
        return [(a + k * step, a + k * step + step + overlap) for k in range(n)] if n > 1 else [(a, z)]
    return [(xa, ya, xb, yb) for ya, yb in reversed(cuts(y0, y1)) for xa, xb in cuts(x0, x1)]


def _hits(box, clip) -> bool:
    return box[0] <= clip[2] and box[2] >= clip[0] and box[1] <= clip[3] and box[3] >= clip[1]


def layers_in(b, clip) -> list[int]:
    """The copper layers with a track inside clip, in layer order. A via is a track of no length on every
    layer and draws on every crop, so it alone asks for none; a plane-only layer is the whole-board
    picture of that layer alone, pours drawn; pads are on every layer."""
    hit = set()
    for t in b.traces:
        for p, q in zip(t.points, t.points[1:]):
            if (p[0], p[1]) != (q[0], q[1]) and _hits((min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])), clip):
                hit.add(q[2])
    return sorted(hit)


def _clusters(boxes: list[tuple[str, tuple]], gap: float) -> list[tuple[list[str], tuple]]:
    """Parts whose extents come within gap of each other, joined: a block spread across the board
    (two harness connectors at opposite ends) is cropped where its parts are, not over the board."""
    groups = [([r], q) for r, q in boxes]
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                a, b_ = groups[i][1], groups[j][1]
                if a[0] - gap <= b_[2] and b_[0] - gap <= a[2] and a[1] - gap <= b_[3] and b_[1] - gap <= a[3]:
                    groups[i] = (groups[i][0] + groups[j][0], (min(a[0], b_[0]), min(a[1], b_[1]), max(a[2], b_[2]), max(a[3], b_[3])))
                    del groups[j]
                    merged = True
                    break
            if merged:
                break
    return groups


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.+-]+", "_", name).strip("_") or "block"


def copper_crops(b, blocks: dict | None) -> list[tuple[str, tuple, int | None, str]]:
    """(tile name, clip, layer or None for the plain picture, caption) for every crop of the copper round.
    Per block of blocks.json ({name: refs}): its parts' extent plus CROP_MARGIN, tiled past CROP_MM;
    its parts in clusters (_clusters), refs not on the board skipped. No block map: the
    board's outline (its parts' extent when it has none) in tiles named by row and column."""
    comps = {c.ref: c for c in b.components}
    areas = []                                   # (slug, clip, what)
    for name, refs in (blocks or {}).items():
        m = CROP_MARGIN
        groups = _clusters([(r, comps[r].bbox()) for r in refs if r in comps], 2 * m)
        cut = [(rs, t) for rs, q in groups for t in _tiles((q[0] - m, q[1] - m, q[2] + m, q[3] + m))]
        for k, (rs, clip) in enumerate(cut, 1):
            areas.append((_slug(name) + (f"-{k}" if len(cut) > 1 else ""), clip,
                          f"block {name}" + (f", crop {k} of {len(cut)}, x {clip[0]:.0f} to {clip[2]:.0f}, y {clip[1]:.0f} to {clip[3]:.0f}" if len(cut) > 1 else "")))
    if not areas:                                # no map, or none of its parts on this board
        xs = [x for x, _y, _a in b.outline]; ys = [y for _x, y, _a in b.outline]
        if not xs:
            for c in b.components:
                x0, y0, x1, y1 = c.bbox(); xs += [x0, x1]; ys += [y0, y1]
        if xs:
            ext = (min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1)
            cut = _tiles(ext)
            ncol = len({(c[0], c[2]) for c in cut})
            for k, clip in enumerate(cut):
                r, c = divmod(k, ncol)
                areas.append((f"tile-r{r + 1}c{c + 1}", clip, f"board tile row {r + 1} (from the top), column {c + 1}"))
    out = []
    for slug, clip, what in areas:
        out.append((f"review-copper-{slug}", clip, None, f"{what}, top and bottom"))
        for lay in layers_in(b, clip):
            out.append((f"review-copper-{slug}-{layer_word(lay)}", clip, lay, f"{what}, {layer_word(lay)} alone"))
    return out


# The copper's looks. One look of a whole board's copper was 264 pictures and four and a half minutes
# of drawing on a 547-part, six-layer board (the 4x4 interface, 12/18), and its reader could see
# nothing. A board of two or more blocks is looked at a block at a time, and between the blocks:
#
#   a block's look      every track and via of a net whose pads are all on the block's parts, wherever
#                       it runs; and of a net with a pad on the block and pads elsewhere, the tracks
#                       and vias that come within LOOK_MARGIN of one of the block's parts, and the
#                       via each of those tracks ends on. Its pictures draw those and no other track.
#   the look between    every pour's outline; every track and via of a net that leaves a block (pads
#                       in two blocks, or on a part in no block) and has no pour; and every track and
#                       via that is in no block's look (a net crossing a block it has no pad on, a
#                       poured net's copper away from its blocks' parts), with the via each of its
#                       tracks ends on. A net with a pour is joined between blocks by the pour: its
#                       tracks and vias at a block's parts are that block's. A board longer than
#                       BETWEEN_MM is cut into tiles, each a look.
#
# A via is in every look that draws a track ending on it, so no picture shows a via with no track or
# a track that stops short of its via.
#
# Every track, via and pour is in at least one look. Each look has its own hash and its own entry in
# review.txt (`copper NAME HASH silk HASH look ID`), so copper re-laid inside one block leaves the
# other looks' answers standing; the copper is signed when every look is.
LOOKS_HELP = """The copper's looks. A board of two or more blocks (its KiCad groups, `pcb blocks BOARD`; on a board with no
group, the map in build/pcb/blocks.json; a part in no group is in no block) is looked at a block at a time and between the blocks, never whole.

  a block's look     the tracks and vias of every net whose pads are all on the block's parts, wherever
                     they run; and of a net with a pad on the block and pads elsewhere, the tracks and
                     vias within 0.5 mm of one of the block's parts, and the via each of those tracks
                     ends on. Its pictures are crops of the
                     block's parts at 60 px/mm, plain and each layer it uses alone, drawing those
                     tracks and no others. Its facts: the nets inside it, the nets that leave it, its
                     own near pairs as routed, its vias.
  the look between   every pour's outline; every track and via of a net that leaves a block (pads in two
                     blocks, or on a part in no block) and has no pour; and every track and via in no
                     block's look (a net crossing a block it has no pad on, a poured net's copper away
                     from its blocks' parts). A net with a pour is joined between blocks by the pour.
                     Its pictures draw those tracks and no others, each block's parts tinted and named,
                     then each layer alone with its pours. A board longer than 75 mm is cut into
                     tiles, each a look (between-r1c1, ...).

Ground and the rails (any net with a pour) have pads in every block, and are not every block's as a net:
a ground via or a bypass capacitor's run is of the block whose part it stands at, and one moved changes
that block's hash alone; the pour's outline is the look between's. Copper within 0.5 mm of the parts of
two blocks is in both looks. A via is in every look that draws a track ending on it: a part's stub to
a plane is drawn with its via, however far past the part the via stands.

Every track, via and pour is in at least one look. Each look has its own hash, of what it covers, and its
own entry in build/pcb/review.txt (`copper NAME HASH silk HASH look ID`); the copper is signed when every
look is. Copper re-laid on a net inside one block changes that block's hash alone; on a net that leaves
the block, the hashes of the blocks it ends on and of the look between. `pcb review BOARD --copper` lists
each look with its state (empty: nobody has looked; stale: its copper changed since; open: answered no;
fresh: signed). The looks to ask are the empty and the stale ones, and an open one whose
answer named no fix; `--from FILE` files each answer under its look. An open look with its fixes
named is asked again when its own copper changes. What the tool cannot tell: whether a block's copper
suits a neighbour it never touches; the look between sees the blocks' parts and pads, not their own tracks.

A board of fewer than two blocks is one look of all its copper. A board signed as one look stays signed
until its copper changes; then it is looked at by block."""
BETWEEN = "between"
BETWEEN_MM = 75.0                     # a between look's longest side: 1500 px at 20 px/mm
BETWEEN_OVERLAP = 5.0
LOOK_MARGIN = 0.5                     # mm round a part: a track this near it runs among the block's parts
_CELL = 5.0                           # mm, the grid the parts are sorted into to find the ones a track passes


class Look:
    """One look of the copper: `id` as filed, `what` in words (copper of block NAME, copper between the blocks), kind block or between, the block's name
    and refs, the extents its pictures are cut from (`clips`), its hash, the traces it is of (`traces`),
    a block's nets wholly inside it and the ones that leave (`inside`, `leaving`), and between the
    blocks {net: the blocks it joins} (`joins`). `was`: its hash as it was reckoned before a via went
    with its track (12/29); an answer on file at that hash is for this same copper, and stands."""
    def __init__(self, **kw):
        self.id = self.what = self.kind = self.name = self.hash = self.was = ""
        self.refs, self.clips, self.inside, self.leaving, self.traces, self.joins = [], [], [], [], [], {}
        self.__dict__.update(kw)


def block_map(board: Path) -> dict:
    """The board's blocks, {name: refs}: its KiCad groups; a board with none, the map as filed
    (build/pcb/blocks.json). An entry named for its one part is a part in no block."""
    import json
    try:
        from . import kicad
        got = kicad.groups(Path(board))
    except Exception:
        got = {}
    if not got:
        try:
            got = json.loads(review_path(board).with_name("blocks.json").read_text()).get("blocks") or {}
        except (OSError, ValueError, AttributeError):
            got = {}
    return {n: list(refs) for n, refs in got.items() if list(refs) != [n]}


def _seg_in(p, q, clip) -> bool:
    """Whether the segment p-q (a via: p == q) has a point inside clip."""
    t0, t1 = 0.0, 1.0
    for a, d, lo, hi in ((p[0], q[0] - p[0], clip[0], clip[2]), (p[1], q[1] - p[1], clip[1], clip[3])):
        if d == 0:
            if a < lo or a > hi:
                return False
            continue
        ta, tb = (lo - a) / d, (hi - a) / d
        t0, t1 = max(t0, min(ta, tb)), min(t1, max(ta, tb))
        if t0 > t1:
            return False
    return True


def copper_looks(board: Path, b, blocks: dict | None = None) -> list:
    """The copper's looks, a Look per block and the look between them (per tile on a long board); []
    for a board of fewer than two blocks, whose copper is one look. `blocks` is {name: refs}, read from
    the board (block_map) when not given."""
    blocks = block_map(board) if blocks is None else blocks
    comps = {c.ref: c for c in b.components}
    m = CROP_MARGIN
    areas, ids = [], set()
    for name, refs in blocks.items():
        here = [r for r in refs if r in comps]
        if not here:
            continue
        clips = [(q[0] - m, q[1] - m, q[2] + m, q[3] + m) for _rs, q in _clusters([(r, comps[r].bbox()) for r in here], 2 * m)]
        lid = _slug(name)
        if lid in ids or lid.startswith(BETWEEN):
            lid = next(f"{lid}-block{k or ''}" for k in range(len(blocks) + 1) if f"{lid}-block{k or ''}" not in ids)
        ids.add(lid)
        box = (min(c[0] for c in clips), min(c[1] for c in clips), max(c[2] for c in clips), max(c[3] for c in clips))
        areas.append((lid, name, here, clips, box))
    if len(areas) < 2:
        return []
    block_of = {r: i for i, (_l, _n, here, _c, _b) in enumerate(areas) for r in here}
    members: dict = {}                            # net id -> the blocks its pads are in (None: a part in no block)
    for c in b.components:
        for pad in c.pads:
            if pad.net is not None and pad.net >= 0:
                members.setdefault(pad.net, set()).add(block_of.get(c.ref))
    poured = {p.net for p in b.pours}
    leaves = {n for n, ms in members.items() if len(ms) > 1 or None in ms}
    home = {n: next(iter(ms)) for n, ms in members.items() if n not in leaves}       # a net wholly inside one block
    grid: dict = {}                               # cell -> (a part's extent plus the margin, its block)
    cell = lambda v: int(v // _CELL)
    for r, i in block_of.items():
        q = comps[r].bbox()
        box = (q[0] - LOOK_MARGIN, q[1] - LOOK_MARGIN, q[2] + LOOK_MARGIN, q[3] + LOOK_MARGIN)
        for gx in range(cell(box[0]), cell(box[2]) + 1):
            for gy in range(cell(box[1]), cell(box[3]) + 1):
                grid.setdefault((gx, gy), []).append((box, i))
    z = lambda v: f"{round(v, 3) + 0.0:.3f}"
    rows = [[] for _ in areas]
    own: list = [{} for _ in areas]               # per block, id(trace) -> trace: the traces its look is of
    between: list = []                            # (row, p, q) of the look between
    drawn: dict = {}                              # id(trace) -> trace, the traces the look between is of
    segs: list = []                               # (trace, p, q, row, the blocks it is of by where it lies)
    for t in b.traces:
        name = _net(b, t.net)
        pts = t.points if len(t.points) > 1 else list(t.points) * 2
        for p, q in zip(pts, pts[1:]):
            row = f"t:{name}:{p[2]}:{z(p[3])}:{sorted([(z(p[0]), z(p[1])), (z(q[0]), z(q[1]))])}"
            hit = {home[t.net]} if t.net in home else set()
            has = members.get(t.net, ())
            for gx in range(cell(min(p[0], q[0])), cell(max(p[0], q[0])) + 1):
                for gy in range(cell(min(p[1], q[1])), cell(max(p[1], q[1])) + 1):
                    for box, i in grid.get((gx, gy), ()):
                        if i in has and i not in hit and _seg_in(p, q, box):
                            hit.add(i)
            segs.append((t, p, q, row, hit))
    # A via goes with the track that ends on it. By its own place alone, a plane via past LOOK_MARGIN of
    # its part was the look between's, drawn there with no track, and its stub the block's, drawn there
    # with no via: neither picture showed the connection (PCB_VIA_WITH_TRACK=0: as it was).
    lone = lambda k: not segs[k][4] or (segs[k][0].net in leaves and segs[k][0].net not in poured)
    more: dict = {}                               # a via's index in segs -> [the blocks of its tracks, whether one is between]
    if _via_with_track():
        spot: dict = {}                           # (net, 1 mm cell) -> the vias there, by index
        for k, (t, p, q, _row, _hit) in enumerate(segs):
            if p[:2] == q[:2]:
                spot.setdefault((t.net, int(p[0] // 1), int(p[1] // 1)), []).append(k)
        for k, (t, p, q, _row, hit) in enumerate(segs):
            if p[:2] == q[:2]:
                continue
            for e in (p, q):
                for gx in (int(e[0] // 1) - 1, int(e[0] // 1), int(e[0] // 1) + 1):
                    for gy in (int(e[1] // 1) - 1, int(e[1] // 1), int(e[1] // 1) + 1):
                        for v in spot.get((t.net, gx, gy), ()):
                            vp = segs[v][1]
                            if (e[0] - vp[0]) ** 2 + (e[1] - vp[1]) ** 2 <= (vp[3] / 2 + 1e-6) ** 2:
                                m = more.setdefault(v, [set(), False])
                                m[0] |= hit
                                m[1] = m[1] or lone(k)
    was: list = [[] for _ in areas]               # the rows as they were hashed before a via went with its track
    was_between: list = []
    for k, (t, p, q, row, hit) in enumerate(segs):
        for i in hit:
            was[i].append(row)
        if lone(k):
            was_between.append((row, p, q))
        mine, far = hit, lone(k)
        if k in more:
            mine = hit | more[k][0]
            far = not mine or (t.net in leaves and t.net not in poured) or more[k][1]
        for i in mine:
            rows[i].append(row)
            own[i][id(t)] = t
        if far:
            between.append((row, p, q))
            drawn[id(t)] = t
    pours = [(f"p:{_net(b, p.net)}:{p.layer}:" + ";".join(f"{z(x)},{z(y)}" for x, y in p.points), p) for p in b.pours]
    digest = lambda r: hashlib.sha1("\n".join(sorted(r)).encode()).hexdigest()[:8]
    names = lambda ns: sorted({_net(b, n) for n in ns} - {""})
    out = []
    for i, (lid, name, here, clips, _box) in enumerate(areas):
        mine = {n for n, ms in members.items() if i in ms}
        out.append(Look(id=lid, what=f"copper of block {name}", kind="block", name=name, refs=here, clips=clips, hash=digest(rows[i]),
                        was=digest(was[i]),
                        inside=names(mine - leaves), leaving=names(mine & leaves), traces=list(own[i].values())))
    xs = [x for x, _y, _a in b.outline]; ys = [y for _x, y, _a in b.outline]
    if not xs:
        for c in b.components:
            x0, y0, x1, y1 = c.bbox(); xs += [x0, x1]; ys += [y0, y1]
    ext = (min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1)
    cut = _tiles(ext, BETWEEN_MM, BETWEEN_OVERLAP)
    ncol = len({(c[0], c[2]) for c in cut})
    joins = {_net(b, n): [areas[k][1] for k in sorted(x for x in ms if x is not None)] + (["a part in no block"] if None in ms else [])
             for n, ms in members.items() if n in leaves and n not in poured}
    for k, clip in enumerate(cut):
        r, c = divmod(k, ncol)
        here = [row for row, p in pours if _hits((min(x for x, _ in p.points), min(y for _, y in p.points),
                                                  max(x for x, _ in p.points), max(y for _, y in p.points)), clip)]
        mine = [row for row, p, q in between if _seg_in(p, q, clip)] + here
        one = len(cut) == 1
        out.append(Look(id=BETWEEN if one else f"{BETWEEN}-r{r + 1}c{c + 1}", kind=BETWEEN, clips=[clip], hash=digest(mine),
                        was=digest([row for row, p, q in was_between if _seg_in(p, q, clip)] + here),
                        what="copper between the blocks" + ("" if one else f", board tile row {r + 1} (from the top), column {c + 1}"),
                        traces=list(drawn.values()), joins=joins))
    return out


def _via_with_track() -> bool:
    import os
    return os.environ.get("PCB_VIA_WITH_TRACK", "1") != "0"


def only(b, look):
    """The board with the look's own traces and no other: what its pictures draw."""
    import copy
    o = copy.copy(b)
    o.traces = look.traces
    return o


def window(b, clip, pad: float = 3.0):
    """The board cut down to what a picture of clip can show: the parts, tracks and pour fills that
    reach within pad of it. A crop's SVG held the whole board, and rsvg-convert spent most of a
    second on each of 264 of them."""
    import copy
    box = (clip[0] - pad, clip[1] - pad, clip[2] + pad, clip[3] + pad)
    o = copy.copy(b)
    o.components = [c for c in b.components if _hits(c.bbox(), box)]
    o.traces = [t for t in b.traces if any(_seg_in(p, q, box) for p, q in zip(t.points, t.points[1:] or t.points))]
    o.pours = []
    for p in b.pours:
        if not p.fills:
            o.pours.append(p)
            continue
        near = [f for f in p.fills if _hits((min(x for x, _y in f), min(y for _x, y in f), max(x for x, _y in f), max(y for _x, y in f)), box)]
        if near:
            q = copy.copy(p)
            q.fills = near
            o.pours.append(q)
    return o


def look_crops(b, look) -> list[tuple[str, tuple, int | None, str]]:
    """A block look's crops, as copper_crops cuts them from the board of its own traces: a crop with
    none of the block's parts and none of its copper in it is left out."""
    o = only(b, look)
    comps = {c.ref: c for c in b.components}
    boxes = [comps[r].bbox() for r in look.refs if r in comps]
    def used(clip) -> bool:
        return any(_hits(q, clip) for q in boxes) or any(_seg_in(p, q, clip) for t in look.traces for p, q in zip(t.points, t.points[1:]))
    return [c for c in copper_crops(o, {look.name: look.refs}) if used(c[1])]


def find_look(looks: list, word: str):
    """The look a word names: its id, or its block's name."""
    return next((l for l in looks if word and word in (l.id, l.name)), None)


def by_look(board: Path, b) -> list:
    """The copper's looks when it is looked at by block, else []: a board of fewer than two blocks,
    or one whose copper was signed as one look and has not changed since."""
    looks = copper_looks(board, b)
    return looks if looks and parse(review_path(board), "copper").get("hash") != copper_hash(b) else []


def wants_look(board: Path, b, look) -> bool:
    """Whether a look is looked at now: nobody has looked, its copper changed since, or its answer named
    no move (a stall). A no with its moves stands until that look's copper changes."""
    st, _why = state(board, b, "copper", look)
    return st in ("empty", "stale") or (st == "open" and not parse(review_path(board), "copper", look.id).get("moves"))


def _looks_state(board: Path, b, looks: list) -> tuple[str, str]:
    """The copper's state from its looks': fresh when every look is."""
    got = [(l, state(board, b, "copper", l)[0]) for l in looks]
    bad = [(l, st) for l, st in got if st != "fresh"]
    if not bad:
        return "fresh", f"every look signed, {len(looks)} of them"
    st = next(x for x in ("open", "stale", "empty") if any(s_ == x for _l, s_ in bad))
    said = ", ".join(f"{l.id} ({s_})" for l, s_ in bad[:8]) + (f" and {len(bad) - 8} more" if len(bad) > 8 else "")
    return st, f"{len(bad)} of {len(looks)} looks not signed: {said}; pcb review {board} --copper lists them"


def looks_table(board: Path, b, looks: list) -> str:
    """`pcb review BOARD --copper` on a board looked at by block: a line per look, `look ID STATE what`,
    and under an open one its answer."""
    w = max(len(l.id) for l in looks)
    out = [f"copper {board.stem}: {len(looks)} looks, each with its own hash and its own entry; the copper is signed when every look is"]
    for l in looks:
        st, why = state(board, b, "copper", l)
        out.append(f"  look {l.id:<{w}}  {st:<5}  {l.hash}  {l.what}" + (f", {len(l.refs)} parts" if l.kind == "block" else ""))
        if st == "open":
            out.append(f"      {why}")
    return "\n".join(out)


LOOK_PICTURES = {
    "block": ("    The pictures: the tracks and vias drawn are the ones this look is of: the nets wholly inside the block, and of "
              "the nets that leave it the copper within {m:g} mm of one of its parts, each track with the via it ends on; other "
              "blocks' pads are drawn, their tracks and any net that only crosses the block left out. Each crop comes plain "
              "first: top pads light red under solid red top tracks, the bottom's copper pale blue beneath, a grey ring a via, "
              "the silk in black; no pours and no inner layer in it. Each picture marked alone is that one layer with its pours "
              "as filled: a tinted fill, hatched and edged when its net is not ground, its net named; the other side's pads grey. "
              "{px:g} px/mm, mm ticks (+y up).\n"),
    BETWEEN: ("    The pictures: the tracks and vias drawn are the ones this look is of: the nets that leave a block, and the copper "
              "in no block's look (a net crossing a block it has no pad on); a block's own tracks are left out, its pads drawn. The first is plain, top over bottom, "
              "each block's parts tinted, boxed and named, no pours in it. Each picture marked alone is that one layer with its "
              "pours as filled: a tinted fill, hatched and edged when its net is not ground, its net named. {px:g} px/mm, mm ticks (+y up).\n"),
}


def look_packet(board: Path, b, look, png: Path, others: list[tuple[Path, str]], near: list[list[str]], stack: str = "", px: float = CROP_PX) -> str:
    """One look's packet: what the circuit is and which part of it this look is of, its pictures, the
    facts that belong to it, the plain question. Nothing of the builder's."""
    rn = int(parse(review_path(board), "copper", look.id).get("round", "0") or 0) + 1
    if look.kind == "block":
        refs = set(look.refs)
        facts = [f"    Nets wholly inside the block: {', '.join(look.inside) or 'none'}",
                 f"    Nets that leave the block (their runs past it are the look between the blocks'): {', '.join(look.leaving) or 'none'}",
                 routed_table(b, [ln for ln in near if any(n.split('.')[0] in refs for n in ln)])]
        facts += ["    " + line for line in via_lines(only(b, look))]
    else:
        here = {_net(b, t.net) for t in look.traces if any(_seg_in(p, q, look.clips[0]) for p, q in zip(t.points, t.points[1:]))}
        here |= {_net(b, t.net) for t in look.traces if len(t.points) == 1 and _seg_in(t.points[0], t.points[0], look.clips[0])}
        rows = sorted((n, js) for n, js in look.joins.items() if n in here)
        facts = [f"    Nets that leave a block, with a track in this picture, {len(rows)}, each with what it joins:"]
        facts += [f"      {n}: {', '.join(js)}" for n, js in rows]
        other = sorted(here - set(look.joins))
        if other:
            facts.append(f"    Other nets with copper in no block's look here: {', '.join(other)}")
        pours = sorted({f"{_net(b, p.net)} on {layer_word(p.layer)}" for p in b.pours})
        facts.append(f"    Pours: {', '.join(pours) or 'none'}")
    return (f"{describe(board, b, look)}\n\n{png}   copper {board.stem} {look.hash} silk {silk_hash(board)} look {look.id}  round {rn}\n"
            + "".join(f"    {p}   {cap}\n" for p, cap in others)
            + LOOK_PICTURES[look.kind].format(px=px, m=LOOK_MARGIN) + stack + "\n".join(facts) + f"\n\n{COLD_QUESTION}\n\n{COLD_FORM}")


# The copper look is the cold eye: power-buck-2 was signed and its switch node wound
# across the board, its hot loop through vias. A fresh look given only the picture, what the circuit
# is, and the plain question named the hot loop at once. The judge is not the builder and has no
# scope: no facts, no rulings, no verb list. The builder picks the verbs.
COLD_QUESTION = ("Is this good copper for what it is? Answer yes or no and why; if no, the worst thing "
                 "and how it should be instead, and up to two more, worst first.")
COLD_FORM = """Answer in this form:
    copper NAME HASH silk HASH        (the line printed above, copied, with its `look ID` when it has one)
      good: <yes|no>: <why>
      worst: <the worst thing and how it should be instead>   (after a yes: worst: nothing: <what makes it good>)
      worst 2: <the next, and how it should be>                (optional, after a no; worst 3: the same)"""


def describe(board: Path, b, look=None) -> str:
    """One or two sentences of what the circuit is, from its circuit file:
    the plan's first sentence, each block's library description, and the
    chips and coils by what their part lines say they are. For one look of
    the copper: which part of the board it is of, a block's own line and
    its own parts."""
    from .power import circuit_file
    f = circuit_file(board)
    of = ""
    if look is not None and look.kind == "block":
        of = f" This look is of one block of it, {look.name}, {len(look.refs)} parts: its copper, not the board's."
    elif look is not None:
        of = (f" This look is of the {look.what}" + (f", x {look.clips[0][0]:.0f} to {look.clips[0][2]:.0f}, y {look.clips[0][1]:.0f} to {look.clips[0][3]:.0f}" if look.id != BETWEEN else "")
              + ": how the blocks are joined, the pours, and what crosses what. The copper inside one block is that block's look.")
    if f is None or not f.exists():
        return "What it is: no circuit file found beside the board." + of
    text = f.read_text(encoding="utf-8", errors="replace")
    plan = " ".join(l[5:].strip() for l in text.splitlines() if l.startswith("plan "))
    first = re.split(r"(?<=[.!?])\s", plan, maxsplit=1)[0].strip() if plan else ""
    blocks = []
    for m in re.finditer(r"^#\s*-+\s*([^:\n]+):[^;\n]*;\s*([^\n]+)$", text, re.M):
        if look is None or look.kind != "block" or m.group(1).strip() == look.name:
            blocks.append(f"{m.group(1).strip()}, {m.group(2).strip().rstrip('.')}")
    parts = []
    for m in re.finditer(r"^part\s+((?:U|Q|L|D|F|Y|K|T)\d+)\b[^#\n]*#\s*([^\n]+)$", text, re.M):
        if look is None or (look.kind == "block" and m.group(1) in look.refs):
            parts.append(f"{m.group(1)} {m.group(2).split(',')[0].split(':')[0].strip()}")
    out = "What it is: " + (first or f"the board {board.stem}") + ("" if first.endswith(".") else ".") + of
    if blocks:
        out += (" Its blocks: " if look is None or look.kind != "block" else " The block: ") + "; ".join(blocks) + "."
    if parts and (look is None or look.kind == "block"):
        out += " The parts that set its copper: " + "; ".join(parts) + "."
    return out


def routed_length(b, a: str, z: str) -> float | None:
    """The length of copper between pads `a` and `z` (REF.PIN) along their
    net's tracks and vias, the shortest way; None when no track joins them
    (a pour may)."""
    import heapq
    import math
    pads = {f"{c.ref}.{p.number}": p for c in b.components for p in c.pads}
    if a not in pads or z not in pads or pads[a].net != pads[z].net:
        return None
    net = pads[a].net
    segs, vias = [], set()
    for t in b.traces:
        if t.net != net:
            continue
        for (ax, ay, la, w, _s), (bx, by, *_r) in zip(t.points, t.points[1:]):
            if math.dist((ax, ay), (bx, by)) < 1e-6:
                vias.add((round(ax, 3), round(ay, 3)))
            else:
                segs.append(((ax, ay), (bx, by), la, w))
        if len(t.points) == 1:
            vias.add((round(t.points[0][0], 3), round(t.points[0][1], 3)))
    if not segs:
        return None
    # each segment cut at every other segment's end that lies on it: a T joins there
    ends = [(e, la) for s0, s1, la, _w in segs for e in (s0, s1)]
    graph: dict = {}

    def edge(u, v, d):
        graph.setdefault(u, []).append((v, d)); graph.setdefault(v, []).append((u, d))
    key = lambda pt, la: (round(pt[0], 3), round(pt[1], 3), la)
    for s0, s1, la, w in segs:
        L2 = (s1[0] - s0[0]) ** 2 + (s1[1] - s0[1]) ** 2
        cuts = [0.0, 1.0]
        for e, le in ends:
            if le != la:
                continue
            t_ = ((e[0] - s0[0]) * (s1[0] - s0[0]) + (e[1] - s0[1]) * (s1[1] - s0[1])) / L2
            if 1e-6 < t_ < 1 - 1e-6 and math.dist(e, (s0[0] + t_ * (s1[0] - s0[0]), s0[1] + t_ * (s1[1] - s0[1]))) <= w / 2:
                cuts.append(t_)
        cuts.sort()
        pts = [(s0[0] + t_ * (s1[0] - s0[0]), s0[1] + t_ * (s1[1] - s0[1])) for t_ in cuts]
        for p_, q_ in zip(pts, pts[1:]):
            edge(key(p_, la), key(q_, la), math.dist(p_, q_))
    for x, y in vias:
        for la in {k[2] for k in graph}:
            edge(("via", x, y), (x, y, la), 0.0)
    # every pad of the net is a junction: two runs meeting a pad at different points are joined through it
    points = [k for k in graph if k[0] not in ("via", "pad")]
    for name, p in pads.items():
        if p.net != net:
            continue
        r = max(p.style.width, p.style.height) / 2
        lays = None if p.side == "Both" else ({0} if p.side == "Top" else {1})
        for k in points:
            if (lays is None or k[2] in lays) and math.dist((k[0], k[1]), (p.x, p.y)) <= r + 1e-3:
                edge(("pad", name), k, math.dist((k[0], k[1]), (p.x, p.y)))
    goal, seen, heap, n = ("pad", z), set(), [(0.0, 0, ("pad", a))], 0
    while heap:
        d, _n, u = heapq.heappop(heap)
        if u == goal:
            return d
        if u in seen:
            continue
        seen.add(u)
        for v, w in graph.get(u, []):
            if v not in seen:
                n += 1
                heapq.heappush(heap, (d + w, n, v))       # the count breaks a tie: a via's key and a point's do not compare
    return None


def routed_table(b, lines: list[list[str]]) -> str:
    """Each `near` pair as routed against straight, mm, the worst ratio first."""
    rows = []
    from .house import GROUND
    net_of = {f"{c.ref}.{p.number}": b.nets.get(p.net, "") for c in b.components for p in c.pads}
    for d, i, j, _line in near_pairs(b, lines):
        if net_of.get(i) != net_of.get(j) or GROUND.match(net_of.get(i) or ""):
            continue                             # a cap's two nets, or ground: the line is placement, the pour joins it
        r = routed_length(b, i, j)
        rows.append((r / d if r is not None and d > 0.05 else (float("inf") if r is None else 1.0), d, r, i, j))
    if not rows:
        return "    near pairs: no `near` lines in the circuit file"
    out = [f"    near pairs, the circuit's own (parts meant to sit together), routed copper against the straight line, worst first:"]
    for ratio, d, r, i, j in sorted(rows, key=lambda e: -e[0]):
        out.append(f"    {i:>8} - {j:<8} straight {d:5.2f}  routed " + (f"{r:5.2f}  x{ratio:.1f}" if r is not None else "  --   no track (a pour, or not joined)"))
    return "\n".join(out)


def stackup(board: Path) -> str:
    """A board of more than two copper layers, said in one line: each layer and the nets poured on it,
    read from the board file. Empty for a 2-layer board. A fact of the board, not the builder's story."""
    from .house import copper_layers
    n = copper_layers(board)
    if n <= 2:
        return ""
    text = board.read_text(encoding="utf-8", errors="replace")
    pours: dict = {}
    for m in re.finditer(r"\(zone\b(.{0,600}?)\(hatch\b", text, re.S):
        head = m.group(1)
        net = re.search(r'\(net_name\s+"([^"]*)"\)', head) or re.search(r'\(net\s+"([^"]*)"\)', head)
        lays = re.search(r'\(layers?\s+((?:"[^"]+"\s*)+)\)', head)
        if net and lays and net.group(1):
            for lay in re.findall(r'"([^"]+)"', lays.group(1)):
                pours.setdefault(lay, []).append(net.group(1))
    names = [("F.Cu", "top")] + [(f"In{i}.Cu", f"inner layer {i}") for i in range(1, n - 1)] + [("B.Cu", "bottom")]
    said = "; ".join(f"{word}: " + (("poured " + ", ".join(dict.fromkeys(pours[lay]))) if pours.get(lay) else "no pour")
                     for lay, word in names)
    count = {4: "four", 6: "six", 8: "eight"}.get(n, str(n))
    return (f"    The stackup: {count} copper layers, top to bottom: {said}. A pour on an inner layer is a plane "
            "under everything above and below it; a via reaches it.\n")


def cold_packet(board: Path, b, png: Path, others: list[tuple[Path, str]], near: list[list[str]], stack: str = "") -> str:
    """The copper look's packet: what the circuit is, the pictures, the near
    pairs as routed, the plain question. Nothing of the builder's."""
    # the round alone: the last answer and what changed since are the builder's story, not the cold eye's
    rn = int(parse(review_path(board), "copper").get("round", "0") or 0) + 1
    return (f"{describe(board, b)}\n\n{png}   copper {board.stem} {copper_hash(b)} silk {silk_hash(board)}  round {rn}\n"
            + "".join(f"    {p}   {cap}\n" for p, cap in others)
            + "    The pictures: the first, and each crop marked top and bottom, is the board plain: top pads light red under solid "
              "red top tracks, the bottom's copper pale blue beneath, a grey ring a via, the silk in black, thin grey lines the "
              "connections still open; no pours in it. Each picture marked alone is that one layer with its pours as filled: a "
              "tinted fill, hatched and edged when its net is not ground, its net named; the other side's pads grey. The crops are "
              "at 60 px/mm, the scale a person judges copper at, with mm ticks (+y up).\n"
            + stack
            + routed_table(b, near)
            # each net's vias by position: a track corner read as a second via at 60 px/mm (svf run 5, row 27)
            + "".join(f"\n    {line}" for line in via_lines(b)) + f"\n\n{COLD_QUESTION}\n\n{COLD_FORM}")


def via_lines(b) -> list[str]:
    """Each net's vias at their centres, board frame: the count to check a picture against. svf run 5,
    row 27: the layout agent read a track corner by U1.11 as a second GND via and named a loop the
    board did not have."""
    at: dict = {}
    for t in b.traces:
        if len(t.points) >= 2 and (t.points[0][0], t.points[0][1]) == (t.points[-1][0], t.points[-1][1]):
            at.setdefault(_net(b, t.net), set()).add((round(t.points[0][0], 2), round(t.points[0][1], 2)))
    return [f"vias {net}: {len(pts)} at " + " ".join(f"({x:g}, {y:g})" for x, y in sorted(pts))
            for net, pts in sorted(at.items(), key=lambda kv: (-len(kv[1]), kv[0]))]


def plain(line: str) -> str:
    """A report line with the markdown taken off: bold, a bullet or heading
    mark, backticks round the line. The svf's copper round 2 came
    back as `**copper svf ...**` and the round was lost to the parse."""
    s = line.strip().replace("**", "")
    s = re.sub(r"^(?:[-*>]\s+|#+\s*)", "", s).strip()
    return s.strip("`").strip()


# an unlabelled line after the verdict that reads as the second answer: a
# closing word or a command (svf run 3, row 34: `nothing: ...` with no `fix first:`)
SECOND = re.compile(r"^(?:nothing|none|no\b|pcb\s|put\s|move\s|rot\s|side\s|lock\s)", re.I)


def _label(s: str, key: str) -> str | None:
    """The answer after `key:` when the line opens with that label, in any
    case and with - or _ for the space ("Fix-first:"); else None."""
    m = re.match(r"^([A-Za-z][A-Za-z _-]*?)\s*:\s*(.*)$", s)
    if m and re.sub(r"[\s_-]+", " ", m.group(1)).strip().lower() == key:
        return m.group(2).strip().strip("`").strip()
    return None


def _extra(s: str, kind: str) -> tuple[int, str] | None:
    """(N, the answer) for a `move N:` line (the copper look's `worst N:`), N from 2; else None.
    `Move #2`, `move-2` and `fix 2` read the same."""
    m = re.match(r"^([A-Za-z][A-Za-z _-]*?)\s*#?\s*([2-9])\s*:\s*(.*)$", s)
    if not m:
        return None
    word = re.sub(r"[\s_-]+", " ", m.group(1)).strip().lower()
    if word not in (EXTRA[kind], KEYS[kind][1], "fix") or (word == "fix" and kind != "copper"):
        return None
    return int(m.group(2)), m.group(3).strip().strip("`").strip()


def parse_report(text: str, kind: str = "board") -> dict:
    """The layout agent's report for one kind: {name, hash, silk, verdict, first}; no hash without the entry line.
    The labels are read as plain words in the packet's order: the verdict's
    line, then the first's, so a second line with no label that is a
    closing word or a command is the first."""
    vk, fk = KEYS[kind]
    ov, of = LEGACY.get(kind, (vk, fk))
    got: dict = {}
    rest: list[str] = []
    for raw in (text or "").splitlines():
        s = plain(raw)
        m = ENTRY.match(s)
        if m and m.group(1) == kind:
            got["name"], got["hash"], got["silk"], got["look"] = m.group(2), m.group(3), m.group(4), m.group(5) or ""
        elif (v := _label(s, vk) if _label(s, vk) is not None else _label(s, ov)) is not None:
            got["verdict"] = v
        elif (f := _label(s, fk) if _label(s, fk) is not None else _label(s, of)) is not None:
            got["first"] = f
        elif (x := _extra(s, kind)) is not None:
            got.setdefault("more", []).append(x)
        elif kind == "copper" and "hash" in got and "verdict" not in got and re.match(r"^(yes|no)\b", s, re.I):
            got["verdict"] = s                                   # the plain answer: "No. The hot loop ..."
        elif (r := re.match(r"^ruling\s*(\d+)\s*:\s*(.*)$", s, re.I)):
            got.setdefault("rulings", {})[int(r.group(1))] = r.group(2).strip().strip("`").strip()
        elif "verdict" in got and "first" not in got and SECOND.match(s):
            got["first"] = s.strip("`").strip()
        elif kind == "copper" and "verdict" in got and "first" not in got and s:
            rest.append(s)
    if got.get("more"):
        got["more"] = [v for _n, v in sorted(got["more"], key=lambda x: x[0]) if v]
    if kind == "copper" and "verdict" in got and "first" not in got:
        # a plain paragraph: a no's worst thing is what follows it; a yes stands on its own reason
        got["first"] = " ".join(rest) if rest and not YES.match(got["verdict"]) else (
            "nothing: " + re.sub(r"^yes\b\W*", "", got["verdict"], flags=re.I) if YES.match(got["verdict"]) else "")
        if not got["first"]:
            del got["first"]
    return got


# a strip and the same net routed again on the same placement, filed as the fix (relay-2ch, 10/22)
EXAMPLE_FIX = re.compile(r"^pcb strip \S+ --net \S+ then pcb (?:astar|reroute) \S+(?: \S+| --nets \S+)?\s*$", re.I)
PLACEHOLDER = re.compile(r"\b(?:BOARD|NET|REF|X,Y)\b")


def defect(got: dict, kind: str = "board", rulings=()) -> str | None:
    """Why an answer that is no question still cannot be filed: a no with
    nothing to move, a ruling left unanswered. A move names the part and where
    it goes; a verb line is welcome, not required (the agent
    says what is wrong, the builder picks the verb)."""
    vk, fk = KEYS[kind]
    verdict, first = got.get("verdict", ""), got.get("first", "")
    out = []
    if verdict and first and not YES.match(verdict) and CLOSED.match(first):
        out.append(f"`{vk}: no` with `{fk}: nothing` is not an answer: a no names one to three "
                   + ("moves, worst first, each the part and where it goes (C3 up 2 mm onto U1's pin, or move C3 0 -2)" if kind == "board"
                      else "worst things, worst first, each with how it should be instead, in words") + "; with no move you are sure of, sign and say what stands and why")
    if kind == "copper" and first and not CLOSED.match(first) and (EXAMPLE_FIX.match(first) or PLACEHOLDER.search(first)):
        out.append(f"`{fk}` is a re-route or a form's blank, not a fix ({first!r}): name the change for the run you saw, "
                   "a part moved or the run's shape, in a pcb verb line of your own; a re-route on the same placement is no fix")
    for i, _r in enumerate(rulings, 1):
        if not ANSWERED.match((got.get("rulings") or {}).get(i, "")):
            out.append(f"ruling {i} is not answered: `ruling {i}: yes|no: <the reason>`")
    return "; ".join(out) or None


def unplaceable(b, first: str) -> str | None:
    """Why `pcb put` would refuse the placement move, or None: the same
    check the report runs before it prints a put line (cli.put_lands_on and
    the outline). power-buck: "put C2 34 -23.5 90" landed on U1;
    relay-2ch named a `pcb move`, the routed board's verb, for a placement
    step. A move in words, which put cannot read, is not checked."""
    import copy
    import math
    m = (first or "").strip().strip("`").strip()
    if re.match(r"^pcb\s+move\s", m):
        return "pcb move shoves copper on a routed board; a placement move is a put line (put REF X Y DEG, move REF DX DY, rot REF DEG)"
    m = re.sub(r"^pcb\s+put\s+\S+\s+", "", m).strip().strip("'\"")
    if not re.match(r"^(?:put|move|rot)\s", m) or not hasattr(b, "patterns"):
        return None
    from . import edit
    from .cli import _overlap_pairs, put_lands_on
    from .route import extent
    from .tuck import _in_outline, _place
    try:
        cmds = edit.parse(m)
    except SystemExit:
        return None
    parts = {c.ref: c for c in b.components}
    now = dict(parts)
    for cmd in cmds:
        c = now.get(cmd[1])
        if c is None:
            continue                                         # a block by name: put expands it; not checked here
        deg = round(math.degrees(c.angle)) % 360
        if cmd[0] == "put":
            now[c.ref] = _place(c, cmd[2], cmd[3], cmd[4] if cmd[4] is not None else deg)
        elif cmd[0] == "move":
            now[c.ref] = _place(c, c.x + cmd[2], c.y + cmd[3], deg)
        elif cmd[0] == "rot":
            now[c.ref] = _place(c, c.x, c.y, cmd[2])
    moved = {r for r in now if now[r] is not parts[r]}
    if not moved:
        return None
    for r in sorted(moved):
        # a part over the edge already (a connector's lip) is not held against a move
        if not _in_outline(b, extent(now[r])) and _in_outline(b, extent(parts[r])):
            return f"{r} lands past the board edge"
    after = copy.copy(b)
    after.components = [now.get(c.ref, c) for c in b.components]
    on = put_lands_on(after, moved, _overlap_pairs(b), among=True)
    return ("lands " + "; ".join(f"{a_} on {b_}" if a_ in moved else f"{b_} on {a_}" for a_, b_ in on)) if on else None


def question(text: str, kind: str = "board", rulings=(), b=None) -> dict:
    """The report's entry when the layout agent must be asked again: its
    first is a question, the answer has a defect, or put would refuse the
    move it names; else {}."""
    got = parse_report(text, kind)
    bad_move = kind == "board" and b is not None and unplaceable(b, got.get("first", ""))
    return got if asks(got.get("first", ""), kind) or defect(got, kind, rulings) or bad_move else {}


def reask(got: dict, kind: str = "board", rulings=(), b=None) -> str:
    """What the layout agent is told, once, when its move was a question or its answer cannot be filed."""
    vk, fk = KEYS[kind]
    form = (f"Answer again in the same format (the `{kind} NAME HASH` line as printed, {vk}, {fk}"
            + (", and a `ruling N: yes|no: <the reason>` line for each ruling" if rulings else "") + ").")
    if asks(got.get("first", ""), kind):
        return "\n".join(["Your answer put a question where the move goes:", f"  {fk}: {got.get('first', '')}", "",
                          f"The rule: {RULE}. {form}"])
    d = defect(got, kind, rulings)
    if not d and kind == "board" and b is not None and (why := unplaceable(b, got.get("first", ""))):
        return "\n".join([f"pcb put refuses your move ({got.get('first', '')}): {why}.", "",
                          f"Name a spot put takes, the part and where it goes, read off the picture's mm ticks; "
                          f"or sign and say what stands. {form}"])
    return "\n".join(["Your answer cannot be filed:", f"  {d}", "",
                      f"The rule: {RULE}; a no names that move. {form}"])


def file_answers(board: Path, b, text: str, by_drafter: bool, kind: str = "board", again: str | None = None,
                 rulings=()) -> tuple[bool, str]:
    """(filed, message). Refused: no entry, another hash, a missing answer, a
    closing answer not from the drafter, a question from the shell; for
    copper, an unsigned placement and a fix that is not a pcb verb line. The
    other kind's entry is kept. A question from the layout agent files the
    entry open with the STALL note and no move; `again` is its answer after
    the second ask's answer, and replaces the first report's."""
    vk, fk = KEYS[kind]
    what = "placement" if kind == "board" else "copper"
    flag = " --copper" if kind == "copper" else ""
    if kind == "copper":
        no = copper_refused(board, b)
        if no:
            return False, no
    got = parse_report(text, kind)
    q1 = got.get("first", "") if asks(got.get("first", ""), kind) else ""
    d1 = None if q1 else defect(got, kind, rulings)
    u1 = unplaceable(b, got.get("first", "")) if kind == "board" and not (q1 or d1) else None
    if again is not None and (q1 or d1 or u1):
        second = parse_report(again, kind)
        if second.get("hash"):
            got = second
    look = None
    if kind == "copper" and (looks := by_look(board, b)):
        # the copper is looked at by block: the report's entry line names its look
        look = next((l for l in looks if l.id == got.get("look")), None)
        if look is None:
            return False, (f"no `copper {board.stem} HASH silk HASH look ID` line in the report for a look of this board "
                           f"({', '.join(l.id for l in looks)}); each look's packet prints its line (pcb review {board} --copper --look ID), copy that line")
        what, flag = look.what, f"{flag} --look {look.id}"
    elif got.get("look"):
        return False, f"the report is for a look ({got['look']}) and this board's {what} is one look; pcb review {board}{flag} prints its line"
    h = look.hash if look else HASH[kind](b)
    if "hash" not in got:
        return False, f"no `{kind} {board.stem} {h}` line in the report; the packet prints it, copy that line"
    if got["hash"] != h and not (look and got["hash"] == look.was):      # a packet printed before a via went with its track: this copper
        return False, f"the {what} changed since the look (the report is for {got['hash']}, it is {h}); pcb review {board}{flag} again"
    sk = silk_hash(board) if kind == "copper" else ""     # recorded with the entry; a silk change never refuses or stales
    if not got.get("verdict") or not got.get("first"):
        want = vk if not got.get("verdict") else fk
        return False, (f"both answers are wanted; got {vk}={got.get('verdict')!r}, {fk}={got.get('first')!r}: "
                       f"the line `{want}: ...` was not found, the {'first' if want == vk else 'second'} line under the `{kind} NAME HASH` line")
    first, note = got["first"], ""
    if asks(first, kind):
        if not by_drafter:
            return False, f"a question is not a move ({first!r}); {RULE}"
        note = f"{STALL} (asked: {q1 or first}" + (f"; asked again: {first}" if again is not None and q1 else "") + ")"
        first = ""
    else:
        if (d := defect(got, kind, rulings)):
            # not filed: a no with nothing, a ruling unanswered
            return False, ("not filed (asked twice): " if again is not None and (q1 or d1) else "not filed: ") + d
        if q1:
            note = f"re-asked once; the first answer asked: {q1}"
        elif d1 and again is not None:
            note = f"re-asked once; the first answer: {d1}"
        elif u1 and again is not None:
            note = f"re-asked once; put refused the first move: {u1}"
        if kind == "board" and (why := unplaceable(b, first)):
            # filed, a no, its move marked: the builder finds the spot with pcb where
            ref = (re.findall(r"\b(?:put|move|rot)\s+([A-Z]+\d+)", first) or ["REF"])[0]
            got["verdict"] = re.sub(r"^yes\b\s*[:,-]?\s*", "no: ", got["verdict"], flags=re.I)
            first = f"{first}  [UNPLACEABLE, put refuses it: {why}; pcb where {board} {ref} finds a spot]"
    closed = bool(CLOSED.match(first))
    if closed and not by_drafter:
        return False, (f"`{fk}: nothing` signs the {what} off, and only the layout agent signs, through the sch MCP's "
                       f"a look; apply the {'move' if kind == 'board' else 'fix'}, then look again")
    more, left = _more(board, b, kind, got.get("more") or [], first)
    note = "; ".join(x for x in (note, *left) if x)
    p = review_path(board)
    blocks = _blocks(p)
    lid = look.id if look else ""
    if look:
        # a look of a block that is no longer on the board is no entry of this copper
        ids = {_key("copper", l.id) for l in looks}
        blocks = {k: v for k, v in blocks.items() if not k.startswith("copper ") or k in ids}
    rn = int(parse(p, kind, lid).get("round", "0") or 0) + 1
    key = _key(kind, lid)
    blocks[key] = [f"{kind} {board.stem} {h}" + (f" silk {sk}" if sk else "") + (f" look {lid}" if lid else ""), f"  {vk}: {got['verdict']}", f"  {fk}: {first}".rstrip(),
                   *[f"  {EXTRA[kind]} {i}: {m}" for i, m in enumerate(more, 2)],
                   f"  looked by: {'the layout look' if by_drafter else 'a report filed from the shell'}", f"  round: {rn}"]
    for i, r in enumerate(rulings, 1):
        blocks[key].append(f"  ruling {i}: {r}  ->  {(got.get('rulings') or {}).get(i, '')}")
    if note:
        blocks[key].append(f"  note: {note}")
    _write(p, blocks)
    _remember(board, b, kind, look)
    said = "; ".join(labelled([first, *more], kind)) if more else (first or note)
    return True, f"filed: {what} {board.stem}, round {rn} filed for {h}: {said}"


def _more(board: Path, b, kind: str, more: list[str], first: str) -> tuple[list[str], list[str]]:
    """(the moves after the first that are filed, a note for each one that is not). Only a no carries
    them, at most MAX_MOVES in all; a closing word, a question or the copper form's example is no
    move and is left out, and a placement move put would refuse is filed marked, as the first is.
    The first alone is re-asked (`question`): the rest are the agent's surer-than-not extras."""
    if not first or CLOSED.match(first) or not more:
        return [], []
    out, left = [], []
    for i, m in enumerate(more, 2):
        label = f"{EXTRA[kind]} {i}"
        if len(out) >= MAX_MOVES - 1:
            left.append(f"{label} not filed: at most {MAX_MOVES} moves a round")
        elif CLOSED.match(m) or asks(m, kind):
            left.append(f"{label} not filed: {'a question is not a move' if asks(m, kind) else 'nothing is not a move'} ({m})")
        elif kind == "copper" and (EXAMPLE_FIX.match(m) or PLACEHOLDER.search(m)):
            left.append(f"{label} not filed: the form's example, not a fix ({m})")
        elif kind == "board" and (why := unplaceable(b, m)):
            ref = (re.findall(r"\b(?:put|move|rot)\s+([A-Z]+\d+)", m) or ["REF"])[0]
            out.append(f"{m}  [UNPLACEABLE, put refuses it: {why}; pcb where {board} {ref} finds a spot]")
        else:
            out.append(m)
    return out, left
