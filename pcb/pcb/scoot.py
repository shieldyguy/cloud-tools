# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""astar's three small fixes on a routed board, each one call of pcb's: scoot (a part or a stretch of
track slid aside), free (a shut-in pad's patch routed again), guide (one net laid through places named).
The board, the kept copy, the judge and the next: and undo: lines are pcb shift's (pcb.shift.run); what
is here is each verb's words and how its call goes to astar."""
from __future__ import annotations

import re
import shlex

from .shift import Verb, joined as _joined, to_file, words

_HOUSE = """
Places and distances are pcb's: mm in the board frame, Y up, as pcb put and
pcb look have them. astar counts Y down, as the board file does: the verb
gives it X,-Y and DX,-DY, and its first line is the astar command it runs.
The places in astar's own lines are the file's: (x, y) there is (x, -y) here.

Where astar closes it (exit 0, or 5: closed, with a line of astar's for what
KiCad will find), the board as it was is kept as
build/pcb/NAME.before-{v}.kicad_pcb and astar's board takes its place; where
astar does not, the board is as it was. Then, as pcb shift prints them:
astar's lines, a row per net whose copper changed, KiCad's DRC of the window
before and after with its pours refilled there, the pcb look line (--look
draws it), next: and undo:. The board's own pours are not refilled:
`pcb drc BOARD` does that and judges the whole board.

{flags}

Exit: 0 closed and nothing new in the window; 5 closed, with a DRC error or
an open connection the window did not have; else astar's: 1 no way, or too
near what stays, 2 the board or a flag not read, 4 astar's own check.
build/pcb/NAME.{v}.log is astar's whole say, NAME.{v}.json the result.
"""

_ROUTE = """astar route's own flags go after `--` (a bare `--`: none); with none typed, the
ones the last pcb astar of this board carried. The circuit file's taps and
pairs go with them, as pcb astar states them."""

SCOOT_HELP = """A part, or a stretch of one net's track, slid aside on a routed board with the
copper on it kept joined, by astar scoot.

    pcb scoot BOARD --part R5 --by 0.4,0                 R5 slid 0.4 mm right
    pcb scoot BOARD --net SDA --at 31.2,-18 --by 0,0.3   2 mm of SDA's track at that place slid up
    pcb scoot BOARD --net SDA --at 31.2,-18@B.Cu --by 0,0.3 --over 5   5 mm of it, the track on B.Cu

What moves moves as it is; a track held elsewhere is cut --lead mm back and
laid again to the cut. No other net changes: where another's copper is in the
way the board is left as it was. pcb shift moves a part, or several as one,
and lifts what is in the way.
""" + _HOUSE.format(v="scoot", flags="""astar scoot takes one flag of the route's, --closed LAYER: after `--`, or
carried from the last pcb astar of this board. The others it carried are named.""")

FREE_HELP = """The pads a route left shut in, freed by astar free: the copper within 2 mm of
each (then 3) is lifted, whichever net's, and that patch routed again with the
pad's net in it.

    pcb free BOARD --pin U3.14               that pad
    pcb free BOARD --pin U3.14,C7.1 --reach 4   those pads, the copper within 4 mm at most
    pcb free BOARD                           every pad the route left open
    pcb free BOARD --move R5 --by 0.4,0      R5 slid, its pads freed where they were and where they are
""" + _HOUSE.format(v="free", flags=_ROUTE)

GUIDE_HELP = """One net laid from one pad to another through places named, in order, by astar
guide: the way between them is astar's, and no other net gets copper.

    pcb guide BOARD --net SDA --from U1.5 --to J2.3 --through 31,-18
    pcb guide BOARD --net SDA --from U1.5 --to J2.3 --through 31,-18 40,-18@B.Cu --within 1

The track passes within --within mm (0.5) of each place; one no track can come
to is moved to the nearest it can, at most --reach mm (2) away, and said.
A net whose two pads are joined already is not laid: its run comes off first,
pcb strip BOARD --net NET --at X,Y, a place on it.
""" + _HOUSE.format(v="guide", flags=_ROUTE)


def _given(**flags) -> list[str]:
    """The flags with a value, as typed: `--reach`, `1.5`."""
    return [w for k, v in flags.items() if v is not None for w in (f"--{k}", v)]


def scoot_args(a) -> list[str]:
    if (a.part is None) == (a.net is None) or (a.net is None) != (a.at is None) or (a.part and a.over):
        raise SystemExit("scoot: a part (--part REF --by DX,DY), or a stretch of track (--net NET --at X,Y[@LAYER] --by DX,DY [--over MM])")
    if a.part and "," in a.part:
        raise SystemExit(f"scoot: one part a call; several as one: pcb shift {shlex.quote(str(a.file))} --part {a.part} --by {a.by}")
    what = ["--part", a.part] if a.part else ["--net", a.net, "--at", to_file(a.at)]
    return [*what, "--by", to_file(a.by), *_given(over=a.over, lead=a.lead)]


def free_args(a) -> list[str]:
    if (a.move is None) != (a.by is None):
        raise SystemExit("free: --move REF and --by DX,DY go together")
    pins = words(a.pin)
    return [*(["--pin", ",".join(pins)] if pins else []), *(["--move", a.move, "--by", to_file(a.by)] if a.move else []), *_given(reach=a.reach)]


def guide_args(a) -> list[str]:
    return ["--net", a.net, "--from", a.start, "--to", a.end, "--through", *(to_file(q) for q in a.through), *_given(within=a.within, reach=a.reach)]


def _guide_refused(a, board: str, lines: list[str]) -> str:
    if any(line.startswith("astar: guide:") and "joins" in line and "already" in line for line in lines):
        return (f"pcb strip {board} --net {shlex.quote(a.net)} --at X,Y takes the run that joins them now off (a place on it, pcb's frame), "
                f"then this pcb guide again; pcb keep {board} NAME first holds the board as it is")
    return ""


_NETS = "the call names what it lays"
SCOOT = Verb(name="scoot", astar="scoot", what="scoot", flags=("--part", "--net", "--at", "--by", "--over", "--lead"),
             args=scoot_args, parts=lambda a: [a.part] if a.part else [], usage="--part REF --by DX,DY | --net NET --at X,Y --by DX,DY",
             nets=_NETS, instead="another distance (the undo below, then pcb scoot again), or pcb shift, which lifts what is in the way",
             takes=("--closed",))
FREE = Verb(name="free", astar="free", what="freeing", flags=("--pin", "--move", "--by", "--reach"),
            args=free_args, parts=lambda a: [a.move] if a.move else [], usage="--pin REF.NUM",
            nets=_NETS, instead="another --reach (the undo below, then pcb free again), or a part in the way moved, pcb shift")
GUIDE = Verb(name="guide", astar="guide", what="guide", flags=("--net", "--from", "--to", "--through", "--within", "--reach"),
             args=guide_args, parts=lambda a: [], usage="--net NET --from REF.NUM --to REF.NUM --through X,Y ...",
             nets=_NETS, instead="other places (the undo below, then pcb guide again)", refused=_guide_refused)
VERBS = {v.name: v for v in (SCOOT, FREE, GUIDE)}


def joined(verb: str, argv: list[str]) -> list[str]:
    """This call's words with each value joined to its flag (shift.joined: a value can begin with `-`),
    and each of the places after one --through a --through of its own."""
    out, through = [], False
    for w in argv:
        if through and re.match(r"[-+]?[\d.]+,", w):
            if out[-1] != "--through":
                out.append("--through")
        else:
            through = w == "--through"
        out.append(w)
    return _joined(out, VERBS[verb].flags)
