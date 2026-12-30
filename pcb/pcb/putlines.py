# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A block's put lines: the record of placing it, kept in its circuit file, and their replay.

    put U2 [DEG]                            the root (DEG its turn on the block's board, 0 unsaid):
                                            on the block's own board it stands where
                                            it stands; on a host board it is the part the board
                                            placed (stamp's anchor)
    put C3.1 beside U2.1, C3.2 up           every later line is one `pcb put` line as it was
    put C2.1 beside U2.5, C2.2 up           accepted, relative to parts already down, in the
                                            designer's order

    pcb put BOARD --lines                   the circuit file's put lines carried out in order
    pcb stamp BOARD BLOCK --block NAME      a library block with put lines: replayed about the
                                            board's copy of the root, refs mapped as stamp maps them

A circuit-file line is one put line, its commands as typed (`;` between them),
not one command: a line is all or nothing, and a relative command sees every
earlier command of its line (98b36633), so `F1.1 beside J1.B4A9 end; D1.2
against F1.2` replays as it was accepted only as one line. Each replayed line
prints its sentence as `pcb put` prints it; the first refused line stops the
replay, named with its line number, the lines before it written (undo: the
before-copy of the verb).

Written by doing: every line `pcb put` accepts is appended to
build/pcb/BOARD.puts in the circuit file's form (`put ...`), plain puts
included, so a hand-built block's transcript exists without anyone keeping
it; the designer curates it into the circuit file (the root first). The line is
recorded as asked, not the spot the legaliser took (legal.py): the legaliser is
deterministic, so the record replays to the same spot on the same board. A
line written with --force says so in a comment: a record replays without it,
so it wants a `gap` or another pose there instead.

The record adds no words to put's grammar but the root line 
(the put lines are the record of doing, not a second rule language). Put's
pose words (`up`, `left`) and a `move` or `rot` are in the board's frame, so
stamp reads the lines about the root as the host turned it: the root line's
DEG is its turn on the block's own board, and every pose word, displacement
and angle turns by the difference, by quarter turns. A plain `put REF X Y`
is a spot on one board: replay on that board carries it out, stamp refuses it.
"""
from __future__ import annotations

import argparse
import math
from dataclasses import replace
from pathlib import Path


def from_file(path: Path) -> list:
    """A file of put lines (a draft from pcb propose, a transcript) as put rules, in file order:
    every `put ...` line, comments and every other line skipped."""
    from sch.circuit import rule, split_comment
    out = []
    for n, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        body, _c = split_comment(raw)
        w = body.split(None, 1)
        if len(w) == 2 and w[0] == "put":
            try:
                r = rule("put", w[1].split(), f"{Path(path).name} line {n}")
            except ValueError as e:
                raise SystemExit(str(e))
            r.lineno = n
            out.append(r)
    return out


def records(circ: Path) -> list:
    """The circuit file's put lines as parsed rules (sch.circuit.Rule), in file order."""
    from sch.circuit import parse
    return [r for r in parse(circ).rules if r.verb == "put"]


DIRS = ("right", "up", "left", "down")          # a quarter turn CCW apart, board frame (Y up)


VERBS = ("put", "move", "rot", "side", "lock", "unlock", "drag")


def plain(cmd: str) -> str:
    """One command with a bare plain put given back its `put` word: the record writes
    `put U1 30 -30 180` for the command `put U1 30 -30 180`, not `put put U1 ...`,
    and a line read from it is that command again."""
    w = cmd.split()
    if len(w) >= 3 and w[0].lower() not in VERBS and "." not in w[0] and all(_num(x) for x in w[1:3]):
        return "put " + cmd.strip()
    return cmd.strip()


def _num(w: str) -> bool:
    try:
        float(w)
        return True
    except ValueError:
        return False


def recorded(raw: str) -> str:
    """A put line in the record's form, `put` + the line: a plain command's own `put` word
    dropped when it is the line's first word, so `put U1 30 -30 180` records as itself."""
    cmd = "; ".join(c.strip() for c in raw.split(";") if c.strip())
    w = cmd.split(None, 1)
    if len(w) == 2 and w[0].lower() == "put" and plain(w[1].split(";")[0]) != w[1].split(";")[0].strip():
        cmd = w[1]
    return f"put {cmd}"


def command(r, turn: float = 0.0) -> str:
    """The pcb put line a put rule carries, read about a root turned `turn` degrees
    from its turn on the block's own board: a pose word (`up`) turns with it, a
    `move`'s displacement and a `rot`'s angle too (stamp: C3.2 up beside a
    U5 turned a quarter came out the board's up, not the block's)."""
    text = r.text()[len("put "):]
    if not is_root(r):
        text = "; ".join(plain(c) for c in text.split(";") if c.strip())
    if not turn % 360 or is_root(r):
        return text
    q = round(turn / 90.0)
    if abs(turn - 90 * q) > 0.5:
        raise SystemExit(f"line {r.lineno}: the root stands {turn:g} deg from its turn in the record; a put line turns by quarter turns")
    out = []
    for c in text.split(";"):
        w = c.split()
        verb = w[0].lower() if w else ""
        if verb == "move" and len(w) >= 4:
            dx, dy = float(w[-2]), float(w[-1])
            a = math.radians(90 * q)
            w[-2:] = [f"{round(dx * math.cos(a) - dy * math.sin(a), 4) + 0.0:.4f}", f"{round(dx * math.sin(a) + dy * math.cos(a), 4) + 0.0:.4f}"]
        elif verb == "rot" and len(w) == 3:
            w[2] = f"{(float(w[2]) + 90 * q) % 360:g}"
        elif verb not in ("put", "side", "lock", "unlock"):
            w = [(DIRS[(DIRS.index(x.rstrip(",").lower()) + q) % 4] + ("," if x.endswith(",") else "")) if x.rstrip(",").lower() in DIRS else x
                 for x in w]
        out.append(" ".join(w))
    return "; ".join(out)


def is_root(r) -> bool:
    """`put REF [DEG]`: the ref alone, or with its turn; `put REF X Y [DEG]` is a plain put."""
    w = r.name.split()
    return bool(w) and w[0] == "{0}" and len(w) <= 2 and len(r.refs) == 1 and not r.refs[0][1]


def root_turn(r) -> float:
    """The root's turn on the block's own board, as its line says (0 unsaid)."""
    w = r.name.split()
    return float(w[1]) if len(w) > 1 else 0.0


def mapped(rules: list, back: dict[str, str]) -> list:
    """The rules with every ref through `back` (block ref -> board ref); a split part's
    bare ref (U1 over U1A) follows its units' new name, as sch paste maps it."""
    from sch import library
    split = library.units().split_ref
    whole = {split(a)[0]: split(b)[0] for a, b in back.items() if split(a)[1] and split(b)[1]}
    return [replace(r, refs=[(back.get(a, whole.get(a, a)), b) for a, b in r.refs]) for r in rules]


def absolute(r) -> bool:
    """A plain `put REF X Y` in the line: a spot on one board."""
    return any(c.split()[:1] == ["put"] for c in command(r).split(";"))


def append(board: Path, work: Path, raw: str, nudge: bool, force: bool) -> Path:
    """One accepted put line onto build/pcb/BOARD.puts, in the circuit file's form."""
    out = work / f"{board.stem}.puts"
    said = ["--force"] if force else []          # --nudge is a no-op since the legaliser: a line replays the same without it
    new = not out.exists()
    with out.open("a", encoding="utf-8") as f:
        if new:
            f.write(f"# {board.name}: every line pcb put accepted, in order (pcb/pcb/putlines.py). The block's record\n"
                    "# is these lines curated into its circuit file: `put ROOT` first, then the lines that stand.\n")
        f.write(recorded(raw) + (f"    # {' '.join(said)}: a record replays without it" if said else "") + "\n")
    return out


def _off_once(board: Path) -> None:
    """The OFF BOARD lines once, after a replay, for the parts that end off the outline (none for a
    block staged alone, which is laid out off it)."""
    from . import cli
    try:
        b = cli._load(board)
    except Exception:
        return
    if cli.staged(board, b):
        return
    for line in cli.placement_findings(b):
        if line.startswith("OFF BOARD:"):
            print(line)


def replay(board: Path, rules: list, put, keep, no_look: bool = True, turned: bool = False, transcript: bool = False) -> int:
    """Carry out put rules on `board` in order through `put` (cli._put), a line all or
    nothing, stopping at the first refused one. `keep` takes the one before-copy.
    Each root's lines are read about the root as the board turned it (command), on the
    block's own board as on a host: the root's turn minus the record's DEG, a quarter at
    a time. `turned` is kept for stamp's call and changes nothing."""
    from . import cli
    if not rules:
        return 0
    if not is_root(rules[0]):
        raise SystemExit(f"line {rules[0].lineno}: `put {command(rules[0])}`: the first put line names the root alone, "
                         f"`put REF [DEG]`: the part the block stands on, which stays where the board put it")
    b = cli._load(board)
    turn_of = {}
    for r in rules:
        if is_root(r):
            ref = r.refs[0][0]
            c = b.component(ref)
            if c is None:
                raise SystemExit(f"line {r.lineno}: `put {command(r)}`: the root {ref} is not on {board.name}")
            deg = math.degrees(c.angle) % 360
            d = (deg - root_turn(r)) % 360
            # replay and stamp read the lines alike: the record's AP63203 stands at 180, the library
            # board's root at 270 (its board predates its record), and `C1.2 down` read in the board's frame
            # set C1 onto U1
            turn_of[r.lineno] = d
            said = f"; the lines read turned {d:g} deg with it (the record has it at {root_turn(r):g})" if d else ""
            print(f"line {r.lineno}: put {command(r)}    the root, stands at ({c.x:.3f}, {c.y:.3f}) {deg:g} deg{said}")
    keep(board)
    roots = [r.refs[0][0] for r in rules if is_root(r)]
    turn = 0.0
    for r in rules:
        if is_root(r):
            turn = turn_of[r.lineno]
            continue
        cmd = command(r, turn)
        print(f"line {r.lineno}: put {cmd}")
        a = argparse.Namespace(file=board, commands=cmd, o=board, force=False, nudge=False, look=False, replay=not transcript,
                               held=set(roots), quiet_off=True)      # the root stands where it stands: placed, never a seed spot to land on
        try:
            put(a)
        except SystemExit as e:
            if isinstance(e.code, int) or e.code is None:
                raise
            print(f"line {r.lineno} refused, the replay stops here (the lines above it are written): {e.code}")
            _off_once(board)
            return 1
    _off_once(board)
    if not no_look:
        cli._board_tile(board)
    return 0
