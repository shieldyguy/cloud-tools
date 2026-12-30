# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""Move placed components on a KiCad board by command.

    put REF X Y [DEG] [top|bottom]   place at X, Y mm (board frame, Y up), angle CCW in degrees
    lock REF | unlock REF            KiCad's lock on the part: put refuses it, tuck leaves it
    move REF DX DY                   shift by DX, DY mm
    move BLOCK DX DY                 shift every part of a block (build/pcb/blocks.json) as one
                                     rigid group, its copper with it
    rot REF DEG                      set the angle
    side REF top|bottom              change side
    C3.1 against U2.1 [gap MIL]      C3's pad 1 faces U2.1, pad edge to pad edge, level, C3 pointing out
    C3.1 against U2.1 along          C3 lying along the pin row, its other pad toward U2's middle
    C3.1 against U2.1, C3.2 toward U2.2   C3.2 toward a pad, or `C3.2 up|down|left|right`; no degrees anywhere
    R3.1 beside U2.3 [end]           R3 alongside U2, body parallel to the edge U2.3 sits on, R3.1 level with U2.3, pad edge to pad edge; `end`: past the end of U2.3's row
    standoff: 100 mil off a fine-pitch row (under 1 mm, more than 4 pins: a QFN, a TSSOP, a USB-C), 60 mil off a coarse one (a SOT-23-6, a SOIC), pad edge to pad edge, for every put, move and relative form; `gap MIL` on the command overrides

A part with no row of pins (a two-pad passive) takes 0.5 mm and asks none.
A spot that lands on another part or inside a row's standoff is not refused:
the legaliser (legal.py) takes the nearest legal spot that keeps the
line's relation, the pose as asked, nothing else moved, and says the chain
that bound it; `gap MIL` names a closer standoff to the command's anchor row
(a plain put's to every row), --force writes the spot as asked. Any part of
two pads or more stands `beside`; the pose words (`, U2.3 toward J1.B6`)
choose its turn.

A line is all or nothing: every command is checked against the board as
the whole line leaves it, then all are written or none, and a refusal
(a spot no shift within 5 mm clears, a part off the outline) names each
command and why (exit 1). Landing on a part means courtyard
on courtyard, or a pad inside the board's clearance of another net's
pad; silk is not held against a move (pcb silk's job). A part still at
its seed spot is no obstacle. A locked part is refused by name.

A line draws no picture. It ends with what its checks found: a forced part
and why, a track moved onto another net's pad, copper the move opened, tracks
left hanging, parts off the board, polarity, legend bands; then the window
each cluster of moved parts stands in (2 mm round them, a relative put's
anchor in) with the parts beside them, and its next: line is the
`pcb look BOARD "X,Y,W,H" --px N` that draws that window.

--look draws those windows in the same run: the plain picture with the silk,
40-60 px/mm (tiles/look-put-N.png, four at most), with the lines only the
picture's work gives: footprint outline silk on a pad a moved part is party
to (`pcb silk BOARD --trim` reports it too), the open connections in the
crop, and `pcb look` lines for the same crop another way. The sch MCP's `pcb`
tool returns those crops in its result. --no-look is the default.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Move:
    ref: str
    before: tuple[float, float, float, str]   # x, y, deg, side (mm, degrees)
    after: tuple[float, float, float, str]


def parse(commands: str) -> list[tuple]:
    out = []
    for raw in commands.split(";"):
        w = raw.split()
        if not w:
            continue
        verb = w[0].lower()
        try:
            if verb == "put":
                ref, x, y = w[1], float(w[2]), float(w[3])
                deg, side = None, None
                for extra in w[4:]:
                    if extra.lower() in ("top", "bottom"):
                        side = extra.capitalize()
                    else:
                        deg = float(extra)
                out.append(("put", ref, x, y, deg, side))
            elif verb == "move":
                # move NAME [NAME ...] DX DY: any selection of parts and blocks, one displacement
                names, dx, dy = w[1:-2], float(w[-2]), float(w[-1])
                if not names:
                    raise ValueError
                out += [("move", name, dx, dy) for name in names]
            elif verb == "rot":
                out.append(("rot", w[1], float(w[2])))
            elif verb == "side":
                if w[2].lower() not in ("top", "bottom"):
                    raise ValueError
                out.append(("side", w[1], w[2].capitalize()))
            elif verb == "drag":
                # drag X Y DX DY: the copper joint at (X, Y) -- a via, track ends, or both -- moved by (DX, DY), board frame, Y up
                out.append(("drag", float(w[1]), float(w[2]), float(w[3]), float(w[4])))
            elif verb in ("lock", "unlock") and w[1] == "net":
                # lock net NAME: every track and via of the net (pcb astar still routes what the net lacks)
                out.append(("locknet", w[2], verb == "lock"))
            elif verb in ("lock", "unlock"):
                out.append(("lock", w[1], verb == "lock"))
            else:
                raise SystemExit(f"unknown command {verb!r} in {raw.strip()!r}: put, move, rot, side, drag, lock, unlock, REF.PIN against REF.PIN, or REF.PIN beside REF.PIN")
        except (IndexError, ValueError):
            raise SystemExit(f"cannot read {raw.strip()!r}; see pcb put --help")
    return out


def expand(commands: list[tuple], blocks: dict[str, list[str]] | None) -> list[tuple]:
    """A `move` naming a block becomes one move per part of it. Only
    move: a block has no one angle to set."""
    out = []
    for cmd in commands:
        if cmd[0] == "move" and blocks and cmd[1] in blocks:
            out += [("move", r, cmd[2], cmd[3]) for r in blocks[cmd[1]]]
        elif cmd[0] in ("put", "rot", "side", "lock") and blocks and cmd[1] in blocks and blocks[cmd[1]] != [cmd[1]]:
            # a part alone in a block named for itself is still that part: seed names
            # each loose part's block by its ref, and `blocks --group` leaves the
            # connector it takes out behind as one (client test board J31)
            raise SystemExit(f"{cmd[1]} is a block: only `move BLOCK DX DY` moves a block")
        else:
            out.append(cmd)
    return out

