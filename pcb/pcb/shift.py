# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A part moved on a routed board with its copper, or named nets laid again,
by astar's own verb for it (`astar move`): one call.

    pcb shift BOARD --part R5[,C3] --by DX,DY            those parts slid as one, mm
    pcb shift BOARD --part R5[,C3] --to X,Y[,DEG]        the first to X, Y (and to DEG), the others keeping their places against it
    pcb shift BOARD --part R5 --turn DEG [--about X,Y]   turned about the middle of their places, or about X, Y; with --by, slid too
    pcb shift BOARD --again NET[,REF.PIN ...]            no part moved: those nets, or the copper at that pad, laid again
    pcb shift BOARD --part R5 --by 0.5,0 --again NET     a move, and a net laid again with it
    pcb shift BOARD ... -- --route-on 'CLK*=B.Cu'        astar route's own flags after `--`

What comes up and what is laid is astar's to say (`astar` alone prints the
move's rules): the least that closes the move, of its three lifts. First
the copper at the moved pads alone, each net cut there joined again from
what stands of it; where that leaves a pad open, more, and the nets the
move unsettles are laid again whole. A net that stands gives way where a
net is laid through it, and the rounds can lift more; a net nothing
presses is written back as it was. astar's lines say what came up. This
verb gives astar the board, the move and the route's flags, prints astar's
lines as they are, and judges the window the move changed.

Places and distances are pcb's: mm in the board frame, Y up, degrees
counter-clockwise, as pcb put, pcb look and pcb where have them. astar
counts Y down, as the board file does: the verb gives it DX,-DY and X,-Y,
the degrees as they are, and its first line is the `astar move` it runs.
The places in astar's own lines are the file's: (x, y) there is (x, -y)
here.

astar's flags: the ones after `--` (a bare `--`: none), else the ones the
last `pcb astar` of this board carried (--tracks, --route-on, --drops,
--skip; kept in build/pcb/NAME.astar-findings.json), said in the first
lines; with neither, none. Where the flags after `--` are not the carried
ones, a line names each carried flag the move goes without (a closed
layer, a rail routed as a track: the move is then routed by other rules
than the route was). A findings file that is there and is not that record
(cut short, not JSON) is said: with `--` the move goes on with the flags
typed, and no line can name a carried one; with no `--` the move is
refused, since the rules the route had are not known. The move's own
flags are refused among them:
`astar move` reads --part, --to, --by, --turn, --about, --reach, --again
and --laid-first as the move's wherever they stand, so a route's `--turn
MM` cannot go with a move. With them go the circuit file's taps and pairs
as `pcb astar` states them to its route (--taps, --bypass, --near), read on
the board as it stands before the move.

In order: `astar move` writes the moved board to a scratch file of this
run's own in build/pcb. Where it closes the move (exit 0, or 5: every net
joined, and a line of astar's own for what KiCad will find on the board
that astar left as it came, such as copper in an area that keeps its net
out, `astar: IN AN AREA:`), the board as it was is kept as
build/pcb/NAME.before-shift.kicad_pcb (beside the board, for a board in a
run folder) and the board astar wrote takes its place, by a rename in the
board's own folder. Where the board astar wrote is the board as it was,
byte for byte, nothing is kept and nothing replaced. A board that is no
longer the bytes astar was given (another run of this verb on it, KiCad
saving it) is left as it stands, nothing kept and nothing replaced: this
verb's refusal, and astar's board is of a board that is gone. The kept
copy is the undo of the last call that changed the board: a call astar
refuses leaves it as it is, and `pcb keep BOARD NAME` holds a state across
several calls. Then the result:

    astar's lines, as they are
    a row per net whose copper changed: joined or its open connections (KiCad's DRC), track length, vias, before and after
    the window judged, its DRC errors before and after; each new finding in full
    the pcb look line that draws the window (--look draws it in this run)
    next: and undo:

The window is the box of the copper that changed and of the moved parts,
where they stood and where they stand, 3 mm wider each side. The judgement
is pcb reroute's: KiCad's DRC on the board cut to that window, its pours
refilled inside it, run on the board before and on the board after, each
track's every error counted; a net whose copper changed is followed out of
the window along its copper. The board outside the window is not judged,
and the board's own pours are not refilled: `pcb drc BOARD` does both, on
the whole board. A moved part's label goes with it and is not judged
here: after the last move `pcb silk BOARD --crowded` names each label on
a pad, on other silk or text, or at the edge, and sets those clear (the
whole board's label pass, run once). The next: line names that call after
a move that changed copper and left the window nothing it did not have.

astar's whole say is build/pcb/NAME.shift.log, the command its first line;
the result as data build/pcb/NAME.shift.json, written by every call that
runs astar (one astar refuses: its exit, `written` false, no nets; a board
that changed under the run: `refused`) and removed by a call this verb
refuses before astar runs; with --look the picture build/pcb/NAME.shift.svg
(and .png). A call that fails once the board is replaced (the judge, a
load) still prints the undo line and writes the result with what is known:
`kept`, `failed`, and `exit` null where none was reached.

Exit: 0 astar closed the move and the board is the one it wrote, with no
DRC error and no open connection the window did not have; 5 the same, with
one, or where astar's own exit is 5: its line says what stays on the
board, and where it names the call that lays a net again the next: line
gives that call as this verb's. Where KiCad's DRC did not run, 0 says that
astar closed the move and no more, and a line says so. Where astar does
not close the move the board is as it was and the exit is astar's: 1 a pad
left open, or a part set on another's pads or too near copper that stays;
4 astar's own check faults the copper laid; 2 the board or a flag could
not be read; any other exit of astar's is passed on as it is, but its 0 or
5 with no board written, which is 2: this verb's 0 and 5 say that the move
is closed and the board is astar's. This verb's own refusals exit 1 with
their line, the board that changed under the run among them.
"""
from __future__ import annotations

import filecmp
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


MOVES = ("--part", "--to", "--by", "--turn", "--about", "--reach", "--again", "--laid-first")   # astar move's own flags
SWITCHES = ("--laid-first",)                                                                     # those that take no value
PLACES = ("--to", "--by", "--about", "--at", "--through")                                        # a value in a frame: turned for astar


@dataclass(frozen=True)
class Verb:
    """A verb of astar's that writes a changed board of a routed one, as pcb runs it: `run` gives astar
    the board, the call and the route's flags, takes the board it wrote, keeps the one before and judges
    the window. pcb shift is SHIFT below; pcb scoot, free and guide are pcb.scoot's."""
    name: str                                     # pcb's verb: the kept copy and the by-products carry it
    astar: str                                    # astar's verb
    what: str                                     # what a call of it is, in the lines printed
    flags: tuple[str, ...]                        # astar's flags that are the call's own, not the route's
    args: Callable[..., list[str]]                # the parsed call to those flags, places in the file's frame
    parts: Callable[..., list[str]]               # the parts it moves
    usage: str                                    # the call in a few words, for the next: line
    nets: str                                     # why --nets and --except are not its to take
    instead: str                                  # the next: line's advice where the window came out worse
    takes: tuple[str, ...] | None = None          # the route flags astar's verb takes; None: all, the circuit file's pairs with them
    refused: Callable[..., str] | None = None     # (call, board word, astar's lines) to a next: line where astar wrote nothing


def joined(argv: list[str], flags: tuple[str, ...] = MOVES) -> list[str]:
    """This verb's words with each value joined to its flag (`--by -0.6,0` as `--by=-0.6,0`): a place
    left of the origin, a turn clockwise and a net named for a negative rail begin with `-`, and a
    parser takes such a word for a flag. A flag of this verb's own in a value's place is left
    apart, for the parser to refuse."""
    own = {*flags, "--look", "-h", "--help"}
    out, i = [], 0
    while i < len(argv):
        if argv[i] in flags and argv[i] not in SWITCHES and i + 1 < len(argv) and argv[i + 1] not in own:
            out.append(f"{argv[i]}={argv[i + 1]}")
            i += 2
        else:
            out.append(argv[i])
            i += 1
    return out


def carried_flags(last: Path) -> tuple[list[str], str]:
    """The route flags the last pcb astar of a board carried (its findings file's `flags`), and, where
    the file is there and is not that record, why: no flag is read from it then."""
    if not last.is_file():
        return [], ""
    try:
        flags = json.loads(last.read_text()).get("flags") or []
        if not isinstance(flags, list) or not all(isinstance(x, str) for x in flags):
            raise TypeError("its flags are not a list of words")
    except (OSError, ValueError, AttributeError, TypeError) as e:
        return [], f"{type(e).__name__}: {e}"
    return list(flags), ""


def flag_words(flags: list[str]) -> list[tuple[str, ...]]:
    """Route flags as typed, each with the words that are its value: `--tracks A,B` and `--tracks=A,B`
    are the same, a flag alone is itself, and a one-letter flag (`-v`) is a flag where a net named for
    a negative rail (`-5V`) is a value."""
    out: list[list[str]] = []
    for x in flags:
        if x.startswith("--"):
            out.append(x.split("=", 1))
        elif out and not re.fullmatch(r"-[A-Za-z]", x):
            out[-1].append(x)
        else:
            out.append([x])
    return [tuple(g) for g in out]


def words(x) -> list[str]:
    """A flag given several times, or with several names in a value (`R1,R2`), as its names in order."""
    return [r for w in (x or []) for r in w.split(",") if r]


def _turned(text: str) -> str:
    """A number as typed with its sign turned: the digits are the caller's, none is rounded. Zero
    carries no sign; what is no number goes as it is, for astar to refuse."""
    t = text.strip()
    try:
        v = float(t)
    except ValueError:
        return text
    if v == 0:
        return t.lstrip("+-")
    return t[1:] if t.startswith("-") else "-" + t.lstrip("+")


def to_file(value: str) -> str:
    """X,Y[,DEG] or X,Y[@LAYER] of pcb's frame as astar takes it: the second number's sign turned (the
    board file counts Y down), the rest as typed."""
    place, at, layer = value.partition("@")
    f = place.split(",")
    if len(f) >= 2:
        f[1] = _turned(f[1])
    return ",".join(f) + at + layer


def move_args(a) -> list[str]:
    """astar move's own flags for this call, its places in the board file's frame."""
    out: list[str] = []
    parts = words(a.part)
    if parts:
        out += ["--part", ",".join(parts)]
    for flag, v in (("--to", a.to), ("--by", a.by), ("--about", a.about)):
        if v is not None:
            out += [flag, to_file(v)]
    for flag, v in (("--turn", a.turn), ("--reach", a.reach)):
        if v is not None:
            out += [flag, v]
    if a.laid_first:
        out.append("--laid-first")
    again = words(a.again)
    if again:
        out += ["--again", ",".join(again)]
    return out


SHIFT = Verb(name="shift", astar="move", what="move", flags=MOVES, args=move_args, parts=lambda a: words(a.part),
             usage="--part REF --by DX,DY | --again NET",
             nets="a move lays again what it comes to, and --again NET names a net to lay again",
             instead="the part at another place (the undo below, then pcb shift again), or what it now stands against moved the same way")


def route_args(board: Path, flags: list[str], usage: str, b=None) -> list[str]:
    """astar route's flags for a move of this board: FLAGS, then the circuit file's taps and pairs as
    pcb astar states them to its route (astar.taps_flag, astar.wanted, astar.pair_flags). A caller's
    own --near is astar's as given, and no pair is added to it."""
    from . import astar
    args = astar.taps_flag(board, list(flags), usage)
    if astar._flag(args, "--near") is None and "--near" in usage:
        pairs, _apart = astar.wanted(board, args)
        args, _stated = astar.pair_flags(board, args, usage, pairs, None, b)
    return args


def changed(b0, b1) -> tuple[list[str], list[tuple[float, float]]]:
    """What differs between two states of a board's copper: the nets with a track or via in one and
    not in the other (by name, sorted), and the ends of those pieces."""
    def pieces(b) -> dict:
        out: dict = {}
        for t in b.traces:
            k = (b.nets.get(t.net, ""), tuple((round(q[0], 4), round(q[1], 4), q[2], round(q[3], 4)) for q in t.points))
            out[k] = out.get(k, 0) + 1
        return out
    p0, p1 = pieces(b0), pieces(b1)
    diff = [k for k in p0.keys() | p1.keys() if p0.get(k, 0) != p1.get(k, 0)]
    return sorted({k[0] for k in diff}), [q[:2] for k in diff for q in k[1]]


def again_calls(lines: list[str]) -> list[list[str]]:
    """The calls astar's move lines name to lay nets again (`astar move --again NET`, or `--again
    NET,NET` for several in one call), each as astar has it and once, in the order astar names them. A
    call whose nets a larger call names is left out: a net is named in one call."""
    calls: list[list[str]] = []
    for line in lines:
        if line.startswith("astar: move:"):
            for m in re.findall(r"astar move --again (\S+)", line):
                nets = [n for n in m.split(",") if n]
                if nets and nets not in calls:
                    calls.append(nets)
    return [c for c in calls if not any(set(c) < set(d) for d in calls)]


def take(moved: Path, board: Path) -> None:
    """The board replaced by the one astar wrote, whole or not at all: copied beside the board under a
    name of this run's own, then renamed onto it, which no reader finds half done. A board that is a
    link is replaced where it points."""
    real = Path(os.path.realpath(board))
    tmp = real.with_name(f".{real.name}.shift-{os.getpid()}")
    try:
        shutil.copyfile(moved, tmp)
        shutil.copymode(real, tmp)
        os.replace(tmp, real)
    finally:
        tmp.unlink(missing_ok=True)


def run(a, keep, work, verb: Verb | None = None) -> int:
    """The call run and judged: pcb shift's, or `verb`'s (pcb scoot, free, guide)."""
    from . import kicad
    late: list = []                      # filled once the board is replaced: what a failure after that still says
    with kicad.sharing():                # the board is loaded as it came and as astar wrote it, and only read
        try:
            return _run(a, keep, work, late, verb or SHIFT)
        except BaseException as e:
            for say in late:
                say(e)
            raise


def _run(a, keep, work, late: list, v: Verb) -> int:
    from . import astar, cli, kicad, reroute
    board: Path = a.file
    if board.suffix.lower() != ".kicad_pcb":
        raise SystemExit(f"{v.name} takes a KiCad board (NAME.kicad_pcb)")
    if not board.is_file():
        raise SystemExit(f"{v.name}: no such board: {board}")
    start = time.time()
    qb = shlex.quote(str(board))                        # the board as a word of a command to paste: a path with a space is one word
    w = work(board)
    out, log = w / f"{board.stem}.{v.name}.json", w / f"{board.stem}.{v.name}.log"
    out.unlink(missing_ok=True)                        # the result as data is this call's: an earlier call's does not stand for it
    exe = astar.binary()
    if not exe:
        raise SystemExit("astar is not installed: clone github.com/shieldyguy/astar-router and run its ./install.sh "
                         "(it puts astar in ~/.local/bin); or name a binary in $ASTAR")
    usage = subprocess.run([exe], capture_output=True, text=True).stderr
    if f"astar {v.astar}" not in usage:
        raise SystemExit(f"{v.name}: {exe} has no {v.astar} verb (`astar` alone lists its verbs): astar-router's ./install.sh installs one that has")
    own = v.args(a)
    parts = v.parts(a)
    last = w / f"{board.stem}.astar-findings.json"
    had, unread = carried_flags(last)
    flags = list(a.args or [])
    carried = False
    if unread and not flags and not getattr(a, "dashed", False):
        raise SystemExit(f"{v.name}: {last} is not the record pcb astar writes ({unread}): the route flags the last pcb astar of this board "
                         f"carried are not known, and the {v.what} is not run without them. The route's flags after `--` (a bare `--`: none) "
                         f"run it; pcb astar writes the file again")
    if unread:
        print(f"{v.name}: {last.name} is not the record pcb astar writes ({unread}): the flags the last pcb astar of this board carried "
              f"are not known, and no line names one this {v.what} goes without")
    if not flags and not getattr(a, "dashed", False):
        flags = list(had) if v.takes is None else [x for g in flag_words(had) if g[0] in v.takes for x in g]
        carried = bool(flags)
    for f in ("-o", "--out", "--plan", "--scene"):
        if f in flags:
            raise SystemExit(f"{v.name}: {f} is this verb's to give: the moved board is BOARD itself")
    for f in ("--nets", "--except"):
        if astar._flag(flags, f) is not None:
            raise SystemExit(f"{v.name}: {f} is a route's: {v.nets}")
    # astar reads the verb's own flags wherever they stand, and the route's come last: a route's --turn MM
    # among a move's would turn the parts by that many degrees
    mine = list(dict.fromkeys(x.split("=", 1)[0] for x in flags if x.split("=", 1)[0] in v.flags))
    if mine:
        rest = astar._without(flags, mine[0]) if mine[0] not in SWITCHES else [x for x in flags if x != mine[0]]
        for f in mine[1:]:
            rest = astar._without(rest, f) if f not in SWITCHES else [x for x in rest if x != f]
        way = f"pcb {v.name} {qb} ... -- {' '.join(shlex.quote(x) for x in rest)}".rstrip()
        it, they = ("it", "it stands") if len(mine) == 1 else ("them", "they stand")
        raise SystemExit(f"{v.name}: {' '.join(mine)} among the route's flags"
                         + (" the last pcb astar of this board carried" if carried else " after `--`")
                         + f": astar {v.astar} reads {it} as the {v.what}'s own wherever {they}"
                         + (" (a route's --turn is a length in mm, the move's the degrees the parts turn by)" if "--turn" in mine else "")
                         + f", so no route flag of that name can go with a {v.what}. The {v.what}'s own flags go before `--`; the route's flags without {it}: "
                         + way + ("" if rest else " (a bare `--`: no route flag)"))
    # (the flags after `--` are the move's, and the last route's are not added: each of those the move goes without is said)
    typed = flag_words(flags)
    without = [x for g in flag_words(had) if g not in typed for x in g]
    handed = hashlib.sha256(board.read_bytes()).digest()        # the board as astar is given it, checked again before it is kept and replaced
    b0 = kicad.load(board)
    args = route_args(board, flags, usage, b0) if v.takes is None else list(flags)
    moved = w / f"{board.stem}.{v.name}-moved-{os.getpid()}.kicad_pcb"       # this run's own: a board of one name stands in many run folders
    cmd = [exe, v.astar, str(board), "-o", str(moved), *own, *args]
    count = lambda f: len([x for x in (astar._flag(args, f) or "").split(",") if x])
    placed = any(x in own for x in PLACES)
    print(f"{v.name}: astar {' '.join(shlex.quote(x) for x in [v.astar, *own])} on {board.name}"
          + (" (astar's frame, the board file's: Y down, so pcb's DY and Y go with their sign turned)" if placed else ""))
    if flags:
        print(f"{v.name}: astar's flags{' as the last pcb astar of this board carried them' if carried else ''}: {' '.join(shlex.quote(x) for x in flags)}")
    if without:
        print(f"{v.name}: the last pcb astar of this board carried flags this {v.what} goes without: {' '.join(shlex.quote(x) for x in without)}")
    stated = [f"{count(f)} {what} ({f})" for f, what in (("--taps", "tap(s)"), ("--bypass", "bypass pair(s)"), ("--near", "near pair(s)")) if f not in flags and count(f)]
    if stated:
        print(f"{v.name}: the circuit file's {', '.join(stated)} go to astar too, as pcb astar states them to its route; "
              f"the whole command is the first line of {log.name}")
    data = {"board": str(board), "exit": None, "astar_exit": None, "written": False, "kept": None, "move": own, "flags": flags, "nets": {},
            "drc": None, "window": None, "picture": None, "seconds": None}

    def result(rc: int) -> int:
        """The result as data, on every way out once astar has run."""
        data.update({"exit": rc, "seconds": round(time.time() - start, 1)})
        out.write_text(json.dumps(data, indent=1) + "\n")
        return rc

    def failed(e: BaseException) -> None:
        """The board is astar's and the call failed after that: the result with what is known, and the
        undo, said whether or not the result could be written."""
        data["failed"] = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
        try:
            result(data["exit"])
        finally:
            print(f"{v.name}: {board.name} is the board astar wrote, and the call failed after that ({data['failed']}); {out}")
            print(f"undo: pcb back {qb} before-{v.name}")

    kept = None
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
        took = time.time() - t0
        text = r.stderr + r.stdout
        log.write_text(" ".join(shlex.quote(x) for x in cmd) + "\n" + text)
        lines = text.splitlines()
        for line in lines:
            if not line.startswith("astar: REFILL"):       # the window is refilled below; the board's own pours are said there
                print(line)
        data["astar_exit"] = r.returncode
        # (astar's exit 5: every net joined and the board written, with a line of astar's own for what KiCad
        # will find on it that astar left as it came. The move is closed, and this verb's exit is 5 with it)
        doubt = r.returncode == 5
        if r.returncode not in (0, 5) or not moved.is_file():
            # (astar writes the board of a move it closes, at exit 0 or 5; a file it left at another exit is no such board.
            # Its 0 or 5 with no board there is not passed on: this verb's 0 and 5 say the board is astar's, so that is 2)
            print(f"{v.name}: {board.name} is as it was: " + ("astar wrote no board" if not moved.is_file() else "the board astar left is not taken")
                  + f" (exit {r.returncode}); {log}")
            if v.refused is not None and (what := v.refused(a, qb, lines)):
                print(f"next: {what}")
            return result(2 if r.returncode in (0, 5) else r.returncode)
        data["written"] = True
        if hashlib.sha256(board.read_bytes()).digest() != handed:
            # (another run of this verb on the board, or KiCad saving it: astar's board is of a board that is gone)
            data["refused"] = "the board changed while astar ran"
            result(1)
            raise SystemExit(f"{v.name}: {board.name} changed while astar ran (another run on it, or KiCad saving it): the board astar wrote is of "
                             f"the board as it was, so nothing is kept and nothing replaced; the {v.what} again is on the board as it stands; {log}")
        same = filecmp.cmp(moved, board, shallow=False)
        if not same:
            kept = keep(board, v.name)                    # the board as it was, kept only now that astar's takes its place
            data["kept"] = str(kept)
            take(moved, board)
            late.append(failed)                            # from here the board is astar's: whatever fails next, the undo is said
    finally:
        for sib in w.glob(f"{glob.escape(moved.stem)}.kicad_*"):
            sib.unlink(missing_ok=True)                    # the scratch board and the project files astar copied beside it
    more = again_calls(lines)
    said = _doubt(board, lines) if doubt else ""       # astar's exit 5 in this verb's words, for the next: line
    if same:
        print(f"{v.name}: the board astar wrote is {board.name} as it was, byte for byte (astar exit {r.returncode}): nothing is replaced and "
              f"no copy is kept; {log}")
        if more or said:
            print("next: " + _first(said, board, more))
        return result(5 if doubt else 0)
    b1 = kicad.load(board)
    nets, pts = changed(b0, b1)
    for ref in parts:
        for b_ in (b0, b1):
            c = b_.component(ref)
            if c is not None:
                x0, y0, x1, y1 = c.bbox()
                pts += [(x0, y0), (x1, y1)]
    if not pts:
        print(f"{v.name}: no part moved and no track or via changed: {board.name} has the copper it came with (astar exit {r.returncode}); {log}")
        if more or said:
            print("next: " + _first(said, board, more))
        print(f"undo: pcb back {qb} before-{v.name}")
        return result(5 if doubt else 0)
    win = (min(q[0] for q in pts) - 3.0, min(q[1] for q in pts) - 3.0, max(q[0] for q in pts) + 3.0, max(q[1] for q in pts) + 3.0)
    wtxt = f"{win[0]:.1f},{win[1]:.1f},{win[2] - win[0]:.1f},{win[3] - win[1]:.1f}"
    # the judge, pcb reroute's: KiCad's DRC on the board cut to the window, the copy kept and the board as
    # astar wrote it, both started and then read. A net whose copper changed is followed out of the window
    cuts = w / f"{board.stem}.{v.name}-judge-{os.getpid()}"
    chains = frozenset(n for n in nets if n)
    t1 = time.time()
    before = None
    try:
        before = reroute.Judge(kept, board, win, cuts / "before", chains)
        try:
            after = reroute.Judge(board, board, win, cuts / "after", chains)
        except BaseException:
            before.end()
            raise
        errs0, opens0, why0 = before.result()
        errs1, opens1, why1 = after.result()
    finally:
        shutil.rmtree(cuts, ignore_errors=True)
    why = why0 or why1
    # (a net --drops names is joined off this board: open here by its flag)
    drops = {n for n in (astar._flag(flags, "--drops") or "").split(",") if n}
    opens0 = {n: k for n, k in opens0.items() if n not in drops}
    opens1 = {n: k for n, k in opens1.items() if n not in drops}
    new = list(errs1)
    for e in errs0:
        if e in new:
            new.remove(e)
    opened = sorted(n for n, k in opens1.items() if k > opens0.get(n, 0))
    m0, m1 = reroute.measure(b0, nets), reroute.measure(b1, nets)
    print(f"{v.name}: {board.name} is the board astar wrote (exit {r.returncode}): {len(nets)} net(s) with a track or via changed; "
          f"{took:.1f} s astar's {v.what}, {time.time() - t1:.1f} s the window's DRC, {time.time() - start:.1f} s in all")
    if nets:
        wd = max([len(n) for n in nets] + [3])
        print(f"  {'net':{wd}}  {'before':33}  after")
        for n in nets:
            print(f"  {n:{wd}}  {reroute._row(m0[n], opens0.get(n, 0), n in drops):33}  {reroute._row(m1[n], opens1.get(n, 0), n in drops)}")
    if why:
        print(f"  KiCad's DRC did not run ({why}): the open counts above are not KiCad's, and the exit "
              + ("is astar's own" if doubt else "says that astar closed the " + v.what + ", no more"))
    else:
        print(f"  judged: the window {wtxt}, KiCad's DRC on the board cut to it with its pours refilled there, each track's every error: {len(errs1)} error(s), "
              f"before: {len(errs0)}" + (f"; {len(new)} error(s) the board did not have:" if new else ""))
        for typ, txt in new:
            print(f"    {typ}: {cli.U.kicad_text(txt)}")
        if opened:
            print(f"    open now and not before: {' '.join(opened)}")
        print(f"  not judged: the board outside the window. The board's own pours are as they were filled before this {v.what}: "
              f"pcb drc {qb} refills them and judges the whole board")
    # the picture: the window judged, the changed nets' open connections as grey lines. Drawn with --look;
    # without it the command that draws it
    if getattr(a, "look", False):
        pic = w / f"{board.stem}.{v.name}.svg"
        shown = reroute.picture(board, b1, win, set(nets), pic, start)
        data["picture"] = str(pic)
        print(f"  picture: {shown}  (the window {wtxt}; another view of it: {cli.look_cmd(board, wtxt)})")
    else:
        print(f"  the picture of the window: {cli.look_cmd(board, wtxt)}  (pcb {v.name} --look draws it in the same run)")
    rc = 5 if doubt or ((new or opened) and not why) else 0
    data.update({"window": wtxt,
                 "nets": {n: {"before": {"mm": round(m0[n]["mm"], 2), "vias": m0[n]["vias"], "open": opens0.get(n, 0)},
                              "after": {"mm": round(m1[n]["mm"], 2), "vias": m1[n]["vias"], "open": opens1.get(n, 0)}} for n in nets},
                 "drc": None if why else {"window": wtxt, "before": {"errors": len(errs0), "open": sum(opens0.values())},
                                          "after": {"errors": len(errs1), "open": sum(opens1.values())},
                                          "new": [{"type": t, "text": x} for t, x in new], "opened": opened}})
    result(rc)
    print(f"  {log}; {out}")
    # astar's own advice, in this verb's words: each call its lines name to lay nets again, as astar has it
    label = _label(board, parts)
    if new or opened:
        print(f"next: {cli.look_cmd(board, wtxt)} draws the window; what the board did not have is the {v.what}'s: {v.instead}" + (f"; {said}" if said else ""))
    elif more or said:
        print("next: " + _first(said, board, more)
              + f"; pcb keep {qb} NAME first holds this state across the calls (each call's undo is of that call alone); "
              f"pcb drc {qb}, the whole board refilled and judged{label}")
    else:
        print(f"next: pcb drc {qb}, the whole board refilled and judged{label}; pcb keep {qb} NAME keeps this state (the undo below is of this call "
              f"alone); another {v.what}: pcb {v.name} {qb} {v.usage}")
    print(f"undo: pcb back {qb} before-{v.name}")
    return rc


def _label(board: Path, parts: list[str]) -> str:
    """The next: line's clause for the labels where parts moved: a label goes with its part, and where
    it lands, and what the part now stands on, is the label pass's to say and to set, by its own test
    (labels.crowded), once the moves are done. Nothing where no part moved."""
    if not parts:
        return ""
    return (f"; after the last move, pcb silk {shlex.quote(str(board))} --crowded names each label on a pad, on other silk or text, or at the edge, "
            f"and sets it clear (a moved part's label goes with it, and the part's pads and silk can land on a neighbour's label)")


def _first(said: str, board: Path, more: list[list[str]]) -> str:
    """The head of a next: line: what astar's exit 5 is for, then the calls its move lines name."""
    return "; ".join(x for x in (said, _again(board, more) if more else "") if x)


def _doubt(board: Path, lines: list[str]) -> str:
    """The next: line's words where astar's exit is 5: a line of astar's says what stays on the board,
    and where one of its lines names the call that lays a net again (`astar move --again NET`, the net
    left to the reader), that call in this verb's form."""
    said = "astar's line above (its exit 5) says what KiCad's DRC will count on the board as it stands"
    if any("astar move --again NET" in line for line in lines):
        said += f"; astar move --again NET there is pcb shift {shlex.quote(str(board))} --again NET here"
    return said


def _again(board: Path, calls: list[list[str]]) -> str:
    """The next: line's words for the calls astar's lines name, each quoted for the shell."""
    said = [shlex.quote(",".join(c)) for c in calls]
    qb = shlex.quote(str(board))
    if len(said) == 1:
        return f"pcb shift {qb} --again {said[0]} lays again what astar's line above names"
    return f"pcb shift {qb} --again X, a call for each X that astar's lines above name: {' '.join(said)}"
