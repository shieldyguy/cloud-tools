# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell
"""A routed board's nets lifted and routed again, every other net's copper
kept: one verb for the loop after the first route.

    pcb reroute BOARD NET [NET ...]        those nets, by name or pattern ('SPI_*')
    pcb reroute BOARD --part R5[,C3]       every net on those parts' pads: after `pcb put` moved them
    pcb reroute BOARD --block CH1          every net on the pads of a block's parts (pcb blocks lists the blocks)
    pcb reroute BOARD --ties [--part U3]   only the ties (below): the copper at their pads, the rest of each net kept
    pcb reroute BOARD NET ... -- --route-on 'CLK*=B.Cu'   astar's own flags after `--`

What it does, in order: the nets' tracks and vias come off (their pours
stay), `pcb astar BOARD --nets ...` routes those nets alone (its exposed
pads, near runs, plane vias and route, as pcb astar --help says, each held
to the pads of the nets lifted and of the parts given), the window is
judged, and the result is printed:

    a row per net: joined or its open connections (KiCad's DRC), track length, vias, before and after
    the window judged, its DRC errors before and after; each new finding in full
    astar's lines for these nets: a net left open and what is in its way, a near run it took long
    the pcb look line that draws the window (--look draws it in this run)
    next: and undo:

The window is the box of the lifted nets' pads and copper and of the parts
given, 3 mm wider each side. The judgement is KiCad's DRC on the board cut
to that window, its pours refilled inside it, run on the board before and
on the board after, each track's every error counted (pcb drc counts a
track's first: its figure for the same area can be lower); a net kept is
followed out of the window along its copper. The board outside the window is not judged, and the board's own
pours are not refilled: `pcb drc BOARD` does both, on the whole board.

A net that was joined before and is open after the route: when near runs
were laid first, the board goes back to the copy kept and is routed a
second time with no near run laid first. A net still open after that gets
the tracks and vias it had (the other nets keep their new copper); when
that copper does not stand with the new copper, the whole board goes back
to the copy kept. Each is said, with the net named.

Names, --part and --block combine. A net named is lifted whole. A net with
a pour that comes by --part or --block (ground, a rail) keeps its tracks
and vias and is asked of astar with the rest: a pad of it on those parts
that no copper serves gets its via. A name that is no net of the board, a
part or a block that is not on it, stops the verb before anything is lifted.

--ties lays the board's ties again and nothing else: the pads of one part on
one net that astar joins by one straight piece (`astar ties BOARD` names
them: a pin into the exposed pad or tab it points at, two pins side by side),
on the whole board or on the parts --part names. No net is lifted whole. What
comes off is the copper at those pads: each track on the pad with its run to
the first via, pad or branch, a via that then serves nothing, every track
that lies inside a pad a pin goes into or ends in it, the copper of a pad
such a run came from, and what that leaves hanging; and the track at the
pin beside one of them where it ends off that pin's middle line (it was
pushed there). The nets of those pads are then asked of astar with the rest
of their copper standing, and none of the verb's steps before the route
runs (no exposed-pad via, no near run, no plane via): the ties, the near
pairs of the circuit file with an end among those pads (astar --near) and
the taps (astar --taps) are astar's.

astar's flags: the ones after `--`, else the ones the last `pcb astar` of
this board carried (--tracks, --route-on, --drops, --skip; kept in
build/pcb/NAME.astar-findings.json), said in the first lines; with
neither, none.

The board is kept first as build/pcb/NAME.before-reroute.kicad_pcb.
astar's whole say is build/pcb/NAME.reroute.log, the result as data
build/pcb/NAME.reroute.json, with --look the picture
build/pcb/NAME.reroute.svg (and .png). The whole board's own files
(NAME.astar-findings.json, the plan, before-astar) are not written.

Exit: 0 every net asked for joined and no DRC error the window did not
have; 1 a net asked for is open (it was open before); 5 joined, with a DRC
error the window did not have; 6 joined, and a near run of these nets was
left to astar or an exposed pad of them has no via; 7 a net that was joined
came out open and has its old copper back; 2 the board is as it was
(nothing lifted: a net with no pour that astar refuses, astar's own exit 2
or 4; or every net put back).
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import math
import os
import shlex
import time
from pathlib import Path


def has_tracks(board: Path) -> bool:
    """Whether the board file carries a track: a board the first route has been through."""
    try:
        return "(segment" in Path(board).read_text(encoding="utf-8")
    except OSError:
        return False


def command(board: Path, nets=(), parts=(), block: str | None = None) -> str:
    """The `pcb reroute` line for these nets, parts or block, quoted to paste."""
    return (f"pcb reroute {board}" + "".join(" " + shlex.quote(n) for n in nets)
            + (f" --part {','.join(parts)}" if parts else "") + (f" --block {shlex.quote(block)}" if block else ""))


def pick(b, board: Path, blocks: dict, names: list[str], parts: list[str], block: str | None) -> tuple[list[str], list[str], list[str]]:
    """(the nets to lift, the nets with a pour that keep their copper and are asked of astar, what was
    read as lines). A name is a net of the board or a pattern that matches some; a net of fewer than two
    pads has nothing to route and is no net here."""
    pads: dict[str, int] = {}
    on: dict[str, set[str]] = {}
    for c in b.components:
        for p in c.pads:
            n = b.nets.get(p.net, "")
            if n:
                pads[n] = pads.get(n, 0) + 1
                on.setdefault(c.ref, set()).add(n)
    nets = {n for n, k in pads.items() if k >= 2}
    poured = {b.nets.get(q.net, "") for q in b.pours}
    lift: list[str] = []
    said: list[str] = []
    for x in names:
        got = [x] if x in nets else sorted(n for n in nets if fnmatch.fnmatchcase(n, x))
        if not got:
            raise SystemExit(f"reroute: {x!r} is no net of {board.name} with two pads or more, and matches none as a pattern. Nothing lifted. "
                             f"Its nets: {' '.join(sorted(nets))}")
        lift += got
    refs: list[str] = []
    for ref in parts:
        if b.component(ref) is None:
            raise SystemExit(f"reroute: no part {ref} on {board.name}. Nothing lifted. Its parts: {' '.join(sorted(c.ref for c in b.components))}")
        refs.append(ref)
    if block is not None:
        if block not in blocks:
            raise SystemExit(f"reroute: no block {block} on {board.name}; its blocks: {' '.join(blocks) or 'none'} (pcb blocks {board}). Nothing lifted")
        refs += blocks[block]
        said.append(f"block {block}: {len(blocks[block])} part(s)")
    by_part = sorted({n for ref in refs for n in on.get(ref, ()) if n in nets})
    lift += [n for n in by_part if n not in poured]
    lift = list(dict.fromkeys(lift))
    kept = [n for n in by_part if n in poured and n not in lift]
    if not lift and not kept:
        raise SystemExit(f"reroute: no net to lay again: pcb reroute {board} NET ... | --part REF | --block NAME")
    return lift, kept, said


def tie_pads(board: Path, taps: list[tuple[str, str]], refs: list[str]) -> tuple[list[tuple[str, str, str, str]], str | None]:
    """The ties of the board as astar names them (`astar ties`): (pad, pad, net, into|beside) each, of
    the parts in `refs` when given; and why none could be asked (no binary, an astar without the verb)."""
    import subprocess
    from . import astar
    exe = astar.binary()
    if not exe:
        return [], "astar is not installed"
    r = subprocess.run([exe, "ties", str(board)] + (["--taps", ",".join(f"{a}={b}" for a, b in taps)] if taps else []), capture_output=True, text=True)
    if r.returncode != 0:
        return [], (r.stderr.strip().splitlines() or [f"astar ties: exit {r.returncode}"])[-1]
    out = [tuple(l.split()) for l in r.stdout.splitlines() if len(l.split()) == 4]
    return [t for t in out if not refs or t[0].split(".")[0] in refs], None


def tie_names(ties: list[tuple], tapped: set[str]) -> tuple[list[str], list[str]]:
    """What a reroute of these ties lays again: (the pads whose copper comes off, the pads a pin goes
    into). The pads are the ties' own, but the pad a pin goes into (an exposed pad, a tab: its own vias
    stay) and a tapped pin (its one run stays)."""
    into = list(dict.fromkeys(t[1] for t in ties if t[3] == "into"))
    names = dict.fromkeys(x for t in ties for x in t[:2])
    return [n for n in names if n not in into and n not in tapped], into


def beside(b, names: list[str], tol: float = 0.02) -> list[str]:
    """The pins beside these pads (REF.PIN), in their rows, on another net, whose track ends on the pin
    off its middle line by more than `tol` mm: a track pushed aside by what stood at the pad beside it."""
    from . import route
    out = []
    for name in names:
        c, p = route.find_pad(b, name)
        rest = [q for q in c.pads if q is not p and q.side == p.side and q.number]
        if not rest:
            continue
        pitch = min(math.dist((q.x, q.y), (p.x, p.y)) for q in rest)
        for q in rest:
            w, h = q.style.width, (q.style.height or q.style.width)
            if q.net == p.net or not b.nets.get(q.net, "") or math.dist((q.x, q.y), (p.x, p.y)) > pitch * 1.05 or max(w, h) < 1.3 * min(w, h):
                continue
            lay = 0 if q.side == "Top" else 1
            ca, sa = math.cos(q.angle), math.sin(q.angle)
            for t in b.traces:
                if t.net != q.net or len(t.points) < 2 or math.dist(t.points[0][:2], t.points[1][:2]) < 1e-6:
                    continue
                for e in (t.points[0], t.points[-1]):
                    u, v = (e[0] - q.x) * ca + (e[1] - q.y) * sa, -(e[0] - q.x) * sa + (e[1] - q.y) * ca
                    if e[2] == lay and abs(u) <= w / 2 + 1e-3 and abs(v) <= h / 2 + 1e-3 and (abs(v) if w >= h else abs(u)) > tol:
                        out.append(f"{c.ref}.{q.number}")
    return list(dict.fromkeys(n for n in out if n not in names))


def near_pairs(board: Path, nets: list[str], names: list[str], folder: Path) -> list[tuple[str, str]]:
    """The near and bypass pairs of the circuit file that `pcb wire --near` would lay on this board
    with an end among these pads, or leave to the router: (pad, the pad it goes to) each. Read off the
    pass run on a copy in `folder`, which is removed; the board is not touched."""
    import contextlib
    import io
    import re
    import shutil
    from . import astar
    folder.mkdir(parents=True, exist_ok=True)
    try:
        copy = folder / board.name
        shutil.copyfile(board, copy)
        for sib in board.parent.glob(f"{board.stem}.kicad_*"):
            if sib.suffix in (".kicad_pro", ".kicad_dru"):
                shutil.copyfile(sib, folder / sib.name)
        log = folder / "near.log"
        with contextlib.redirect_stdout(io.StringIO()):
            astar.near(copy, ["--nets", ",".join(nets)], log, say=lambda _l: None, pads=frozenset(names))
        text = log.read_text() if log.is_file() else ""
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    out = []
    for line in text.splitlines():
        m = re.search(r"(\S+\.\S+) -> (\S+\.\S+?)[ :]", line + " ")
        if m and "kept as it is" not in line and "already joined" not in line:
            out.append((m.group(1), m.group(2)))
    return list(dict.fromkeys(out))


def lift_at(board: Path, names: list[str], inside: list[str] = (), leave: set[str] = frozenset()) -> tuple[int, int, list[str]]:
    """The copper at these pads (REF.PIN) alone off the board, the rest of each net standing:
    every track of the pad's net that ends on the pad or lies over its centre, with the rest of its run
    to the first via, pad or branch (a track drawn twice counts once, and a run that reaches a pad of
    its net and goes on inside it is taken as far as it stays inside); every track of its net that lies
    with both ends inside a pad of `inside` (copper in a pad's own copper joins nothing the pad does
    not) and every run that ends in such a pad; the copper of a pad of the same part that a lifted run
    came from, which is laid again with the rest (never a pad of `leave`); then what that leaves hanging: a track with an end on nothing (no pad, via or track of its
    net there), as often as one is left; and a via a lifted run ended on that no track reaches any more
    and that stands in no pad, the pad's own way down, which goes with its stub. (tracks, vias) taken,
    and the pads the copper came off."""
    from . import kicad, route
    from . import move as M
    b = kicad.load(board)
    doc = kicad._edit(board, board)
    cu, pads = M.Copper(doc), M.Pads(b)
    taken: set = set()
    ended: list = []                      # the vias a lifted run ended on
    loose: list = []                      # where lifted copper ended on copper that stays: (point, layer, net)
    reached: list = []                    # the far end of each lifted run
    key = lambda p: (round(p[0], 3), round(p[1], 3))
    same = lambda m, n: {key(p) for p in cu.pts(m)} == {key(p) for p in cu.pts(n)}
    tracks = [n for n in cu.items if n[0] != "via"]

    def walk(n, frm):
        todo = [(n, frm)]
        while todo:
            n, frm = todo.pop()
            if id(n) in taken:
                continue
            taken.add(id(n))
            a, z = cu.pts(n)
            lay = M._layers(n)[0]
            # (the same track drawn again, either way round, goes with it)
            for m in cu.ends.get((*key(a), lay), []):
                if id(m) not in taken and same(m, n):
                    taken.add(id(m))
            far = z if math.dist(a, frm) <= math.dist(z, frm) else a
            loose.append((far, lay, cu.net[id(n)]))
            reached.append((far, lay, cu.net[id(n)]))
            via = cu.via_at(far, lay)
            if via is not None:
                ended.append(via)
                continue
            nxt = [m for m in cu.ends.get((*key(far), lay), []) if id(m) not in taken]
            q = pads.on(far[0], far[1], lay)
            if q is not None:
                nxt = [m for m in nxt if all(pads.gap(q, e[0], e[1]) <= 0.005 for e in cu.pts(m))]
            if nxt and all(same(m, nxt[0]) for m in nxt):
                todo.append((nxt[0], far))

    def pad_of(name):
        c, p = route.find_pad(b, name)
        me = next(q for q in pads.all if q[0] == c.ref and q[1] == p.id and abs(q[4] - p.x) < 1e-6 and abs(q[5] + p.y) < 1e-6)
        return p, me, b.nets.get(p.net, ""), "B.Cu" if p.side == "Bottom" else "F.Cu"

    # a run that comes off the board between two pads of one part leaves the pad at its far end to be
    # laid again as well: its copper goes too (but a pad pins go into, and a pad of `leave`)
    names, known = list(names), set(names) | set(inside) | set(leave)
    number = {(c.ref, p.id): p.number for c in b.components for p in c.pads}
    for name in inside:
        p, me, net, lay = pad_of(name)
        for n in tracks:
            if id(n) in taken or cu.net[id(n)] != net or M._layers(n)[0] != lay:
                continue
            on = [e for e in cu.pts(n) if pads.gap(me, e[0], e[1]) <= 0.005]
            if len(on) == 2:
                taken.add(id(n))
                loose += [(e, lay, net) for e in on]
            elif on:
                walk(n, on[0])
    k = 0
    while k < len(names) or reached:
        while reached:
            far, lay, net = reached.pop()
            q = pads.on(far[0], far[1], lay)
            name = None if q is None else f"{q[0]}.{number[(q[0], q[1])]}"
            if name and q[2] == net and name not in known and number[(q[0], q[1])] and any(x.startswith(f"{q[0]}.") for x in known):
                known.add(name)
                names.append(name)
        if k >= len(names):
            break
        p, me, net, lay = pad_of(names[k])
        k += 1
        for n in tracks:
            if id(n) in taken or cu.net[id(n)] != net or M._layers(n)[0] != lay:
                continue
            on = [e for e in cu.pts(n) if pads.gap(me, e[0], e[1]) <= 0.005]
            if on or kicad._covers(n, (p.x, p.y)):
                walk(n, on[0] if on else (p.x, -p.y))
    # what is left hanging: a track that touched the lifted copper and has an end on nothing now
    def held(pt, lay, net, but) -> bool:
        if cu.via_at(pt, lay) is not None or any(lay in q[3] and q[2] == net and pads.gap(q, pt[0], pt[1]) <= 0.005 for q in pads.all):
            return True
        return any(id(m) not in taken and m is not but and cu.net[id(m)] == net and M._layers(m)[0] == lay
                   and not same(m, but) and kicad._edge_off(m, (pt[0], -pt[1])) <= 1e-9 for m in tracks)
    while loose:
        pt, lay, net = loose.pop()
        for n in tracks:
            if id(n) in taken or cu.net[id(n)] != net or M._layers(n)[0] != lay or kicad._edge_off(n, (pt[0], -pt[1])) > 1e-9:
                continue
            if not all(held(e, lay, net, n) for e in cu.pts(n)):
                taken.add(id(n))
                for e in cu.pts(n):
                    loose.append((e, lay, net))
                    via = cu.via_at(e, lay)
                    if via is not None:
                        ended.append(via)
    left = [n for n in tracks if id(n) not in taken]
    vias = set()
    for v in ended:
        x, y = cu.pts(v)[0]
        if id(v) in vias or any(lay in q[3] and pads.gap(q, x, y) <= 0.005 for q in pads.all for lay in M._layers(v)[:1] + M._layers(v)[-1:]):
            continue
        r = cu.half(v) + 0.005
        if not any(cu.net[id(n)] == cu.net[id(v)] and any(math.dist(e, (x, y)) <= r for e in cu.pts(n)) for n in left):
            vias.add(id(v))
    gone = taken | vias
    doc[:] = [n for n in doc if id(n) not in gone]
    kicad.write_parsed(board, doc)
    return len(taken), len(vias), names


def measure(b, names: list[str]) -> dict[str, dict]:
    """Per net, the copper on the board: track length (mm along the centre lines) and vias."""
    ids = {i: n for i, n in b.nets.items() if n in set(names)}
    out = {n: {"mm": 0.0, "vias": 0} for n in names}
    at: dict[str, set] = {n: set() for n in names}
    for t in b.traces:
        n = ids.get(t.net)
        if n is None:
            continue
        for (ax, ay, *_a), (bx, by, *_b) in zip(t.points, t.points[1:]):
            d = math.dist((ax, ay), (bx, by))
            if d < 1e-6:
                at[n].add((round(ax, 4), round(ay, 4)))      # a via is a point on every layer it spans: one via
            else:
                out[n]["mm"] += d
    for n in names:
        out[n]["vias"] = len(at[n])
    return out


REACH = 5.0          # mm past the judged window that the cut board still carries: more than any clearance, spoke or neck


def span(b, nets: list[str], refs: list[str], margin: float = 3.0) -> tuple[float, float, float, float]:
    """The box round every pad and every track and via of these nets and round every one of these parts,
    `margin` mm out: where a reroute of them can put or take copper (a via beside a pad of a part stands
    within 3 mm of it)."""
    want = {i for i, n in b.nets.items() if n in set(nets)}
    xs, ys = [], []
    for c in b.components:
        if c.ref in refs:
            x0, y0, x1, y1 = c.bbox()
            xs += [x0, x1]
            ys += [y0, y1]
        for p in c.pads:
            if p.net in want:
                xs.append(p.x)
                ys.append(p.y)
    for t in b.traces:
        if t.net in want:
            for q in t.points:
                xs.append(q[0])
                ys.append(q[1])
    return (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin)


class Judge:
    """KiCad's DRC on one state of the board, cut to a window (kicad.crop: what reaches within REACH mm
    of it, the pours refilled there), started and not waited for. A whole 547-part board is 10 s of
    refill and DRC; a window of it is one or two. KiCad reports each track's every error here: its
first alone depends on the order KiCad meets the items in, and a cut has another order than the whole
board. result() reads only what lies in the window: the
    errors besides the unconnected, KiCad's and pcb drc's two of its own (a via in a pad, an open via
    under paste), and the open connections per net. What was cut away is not in the cut board, so a net
    that leaves the window reads open in it: its counts mean something for a net that lies whole inside
    the window, for the nets in `chains` (kicad.crop follows their pads' copper out of the window),
    and for any net as the difference of two cuts of one window (before and after)."""

    def __init__(self, src: Path, board: Path, win: tuple, folder: Path, chains: frozenset = frozenset()):
        import shutil
        from . import kicad
        self.win = win
        folder.mkdir(parents=True, exist_ok=True)
        self.cut = folder / board.name
        self.kept = kicad.crop(src, self.cut, (win[0] - REACH, win[1] - REACH, win[2] + REACH, win[3] + REACH), chains)
        for sib in board.parent.glob(f"{board.stem}.kicad_*"):
            if sib.suffix in (".kicad_pro", ".kicad_dru"):           # the classes, the minimums and the rules KiCad judges by
                shutil.copyfile(sib, folder / sib.name)
        self.run = kicad.drc_begin(self.cut, parity=False, refill=True, items="at", save=False, every=True)

    def result(self) -> tuple[list[tuple], dict[str, int], str | None]:
        """(the errors in the window as (type, text); the open connections per net, each with an end in
        the window; why KiCad's DRC did not run)."""
        import re
        import shutil
        from . import cli, kicad, netcheck
        x0, y0, x1, y1 = self.win
        inside = lambda x, y: x0 <= x <= x1 and y0 <= y <= y1
        try:
            viol, why = self.run.result()
            if why:
                return [], {}, why
            errs = [(typ, txt) for sev, typ, txt, at in viol if sev == "error" and typ != "unconnected_items" and any(inside(*q) for q in at)]
            for line in cli._vias_in_pads(self.cut):
                m = re.search(r" at \((-?[\d.]+), (-?[\d.]+)\)", line)
                if m and inside(float(m.group(1)), float(m.group(2))):
                    errs.append(("via_in_pad", line))
            ep = cli._vias_in_ep(self.cut)
            if ep:
                at = {f"{c.ref}.{q.number}": (q.x, q.y) for c in kicad.load(self.cut).components for q in c.pads}
                errs += [("via_in_paste", f"open via under the paste of {pad}") for pad, n in sorted(ep.items())
                         if pad in at and inside(*at[pad]) for _ in range(n)]
            opens: dict[str, int] = {}
            for sev, typ, txt, at in viol:
                if typ == "unconnected_items" and any(inside(*q) for q in at):
                    m = netcheck._DRC_NET.search(txt)
                    n = m.group(1) if m else "?"
                    opens[n] = opens.get(n, 0) + 1
            return errs, opens, None
        finally:
            shutil.rmtree(self.cut.parent, ignore_errors=True)

    def end(self) -> None:
        import shutil
        self.run.end()
        shutil.rmtree(self.cut.parent, ignore_errors=True)


def put_back(board: Path, before: Path, nets: list[str]) -> tuple[int, int]:
    """These nets' tracks and vias on the board taken off and the ones they had in `before` (the copy
    kept before the reroute) put in their place: (tracks, vias put back). Their pours are not touched."""
    from . import kicad
    kicad.strip(board, board, set(nets), zones=False)
    return kicad.graft(board, before, set(nets))


def window(b, names: list[str], refs: list[str], margin: float = 2.0) -> tuple[float, float, float, float]:
    """The box round every pad of these nets and every one of these parts, `margin` mm out."""
    want = set(names)
    xs, ys = [], []
    for c in b.components:
        if c.ref in refs:
            x0, y0, x1, y1 = c.bbox()
            xs += [x0, x1]
            ys += [y0, y1]
        for p in c.pads:
            if b.nets.get(p.net, "") in want:
                xs.append(p.x)
                ys.append(p.y)
    return (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin)


def picture(board: Path, b, win: tuple, nets: set[str], pic: Path, since: float) -> Path:
    """The window drawn to `pic` (an .svg, its .png beside it where one is made): the board as `b` has
    it, those nets' open connections as grey lines but where a pour is theirs. The file to look at: the
    .png when this run made one (`since`: when the run began), else the .svg. pcb reroute --look and
    pcb shift --look."""
    import contextlib
    import io
    from . import cli, render
    px = round(max(2.0, min(80.0, 1600.0 / max(1e-6, win[2] - win[0], win[3] - win[1]))), 1)
    wtxt = f"{win[0]:.1f},{win[1]:.1f},{win[2] - win[0]:.1f},{win[3] - win[1]:.1f}"
    pours = {q.net for q in b.pours}
    render.open_ratlines(b, only={i for i, n in b.nets.items() if n in nets and i not in pours})
    with contextlib.redirect_stdout(io.StringIO()):
        cli._write_look(pic, render.to_svg(b, win, px, f"{board.name}  {wtxt}  {px:g} px/mm", []))
    png = pic.with_suffix(".png")
    return png if png.is_file() and png.stat().st_mtime >= since else pic


def _row(m: dict, opens: int, drops: bool = False) -> str:
    return f"{'--drops' if drops else 'joined' if not opens else f'{opens} open':8} {m['mm']:7.1f} mm {m['vias']:3d} via(s)"


def run(a, keep, work) -> int:
    from . import kicad
    with kicad.sharing():                # the verb's steps each load the board and only read it: one Board per state
        return _run(a, keep, work)


def _run(a, keep, work) -> int:
    import contextlib
    import io
    import shutil
    from . import astar, cli, kicad
    board: Path = a.file
    if board.suffix.lower() != ".kicad_pcb":
        raise SystemExit("reroute takes a KiCad board (NAME.kicad_pcb)")
    if not board.is_file():
        raise SystemExit(f"reroute: no such board: {board}")
    start = time.time()
    b = kicad.load(board)
    parts = [r for x in (a.part or []) for r in x.split(",") if r]
    blocks = cli._blocks(board, quiet=True).get("blocks", {}) if a.block else {}
    ties = getattr(a, "ties", False)
    tie_names_, tie_into, tie_taps = [], [], []
    if ties:
        if a.nets or a.block:
            raise SystemExit("reroute: --ties lays the ties alone, on the board or on --part REF: no net and no block with it")
        for ref in parts:
            if b.component(ref) is None:
                raise SystemExit(f"reroute: no part {ref} on {board.name}. Nothing lifted")
        from . import taps as T
        tie_taps = [(t.pin, t.pad) for t in T.read(board)[0]]
        found_, why = tie_pads(board, tie_taps, parts)
        if why or not found_:
            raise SystemExit(f"reroute: --ties: {why or 'astar names no tie on ' + board.name + (' at ' + ','.join(parts) if parts else '')}. Nothing lifted")
        tie_names_, tie_into = tie_names(found_, {t[0] for t in tie_taps})
        pushed = [n for n in beside(b, tie_names_) if n not in {t[0] for t in tie_taps}]
        net_of = {f"{c.ref}.{p.number}": b.nets.get(p.net, "") for c in b.components for p in c.pads}
        lift, kept = [], list(dict.fromkeys(net_of[n] for n in tie_names_ + pushed))
        said = [f"--ties: {len(found_)} tie(s) at {len({n.split('.')[0] for n in tie_names_})} part(s), {sum(1 for t in found_ if t[3] == 'into')} a pin into the pad it points at, "
                f"{sum(1 for t in found_ if t[3] == 'beside')} two pins side by side; the copper at {len(tie_names_)} pad(s) comes off"
                + (f", and at {len(pushed)} pin(s) beside them whose track ends off its middle line: {' '.join(pushed)}" if pushed else "")]
        tie_names_ += pushed
        parts = list(dict.fromkeys(n.split(".")[0] for n in tie_names_))
    else:
        lift, kept, said = pick(b, board, blocks, list(a.nets), parts, a.block)
    asked = lift + kept
    refs = parts + (list(blocks[a.block]) if a.block else [])
    w = work(board)
    last = w / f"{board.stem}.astar-findings.json"
    flags = list(a.args or [])
    if not flags and last.is_file():
        flags = list(json.loads(last.read_text()).get("flags") or [])
        if flags:
            said.append(f"astar's flags as the last pcb astar of this board carried them: {' '.join(shlex.quote(x) for x in flags)}")
    for f in ("--nets", "--except"):
        if astar._flag(flags, f) is not None:
            raise SystemExit(f"reroute: {f} is this verb's to give: the nets are the ones named before `--`")
    args = ["--nets", ",".join(asked), *flags]
    if ties:
        for f in ("--taps", "--near"):
            if astar._flag(flags, f) is not None:
                raise SystemExit(f"reroute: with --ties {f} is this verb's to give, from the circuit file")
    bare = astar.unpoured(board, args)
    if bare:
        print(f"reroute: {', '.join(bare)}: a power net or a ground of three pads or more with no pour on {board.name}, which astar does not "
              f"route as it is: {command(board, a.nets, parts, a.block)} -- --tracks {','.join(bare)} routes "
              f"{'it as a track' if len(bare) == 1 else 'them as tracks'}; pcb pour {board} --add {bare[0]} LAYER draws its pour. Nothing lifted")
        return 2
    print(f"reroute: {len(asked)} net(s) of {board.name}: {' '.join(lift)}"
          + (f"; {'the rest of their copper' if ties else 'with a pour, their tracks and vias'} kept: {' '.join(kept)}" if kept else ""))
    for line in said:
        print(f"reroute: {line}")
    # the pads this reroute is about: every pad of a net lifted, and of a net kept the pads of the parts given.
    # The steps before the route (exposed pads, near runs, the vias to the pours) are held to them
    lifted, keeping = set(lift), set(kept)
    pads = frozenset(f"{c.ref}.{p.number}" for c in b.components for p in c.pads
                     if b.nets.get(p.net, "") in lifted or (c.ref in refs and b.nets.get(p.net, "") in keeping))
    m0 = measure(b, asked)
    # (a net --drops names is joined off this board: its pads go down by vias and nothing joins them here)
    drops = {n for n in (astar._flag(flags, "--drops") or "").split(",") if n}
    # the judge: KiCad's DRC on the board cut to the window this reroute can touch, before and after. The
    # one before is started now and read after the route
    cuts = w / f"{board.stem}.reroute-judge-{os.getpid()}"
    win = span(b, lift, refs)
    kept_board = keep(board, "reroute")
    # (a net kept is followed out of the window along its pads' own copper: kicad.crop)
    chains = frozenset(keeping)
    before = Judge(board, board, win, cuts / "before", chains)
    after: dict = {}
    judged: dict = {}

    def judge() -> None:
        # the board as it stands against the copy kept, both cut to one window. Copper the route laid
        # outside the window first asked for widens it, and the copy kept is judged again in the wider one
        nonlocal before
        now = span(kicad.load(board), lift, refs, margin=1.0)
        w0 = judged.get("win", win)
        if not (w0[0] <= now[0] and w0[1] <= now[1] and now[2] <= w0[2] and now[3] <= w0[3]):
            w0 = (min(w0[0], now[0] - 2.0), min(w0[1], now[1] - 2.0), max(w0[2], now[2] + 2.0), max(w0[3], now[3] + 2.0))
            before.end()
            before = Judge(kept_board, board, w0, cuts / "before", chains)
            judged.pop("before", None)
        judged["win"] = w0
        then = Judge(board, board, w0, cuts / "after", chains)
        if "before" not in judged:
            judged["before"] = before.result()
        errs0, opens0, why0 = judged["before"]
        errs1, opens1, why1 = then.result()
        after["errs"], after["why"] = errs1, why0 or why1
        after["opens"] = {n: k for n, k in opens1.items() if n not in drops}
        after["opens0"] = {n: k for n, k in opens0.items() if n not in drops}
        new = list(errs1)
        for e in errs0:
            if e in new:
                new.remove(e)
        after["new"], after["errs0"] = new, errs0

    def drc(judge_ns) -> int:
        judge()
        # (the nets open here that were not before: the ones asked for, and any other the window shows)
        judge_ns.open_nets = sorted(n for n, k in after["opens"].items() if n in asked or k > after["opens0"].get(n, 0))
        return 1 if after["new"] else 0

    def route(near_first: bool):
        # the lift and astar's route of the nets asked for, its say kept: (astar's exit, its lines, what it named, tracks and vias lifted)
        after.clear()
        counts = kicad.strip(board, board, lifted, zones=False) if lift else (0, 0, 0)
        buf = io.StringIO()
        ns = argparse.Namespace(file=board, args=args)
        if ties:
            segs_, vias_, off = lift_at(board, tie_names_, tie_into, {t[0] for t in tie_taps})
            counts = (segs_, vias_, 0)
            pairs = near_pairs(board, asked, off, w / f"{board.stem}.reroute-near-{os.getpid()}")
            ns.args = args + (["--near", ",".join(f"{x}={y}" for x, y in pairs)] if pairs else [])
            buf.write(f"reroute: --ties: the copper came off at {' '.join(off)}\n"
                      + (f"reroute: --ties: near pairs given to astar: {' '.join(f'{x}={y}' for x, y in pairs)}\n" if pairs else ""))
        try:
            with contextlib.redirect_stdout(buf):
                code_ = astar.run(ns, keep=lambda *_a: kept_board, work=work, drc=drc, name="reroute", pads=pads, near_first=near_first, **({"steps": False} if ties else {}))
        except BaseException:
            before.end()
            shutil.rmtree(cuts, ignore_errors=True)
            raise
        return code_, buf.getvalue(), ns, counts

    worse = lambda: [n for n in asked if after["opens"].get(n, 0) > after["opens0"].get(n, 0)]
    t0 = time.time()
    code, text, ns, (segs, vias, _z) = route(True)
    again: list[str] = []
    if "errs" in after and not after["why"] and worse() and getattr(ns, "near_laid", 0):
        # a net that was joined came out open, and near runs were laid before the route: a run laid first
        # can stand across the only way out of a pin beside it. The board goes back to the copy kept and
        # is routed once more with every pair left to astar
        again = worse()
        first_text = text
        shutil.copyfile(kept_board, board)
        code, text, ns, (segs, vias, _z) = route(False)
        text = first_text + "\nreroute: routed again, no near run laid first\n" + text
    took = time.time() - t0
    log = w / f"{board.stem}.reroute.log"
    lines = text.splitlines()
    if again:
        lines = lines[lines.index("reroute: routed again, no near run laid first") + 1:]
    log.write_text(text)
    if "errs" not in after:
        # astar took nothing (its exit 2 or 4): its own lines, the board as it was before the lift
        before.end()
        shutil.rmtree(cuts, ignore_errors=True)
        for line in lines:
            print(line)
        print(f"reroute: nothing routed, {board.name} is as it was (astar exit {code}); {log}")
        return 2
    found = getattr(ns, "found", {})
    print(f"reroute: {segs} track(s) and {vias} via(s) lifted, {'at the pads alone' if ties else 'the pours kept'}; routed by astar; {took:.0f} s the route and its checks, {time.time() - start:.0f} s in all")
    if again:
        print(f"reroute: routed twice. With the near runs laid first {' '.join(again)} came out open where {'it was' if len(again) == 1 else 'they were'} "
              f"joined; the board went back to the copy kept and was routed again with no near run laid first, every pair astar's. "
              f"The lines below are the second route's; both are in {log.name}")
    for line in lines:
        # astar's own count and what it could not do for these nets; the rest is in the log
        if line.startswith(("astar: open:", "astar: pinch:", "astar: thermal:")) or (line.startswith("astar: ") and " nets joined" in line) \
                or (line.startswith("astar: near:") and "routed by astar, not as a near run" in line):
            print("  " + line)
    # a net that was joined and came out open gets the copper it had: the board is never left with less
    # joined than it came with. The copper put back is judged with the rest; where it will not stand with
    # the other nets' new copper (an error the board did not have, another net opened) the whole board
    # goes back to the copy kept
    back, all_back = worse(), False
    routed_open = {n: after["opens"].get(n, 0) for n in back}
    if back and not after["why"]:
        put_back(board, kept_board, back)
        judge()
        if after["new"] or worse():
            shutil.copyfile(kept_board, board)
            all_back = True
            judge()
    shutil.rmtree(cuts, ignore_errors=True)
    b2 = kicad.load(board)
    m1 = measure(b2, asked)
    opens0, opens1, new, win = after["opens0"], after["opens"], after["new"], judged["win"]
    wd = max([len(n) for n in asked] + [3])
    print(f"  {'net':{wd}}  {'before':33}  after")
    for n in asked:
        print(f"  {n:{wd}}  {_row(m0[n], opens0.get(n, 0), n in drops):33}  {_row(m1[n], opens1.get(n, 0), n in drops)}"
              + (f"  (routed with {routed_open[n]} open: the copper it had is back)" if n in routed_open else ""))
    if all_back:
        print(f"  {' '.join(back)}: joined before, open as routed. The copper {'it' if len(back) == 1 else 'they'} had does not stand with the other "
              f"nets' new copper, so every net is back as it was: {board.name} is the board before this reroute")
    elif back:
        print(f"  {' '.join(back)}: joined before, open as routed: {'its' if len(back) == 1 else 'their'} tracks and vias are back as they were; "
              f"the other nets keep their new copper")
    wtxt = f"{win[0]:.1f},{win[1]:.1f},{win[2] - win[0]:.1f},{win[3] - win[1]:.1f}"
    if after["why"]:
        print(f"  KiCad's DRC did not run ({after['why']}): the open counts above are not KiCad's")
    else:
        print(f"  judged: the window {wtxt}, KiCad's DRC on the board cut to it with its pours refilled there, each track's every error: {len(after['errs'])} error(s), "
              f"before: {len(after['errs0'])}" + (f"; {len(new)} error(s) the board did not have:" if new else ""))
        for typ, txt in new:
            print(f"    {typ}: {cli.U.kicad_text(txt)}")
        other = sorted(n for n in opens1 if n not in asked and opens1[n] > opens0.get(n, 0))
        if other:
            print(f"    open now and not before, on nets not lifted: {' '.join(other)}")
        print(f"  not judged: the board outside the window. The board's own pours are as they were filled before this reroute: "
              f"pcb drc {board} refills them and judges the whole board")
    # the picture: the window judged, the lifted nets' open connections as grey lines. Drawn with --look;
    # without it the command that draws it
    data_pic = None
    if getattr(a, "look", False):
        pic = w / f"{board.stem}.reroute.svg"
        shown = picture(board, b2, win, lifted, pic, start)
        data_pic = str(pic)
        print(f"  picture: {shown}  (the window {wtxt}; another view of it: {cli.look_cmd(board, wtxt)})")
    else:
        print(f"  the picture of the window: {cli.look_cmd(board, wtxt)}  (pcb reroute --look draws it in the same run)")
    open_now = [n for n in asked if opens1.get(n, 0)]
    long = [e for e in found.get("near", []) if e.get("long")]
    bare_pads = found.get("thermal", [])
    rc = 2 if all_back else 7 if back else 1 if open_now else 5 if new else 6 if (found.get("near") or bare_pads) else 0
    data = {"board": str(board), "exit": rc, "lifted": lift, "kept": kept, "flags": flags, "tracks_lifted": segs, "vias_lifted": vias,
            "nets": {n: {"before": {**m0[n], "open": opens0.get(n, 0)}, "after": {**m1[n], "open": opens1.get(n, 0)}} for n in asked},
            "routed_twice": again, "put_back": back, "all_back": all_back,
            "drc": {"window": wtxt, "before": {"errors": len(after["errs0"]), "open": sum(opens0.get(n, 0) for n in asked)},
                    "after": {"errors": len(after["errs"]), "open": sum(opens1.get(n, 0) for n in asked)},
                    "new": [{"type": t, "text": x} for t, x in new]},
            "near": found.get("near", []), "thermal": bare_pads, "window": wtxt, "picture": data_pic, "seconds": round(time.time() - start, 1)}
    for v in data["nets"].values():
        for k in ("before", "after"):
            v[k]["mm"] = round(v[k]["mm"], 2)
    out = w / f"{board.stem}.reroute.json"
    out.write_text(json.dumps(data, indent=1) + "\n")
    print(f"  {log}; {out}")
    way = [n for n in found.get("way", []) if n not in asked]
    if back:
        print(f"next: {command(board, back + way)}: " + (f"{' '.join(back)} lifted together with the nets astar names in the way ({' '.join(way)}), "
              f"all routed again; or " if way else "after ") + f"a part moved to make the room (pcb put {board} \"move REF DX DY\", then pcb reroute {board} "
              f"--part REF); astar's line for {'it' if len(back) == 1 else 'each'} is above and in {log.name}")
    elif open_now:
        if way:
            print(f"next: {command(board, open_now + way)}: the open net(s) lifted together with the nets astar names in their way "
                  f"({' '.join(way)}), all routed again; or a part moved (pcb put), then pcb reroute {board} --part REF")
        else:
            print(f"next: {cli.look_cmd(board, wtxt)} shows what stands round {' '.join(open_now)}; a part moved (pcb put {board} \"move REF DX DY\"), then "
                  f"pcb reroute {board} --part REF; or its neighbours' nets named with it: {command(board, open_now)} NET ...")
    elif long or bare_pads:
        e = (long or [None])[0]
        print("next: " + (f"a near run astar took long is its part moved: pcb where {board} {e['pad'].split('.')[0]} --near {e['mate']} "
              f"names the spots, pcb put {board} \"put {e['pad'].split('.')[0]} X Y\", then pcb reroute {board} --part {e['pad'].split('.')[0]}" if e else
              f"an exposed pad without a via: pcb near {board} {bare_pads[0]['pad']} says what stands in it"))
    else:
        print(f"next: pcb drc {board}, the whole board refilled and judged; pcb keep {board} NAME keeps this state; another net, part or block: "
              f"pcb reroute {board} NET ... | --part REF | --block NAME")
    print(f"undo: pcb back {board} before-reroute")
    return rc
